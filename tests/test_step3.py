"""The release command, from an app to an update that the installed one takes. `gh` is a stand-in: nothing leaves this Mac."""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from kit import *
import test_step1

# Keeps releases in folders, and writes down what it was asked.
GH = r'''#!/usr/bin/env python3
import json, os, pathlib, shutil, sys
a, top = sys.argv[1:], pathlib.Path(os.environ["FAKE_GH"])
with open(top / "asked", "a") as f: f.write(json.dumps(a) + "\n")
def files(rest):
    return [x for x in rest if os.path.isfile(x)]
if a[0] == "api":
    print(json.dumps([{"tag_name": d.name, "draft": (d / ".draft").exists(), "assets": [{"name": f.name} for f in d.iterdir()]} for d in top.iterdir() if d.is_dir()]))
elif a[:2] == ["release", "download"]:
    to = pathlib.Path(a[a.index("--dir") + 1]); to.mkdir(parents=True, exist_ok=True)
    for f in (top / a[2]).iterdir():
        if f.name == "packslip.sigstore.json" or f.name.endswith(".tar.zst"): shutil.copy(f, to)
elif a[:2] == ["release", "create"]:
    d = top / a[2]; d.mkdir(); (d / ".draft").touch()
    for f in files(a[3:]): shutil.copy(f, d)
    print("https://github.com/eliottwantz/Dummy/releases/tag/untagged")
elif a[:2] == ["release", "upload"]:
    for f in files(a[3:]): shutil.copy(f, top / a[2])
else: sys.exit(1)
'''
# The real one, except that it can't sign into the public log.
PACKSLIP = """#!/bin/bash
case "$1 $*" in
  create\\ *--no-log*) ;;
  create\\ *) echo "a test tried to use the public log" >&2; exit 1 ;;
esac
exec '{}' "$@"
"""
LOG = "# Changelog\n\n## 1.2.0\nthird\n\n## 1.1.0\nsecond\n\n## 1.0.0\nfirst\n"


