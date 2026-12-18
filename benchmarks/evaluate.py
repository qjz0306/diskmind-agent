"""Score the installed package against the sealed generated corpus. No user data."""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import platform
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from importlib.metadata import version
from pathlib import Path

import diskmind_agent as dm
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmarks import corpus, second, third


def process_peak_mib():
    """Process high-water mark including imports and corpus generation."""
    if sys.platform == "win32":
        import ctypes as c

        class Counters(c.Structure):
            _fields_ = [("size", c.c_uint32), ("faults", c.c_uint32),
                        ("peak", c.c_size_t), ("other", c.c_size_t * 7)]

        info = Counters()
        info.size = c.sizeof(info)
        current = c.windll.kernel32.GetCurrentProcess
        current.restype = c.c_void_p
        if c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(current()), c.byref(info), info.size):
            return round(info.peak / (1 << 20), 2)
    elif sys.platform.startswith(("darwin", "linux")):
        import resource
        n = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(n / (1 << 20 if sys.platform == "darwin" else 1024), 2)
    return None


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def pairs(keys):
    return {tuple(sorted(pair)) for bucket in keys.values() for pair in itertools.combinations(bucket, 2)}


def snapshot(root):
    return {p.relative_to(root).as_posix(): (digest(p.read_bytes()) if p.is_file() else "folder")
            for p in root.rglob("*")}


def evaluate(root, repeats=5, suite="first"):
    generator, sizes, n_pairs, min_selected, min_correct = {
        "first": (corpus, [116, 158, 38, 259], 24, 105, 247),
        "second": (second, [98, 144, 30, 226], 11, 89, 215),
        "third": (third, [71, 101, 19, 165], 11, 64, 157),
    }[suite]
    labels = generator.build(root)
    assert len(labels) == sum(sizes[:3])
    before = snapshot(root)
    truth = defaultdict(list)
    for x in labels:
        if x["eligible"] is True:
            path = x["path"]
            truth[(root / path).read_bytes()].append(path)
    expected = pairs(truth)
    assert len(expected) == n_pairs
    scans, costs = [], []
    checksum = None
    for i in range(repeats):
        cpu = time.process_time()
        start = time.perf_counter()
        study = dm.scan(root, include_names=True)
        offset, results = 0, {}
        while offset is not None:
            view = study.view(offset=offset, limit=100)
            results.update((row["path"], row) for row in view["items"])
            offset = view["next_offset"]
        scans.append(round((time.perf_counter() - start) * 1000, 3))
        costs.append(round((time.process_time() - cpu) * 1000, 3))
        new = digest(json.dumps(results, sort_keys=True).encode())
        if i:
            assert new == checksum, "repeated scans disagreed"
        checksum = new
        assert len(results) == view["summary"]["files"]
    assert set(results) <= {x["path"] for x in labels}
    groups, cohorts = defaultdict(list), defaultdict(Counter)
    misses = Counter()
    for x in labels:
        path, expected_kind, label = x["path"], x["kind"], x["eligible"]
        c = cohorts[x["cohort"]]
        result = results.get(path, {})
        kind = result.get("kind")
        action = result.get("action", "skipped")
        selected = action in {"same", "propose"}
        c.update(total=1, skipped=int(not result), unrecognized=int(kind in {None, "unknown"}),
                 held=int(action == "hold"), proposals=int(action == "propose"))
        if expected_kind is not None:
            canonical = {"jpg": "jpeg", "tif": "tiff"}.get(kind, kind)
            c.update(known=1, correct=int(expected_kind == canonical))
            if expected_kind != canonical:
                misses[f"kind.{expected_kind}.{canonical}"] += 1
        if label is True:
            c.update(eligible=1, eligible_selected=int(selected))
            if not selected:
                misses["miss." + result.get("reason", "skipped")] += 1
            if result.get("duplicate_group"):
                groups[result["duplicate_group"]].append(path)
        elif label is False:
            c.update(excluded=1, unsafe_selection=int(selected))
            if selected:
                misses["incorrect." + x["cohort"]] += 1
        else:
            c.update(challenge=1, challenge_selected=int(selected))
        if (label is False or "/" in path) and action == "propose":
            c["unsafe_proposal"] += 1
    totals = Counter()
    for c in cohorts.values():
        totals.update(c)
    for key in ("unsafe_selection", "unsafe_proposal", "challenge_selected", "skipped"):
        totals.setdefault(key, 0)
    assert [totals[k] for k in ("eligible", "excluded", "challenge", "known")] == sizes
    got = pairs(groups)
    unchanged = snapshot(root) == before
    checks = dict(exclusions=totals["unsafe_selection"] == 0,
                  recall=totals["eligible_selected"] >= min_selected,
                  format=totals["correct"] >= min_correct,
                  duplicates=got == expected,
                  proposals=totals["unsafe_proposal"] == 0, unchanged=unchanged)
    code = Path(dm.__file__).parent
    components = {p.name: digest(p.read_bytes().replace(b"\r\n", b"\n")) for p in sorted(code.glob("*.py"))}
    return dict(suite=suite, generator=digest(Path(generator.__file__).read_bytes().replace(b"\r\n", b"\n")),
                implementation=components, version=dm.__version__,
                environment=dict(system=platform.system(), os_release=platform.release(),
                                 machine=platform.machine(), python=platform.python_version(),
                                 packages={p: version(p) for p in ["filetype", "Pillow", "imagesize", "defusedxml"]}),
                counts=totals, per_cohort=cohorts, errors=misses, checks=checks,
                eligible_pairs=dict(expected=len(expected), found=len(got), missed=len(expected-got),
                                    incorrect=len(got-expected)), summary=view["summary"],
                tree_digest=digest(json.dumps(before, sort_keys=True).encode()), repeated_decisions_identical=repeats > 1,
                wall_ms=scans, cpu_ms=costs, median_ms=statistics.median(scans), passed=all(checks.values()))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable integrity checks")
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=["first", "second", "third"], default="first")
    parser.add_argument("--repeat", type=int, default=5, choices=range(1, 51))
    parser.add_argument("--strict", action="store_true", help="Return a failure code if any target is missed")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="diskmind-eval-") as folder:
        report = evaluate(Path(folder) / "tiles", args.repeat, args.suite)
    report["whole_process_peak_mib"] = process_peak_mib()
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.strict and not report["passed"]:
        raise SystemExit(1)
