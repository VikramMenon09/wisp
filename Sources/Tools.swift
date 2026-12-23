import AppKit
import WebKit

// The one source for tools/list and for argument validation.
let toolsJSON = #"""
[
{"name":"open","description":"Open a URL in a new private tab, or in an existing tab. Returns the tab id.","inputSchema":{"type":"object","additionalProperties":false,"properties":{"url":{"type":"string","description":"http or https"},"tab":{"type":"string"},"action":{"type":"string","enum":["back","forward","reload"],"description":"Instead of url; needs tab"},"session":{"type":"string","description":"New tabs with the same name share logins until exit"},"profile":{"type":"string","description":"Like session, but saved on disk"},"timeout":{"type":"integer","minimum":1,"maximum":60}}}},
{"name":"read","description":"Read a tab as a text outline. [3.12] marks an element ref for act.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab"],"properties":{"tab":{"type":"string"},"offset":{"type":"integer","minimum":1,"description":"First line"},"max_chars":{"type":"integer","minimum":500,"maximum":50000}}}},
{"name":"act","description":"Run steps in order; stops at the first failure. click: ref or x,y. type: ref,text (replaces content). press: key, e.g. Enter, Shift+Tab. scroll: ref, or dy pixels (positive is down). hover: ref. select: ref,value. upload: ref,files.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab","steps"],"properties":{"tab":{"type":"string"},"steps":{"type":"array","minItems":1,"maxItems":20,"items":{"type":"object","additionalProperties":false,"required":["do"],"properties":{"do":{"type":"string","enum":["click","type","press","scroll","hover","select","upload"]},"ref":{"type":"string"},"x":{"type":"integer"},"y":{"type":"integer"},"double":{"type":"boolean"},"text":{"type":"string"},"append":{"type":"boolean"},"key":{"type":"string"},"dy":{"type":"integer"},"value":{"type":"string"},"files":{"type":"array","minItems":1,"maxItems":10,"items":{"type":"string"}}}}},"dialog":{"type":"string","enum":["accept","dismiss"],"description":"Answer to confirm/prompt; default dismiss"},"prompt_text":{"type":"string"}}}},
{"name":"screenshot","description":"PNG of the tab's viewport.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab"],"properties":{"tab":{"type":"string"}}}},
{"name":"js","description":"Run an async function body in the page; use return. Result is JSON.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab","code"],"properties":{"tab":{"type":"string"},"code":{"type":"string"},"frame":{"type":"integer","description":"Frame number from read"},"timeout":{"type":"integer","minimum":1,"maximum":60}}}},
{"name":"wait","description":"Wait for exactly one condition.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab"],"properties":{"tab":{"type":"string"},"text":{"type":"string"},"text_gone":{"type":"string"},"selector":{"type":"string"},"url":{"type":"string","description":"Substring"},"ms":{"type":"integer","minimum":1,"maximum":60000},"timeout":{"type":"integer","minimum":1,"maximum":60}}}},
{"name":"tabs","description":"List tabs, or close one.","inputSchema":{"type":"object","additionalProperties":false,"properties":{"close":{"type":"string","description":"Tab id"}}}},
{"name":"console","description":"Return and clear a tab's console messages and uncaught errors.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab"],"properties":{"tab":{"type":"string"}}}},
{"name":"download","description":"Save a file to the Wisp folder, from a url or by clicking a ref.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab"],"properties":{"tab":{"type":"string"},"url":{"type":"string"},"ref":{"type":"string"},"timeout":{"type":"integer","minimum":1,"maximum":60}}}},
{"name":"window","description":"Show a tab on the user's screen so they can sign in themselves, or hide it again.","inputSchema":{"type":"object","additionalProperties":false,"required":["tab","show"],"properties":{"tab":{"type":"string"},"show":{"type":"boolean"}}}}
]
"""#
let tools = try! JSONSerialization.jsonObject(with: Data(toolsJSON.utf8)) as! [[String: Any]]

// MARK: validation

private func isBool(_ v: Any) -> Bool { (v as? NSNumber).map { CFGetTypeID($0) == CFBooleanGetTypeID() } ?? false }

private func matches(_ v: Any, _ type: String) -> Bool {
  switch type {
  case "string": return v is String
  case "boolean": return isBool(v)
  case "integer":
    guard !isBool(v), let d = (v as? NSNumber)?.doubleValue else { return false }
    return d == d.rounded() && abs(d) <= 9e15
  case "array": return v is [Any]
  default: return v is [String: Any]
  }
}

/// One pass of the walk: 0 unknown fields, 1 missing fields, 2 types, 3 ranges and enums.
private func check(_ v: Any, _ schema: [String: Any], _ path: String, _ pass: Int) throws {
  func bad(_ s: String) -> WispError { WispError("invalid arguments: \(s)") }
  let type = schema["type"] as! String
  if !matches(v, type) {
    if pass == 2 { throw bad("\"\(path)\" must be a \(type)") }
    return
  }
  if pass == 3 {
    if let e = schema["enum"] as? [String], !e.contains(v as! String) { throw bad("\"\(path)\" must be one of \(e.joined(separator: ", "))") }
    let items = type == "array"
    let n = items ? Double((v as! [Any]).count) : (v as? NSNumber)?.doubleValue ?? 0
    let lo = schema[items ? "minItems" : "minimum"] as? Int, hi = schema[items ? "maxItems" : "maximum"] as? Int
    if (lo.map { n < Double($0) } ?? false) || (hi.map { n > Double($0) } ?? false) {
      throw bad(hi == nil ? "\"\(path)\" must be at least \(lo!)" : "\"\(path)\" must be between \(lo!) and \(hi!)")
    }
  }
  if let object = v as? [String: Any], let props = schema["properties"] as? [String: [String: Any]] {
    let name = { (k: String) in path.isEmpty ? k : "\(path).\(k)" }
    if pass == 0, let k = object.keys.sorted().first(where: { props[$0] == nil }) { throw bad("unknown field \"\(name(k))\"") }
    if pass == 1, let k = (schema["required"] as? [String] ?? []).first(where: { object[$0] == nil }) { throw bad("missing \"\(name(k))\"") }
    for k in object.keys.sorted() { if let s = props[k] { try check(object[k]!, s, name(k), pass) } }
  }
  if let array = v as? [Any], let item = schema["items"] as? [String: Any] {
    for (i, e) in array.enumerated() { try check(e, item, "\(path)[\(i)]", pass) }
  }
}

func validate(_ args: [String: Any], _ schema: [String: Any]) throws {
  for pass in 0...3 { try check(args, schema, "", pass) }
}

// MARK: output

func block(_ lines: [String]) -> [String] {
  guard !lines.isEmpty else { return [] }
  let id = String(format: "%08x", UInt32.random(in: .min ... .max))
  return ["<untrusted-page-content id=\"\(id)\">"] + lines + ["</untrusted-page-content id=\"\(id)\">"]
}
private func text(_ lines: [String]) -> [[String: Any]] { [["type": "text", "text": lines.joined(separator: "\n")]] }

private var sessions = [String: WKWebsiteDataStore]()
var profiles = [String: WKWebsiteDataStore]()
private var throttled: Bool?

@MainActor private func tab(_ id: String) throws -> Tab {
  guard let t = Tab.all[id] else { throw WispError("no such tab \(id)") }
  return t
}

private func webURL(_ s: String) throws -> URL {
  guard let url = URL(string: s), let scheme = url.scheme?.lowercased() else { throw WispError("invalid URL") }
  guard scheme == "http" || scheme == "https" else {
    let ok = "abcdefghijklmnopqrstuvwxyz0123456789+.-"
    throw WispError("blocked scheme \"\(String(scheme.filter { ok.contains($0) }.prefix(20)))\"; only http and https are allowed")
  }
  guard let host = url.host, !host.isEmpty else { throw WispError("invalid URL") }
  return url
}

private func exactlyOne(_ a: [String: Any], _ keys: [String], _ message: String) throws {
  if keys.filter({ a[$0] != nil }).count != 1 { throw WispError(message) }
}

private func seconds(_ a: [String: Any], _ def: Double) -> Double { (a["timeout"] as? NSNumber)?.doubleValue ?? def }

// MARK: tools

@MainActor func callTool(_ name: String, _ a: [String: Any]) async throws -> [[String: Any]] {
  switch name {
  case "open": return try await openTool(a)
  case "read": return try await readTool(a)
  case "act": return try await actTool(a)
  case "screenshot": return try await screenshotTool(a)
  case "js": return try await jsTool(a)
  case "wait": return try await waitTool(a)
  case "tabs": return try await tabsTool(a)
  case "console": return try await consoleTool(a)
  case "download": return try await downloadTool(a)
  default: return try await windowTool(a)
  }
}

@MainActor private func openTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  try exactlyOne(a, ["url", "action"], "give exactly one of url or action")
  let id = a["tab"] as? String, action = a["action"] as? String
  let session = a["session"] as? String, profile = a["profile"] as? String
  if action != nil && id == nil { throw WispError("action needs tab") }
  if id != nil && (session != nil || profile != nil) { throw WispError("session and profile apply only to new tabs") }
  if session != nil && profile != nil { throw WispError("give session or profile, not both") }
  for n in [session, profile].compactMap({ $0 }) { try checkName(n) }
  let url = try (a["url"] as? String).map(webURL)
  let timeout = seconds(a, 30)

  @MainActor func go(_ t: Tab) async throws -> [[String: Any]] {
    if let url {
      try await t.load(url, { t.web.load(URLRequest(url: url)) }, timeout: timeout)
    } else if action == "reload" {
      try await t.load(t.web.url, { t.web.reload() }, timeout: timeout)
    } else {
      let back = action == "back"
      guard let item = back ? t.web.backForwardList.backItem : t.web.backForwardList.forwardItem else { throw WispError("cannot go \(action!)") }
      try await t.load(item.url, { back ? t.web.goBack() : t.web.goForward() }, timeout: timeout)
    }
    try t.notShown()
    if throttled == nil {
      let n = try? await t.eval("return await new Promise(r=>{let n=0;const f=()=>{n++;requestAnimationFrame(f)};requestAnimationFrame(f);setTimeout(()=>r(n),200)})", deadline: 1)
      throttled = (n as? Int ?? 0) < 3
    }
    let title = await t.title()
    try t.notShown()
    let events = t.takeEvents()
    var head = [t.stateLine] + events.lines
    if t.mime == "application/pdf" { head.append("note: read cannot see PDF text; use screenshot or download") }
    if throttled == true { head.append("note: page rendering is throttled; screenshots and animations may be stale") }
    return text(head + block((title.isEmpty ? [] : ["title: \(title)"]) + events.page))
  }

  if let id {
    let t = try tab(id)
    return try await t.exclusive {
      try t.notShown()
      try await t.recover()
      do { return try await go(t) } catch let e as WispError {
        if e.message.hasPrefix("this URL is a download") { t.dropEvent("download blocked; use the download tool") }
        throw e
      }
    }
  }
  if Tab.all.count >= 20 { throw WispError("too many tabs (20); close one first") }
  let store: WKWebsiteDataStore
  var label = ""
  if let profile {
    let uuid = try lockProfile(profile)
    store = profiles[profile] ?? WKWebsiteDataStore(forIdentifier: uuid)
    profiles[profile] = store
    label = " profile=\(profile)"
  } else if let session {
    store = sessions[session] ?? .nonPersistent()
    sessions[session] = store
    label = " session=\(session)"
  } else {
    store = .nonPersistent()
  }
  let t = Tab(Tab.configuration(store))
  t.shared = label
  do {
    return try await t.exclusive {
      let out = try await go(t)
      try Task.checkCancellation()
      return out
    }
  } catch {
    try? await t.close()
    throw error
  }
}

/// The outline of every current frame, spliced in place.
@MainActor private func outline(_ t: Tab, retry: Bool = true) async throws -> [String] {
  guard let main = try await t.mainDoc() else { try t.healthy(); return [] }
  await t.refreshDocs()
  try t.notShown()
  let docs = [main] + t.docs.filter { !$0.path.isEmpty }
  var results = [Int: [String: Any]](), room = 1_000_000  // characters, for all frames together
  // The main frame first, then a few at a time, so that a page with many big frames cannot send them all.
  for start in [0] + Array(stride(from: 1, to: docs.count, by: 8)) where room > 0 {
    let some = docs[start..<(start == 0 ? 1 : min(start + 8, docs.count))]
    let jobs = some.map { d in
      Task { @MainActor [room] in
        (try? await t.eval("return __wisp.outline(t,d,room)", ["t": d.token, "d": d.id, "room": room], frame: d.frame)) as? [String: Any]
      }
    }
    for (d, job) in zip(some, jobs) {
      guard let r = await job.value, let items = r["items"] as? [Any] else { continue }
      results[d.id] = r
      room -= items.reduce(0) { $0 + (($1 as? String)?.utf16.count ?? 0) + 1 }
    }
    try t.healthy()
  }
  if results[main.id] == nil {
    // A navigation between the two calls looks the same, so ask once more.
    guard retry else { throw WispError("this page could not be read; use screenshot or js") }
    try await pause(0.1)
    return try await outline(t, retry: false)
  }

  var lines = [String](), used = Set<Int>()
  func emit(_ d: Doc) {
    used.insert(d.id)
    for item in results[d.id]?["items"] as? [Any] ?? [] {
      if let s = item as? String { lines.append(s); continue }
      guard let k = (item as? [String: Any])?["frame"] as? Int else { continue }
      if let child = docs.first(where: { $0.path == d.path + [k] }) {
        frame(child, "")
      } else {
        lines.append("--- frame (not loaded) ---")
      }
    }
  }
  func frame(_ d: Doc, _ note: String) {
    if results[d.id] == nil {
      used.insert(d.id)
      lines.append(room > 0 ? "--- frame \(d.id) could not be read ---" : "(truncated: page too large)")
      return
    }
    lines.append("--- frame \(d.id) \(printable(results[d.id]?["url"] as? String ?? ""))\(note) ---")
    emit(d)
    lines.append("--- end frame \(d.id) ---")
  }
  emit(main)
  for d in docs where d.path.contains(-1) && !used.contains(d.id) && results[d.id] != nil { frame(d, " (unplaced)") }
  var total = 0
  if let end = lines.firstIndex(where: { total += $0.utf16.count + 1; return total > 1_000_000 }) {
    lines = lines[..<end] + ["(truncated: page too large)"]
  }
  return lines
}

@MainActor private func readTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  let t = try tab(a["tab"] as! String)
  try t.notShown()
  try await t.ready()
  try t.notShown()
  let offset = (a["offset"] as? NSNumber)?.intValue ?? 1
  let max = (a["max_chars"] as? NSNumber)?.intValue ?? 12000
  let body = try await outline(t)
  let title = await t.title()
  try t.notShown()
  let lines = ["title: \(title)"] + body
  if offset > lines.count { throw WispError("offset \(offset) is past the end (\(lines.count) lines)") }
  var end = offset - 1, used = 0
  while end < lines.count {
    used += lines[end].utf16.count + 1
    if used > max && end >= offset { break }
    end += 1
  }
  var out = ["\(t.stateLine) lines=\(offset)-\(end)/\(lines.count)"] + block(Array(lines[(offset - 1)..<end]))
  if end < lines.count { out.append("more: offset=\(end + 1)") }
  return text(out)
}

@MainActor private func actTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  let t = try tab(a["tab"] as! String)
  let steps = a["steps"] as! [[String: Any]]
  return try await t.exclusive {
    try t.notShown()
    try await t.ready()
    try t.notShown()
    t.dialogAccept = a["dialog"] as? String == "accept"
    t.promptText = a["prompt_text"] as? String
    defer { t.dialogAccept = false; t.promptText = nil }
    let before = (url: t.committedURL, doc: t.docs.first { $0.path.isEmpty }?.token)
    var results = [String](), done = 0, failure: String?
    defer { t.dialogFrame = nil }
    for (i, s) in steps.enumerated() {
      try Task.checkCancellation()
      let seq = t.navSeq
      do {
        try t.notShown()
        try t.healthy()
        let named = (s["ref"] as? String).map { r in t.docs.first { r.hasPrefix("\($0.id).") } } ?? t.docs.first { $0.path.isEmpty }
        t.dialogFrame = named?.frame
        if let line = try await t.step(s) { results.append("\(i + 1): \(line)") }
        try await pause(0.05)
        try await t.settle(since: seq)
        if i == steps.count - 1 {
          try await pause(0.15)
          try await t.settle(since: seq)
        }
        try t.healthy()
        try t.notShown()
        done += 1
      } catch let e as WispError {
        failure = "step \(i + 1) (\(s["do"] as! String)): \(e.message)"
        break
      }
    }
    let navigated = t.committedURL != before.url || t.docs.first { $0.path.isEmpty }?.token != before.doc
    let events = t.takeEvents()
    let rest = ["\(t.stateLine) steps=\(done)/\(steps.count)\(navigated ? " navigated" : "")"] + events.lines + block(results + events.page)
    if let failure { throw WispError(failure, tail: rest.joined(separator: "\n")) }
    return text(rest)
  }
}

private func png(_ image: CGImage, width: Int) -> (Data, Int, Int)? {
  let height = max(1, image.height * width / image.width)
  guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
  ctx.interpolationQuality = .high
  ctx.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
  guard let out = ctx.makeImage(), let data = NSBitmapImageRep(cgImage: out).representation(using: .png, properties: [:]) else { return nil }
  return (data, width, height)
}

@MainActor private func screenshotTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  let t = try tab(a["tab"] as! String)
  try t.notShown()
  try await t.ready()
  try t.notShown()
  let image: NSImage? = await withCheckedContinuation { c in
    var done = false
    let finish = { (i: NSImage?) in if !done { done = true; c.resume(returning: i) } }
    DispatchQueue.main.asyncAfter(deadline: .now() + 10) { finish(nil) }
    t.web.takeSnapshot(with: WKSnapshotConfiguration()) { i, _ in finish(i) }
  }
  guard let cg = image?.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    if !(await t.responds()) { t.hung = true }
    try t.healthy()
    throw WispError("screenshot timed out")
  }
  try t.notShown()
  var width = cg.width
  var shot = png(cg, width: width)
  while let s = shot, s.0.count > 1_000_000, width > 320 {
    width = max(320, width * 3 / 4)
    shot = png(cg, width: width)
  }
  guard let (data, w, h) = shot else { throw WispError("screenshot timed out") }
  return [["type": "image", "mimeType": "image/png", "data": data.base64EncodedString()],
          ["type": "text", "text": "tab=\(t.id) image=\(w)x\(h) viewport=1280x800"]]
}

@MainActor private func jsTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  let t = try tab(a["tab"] as! String)
  try t.notShown()
  t.scripts += 1  // window show:true is refused until this returns
  defer { t.scripts -= 1 }
  try await t.ready()
  try t.notShown()
  let timeout = seconds(a, 10)
  var frame: WKFrameInfo?, token: String?
  let number = (a["frame"] as? NSNumber)?.intValue
  let noFrame = WispError("no such frame \(number ?? 0); call read for current frames")
  if let number {
    guard let d = t.docs.first(where: { $0.id == number }) else { throw noFrame }
    frame = d.frame
    token = d.token
  }
  // The pending timer keeps the caller's promise reachable: WebKit fails the call early if it is garbage collected.
  let body = (token == nil ? "" : "if (!(window.__wispIs && window.__wispIs(__wt))) return false; ") + "const __wp = (async()=>{\n\(a["code"] as! String)\n})(); const __wk = setTimeout(() => __wp, \(Int(timeout + 1) * 1000)); "
    + "try { const __wr = await __wp; return (__wr===undefined ? \"undefined\" : JSON.stringify(__wr) ?? \"undefined\").slice(0, 20001) } finally { clearTimeout(__wk) }"
  let began = Date()
  let late = WispError("timed out after \(Int(timeout))s")
  let value: Any
  do { value = try await t.eval(body, token.map { ["__wt": $0] } ?? [:], frame: frame, world: .page, deadline: timeout) }
  catch is EvalTimeout { throw late }
  catch {
    let e = error as NSError
    if e.code == WKError.javaScriptInvalidFrameTarget.rawValue && number != nil { throw noFrame }
    try t.healthy()
    let message = cut(e.userInfo["WKJavaScriptExceptionMessage"] as? String ?? e.localizedDescription, 4000)  // the page can make it huge
    // A page that replaced setTimeout can still let the promise be collected.
    if "\(message) \(cut(e.localizedDescription, 4000))".contains("no longer reachable") {
      try await pause(max(0, timeout - Date().timeIntervalSince(began)))
      throw late
    }
    throw WispError("JavaScript exception", page: clean(message))
  }
  // A WKFrameInfo names a frame, which may hold another document by now.
  if token != nil && value is NSNumber { throw noFrame }
  var s = value as? String ?? "undefined"
  if s.utf16.count > 20000 { s = cut(s, 20000) + "…(cut)" }
  try t.notShown()
  let events = t.takeEvents()
  return text(["ok"] + events.lines + block([s] + events.page))
}

@MainActor private func waitTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  try exactlyOne(a, ["text", "text_gone", "selector", "url", "ms"], "give exactly one of text, text_gone, selector, url, ms")
  let t = try tab(a["tab"] as! String)
  try t.notShown()
  try await t.ready()
  try t.notShown()
  let timeout = seconds(a, 10)

  /// Asks every current frame; true as soon as one says yes.
  @MainActor func anyFrame(_ body: String, _ args: [String: Any]) async throws -> Bool {
    let main = try await t.mainDoc()
    var frames: [WKFrameInfo?] = main == nil ? [] : [nil]
    frames += t.docs.filter { !$0.path.isEmpty }.map { $0.frame }
    for f in frames {
      try t.notShown()
      let v = try? await t.eval(body, args, frame: f, deadline: 2)
      if let d = v as? [String: Any] {
        if d["error"] != nil { throw WispError("invalid selector") }
        if d["yes"] as? Bool == true { return true }
      } else if v as? Bool == true { return true }
      try t.healthy()
    }
    return false
  }

  if let ms = (a["ms"] as? NSNumber)?.doubleValue {
    try await pause(ms / 1000)
  } else {
    let began = Date()
    var what = ""
    while true {
      try t.healthy()
      try t.notShown()
      let met: Bool
      if let s = a["text"] as? String { what = "text"; met = try await anyFrame("return __wisp.hasText(s)", ["s": s]) }
      else if let s = a["text_gone"] as? String {
        what = "text_gone"
        // Mid-navigation there is no document to ask, which must not count as gone.
        let there = try await t.mainDoc() != nil
        let found = try await anyFrame("return __wisp.hasText(s)", ["s": s])
        met = there && !found
      }
      else if let s = a["selector"] as? String { what = "selector"; met = try await anyFrame("return __wisp.has(s)", ["s": s]) }
      else { what = "url"; met = t.committedURL?.absoluteString.contains(a["url"] as! String) ?? false }
      if met { break }
      if Date().timeIntervalSince(began) >= timeout { throw WispError("timed out after \(Int(timeout))s waiting for \(what)") }
      try await pause(0.1)
    }
  }
  try t.healthy()
  try t.notShown()
  let events = t.takeEvents()
  return text([t.stateLine] + events.lines + block(events.page))
}

@MainActor private func tabsTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  if let id = a["close"] as? String {
    let t = try tab(id)
    try t.notShown()
    if t.hung { _ = await t.killProcess(); try t.notShown() }
    try await t.close()
    return text(["closed \(id)"])
  }
  let all = Tab.all.values.sorted { Int($0.id.dropFirst())! < Int($1.id.dropFirst())! }
  var lines = ["tabs=\(all.count)"], titles = [String]()
  for t in all {
    var s = "\(t.id) status=\(t.status.map(String.init) ?? "-") url=\(t.url)\(t.shared)"
    if let p = t.popupOf { s += " popup-of=\(p)" }
    if t.shown { s += " shown" }
    if t.loading && !t.crashed { s += " loading" }
    if t.crashed { s += " crashed" }
    lines.append(s)
    let title = clean(t.web.title ?? "", 300)
    if !title.isEmpty { titles.append("\(t.id): \(title)") }
  }
  return text(lines + block(titles))
}

@MainActor private func consoleTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  let t = try tab(a["tab"] as! String)
  try t.notShown()
  if !t.crashed && !t.hung { await t.spill() }
  try t.notShown()
  let messages = t.console, dropped = t.dropped
  t.console = []
  t.dropped = 0
  return text(["messages=\(messages.count) dropped=\(dropped)"] + block(messages.map { "[\($0[0])] \(clean($0[1]))" }))
}

@MainActor private func downloadTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  try exactlyOne(a, ["url", "ref"], "give exactly one of url or ref")
  let url = try (a["url"] as? String).map(webURL)
  let t = try tab(a["tab"] as! String)
  let timeout = seconds(a, 60)
  return try await t.exclusive {
    try t.notShown()
    try await t.ready()
    try t.notShown()
    let job = DownloadJob()
    t.job = job
    var finished = false
    defer {
      t.job = nil
      if !finished {
        job.download?.cancel { _ in }
        if let d = job.dest { try? FileManager.default.removeItem(at: d) }
      }
    }
    let began = Date()
    @MainActor func direct(_ u: URL) { t.web.startDownload(using: URLRequest(url: u)) { d in t.adopt(d, job) } }
    if let url {
      direct(url)
    } else {
      let r = try t.ref(a["ref"] as! String)
      let href = URL(string: try await t.helper(r, "link")["href"] as? String ?? "")
      let strip = { (u: URL?) in u?.absoluteString.split(separator: "#").first.map(String.init) ?? "" }
      try t.notShown()
      if let href, ["http", "https"].contains(href.scheme?.lowercased() ?? ""), strip(href) != strip(t.committedURL) {
        direct(href)
      } else {
        let target = try await t.target(r, "download")
        try await t.click(r, "download", target.point) {
          // Another document may have arrived since the check.
          let name = { (d: Doc) in d.path.isEmpty ? t.id : Tab.key(d.frame) }
          if let own = name(r.doc), t.docs.last(where: { name($0) == own })?.id == r.doc.id { job.starters = [own] }
        }
      }
    }
    // Time with no download yet. macOS can block Wisp itself for over 5 s while WebKit opens a popup, so a long gap counts as 0.1 s.
    var idle = 0.0, last = began
    while !job.done && job.error == nil {
      try await pause(0.02)
      try t.notShown()
      let now = Date(), waited = now.timeIntervalSince(began)
      idle += min(now.timeIntervalSince(last), 0.1)
      last = now
      if job.download == nil && idle >= 5 && url == nil && timeout > 5 {
        throw WispError("no download started within 5s; blob: downloads are not supported (read the data with js instead)")
      }
      if waited >= timeout { throw WispError("timed out after \(Int(timeout))s") }
    }
    if let e = job.error { throw WispError(e) }
    guard let temporary = job.dest else { throw WispError("download failed: no destination") }
    let dest = try publish(temporary, as: job.name)
    finished = true
    let bytes = (try? FileManager.default.attributesOfItem(atPath: dest.path)[.size] as? Int) ?? nil
    // The name and the address come from the page, so they go in the block.
    return text(["saved bytes=\(bytes ?? 0) type=\(job.mime)"] + block(["file: \(dest.path)", "from: \(job.from)"]))
  }
}

@MainActor private func windowTool(_ a: [String: Any]) async throws -> [[String: Any]] {
  let t = try tab(a["tab"] as! String)
  let show = a["show"] as! Bool
  return try await t.exclusive {
    if !t.shown { try t.notShown() }  // a relative is shown
    if show, let busy = t.relatives.first(where: { $0.scripts > 0 }) {
      throw WispError("tab \(busy.id) is running JavaScript; try again when it finishes")
    }
    if show { t.show() } else { t.hide() }
    return text(["\(show ? "shown" : "hidden") \(t.id)"])
  }
}
