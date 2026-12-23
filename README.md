# Wisp

A tiny hidden WebKit browser for AI agents on macOS, driven over MCP (stdio).

## Build

Needs macOS 14 or later and the Command Line Tools (`xcode-select --install`). Xcode is not needed.

```bash
./build.sh            # builds build/wisp
python3 tests/run.py  # tests; run outside a command sandbox
```

## Add to Claude Code

```bash
claude mcp add wisp -- "<path>/build/wisp"
```

## Tools

`open`, `read`, `act`, `screenshot`, `js`, `wait`, `tabs`, `console`, `download`, `window`.

A new tab is private. `session` shares logins between tabs until Wisp exits. `profile` saves them to disk; only one Wisp
process can use a profile at a time. Remove one with `wisp --delete-profile NAME`. Saved data is written when Wisp quits
normally or gets SIGTERM or SIGINT, but `kill -9` can lose the last second of it.

To sign in somewhere, the agent calls `window` with `show: true` and you type the password yourself. While a tab is
shown, every tool on it, and on the tabs that opened it or that it opened, is refused; only `tabs` still lists them. A
tab cannot be shown while `js` is running in one of those tabs, and a shown page cannot close itself until it is hidden.

## File folder

Uploads are read from, and downloads saved to, `~/Wisp`. Set `WISP_DIR` to use another folder. Uploads from outside it
are refused. A download never replaces a file (it gets `-1`, `-2`, ...). Its path and final URL are reported inside the
untrusted-content block, because the website chooses them.

## Limits

- Not supported: `blob:` downloads, full-page screenshots, drag and drop, right-click, PDF text, proxies, HTTP Basic
  sign-in, and clicks in iframes inside shadow roots.
- Viewport is fixed at 1280x800. At most 20 tabs, and 3 open popups per tab. Pages can open popups only after a click
  (or from `js`).
- A click by ref is sent only when the element's own page says that the pointer is on it. In a rotated, mirrored or skewed
  iframe, most clicks are therefore refused as `covered`. So are clicks on something that keeps moving away. A hostile
  page which embeds another site can still move it in the last few milliseconds before the press.
- `type` puts text only into the ref's own page. If another frame takes the focus first, it fails with `is not editable`.
- `press` with a ref, and the delete key of `type` with an empty text, first tell every other frame to stop keys and wait
  up to 2 seconds for all of them to confirm it. If one does not answer, the key is not sent. A frame that has not
  loaded (an advert that never answers, `loading="lazy"`, `javascript:`) cannot stop keys, and does not block them.
- WebKit gives a key to the frame that has the focus when it is sent. So if the page has another frame, Wisp keeps it busy
  for 150 ms per key event (`keydown` and `keyup`). Sending a key took far less in every try, on macOS 27 only. If it
  ever took longer, a hostile page could still catch that key, with a frame that has not loaded or whose document it
  reopened with `document.open()`. There its own listeners come before Wisp's.
- If the ref's page does not report the key, or has gone, the other frames stop keys for 200 ms more. A key that came
  even later could reach any frame.
- A tab and its popups take turns with these keys: a `press` with a ref waits for one that is under way in the other tab.
- A key can also get lost or caught. Then the step fails with `is not editable`, unless the ref's page has gone
  meanwhile: that counts as success, as after a submitted form. If only the `keyup` goes astray, the step succeeds. If a
  key moves the focus to another frame, its `keyup` is not sent.
- `dialog: accept` and `prompt_text` answer only the page or frame that the step acts on. A page that the step opens gets
  its dialogs dismissed.
- `read` stops after 1,000,000 characters in all, or 20,000 elements in one frame, and says so.
- `console` keeps the last 200 messages of at most 1000 characters each, and counts the rest as dropped.
- Pages cannot read your clipboard. `navigator.clipboard.read`, `readText` and every `execCommand` paste command are
  removed, and WebKit is told to refuse them. In a frame that has not loaded yet the functions still exist, but they
  only fail.
- `js` can read anything on the page, including password fields. Only `read` and `act` output is masked: password
  fields, visually masked fields, and fields named like a password, card number, security code or one-time code. A secret
  in a shadow root that the page unmasks before Wisp first reads it, or copies into another field, is not recognised.
- Pages can reach localhost and your local network.
- A page's own "Copy" button can overwrite your clipboard after a click.
- TLS errors are never bypassed.
- A click download is refused if the page reaches the file by going back or forward in history (`history.back()`).
- `js` with `frame` runs only in the document that number was given to. That document can still replace its own content
  with `document.open()`, and code that is already running keeps running if the page changes around it.
- Some features rely on private WebKit properties and may break in a macOS update: recovering a hung page and reporting
  the committed URL. Without WebKit's frame ids, a click inside an iframe can no longer save a download. Without its record
  of who began a navigation, a click download is refused unless its address matches the one the clicked page asked for.
  Without its call to write storage, quitting with a profile waits 0.6 seconds instead.
  Without its report that a click was handled, `act` can return before a busy page has seen the click. Without its document
  ids, every confirm and prompt is dismissed. Without its paste switch, a page can use a frame that has not loaded yet to
  ask for your clipboard; WebKit then shows a Paste menu, which Wisp closes at once, and nothing is read unless Paste is
  chosen.
- WebKit ignores a file chooser that is asked for while another frame's is open. Wisp then asks again, but only for a file
  input that is part of the page. If a script clicks one that was never added to the page, an upload can fail with `no file
  chooser opened`; no other frame gets the file.
