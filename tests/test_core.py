import io
import time
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from pinwall import boards, engine, settings

SCREEN = {"width": 1920, "height": 1200, "left": 0, "top": 0, "right": 0, "bottom": 48}


def fake_jpeg(w, h, color):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return buf.getvalue()


class FakePinterest:
    """Serves a fake board feed and fake images instead of the network."""

    def __init__(self, n=30, seed=1):
        rng = random.Random(seed)
        self.pins = [{"id": str(1000 + i), "img": f"https://i.pinimg.com/236x/{i}.jpg",
                      "pub": 1_700_000_000 - i} for i in range(n)]
        self.images = {p["id"]: fake_jpeg(300, rng.choice([300, 400, 450, 520, 600]),
                                          tuple(rng.randrange(256) for _ in range(3)))
                       for p in self.pins}

    def feed(self, url):
        return self.pins[: engine.FEED_CAP]

    def http_get(self, url, **kw):
        pid = str(1000 + int(url.rsplit("/", 1)[1].split(".")[0]))
        return self.images[pid]


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = engine.Store(Path(self.tmp.name))
        self.fake = FakePinterest()
        self.patch = mock.patch.object(engine, "http_get", self.fake.http_get)
        self.patch.start()
        s = dict(settings.DEFAULTS, board_url="https://www.pinterest.com/u/b/", board_name="b")
        self.cfg = settings.engine_config(s, SCREEN)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_refresh_renders_screen_sized_collage(self):
        res = engine.refresh(self.store, self.cfg, preview=True, fetcher=self.fake.feed)
        self.assertIsNone(res["error"])
        self.assertEqual(res["pins"], 25)
        with Image.open(res["path"]) as im:
            self.assertEqual(im.size, (1920, 1200))
        lo, hi = self.cfg["min_photos"], self.cfg["max_photos"]
        self.assertTrue(lo - 4 <= res["photos"] <= hi, res["photos"])

    def test_columns_end_on_the_same_line(self):
        state = {}
        engine.sync(self.store, self.cfg, state, fetch=self.fake.feed)
        pins = state["pins"]
        hero, others, weights = engine.pick_and_weigh(self.store, self.cfg, pins, 0,
                                                      random.Random(3))
        hh, cols = engine.plan_layout(self.store, self.cfg, hero, others, weights, seed=3)
        _, _, T, _, hc = engine.geometry(self.cfg)
        g = self.cfg["gutter"]
        for c, col in enumerate(cols):
            used = sum(h for _, h in col) + g * (len(col) - 1)
            if c in (hc, hc + 1):
                used += hh + g
            self.assertEqual(used, T, f"column {c}")

    def test_other_resolutions(self):
        for w, h in [(1366, 768), (2560, 1440), (3840, 2160), (1080, 1920)]:
            sc = dict(SCREEN, width=w, height=h)
            cfg = settings.engine_config(dict(settings.DEFAULTS, board_url="x/"), sc)
            res = engine.refresh(self.store, cfg, preview=True, fetcher=self.fake.feed)
            with Image.open(res["path"]) as im:
                self.assertEqual(im.size, (w, h))

    def test_failed_feed_keeps_cached_pins(self):
        engine.refresh(self.store, self.cfg, preview=True, fetcher=self.fake.feed)

        def broken(url):
            raise OSError("offline")
        res = engine.refresh(self.store, self.cfg, preview=True, fetcher=broken)
        self.assertEqual(res["pins"], 25)
        self.assertIn("internet", res["error"])

    def test_switching_boards_starts_fresh(self):
        engine.refresh(self.store, self.cfg, preview=True, fetcher=self.fake.feed)
        other = dict(self.cfg, board_url="https://www.pinterest.com/u/other/")
        res = engine.refresh(self.store, other, preview=True, fetcher=lambda u: [])
        self.assertEqual(res["pins"], 0)

    def test_removed_pin_is_hidden(self):
        small = FakePinterest(n=10)
        with mock.patch.object(engine, "http_get", small.http_get):
            engine.refresh(self.store, self.cfg, preview=True, fetcher=small.feed)
            gone = small.pins.pop(3)
            engine.refresh(self.store, self.cfg, preview=True, fetcher=small.feed)
        state = self.store.load_state()
        hidden = [p for p in state["pins"] if p["id"] == gone["id"]]
        self.assertTrue(hidden and hidden[0].get("removed_at"))

    def test_empty_board_renders_message(self):
        res = engine.refresh(self.store, self.cfg, preview=True, fetcher=lambda u: [])
        self.assertEqual(res["photos"], 0)
        self.assertTrue(res["path"].exists())


