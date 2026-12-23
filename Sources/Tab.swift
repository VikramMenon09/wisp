import AppKit
import WebKit

struct WispError: Error {
  let message: String
  var page: String? = nil  // page-derived detail, shown in the untrusted block
  var tail: String? = nil  // full text appended after the error line
  init(_ message: String, page: String? = nil, tail: String? = nil) { self.message = message; self.page = page; self.tail = tail }
}
struct EvalTimeout: Error {}

@MainActor func pause(_ seconds: Double) async throws { try await Task.sleep(nanoseconds: UInt64(seconds * 1e9)) }
func errLog(_ s: String) { FileHandle.standardError.write(Data((s + "\n").utf8)) }

/// Bidi controls and characters that are invisible but still reach the model.
private func isHidden(_ v: UInt32) -> Bool {
  v == 0x061C || v == 0x200B || v == 0x200E || v == 0x200F || (0x202A...0x202E).contains(v)
    || (0x2060...0x2064).contains(v) || (0x2066...0x2069).contains(v) || v == 0xFEFF || (0xE0000...0xE007F).contains(v)
}

/// One line of page-derived text: whitespace collapsed, control characters removed, capped in UTF-16 units.
func clean(_ s: String, _ cap: Int = 1000) -> String {
  var out = String.UnicodeScalarView(), space = false, n = 0
  var scalars = s.unicodeScalars.makeIterator(), looked = 0
  while let u = scalars.next() {
    if looked == cap * 4 { return String(out) + "…" }
    looked += 1
    // isWhitespace covers U+0085, U+2028 and U+2029.
    if u.properties.isWhitespace { space = n > 0; continue }
    if u.value < 32 || (127...159).contains(u.value) || isHidden(u.value) { continue }
    if n + (space ? 1 : 0) + UTF16.width(u) > cap { return String(out) + "…" }
    if space { out.append(" "); n += 1; space = false }
    out.append(u); n += UTF16.width(u)
  }
  return String(out)
}

/// The first `cap` UTF-16 units.
func cut(_ s: String, _ cap: Int) -> String {
  s.utf16.count <= cap ? s : String(decoding: s.utf16.prefix(cap), as: UTF16.self)
}

/// A URL as it may be printed: no user:password, one line, at most 500 units.
func printable(_ url: String) -> String {
  let bare = url.replacingOccurrences(of: "^([A-Za-z][A-Za-z0-9+.-]*:(?:[a-z]+:)?//)[^/?#]*@", with: "$1", options: .regularExpression)
  return cut(clean(bare, 500), 500)
}

func mimeName(_ s: String) -> String {
  let ok = "abcdefghijklmnopqrstuvwxyz0123456789.+/-"
  let out = String(s.prefix(240).lowercased().filter { ok.contains($0) }.prefix(60))
  return out.isEmpty ? "unknown" : out
}

/// Borderless off-screen window that tells WebKit it is visible and key.
final class HiddenWindow: NSWindow {
  override var occlusionState: NSWindow.OcclusionState { [.visible] }
  override var isKeyWindow: Bool { true }
  override var isMainWindow: Bool { true }
  override var backingScaleFactor: CGFloat { 1 }
  override var canBecomeKey: Bool { true }
  override func constrainFrameRect(_ r: NSRect, to s: NSScreen?) -> NSRect { r }
}

struct Doc { let id: Int; let token: String; var path: [Int]; let frame: WKFrameInfo? }

@MainActor final class DownloadJob {
  var download: WKDownload?, dest: URL?, name = "", mime = "", from = "", error: String?, done = false  // dest is our temporary file
  // For a click only, as Tab.key names. Both stay empty until the press, and always for a URL that Wisp fetches itself.
  var starters = Set<String>()  // frames whose current document may start the download
  var targets = [String: String]()  // frames whose latest navigation a starter began, and its URL
  var landing = Set<String>()  // frames about to show a document that a starter's navigation led to
  var accepted: NSObject?  // the one navigation action or response that was let through
}

