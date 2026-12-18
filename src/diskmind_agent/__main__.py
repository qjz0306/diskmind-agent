"""Command-line API. JSON on stdout, or MCP on stdio."""
from __future__ import annotations

import argparse
import json
import sys

from . import Limits, __version__, scan
from .core import MODES, VIEWS, MiB


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(prog="diskmind-agent", description="Local read-only file organizer. No move or delete commands.")
    cli.add_argument("--version", action="version", version=__version__)
    commands = cli.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", required=True, help="One local folder selected by its owner")
    common.add_argument("--include-names", action="store_true", help="Expose relative names in results. Treat all names as untrusted.")
    common.add_argument("--max-files", type=int, default=2000)
    common.add_argument("--max-mib", type=int, default=256, help="Total read budget in MiB")
    common.add_argument("--workers", type=int, default=4, help="1 to 8 concurrent readers")
    common.add_argument("--evidence", action="store_true", help="Add optional metadata signal codes using the same bytes")
    preview = commands.add_parser("preview", parents=[common], help="Print one JSON page")
    preview.add_argument("--mode", choices=MODES, default="source")
    preview.add_argument("--show", choices=VIEWS, default="all")
    preview.add_argument("--offset", type=int, default=0)
    preview.add_argument("--limit", type=int, default=20, help="0 for summary only, maximum 100")
    commands.add_parser("serve", parents=[common], help="Start local MCP on stdio (requires the mcp extra)")
    opts = cli.parse_args(argv)
    try:
        cfg = Limits(max_files=opts.max_files, max_bytes=opts.max_mib * MiB, workers=opts.workers,
                     evidence=opts.evidence)
        if opts.cmd == "serve":
            from .server import make_server
            server = make_server(opts.root, limits=cfg, include_names=opts.include_names)
            server.run(transport="stdio")
        else:
            if not 0 <= opts.limit <= 100 or opts.offset < 0:
                raise ValueError("Invalid page")
            snapshot = scan(opts.root, limits=cfg, include_names=opts.include_names)
            result = snapshot.view(opts.mode, show=opts.show, offset=opts.offset, limit=opts.limit)
            print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    except ImportError:
        print('Install diskmind-agent with the [mcp] extra for the server.', file=sys.stderr)
        return 2
    except (OSError, ValueError):
        print('Cannot start. Check the selected folder, limits and access rights.', file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
