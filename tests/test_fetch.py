"""Using the package the way other apps do: fetched from a Git repository at a tag. The workspace hides what's wrong with that."""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from kit import *
import unittest
import re

APP = '''namespace app

pub fn main() -> u8 {
    provide { std.sys.Host, updater.Mac } {
        match move updater.begin(updater.Config { project: "github.com/a/b", key: "", bundle_id: "a.b", version: "3.2.1", signer: .Anyone }) {
            .Go { updater } => { let _ = updater.blocked(); 0 }
            .Exit { code } => code
        }
    }
}
'''

# Draws the README's app to pictures.
SHOW = '''
priv fn tour(at: u64) -> Option<(updater.Event, updater_ui.Event)> {
    let version = "2.0.0"
    let notes: Vec<updater.Note> = [updater.Note { version: "2.0.0", text: "- **Search** in every file\\n- Opens twice as fast" }, updater.Note { version: "1.1.0", text: "- Fixes a crash when a file is empty" }]
    match at {
        0 => .Some((.Found { version, notes, size: 10 }, .Notes { on: false }))
        1 => .Some((.Looking, .Notes { on: true }))
        2 => .Some((.Getting { got: 42, all: 100 }, .Notes { on: false }))
        3 => .Some((.Ready { version }, .Notes { on: false }))
        4 => .Some((.Failed { error: .Network { why: "The network connection was lost." } }, .Notes { on: false }))
        _ => .None
    }
}

pub fn main() -> u8 {
    provide { std.sys.Host, ui.WindowHost, updater.Mac } {
        let u = match move updater.begin(updater.Config { project: "github.com/a/b", key: "", bundle_id: "a.b", version: "1.0.0", signer: .Anyone }) {
            .Go { updater } => move updater
            .Exit { code } => return code
        }
        let s = State { h: 300.0 }
        s.updates.stuck = if u.blocked() is .Some(b) { b.say() } else { "" }
        let r = ui.app.Runner.open_headless<ui.app.Main, Msg>()
        defer r.close()
        let (at, still): (u64, u64) = (0, 0)
        while r.next(
            mut s,
            { _s, mut sh =>
                sh.window_with(ui.app.MAIN, "App", ui.app.WindowSpec { kind: .Standard { initial_size: ui.Size { w: 760.0, h: 300.0 }, min: .None, toolbar: .None }, theme: .Dark })
                sh.every("next", std.time.millis(16), .Toast(.End { seq: 0 }))
            },
            { _w, s, mut v => draw(s, mut v) },
            { mut s, move msg, mut cmds => update(mut s, move msg, mut cmds) },
        ) {
            still += 1
            if still == 1 {
                let .Some((a, b)) = tour(at) else { return 0 }
                for m in [Msg.Update(.Updater { event: move a }), .Update(move b)] { let _ = r.send(mut s, ui.app.MAIN, m.clone(), { mut s, move msg, mut cmds => update(mut s, move msg, mut cmds) }) }
            }
            if still < 45 { continue }
            still = 0
            let file = "${std.os.args()[0]}/$at.png"
            let ok = false
            let _ = r.with_window(ui.app.MAIN) { mut w => ok = w.screenshot(file) }
            if !ok { return 1 }
            at += 1
        }
        1
    }
}
'''

# The README's app with the window only has to build: `test_window.py` opens the window.
RUN_WINDOW = '''
pub fn main() -> u8 {
    provide { std.sys.Host, ui.WindowHost, updater_window.Mac } {
        if std.os.args().len() > 1 { let s = State {}; run(mut s, updater_window.wake()) }
        0
    }
}
'''


class Fetch(unittest.TestCase):
    def fetched(self):
        """A folder with a copy of this repository, tagged v9.9.9, and one for an app."""
        top = pathlib.Path(tempfile.mkdtemp(prefix="blood-updater-test.")).resolve()
        self.addCleanup(shutil.rmtree, top, True)
        repo, app = top / "repo", top / "app"
        # The files as they are now, committed or not.
        for f in run("git", "ls-files", "--cached", "--others", "--exclude-standard", cwd=ROOT).splitlines():
            if (ROOT / f).is_file():
                (repo / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / f, repo / f)
        git = ["git", "-C", repo, "-c", "user.name=test", "-c", "user.email=test@localhost", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
        run(*git, "init", "-q")
        run(*git, "add", "-A")
        run(*git, "commit", "-q", "-m", "test")
        run(*git, "tag", "v9.9.9")
        (app / "src").mkdir(parents=True)
        shutil.copy(ROOT / "mise.toml", app)
        return top, repo, app

    def build(self, top, app, code, deps):
        (app / "src/main.blood").write_text(code)
        (app / "package.blood").write_text(f'''Package {{
    name: "app"
    src: "src"
    entry: "app.main"
    deps: [
        {deps}
    ]
}}
''')
        blood = run("mise", "which", "blood", cwd=ROOT).strip()
        run(blood, "pkg", "lock", cwd=app)
        run(blood, "build", "app.main", "-o", top / "out", cwd=app)

    def test_an_app_that_fetches_it_at_a_tag(self):
        top, repo, app = self.fetched()
        self.build(top, app, APP, f'Dep {{ name: "updater", source: .Git {{ url: "file://{repo}", tag: "v9.9.9", path: "updater" }}, caps: [.Fs, .Process, .Env, .Clock, .Stdio], allow_ffi: true }}')
        self.assertEqual(run(top / "out", "--blood-updater", "probe").strip(), "blood-updater 3.2.1")

    def readme(self, package, show, more, pictures):
        """Builds the README's app that has `package`, and lets it draw itself."""
        top, repo, app = self.fetched()
        blocks = re.findall(r"```blood\n(.*?)```", (ROOT / "README.md").read_text(), re.S)
        lines = [b for b in blocks if b.startswith("Dep ")]
        deps = lines[0] + "".join(b for b in lines if f'"{package}"' in b)
        self.assertEqual(deps.count("blood-updater.git"), 2)
        deps = re.sub(r'url: "[^"]*blood-updater.git", tag: "[^"]*"', f'url: "file://{repo}", tag: "v9.9.9"', deps)
        code, = [b for b in blocks if b.startswith("namespace app") and f"{package}." in b]
        # A package that a package needs may only be in a local folder in tests.
        os.environ["BLOOD_PKG_ALLOW_LOCAL"] = "1"
        self.addCleanup(os.environ.pop, "BLOOD_PKG_ALLOW_LOCAL")
        self.build(top, app, code + show, deps + more)
        run(top / "out", top)
        self.assertEqual(len(list(top.glob("*.png"))), pictures)
        if os.environ.get("SHOTS"):
            for f in top.glob("*.png"):
                shutil.copy(f, pathlib.Path(os.environ["SHOTS"]) / f"{package}-{f.name}")

    def test_the_readmes_app_with_the_toast(self):
        self.readme("updater_ui", SHOW, 'Dep { name: "ui.app", source: .Blood, allow_ffi: true }', 5)

    def test_the_readmes_app_with_the_window(self):
        self.readme("updater_window", RUN_WINDOW, 'Dep { name: "ui", source: .Blood, allow_ffi: true, allow_callbacks: ["blood_ui_live_relayout_cb"] }\nDep { name: "ui.app", source: .Blood, allow_ffi: true }', 0)
