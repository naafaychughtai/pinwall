<p align="center"><img src="assets/icon.png" width="96" alt="Pinwall icon"></p>

<h1 align="center">Pinwall</h1>
<p align="center"><b>Turn a Pinterest board into a desktop wallpaper that keeps itself up to date.</b><br>
Save a pin on your phone, and it shows up on your desktop within the hour.</p>

<p align="center"><img src="docs/screenshot.jpg" alt="A desktop with a Pinwall collage wallpaper" width="900"></p>

## What it does

Pinwall takes the latest pins from one of your Pinterest boards and arranges them into a
masonry collage, the same staggered grid Pinterest uses, sized exactly to your screen. Then it
sets that collage as your Windows wallpaper. It sits in the tray next to the clock and keeps
the wallpaper current:

- **New pins show up automatically.** Your newest pin takes the big spot in the middle, and
  every new pin is guaranteed a place for its first two days.
- **It changes over time.** The photos rearrange on a schedule you pick, and older pins get
  their turn too.
- **It fits your screen.** Pinwall detects your resolution and where your taskbar is, and every
  column ends on the same clean line.
- **Your password remains with Pinterest.** You log in through Pinterest's own page within a small window, then select a board from a list. Pinwall never accesses your password.

Good for vision boards, mood boards, travel inspiration, or just a desktop that isn't the
same photo for three years.

## Get started

1. Download **Pinwall.exe** from the [latest release](../../releases/latest).
2. Move it somewhere permanent, like your Documents folder, and double-click it.
   Windows may say it "protected your PC" because the app isn't from a big publisher.
   Click **More info → Run anyway**.
3. Click **Sign in to Pinterest** and sign in with your Pinterest email and password, or
   choose **Log in with QR code** and scan it with the Pinterest app on your phone. The window
   closes by itself, and your boards load. (Google sign-in doesn't work here because Google
   blocks it inside other apps. If you made your account with Google, use the QR code.)
4. Pick a board, adjust the look if you want, and click **Save & set wallpaper**.

That's it. Close the window and Pinwall continues running in the tray. Click the tray icon anytime to change settings.

> The board has to be **public**. If Pinwall ever says it can't see your board, your
> Pinterest sign-in has probably expired: click **Sign in to Pinterest** again.

## Settings

| Setting | What it does |
|---|---|
| Board | Any public board on your account, or paste a link to someone else's public board |
| About _N_ photos | Fewer photos means bigger photos. Pinwall picks the columns to fit your screen |
| Rounded corners, background | Style of the collage |
| Check for new pins every | 15 min to 3 hours |
| Rearrange the photos | Every hour to once a day, or never |
| Screen | Detected automatically. You can set a custom size if you want |
| Start with Windows | On by default |

**Edit individual photos:** click any photo in the preview to select it, then:

- **Swap…** pick another pin from your board. The picker sorts them into pins that fit the
  spot exactly, pins that fit with small changes to that one column, and pins that won't fit
  without heavy cropping. The rest of the wallpaper never moves.
- **Make it the big photo** puts it in the large spot in the middle.
- **Hide** keeps it off your wallpaper (it stays in the swap list, so you can bring it back).
- **Always show** keeps it on every wallpaper, even after rearranging.
- **If it's trimmed, keep the top / bottom** chooses which part of the photo stays visible.

Swaps last until the next rearrange (set *Rearrange the photos* to *Never* to keep them).
**Reset photo edits** undoes everything.

**Tray menu:** Open Pinwall · Refresh now · Shuffle now · Pause updates · Quit.

## How it works

**Getting pins.** Pinwall loads every pin on the board the same way Pinterest's website does:
one request for the board, then the pins in pages of 25. If that ever fails, it falls back to
the board's RSS feed, which only lists the 25 newest pins. In December 2026 Pinterest started
serving both only to signed-in visitors, so Pinwall opens Pinterest's real login page in an embedded window (WebView2),
keeps the resulting session encrypted with Windows DPAPI (tied to your Windows account), and
sends it only to pinterest.com. This avoids the official API, which needs every app approved
by Pinterest and caps new apps at 1,000 requests a day shared by all users. It caches the images, and when a pin disappears from the board, Pinwall stops showing it. Board discovery from a username uses the same public data Pinterest's own website loads,
and falls back to a pasted link if that ever changes.

