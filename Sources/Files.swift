import CryptoKit
import Foundation
import WebKit

/// Upload/download folder. WISP_DIR, else ~/Wisp; created 0700 on first use.
func wispDir() throws -> String {
  let env = ProcessInfo.processInfo.environment["WISP_DIR"] ?? ""
  var dir = env.isEmpty ? NSHomeDirectory() + "/Wisp" : env
  dir = URL(fileURLWithPath: dir).path
  do {
    try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
  } catch { throw WispError("cannot create the Wisp folder \(dir)") }
  return dir
}

private func real(_ path: String) -> String? {
  guard let p = realpath(path, nil) else { return nil }
  defer { free(p) }
  return String(cString: p)
}

func resolveUpload(_ name: String) throws -> URL {
  let dir = try wispDir()
  guard let root = real(dir) else { throw WispError("cannot create the Wisp folder \(dir)") }
  let path = name.hasPrefix("/") ? name : dir + "/" + name
  let outside = WispError("\"\(name)\" is outside the Wisp folder \(dir)")
  let missing = WispError("no such file \"\(name)\" in \(dir)")
  guard !name.contains("\0") else { throw missing }
  guard let resolved = real(path) else {
    let norm = (path as NSString).standardizingPath
    let inside = [root, dir, (dir as NSString).standardizingPath].contains { norm.hasPrefix($0 + "/") }
    throw inside ? missing : outside
  }
  guard resolved.hasPrefix(root + "/") else { throw outside }
  var st = stat()
  guard stat(resolved, &st) == 0, st.st_mode & S_IFMT == S_IFREG else { throw missing }
  return URL(fileURLWithPath: resolved)
}

func sanitize(_ suggested: String) -> String {
  let ok = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "._- ()"))
  var s = String(String.UnicodeScalarView(suggested.unicodeScalars.map { ok.contains($0) ? $0 : "_" }))
  while let f = s.first, f == "." || f == " " { s.removeFirst() }
  var ext = (s as NSString).pathExtension
  if ext.utf8.count > 20 { ext = "" }
  var base = ext.isEmpty ? s : (s as NSString).deletingPathExtension
  let dot = ext.isEmpty ? "" : "." + ext
  while base.utf16.count + dot.utf16.count > 120 || base.utf8.count + dot.utf8.count > 200 { base.removeLast() }
  s = base + dot
  return s.isEmpty ? "download" : s
}

/// Where a download is written before it gets its name. Unique, so only this call ever removes it.
func temporaryPath() throws -> URL {
  URL(fileURLWithPath: try wispDir() + "/.wisp-" + UUID().uuidString + ".part")
}

/// Renames the finished file to `name`, or name-1, name-2, ... without ever replacing anything.
func publish(_ temporary: URL, as name: String) throws -> URL {
  let dir = temporary.deletingLastPathComponent().path
  let ext = (name as NSString).pathExtension
  let base = ext.isEmpty ? name : (name as NSString).deletingPathExtension
  var candidate = name, n = 0
  while renamex_np(temporary.path, dir + "/" + candidate, UInt32(RENAME_EXCL)) != 0 {
    guard errno == EEXIST else { throw WispError("download failed: cannot save the file") }
    n += 1
    candidate = base + "-\(n)" + (ext.isEmpty ? "" : "." + ext)
  }
  return URL(fileURLWithPath: dir + "/" + candidate)
}

func checkName(_ name: String) throws {
  let ok = name.utf8.count >= 1 && name.utf8.count <= 32
    && name.utf8.allSatisfy { c in (48...57).contains(c) || (65...90).contains(c) || (97...122).contains(c) || c == 45 || c == 95 }
  if !ok { throw WispError("names may use letters, digits, - and _ (1 to 32)") }
}

private var locked = [String: UUID]()

private func lockPath(_ name: String) -> String { NSHomeDirectory() + "/Library/Application Support/Wisp/" + name + ".lock" }

/// Takes the per-profile lock (held until exit) and returns the data store id.
@MainActor func lockProfile(_ name: String) throws -> UUID {
  try checkName(name)
  if let id = locked[name] { return id }
  let path = lockPath(name)
  try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true,
                                           attributes: [.posixPermissions: 0o700])
  while true {
    let fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0o600)
    guard fd >= 0 else { throw WispError("cannot lock profile \"\(name)\"") }
    guard flock(fd, LOCK_EX | LOCK_NB) == 0 else {
      close(fd)
      throw WispError("profile \"\(name)\" is in use by another Wisp process")
    }
    // --delete-profile unlinks the file while holding it, so the lock only counts if the path still names this file.
    var held = stat(), named = stat()
    if fstat(fd, &held) == 0 && stat(path, &named) == 0 && held.st_ino == named.st_ino && held.st_dev == named.st_dev { break }
    close(fd)
  }
  let b = Array(SHA256.hash(data: Data("wisp-profile:\(name)".utf8)))
  let id = UUID(uuid: (b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7], b[8], b[9], b[10], b[11], b[12], b[13], b[14], b[15]))
  locked[name] = id
  return id
}

@MainActor func deleteProfile(_ name: String) async throws {
  let id = try lockProfile(name)
  _ = WKWebsiteDataStore.nonPersistent()  // the static remove() segfaults before WebKit is initialised
  do { try await WKWebsiteDataStore.remove(forIdentifier: id) } catch {
    throw WispError("cannot delete profile \(name): \(error.localizedDescription)")
  }
  unlink(lockPath(name))  // still locked here; the process exits next
}
