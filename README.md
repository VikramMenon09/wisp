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
process can use a profile at a time. Remove one with `wisp --delete-profile NAME`.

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
- A click is checked again after the pointer arrives, but a hostile page which embeds another site can still race a
  click.
- Pages cannot read your clipboard: `navigator.clipboard.read`, `readText` and every `execCommand` paste
  command are removed.
- `js` can read anything on the page, including password fields. Only `read` and `act` output is masked: password
  fields, visually masked fields, and fields named like a password, card number, security code or one-time code. A secret
  in a shadow root that the page unmasks before Wisp first reads it, or copies into another field, is not recognised.
- Pages can reach localhost and your local network.
- A page's own "Copy" button can overwrite your clipboard after a click.
- TLS errors are never bypassed.
- Recovering a hung page, reporting the committed URL and saving a download that starts inside an iframe rely on private
  WebKit properties and may break in a macOS update.