/// Receives the helper's messages for every tab. No page-world code can reach it.
@MainActor final class Router: NSObject, WKScriptMessageHandler {
  static let shared = Router()
  func userContentController(_ u: WKUserContentController, didReceive m: WKScriptMessage) {
    guard let w = m.webView, let tab = Tab.byView[ObjectIdentifier(w)], let body = m.body as? [String: Any] else { return }
    if let token = body["token"] as? String, let path = body["path"] as? [Int] {
      tab.register(token, path, body["persisted"] as? Bool ?? false, m.frameInfo)
    } else if let answer = body["answer"] as? [String: Any], let token = body["token"] as? String {
      tab.answered?(token, answer)
    } else if let lines = body["lines"] as? [[String]] {
      tab.console += lines  // cleaned only when they are shown
      let extra = max(0, tab.console.count - 200)
      tab.console.removeFirst(extra)
      tab.dropped += extra + (body["dropped"] as? Int ?? 0)
    }
  }
}

/// Lets one caller in at a time. Those who wait get in when the one before is done, cancelled or failed.
@MainActor final class Turn {
  private var busy = false, queue = [CheckedContinuation<Void, Never>]()
  func take<T>(_ body: () async throws -> T) async throws -> T {
    if busy { await withCheckedContinuation { queue.append($0) } } else { busy = true }
    defer { if queue.isEmpty { busy = false } else { queue.removeFirst().resume() } }
    try Task.checkCancellation()
    return try await body()
  }
}

@MainActor final class Tab: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, NSWindowDelegate {
  static let world = WKContentWorld.world(name: "wisp")
  static let size = NSSize(width: 1280, height: 800)
  static var all = [String: Tab]()
  static var byView = [ObjectIdentifier: Tab]()
  static var count = 0, docCount = 0, familyCount = 0

  enum Phase { case idle, requested, provisional, committed, finished, failed }

  let id: String, web: WKWebView, window: HiddenWindow
  var shared = ""  // " session=x" or " profile=x"
  var popupOf: String?
  weak var opener: Tab?
  var family = 0  // shared by a tab and every popup that descends from it
  var scripts = 0  // js calls in flight
  private var closeWanted = false  // the page closed itself while shown
  private(set) var shownWindow: NSWindow?
  var shown: Bool { shownWindow != nil }

  var docs = [Doc]()
  var answered: ((String, [String: Any]) -> Void)?  // takes what __wisp.hold() says
  private var saved = [(token: String, docs: [Doc])]()

  var phase = Phase.idle, navSeq = 0, hasCommitted = false
  private var current: WKNavigation?, navError: NSError?, commitTime = Date()
  var status: Int?, mime = "text/html"
  private var nextStatus: Int?, nextMime = "text/html"
  private var refusal: String?  // why a navigation was cancelled by policy

  var crashed = false, hung = false
  private var killing = false, lastPid: Int32 = 0

  var console = [[String]](), dropped = 0  // [level, text]
  private var events = [String](), eventPage = [String]()
  var dialogAccept = false, promptText: String?
  var dialogFrame: WKFrameInfo?  // of the document the current step acts on; only its dialogs get those answers
  var pendingUpload: (files: [URL], doc: String)?, uploadOutcome: String?  // doc is the token of the ref's document
  var uploadBlocked = false  // another frame's chooser was open, and WebKit drops any that is asked for meanwhile
  var job: DownloadJob?

  private let turn = Turn()
  private(set) var keys = Turn()  // one for a tab and its popups: they share scripts, and lifting the stop reaches them all

  static func configuration(_ store: WKWebsiteDataStore) -> WKWebViewConfiguration {
    let c = WKWebViewConfiguration()
    c.websiteDataStore = store
    c.preferences.inactiveSchedulingPolicy = .none
    c.mediaTypesRequiringUserActionForPlayback = .all
    c.preferences.javaScriptCanOpenWindowsAutomatically = false
    // clipboardJS does not run in the blank document that a frame shows before its first load, so WebKit itself refuses too.
    let set = Selector(("_setEnabled:forFeature:")), list = Selector(("_features"))
    if c.preferences.responds(to: set), WKPreferences.responds(to: list),
       let all = (WKPreferences.self as AnyObject).perform(list)?.takeUnretainedValue() as? [NSObject],
       let paste = all.first(where: { hidden($0, "key") as? String == "DOMPasteAccessRequestsEnabled" }) {
      typealias Set = @convention(c) (NSObject, Selector, Bool, NSObject) -> Void
      unsafeBitCast(c.preferences.method(for: set), to: Set.self)(c.preferences, set, false, paste)
    }
    let major = ProcessInfo.processInfo.operatingSystemVersion.majorVersion
    c.applicationNameForUserAgent = "Version/\(major >= 26 ? major : major + 3) Safari/605.1.15 Wisp/1.0"
    let u = c.userContentController
    u.add(Router.shared, contentWorld: world, name: "wisp")
    u.addUserScript(WKUserScript(source: helperJS, injectionTime: .atDocumentStart, forMainFrameOnly: false, in: world))
    u.addUserScript(WKUserScript(source: identityJS, injectionTime: .atDocumentStart, forMainFrameOnly: false, in: .page))
    u.addUserScript(WKUserScript(source: clipboardJS, injectionTime: .atDocumentStart, forMainFrameOnly: false, in: .page))
    u.addUserScript(WKUserScript(source: consoleJS, injectionTime: .atDocumentStart, forMainFrameOnly: false, in: .page))
    return c
  }

