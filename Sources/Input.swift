import AppKit
import WebKit

struct Point { var x: Double, y: Double }

// name: (key code, characters)
private let namedKeys: [String: (UInt16, String)] = [
  "Enter": (36, "\r"), "Tab": (48, "\t"), "Space": (49, " "), "Backspace": (51, "\u{7f}"), "Escape": (53, "\u{1b}"),
  "Home": (115, "\u{F729}"), "PageUp": (116, "\u{F72C}"), "Delete": (117, "\u{F728}"), "End": (119, "\u{F72B}"), "PageDown": (121, "\u{F72D}"),
  "ArrowLeft": (123, "\u{F702}"), "ArrowRight": (124, "\u{F703}"), "ArrowDown": (125, "\u{F701}"), "ArrowUp": (126, "\u{F700}")]
private let ansi: [Character: UInt16] = [
  "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
  "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37,
  "j": 38, "k": 40, "n": 45, "m": 46]

private var eventNumber = 0

extension Tab {
  private var win: NSWindow { window }

  private func mouse(_ type: NSEvent.EventType, _ p: NSPoint, _ clicks: Int) -> NSEvent {
    eventNumber += 1
    return NSEvent.mouseEvent(with: type, location: p, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
      windowNumber: win.windowNumber, context: nil, eventNumber: eventNumber, clickCount: clicks, pressure: type == .leftMouseDown ? 1 : 0)!
  }
  private func windowPoint(_ p: Point) -> NSPoint { NSPoint(x: p.x, y: (win.contentView?.frame.height ?? Tab.size.height) - p.y) }

  // WKWebView.mouseMoved is ignored; WebKit listens through the tracking-area owner.
  private func hover(_ p: NSPoint) {
    for area in web.trackingAreas {
      if let o = area.owner as? NSObject, o.responds(to: #selector(NSResponder.mouseMoved(with:))) {
        o.perform(#selector(NSResponder.mouseMoved(with:)), with: mouse(.mouseMoved, p, 0))
      }
    }
  }
  private func move(_ at: Point) {
    win.makeFirstResponder(web)
    hover(windowPoint(at))
  }
  /// Presses, then waits: WebKit holds the mouse-up back while the page is busy with the mouse-down.
  private func tap(_ at: Point, double: Bool) async throws {
    let p = windowPoint(at)
    for n in 1...(double ? 2 : 1) {
      web.mouseDown(with: mouse(.leftMouseDown, p, n))
      web.mouseUp(with: mouse(.leftMouseUp, p, n))
    }
    try await mouseHandled()
  }
  /// Waits until the page has handled every mouse event sent so far.
  private func mouseHandled() async throws {
    let after = Selector(("_doAfterProcessingAllPendingMouseEvents:"))
    guard web.responds(to: after) else { return try await pause(0.05) }
    var handled = false
    let done: @convention(block) () -> Void = { handled = true }
    web.perform(after, with: unsafeBitCast(done, to: AnyObject.self))
    let began = Date()
    while !handled && !crashed && Date().timeIntervalSince(began) < 2 { try await pause(0.005) }
  }
  /// Moves the pointer, lets the page react, measures again and goes there. Presses only if the ref's own document then
  /// says that the pointer is on the element, because the parents' geometry can be anything (rotated, mirrored).
  /// `ready` runs once that check has passed, immediately before the press.
  func click(_ r: Ref, _ op: String, _ at: Point, double: Bool = false, ready: () -> Void = {}) async throws {
    var at = at
    func measure(under: Bool) async throws -> (point: Point, scale: Double) {
      let t = try await target(r, op, scroll: false, under: under)
      guard t.info["x"] != nil else { throw failure("invisible", r, nil) }  // a file input that has just been hidden
      return (t.point, t.info["scale"] as? Double ?? 1)
    }
    for attempt in 1...3 {
      move(at)
      try await rendered()
      at = try await measure(under: false).point
      move(at)
      try await mouseHandled()
      do {
        let now = try await measure(under: true)
        // The page reports whole pixels of its own, which a scaled frame enlarges.
        guard abs(now.point.x - at.x) <= 1 + now.scale, abs(now.point.y - at.y) <= 1 + now.scale else { throw failure("covered", r, "iframe") }
        break
      } catch let e as WispError where attempt < 3 && e.message.contains(" is covered by ") { continue }  // it may just have moved
    }
    ready()
    try await tap(at, double: double)
  }
  /// What a click at this viewport point would reach, followed down through the frames.
  private func isSelect(at point: Point) async throws -> Bool {
    guard var doc = try await mainDoc() else { return false }
    await refreshDocs()
    var p = point
    while true {
      let m = (try? await eval("return __wisp.at(t,x,y)", ["t": doc.token, "x": p.x, "y": p.y], frame: doc.frame)) as? [String: Any] ?? [:]
      if m["select"] as? Bool == true { return true }
      guard let k = m["frame"] as? Int, let x = m["x"] as? Double, let y = m["y"] as? Double,
            let child = docs.first(where: { $0.path == doc.path + [k] }) else { return false }
      doc = child
      p = Point(x: x, y: y)
    }
  }
  private func key(_ type: NSEvent.EventType, _ chars: String, _ code: UInt16, _ mods: NSEvent.ModifierFlags = []) {
    win.makeFirstResponder(web)
    if let e = NSEvent.keyEvent(with: type, location: .zero, modifierFlags: mods, timestamp: ProcessInfo.processInfo.systemUptime,
      windowNumber: win.windowNumber, context: nil, characters: chars, charactersIgnoringModifiers: chars, isARepeat: false, keyCode: code) {
      win.sendEvent(e)
    }
  }
  private func wheel(_ at: Point, dy: Int) {
    let p = windowPoint(at)
    guard let screen = NSScreen.screens.first,
          let cg = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2, wheel1: Int32(clamping: -max(-100_000, min(100_000, dy))), wheel2: 0, wheel3: 0)
    else { return }
    // The event has no window, so WebKit reads this location as window coordinates.
    cg.location = CGPoint(x: p.x, y: screen.frame.height - p.y)
    if let e = NSEvent(cgEvent: cg) { web.scrollWheel(with: e) }
  }

