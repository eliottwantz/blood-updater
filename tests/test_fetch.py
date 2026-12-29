"""Using the package the way other apps do: fetched from a Git repository at a tag. The workspace hides what's wrong with that."""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from kit import *
import unittest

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


class Fetch(unittest.TestCase):
    def test_an_app_that_fetches_it_at_a_tag(self):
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
        (app / "src/main.blood").write_text(APP)
        (app / "package.blood").write_text(f'''Package {{
    name: "app"
    src: "src"
    entry: "app.main"
    deps: [Dep {{ name: "updater", source: .Git {{ url: "file://{repo}", tag: "v9.9.9", path: "updater" }}, caps: [.Fs, .Process, .Env, .Clock, .Stdio], allow_ffi: true }}]
}}
''')
        shutil.copy(ROOT / "mise.toml", app)
        blood = run("mise", "which", "blood", cwd=ROOT).strip()
        run(blood, "pkg", "lock", cwd=app)
        run(blood, "build", "app.main", "-o", top / "out", cwd=app)
        self.assertEqual(run(top / "out", "--blood-updater", "probe").strip(), "blood-updater 3.2.1")
