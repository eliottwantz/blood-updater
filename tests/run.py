"""Runs every test in a process of its own, a few at a time: `tests/run.py [TEXT]` only runs those with TEXT in their name."""
import concurrent.futures, os, pathlib, subprocess, sys, time, unittest

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))


def names(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from names(t)
        else:
            yield t.id()


def one(name):
    start = time.monotonic()
    r = subprocess.run([sys.executable, "-m", "unittest", name], cwd=HERE, capture_output=True, text=True)
    return name, r.returncode, r.stderr, time.monotonic() - start


todo = [n for n in names(unittest.defaultTestLoader.discover(str(HERE))) if len(sys.argv) < 2 or sys.argv[1] in n]
bad = 0
# They mostly wait, so a few at a time don't get in each other's way.
with concurrent.futures.ThreadPoolExecutor(min(6, (os.cpu_count() or 4) // 2)) as pool:
    for name, code, said, took in pool.map(one, todo):
        print(f"{'ok  ' if code == 0 else 'FAIL'} {name} ({took:.1f}s)", flush=True)
        if code != 0:
            bad += 1
            print(said)
print(f"{len(todo) - bad} of {len(todo)} passed")
sys.exit(1 if bad or not todo else 0)
