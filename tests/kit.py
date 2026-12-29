"""What the tests share: a throwaway key, dummy apps, signed releases, and a server on this Mac that can lie."""
import hashlib, http.server, json, os, pathlib, plistlib, shutil, signal, subprocess, tempfile, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROJECT = "github.com/eliottwantz/Dummy"
NAME = "Dummy.app"
ID = "com.develiott.Dummy"
# A build folder of an earlier version of this package. The installed app, 1.0.0, is then made with it.
OLD_BUILD = os.environ.get("OLD_BUILD")


def run(*args, **more):
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, **more)
    if r.returncode != 0:
        raise RuntimeError(f"{args[0]} failed ({r.returncode}): {r.stdout}{r.stderr}")
    return r.stdout


def until(what, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.02)
    return what()


class Server:
    """Serves files from memory. `cut` closes the connection after so many bytes, and `slow` waits so long after each 20th."""

    def __init__(self):
        self.files, self.cut, self.slow, self.asked = {}, {}, {}, []
        me = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                me.asked.append(self.path)
                data = me.files.get(self.path)
                if data is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                data = data[: me.cut.get(self.path, len(data))]
                pause = me.slow.get(self.path, 0)
                part = len(data) // 20 + 1 if pause else len(data) + 1
                try:
                    for at in range(0, len(data), part):
                        self.wfile.write(data[at : at + part])
                        time.sleep(pause)
                except OSError:
                    pass

            def log_message(self, *_):
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.at = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


class Kit:
    """One folder with an installed app, its releases and its server."""

    def __init__(self, dir=None):
        self.top = pathlib.Path(tempfile.mkdtemp(prefix="blood-updater-test.")).resolve()
        self.home = pathlib.Path(dir).resolve() if dir else self.top / "home"
        self.home.mkdir(exist_ok=True)
        (self.home / "folder").mkdir(exist_ok=True)
        self.server = Server()
        run("packslip", "keygen", "-o", self.top / "test.key")
        self.key = (self.top / "test.pub").read_text()

    @property
    def app(self):
        return self.home / NAME

    def make(self, version, does="good", ident=ID, more=None, key=None, inside=None, into=None, sign=None):
        """Makes the app of a version, signed for this Mac only."""
        app = (into or self.top / f"made-{version}-{does}") / NAME
        shutil.rmtree(app.parent, ignore_errors=True) if not into else None
        (app / "Contents/MacOS").mkdir(parents=True)
        (app / "Contents/Resources/deep").mkdir(parents=True)
        build = pathlib.Path(OLD_BUILD) if OLD_BUILD and version == "1.0.0" else ROOT / "build"
        shutil.copy(build / "dummy", app / "Contents/MacOS/Dummy")
        about = {"version": inside or version, "key": key or self.key, "url": f"{self.server.at}/latest", "does": does, **(more or {})}
        (app / "Contents/Resources/dummy.json").write_text(json.dumps(about))
        (app / f"Contents/Resources/deep/only in {version} é.txt").write_text(version * 1000)
        os.symlink("deep", app / "Contents/Resources/link")
        with open(app / "Contents/Info.plist", "wb") as f:
            plistlib.dump({
                "CFBundleIdentifier": ident, "CFBundleName": "Dummy", "CFBundleExecutable": "Dummy", "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": version, "CFBundleVersion": version, "LSMinimumSystemVersion": "15.0", "LSUIElement": True,
                "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            }, f)
        # Without Apple's time stamp, which would tell a server of theirs about it.
        run("codesign", "--force", "--sign", sign or "-", *(["--options", "runtime", "--timestamp=none"] if sign else []), app, timeout=60)
        return app

    def install(self, version="1.0.0", **more):
        made = self.make(version, **more)
        shutil.copytree(made, self.app, symlinks=True)

    def release(self, version, app=None, key=None, project=PROJECT, min_macos="15.0", ident=ID, notes=None, change=None, since=(), level="-19", window="--long=27", **more):
        """Signs a release and serves it as the latest one."""
        app = app or self.make(version, **more)
        out = pathlib.Path(tempfile.mkdtemp(dir=self.top, prefix=f"release-{version}."))
        size, sha = run(ROOT / "build/release", "pack", app, out / "app.tar").split()
        file = f"Dummy-{version}.tar.zst"
        run("zstd", "-q", level, out / "app.tar", "-o", out / file)
        extra = {
            "schema": 1, "bundle_id": ident, "min_macos": min_macos, "patches": [],
            "notes": notes or [{"version": version, "text": f"What's new in {version}"}],
            "app": {"file": file, "size": (out / file).stat().st_size, "pack_size": int(size), "pack_sha256": sha},
        }
        assets = []
        for old in since:
            before = plistlib.loads((old / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]
            old_tar, patch = out / f"{before}.tar", f"Dummy-{before}-to-{version}.patch"
            old_sha = run(ROOT / "build/release", "pack", old, old_tar).split()[1]
            run("zstd", "-q", level, window, f"--patch-from={old_tar}", out / "app.tar", "-o", out / patch)
            extra["patches"].append({"file": patch, "size": (out / patch).stat().st_size, "from": before, "from_sha256": old_sha})
            assets += ["--resource", f"x-patch=asset:{out / patch}"]
            self.server.files[f"/{version}/{patch}"] = (out / patch).read_bytes()
        if change:
            change(extra)
        run("packslip", "create", "--key", key or self.top / "test.key", "--no-log", "--project", project, "--version", version,
            "--url-base", f"{self.server.at}/{version}", "--extension", "develiott.com/updater=" + json.dumps(extra), "-o", out / "slip", *assets,
            f"{out / file}:darwin/arm64")
        self.server.files[f"/{version}/{file}"] = (out / file).read_bytes()
        self.server.files["/latest"] = (out / "slip/packslip.sigstore.json").read_bytes()
        return f"/{version}/{file}"

    # ---- Running the app

    def start(self, *args):
        """Starts the installed app directly, so that the test knows its process."""
        return subprocess.Popen([self.app / "Contents/MacOS/Dummy", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def go(self, *args):
        """Starts the app, waits until it ends, and returns what it logged."""
        before = len(self.log())
        self.start(*args).wait(120)
        return self.log()[before:]

    def log(self):
        p = self.home / "log"
        return p.read_text().splitlines() if p.exists() else []

    def programs(self):
        """The dummy apps that run from this test's folder, helpers too."""
        return [int(l.split()[0]) for l in run("ps", "-axwwo", "pid=,comm=").splitlines() if f"{self.home}/" in l]

    def idle(self):
        """Waits until nothing runs from this test's folder any more."""
        return until(lambda: not self.programs(), 30)

    @property
    def dir(self):
        return self.home / f".{NAME}.update-{os.getuid()}"

    def state(self):
        p = self.dir / "state.json"
        try:
            return json.loads(p.read_text())
        except FileNotFoundError:
            return None

    def version(self):
        """The version in place, if the app there is whole."""
        run("codesign", "--verify", "--deep", "--strict", self.app)
        with open(self.app / "Contents/Info.plist", "rb") as f:
            return plistlib.load(f)["CFBundleShortVersionString"]

    def data(self):
        return (self.home / "data.txt").read_text()

    def close(self):
        for pid in self.programs():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.server.close()
        until(lambda: not self.programs(), 5)
        shutil.rmtree(self.top, ignore_errors=True)
