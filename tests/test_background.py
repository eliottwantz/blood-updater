"""Updating in the background, as an app does with `Updater.watch`."""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from kit import *
import test_step1


class Background(test_step1.Case):
    def setUp(self):
        super().setUp()
        self.kit.install()

    def watch(self, *files):
        for f in files:
            (self.kit.home / f).write_text("")
        p = self.kit.start("--watch")
        self.addCleanup(p.wait, 10)
        self.addCleanup(p.kill)
        return p

    def says(self, *what):
        """Waits for a line with all of these."""
        ok = until(lambda: any(all(w in l for w in what) for l in self.kit.log()), 15)
        self.assertTrue(ok, f"{what} not in {self.kit.log()}")

    def order(self, what):
        part = self.kit.home / "order.part"
        part.write_text(what)
        part.rename(self.kit.home / "order")

    def quit(self, p):
        (self.kit.home / "quit").write_text("")
        p.wait(20)
        self.assertTrue(self.kit.idle())
        (self.kit.home / "quit").unlink()

    def count(self, what):
        return sum(what in l for l in self.kit.log())

    def test_updates_by_itself(self):
        k = self.kit
        k.release("1.1.0")
        p = self.watch()
        self.says("event Event.Found", "1.1.0", "What's new in 1.1.0")
        self.says("event Event.Ready", "1.1.0")
        asked = len(k.server.asked)
        # It looks again, but doesn't download it again.
        self.assertTrue(until(lambda: len(k.server.asked) > asked, 10))
        time.sleep(0.3)
        self.assertEqual(sum(a.endswith(".zst") for a in k.server.asked), 1)
        self.assertEqual((self.count("Event.Found"), self.count("Event.Ready")), (1, 1))
        self.assertEqual(k.version(), "1.0.0")
        self.quit(p)
        self.assertEqual(k.version(), "1.1.0")
        # The new version removes the previous one while it runs.
        p = self.watch()
        self.assertTrue(until(lambda: k.state() is None and not (k.dir / "other").exists(), 10))
        self.quit(p)

    def test_a_later_version_replaces_the_one_that_is_ready(self):
        k = self.kit
        k.release("1.1.0")
        p = self.watch()
        self.says("event Event.Ready", "1.1.0")
        k.release("1.2.0")
        self.says("event Event.Ready", "1.2.0")
        self.quit(p)
        self.assertEqual(k.version(), "1.2.0")

    def test_asks_first(self):
        k = self.kit
        k.release("1.1.0")
        p = self.watch("ask")
        self.says("event Event.Found")
        time.sleep(0.5)
        self.assertEqual(self.count("Event.Ready"), 0)
        self.order("skip")
        time.sleep(0.3)
        found = self.count("Event.Found")
        looked = self.count("Event.Looking")
        self.assertTrue(until(lambda: self.count("Event.Looking") > looked + 1, 15))
        self.assertEqual(self.count("Event.Found"), found)
        # Asked for: it's offered after all.
        self.order("look")
        self.assertTrue(until(lambda: self.count("Event.Found") > found, 10))
        self.order("install")
        self.says("event Event.Ready", "1.1.0")
        self.quit(p)
        self.assertEqual(k.version(), "1.1.0")

    def test_only_complains_when_asked(self):
        k = self.kit
        p = self.watch()
        self.assertTrue(until(lambda: self.count("Event.Looking") > 1, 15))
        self.assertEqual(self.count("Event.Failed"), 0)
        self.order("look")
        self.says("Event.Failed", "404")
        k.release("1.0.0")
        self.order("look")
        self.says("Event.Latest")
        self.quit(p)

    def downloading(self):
        """Starts it, with a download that takes about 4 seconds."""
        k = self.kit
        file = k.release("1.1.0")
        k.server.slow[file] = 0.2
        p = self.watch("ask", "rare")
        self.says("Event.Found")
        self.order("install")
        self.assertTrue(until(lambda: file in k.server.asked, 10))
        time.sleep(0.5)
        return p

    def test_stops_a_download(self):
        p = self.downloading()
        self.order("stop")
        self.says("Event.Failed", "Stopped")
        self.assertEqual(self.count("Event.Ready"), 0)
        self.quit(p)
        self.assertEqual(self.kit.version(), "1.0.0")

    def test_quits_during_a_download(self):
        p = self.downloading()
        start = time.monotonic()
        self.quit(p)
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual(self.kit.version(), "1.0.0")
        self.assertFalse((self.kit.dir / "work").exists())

    def test_an_order_during_a_download_waits(self):
        p = self.downloading()
        self.kit.release("1.2.0")
        self.order("look")
        self.says("Event.Ready", "1.1.0")
        self.says("Event.Found", "1.2.0")
        self.assertEqual(self.count("Event.Looking"), 2)
        self.quit(p)

    def test_later(self):
        k = self.kit
        k.release("1.1.0")
        p = self.watch("ask")
        self.says("event Event.Found")
        start = time.time()
        self.order("later")
        self.assertTrue(until(lambda: not (k.home / "order").exists(), 5))
        time.sleep(0.3)
        found, looked = self.count("Event.Found"), self.count("Event.Looking")
        self.assertTrue(until(lambda: self.count("Event.Looking") > looked, 5))
        self.assertEqual(self.count("Event.Found"), found)
        # In an app that stays open, the first look after the wait offers it again.
        self.assertTrue(until(lambda: self.count("Event.Found") > found, 15))
        self.assertGreater(time.time() - start, 5)
        self.quit(p)

    def test_installs_what_was_put_off_and_asked_for_again(self):
        k = self.kit
        k.release("1.1.0")
        p = self.watch("ask")
        self.says("event Event.Found")
        self.order("skip")
        self.assertTrue(until(lambda: not (k.home / "order").exists(), 5))
        time.sleep(0.3)
        found = self.count("Event.Found")
        self.order("look")
        self.assertTrue(until(lambda: self.count("Event.Found") > found, 5))
        # The app still shows it after it looked by itself.
        looked = self.count("Event.Looking")
        self.assertTrue(until(lambda: self.count("Event.Looking") > looked, 5))
        time.sleep(0.3)
        self.order("install")
        self.says("event Event.Ready", "1.1.0")
        self.quit(p)

    def test_looks_each_time_it_opens(self):
        k = self.kit
        k.release("1.0.0")
        p = self.watch("ask", "rare")
        self.assertTrue(until(lambda: self.count("Event.Looking") == 1, 10))
        time.sleep(0.5)
        self.quit(p)
        k.release("1.1.0")
        # It looked a moment ago, so it doesn't when it opens again.
        p = self.watch()
        time.sleep(3)
        self.quit(p)
        self.assertEqual(self.count("Event.Looking"), 1)
        # Unless it wants to.
        p = self.watch("open")
        self.says("event Event.Found", "1.1.0")
        self.order("skip")
        self.assertTrue(until(lambda: not (k.home / "order").exists(), 5))
        time.sleep(1)
        self.quit(p)
        # Once, and nobody asked: it says nothing about what was skipped, no news, or no connection.
        looked = 2
        for release in ("1.1.0", "1.0.0", None):
            if release:
                k.release(release)
            else:
                k.server.files.clear()
            p = self.watch()
            looked += 1
            self.assertTrue(until(lambda: self.count("Event.Looking") == looked, 10))
            time.sleep(1.5)
            self.quit(p)
            self.assertEqual(self.count("Event.Looking"), looked)
        self.assertEqual((self.count("Event.Found"), self.count("Event.Latest"), self.count("Event.Failed")), (1, 0, 0))