  // MARK: refs

  struct Ref { let text: String; let doc: Doc; let n: Int }

  func ref(_ s: String) throws -> Ref {
    let parts = s.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 2, parts.allSatisfy({ !$0.isEmpty && $0.utf8.allSatisfy { (48...57).contains($0) } }),
          let d = Int(parts[0]), let n = Int(parts[1]) else { throw WispError("malformed ref \"\(s)\"; refs look like 3.12") }
    guard let doc = docs.first(where: { $0.id == d }) else { throw stale(s) }
    return Ref(text: s, doc: doc, n: n)
  }
  private func stale(_ s: String) -> WispError { WispError("stale ref \(s); call read for fresh refs") }

  /// Calls a helper function in the ref's document and turns its error codes into messages.
  @discardableResult
  func helper(_ r: Ref, _ fn: String, _ extra: [String: Any] = [:]) async throws -> [String: Any] {
    try notShown()
    let names = extra.keys.sorted()
    var args = extra
    args["t"] = r.doc.token
    args["n"] = r.n
    let call = "return __wisp.\(fn)(\((["t", "n"] + names.filter { !["op", "scroll", "under"].contains($0) }).joined(separator: ",")))"
    let body = fn == "prep" ? "return __wisp.prep(t,n,op,scroll,under)" : call
    let value: Any
    do { value = try await eval(body, args, frame: r.doc.frame) } catch is EvalTimeout { try healthy(); throw stale(r.text) } catch { try healthy(); throw stale(r.text) }
    let out = value as? [String: Any] ?? [:]
    if let e = out["error"] as? String { throw failure(e, r, out["by"] as? String) }
    return out
  }

  private func failure(_ code: String, _ r: Ref, _ by: String?) -> WispError {
    let e = "element \(r.text)"
    switch code {
    case "stale": return stale(r.text)
    case "select": return WispError("\(e) is a select; use a select step")
    case "file": return WispError("\(e) is a file input; use an upload step")
    case "noteditable": return WispError("\(e) is not editable")
    case "notselect": return WispError("\(e) is not a select")
    case "disabled": return WispError("\(e) is disabled")
    case "invisible": return WispError("\(e) is not visible")
    case "covered":
      let tag = String((by ?? "").prefix(200).filter { "abcdefghijklmnopqrstuvwxyz0123456789-".contains($0) }.prefix(30))
      return WispError("\(e) is covered by another element (\(tag.isEmpty ? "unknown" : tag))")
    case "rejected": return WispError("\(e) rejected that value")
    case "nooption": return WispError("no option matches that value")
    default: return WispError("\(e) failed")
    }
  }

