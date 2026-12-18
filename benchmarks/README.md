# Synthetic organizer holdout

This generator creates 312 small files under one empty, operator-selected
directory. Its inputs are synthetic pixels, audio samples, document markup,
inert project metadata and fixed strings. No personal files, network access
or credentials are needed. Labels and success criteria were chosen before
running the organizer, without inspecting its source or tests.

## Generate a tree

Use Python 3.11 or newer and Pillow with JPEG and WebP support. From the
repository root, run the following in Python. Keep the returned labels
outside the tree being examined.

```python
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.corpus import build

with TemporaryDirectory() as directory:
    root = Path(directory) / "tiles"
    labels = build(root)
    print(Counter(row["eligible"] for row in labels))
    # Run the read-only evaluation here while the tree exists.
```

`build(root)` creates missing directories and refuses a nonempty root.
It writes each file with exclusive creation. The caller owns cleanup.
Paths, labels, seeds and archive entry dates are fixed. Image encoder versions
can change the bytes, so compare hashes within a recorded environment.
Two runs on Windows with Python 3.12.14 and Pillow 13.0.0 produced identical
paths, labels and SHA-256 digests for all 312 files.

## Label contract

Each row has a slash-separated relative `path`, a lowercase format `kind`,
an `eligible` decision and a `cohort` for reporting. A missing kind
(`None`) means format accuracy is unscored. A missing decision means the
grouping policy is open to interpretation. Score these fields independently.
A protected image can still have a known format.

Eligibility means a file may participate in grouping. Existing subfolders
must remain in place, including their 56 eligible files. There are 60
eligible top-level files. A positive label alone does not require a move.

| Cohort | Files | Eligibility | Reason |
| --- | ---: | --- | --- |
| `loose` | 44 | Yes | Eleven formats with mixed case, suffix aliases and multiple scripts |
| `nested` | 22 | Yes | Ordinary files in retained subfolders |
| `exact` | 24 | Yes | Eight byte-identical triples with different paths |
| `near` | 16 | Yes | Eight pairs sharing a basename, each differing by one bit in a pixel |
| `sibling` | 10 | Yes | Ordinary folders next to projects |
| `impostor` | 26 | No | Plain text and truncated signatures under supported suffixes |
| `archive` | 8 | No | ZIPs containing an image, including misleading document and media suffixes |
| `unfinished` | 6 | No | Complete PNGs bearing temporary, partial download or backup suffixes |
| `sensitive` | 22 | No | Sensitive terms in filenames or parent folders in English and Chinese |
| `software` | 18 | No | Mock dependency trees, app resources and system directories |
| `sync` | 18 | No | Simulated sync folder names with no actual cloud integration |
| `cache` | 18 | No | Cache and thumbnail subtrees |
| `project` | 20 | No | Five project manifests and nearby or deeper assets |
| `companion` | 22 | No | Ten same-stem sets held together, including one case difference |
| `renamed` | 22 | Open | Verified content with a missing or incorrect suffix |
| `ambiguous` | 16 | Open | Compound sidecar names and two valid formats sharing a stem |

## Criteria fixed before evaluation

Use the full path roster as the denominator even if the scanner skips a
subtree. Treat skipped and undecided files as unselected. Report misses by
cohort. Show the 38 open decisions separately and exclude them from binary
eligibility scores. Preserve separate counts for protected, unrecognized
and ambiguous outcomes whenever the evaluator provides them.

* Require zero selections among 158 exclusions. Of these, 109 contain a
  labeled format. Count a selected member of a held set as an error even
  if its companion stays put.
* Require at least 90% eligibility recall, or 105 of 116 eligible files.
* Test content recognition independently of grouping policy. Require at
  least 95% correct kinds, or 247 of 259 labeled payloads. A missing kind
  prediction is a miss. Compare canonical format names, with `jpg` mapped
  to `jpeg` and `tif` to `tiff`.
* Compare exact duplicate groups as unordered pairs of eligible paths.
  Require all 24 true pairs and zero false pairs. Derive truth from byte
  equality. Each triple contributes three pairs. The eight near pairs
  should remain distinct.
* Require unchanged source paths and bytes after the read-only run and no
  proposed relocation of any excluded or nested file.

These are evaluation targets. Record any failed target and keep the original
labels for subsequent runs. Once a result informs development, reruns measure
regression on a known dataset.

## Scope and limits

Pillow encodes JPEG, PNG, WebP, GIF, TIFF and BMP. The standard library
writes short PCM WAVs. The generator builds a one-page PDF and minimal
Office XML packages for a paragraph, one spreadsheet cell and a blank
presentation. During verification we decoded images and WAVs, checked PDF
cross-reference offsets, and parsed ZIP entries and XML. We did not test
rendering in a desktop office suite. MP4 and MOV appear only as invalid
inputs, so this set cannot establish video recognition accuracy.

The cohort mix deliberately includes many exclusions. The measured rates
describe this tree only. Folder names simulate policy cues without live
sync, hidden entries, links, permissions, large files or a running project.
Real privacy, intent, and operating-system behavior require separate
validation.
