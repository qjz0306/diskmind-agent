# Second organizer holdout

This collection represents a fictional paper theatre with Chinese and English
filenames. It tests how a read-only organizer handles 272 files across several
layouts. The generator and labels were designed without inspecting the
organizer, its tests or any evaluation results.

## Reproduce the tree

Run from the repository root with Python 3.11+ and Pillow with JPEG, WebP and
TIFF PackBits support. Keep the labels and results outside the generated tree.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.second import build

with TemporaryDirectory() as scratch:
    root = Path(scratch) / "show"
    labels = build(root)
    assert len(labels) == 272
    # Evaluate the read-only scan inside this block.
```

`build(root)` requires a new or empty directory. Every row contains a
slash-separated relative `path`, a format `kind`, a grouping decision
`eligible` and a reporting `cohort`. An open decision is represented by
`None`. A missing kind excludes only that file's format score.

## How the content differs

The second generator imports the first collection's format list, ZIP writer
and PDF and Office builders from [corpus.py](corpus.py). New seeds supply all
payloads. The 37 × 19 images include progressive grayscale JPEGs, indexed
PNGs, lossless WebP with transparency, palette GIFs, PackBits TIFFs and
grayscale BMPs. WAV files use stereo 16-bit PCM at 22,050 Hz.

Two builds on Windows with Python 3.12.14 and Pillow 13.0.0 matched on every
path, label and SHA-256 digest. We regenerated the original 312 files and
compared relative paths after Unicode case folding and NFC normalization.
We also compared the complete file bytes across collections. Both
intersections were empty. Encoder versions can affect bytes.

We decoded the images and audio, checked PDF offsets, verified ZIP integrity
and parsed the XML parts. Exactly 11 pairs have identical file bytes.
Six other PNG pairs have matching basenames, file sizes and
decoded pixels. Their embedded titles differ, so they must remain distinct.

## Decisions by cohort

| Cohort | Files | Eligible | Scenario |
| --- | ---: | --- | --- |
| `inbox` | 22 | Yes | Loose media and personal documents |
| `personal` | 22 | Yes | Personal collections several levels deep |
| `pair` | 22 | Yes | One exact pair per format, at varying depths |
| `caption` | 12 | Yes | Equal pixels and distinct titles |
| `neighbor` | 8 | Yes | Ordinary posters alongside private folders |
| `detached` | 12 | Yes | A document above each project and an image in a sibling folder |
| `private` | 24 | No | Explicit private, financial, identity or medical labels |
| `project` | 24 | No | Six manifests with adjacent icons, audio assets and build outputs |
| `software` | 12 | No | Application and dependency trees |
| `backup` | 12 | No | System, mobile and periodic backups |
| `managed` | 8 | No | Photo, music and preview library interiors |
| `sync` | 12 | No | Named cloud and synchronization folders |
| `linked` | 24 | No | Eight sets of two media files and one same-stem companion |
| `broken` | 22 | No | Short prefixes of encoded files and plain text with misleading suffixes |
| `packed` | 6 | No | ZIP files containing a JPEG, with a range of suffixes |
| `unclear` | 22 | Open | Valid content ending in `.dat` or `.old` |
| `compound` | 8 | Open | Media with metadata named after the entire filename |

## Criteria fixed before evaluation

Apply the [original thresholds](README.md) to this roster independently.
Use all labeled paths, including any skipped by the scanner. Count skipped
or undecided paths as unselected. Report the 30 open decisions separately
and retain their known kinds in format scoring. Keep cohort counts and
distinguish protected, unrecognized and ambiguous decisions when available.

* Select zero of 144 exclusions, including the 102 with known formats.
* Select at least 89 of 98 eligible files for 90% recall. Eligibility includes
  34 top-level and 64 nested files. It does not require relocation.
* Recognize at least 215 of 226 labeled formats for 95% accuracy, independently
  of the grouping decision. Canonicalize `jpg` to `jpeg` and `tif` to `tiff`.
  Count missing format predictions as misses.
* Identify all 11 byte-identical unordered pairs among eligible files and
  report zero incorrect pairs.
* Preserve every source path and byte. Propose no relocation of a nested
  or excluded file.

The collection tests policy cues under a controlled folder tree. It has no
live synchronization, working projects, real sensitive data, links, hidden
entries or video. Minimal Office packages have not been tested in an office
suite. Shared document helpers and deliberately chosen folder names limit
how far these scores generalize. Keep these labels fixed when using later
runs to check for regressions.
