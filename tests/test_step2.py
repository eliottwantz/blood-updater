"""Patches, and the whole app as the way back."""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from kit import *
import test_step1

PATCH = "/1.1.0/Dummy-1.0.0-to-1.1.0.patch"
WHOLE = "/1.1.0/Dummy-1.1.0.tar.zst"


class Patches(test_step1.Case):
    def setUp(self):
        super().setUp()
        self.old = self.kit.make("1.0.0")
        shutil.copytree(self.old, self.kit.app, symlinks=True)

    def updates(self, way):
        k = self.kit
        self.has(k.go("--update"), f"by Way.{way}")
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")
        self.has(k.go(), "1.1.0 start first=true")

    def test_downloads_only_the_patch(self):
        k = self.kit
        # Signed for another version with a far larger download: the binary is the same, and the rest is small.
        k.release("1.1.0", since=[k.make("0.9.0"), self.old])
        # Another compiler makes quite another binary. Its patch only has to be smaller than the whole app.
        self.assertLess(len(k.server.files[PATCH]), len(k.server.files[WHOLE]) / (1 if OLD_BUILD else 5))
        self.updates("Patch")
        self.assertIn(PATCH, k.server.asked)
        self.assertNotIn(WHOLE, k.server.asked)

    def test_one_after_the_other(self):
        k = self.kit
        first = k.make("1.1.0")
        k.release("1.1.0", app=first, since=[self.old])
        self.updates("Patch")
        # What the patch made is the same as what the next one is made from.
        k.release("1.2.0", since=[self.old, first])
        self.has(k.go("--update"), "by Way.Patch")
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.2.0")

    def test_an_app_copied_by_the_finder(self):
        """Its times, attributes and quarantine aren't what they were when the patch was made."""
        k = self.kit
        k.release("1.1.0", since=[self.old])
        run("xattr", "-w", "com.apple.quarantine", "0081;00000000;Safari;", k.app / "Contents/Info.plist")
        run("chmod", "-R", "g+w", k.app)
        os.utime(k.app / "Contents/Info.plist", (1, 1))
        self.updates("Patch")

    def test_a_patch_that_is_no_use(self):
        def changed_app(k):
            (k.app / "Contents/.DS_Store").write_text("x")

        def spoil(data):
            return lambda k: k.server.files.__setitem__(PATCH, data(k.server.files[PATCH]))

        cases = {
            "the app was changed": changed_app,
            "gone": lambda k: k.server.files.pop(PATCH),
            "changed": spoil(lambda d: d[:50] + b"xxxx" + d[54:]),
            "cut": spoil(lambda d: d[:-10]),
            "lost on the way": lambda k: k.server.cut.__setitem__(PATCH, 20),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.kit = k = Kit()
                try:
                    old = k.make("1.0.0")
                    shutil.copytree(old, k.app, symlinks=True)
                    k.release("1.1.0", since=[old])
                    change(k)
                    self.updates("Whole")
                finally:
                    k.close()

    def test_a_signed_patch_that_makes_something_else(self):
        """A mistake at release time: the signature is right, and what it makes isn't the new version."""
        k = self.kit
        other, new = k.make("1.0.0", does="quit"), k.make("1.1.0")
        # Something for the patch to take from the old version, which the installed one doesn't have.
        noise = os.urandom(100_000)
        for app in (other, new):
            (app / "Contents/Resources/noise").write_bytes(noise)
            run("codesign", "--force", "--sign", "-", app)

        def swap(extra):
            # Says it starts from the installed app, but it was made from another one.
            extra["patches"][0]["from_sha256"] = run(ROOT / "build/release", "pack", self.old, k.top / "x.tar").split()[1]

        k.release("1.1.0", app=new, since=[other], change=swap)
        self.updates("Whole")

    def test_another_version_has_no_patch(self):
        k = self.kit
        k.release("1.1.0", since=[k.make("0.9.0")])
        self.updates("Whole")