class Releases(test_step1.Case):
    def setUp(self):
        super().setUp()
        k = self.kit
        (k.top / "log.md").write_text(LOG)
        self.gh = k.top / "github"
        self.gh.mkdir()
        tools = k.top / "tools"
        tools.mkdir()
        (tools / "gh").write_text(GH)
        (tools / "gh").chmod(0o755)
        # Whatever goes wrong, a test never signs anything into the public log.
        (tools / "packslip").write_text(PACKSLIP.format(shutil.which("packslip")))
        (tools / "packslip").chmod(0o755)
        self.env = {**os.environ, "FAKE_GH": str(self.gh), "PATH": f"{tools}:{os.environ['PATH']}"}

    def make(self, app, *more, key=("--key-command", None), rehearse=True):
        k = self.kit
        version = plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]
        out = k.top / f"out {version}"
        name, value = key
        args = [ROOT / "build/release", "make", "--app", app, "--project", PROJECT, "--public-key", k.top / "test.pub",
                "--changelog", k.top / "log.md", "--out", out, name, value or f"cat '{k.top}/test.key'"]
        if rehearse:
            args.append("--rehearse")
        r = subprocess.run([str(a) for a in [*args, *more]], capture_output=True, text=True, env=self.env)
        return r, out

    def made(self, app, *more, **how):
        r, out = self.make(app, *more, **how)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return out

    def serve(self, version, out):
        for f in out.iterdir():
            self.kit.server.files[f"/{version}/{f.name}"] = f.read_bytes()
        self.kit.server.files["/latest"] = (out / "packslip.sigstore.json").read_bytes()

    def at(self, version):
        return "--url-base", f"{self.kit.server.at}/{version}"

    def test_apps_update_to_what_it_makes(self):
        k = self.kit
        apps = {v: k.make(v) for v in ("1.0.0", "1.1.0", "1.2.0")}
        shutil.copytree(apps["1.0.0"], k.app, symlinks=True)
        one = self.made(apps["1.0.0"], *self.at("1.0.0"))
        two = self.made(apps["1.1.0"], *self.at("1.1.0"), "--previous", one)
        three = self.made(apps["1.2.0"], *self.at("1.2.0"), "--previous", one, "--previous", two)
        self.assertEqual(sorted(f.name for f in three.iterdir()), [
            "Dummy-1.0.0-to-1.2.0.patch", "Dummy-1.1.0-to-1.2.0.patch", "Dummy-1.2.0.tar.zst", "packslip.sigstore.json"])
        run("packslip", "verify", three / "packslip.sigstore.json", "--pubkey", k.top / "test.pub", "--allow-unlogged",
            "--artifact", three / "Dummy-1.2.0.tar.zst")
        self.serve("1.2.0", three)
        lines = k.go("--update")
        for text in ("note 1.2.0: third", "note 1.1.0: second", "by Way.Patch", "ready 1.2.0"):
            self.has(lines, text)
        self.hasnt(lines, "note 1.0.0")
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.2.0")

    def test_refuses_what_couldnt_be_updated(self):
        k = self.kit
        run("packslip", "keygen", "-o", k.top / "other.key")
        good = k.make("1.1.0")
        unsealed = k.make("1.1.0", does="quit")
        (unsealed / "Contents/Resources/x").write_text("x")
        other = k.top / "other-out"
        cases = [
            ("no notes for 1.7.0", k.make("1.7.0"), [], {}),
            ("doesn't start", k.make("1.1.0", does="broken"), [], {}),
            ("signature isn't right", unsealed, [], {}),
            ("doesn't have this public key", k.make("1.1.0", does="window", key=(k.top / "other.pub").read_text()), [], {}),
            ("isn't signed with this app's key", good, [], {"key": ("--key", k.top / "other.key")}),
            ("failed", good, [], {"key": ("--key-command", "false")}),
            ("signature isn't right", good, ["--team", "YOURTEAM01"], {"rehearse": False}),
        ]
        for why, app, more, how in cases:
            with self.subTest(why):
                shutil.rmtree(k.top / "out 1.1.0", ignore_errors=True)
                r, _ = self.make(app, *more, **how)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(why, r.stderr)

    def test_an_earlier_release_that_was_changed(self):
        k = self.kit
        one = self.made(k.make("1.0.0"))
        f = one / "Dummy-1.0.0.tar.zst"
        f.write_bytes(f.read_bytes()[:-1] + b"x")
        r, _ = self.make(k.make("1.1.0"), "--previous", one)
        self.assertIn("isn't what was signed", r.stderr)

    def test_a_relative_path(self):
        app = self.kit.make("1.0.0")
        out = self.kit.top / "relative"
        k = self.kit
        run(ROOT / "build/release", "make", "--app", f"{app.parent.name}/{NAME}/", "--project", PROJECT, "--public-key", "test.pub", "--rehearse",
            "--changelog", "log.md", "--out", "relative", "--key", "test.key", cwd=k.top, env=self.env)
        self.assertTrue((out / "packslip.sigstore.json").exists())

    def test_says_early_what_cant_go_along(self):
        app = self.kit.make("1.0.0")
        dmg = self.kit.top / "Dummy-1.0.0.dmg"
        dmg.write_text("a disk image")
        checksum = self.kit.top / "Dummy-1.0.0.dmg.sha256"
        checksum.write_text("x")
        for bad, why in ((checksum, "can't be signed with --also"), (self.kit.top / "none.dmg", "there's no")):
            r, out = self.make(app, "--also", bad)
            self.assertIn(why, r.stderr)
            self.assertNotIn("Checking", r.stdout)
            self.assertFalse(out.exists())
        self.assertTrue((self.made(app, "--also", dmg) / dmg.name).exists())

    def test_never_overwrites_a_folder(self):
        k = self.kit
        app = k.make("1.0.0")
        out = self.made(app)
        r, _ = self.make(app)
        self.assertIn("isn't empty", r.stderr)
        self.assertTrue((out / "packslip.sigstore.json").exists())

    def test_the_key_is_never_shown_or_left(self):
        k = self.kit
        out = self.made(k.make("1.0.0"))
        secret = (k.top / "test.key").read_text().strip()
        for f in out.iterdir():
            self.assertNotIn(secret.encode(), f.read_bytes())
        r, _ = self.make(k.make("1.1.0"), "--project", "bad")
        self.assertNotIn(secret, r.stdout + r.stderr)

    def test_a_large_app_gets_a_small_patch(self):
        """Larger than zstd's usual reach, with what's shared at the far end."""
        k = self.kit
        noise = os.urandom(150_000_000)
        apps = []
        for v in ("1.0.0", "1.1.0"):
            app = k.make(v)
            (app / "Contents/Resources/large").write_bytes(noise + v.encode())
            run("codesign", "--force", "--sign", "-", app)
            apps.append(app)
        shutil.copytree(apps[0], k.app, symlinks=True)
        # The whole app isn't needed here, so the old one is written by hand, quickly.
        k.release("1.1.0", app=apps[1], since=[apps[0]], level="-3", window="--long=29")
        self.assertLess(len(k.server.files["/1.1.0/Dummy-1.0.0-to-1.1.0.patch"]), 1_000_000)
        start = time.monotonic()
        self.has(k.go("--update"), "by Way.Patch")
        self.assertLess(time.monotonic() - start, 30)
        self.assertTrue(k.idle())
        self.assertEqual(k.version(), "1.1.0")


    def test_drafts_with_patches_from_the_releases_on_github(self):
        k = self.kit

        def draft(app):
            version = plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]
            return subprocess.run([str(a) for a in (ROOT / "build/draft", k.top / "tools/gh", app, k.top / "test.key", k.top / "test.pub", k.top / "log.md", k.top / f"draft {version}")],
                                  capture_output=True, text=True, env=self.env)

        for v in ("1.0.0", "1.1.0", "1.2.0"):
            r = draft(k.make(v))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((self.gh / f"v{v}/.draft").exists())
            if v != "1.1.0":
                # Published, as the user would. 1.1.0 stays a draft, which nobody has installed.
                (self.gh / f"v{v}/.draft").unlink()
        self.assertEqual(sorted(f.name for f in (self.gh / "v1.2.0").iterdir()), ["Dummy-1.0.0-to-1.2.0.patch", "Dummy-1.2.0.tar.zst", "packslip.sigstore.json"])
        asked = [json.loads(l) for l in (self.gh / "asked").read_text().splitlines()]
        self.assertEqual([a[1] for a in asked if a[0] == "release"][-3:], ["download", "create", "upload"])
        self.assertTrue(asked[-1][-1].endswith("packslip.sigstore.json"))
        self.assertIn("--draft", asked[-2])
        self.assertFalse(any(x.endswith("packslip.sigstore.json") for x in asked[-2]))
        # The same version again.
        shutil.rmtree(k.top / "draft 1.2.0")
        self.assertIn("already has a v1.2.0 release", draft(k.top / "made-1.2.0-good" / NAME).stderr)
