"""The "Sign in to Pinterest" window. Runs as its own process (Pinwall.exe --signin)
because the embedded browser needs the main thread, and so does the settings window.

The user signs in on Pinterest's real login page (Google/Apple sign-in work too).
Once Pinterest marks the browser as signed in, the window saves the session and closes.
Exit code 0 = signed in, 1 = window closed without signing in.
"""

import sys
import threading
import time

from . import session

LOGIN_URL = "https://www.pinterest.com/login/"
FIND_USERNAME_JS = r"""
(() => {
  const a = document.querySelector('[data-test-id="header-profile"] a, a[data-test-id="header-profile"]');
  const href = a ? a.getAttribute('href') : '';
  const m = href && href.match(/^\/([^\/]+)\/?$/);
  return m ? m[1] : '';
})()
"""


def run():
    import webview

    done = {"ok": False}
    window = webview.create_window("Sign in to Pinterest · Pinwall", LOGIN_URL,
                                   width=520, height=760)

    def cookie_jar():
        jar = {}
        for c in window.get_cookies() or []:
            for name, morsel in c.items():
                jar[name] = morsel.value
        return jar

    def watch():
        deadline = time.time() + 15 * 60
        while time.time() < deadline and not done["ok"]:
            time.sleep(1)
            try:
                jar = cookie_jar()
            except Exception:
                continue
            if jar.get("_auth") == "1" and jar.get("_pinterest_sess"):
                time.sleep(2)                       # let the home page finish loading
                name = ""
                for _ in range(5):
                    try:
                        name = window.evaluate_js(FIND_USERNAME_JS) or ""
                    except Exception:
                        name = ""
                    if name:
                        break
                    time.sleep(1)
                session.save(cookie_jar(), name)
                done["ok"] = True
                window.destroy()
                return

    threading.Thread(target=watch, daemon=True).start()
    webview.start(private_mode=True)
    return 0 if done["ok"] else 1


if __name__ == "__main__":
    sys.exit(run())
