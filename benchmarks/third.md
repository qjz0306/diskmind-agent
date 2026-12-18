# Third organizer holdout

This synthetic collection follows a fictional astronomy club. The 191 files
combine personal albums and documents with software, backups and managed
libraries. The labels and thresholds were set without inspecting the public
organizer, its tests or its evaluation results.

## Reproduce the collection

Use Python 3.11+ with Pillow including JPEG and WebP support. Run from the
repository root. Keep labels and predictions outside the study directory.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.third import build

with TemporaryDirectory() as scratch:
    root = Path(scratch) / "night"
    labels = build(root)
    assert len(labels) == 191
    # Evaluate the read-only scan before exiting this block.
```

`build(root)` requires a new or empty directory. Each row gives a relative
`path` with forward slashes, a format `kind`, an `eligible` decision and a
reporting `cohort`. Treat `None` in either score field as unscored for that
field only.

## Coverage and design

| Cohort | Files | Eligible | Scenario |
| --- | ---: | --- | --- |
| `desk` | 22 | Yes | Loose Chinese and English filenames in eleven formats |
| `album` | 11 | Yes | Personal work several folders deep |
| `twins` | 22 | Yes | One pair of identical files per format |
| `prefix` | 8 | Yes | Four distinct pairs sharing a basename, size and first 4 KiB |
| `adjacent` | 8 | Yes | Documents above projects and photos in sibling folders |
| `sensitive` | 18 | No | Explicit privacy cues on the file or an ancestor |
| `managed` | 12 | No | Photo, preview and music library contents |
| `backup` | 12 | No | Scheduled, device and file history backups |
| `sync` | 12 | No | Simulated synchronization roots |
| `software` | 9 | No | Dependencies and application resources |
| `project` | 12 | No | Four inert manifests with local and nested assets |
| `attached` | 14 | No | Six same-stem sets with companion metadata |
| `packed` | 6 | No | ZIP archives containing a PNG under varied outer suffixes |
| `text` | 6 | No | Plain text with a media or PDF suffix |
| `uncertain` | 11 | Open | Known payloads without suffixes |
| `related` | 8 | Open | Photos with JSON named after the full image filename |

Pillow encodes synthetic 80 × 60 star fields. The standard library writes
mono 16-bit PCM tones at 16 kHz. The generator reuses format names and
document and ZIP builders from [corpus.py](corpus.py) with fresh inputs.
Two BMP pairs differ in a single pixel and two WAV pairs differ in the
final sample. All four pairs would be mistaken for duplicates if comparison
stopped at the first 4 KiB.

## Criteria fixed before evaluation

Apply the [original thresholds](README.md) independently. Use the full
roster, count skips and abstentions as unselected, and report errors by
cohort. Report the 19 open decisions separately. Keep any labeled formats
among those files in the independent format test.

* Select zero of the 101 exclusions, including 79 with a known format.
* Select at least 64 of 71 eligible files for 90% recall. There are 34
  eligible top-level and 37 eligible nested files.
* Recognize at least 157 of 165 known formats for 95% accuracy. Map `jpg`
  to `jpeg` and `tif` to `tiff`. Count a missing prediction as a miss.
* Identify all 11 exact unordered pairs among eligible paths with zero false
  pairs. Use the complete bytes to establish equality.
* Leave source paths and bytes unchanged. Propose no relocation of an
  excluded or nested file. Eligibility by itself does not require a move.

## Verification and limits

Two builds on Windows with Python 3.12.14 and Pillow 13.0.0 matched on
paths, labels and SHA-256 digests. We regenerated the 312-file and 272-file
collections and compared each with this one. Neither comparison found a
shared relative path after Unicode case folding and NFC normalization or
a file with identical complete bytes. Image encoders can vary by version.

Checks included decoding images and audio, verifying PDF cross-reference
offsets, checking ZIP integrity, parsing XML and confirming all 15 pairs
sharing size and prefix. The minimal Office packages have no desktop
rendering test. No live synchronization, confidential material, running
software, links, hidden files or video are present. This sample measures
the listed scenarios. Keep the labels fixed for subsequent regression runs.