class SettingsTests(unittest.TestCase):
    def test_taskbar_and_scaling(self):
        cfg = settings.engine_config(dict(settings.DEFAULTS, board_url="x/"),
                                     dict(SCREEN, width=3840, height=2400, bottom=96))
        self.assertEqual(cfg["gutter"], 28)
        self.assertGreater(cfg["bottom_margin"], 96)

    def test_custom_size_wins(self):
        cfg = settings.engine_config(dict(settings.DEFAULTS, custom_size=[1280, 800]), SCREEN)
        self.assertEqual((cfg["width"], cfg["height"]), (1280, 800))

    def test_no_corners(self):
        cfg = settings.engine_config(dict(settings.DEFAULTS, rounded=False), SCREEN)
        self.assertEqual(cfg["corner_radius"], 0)


class BoardLinkTests(unittest.TestCase):
    def test_usernames(self):
        for text, want in [("naafay", "naafay"), ("@naafay", "naafay"),
                           ("https://www.pinterest.com/naafay/", "naafay"),
                           ("pinterest.co.uk/naafay/some-board/", "naafay"),
                           ("pinterest.com/pin/123", ""), ("", ""), ("bad name!", "")]:
            self.assertEqual(boards.clean_username(text), want, text)

    def test_board_links(self):
        want = "https://www.pinterest.com/naafay/la-visi%C3%B3n/"
        for text in ["https://www.pinterest.com/naafay/la-visi%C3%B3n/",
                     "pinterest.com/naafay/la-visi%C3%B3n",
                     "https://in.pinterest.com/naafay/la-visi%C3%B3n/?invite_code=abc",
                     "https://www.pinterest.co.uk/naafay/la-visi%C3%B3n/_tools/"]:
            self.assertEqual(boards.board_url_from_link(text), want, text)

    def test_bad_links(self):
        for text in ["", "https://example.com/a/b", "pinterest.com/naafay",
                     "https://www.pinterest.com/pin/12345/"]:
            with self.assertRaises(boards.BoardError):
                boards.board_url_from_link(text)

    def test_board_json(self):
        good = {"url": "/naafay/travel/", "name": "Travel", "pin_count": 12, "privacy": "public"}
        secret = dict(good, privacy="secret")
        self.assertEqual(boards._board_from_json(good)["url"],
                         "https://www.pinterest.com/naafay/travel/")
        self.assertIsNone(boards._board_from_json(secret))

    def test_name_from_url(self):
        self.assertEqual(boards.name_from_url("https://www.pinterest.com/u/la-visi%C3%B3n/"),
                         "la visión")


if __name__ == "__main__":
    unittest.main()


class SignInTests(unittest.TestCase):
    def test_cookie_only_sent_to_pinterest(self):
        seen = {}

        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): pass

        def fake_open(req, timeout=0):
            seen[req.full_url] = req.get_header("Cookie")
            return Resp(b"x")
        old = engine.cookie_provider
        engine.cookie_provider = lambda: "_auth=1; _pinterest_sess=abc"
        try:
            with mock.patch.object(engine.urllib.request, "urlopen", fake_open):
                engine.http_get("https://www.pinterest.com/u/b.rss")
                engine.http_get("https://in.pinterest.com/u/b.rss")
                engine.http_get("https://i.pinimg.com/736x/a.jpg")
                engine.http_get("https://notpinterest.com/x")
        finally:
            engine.cookie_provider = old
        self.assertEqual(seen["https://www.pinterest.com/u/b.rss"], "_auth=1; _pinterest_sess=abc")
        self.assertIsNotNone(seen["https://in.pinterest.com/u/b.rss"])
        self.assertIsNone(seen["https://i.pinimg.com/736x/a.jpg"])
        self.assertIsNone(seen["https://notpinterest.com/x"])

    def test_session_roundtrip(self):
        from pinwall import session
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(session, "_path", lambda: Path(d) / "session.bin"):
            self.assertFalse(session.signed_in())
            session.save({"_auth": "1", "_pinterest_sess": "s", "tracking": "x"}, "naafay")
            self.assertTrue(session.signed_in())
            self.assertEqual(session.username(), "naafay")
            self.assertNotIn("tracking", session.cookie_header())
            session.clear()
            self.assertFalse(session.signed_in())


