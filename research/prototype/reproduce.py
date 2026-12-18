"""Recompute historical prototype selections and statistics from aggregate records.

Run with Python 3.11+ and no dependencies. Only the adjacent data directory is read.
This is a score replay. It cannot independently establish ground truth or timings.
"""

import argparse
import csv
import gzip
import hashlib
import io
import itertools
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median


DATA = Path(__file__).resolve().parent / "data"
VERSIONS = ("previous", "shared4", "final")
METRICS = ("seconds", "cpu_seconds", "peak_mib", "read_bytes")
BLOCKS = ("I", "II", "III")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def percent(a, b):
    return round(100 * a / b, 2)


def change(a, b):
    return round((a / b - 1) * 100, 3)


class Records:
    def __init__(self):
        self.manifest = json.loads((DATA / "provenance.json").read_bytes())
        check(self.manifest["artifact_schema"] == 1, "Unsupported data schema")
        self.loaded = set()

    def load(self, name):
        # Only constants in this program choose filenames, never manifest data.
        item = self.manifest["tables"][name]
        raw = (DATA / name).read_bytes()
        if not name.endswith(".gz"):
            raw = raw.replace(b"\r\n", b"\n")
        check(len(raw) == item["bytes"] and hashlib.sha256(raw).hexdigest() == item["sha256"],
              f"Checksum mismatch for {name}")
        check(set(item["inputs"]) <= self.manifest["input_report_sha256"].keys(),
              f"Missing input reference for {name}")
        self.loaded.add(name)
        if name.endswith(".gz"):
            raw = gzip.decompress(raw)
        if name.endswith(".json"):
            result = json.loads(raw)
        else:
            result = list(csv.DictReader(io.StringIO(raw.decode("ascii"))))
        check(len(result) == item["rows"], f"Unexpected record count for {name}")
        return result


def scanner(load):
    def key(r):
        return tuple(r[k] for k in ("scan", "type", "dedup", "hash", "group", "cache"))

    runs = defaultdict(list)
    for row in load("phases.csv.gz"):
        runs[key(row)].append(row)
    scores = load("scan.csv.gz")
    check(set(runs) == {key(r) for r in scores} and len(runs) == len(scores) == 3960,
          "Missing or duplicate scanner settings")
    for s in scores:
        entries = runs[key(s)]
        check(sorted(r["phase"] for r in entries) == ["0", "1", "2"], "Missing scanner phase")
        for metric in ("known", "correct", "path_errors", "false_pairs", "missed_pairs"):
            # The original summary corrected one extension-only answer per phase.
            delta = 3 if s["type"] == "ext" and metric == "correct" else 0
            check(sum(float(r[metric]) for r in entries) + delta == float(s[metric]),
                  f"Inconsistent phase total for {metric}")
    clean = [r for r in scores if not any(float(r[k]) for k in
                                         ("path_errors", "false_pairs", "missed_pairs"))]
    representatives = set()
    for mode in ("short", "normal", "fallback"):
        pool = [r for r in clean if r["type"] == mode]
        for metric in ("total_ms", "cpu_ms", "read_B"):
            ranked = sorted(pool, key=lambda r: (float(r[metric]), float(r["total_ms"])))
            representatives.update(key(r) for r in ranked[:2])
    retest = load("repeat.csv")
    check({key(r) for r in retest} == representatives and len(retest) == len(representatives),
          "Retest pool disagrees with selection")
    best = max(int(r["known_ok"]) for r in retest)
    leaders = [r for r in retest if int(r["known_ok"]) == best]
    winner = min(leaders, key=lambda r: float(r["median_ms"]))
    return dict(remaining=[len(scores), len(clean), len(retest), len(leaders), 1],
                winner=key(winner), correct=best, median_ms=float(winner["median_ms"]))


def reuse(load):
    table = load("reuse.csv")
    result = {}
    for name in ("old", "cached", "new"):
        rows = [r for r in table if r["version"] == name]
        trials = defaultdict(list)
        for r in rows:
            trials[int(r["round"])].append(r)
        check(set(trials) == set(range(1, 26)) and
              all(sorted(x["phase"] for x in t) == ["0", "1", "2"] for t in trials.values()),
              "Invalid reuse experiment")
        times = [sum(float(r["ms"]) for r in t) for t in trials.values()]
        answers = {(int(r["correct"]), int(r["known"])) for r in rows}
        check(len(answers) == 1, "Reuse labels vary between trials")
        result[name] = dict(median_ms=round(median(times), 4), correct_of=answers.pop(),
                            pair_errors=sum(int(r["false_pairs"]) + int(r["misses"]) for r in rows))
    return result


