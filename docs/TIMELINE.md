# Pinwall timeline

A running log of what changed and why, including approaches that were tried and dropped.
Newest first. **Read this before starting new work on Pinwall**, especially anything about
other platforms.

---

## 2026-12-17 · ChromeOS version removed

**What:** Removed the `chromeos/` Chrome extension, the Chromebook download, the
ChromeOS packaging step in the release workflow, and the ChromeOS parts of the README and
privacy policy. Pinwall is Windows-only again.

**Why:** Chrome extensions can no longer change the ChromeOS wallpaper. Google restricted
the `chrome.wallpaper` API to its own component extensions in **Chrome 156** (2026). On a
real Chromebook running ChromeOS 158, the API was `undefined` in both the service worker and
the popup (`os=cros`, "wallpaper API: missing"). Chromium's
`chrome/common/extensions/api/_permission_features.json` lists the `wallpaper` permission
up to tag 156.0.8078.0 and not at 158.0.8127.0. Chrome's public docs still described the
API at the time, which is why this route looked viable.

**Recovering the code:** the full extension is in commit `531bb2f` (version 1.0.1), under
`chromeos/`:

```
git checkout 531bb2f -- chromeos
```

It works as a collage maker: it reads the board with the browser's Pinterest sign-in,
renders the same masonry layout (JavaScript port of `engine.py` in `chromeos/layout.js`),
and offers a "Download wallpaper image" button. It just can't set the wallpaper itself.

**Chrome Web Store:** a listing was submitted on 2026-12-16 (developer account under the
owner's Gmail) with version 1.0.0. It was left in review, expected to be rejected; don't
resubmit it as an automatic-wallpaper extension.

**Ideas not tried yet:**
- An **Android app** using `WallpaperManager`. Chromebooks run Play Store apps, and ChromeOS
  historically synced wallpapers set by Android apps (ARC wallpaper handler). Untested
  whether this still works on ChromeOS 156+. Build a tiny test app before anything else.
- **Googlebook OS** (Google's Android-based laptops, 2026) doesn't support ChromeOS-only
  extension APIs at all, so an Android app is also the only likely route there.
- A **manual** ChromeOS flow (download the collage, then Files → Set as wallpaper) works today
  but doesn't update on its own.

## 2026-12-16 · ChromeOS version tried (commits `6429ec1`, `9f55719`, `531bb2f`)

- Built Pinwall as a Manifest V3 Chrome extension so it could run on Chromebooks: same
  layout rules (columns end flush, at most 15% crop, new pins guaranteed a spot for 48 hours,
  rotation by time since last shown), board loading through Pinterest's own JSON resources
  with the browser's cookies, RSS fallback, alarms for scheduled checks.
- Tested in headless Chrome with fake Pinterest data (board lookup, render, shuffle, removed
  pins, pasted links). Could not test `chrome.wallpaper` outside ChromeOS.
- README got a Downloads table with Windows and Chromebook links; the release workflow
  also zipped the extension; `Pinwall-ChromeOS.zip` was attached to the v1.0.0 release.
- Store listing assets and copy were prepared (outside the repo, in the owner's local
  `Projects/pinwall/_archive/chromeos-2026-12/`).
- 1.0.1 added a fallback to set the wallpaper from the popup and a diagnostics line. That
  diagnostics line is what showed the API was missing on ChromeOS 158 (see above).

## 2026-12-16 · Board loading fix

Pinwall loads every pin on a board through Pinterest's own website endpoints (25 at a time)
instead of the RSS feed, which only lists the newest 25. RSS stays as a fallback. In
December 2026 Pinterest started serving board feeds and board lists only to signed-in
visitors, so Pinwall signs in through Pinterest's own page and keeps the session (DPAPI-encrypted).

## 2026-12-16 · Pinwall 1.0 for Windows (commit `645134b`)

Public Windows version: tray app with a settings window and live preview, board picker,
photo-count slider, screen and taskbar detection, per-photo editing, and a GitHub Actions
workflow that builds `Pinwall.exe` on version tags.

## 2026-11 · Origin

Started as a personal script (`vision_board.py`) that turned the owner's "la visión"
Pinterest board into a 1920×1200 masonry wallpaper, refreshed by Windows Task Scheduler.
Pinwall is the generalized, shareable version of it.
