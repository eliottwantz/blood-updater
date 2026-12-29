"""Real updates of a real app bundle, with real processes. Run with `mise run test:apps`."""
import signal, sys, unittest
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from kit import *


class Case(unittest.TestCase):
    def setUp(self):
        self.kit = Kit()
        self.addCleanup(self.kit.close)

    def has(self, lines, text):
        self.assertTrue(any(text in l for l in lines), f"no '{text}' in:\n" + "\n".join(lines) + f"\nstate: {self.kit.state()}")

    def hasnt(self, lines, text):
        self.assertFalse(any(text in l for l in lines), "\n".join(lines))

    def ready(self, version="1.1.0", **more):
        """Installs 1.0.0 and has an update waiting for it to quit, which it does."""
        self.kit.install()
        self.kit.release(version, **more)
        self.has(self.kit.go("--update"), f"ready {version}")

    def clean(self):
        """Nothing is left of an update."""
        self.assertIsNone(self.kit.state())
        for left in ("other", "manifest", "data", "proved", "relaunch", "work"):
            self.assertFalse((self.kit.dir / left).exists(), left)


class Updates(Case):
    def test_updates_and_opens_again(self):
        k = self.kit
        k.install()
        k.release("1.1.0", notes=[{"version": "1.1.0", "text": "b"}, {"version": "1.0.5", "text": "a"}, {"version": "1.0.0", "text": "old"}])
        lines = k.go("--update", "--relaunch")
        self.has(lines, "note 1.1.0: b")
        self.has(lines, "note 1.0.5: a")
        self.hasnt(lines, "note 1.0.0")
        self.assertTrue(until(lambda: "1.1.0 end" in k.log()), k.log())
        self.has(k.log(), "1.1.0 start first=true blocked=no args=--again,it's \"quoted\"")
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")
        self.has(k.go(), "1.1.0 start first=false")
        self.clean()

    def test_from_an_app_that_macos_opened(self):
        """As from the Dock, where macOS looks after the app's programs in its own way."""
        k = self.kit
        k.install()
        k.release("1.1.0")
        run("open", "-g", k.app, "--args", "--update", "--relaunch")
        self.assertTrue(until(lambda: "1.1.0 end" in k.log()), k.log())
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")

    def test_waits_for_the_next_start_without_relaunch(self):
        self.ready()
        self.assertTrue(self.kit.idle())
        self.assertEqual(self.kit.version(), "1.1.0")
        self.hasnt(self.kit.log(), "1.1.0 start")
        self.has(self.kit.go(), "1.1.0 start first=true")

    def test_nothing_changes_while_the_app_is_open(self):
        k = self.kit
        k.install()
        k.release("1.1.0")
        p = k.start("--update", "--stay")
        until(lambda: any("ready" in l for l in k.log()))
        time.sleep(1)
        self.assertEqual(k.version(), "1.0.0")
        # However it ends.
        p.kill()
        p.wait()
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")

    def test_the_second_of_two_updates_before_a_restart_wins(self):
        k = self.kit
        k.install()
        k.release("1.1.0")
        p = k.start("--update", "--stay")
        until(lambda: any("ready 1.1.0" in l for l in k.log()))
        k.release("1.2.0", does="crash")
        q = k.start("--update")
        q.wait(60)
        self.has(k.log(), "ready 1.2.0")
        p.kill()
        p.wait()
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.2.0")
        # The one to go back to is the one that ran, not the one between.
        k.go(), k.go()
        self.assertTrue(k.idle() and k.version() == "1.0.0")

    def test_a_window_proves_it(self):
        self.ready(does="window")
        self.kit.idle()
        self.has(self.kit.go(), "first=true")
        self.assertTrue((self.kit.dir / "proved").exists())
        self.has(self.kit.go(), "first=false")
        self.clean()

    def test_odd_names(self):
        self.kit.close()
        self.kit = Kit()
        self.addCleanup(self.kit.close)
        self.kit.home = self.kit.top / "my \"apps\" é $HOME `x` 'y'"
        (self.kit.home / "folder").mkdir(parents=True)
        self.test_updates_and_opens_again()

    def test_needs_a_later_macos(self):
        self.kit.install()
        self.kit.release("1.1.0", min_macos="99.1")
        self.has(self.kit.go("--update"), "needs-macos 1.1.0 99.1")

    def test_an_app_replaced_by_hand_is_left_alone(self):
        self.ready()
        k = self.kit
        k.idle()
        shutil.rmtree(k.app)
        k.install("1.5.0")
        self.has(k.go(), "1.5.0 start first=false")
        k.idle()
        self.assertEqual(k.version(), "1.5.0")
        self.clean()


