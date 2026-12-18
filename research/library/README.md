# Public package measurements

These tests exercise the installed `diskmind-agent` API. Read the [first](../../benchmarks/README.md), [second](../../benchmarks/second.md) and [third](../../benchmarks/third.md) designs before interpreting the scores. A separate agent authored all three sets without seeing the implementation or previous scores. This is internal testing by one project. There was no external human audit.

## Results by revision

| Code | Files | Protected admitted | Eligible admitted | Formats right | Pairs right | Open admitted | Report |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| e8ef67b | 312 | 20/158 | 116/116 | 259/259 | 24/24 | 8/38 | [First exposure](initial.json) |
| 26c14ae | 312 | 0/158 | 116/116 | 259/259 | 24/24 | 8/38 | [First replay](replay.json) |
| 26c14ae | 272 | 13/144 | 98/98 | 222/226 | 11/11 | 1/30 | [Second exposure](second.json) |
| 5de423f | 312 | 0/158 | 116/116 | 259/259 | 24/24 | 8/38 | [First regression](final-first.json) |
| 5de423f | 272 | 0/144 | 98/98 | 222/226 | 11/11 | 1/30 | [Second regression](final-second.json) |
| 5de423f | 191 | 0/101 | 71/71 | 165/165 | 11/11 | 0/19 | [Third exposure](final-third.json) |

The initial rule missed sync and payroll cues. The next version missed backup and photo-library locations, project manifests and a medical document. Each failed exposure included one proposed relocation of an excluded file. We extended the general rules, retained the original errors, and tested each new rule set against fresh examples. The generator for the first set was fixed locally before the initial measurement. The later designs were committed before their first evaluation.

The 191-file set is the only fresh test of this release candidate. The remaining rows are development evidence or checks on known cases. A known format can count even when an item is ineligible. In the second set, two GIFs and two PDFs beneath deliberately skipped application directories count as misses. Open cases have no admission label. Results for those cases are reported separately. No duplicate pair errors were observed among eligible files. Full-file digests of held files can also yield duplicate groups outside this score.

## Reproduce

From a checkout of the tag and an activated virtual environment, use the commands below. Use a visible ordinary local temporary folder outside managed paths. Windows often defaults to a protected application directory. In PowerShell, set up a test location under a suitable current directory first.

```powershell
$work = New-Item -ItemType Directory -Path (Join-Path (Get-Location) "lab-scratch") -Force
$env:TEMP = $work.FullName
$env:TMP = $work.FullName
```

```sh
python -m pip install ".[mcp,evidence]"
python -m unittest discover -s tests -v
python benchmarks/evaluate.py --suite first --repeat 5 --strict
python benchmarks/evaluate.py --suite second --repeat 5 --strict
python benchmarks/evaluate.py --suite third --repeat 5 --strict
python research/prototype/reproduce.py
```

Each benchmark creates and cleans up its own synthetic tree. No disk path is accepted as input. The scorer times `scan` and all pages of a name-enabled default view with a monotonic clock. It records process CPU time and, on supported platforms, the peak for the entire process including generation. DiskMind's own byte count tracks file content reads. Generation, source digest comparison and JSON serialization are outside the timed loop. No cold-cache reset was attempted. Results depend on hardware, folder layout, software versions and background load. Early timings were collected in different sessions. Do not infer a speedup from them.

Before and after the five scans, the harness checks relative names and file-content digests. It checks that all five decisions match. The scorer checks duplicate truth by grouping complete byte strings, independently of the implementation's hash. The strict option returns failure on a missed target. Review the JSON for individual counts and cohort errors. The entry counts do not measure metadata changes, scan completeness on arbitrary data, or the safety of moving files.

The recorded environment used Windows 11 AMD64, Python 3.12.14, filetype 1.2.0, Pillow 13.0.0, imagesize 2.0.1 and defusedxml 0.7.1. The optional tests used mcp 2.3.0, pefile 2024.8.26, ExifRead 3.5.1 and tinycss2 1.5.1. Generator encodings and therefore tree digests can change across library versions. Source hashes normalize CRLF to LF. The initial JSON predates the suite field and identifies the first generator by digest.

## Components

| Function | Code used in this package |
| --- | --- |
| Inventory and identity | Python `os.scandir`, `pathlib`, `stat`, `os.fstat` and a bounded thread pool |
| Format evidence | [filetype](https://github.com/h2non/filetype.py), [imagesize](https://github.com/shibukawa/imagesize_py), [Pillow](https://github.com/python-pillow/Pillow), [defusedxml](https://github.com/tiran/defusedxml), Python ZIP, WAV, JSON and AST readers |
| Optional evidence | [pefile](https://github.com/erocarrera/pefile), [ExifRead](https://github.com/ianare/exif-py), [tinycss2](https://github.com/Kozea/tinycss2) and standard-library checks for package, document and audio metadata |
| Review | Local context rules, companion grouping, Unicode normalization, size and `hashlib.sha256` over complete bytes |
| Integration | [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), CLI JSON and an [Agent Skill](../../skills/organize-disk-files/) |

The optional `signals` field contains only fixed codes. These are `windows_executable`, `windows_library`, `camera_exif`, `audio_tags`, `stylesheet_rules`, `wheel_layout`, `python_record`, `conda_manifest` and `office_author`. Missing evidence, unsupported structures or missing optional libraries may yield no signal. Raw tag values stay out of the output.

See [projects.csv](../projects.csv) for the earlier research reading list. A pinned reference documents a source examined during development. The dependency list in [pyproject.toml](../../pyproject.toml) defines the public implementation.