  init(_ config: WKWebViewConfiguration) {
    Tab.count += 1
    id = "t\(Tab.count)"
    Tab.familyCount += 1
    family = Tab.familyCount
    let frame = NSRect(origin: .zero, size: Tab.size)
    web = WKWebView(frame: frame, configuration: config)
    window = HiddenWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
    super.init()
    window.isReleasedWhenClosed = false
    window.ignoresMouseEvents = true
    window.isExcludedFromWindowsMenu = true
    window.canHide = false  // NSApp.hide() after a shown tab must not hide the other tabs
    window.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
    window.contentView = web
    window.setFrameOrigin(NSPoint(x: -20000, y: -20000))
    window.orderBack(nil)
    NotificationCenter.default.post(name: NSWindow.didBecomeKeyNotification, object: window)
    web.navigationDelegate = self
    web.uiDelegate = self
    Tab.all[id] = self
    Tab.byView[ObjectIdentifier(web)] = self
  }

  /// Throws, with the tab still open, if it was put on the user's screen meanwhile.
  func close(byPage: Bool = false) async throws {
    if !hung && web.configuration.websiteDataStore.isPersistent { await delivered() }  // a profile's data must outlive the tab
    if hung { _ = await killProcess() }
    guard Tab.all[id] != nil else { return }
    if shown || !byPage { try notShown() }
    hide()
    Tab.all[id] = nil
    Tab.byView[ObjectIdentifier(web)] = nil
    web.stopLoading()
    web.navigationDelegate = nil
    web.uiDelegate = nil
    window.contentView = nil
    window.close()
  }

  func exclusive<T>(_ body: () async throws -> T) async throws -> T { try await turn.take(body) }

  // MARK: events

  func event(_ line: String, _ detail: String? = nil) {
    if events.count < 50 { events.append(line) }
    if let detail, eventPage.count < 50 { eventPage.append(detail) }
  }
  func dropEvent(_ line: String) { if let i = events.lastIndex(of: line) { events.remove(at: i) } }
  func takeEvents() -> (lines: [String], page: [String]) {
    defer { events = []; eventPage = [] }
    return (events, eventPage)
  }

  // MARK: evaluation

  func register(_ token: String, _ path: [Int], _ persisted: Bool, _ frame: WKFrameInfo) {
    // The permission to start a download belongs to a document. A new popup starts out blank.
    if let j = armed, let at = Tab.key(frame), !docs.contains(where: { $0.token == token }),
       j.landing.remove(at) == nil, !(docs.isEmpty && path.isEmpty && frame.request.url?.absoluteString == "about:blank") { j.starters.remove(at) }
    if path.isEmpty {
      guard frame.isMainFrame else { return }
      let old = docs.first { $0.path.isEmpty }
      if old?.token == token { return }
      if let old {
        saved.append((old.token, docs))
        if saved.count > 10 { saved.removeFirst() }
      }
      if persisted, let i = saved.lastIndex(where: { $0.token == token }) {
        docs = saved.remove(at: i).docs
        return
      }
      Tab.docCount += 1
      docs = [Doc(id: Tab.docCount, token: token, path: path, frame: frame)]
    } else {
      // Paths shift as frames come and go, so only refreshDocs() removes a document.
      guard docs.count < 1000, !docs.contains(where: { $0.token == token }) else { return }
      Tab.docCount += 1
      docs.append(Doc(id: Tab.docCount, token: token, path: path, frame: frame))
      if docs.count % 200 == 0 { Task { await refreshDocs() } }
    }
  }