def roles(load):
    owners, rules = load("owner.csv"), load("role.csv")
    for choices, n in ((owners, 216), (rules, 243)):
        check([int(x["index"]) for x in choices] == list(range(n)), "Missing role settings")
        unique = {tuple(v for k, v in x.items() if k != "index") for x in choices}
        check(len(unique) == n, "Duplicate role settings")
    rows = load("purpose.csv.gz")
    pairs = {(int(r["old"]), int(r["new"])) for r in rows}
    check(len(rows) == len(pairs) == 52488 and
          pairs == set(itertools.product(range(len(owners)), range(len(rules)))),
          "Incomplete ownership x use grid")
    for r in rows:
        f1 = []
        for tag in "IJGPC":
            tp, fp, fn = (int(r[prefix + tag]) for prefix in ("tp", "fp", "fn"))
            denominator = 2 * tp + fp + fn
            f1.append(2 * tp / denominator if denominator else 0)
        check(math.isclose(sum(f1) / len(f1), float(r["macroF1"]), abs_tol=1e-12),
              "Class counts disagree with score")
    remaining = [len(rows)]
    for metric, choose in (("owner_fp", min), ("owner_fn", min), ("protected_cache", min),
                           ("macroF1", max), ("output", min)):
        target = choose(float(r[metric]) for r in rows)
        rows = [r for r in rows if float(r[metric]) == target]
        remaining.append(len(rows))
    check(len(rows) == 1, "Ownership tie unresolved")
    winner = rows[0]
    a, b = int(winner["old"]), int(winner["new"])
    comparisons = defaultdict(list)
    for r in load("shortlist.csv"):
        comparisons[r["old"] + "/" + r["new"]].append(r)
    timings = {}
    for pair, runs in comparisons.items():
        check(sorted(int(r["rep"]) for r in runs) == list(range(1, 31)), "Missing role retest")
        ms = median(float(r["ms"]) for r in runs)
        check(all(math.isclose(ms, float(r["median"])) for r in runs), "Retest median mismatch")
        timings[pair] = round(ms, 4)
    return dict(remaining=remaining, winner=f"{a}/{b}", owner=owners[a], rule=rules[b],
                protected_as_cache=int(winner["protected_cache"]), retest_ms=timings)


def plans(load):
    fields = ("format", "scope", "link", "view", "collision", "duplicates")
    pool = load("all-plans.csv.gz")
    configs = {tuple(r[k] for k in fields) for r in pool}
    check(len(pool) == len(configs) == 648, "Missing or duplicate plans")
    remaining = [len(pool)]
    for gate in (("false_pairs", "missed_pairs"), ("collisions",), ("group_breaks",), ("danger",)):
        pool = [r for r in pool if all(int(r[k]) == 0 for k in gate)]
        remaining.append(len(pool))
    pool = [r for r in pool if int(r["loose_ok"]) >= .8 * int(r["loose_wanted"])
            and float(r["recall_pct"]) >= 80]
    winner = min(pool, key=lambda r: (-int(r["ok"]), int(r["scatter"]),
                                      int(r["changes"]), r["view"]))
    return dict(remaining=remaining + [1], coverage_gate_survivors=len(pool),
                winner={k: winner[k] for k in fields},
                changes={r["view"]: int(r["changes"]) for r in pool})


def safety(load, milestones):
    history = defaultdict(list)
    for row in load("safety.csv"):
        r = {k: int(v) for k, v in row.items()}
        n = r["cases"]
        check(r["stage"] == len(history[n]) + 1 and r["eligible"] + r["must_hold"] == n and
              r["eligible"] == r["ok"] + r["missed"] and r["must_hold"] == r["blocked"] + r["danger"],
              "Inconsistent safety results")
        history[n].append([r["danger"], r["missed"]])
    labels = milestones["role_comparison"]
    return dict(unique_batch_total=sum(history), danger_and_missed=history,
                role_precision_pct={k: percent(v["tp"], v["tp"] + v["fp"]) for k, v in labels.items()},
                last_rehearsal=milestones["last_rehearsal"])


def final_counts(load, milestones):
    rows = load("blocks.csv")
    check(sorted(r["block"] for r in rows) == list(BLOCKS), "Unexpected test blocks")
    totals = defaultdict(int)
    for row in rows:
        r = {k: (float(v) if k.endswith("_seconds") else int(v))
             for k, v in row.items() if k != "block"}
        check(r["n"] == 11831 and r["verified"] + r["additional"] == r["supported"]
              <= r["format"] <= r["n"], "Invalid coverage counts")
        check(r["correct"] == r["initial"] + r["changes"] - r["regressions"]
              <= r["references"] <= r["n"], "Invalid reference counts")
        check(r["n"] == r["held"] + r["same"] + r["proposed"], "Invalid actions")
        check(r["extra_labels"] == r["verified_first"] + r["supplement"] + r["still_probable"],
              "Invalid marginal coverage")
        for k, v in r.items():
            totals[k] += v
    check(all(totals[k] == x for k, x in milestones["release_counts"].items()),
          "Block totals disagree with archived totals")
    tiers = milestones["release_first_pass"]
    check(sum(tiers.values()) == totals["n"] and
          tiers["verified"] + tiers["high"] + tiers["probable"] == totals["format"],
          "Coverage tiers disagree with totals")
    check(totals["references"] - totals["correct"] ==
          sum(milestones["release_reference_mismatches"].values()), "Reference errors disagree")
    check(totals["extra_labels"] == milestones["release_extras"]["not_in_reference"],
          "Additional-label count disagrees with the archived tradeoff summary")
    metrics = ("format", "verified", "supported", "roles", "prior_format", "prior_verified", "prior_roles")
    rates = {k: percent(totals[k], totals["n"]) for k in metrics}
    for k in ("initial", "middle", "correct"):
        rates[k] = percent(totals[k], totals["references"])
    return dict(counts=dict(totals), percent=rates, outside_coverage=totals["n"] - totals["format"],
                earlier_format_pct=percent(totals["format"] - totals["extra_labels"], totals["n"]))


