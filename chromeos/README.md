# Pinwall for ChromeOS

The Chromebook version of Pinwall. It's a Chrome extension: Chromebooks can't run the
Windows app, but ChromeOS lets extensions set the desktop wallpaper. It does the same as the
Windows app: it turns a Pinterest board into a masonry collage sized to your screen, every
column ends on the same line, and it keeps it up to date.

## Install (about 2 minutes)

1. Download **[Pinwall-ChromeOS.zip](https://github.com/naafaychughtai/pinwall/releases/latest/download/Pinwall-ChromeOS.zip)**, open it in the Files app and drag the **Pinwall**
   folder to **My files**. Leave it there: Chrome loads Pinwall from that folder.
2. In Chrome, go to `chrome://extensions`.
3. Turn on **Developer mode** (top right).
4. Click **Load unpacked** and choose the **Pinwall** folder.
5. Click the puzzle-piece icon in Chrome's toolbar and pin **Pinwall** so it's easy to find.

> On a school or work Chromebook, your administrator may have turned off Developer mode or
> extensions. Then this won't install.

## Set it up

1. Sign in at [pinterest.com](https://www.pinterest.com) in Chrome, if you aren't already.
   Pinwall uses that sign-in to read your boards and never sees your password.
2. Click the Pinwall icon. Your username and boards load by themselves. If they don't, type
   your username and click **Find my boards**, or paste a board link.
3. Pick a board, adjust the look, and click **Save & set wallpaper**. The first time takes
   about a minute while it downloads your pins.

After that, Pinwall checks the board on its own and rearranges the photos on your schedule,
even with the popup closed. Only public boards work.

## Settings

| Setting | What it does |
|---|---|
| About _N_ photos | Fewer photos means bigger photos |
| Rounded corners, background | Style of the collage |
| Check for new pins | Every 15 minutes to every 3 hours |
| Rearrange the photos | Every hour to once a day, or never |
| Refresh now / Shuffle / Pause | Check the board now, get a new arrangement, or stop the automatic updates |

If you change displays, open the popup once so Pinwall picks up the new screen size.

## Not in this version yet

The Windows app's per-photo editing (swap, hide, always show, choose the big photo) and
the daily messages.

## Uninstall

`chrome://extensions` → Pinwall → **Remove**. Your wallpaper stays until you change it in
**Settings → Wallpaper**.