class Undoes(Case):
    def test_a_crash_at_the_first_start(self):
        k = self.kit
        self.ready(does="crash")
        k.idle()
        self.has(k.go(), "1.1.0 start first=true")
        self.assertEqual(k.data(), "by-1.1.0")
        self.assertTrue((k.home / "new.txt").exists())
        self.hasnt(k.go(), "start")
        self.assertTrue(until(lambda: any("news" in l for l in k.log())), k.log())
        k.idle()
        self.assertEqual(k.version(), "1.0.0")
        # This app can end before the helper sees that it opened, and is opened once more then.
        lines = k.log()
        lines = lines[max(i for i, l in enumerate(lines) if l.startswith("1.1.0")) + 1:]
        # The old version finds its own data, in the file, in the folder, and where there was none.
        self.has(lines, "1.0.0 data by-1.0.0 new false folder by-1.0.0")
        self.has(lines, "news News.Undone { version: 1.1.0 }")
        self.assertEqual((k.dir / "after/0").read_text(), "by-1.1.0")
        self.clean()
        # It's told once, and that version isn't offered again, but a later one is.
        lines = k.go("--update")
        self.hasnt(lines, "news")
        self.has(lines, "1.0.0 nothing")
        k.release("1.2.0")
        self.has(k.go("--update"), "ready 1.2.0")
        k.idle()
        self.assertEqual(k.version(), "1.2.0")

    def test_a_second_copy_at_the_first_start_isnt_a_crash(self):
        k = self.kit
        self.ready()
        k.idle()
        p = k.start("--stay")
        until(lambda: (k.dir / "proved").exists())
        (k.dir / "proved").unlink()
        self.has(k.go(), "1.1.0 start first=false")
        self.assertEqual(k.state()["phase"], "Trial")
        p.kill()
        p.wait()
        k.go()
        # Reading an app while it's exchanged would see some of each.
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.0.0")

    def test_a_mac_that_went_down_gets_one_more_try(self):
        k = self.kit
        self.ready(does="crash")
        k.idle()
        k.go()
        s = k.state()
        for tries, first in ((1, True), (2, False)):
            s = k.state()
            self.assertEqual(s["starts"], tries)
            (k.dir / "state.json").write_text(json.dumps({**s, "boot": "another"}))
            lines = k.go()
            (self.has if first else self.hasnt)(lines, "1.1.0 start first=true")
        self.assertTrue(k.idle() and k.version() == "1.0.0")


class Stops(Case):
    """Stops dead at each step, as a power cut would, and starts the app after it."""

    def stop(self, point):
        (self.kit.home / "stop_at").write_text(point)

    def test_in_a_swap(self):
        for point, there in (("before-swap", "1.0.0"), ("swapping", "1.0.0"), ("swapped", "1.1.0"), ("trial", "1.1.0")):
            with self.subTest(point):
                k = self.kit = Kit()
                try:
                    self.stop(point)
                    self.ready()
                    self.assertTrue(k.idle())
                    self.assertEqual(k.version(), there)
                    self.stop("")
                    self.has(k.go(), f"{there} start first={str(there == '1.1.0').lower()}")
                    self.assertTrue(k.idle())
                    self.assertEqual(k.version(), "1.1.0")
                    if there == "1.0.0":
                        self.has(k.go(), "1.1.0 start first=true")
                    self.has(k.go(), "1.1.0 start first=false")
                    self.assertEqual(k.data(), "by-1.1.0")
                    self.clean()
                finally:
                    k.close()

    def test_in_an_undo(self):
        for point, there in (("before-undo", "1.1.0"), ("undone", "1.0.0")):
            with self.subTest(point):
                k = self.kit = Kit()
                try:
                    self.ready(does="crash")
                    k.idle()
                    k.go()
                    self.stop(point)
                    k.go()
                    self.assertTrue(k.idle())
                    self.assertEqual(k.version(), there)
                    self.stop("")
                    k.go()
                    self.assertTrue(until(lambda: any("1.0.0 data by-1.0.0 new false" in l for l in k.log()[4:])), k.log())
                    self.assertTrue(k.idle())
                    self.assertEqual(k.version(), "1.0.0")
                    self.has(k.log(), "news News.Undone")
                    self.clean()
                finally:
                    k.close()