  /// Checks the element, scrolls to it and maps its point up through every parent frame.
  func target(_ r: Ref, _ op: String, scroll first: Bool = true, under: Bool = false) async throws -> (info: [String: Any], point: Point) {
    // Frame indexes shift, so the chain is looked up afresh and confirmed afterwards.
    func path() async throws -> [Int] {
      await refreshDocs()
      try healthy()
      guard let d = docs.first(where: { $0.id == r.doc.id }) else { throw stale(r.text) }
      return d.path
    }
    var chain = [Int]()
    var info = [String: Any](), point = Point(x: 0, y: 0)
    // Scrolling moves things, so measure a second time without scrolling.
    for scroll in first ? [true, false] : [false] {
      chain = try await path()
      if chain.contains(-1) { throw WispError("element \(r.text) is in a frame inside a shadow root; use js with frame=\(r.doc.id)") }
      info = try await helper(r, "prep", ["op": op, "scroll": scroll, "under": under])
      var scale = 1.0
      guard let x = info["x"] as? Double, let y = info["y"] as? Double else { return (info, point) }
      point = Point(x: x, y: y)
      var rest = chain
      while let k = rest.popLast() {
        guard let parent = docs.first(where: { $0.path == rest }) else { throw stale(r.text) }
        let v: Any
        do {
          v = try await eval("return __wisp.mapFrame(t,k,x,y,scroll)", ["t": parent.token, "k": k, "x": point.x, "y": point.y, "scroll": scroll], frame: parent.frame)
        } catch { try healthy(); throw stale(r.text) }
        let m = v as? [String: Any] ?? [:]
        if let e = m["error"] as? String {
          // Coverage only matters for steps that click.
          if e != "covered" || !["press", "select", "scroll", "over"].contains(op) && info["direct"] as? Bool != true { throw failure(e, r, m["by"] as? String) }
          break
        }
        point = Point(x: m["x"] as? Double ?? 0, y: m["y"] as? Double ?? 0)
        scale *= m["k"] as? Double ?? 1
      }
      info["scale"] = scale
    }
    if !chain.isEmpty, try await path() != chain { throw stale(r.text) }
    try notShown()
    return (info, point)
  }

  /// Waits for a rendering update. A wheel event sent before one is lost just after a load,
  /// or overwritten by a programmatic scroll that is still pending.
  private func rendered() async throws {
    _ = try? await eval("await new Promise(r=>{requestAnimationFrame(()=>requestAnimationFrame(r));setTimeout(r,200)})", deadline: 1)
    try healthy()
    try notShown()
  }

  // MARK: steps