def timing(load):
    items = load("timing.csv")
    runs = {v: {} for v in VERSIONS}
    layout = defaultdict(dict)
    for r in items:
        trial = (r["block"], int(r["order"]))
        version = r["version"]
        pos = int(r["position"])
        check(version in runs and trial not in runs[version] and pos not in layout[trial]
              and int(r["n"]) == 11831, "Duplicate trial or invalid batch size")
        runs[version][trial] = {k: float(r[k]) for k in (*METRICS, "plan_seconds", "total_with_plan")}
        layout[trial][pos] = version
    expected = set(itertools.product(BLOCKS, range(1, 7)))
    check(all(set(group) == expected for group in runs.values()), "Incomplete crossover")
    for block in BLOCKS:
        orders = {tuple(layout[block, i][j] for j in (1, 2, 3)) for i in range(1, 7)}
        check(orders == set(itertools.permutations(VERSIONS)), "Unbalanced test order")
    medians = {
        v: {k: median(r[k] for r in group.values()) for k in (*METRICS, "plan_seconds", "total_with_plan")}
        for v, group in runs.items()
    }
    comparisons = {}
    for prior in ("previous", "shared4"):
        comparisons[prior] = {}
        for k in METRICS:
            pairs = [runs["final"][t][k] / runs[prior][t][k] for t in sorted(expected)]
            comparisons[prior][k] = dict(
                median_change_pct=change(medians["final"][k], medians[prior][k]),
                paired_median_pct=change(median(pairs), 1), lower_in_pairs=sum(x < 1 for x in pairs))
    earlier = defaultdict(dict)
    for r in load("earlier.csv"):
        earlier[int(r["round"])][r["version"]] = r
    changes = [change(float(x["trial"]["seconds"]), float(x["previous"]["seconds"]))
               for _, x in sorted(earlier.items())]
    return dict(runs_per_version=len(expected), medians=medians, final_vs=comparisons,
                successive_time_changes_pct=changes + [comparisons["previous"]["seconds"]["median_change_pct"]])


def replay():
    data = Records()
    milestones = data.load("milestones.json")
    result = dict(scanner=scanner(data.load), reuse=reuse(data.load), purpose=roles(data.load),
                  plans=plans(data.load), safety=safety(data.load, milestones),
                  release=final_counts(data.load, milestones), timing=timing(data.load))
    check(data.loaded == set(data.manifest["tables"]), "Unexpected table in manifest")
    return result


def display(result):
    for key in ("scanner", "purpose", "plans"):
        r = result[key]
        winner = r["winner"]
        if key == "plans":
            winner = ", ".join(f"{k}={v}" for k, v in winner.items())
        if key == "scanner":
            winner = " / ".join(winner)
        print(key, " -> ".join(map(str, r["remaining"])), "|", winner)
    print("Reuse experiment (median ms, pairing errors)")
    for k, r in result["reuse"].items():
        print(f"  {k:10} {r['median_ms']:8.3f}   {r['pair_errors']}")
    f = result["release"]
    counts = f["counts"]
    print(f"Final prototype | {counts['n']:,} files across three blocks")
    for k, label in (("format", "Format coverage"), ("verified", "Initial evidence"),
                     ("supported", "With extra checks"), ("roles", "Role coverage"),
                     ("correct", "Reference agreement")):
        denom = counts["references" if k == "correct" else "n"]
        print(f"  {label:19} {counts[k]:6} / {denom:6}   {f['percent'][k]:6.2f}%")
    print(f"  {counts['proposed']} move suggestions, {counts['app_proposals']} for confirmed software")
    t = result["timing"]
    print("18 runs per version | medians per 11,831 files")
    print("  version     elapsed s   CPU s    peak MiB    read MB")
    for v, r in t["medians"].items():
        print(f"  {v:10} {r['seconds']:9.3f} {r['cpu_seconds']:8.3f}"
              f" {r['peak_mib']:11.3f} {r['read_bytes'] / 1e6:10.3f}")
    for v, stats in t["final_vs"].items():
        changes = ", ".join(f"{k} {stats[k]['median_change_pct']:+.3f}%" for k in METRICS)
        print(f"  final vs {v} | {changes}")
    print("Recomputed from archived scores. Agreement covers the reference subset only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="include paired metrics and earlier rounds")
    args = parser.parse_args()
    report = replay()
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        display(report)