  /// Fetches the console lines that the pages have not sent yet.
  func spill() async {
    let jobs = docs.map { d in Task { @MainActor in _ = try? await raw("__wisp.spill(t)", ["t": d.token], d.frame, Tab.world, 1) } }
    for job in jobs { await job.value }
  }

  /// Every frame says where it is now. Those that are gone or show another document are forgotten.
  func refreshDocs() async {
    let frames = docs.filter { !$0.path.isEmpty }
    let jobs = frames.map { d in
      Task { @MainActor () -> [Int]? in
        do { return try await raw("return __wisp.where(t)", ["t": d.token], d.frame, Tab.world, 1) as? [Int] }
        catch is EvalTimeout { return [-2] }  // alive for all we know, but no chain goes through it
        catch { return nil }
      }
    }
    for (d, job) in zip(frames, jobs) {
      let path = await job.value
      guard let i = docs.firstIndex(where: { $0.id == d.id }) else { continue }
      if let path { docs[i].path = path } else { docs.remove(at: i) }
    }
  }

  /// Races a deadline: evaluating can hang forever on a hung page or a cached frame.
  func raw(_ body: String, _ args: [String: Any], _ frame: WKFrameInfo?, _ world: WKContentWorld, _ deadline: Double) async throws -> Any {
    try await withCheckedThrowingContinuation { (c: CheckedContinuation<Any, Error>) in
      var done = false
      let timer = DispatchWorkItem { if !done { done = true; c.resume(throwing: EvalTimeout()) } }
      DispatchQueue.main.asyncAfter(deadline: .now() + deadline, execute: timer)
      web.callAsyncJavaScript(body, arguments: args, in: frame, in: world) { result in
        if done { return }
        done = true
        timer.cancel()
        c.resume(with: result)
      }
    }
  }

  func eval(_ body: String, _ args: [String: Any] = [:], frame: WKFrameInfo? = nil,
            world: WKContentWorld? = nil, deadline: Double = 5) async throws -> Any {
    do { return try await raw(body, args, frame, world ?? Tab.world, deadline) } catch is EvalTimeout {
      if !(await responds()) { hung = true }
      throw EvalTimeout()
    }
  }

  /// Returns once everything the page has stored so far has reached WebKit's network process. Page storage and
  /// IndexedDB share one channel, so an answer to this question comes after them.
  func delivered() async { _ = try? await raw("return (await indexedDB.databases()).length", [:], nil, Tab.world, 1) }

  /// The title now. WebKit sends web.title in a page task of its own, which can run after didFinish, so the page is asked first.
  func title() async -> String {
    let own = try? await raw("return __wisp.title()", [:], nil, Tab.world, 1) as? String
    return clean((own ?? "").isEmpty ? web.title ?? "" : own!, 300)
  }

  func responds() async -> Bool {
    do { _ = try await raw("return 1", [:], nil, Tab.world, 2); return true } catch { return false }
  }

  /// The current main document, as the page itself reports it.
  func mainDoc() async throws -> Doc? {
    var token = ""
    do { token = try await eval("return __wisp.token") as? String ?? "" } catch is EvalTimeout { try healthy(); return nil } catch { return nil }
    if let d = docs.first(where: { $0.path.isEmpty }), d.token == token { return d }
    try await pause(0.1)
    if let d = docs.first(where: { $0.path.isEmpty }), d.token == token { return d }
    Tab.docCount += 1
    let d = Doc(id: Tab.docCount, token: token, path: [], frame: nil)
    docs = [d]
    return d
  }

  // MARK: state

  func healthy() throws {
    if crashed { throw WispError("page crashed; open a URL in this tab to restart it") }
    if hung { throw WispError("page is not responding; open a URL in this tab to restart it") }
  }
  var relatives: [Tab] { Tab.all.values.filter { $0.family == family } }
  /// Refuses while any tab of this family is on the user's screen. Call again after every wait.
  func notShown() throws {
    if let s = shown ? self : relatives.first(where: \.shown) { throw WispError("tab \(s.id) is shown to the user; hide it with window first") }
  }

  func ready() async throws {
    try healthy()
    let start = Date()
    while !hasCommitted && phase != .failed && Date().timeIntervalSince(start) < 10 { try await pause(0.02); try healthy() }
  }