**Making every column end on the same line.** A masonry layout usually leaves a ragged bottom
edge. Pinwall treats the layout as a search problem. It tries about 3,000 random combinations
of which pins to show and which column each goes in. Each one gets a score for:

- how much the photos would need to be cropped to make every column exactly fill the screen
  (no photo is ever cropped by more than 15%, so text and faces stay in frame)
- how close the result is to the number of photos you asked for
- leaving out pins that are new or haven't been shown in a while (each pin has a priority
  weight)

It keeps the best-scoring layout, then scales each column by a tiny amount so it lands on the
exact pixel. The arrangement is saved, so edits are local repairs: swapping or hiding a photo
only re-solves that one column (trying to drop, add or replace as few photos as possible),
and everything else stays exactly where it was. The random seed changes on your shuffle schedule, so the wallpaper changes
predictably instead of every refresh.

**Fitting any screen.** All sizes (gaps, corner radius, text) scale from the detected
resolution. The column count is picked from the photo count and the screen's shape, and the
taskbar's position comes from the Windows work area, so nothing hides behind it.

## Build from source

Requires Windows and Python 3.12.

```powershell
git clone https://github.com/naafaychughtai/pinwall.git
cd pinwall
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python run_pinwall.pyw        # run it
.\.venv\Scripts\python -m unittest discover tests
powershell -ExecutionPolicy Bypass -File build.ps1   # build dist\Pinwall.exe
```

Pushing a tag like `v1.0.0` makes GitHub Actions build `Pinwall.exe` and attach it to a release.

```
pinwall/
  engine.py     fetch the feed, cache images, plan the layout, render, set the wallpaper
  boards.py     find a user's public boards; turn pasted links into board URLs
  session.py    the saved Pinterest sign-in, encrypted with Windows DPAPI
  signin.py     the "Sign in to Pinterest" window (pywebview / WebView2)
  settings.py   user settings and how they become layout numbers
  screen.py     real screen resolution and taskbar position (DPI-aware)
  app.py        tray icon and settings window (CustomTkinter + pystray)
  system.py     start with Windows, single running copy
tests/          layout, sync and link-parsing tests (no network needed)
```

What changed over time, including approaches that were tried and dropped, is in
[docs/TIMELINE.md](docs/TIMELINE.md). Read it before starting new work.

## FAQ

**Where does Pinwall keep its files?** In `%APPDATA%\Pinwall`: settings, cached images, your
encrypted Pinterest sign-in (`session.bin`), and a log (`pinwall.log`) if something goes wrong.

**Why does it need me to sign in?** Pinterest only shows board feeds to signed-in people.
Pinwall only reads your boards. It never pins, follows, or changes anything on your account.
Click **Sign out** in Pinwall at any time to delete the saved sign-in.

**How do I uninstall it?** Turn off "Start Pinwall when Windows starts," quit from the tray,
then delete `Pinwall.exe` and the `%APPDATA%\Pinwall` folder.

**Multiple monitors?** Pinwall sizes the wallpaper for your main screen, and Windows fills the
others with it. Proper multi-monitor support is on the roadmap.

**Mac or Chromebook?** Not yet. Windows only for now. (A Chromebook version was tried; Chrome
no longer lets extensions change the wallpaper. See [docs/TIMELINE.md](docs/TIMELINE.md).)

**Privacy?** See [PRIVACY.md](PRIVACY.md). Pinwall collects nothing; everything stays on your computer.

## Roadmap

- [ ] Daily message on the wallpaper, and your own images mixed in with your pins
- [ ] Multi-monitor layouts
- [ ] Mix several boards into one wallpaper
- [ ] macOS support

---

Pinwall is an independent project and isn't affiliated with or endorsed by Pinterest.
MIT licensed.
