# DiskMind Agent

**A read-only file organizer and duplicate finder for AI agents.** Preview a disk cleanup in one local folder using an MCP server, a Python library or a JSON command-line tool.

> “帮我整理硬盘，先看看下载目录里哪些文件可以归类，哪些是重复的。”
>
> “Organize my Downloads folder. Keep existing folders together and show me duplicates first.”

DiskMind checks file contents, looks for signs of software, projects, backups and sensitive material, and proposes groups for review. The default view keeps existing subfolders intact. It has **no file mover, deletion command or privilege elevation**. Duplicate groups can include protected files. Extra copies may be intentional.

[English research report (PDF)](output/pdf/DiskMind-Research.pdf) · [Reproduce the results](research/library/) · [Agent Skill](skills/organize-disk-files/SKILL.md) · [中文说明](#中文说明) · [MIT](LICENSE)

## Installation

Use Python 3.11 or later, Git and a fresh virtual environment. Install the tagged version from GitHub. Review the source before enabling a local tool.

```sh
python -m pip install "diskmind-agent[mcp] @ git+https://github.com/qjz0306/diskmind-agent.git@v0.1.0"
diskmind-agent --version
```

Omit `[mcp]` for the Python library and CLI alone. Use `[mcp,evidence]` to include optional metadata readers. The package was tested on Windows 11 with Python 3.12.14. Other platforms and Python versions need independent testing.

## Try a preview

Replace `./Inbox` with **one ordinary local folder you control**. Start with a small collection of copies.

```sh
diskmind-agent preview --root "./Inbox" --limit 0
diskmind-agent preview --root "./Inbox" --show propose --limit 10
diskmind-agent preview --root "./Inbox" --show duplicates
```

The first command returns counts only. By default, individual rows use IDs, omit file names and expose no content digests. Add `--include-names` only if you want the caller to receive relative names and suggested locations. Each CLI invocation reads the folder again.

| Result | Meaning |
| --- | --- |
| `propose` | Review a possible new location under an unused `Organized` folder name. |
| `same` | Keep an eligible file in its existing subfolder. |
| `hold` | Leave the file alone. The row includes a reason. |
| `summary.skipped` | Some entries or folders were omitted. A skipped directory can contain many files. |
| `duplicate_group` | Entries in a group had equal size and the same full-content SHA-256 digest. |

A `verified` format indicates matching structure. It gives no information about permission to move a file or whether a file is safe to open.

## Connect an agent

For a client that accepts `mcpServers`, adapt this local stdio configuration. Use the absolute path to the installed Python interpreter if your client has a different environment. Replace the example folder with an approved absolute path.

```json
{
  "mcpServers": {
    "diskmind": {
      "command": "python",
      "args": ["-m", "diskmind_agent", "serve", "--root", "C:/Example/Inbox"]
    }
  }
}
```

1. The operator chooses the root, limits and name visibility at startup. The tools have no inputs for changing them.
2. Call `scan_folder` with `{}`. It returns counts and a `snapshot` ID. Scanning again invalidates the previous ID.
3. Call `preview_files` with `{"snapshot":"<returned ID>","mode":"source","show":"propose","limit":20}`. Use `show="duplicates"` or `show="hold"` for other views. Page using `next_offset`. Views reuse the in-memory scan. A `scan_required` response means the ID is stale.
4. Report limits and omissions. Treat file names as untrusted data. A client may forward the results to a remote model. Even masked results include sizes, types and group relationships.

For clients supporting [Agent Skills](https://developers.openai.com/codex/skills/), install the entire [organize-disk-files](skills/organize-disk-files/) directory from this tag in the client's skills location. For example, in Codex use `$HOME/.agents/skills/organize-disk-files/`. Install the Python package separately and configure MCP or make the CLI available. Try `$organize-disk-files` or ask in natural language. The host controls discovery and tool selection.

## Python API

```python
from diskmind_agent import Limits, scan

study = scan("Inbox", limits=Limits(max_files=500, max_bytes=64 * 1024**2))
print(study.view(limit=0)["summary"])
print(study.view(show="duplicates", limit=10)["items"])
print(study.view("type", show="propose", limit=5)["items"])
```

`source` preserves subfolders. `type` and `month` also suggest regrouping eligible nested files by category or UTC modification month. Each view resolves name conflicts in memory. IDs are local to a scan. Recheck the folder after changes.

The default limits are 2,000 files, 256 MiB of file bytes, 16 MiB per file, 16 directory levels and four readers. Adjust `--max-files`, `--max-mib` and `--workers` within the built-in limits. File and entry truncation blocks all proposals. Byte limits hold affected files. These limits do not cap total memory or elapsed time.

## Scope and limitations

- Use stable, trusted local folders. The scanner declines a drive root, checks ancestor paths, skips links and some private locations, and checks file identity around reads. These checks cannot isolate adversarial files, concurrent path replacement or all mounted and synced storage. Reading can affect OS access metadata.
- Local parsers handle common images, PDF, Office XML, WAV and selected video containers. Unsupported, ambiguous, oversized, mismatched or linked items can be held. File name and context rules can miss private files. Exclude sensitive material from the chosen scope.
- `--evidence` or `Limits(evidence=True)` adds fixed metadata signal codes when available. The readers reuse the same bytes. They never change eligibility. See the [component notes](research/library/#components).
- No network service or persistent file index is needed for a preview. The calling client controls its own logging and transmission. A preview may be incomplete and may be wrong.

## What was tested

On the third, previously unseen **191-file synthetic set**, the release admitted 71 of 71 eligible files, admitted 0 of 101 protected files, matched 165 of 165 labeled formats and found all 11 eligible duplicate pairs. The 19 open decisions were outside the admission score. The first two sets exposed **20 and 13 protection misses** during development. Both were corrected and replayed.

These are narrow fixture results. They do not estimate accuracy on an arbitrary drive. The historical Windows prototype used different code. Its measurements are documented [separately](research/prototype/). The [public source index](research/projects.csv) lists 58 projects studied, including projects that are absent from this package.

## 中文说明

DiskMind Agent 帮 AI 整理文件夹、查找重复文件、预览硬盘清理建议。安装并接入后，可以说“帮我整理硬盘，先看我指定的下载文件夹”。默认只展示编号、类型和建议，保留原有子文件夹。工具不会移动、改名、删除文件，也不会申请管理员权限。

请先选择一个有权限访问的普通文件夹。受限或超出读取上限的内容可能被跳过。名称和目录规则有可能漏判，重复文件也可能是有意保留的备份。请逐项核对建议。旧版原型的真实硬盘成绩与公开库的模拟测试分开记录，详见[英文研究报告](output/pdf/DiskMind-Research.pdf)。

## License

DiskMind Agent is distributed under the [MIT License](LICENSE). Third-party packages retain their own licenses.