class Refuses(Case):
    def refused(self, why, change=lambda: None):
        change()
        lines = self.kit.go("--update")
        self.has(lines, why)
        self.kit.idle()
        self.assertEqual(self.kit.version(), "1.0.0")
        self.clean()

    def setUp(self):
        super().setUp()
        self.kit.install()

    def test_changed_downloads(self):
        k = self.kit
        path = k.release("1.1.0")
        good = k.server.files[path]
        flipped = bytearray(good)
        flipped[len(good) // 2] ^= 1
        for name, data, why in (
            ("flipped", bytes(flipped), "it isn't what was signed"), ("short", good[:-1], "it isn't as large"),
            ("long", good + b"x", "larger than it should be"), ("missing", None, "answered 404"),
        ):
            with self.subTest(name):
                self.refused(why, lambda: k.server.files.__setitem__(path, data))
        k.server.files[path] = good
        k.server.cut[path] = 1000
        self.refused("Error.Network")
        k.server.cut.clear()
        self.has(k.go("--update"), "ready 1.1.0")

    def test_other_signers(self):
        k = self.kit
        run("packslip", "keygen", "-o", k.top / "other.key")
        self.refused("isn't signed with this app's key", lambda: k.release("1.1.0", key=k.top / "other.key"))
        self.refused("for another app", lambda: k.release("1.1.0", project="github.com/eliottwantz/Other"))
        self.refused("for another app", lambda: k.release("1.1.0", ident="com.develiott.Other"))
        k.release("1.1.0")
        b = json.loads(k.server.files["/latest"])
        import base64
        said = base64.b64decode(b["dsseEnvelope"]["payload"]).replace(b'"1.1.0"', b'"1.9.0"')
        b["dsseEnvelope"]["payload"] = base64.b64encode(said).decode()
        self.refused("isn't signed with this app's key", lambda: k.server.files.__setitem__("/latest", json.dumps(b).encode()))
        self.refused("signature can't be read", lambda: k.server.files.__setitem__("/latest", b"<html>"))

    def test_older_and_same_versions(self):
        for v in ("0.9.0", "1.0.0", "1.0.0-beta.1"):
            self.refused("1.0.0 nothing", lambda: self.kit.release(v))

    def test_apps_that_arent_what_they_should_be(self):
        k = self.kit
        def unsealed():
            app = k.make("1.1.0")
            (app / "Contents/Resources/extra.txt").write_text("x")
            k.release("1.1.0", app=app)
        self.refused("macOS says its signature isn't right", unsealed)
        self.refused("macOS says its signature isn't right", lambda: k.release("1.1.0", app=k.make("1.1.0", ident="com.develiott.Other")))
        self.refused("another version", lambda: k.release("1.1.0", app=k.make("1.0.9")))
        self.refused("doesn't start", lambda: k.release("1.1.0", does="broken"))
        self.refused("aren't what was signed", lambda: k.release("1.1.0", change=lambda e: e["app"].update(pack_sha256="0" * 64)))
        self.refused("later version of the updater", lambda: k.release("1.1.0", change=lambda e: e.update(schema=2)))

    def test_a_ready_update_that_was_changed(self):
        k = self.kit
        k.release("1.1.0")
        p = k.start("--update", "--stay")
        until(lambda: any("ready" in l for l in k.log()))
        with open(k.dir / "other/Contents/MacOS/Dummy", "r+b") as f:
            f.seek(5000)
            f.write(b"evil")
        p.kill()
        p.wait()
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.0.0")
        self.has(k.go(), "news News.Failed")
        self.clean()

    def forged(self, change):
        """A signed update waits, and another program of this user changes what's written about it."""
        k = self.kit
        k.release("1.1.0")
        p = k.start("--update", "--stay")
        self.assertTrue(until(lambda: any("ready" in l for l in k.log())))
        change()
        p.kill()
        p.wait()
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.0.0")
        self.has(k.go(), "news News.Failed")
        self.clean()

    def plant(self, version):
        """Puts a real app of another version there, with a state that says it's the update."""
        k = self.kit
        app = k.make(version)
        shutil.rmtree(k.dir / "other")
        shutil.copytree(app, k.dir / "other", symlinks=True)
        sha = run(ROOT / "build/release", "pack", app, k.top / "planted.tar").split()[1]
        (k.dir / "state.json").write_text(json.dumps({**k.state(), "version": version, "sha256": sha}))

    def test_an_old_version_put_in_the_place_of_an_update(self):
        self.forged(lambda: self.plant("0.9.0"))

    def test_an_old_version_with_its_own_signed_manifest(self):
        def change():
            self.kit.release("0.9.0")
            self.plant("0.9.0")
            (self.kit.dir / "manifest").write_bytes(self.kit.server.files["/latest"])
        self.forged(change)

    def test_a_later_version_that_was_never_signed(self):
        self.forged(lambda: self.plant("1.2.0"))

    def test_the_helpers_argument_never_opens_the_app(self):
        k = self.kit
        for args in ([], ["x"], ["install", "x"], ["probe", "x"]):
            self.assertEqual(k.go("--blood-updater", *args), [])

    def test_an_app_for_a_team_refuses_one_signed_by_nobody(self):
        k = self.kit
        shutil.rmtree(k.app)
        k.install(more={"team": "YOURTEAM01"})
        self.refused("macOS says its signature isn't right", lambda: k.release("1.1.0"))


@unittest.skipUnless(os.environ.get("DEVELOPER_ID"), "needs DEVELOPER_ID, the team whose Developer ID to sign with")
class Teams(Case):
    """With a real certificate, so only when asked: DEVELOPER_ID=TEAM mise run test:apps Teams"""

    def setUp(self):
        super().setUp()
        self.team = os.environ["DEVELOPER_ID"]
        named = [l.split()[1] for l in run("security", "find-identity", "-v", "-p", "codesigning").splitlines() if "Developer ID Application" in l and f"({self.team})" in l]
        self.sign = named[0]
        self.kit.install(sign=self.sign, more={"team": self.team})

    def test_updates_to_one_by_the_same_team(self):
        k = self.kit
        k.release("1.1.0", sign=self.sign, more={"team": self.team}, since=[k.top / "made-1.0.0-good" / NAME])
        self.has(k.go("--update", "--relaunch"), "by Way.Patch")
        self.assertTrue(until(lambda: "1.1.0 end" in k.log()), k.log())
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")
        self.assertIn(f"TeamIdentifier={self.team}", subprocess.run(["codesign", "-dv", k.app], capture_output=True, text=True).stderr)
        self.has(k.go(), "1.1.0 start first=false")
        self.clean()

    def test_undoes_one_by_the_same_team(self):
        k = self.kit
        k.release("1.1.0", does="crash", sign=self.sign, more={"team": self.team})
        self.has(k.go("--update"), "ready 1.1.0")
        self.assertTrue(k.idle())
        k.go()
        k.go()
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.0.0")

    def test_refuses_one_signed_by_nobody(self):
        k = self.kit
        k.release("1.1.0", more={"team": self.team})
        self.has(k.go("--update"), "macOS says its signature isn't right")
        self.assertEqual(k.version(), "1.0.0")

    def test_an_app_that_names_another_team_never_updates(self):
        k = self.kit
        for team in ("", "AAAAAAAAAA"):
            shutil.rmtree(k.app)
            k.install(sign=self.sign, more={"team": team})
            k.release("1.1.0", sign=self.sign, more={"team": self.team})
            self.has(k.go("--update"), "Blocked.Setup")
            self.assertEqual(k.version(), "1.0.0")


class Places(Case):
    def test_a_folder_that_cant_be_changed(self):
        k = self.kit
        k.install()
        k.release("1.1.0")
        (k.home / "log").touch()
        k.home.chmod(0o555)
        self.addCleanup(k.home.chmod, 0o755)
        lines = k.go("--update")
        self.has(lines, "blocked=Blocked.ReadOnly")
        self.has(lines, "error Error.Blocked { why: Blocked.ReadOnly }")
        self.assertEqual(k.server.asked, [])

    def test_two_copies_open(self):
        k = self.kit
        k.install()
        k.release("1.1.0")
        other = k.start("--stay")
        until(lambda: any("start" in l for l in k.log()))
        self.has(k.go("--update", "--relaunch"), "OthersOpen { count: 1 }")
        time.sleep(1)
        self.assertEqual(k.version(), "1.0.0")
        self.assertIsNone(other.poll())
        (k.home / "quit").touch()
        other.wait(20)
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")

    def test_two_copies_updating_at_once(self):
        k = self.kit
        k.install()
        k.release("1.1.0")
        both = [k.start("--update") for _ in range(4)]
        [p.wait(60) for p in both]
        self.has(k.log(), "ready 1.1.0")
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")
        self.has(k.go(), "1.1.0 start first=true")

    def test_opening_it_between_the_last_look_and_the_exchange(self):
        k = self.kit
        (k.home / "stop_at").write_text("pause:exchanging")
        self.ready()
        self.assertTrue(until(lambda: (k.state() or {}).get("phase") == "Swapping"))
        p = k.start("--stay")
        # It opened from the old version, so that's put back under it, and the update waits again.
        self.assertTrue(until(lambda: k.log()[-1].startswith("1.0.0 data")), k.log())
        self.assertEqual(k.state()["phase"], "Ready")
        self.assertEqual(k.version(), "1.0.0")
        (k.home / "stop_at").write_text("")
        (k.home / "quit").touch()
        p.wait(20)
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")
        self.hasnt(k.log(), "news")

    def opening_it_all_the_time(self):
        k = self.kit
        self.ready()
        end = time.monotonic() + 3
        while time.monotonic() < end:
            p = k.start()
            time.sleep(0.01)
            p.wait(30)
        self.assertTrue(k.idle())
        self.hasnt(k.log(), "news")
        k.go()
        k.idle()
        self.assertEqual(k.version(), "1.1.0")

    # A race, so it's run a few times, and beside each other.
    for i in range(5):
        locals()[f"test_opening_it_all_the_time_during_the_swap_{i}"] = lambda self: self.opening_it_all_the_time()
    del i


class Disks(Case):
    """On small disk images of its own."""

    def disk(self, megabytes, fs="APFS"):
        k = self.kit
        image, at = k.top / "disk.dmg", k.top / "disk"
        run("hdiutil", "create", "-quiet", "-size", f"{megabytes}m", "-fs", fs, "-volname", "BUTEST", image)
        run("hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", at, image)
        self.addCleanup(lambda: subprocess.run(["hdiutil", "detach", "-quiet", "-force", at]))
        k.home = at.resolve()
        (k.home / "folder").mkdir()
        k.install()

    def fill(self, leave):
        """Takes all there is, then gives some back."""
        with open(self.kit.home / "filler", "wb", buffering=0) as f:
            size = 0
            try:
                while True:
                    size += f.write(os.urandom(1 << 20))
            except OSError:
                pass
            os.fsync(f.fileno())
            f.truncate(max(0, size - leave))
            os.fsync(f.fileno())

    def test_too_little_space_is_said_before_the_download(self):
        self.disk(100)
        path = self.kit.release("1.1.0")
        self.fill(5_000_000)
        self.has(self.kit.go("--update"), "error Error.DiskFull")
        self.assertNotIn(path, self.kit.server.asked)
        self.assertEqual(self.kit.version(), "1.0.0")

    def test_a_disk_that_fills_up_on_the_way(self):
        self.disk(100)
        k = self.kit
        path = k.release("1.1.0")
        case = self

        class Fills(dict):
            def get(self, key, other=None):
                if key == path:
                    case.fill(300_000)
                return super().get(key, other)

        k.server.files = Fills(k.server.files)
        self.has(k.go("--update"), "error Error.DiskFull")
        self.assertEqual(k.version(), "1.0.0")
        self.clean()
        k.server.files = dict(k.server.files)
        (k.home / "filler").unlink()
        self.has(k.go("--update"), "ready 1.1.0")
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")

    def test_a_disk_that_cant_exchange(self):
        self.disk(40, "ExFAT")
        self.has(self.kit.go("--update"), "blocked=Blocked.Disk")

    def test_an_app_opened_from_its_disk_image(self):
        k = self.kit
        files = k.top / "files"
        shutil.copytree(k.make("1.0.0"), files / NAME, symlinks=True)
        image, at = k.top / "disk.dmg", pathlib.Path(f"/Volumes/blood-updater-test-{os.getpid()}")
        run("hdiutil", "create", "-quiet", "-volname", at.name, "-fs", "APFS", "-format", "UDZO", "-srcfolder", files, image)
        run("hdiutil", "attach", "-quiet", "-readonly", "-nobrowse", image)
        self.addCleanup(lambda: subprocess.run(["hdiutil", "detach", "-quiet", "-force", at]))
        # It can't log there.
        r = subprocess.run([at / NAME / "Contents/MacOS/Dummy", "--blocked"], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "Blocked.NotMoved")


if __name__ == "__main__":
    unittest.main()