  var loading: Bool { phase == .requested || phase == .provisional || phase == .committed }
  /// The document on screen. web.url already names a navigation that has not committed.
  var committedURL: URL? {
    web.responds(to: Selector(("_committedURL"))) ? web.value(forKey: "_committedURL") as? URL : web.backForwardList.currentItem?.url
  }
  var url: String { printable(committedURL?.absoluteString ?? "about:blank") }
  var stateLine: String {
    var s = "tab=\(id) status=\(status.map(String.init) ?? "-") url=\(url)"
    if mime != "text/html" { s += " type=\(mime)" }
    if loading { s += " loading" }
    return s
  }

  // MARK: loading

  private func loadError(_ e: NSError) -> WispError {
    if let r = refusal { refusal = nil; return WispError(r) }
    if e.domain == NSURLErrorDomain && (-1206 ... -1200).contains(e.code) {
      let why = (-1204 ... -1201).contains(e.code) ? "certificate not trusted" : "secure connection failed"
      return WispError("TLS error: NSURLErrorDomain \(e.code): \(why); Wisp does not bypass this")
    }
    return WispError("load failed: \(e.domain) \(e.code): \(e.localizedDescription)")
  }

  func load(_ target: URL?, _ start: () -> WKNavigation?, timeout: Double) async throws {
    phase = .requested
    navError = nil
    refusal = nil
    current = start()
    let began = Date()
    while true {
      try await pause(0.02)
      try healthy()
      let t = Date().timeIntervalSince(began)
      switch phase {
      case .finished, .idle: return
      case .failed: throw loadError(navError ?? NSError(domain: NSURLErrorDomain, code: -999))
      case .committed: if Date().timeIntervalSince(commitTime) >= 5 || t >= timeout { return }
      case .requested:
        // A fragment-only or same-document history change starts no navigation.
        if t >= 0.3 && !web.isLoading && web.url?.absoluteString == target?.absoluteString { phase = .finished; return }
        fallthrough
      case .provisional:
        if t >= timeout {
          web.stopLoading()
          phase = .failed
          throw WispError("timed out after \(Int(timeout))s waiting for a response")
        }
      }
    }
  }

  /// After an input step: let a navigation it started get as far as `open` would.
  func settle(since seq: Int) async throws {
    guard navSeq != seq || phase == .provisional else { return }
    let began = Date()
    while (phase == .provisional || (phase == .committed && Date().timeIntervalSince(commitTime) < 5))
      && Date().timeIntervalSince(began) < 10 && !crashed { try await pause(0.02) }
  }

  // MARK: hung and crashed

  private var pid: Int32 {
    web.responds(to: Selector(("_webProcessIdentifier"))) ? (web.value(forKey: "_webProcessIdentifier") as? NSNumber)?.int32Value ?? 0 : 0
  }

  /// Kills this tab's WebContent process, and only after proving the pid is one.
  func killProcess() async -> Bool {
    let p = pid
    if p == 0 && web.responds(to: Selector(("_webProcessIdentifier"))) { return true }  // already gone
    var path = [CChar](repeating: 0, count: 4096)
    guard p > 1, proc_pidpath(p, &path, UInt32(path.count)) > 0,
          String(cString: path).contains("com.apple.WebKit.WebContent") else { return false }
    killing = true
    kill(p, SIGKILL)
    let began = Date()
    while killing && Date().timeIntervalSince(began) < 1 { try? await pause(0.02) }
    killing = false
    return true
  }

  /// Makes a hung or crashed tab loadable again.
  func recover() async throws {
    if !hung && !crashed && hasCommitted {
      if !(await responds()) { hung = true }
      try notShown()
    }
    if hung {
      guard await killProcess() else { throw WispError("page is not responding; close this tab") }
      hung = false
    }
    crashed = false
  }

  func webViewWebContentProcessDidTerminate(_ w: WKWebView) {
    docs = []
    saved = []
    if killing { killing = false; return }
    crashed = true
    hung = false
    phase = .failed
    event("page crashed")
  }

  // MARK: navigation delegate

  private static func schemeName(_ url: URL?) -> String {
    let ok = "abcdefghijklmnopqrstuvwxyz0123456789+.-"
    return String((url?.scheme ?? "").lowercased().filter { ok.contains($0) }.prefix(20))
  }
  // Private "allow without trying app link": a link must not open a native app.
  private static let allow = WKNavigationActionPolicy(rawValue: WKNavigationActionPolicy.allow.rawValue + 2)!

  private var armed: DownloadJob? { job ?? opener?.job }

