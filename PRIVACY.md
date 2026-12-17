# Pinwall privacy policy

_Last updated: December 16, 2026_

This policy covers Pinwall for Windows and the Pinwall Chrome extension for Chromebooks.
Pinwall is an open-source project by Naafay Chughtai, with code at
https://github.com/naafaychughtai/pinwall.

## The short version

Pinwall turns one of your Pinterest boards into a desktop wallpaper. Everything it does
happens on your own computer. Pinwall has no servers and no accounts. It doesn't collect,
sell or share any data, and the developer never receives any of it.

## What Pinwall reads

- **Your Pinterest boards.** Pinwall reads the board you pick: which pins are on it and their
  images. To do this, it sends requests to pinterest.com and i.pinimg.com from your computer,
  using your existing Pinterest sign-in.
  - In the Chrome extension, those requests use the sign-in already in your Chrome browser.
    The extension never sees, reads or stores your Pinterest password or sign-in cookies.
  - In the Windows app, you sign in on Pinterest's own page. Pinwall saves the resulting
    session on your computer, encrypted with Windows, so it can keep reading your board. It
    never sees your password.
- **Your screen size**, so the collage fits your display.

Pinwall only reads. It never pins, follows, comments, or changes anything on your
Pinterest account.

## What Pinwall stores, and where

Only on your own computer:

- your settings (the board you picked, your Pinterest username, how many photos, colors,
  timing)
- a cache of the board's images, and the wallpaper it made
- which pins it has shown recently, so the photos rotate fairly

Nothing is sent anywhere else. Pinwall has no analytics, ads or tracking.

## Deleting your data

- **Chrome extension:** remove Pinwall in `chrome://extensions`. Chrome deletes its settings
  and cached images.
- **Windows app:** click **Sign out** in Pinwall to delete the saved sign-in, then delete
  `Pinwall.exe` and the `%APPDATA%\Pinwall` folder.

## Contact

Questions? Open an issue at https://github.com/naafaychughtai/pinwall/issues.

Pinwall is an independent project and isn't affiliated with or endorsed by Pinterest.