class BoardFeedTests(unittest.TestCase):
    """fetch_board_pins pages through Pinterest's board feed like the website does."""

    def fake_pinterest(self, n_pins, fail=False):
        import json as _json
        import urllib.parse as up

        def http_get(url, headers=None, **kw):
            if fail and "/resource/" in url:
                raise OSError("blocked")
            if url.endswith(".rss"):
                items = "".join(f'<item><link>https://www.pinterest.com/pin/{i}/</link>'
                                f'<description>&lt;img src="https://i.pinimg.com/236x/{i}.jpg"&gt;'
                                f'</description></item>' for i in range(min(n_pins, 25)))
                return f"<rss><channel>{items}</channel></rss>".encode()
            q = up.parse_qs(up.urlparse(url).query)
            opts = _json.loads(q["data"][0])["options"]
            if "BoardResource" in url:
                self.assertEqual(opts["slug"], "la-visión")
                return _json.dumps({"resource_response": {"data": {"id": "B1"}}}).encode()
            start = int(opts.get("bookmarks", ["0"])[0])
            page = [{"type": "pin", "id": i, "images": {"736x": {"url": f"https://i.pinimg.com/736x/{i}.jpg"}}}
                    for i in range(start, min(start + 25, n_pins))]
            page.append({"type": "story", "id": "ad"})
            nxt = start + 25
            return _json.dumps({"resource_response": {
                "data": page, "bookmark": str(nxt) if nxt < n_pins else "-end-"}}).encode()
        return http_get

    def test_gets_every_pin(self):
        with mock.patch.object(engine, "http_get", self.fake_pinterest(53)):
            pins, complete = engine.fetch_pins("https://www.pinterest.com/naafay/la-visi%C3%B3n/")
        self.assertEqual(len(pins), 53)
        self.assertTrue(complete)
        self.assertEqual(pins[0]["id"], "0")

    def test_falls_back_to_rss(self):
        with mock.patch.object(engine, "http_get", self.fake_pinterest(53, fail=True)):
            pins, complete = engine.fetch_pins("https://www.pinterest.com/naafay/la-visi%C3%B3n/")
        self.assertEqual(len(pins), 25)
        self.assertFalse(complete)

    def test_pin_removed_from_full_board_is_hidden(self):
        with tempfile.TemporaryDirectory() as d:
            store = engine.Store(Path(d))
            fake = FakePinterest(n=40)
            cfg = settings.engine_config(dict(settings.DEFAULTS, board_url="x/"), SCREEN)
            with mock.patch.object(engine, "http_get", fake.http_get):
                engine.refresh(store, cfg, preview=True, fetcher=lambda u: (fake.pins, True))
                self.assertEqual(engine.refresh(store, cfg, preview=True,
                                                fetcher=lambda u: (fake.pins, True))["pins"], 40)
                old = fake.pins.pop()            # the oldest pin, beyond any 25-pin window
                res = engine.refresh(store, cfg, preview=True, fetcher=lambda u: (fake.pins, True))
            self.assertEqual(res["pins"], 39)
            gone = [p for p in store.load_state()["pins"] if p["id"] == old["id"]]
            self.assertTrue(gone and gone[0].get("removed_at"))


class CropLimitTests(unittest.TestCase):
    def test_no_photo_cropped_past_limit(self):
        rng = random.Random(5)
        shapes = [1.5] * 12 + [1.0] * 5 + [1.78] * 8 + [1.25] * 5 + [0.75] * 3 + [2.0] * 4 + [2.6] * 2
        imgs, pins = {}, []
        for i, r in enumerate(shapes):
            imgs[str(i)] = fake_jpeg(300, int(300 * r), (rng.randrange(256), 90, 150))
            pins.append({"id": str(i), "img": f"https://i.pinimg.com/236x/{i}.jpg", "pub": 0})
        get = lambda url, **k: imgs[url.rsplit("/", 1)[1].split(".")[0]]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(engine, "http_get", get):
            store = engine.Store(Path(d))
            for photos in (10, 16, 24):
                cfg = settings.engine_config(dict(settings.DEFAULTS, board_url="x/", photos=photos),
                                             SCREEN)
                state = {}
                engine.sync(store, cfg, state, fetch=lambda u: (pins, True))
                for seed in range(3):
                    hero, others, w = engine.pick_and_weigh(store, cfg, state["pins"], 1e12,
                                                            random.Random(seed))
                    hh, cols = engine.plan_layout(store, cfg, hero, others, w, seed)
                    col_w, _, _, _, _ = engine.geometry(cfg)
                    g = cfg["gutter"]
                    shown = [((2 * col_w + g) * engine.pin_ratio(store, hero), hh)]
                    shown += [(col_w * engine.pin_ratio(store, p), h) for col in cols for p, h in col]
                    for nat, h in shown:
                        crop = 1 - min(h / nat, nat / h)
                        self.assertLessEqual(crop, cfg["max_crop"] + 0.01, (photos, seed))


class PinEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = engine.Store(Path(self.tmp.name))
        self.fake = FakePinterest(n=40, seed=3)
        self.patch = mock.patch.object(engine, "http_get", self.fake.http_get)
        self.patch.start()
        s = dict(settings.DEFAULTS, board_url="https://www.pinterest.com/u/b/", photos=14)
        self.cfg = settings.engine_config(s, SCREEN)
        self.feed = lambda u: (self.fake.pins, True)
        self.first = self.preview(fetch=True)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def preview(self, fetch=False):
        return engine.refresh(self.store, self.cfg, fetch=fetch, preview=True, fetcher=self.feed)

    def ids(self, res):
        return [t["id"] for t in res["tiles"]]

    def test_tiles_cover_the_photos(self):
        self.assertEqual(len(self.first["tiles"]), self.first["photos"])
        for t in self.first["tiles"]:
            self.assertTrue(0 <= t["x"] < 1920 and 0 <= t["y"] < 1200 and t["w"] > 0 and t["h"] > 0)

    def test_hide(self):
        victim = self.ids(self.first)[2]
        engine.edit_pin(self.store, self.cfg, "hide", victim)
        self.assertNotIn(victim, self.ids(self.preview()))
        self.assertIn(victim, [c["id"] for c in engine.pin_choices(self.store) if c["hidden"]])

    def test_feature_makes_big_photo(self):
        state = self.store.load_state()
        ratio = {p["id"]: engine.pin_ratio(self.store, p) for p in state["pins"]}
        pick = next(i for i in self.ids(self.first)[1:]
                    if engine.hero_range(self.cfg, ratio[i])[0] <= engine.hero_range(self.cfg, ratio[i])[1])
        engine.edit_pin(self.store, self.cfg, "feature", pick)
        res = self.preview()
        self.assertEqual(res["tiles"][0]["id"], pick)          # hero is placed first

    def test_always_show(self):
        shown = set(self.ids(self.first))
        outsider = next(p["id"] for p in self.fake.pins if p["id"] not in shown)
        engine.edit_pin(self.store, self.cfg, "pin", outsider)
        for _ in range(3):                                     # across reshuffles too
            engine.bump_shuffle(self.store)
            self.assertIn(outsider, self.ids(self.preview()))

    def test_swap(self):
        tiles = self.first["tiles"][1:]
        target = tiles[0]
        shown = set(self.ids(self.first))
        choices = [c for c in engine.pin_choices(self.store) if c["id"] not in shown]
        fits = next((c for c in choices
                     if abs(c["ratio"] - target["h"] / target["w"]) / c["ratio"] < 0.1), None)
        if fits:                                   # same shape: lands in exactly that spot
            engine.edit_pin(self.store, self.cfg, "swap", target["id"], fits["id"],
                            (target["w"], target["h"]))
            after = {t["id"]: t for t in self.preview()["tiles"]}
            self.assertIn(fits["id"], after)
            self.assertEqual((after[fits["id"]]["x"], after[fits["id"]]["y"]),
                             (target["x"], target["y"]))
        odd = max(choices, key=lambda c: abs(c["ratio"] - target["h"] / target["w"]))
        engine.edit_pin(self.store, self.cfg, "swap", tiles[1]["id"], odd["id"],
                        (tiles[1]["w"], tiles[1]["h"]))
        res = self.preview()
        self.assertIn(odd["id"], self.ids(res))
        self.assertNotIn(tiles[1]["id"], self.ids(res))

    def test_focus_and_reset(self):
        pid = self.ids(self.first)[1]
        engine.edit_pin(self.store, self.cfg, "focus", pid, 0.0)
        self.assertEqual(self.store.load_state()["pin_prefs"][pid]["focus"], 0.0)
        engine.edit_pin(self.store, self.cfg, "hide", self.ids(self.first)[3])
        engine.edit_pin(self.store, self.cfg, "reset", None)
        self.assertEqual(self.ids(self.preview()), self.ids(self.first))