  /// Names a frame. A main frame goes by its tab, because WebKit renumbers it when it changes process.
  /// Subframes need WebKit's private frame id; without one they get no name, so they cannot start a download.
  static func key(_ frame: Any?) -> String? {
    guard let f = frame as? WKFrameInfo else { return nil }
    if f.isMainFrame { return f.webView.flatMap { byView[ObjectIdentifier($0)]?.id } }
    return (hidden(f, "_handle").flatMap { hidden($0, "frameID") } as? NSNumber).map { "frame \($0)" }
  }
  /// Whether both name the same document, or nil if WebKit does not say.
  private static func same(_ a: WKFrameInfo?, _ b: WKFrameInfo?) -> Bool? {
    guard let a, let b, let x = hidden(a, "_documentIdentifier") as? NSUUID, let y = hidden(b, "_documentIdentifier") as? NSUUID else { return nil }
    return x == y
  }
  private static func bare(_ url: URL?) -> String { url?.absoluteString.split(separator: "#").first.map(String.init) ?? "" }
  static func hidden(_ o: Any, _ name: String) -> Any? {
    guard let o = o as? NSObject, o.responds(to: Selector((name))) else { return nil }
    return o.value(forKey: name)
  }

  func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
    let main = a.targetFrame?.isMainFrame ?? true
    let url = a.request.url
    let scheme = Tab.schemeName(url)
    // sourceFrame can be nil although WebKit declares it nonnull.
    let mine = Tab.key(a.value(forKey: "sourceFrame")).map { armed?.starters.contains($0) == true } ?? false
    if a.shouldPerformDownload {
      if let j = armed, mine, j.accepted == nil, scheme != "blob" {
        j.accepted = a
        return decisionHandler(.download)
      }
      event("download blocked; use the download tool")
      return decisionHandler(.cancel)
    }
    if let j = armed, let to = Tab.key(a.targetFrame) {
      // WebKit names the frame itself as the source of a history move, whoever made it, so that gives no permission.
      if mine && a.navigationType != .backForward { j.targets[to] = Tab.bare(url) } else { j.targets[to] = nil; j.landing.remove(to) }
    }
    let s = url?.absoluteString ?? ""
    var ok = ["http", "https", "blob", "javascript"].contains(scheme) || s == "about:blank" || s.hasPrefix("about:blank#") || s.hasPrefix("about:blank?")
    if !main { ok = ok || scheme == "data" || s == "about:srcdoc" }
    if ok { return decisionHandler(Tab.allow) }
    if main {
      event("navigation blocked: \(scheme)")
      if phase == .requested || phase == .provisional { refusal = "blocked scheme \"\(scheme)\"; only http and https are allowed" }
    }
    decisionHandler(.cancel)
  }

  func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
    let http = r.response as? HTTPURLResponse
    let attachment = http?.value(forHTTPHeaderField: "Content-Disposition")?.trimmingCharacters(in: .whitespaces).lowercased().hasPrefix("attachment") ?? false
    let to = r.isForMainFrame ? id : Tab.key(Tab.hidden(r, "_frame"))
    var mine = false
    if let j = armed, let to, let asked = j.targets[to] {
      // An older navigation of the same frame can still answer. Without WebKit's word on who began this one, the address must match.
      if let from = Tab.hidden(r, "_navigationInitiatingFrame") { mine = Tab.key(from).map(j.starters.contains) == true }
      else { mine = asked == Tab.bare(r.response.url) }
    }
    if !r.canShowMIMEType || (r.isForMainFrame && attachment) {
      if let j = armed, mine, j.accepted == nil, r.response.url?.scheme != "blob" {
        j.accepted = r
        return decisionHandler(.download)
      }
      if r.isForMainFrame || armed != nil { event("download blocked; use the download tool") }
      if r.isForMainFrame {
        refusal = "this URL is a download; use the download tool"
      }
      return decisionHandler(.cancel)
    }
    if r.isForMainFrame {
      nextStatus = http?.statusCode
      nextMime = mimeName(r.response.mimeType ?? "text/html")
    }
    if let j = armed, let to { if mine { j.landing.insert(to) } else { j.landing.remove(to) } }
    decisionHandler(.allow)
  }

  func webView(_ w: WKWebView, didReceive challenge: URLAuthenticationChallenge,
               completionHandler: @escaping @MainActor (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
    let m = challenge.protectionSpace.authenticationMethod
    if m == NSURLAuthenticationMethodServerTrust || m == NSURLAuthenticationMethodClientCertificate {
      completionHandler(.performDefaultHandling, nil)
    } else {
      completionHandler(.cancelAuthenticationChallenge, nil)
    }
  }
  func webView(_ w: WKWebView, authenticationChallenge c: URLAuthenticationChallenge, shouldAllowDeprecatedTLS d: @escaping @MainActor (Bool) -> Void) { d(false) }

  func webView(_ w: WKWebView, didStartProvisionalNavigation n: WKNavigation!) {
    current = n
    navSeq += 1
    navError = nil
    phase = .provisional
    nextStatus = nil
    nextMime = "text/html"
  }
  func webView(_ w: WKWebView, didCommit n: WKNavigation!) {
    current = n
    phase = .committed
    commitTime = Date()
    hasCommitted = true
    status = nextStatus
    mime = nextMime
    nextStatus = nil
    nextMime = "text/html"
    refusal = nil
    if pid != lastPid { lastPid = pid; errLog("wisp: tab \(id) pid \(lastPid)") }
    retitle()
  }
  func webView(_ w: WKWebView, didFinish n: WKNavigation!) { if n === current { phase = .finished } }
  func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { failed(n, e) }
  func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { failed(n, e) }
  private func failed(_ n: WKNavigation!, _ e: Error) {
    guard n === current else { return }  // superseded by a newer navigation
    navError = e as NSError
    phase = .failed
  }

  func webView(_ w: WKWebView, navigationAction: WKNavigationAction, didBecome d: WKDownload) { adopt(d, accepted: navigationAction) }
  func webView(_ w: WKWebView, navigationResponse: WKNavigationResponse, didBecome d: WKDownload) { adopt(d, accepted: navigationResponse) }

  // MARK: downloads

  private func adopt(_ d: WKDownload, accepted: NSObject) { adopt(d, armed?.accepted === accepted ? armed : nil) }
  func adopt(_ d: WKDownload, _ j: DownloadJob?) {
    guard let j, j === armed, j.download == nil else { d.cancel { _ in }; return }
    j.download = d
    d.delegate = self
  }
  private func job(_ d: WKDownload) -> DownloadJob? { [job, opener?.job].compactMap { $0 }.first { $0.download === d } }

  func download(_ d: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                completionHandler: @escaping @MainActor (URL?) -> Void) {
    guard let j = job(d) else { return completionHandler(nil) }
    if let http = response as? HTTPURLResponse, http.statusCode >= 400 {
      j.error = "download failed: HTTP \(http.statusCode)"
      return completionHandler(nil)
    }
    j.mime = mimeName(response.mimeType ?? "application/octet-stream")
    j.name = sanitize(suggestedFilename)
    j.from = printable(response.url?.absoluteString ?? "")
    do {
      j.dest = try temporaryPath()
      completionHandler(j.dest)
    } catch {
      j.error = "download failed: \((error as? WispError)?.message ?? "no destination")"
      completionHandler(nil)
    }
  }
  func downloadDidFinish(_ d: WKDownload) { job(d)?.done = true }
  func download(_ d: WKDownload, didFailWithError error: Error, resumeData: Data?) {
    guard let j = job(d), j.error == nil else { return }
    let e = error as NSError
    j.error = "download failed: \(e.domain) \(e.code): \(e.localizedDescription)"
  }

  // MARK: UI delegate

  func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
    if Tab.all.count >= 20 { event("popup blocked: too many tabs"); return nil }
    if Tab.all.values.filter({ $0.popupOf == id }).count >= 3 { event("popup blocked: too many popups"); return nil }
    let t = Tab(c)  // shares this tab's content controller and data store
    t.family = family
    t.keys = keys
    t.popupOf = id
    t.opener = self
    t.shared = shared
    if let j = job, let from = Tab.key(a.value(forKey: "sourceFrame")), j.starters.contains(from) { j.starters.insert(t.id) }
    event("popup: \(t.id)")
    return t.web
  }
  func webViewDidClose(_ w: WKWebView) { closeWanted = true; closeForPage() }
  private func closeForPage() { if !shown { Task { try? await close(byPage: true) } } }  // if shown, hide() asks again

  // Dialogs are answered at once so they can never block the page.
  func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
               completionHandler: @escaping @MainActor () -> Void) {
    event("dialog alert -> ok", "dialog alert: \(clean(m))")
    completionHandler()
  }
  func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
               completionHandler: @escaping @MainActor (Bool) -> Void) {
    let yes = dialogAccept && Tab.same(f, dialogFrame) == true
    event("dialog confirm -> \(yes ? "accepted" : "dismissed")", "dialog confirm: \(clean(m))")
    completionHandler(yes)
  }
  func webView(_ w: WKWebView, runJavaScriptTextInputPanelWithPrompt p: String, defaultText: String?, initiatedByFrame f: WKFrameInfo,
               completionHandler: @escaping @MainActor (String?) -> Void) {
    let yes = dialogAccept && Tab.same(f, dialogFrame) == true
    event("dialog prompt -> \(yes ? "accepted" : "dismissed")", "dialog prompt: \(clean(p))")
    completionHandler(yes ? promptText ?? defaultText ?? "" : nil)
  }
  func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo,
               completionHandler: @escaping @MainActor ([URL]?) -> Void) {
    let other = "file chooser dismissed; another frame opened it"
    guard let doc = pendingUpload?.doc else {
      event(Tab.all.values.contains { $0.pendingUpload != nil } ? other : "file chooser dismissed; use an upload step")
      return completionHandler(nil)
    }
    uploadBlocked = false
    Task {
      // The asking frame must hold the ref's own document. The token is exact, so origins need no comparing.
      let holds = try? await raw("return __wisp.where(t)", ["t": doc], f, Tab.world, 1) as? [Int]
      guard holds != nil, let files = pendingUpload?.files, pendingUpload?.doc == doc else {
        uploadBlocked = true
        event(other)
        return completionHandler(nil)
      }
      pendingUpload = nil
      if files.count > 1 && !p.allowsMultipleSelection {
        uploadOutcome = "this input accepts one file"
        return completionHandler(nil)
      }
      uploadOutcome = ""
      completionHandler(files)
    }
  }
  func webView(_ w: WKWebView, requestMediaCapturePermissionFor o: WKSecurityOrigin, initiatedByFrame f: WKFrameInfo, type: WKMediaCaptureType,
               decisionHandler: @escaping @MainActor (WKPermissionDecision) -> Void) { decisionHandler(.deny) }

  // MARK: show and hide

  private func retitle() {
    guard let v = shownWindow else { return }
    let u = committedURL
    var host = u?.host ?? ""
    if host.contains(":") { host = "[\(host)]" }
    if let p = u?.port, p != (u?.scheme == "https" ? 443 : 80) { host += ":\(p)" }
    v.title = "\(u?.scheme ?? "about")://\(host) - Wisp, opened by an AI agent"
  }

  func show() {
    if let v = shownWindow { v.makeKeyAndOrderFront(nil); return }
    NSApp.setActivationPolicy(.regular)
    if NSApp.mainMenu == nil { NSApp.mainMenu = Tab.menu() }  // without Edit, pasting a password fails
    let v = NSWindow(contentRect: NSRect(origin: .zero, size: Tab.size), styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    v.isReleasedWhenClosed = false
    v.delegate = self
    window.contentView = nil
    v.contentView = web
    shownWindow = v
    retitle()
    v.center()
    v.makeKeyAndOrderFront(nil)
    NSApp.activate(ignoringOtherApps: true)
  }

  func hide() {
    guard let v = shownWindow else { return }
    shownWindow = nil
    v.delegate = nil
    v.contentView = nil
    window.contentView = web
    web.frame = NSRect(origin: .zero, size: Tab.size)
    v.orderOut(nil)
    if closeWanted { closeForPage() }
    NSApp.hide(nil)
    DispatchQueue.main.async { MainActor.assumeIsolated { if !Tab.all.values.contains(where: \.shown) { NSApp.setActivationPolicy(.prohibited) } } }
  }

  func windowShouldClose(_ sender: NSWindow) -> Bool { hide(); return false }

  private static func menu() -> NSMenu {
    let main = NSMenu()
    func add(_ title: String, _ items: [(String, Selector, String)]) {
      let sub = NSMenu(title: title)
      for (t, a, k) in items { sub.addItem(withTitle: t, action: a, keyEquivalent: k) }
      let item = NSMenuItem()
      item.submenu = sub
      main.addItem(item)
    }
    add("Wisp", [("Close", #selector(NSWindow.performClose(_:)), "w")])
    add("Edit", [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"),
                 ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
    return main
  }
}
