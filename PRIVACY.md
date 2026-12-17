# Pinwall privacy policy

_Last updated: December 17, 2026_

Pinwall is an open-source Windows app by Naafay Chughtai, with code at
https://github.com/naafaychughtai/pinwall.

## The short version

Pinwall turns one of your Pinterest boards into a desktop wallpaper. Everything it does
happens on your own computer. Pinwall has no servers and no accounts. It doesn't collect,
sell or share any data, and the developer never receives any of it.

## What Pinwall reads

- **Your Pinterest boards.** Pinwall reads the board you pick: which pins are on it and their
  images. To do this, it sends requests to pinterest.com and i.pinimg.com from your computer.
  You sign in on Pinterest's own page; Pinwall saves the resulting session on your computer,
  encrypted with Windows, so it can keep reading your board. It never sees your password.
- **Your screen size and taskbar position**, so the collage fits your display.

Pinwall only reads. It never pins, follows, comments, or changes anything on your
Pinterest account.

## What Pinwall stores, and where

Only on your own computer, in `%APPDATA%\Pinwall`:

- your settings (the board you picked, how many photos, colors, timing)
- your Pinterest sign-in session, encrypted with Windows
- a cache of the board's images, and the wallpaper it made
- which pins it has shown recently, so the photos rotate fairly

Nothing is sent anywhere else. Pinwall has no analytics, ads or tracking.

## Deleting your data

Click **Sign out** in Pinwall to delete the saved sign-in. To remove everything, quit
Pinwall, delete `Pinwall.exe`, and delete the `%APPDATA%\Pinwall` folder.

## Contact

Questions? Open an issue at https://github.com/naafaychughtai/pinwall/issues.

Pinwall is an independent project and isn't affiliated with or endorsed by Pinterest.
