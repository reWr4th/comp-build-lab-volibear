"""MAX_GAMES: the crawler stops at exactly that many games, even with several regions, and
`prune` makes room once a new patch is out."""
import contextlib
import io
import os
import random
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from cbl import config
from cbl import crawler as crawler_module
from cbl import db as dbm
from cbl import pool, storage
from cbl.config import Paths, Settings
from cbl.crawler import FocusCrawler, GameLimit, run_world
from cbl.parse import PARSER_VERSION, SkipMatch, parse
from cbl.synth import Focus, build_pools, make_game
from tests.helpers import fake_ddragon
from tests.test_focus import FakeRiot
from tests.test_world import WorldCrawlTest

NOW = int(time.time())


class GameLimitTest(unittest.TestCase):
    def test_slots(self):
        lim = GameLimit(10, 8)
        self.assertTrue(lim.take() and lim.take())
        self.assertFalse(lim.room())
        self.assertFalse(lim.take())          # both slots are being downloaded
        lim.release(stored=False)             # that game wasn't stored: its slot is free again
        self.assertTrue(lim.take())
        lim.release(stored=True)
        lim.release(stored=True)
        self.assertTrue(lim.full())
        self.assertEqual(lim.progress(), "10 of 10 in total (100.0%)")
        self.assertEqual(GameLimit(65536, 40000).progress(), "40,000 of 65,536 in total (61.0%)")
        self.assertEqual(GameLimit(0, 5).progress(), "5 total")
        self.assertFalse(GameLimit(0, 10 ** 9).full())

    def test_many_threads_never_pass_it(self):
        lim = GameLimit(500, 0)
        rng = random.Random(1)
        flips = [rng.random() < 0.4 for _ in range(40000)]

        def work(chunk):
            for keep in chunk:
                if lim.take():
                    time.sleep(0)
                    lim.release(stored=keep)

        threads = [threading.Thread(target=work, args=(flips[i::8],)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((lim.stored, lim.reserved), (500, 0))


class CrawlLimitTest(unittest.TestCase):
    def setUp(self):
        dd = fake_ddragon()
        rng = random.Random(5)
        pools = build_pools(dd, rng)
        self.focus = pools.champs["TOP"][0]
        self.games = [make_game(rng, dd, pools, gid, focus=Focus(self.focus, "TOP", rate=0.5),
                                created_ms=(NOW - 7200) * 1000) for gid in range(1, 61)]
        self.paths = Paths(Path(tempfile.mkdtemp(prefix="cbl-limit-"))).ensure()
        self.con = dbm.connect(self.paths.db)
        # 3 games already in the database
        for m, t in self.games[:12]:
            if any(p["championId"] == self.focus for p in m["info"]["participants"]):
                try:
                    dbm.store_match(self.con, parse(m, t), "EMERALD", PARSER_VERSION)
                except SkipMatch:
                    pass
            if pool.focus_games(self.con, self.focus, "TOP") == 3:
                break
        self.con.commit()
        self.assertEqual(pool.focus_games(self.con, self.focus, "TOP"), 3)

    def tearDown(self):
        self.con.close()

    def run_crawler(self, max_games):
        fake = FakeRiot(self.games, self.focus)
        logs = []
        settings = Settings(focus_champ=self.focus, ladder_pages=2, max_games=max_games)
        FocusCrawler(fake, self.con, settings, log=logs.append, screener_client=fake,
                     db_path=self.paths.db, idle_wait=0.05).run()
        return fake, logs

    def test_stops_at_the_limit_and_stays_stopped(self):
        fake, logs = self.run_crawler(max_games=10)
        self.assertEqual(pool.focus_games(self.con, self.focus, "TOP"), 10)
        self.assertTrue(any(m.startswith("Reached the limit of 10 games with champion") for m in logs), logs[-5:])
        self.assertTrue(logs[-1].startswith("Done: 10 games"), logs[-1])
        self.assertEqual(fake.calls["timeline"], 7)            # no game downloaded past the limit
        # the next run doesn't download anything
        fake, logs = self.run_crawler(max_games=10)
        self.assertEqual(sum(fake.calls.values()), 0)
        self.assertTrue(logs[1].startswith("Reached the limit of 10 games"), logs[:3])
        # a higher limit (or room made by prune) lets it continue
        self.run_crawler(max_games=12)
        self.assertEqual(pool.focus_games(self.con, self.focus, "TOP"), 12)

    def test_no_limit(self):
        self.run_crawler(max_games=0)
        self.assertGreater(pool.focus_games(self.con, self.focus, "TOP"), 12)


class RegionsLimitTest(WorldCrawlTest):
    """Two regions downloading at once still stop exactly at the limit."""

    def test_every_request_goes_to_its_own_host(self):      # (run in test_world)
        pass

    def test_a_server_that_refuses_is_left_out(self):
        pass

    def test_a_refused_key_stops_the_crawler(self):
        pass

    def test_regions_stop_together_at_the_limit(self):
        self.settings.max_games = 17
        crawlers = self._crawlers()
        with mock.patch.object(crawler_module, "TOTAL_LINE_S", 0.0):
            run_world(crawlers, log=self.messages.append)
        stored = [m for (m,) in self.con.execute("SELECT match_id FROM matches")]
        self.assertEqual(len(stored), 17)
        self.assertIs(crawlers[0].limit, crawlers[1].limit)      # one limit shared by both regions
        lines = [m for m in self.messages if "All servers: stored" in m]
        self.assertTrue(lines, self.messages[-10:])
        self.assertRegex(lines[-1], r"All servers: stored \d+ new, \d+ of 17 in total \(\d+\.\d%\) \| last 10 min")
        self.assertTrue(any(m.startswith("Reached the limit of 17 games") for m in self.messages))


class PatchesTest(unittest.TestCase):
    """The limit counts only games of the 2 patches the build uses; the 3rd newest patch is
    kept (for build --patches 3) without counting, and prune only removes 4+ patches old."""

    def setUp(self):
        self.dd = fake_ddragon()
        self.pools = build_pools(self.dd, random.Random(2))
        self.focus = self.pools.champs["TOP"][0]
        self.paths = Paths(Path(tempfile.mkdtemp(prefix="cbl-room-"))).ensure()
        self.rng = random.Random(3)
        con = dbm.connect(self.paths.db)
        for i, patch in enumerate(("99.2", "99.3", "99.4")):
            for m, t in self.games(patch, 100 * (i + 1), 10, days_ago=30 - 10 * i):
                dbm.store_match(con, parse(m, t), "EMERALD", PARSER_VERSION)
        con.commit()
        con.close()

    def games(self, patch, first, n, days_ago=1, rate=1.0):
        return [make_game(self.rng, self.dd, self.pools, gid, focus=Focus(self.focus, "TOP", rate),
                          version=f"{patch}.1.1", created_ms=(NOW - days_ago * 86400 + gid) * 1000)
                for gid in range(first, first + n)]

    def env(self, **extra):
        keys = ("FOCUS_CHAMPION", "FOCUS_ROLE", "KEEP_PATCHES", "MAX_GAMES", "CBL_LIVE_PATCH")
        saved = {k: os.environ.pop(k, None) for k in keys}
        os.environ.update({"FOCUS_CHAMPION": str(self.focus), "MAX_GAMES": "20", "CBL_LIVE_PATCH": "off"})
        os.environ.update(extra)
        return saved

    @staticmethod
    def restore(saved):
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def run_cli(self, *argv, live="off"):
        old = config.DATA_DIR
        config.DATA_DIR = self.paths.base
        saved = self.env(CBL_LIVE_PATCH=live)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                from cbl.__main__ import main
                main(list(argv))
        finally:
            config.DATA_DIR = old
            self.restore(saved)
        return out.getvalue()

    def crawl(self, games, live="off", max_games=20):
        saved = self.env(CBL_LIVE_PATCH=live)
        con = dbm.connect(self.paths.db)
        logs = []
        try:
            fake = FakeRiot(games, self.focus)
            settings = Settings(focus_champ=self.focus, ladder_pages=2, max_games=max_games)
            FocusCrawler(fake, con, settings, log=logs.append, screener_client=fake,
                         db_path=self.paths.db, idle_wait=0.05).run()
        finally:
            self.restore(saved)
        return con, fake, logs

    def test_limit_counts_the_two_newest_patches(self):
        lim = GameLimit(10, 0, ["99.3", "99.4"])
        self.assertTrue(lim.counts("99.4") and lim.counts("99.3"))
        self.assertFalse(lim.counts("99.2"))                      # the 3rd patch: kept, not counted
        self.assertTrue(lim.counts("99.5"))                       # a newer patch counts
        self.assertFalse(lim.counts("unknown"))
        self.assertTrue(GameLimit(10, 0, []).counts("99.1"))
        self.assertEqual(lim.progress(4), "4 of 10 in patches 99.3 and 99.4 (40.0%)")
        # a new database knows one patch so far: the one before it will count too
        new = GameLimit(10, 0, ["99.4"], size=2)
        self.assertTrue(new.counts("99.3"))
        self.assertEqual(new.progress(1), "1 of 10 in patch 99.4 (10.0%)")

    def test_full_with_two_patches_then_a_new_patch(self):
        text = self.run_cli("status")
        self.assertIn(f"champion {self.focus} in top: 20 games of 20 in patches 99.3 and 99.4 (100.0%), the limit"
                      " (MAX_GAMES) - full: nothing more is collected until a new patch is out; 10 more in older"
                      " patches (kept for build --patches 3)", text)
        # full: the crawler doesn't start
        con, fake, logs = self.crawl(self.games("99.4", 900, 10))
        self.assertEqual(sum(fake.calls.values()), 0)
        self.assertTrue(logs[1].startswith(f"Reached the limit of 20 games with champion {self.focus} in top in"
                                           " patches 99.3 and 99.4"), logs[:3])
        con.close()
        # patch 99.5 is out, no games of it yet: prune keeps 99.2 (the 3rd patch in the database)
        text = self.run_cli("prune", live="99.5")
        self.assertIn("No old patches to remove: the database has 3 (99.2, 99.3, 99.4), and the 3 newest are kept.",
                      text)
        self.assertIn("in top: 10 games of 20 in patches 99.4 and 99.5 (50.0%)", text)
        # and the crawler has room again: it fills up with games of the new patch; once those
        # are in, 99.2 is 4 patches old and the crawler's own cleanup removes it
        con, fake, logs = self.crawl(self.games("99.5", 1000, 30, rate=0.7), live="99.5")
        self.assertEqual(storage.games_in(con, self.focus, "TOP", ["99.4", "99.5"]), 20)
        self.assertTrue(any(m.startswith("Reached the limit of 20 games") for m in logs), logs[-4:])
        self.assertTrue(any(m.startswith("Removed 10 games of patch 99.2 to save space") for m in logs), logs)
        self.assertEqual(storage.patches(con), ["99.3", "99.4", "99.5"])
        con.close()
        text = self.run_cli("prune", live="99.5")
        self.assertIn("No old patches to remove: the database has 3 (99.3, 99.4, 99.5)", text)
        # --keep 2 still removes the 3rd newest when asked
        text = self.run_cli("prune", "--keep", "2", live="99.5")
        self.assertIn("Removed 10 games of patch 99.3, 3 or more patches old (kept: 99.4, 99.5).", text)

    def test_older_patch_games_are_stored_without_counting(self):
        # room for 1 more game of 99.3/99.4, and 12 games of 99.2 (the 3rd newest) come in:
        # they're all stored, and the limit is never reached
        con, fake, logs = self.crawl(self.games("99.2", 500, 12, days_ago=25, rate=0.6), max_games=21)
        self.assertEqual(storage.games_in(con, self.focus, "TOP", ["99.3", "99.4"]), 20)
        self.assertGreater(storage.games_in(con, self.focus, "TOP", ["99.2"]), 12)
        self.assertFalse(any(m.startswith("Reached the limit") for m in logs))
        con.close()

    def test_a_run_follows_a_new_patch(self):
        calls = []

        def live():
            calls.append(1)
            return "99.4" if len(calls) == 1 else "99.5"

        saved = self.env()
        con = dbm.connect(self.paths.db)
        logs = []
        try:
            with mock.patch.object(storage, "live_patch", live), \
                 mock.patch.object(crawler_module, "PATCH_CHECK_S", 0.0), \
                 mock.patch.object(crawler_module, "LIVE_CHECK_S", 0.0):
                fake = FakeRiot(self.games("99.4", 700, 40, rate=0.5), self.focus)
                settings = Settings(focus_champ=self.focus, ladder_pages=2, max_games=40)
                FocusCrawler(fake, con, settings, log=logs.append, screener_client=fake,
                             db_path=self.paths.db, idle_wait=0.2).run()
        finally:
            self.restore(saved)
        moved = [m for m in logs if m.startswith("Patch 99.5 is out")]
        self.assertTrue(moved, logs[-6:])
        self.assertIn("the limit now counts", moved[0])
        self.assertIn("in patches 99.4 and 99.5", moved[0])
        con.close()


if __name__ == "__main__":
    unittest.main()
