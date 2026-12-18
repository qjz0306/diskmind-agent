# Historical Windows prototype

These are archived experiments on an earlier Windows prototype. The public package has its own implementation and needs separate measurements.

Run the following commands from this directory with Python 3.11 or newer. Both use only the standard library and the bundled data.

```sh
python reproduce.py
python reproduce.py --json
```

## How the choices narrowed

| Stage | Settings remaining | Selected baseline |
| --- | --- | --- |
| Scan and identify | 3,960 → 1,320 → 14 → 5 → 1 | `py / fallback / continue / xxh128 / toolz / none` |
| Ownership and use | 52,488 → 34,992 → 8,748 → 2,916 → 36 → 1 | Owner 107 with rule 241 |
| Organization | 648 → 216 → 108 → 36 → 3 → 1 | Keep existing groups, change 29 locations across 232 test items |

**Scanning.** Require correct paths and duplicate pairs. For each of three identification strategies, retest the top two by elapsed time, CPU and read volume, counting overlaps once. Prefer the most correct labels, then the lowest median time. The original summary corrected one extension-only answer per phase. The replay applies this correction to the 11,880 phase records.

**Ownership.** Score 216 ownership settings against 243 use rules on shared evidence. Minimize false assignments, missed owners and protected items tagged as cache, in order. Maximize mean F1 across five labels, then minimize output size. The winner used both installation inventories and SHA-256. It still mislabeled two protected items as cache. Later revisions required stronger evidence.

**Organization.** Reject duplicate errors, name collisions, separated companions and unsafe eligibility. All three remaining plans passed both 80% coverage checks. Rank by correct admissions, fewer split subfolders and fewer changes.

## Final evaluation

Three blocks contained 11,831 files each. Among 35,493 files, 95.50% received a format and 95.93% a possible use. Structural evidence rose from 89.39% to 90.87% after extra checks. Only 6,697 had a format reference. Agreement was 6,695 of 6,697. The sample was software-heavy and generated zero move suggestions, limiting conclusions about personal organization.

The three versions ran in all six orders per block. The median of 18 runs per version was 8.719 s for the earlier baseline (`previous`), 7.585 s for the third revision (`shared4`) and 7.797 s for the final prototype (`final`). The final version assigned 88 more formats than the third revision, all outside the reference subset. Timing covers reading, identification, duplicate checks and role assignment. Sampling, startup, planning and additional verification were timed separately. Read volume is a process counter.

## What can be checked

- [Selection tables](data/) retain aggregate scores and configuration numbers. The script replays the filters, recomputes five-label scores from counts and checks the three phases per scan. [Timing rows](data/timing.csv) support median comparisons and paired changes by block and order. The position column comes from the experiment design.
- [Block counts](data/blocks.csv), [earlier medians](data/earlier.csv), [safety counts](data/safety.csv) and [milestones](data/milestones.json) are summaries. Repeated stages reuse cases. These tables support arithmetic checks only. They cannot establish file-level correctness, sample independence, recovery success or performance on another system.
- [Provenance](data/provenance.json) maps each public table to aggregate input digests. The script verifies the public table hashes. Original reports, individual files and per-file predictions are excluded. The digests support traceability but do not authenticate the original measurements.