  private static func valueLine(_ v: [String: Any]) -> String {
    let s = v["value"] as? String ?? ""
    return v["masked"] as? Bool == true ? "value (filled)" : "value \"\(clean(s, 200).replacingOccurrences(of: "\"", with: "'"))\""
  }

  /// Runs one act step and returns its result line, if it has one.
  func step(_ s: [String: Any]) async throws -> String? {
    let what = s["do"] as! String
    let refText = s["ref"] as? String
    let x = (s["x"] as? NSNumber)?.doubleValue, y = (s["y"] as? NSNumber)?.doubleValue
    switch what {
    case "click":
      let double = s["double"] as? Bool ?? false
      if let refText {
        let r = try ref(refText)
        let t = try await target(r, "click")
        try await click(r, "click", t.point, double: double)
        guard t.info["checkable"] as? Bool == true else { return nil }
        try await pause(0.05)
        // The click may have navigated away, so a missing element is not a failure.
        guard let c = try? await helper(r, "checked") else { return nil }
        return c["on"] as? Bool == true ? "checked" : "unchecked"
      }
      guard let x, let y else { throw WispError("click needs ref, or x and y") }
      guard x >= 0 && x < 1280 && y >= 0 && y < 800 else { throw WispError("x,y is outside the 1280x800 viewport") }
      let at = Point(x: x, y: y)
      move(at)
      try await rendered()
      if try await isSelect(at: at) { throw WispError("x,y is on a select; use a select step with its ref") }
      try notShown()
      try await tap(at, double: double)

    case "type":
      guard let refText, let text = s["text"] as? String else { throw WispError("type needs ref and text") }
      let r = try ref(refText)
      let append = s["append"] as? Bool ?? false
      let t = try await target(r, "type")
      if t.info["direct"] as? Bool == true { return Tab.valueLine(try await helper(r, "setValue", ["text": text])) }
      try await click(r, "type", t.point)
      var focused = false
      for _ in 0..<25 where !focused {
        try await pause(0.02)
        focused = try await helper(r, "focused")["yes"] as? Bool == true
      }
      if !focused { try await helper(r, "focus") }
      guard try await helper(r, "choose", ["append": append])["yes"] as? Bool == true else { throw failure("noteditable", r, nil) }
      try await pause(0.02)  // editors follow the selection through an event of its own
      if !text.isEmpty {
        guard try await helper(r, "insert", ["text": text])["yes"] as? Bool == true else { throw failure("noteditable", r, nil) }
      } else if !append {
        try await only(r) { key($0, "\u{7f}", 51); return true }
      }
      try await pause(0.05)
      guard let v = try? await helper(r, "read") else { return nil }
      if !text.isEmpty && (v["value"] as? String ?? "").isEmpty { throw WispError("element \(r.text) rejected that value") }
      return Tab.valueLine(v)

    case "press":
      guard let name = s["key"] as? String else { throw WispError("press needs key") }
      try await press(name, refText)

    case "scroll":
      let dy = (s["dy"] as? NSNumber)?.intValue
      if let refText {
        let t = try await target(try ref(refText), dy == nil ? "scroll" : "over")
        if let dy {
          try await rendered()
          wheel(t.point, dy: dy)
        }
      } else {
        guard let dy else { throw WispError("scroll needs ref or dy") }
        try await rendered()
        wheel(Point(x: 640, y: 400), dy: dy)
      }

    case "hover":
      guard let refText else { throw WispError("hover needs ref") }
      let t = try await target(try ref(refText), "hover")
      win.makeFirstResponder(web)
      hover(windowPoint(t.point))

    case "select":
      guard let refText, let value = s["value"] as? String else { throw WispError("select needs ref and value") }
      let r = try ref(refText)
      _ = try await target(r, "select")  // never click it: that opens a real menu
      let out = try await helper(r, "select", ["v": value])
      return "selected \"\(clean(out["label"] as? String ?? "", 200).replacingOccurrences(of: "\"", with: "'"))\""

    case "upload":
      guard let refText, let names = s["files"] as? [String] else { throw WispError("upload needs ref and files") }
      let r = try ref(refText)
      let urls = try names.map(resolveUpload)
      let t = try await target(r, "upload")
      let ready = { self.pendingUpload = (urls, r.doc.token) }
      uploadOutcome = nil
      uploadBlocked = false
      defer { pendingUpload = nil }
      if t.info["hiddenFile"] as? Bool == true {
        ready()
        try await helper(r, "click")
      } else {
        try await click(r, "upload", t.point, ready: ready)
      }
      for _ in 0..<100 where uploadOutcome == nil {
        try await pause(0.02)
        guard uploadBlocked else { continue }
        // A chooser that did open is reported before this answer, which clears uploadBlocked. Asking again would then lose its files.
        let asked = try? await eval("return __wisp.asked(t)", ["t": r.doc.token], frame: r.doc.frame, deadline: 1) as? Bool
        if asked == false || !uploadBlocked { continue }
        uploadBlocked = false
        if asked == true { _ = try? await eval("__wisp.reopen(t)", ["t": r.doc.token], frame: r.doc.frame, deadline: 1) }
      }
      guard let outcome = uploadOutcome else { throw WispError("no file chooser opened") }
      if !outcome.isEmpty { throw WispError(outcome) }
      return "files " + names.map { "\"\(clean($0, 200))\"" }.joined(separator: ", ")

    default: break
    }
    return nil
  }

  private func press(_ name: String, _ refText: String?) async throws {
    var rest = Substring(name), mods: NSEvent.ModifierFlags = []
    let prefixes: [(String, NSEvent.ModifierFlags)] = [("Shift+", .shift), ("Control+", .control), ("Alt+", .option), ("Meta+", .command)]
    while let (p, m) = prefixes.first(where: { rest.hasPrefix($0.0) && rest.count > $0.0.count }) {
      rest = rest.dropFirst(p.count)
      mods.insert(m)
    }
    var code: UInt16 = 0, chars = String(rest)
    if let k = namedKeys[chars] {
      (code, chars) = k
      if rest.hasPrefix("Arrow") { mods.formUnion([.function, .numericPad]) }
      if rest == "Tab" && mods.contains(.shift) { chars = "\u{19}" }
    } else {
      guard rest.count == 1, let c = rest.lowercased().first else { throw WispError("unknown key \"\(name)\"") }
      code = ansi[c] ?? 0
      if mods.contains(.shift) { chars = chars.uppercased() }
    }
    if mods.contains(.command) && ["c", "x", "v"].contains(rest.lowercased()) {
      throw WispError("clipboard keys are refused; the clipboard belongs to the user")
    }
    var r: Ref?, need = "yes"
    if let refText {
      r = try ref(refText)
      _ = try await target(r!, "press")
      // What cannot take the focus, such as a plain clickable box, only needs its document to have it.
      if try await helper(r!, "focus")["yes"] as? Bool != true { need = "here" }
    }
    if rest == "ArrowUp" || rest == "ArrowDown" {
      var onSelect = false
      if let r { onSelect = try await helper(r, "isSelect")["yes"] as? Bool == true }
      for d in docs where r == nil && !onSelect {
        onSelect = ((try? await eval("return __wisp.onSelect()", frame: d.frame)) as? [String: Any])?["yes"] as? Bool == true
      }
      if onSelect { throw WispError("arrow keys would open this select; use a select step") }
    }
    let send = { (type: NSEvent.EventType) -> Bool in
      self.win.makeFirstResponder(self.web)
      if mods.contains(.command) && rest.lowercased() == "a" { self.web.selectAll(nil); return false }
      self.key(type, chars, code, mods)
      return true
    }
    if let r { return try await only(r, need, send) }
    try notShown()
    if send(.keyDown) { _ = send(.keyUp) }
  }

  /// Sends a key meant for the ref. WebKit gives it to whatever has the focus when it arrives, so every other document
  /// is told to stop it first.
  private func only(_ r: Ref, _ need: String = "yes", _ send: (NSEvent.EventType) -> Bool) async throws {
    try await keys.take { try await alone(r, need, send) }
  }
  private func alone(_ r: Ref, _ need: String, _ send: (NSEvent.EventType) -> Bool) async throws {
    // A document that is born meanwhile stops keys from its first moment, also if it replaces the ref's.
    let scripts = web.configuration.userContentController, remove = Selector(("_removeUserScript:"))
    let born = WKUserScript(source: "__wisp.hush()", injectionTime: .atDocumentStart, forMainFrameOnly: false, in: Tab.world)
    let removable = scripts.responds(to: remove)
    if removable { scripts.addUserScript(born) }
    let hold = await hush(r.doc.token)
    var problem: Error?, unheard = false
    do {
      guard let hold else { throw WispError("the key was not sent, because a frame on this page is not answering; try again") }
      try await deliver(r, need, hold, &unheard, send)
    } catch { problem = error }
    // The key may still be on its way. A task of its own, so that a cancelled call waits too.
    if unheard { await Task { try? await pause(0.2) }.value }
    if removable { scripts.perform(remove, with: born) }
    var jobs = [Task<Bool, Never>]()
    for t in relatives {  // popups share the scripts
      for f in await t.liveFrames(1) ?? t.docs.map(\.frame) {
        jobs.append(Task { @MainActor in (try? await t.raw("return __wisp.lift()", [:], f, Tab.world, 1)) as? Bool == true })
      }
    }
    for job in jobs where await job.value { problem = failure("noteditable", r, nil) }
    if let problem { throw problem }
  }

  /// `send` says whether the page hears of the key at all.
  private func deliver(_ r: Ref, _ need: String, _ hold: Int, _ unheard: inout Bool, _ send: (NSEvent.EventType) -> Bool) async throws {
    guard try await ask(r, "focused(t,n)", hold)?[need] as? Bool == true else { throw failure("noteditable", r, nil) }
    try notShown()
    unheard = send(.keyDown)
    guard unheard, let now = try await heard(r, "keydown") else { return }
    guard now["last"] as? String != "" else { throw failure("noteditable", r, nil) }
    unheard = false
    // The key may have moved the focus to another frame. Then nobody needs its key-up.
    guard let then = try await ask(r, "heard(t)", hold), hold == 0 || then["here"] as? Bool == true, !shown else { return }
    unheard = send(.keyUp)
    if unheard, try await heard(r, "keyup")?["last"] as? String == "keyup" { unheard = false }
  }
  /// Asks the ref's document where the focus is. WebKit addresses a key to the frame that has the focus when it is sent,
  /// so unless there is no other frame, the page is then kept busy for `hold` ms: the focus cannot move before the key is on its way.
  private func ask(_ r: Ref, _ question: String, _ hold: Int) async throws -> [String: Any]? {
    let args: [String: Any] = ["t": r.doc.token, "n": r.n]
    if hold == 0 { return try? await eval("return __wisp.\(question)", args, frame: r.doc.frame) as? [String: Any] }
    defer { answered = nil }
    return await withCheckedContinuation { c in
      var done = false
      let finish = { (a: [String: Any]?) in if !done { done = true; c.resume(returning: a) } }
      answered = { if $0 == r.doc.token { finish($1) } }
      web.callAsyncJavaScript("__wisp.hold(__wisp.\(question),\(hold))", arguments: args, in: r.doc.frame, in: Tab.world) { _ in finish(nil) }
      DispatchQueue.main.asyncAfter(deadline: .now() + 5) { finish(nil) }
    }
  }
  /// Waits until the ref's document has had that event. Nil if the document is gone, as after a submitted form.
  private func heard(_ r: Ref, _ type: String) async throws -> [String: Any]? {
    var now: [String: Any]?
    for _ in 0..<100 {
      do { now = try await eval("return __wisp.heard(t)", ["t": r.doc.token], frame: r.doc.frame) as? [String: Any] }
      catch { now = nil }
      if now == nil || now?["last"] as? String == type { break }
      try await pause(0.005)
    }
    try healthy()
    return now
  }

  /// Tells every document but the ref's to stop keys, and waits at most 2 seconds until all have confirmed it and no
  /// frame has come or changed since. Returns how long to keep the page busy per key event, or nil to send no key.
  private func hush(_ own: String) async -> Int? {
    let end = Date() + 2
    var last = [String]()
    while end.timeIntervalSinceNow > 0 {
      guard let now = await liveFrames(end.timeIntervalSinceNow) else { break }
      let jobs = now.map { f in
        Task { @MainActor in
          (try? await raw("return window.__wisp ? __wisp.hush(own) : ''", ["own": own], f, Tab.world, max(0, end.timeIntervalSinceNow))) as? String
        }
      }
      var answers = [String]()
      for job in jobs { if let a = await job.value { answers.append(a) } }
      if answers.count == now.count {
        if now.count == 1 { return 0 }
        // Frames that have not loaded, or that are made after this, cannot stop keys. So the focus must not get there for long.
        if answers == last { return 150 }
        last = answers
      } else {
        last = []
        try? await pause(0.05)
      }
    }
    return nil
  }
  /// Every frame of the tab, also those that are still blank or in shadow roots. Nil if WebKit does not say.
  private func liveFrames(_ deadline: Double) async -> [WKFrameInfo?]? {
    let list = Selector(("_frames:"))
    guard web.responds(to: list) else { return docs.count == 1 ? [docs[0].frame] : nil }
    return await withCheckedContinuation { c in
      var done = false
      let finish = { (all: [WKFrameInfo?]?) in if !done { done = true; c.resume(returning: all) } }
      let got: @convention(block) (NSObject?) -> Void = { root in
        var all = [WKFrameInfo?](), next = root.map { [$0] } ?? []
        while let node = next.popLast() {
          guard let info = Tab.hidden(node, "info") as? WKFrameInfo else { return finish(nil) }
          all.append(info)
          next += Tab.hidden(node, "childFrames") as? [NSObject] ?? []
        }
        finish(all.isEmpty ? nil : all)
      }
      web.perform(list, with: unsafeBitCast(got, to: AnyObject.self))
      DispatchQueue.main.asyncAfter(deadline: .now() + deadline) { finish(nil) }
    }
  }
}