class StableLayoutTests(PinEditTests):
    """Edits only change the column(s) they touch; nothing drifts on its own."""

    def columns(self, res):
        cols = {}
        for t in res["tiles"][1:]:
            cols.setdefault(t["x"], []).append(t["id"])
        return cols

    def assert_only_changed(self, before, after, allowed_xs):
        b, a = self.columns(before), self.columns(after)
        for x in b:
            if x not in allowed_xs:
                self.assertEqual(b[x], a.get(x), f"column at x={x} changed")

    def test_same_layout_later_and_after_saving(self):
        later = time.time() + 600
        with mock.patch.object(engine.time, "time", return_value=later):
            self.assertEqual(self.ids(self.preview()), self.ids(self.first))
        engine.refresh(self.store, self.cfg, fetch=False, force=True, fetcher=self.feed)
        self.assertEqual(self.ids(self.preview()), self.ids(self.first))

    def test_every_swap_only_touches_its_column(self):
        for k in range(1, 6):
            before = self.preview()
            target = before["tiles"][k]
            shown = set(self.ids(before))
            for c in engine.pin_choices(self.store):
                if c["id"] in shown:
                    continue
                try:
                    engine.edit_pin(self.store, self.cfg, "swap", target["id"], c["id"],
                                    (target["w"], target["h"]))
                except engine.EditError:
                    continue
                after = self.preview()
                self.assertIn(c["id"], self.ids(after))
                self.assertEqual(self.ids(after)[0], self.ids(before)[0])     # same big photo
                self.assert_only_changed(before, after, {target["x"]})
                break

    def test_hide_only_touches_its_column(self):
        before = self.first
        t = before["tiles"][3]
        engine.edit_pin(self.store, self.cfg, "hide", t["id"])
        after = self.preview()
        self.assertNotIn(t["id"], self.ids(after))
        self.assert_only_changed(before, after, {t["x"]})

    def test_pin_and_focus_change_nothing_else(self):
        pid = self.ids(self.first)[4]
        engine.edit_pin(self.store, self.cfg, "pin", pid)
        engine.edit_pin(self.store, self.cfg, "focus", pid, 0.1)
        self.assertEqual(self.ids(self.preview()), self.ids(self.first))

    def test_feature_keeps_far_columns(self):
        col_w, col_x, _, _, hc = engine.geometry(self.cfg)
        t = next(t for t in self.first["tiles"][1:] if t["x"] not in (col_x[hc], col_x[hc + 1]))
        try:
            engine.edit_pin(self.store, self.cfg, "feature", t["id"])
        except engine.EditError:
            self.skipTest("shape doesn't suit the big spot")
        after = self.preview()
        self.assertEqual(self.ids(after)[0], t["id"])
        self.assert_only_changed(self.first, after, {t["x"], col_x[hc], col_x[hc + 1]})


class StableAcrossTimeTests(unittest.TestCase):
    """Layouts differ every rearrange period, so check hiding in many periods."""

    def test_hide_never_moves_other_columns(self):
        fake = FakePinterest(n=40, seed=3)
        s = dict(settings.DEFAULTS, board_url="https://www.pinterest.com/u/b/", photos=14)
        cfg = settings.engine_config(s, SCREEN)
        for k in range(12):
            with tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(engine, "http_get", fake.http_get), \
                    mock.patch.object(engine.time, "time", return_value=1797400000 + k * 3 * 3600):
                store = engine.Store(Path(d))
                feed = lambda u: (fake.pins, True)
                before = engine.refresh(store, cfg, preview=True, fetcher=feed)
                for victim in before["tiles"][1:4]:
                    cur = engine.refresh(store, cfg, fetch=False, preview=True, fetcher=feed)
                    engine.edit_pin(store, cfg, "hide", victim["id"])
                    after = engine.refresh(store, cfg, fetch=False, preview=True, fetcher=feed)
                    cols = lambda r: {t["x"]: [] for t in r["tiles"][1:]}
                    b, a = cols(cur), cols(after)
                    for t in cur["tiles"][1:]:
                        b[t["x"]].append(t["id"])
                    for t in after["tiles"][1:]:
                        a.setdefault(t["x"], []).append(t["id"])
                    col_w, col_x, _, _, hc = engine.geometry(cfg)
                    allowed = {victim["x"]}
                    if victim["x"] in (col_x[hc], col_x[hc + 1]):
                        allowed |= {col_x[hc], col_x[hc + 1]}
                    for x in b:
                        if x not in allowed:
                            self.assertEqual(b[x], a.get(x), f"period {k}: column {x} moved")
                    self.assertNotIn(victim["id"], [t["id"] for t in after["tiles"]])
