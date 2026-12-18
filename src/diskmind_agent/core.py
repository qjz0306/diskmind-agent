"""Bounded, read-only folder inspection. No persistent cache and no executor."""
from __future__ import annotations

import hashlib
import os
import stat
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .formats import detect
from .policy import category, family_key, folder_flags, inspect_policy

MiB = 1 << 20
MODES = ("source", "type", "month")
VIEWS = ("all", "propose", "hold", "same", "duplicates")
# Windows hidden, system, reparse, offline and recall-on-access/open attributes.
_SPECIAL = 0x2 | 0x4 | 0x400 | 0x1000 | 0x40000 | 0x400000
_SKIP = {
    "system volume information", "$recycle.bin", "windowsapps", "recovery",
    "credentials", "passwords", "secrets", "wallet", "wallets", "cookies",
    "login data", "user data", "keychains", "keychain", "appdata", "ntuser.dat",
    "id_rsa", "id_ed25519", "browser data", "密码", "密钥", "私钥",
}
_SECRET_EXT = (".pem", ".key", ".kdbx", ".pfx", ".p12", ".gpg", ".ppk", ".env", ".ost", ".pst")


class ScopeError(ValueError):
    """The selected folder is missing, unsupported or has changed."""


@dataclass(frozen=True)
class Limits:
    max_files: int = 2000
    max_bytes: int = 256 * MiB
    file_bytes: int = 16 * MiB
    max_depth: int = 16
    workers: int = 4
    evidence: bool = False

    def __post_init__(self) -> None:
        if type(self.evidence) is not bool:
            raise ValueError("evidence must be a boolean")
        for name, top in (("max_files", 20000), ("max_bytes", 4 * 1024 * MiB),
                          ("file_bytes", 16 * MiB), ("max_depth", 48), ("workers", 8)):
            n = getattr(self, name)
            if type(n) is not int or not 1 <= n <= top:
                raise ValueError(f"{name} must be an integer in 1..{top}")


def _fold(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def _unsafe(name: str) -> bool:
    low = _fold(name)
    return (low.startswith(".") or low in _SKIP or low.endswith(_SECRET_EXT)
            or low.endswith((" ", ".")) or any(c in low for c in ("/", "\\", ":"))
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in name))


def _special(s: os.stat_result) -> bool:
    return stat.S_ISLNK(s.st_mode) or bool(getattr(s, "st_file_attributes", 0) & _SPECIAL)


def _ident(s: os.stat_result) -> tuple[int, int]:
    return (s.st_dev, s.st_ino)


def _version(s: os.stat_result) -> tuple[int, ...]:
    # On Windows lstat and fstat can report different meanings for ctime.
    change = s.st_ctime_ns if os.name != "nt" else 0
    return (*_ident(s), s.st_size, s.st_mtime_ns, change, s.st_nlink)


def _directory(p: Path) -> tuple[int, int]:
    s = p.lstat()
    # Windows drive anchors themselves can carry the hidden/system flags.
    special = _special(s) if p.parent != p else (stat.S_ISLNK(s.st_mode) or
                bool(getattr(s, "st_file_attributes", 0) & (_SPECIAL & ~6)))
    if special or not stat.S_ISDIR(s.st_mode) or not s.st_ino:
        raise ScopeError("Unsupported folder or link")
    return _ident(s)


@dataclass(frozen=True)
class Scope:
    root: Path = field(repr=False)
    chain: tuple = field(repr=False)

    @classmethod
    def select(cls, root: str | os.PathLike) -> Scope:
        try:
            raw = os.fspath(root)
            if not isinstance(raw, str) or not raw.strip() or raw.startswith(("//", "\\\\")):
                raise ScopeError("Choose one local folder")
            p = Path(raw)
            if ".." in p.parts or (os.name == "nt" and p.drive and not p.is_absolute()):
                raise ScopeError("Ambiguous path")
            p = p.absolute()
            if p.parent == p or any(_unsafe(name) for name in p.parts[1:]) or str(p).startswith(("//", "\\\\")):
                raise ScopeError("Choose an ordinary subfolder")
            if os.name == "nt":
                import ctypes
                if ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor)) not in {2, 3, 6}:
                    raise ScopeError("Choose a local volume")
                if any(":" in name or name.endswith((" ", ".")) for name in p.parts[1:]):
                    raise ScopeError("Ambiguous path")
            chain = tuple((parent, _directory(parent)) for parent in (*reversed(p.parents), p))
            if p.resolve(strict=True) != p:
                raise ScopeError("Choose a direct folder")
            return cls(p, chain)
        except (OSError, RuntimeError, TypeError, ValueError):
            raise ScopeError("Choose an accessible local folder without links or special attributes") from None

    def check(self) -> None:
        try:
            if any(_directory(p) != stamp for p, stamp in self.chain):
                raise ScopeError("Folder changed")
        except OSError:
            raise ScopeError("Folder is unavailable") from None


@dataclass
class _Entry:
    relative: str = field(repr=False)
    size: int
    mtime: int
    flags: frozenset[str]
    stamp: tuple = field(repr=False)
    parents: tuple = field(repr=False)
    reason: str = ""
    kind: str = "unknown"
    confidence: str = "unknown"
    role: str = "unknown"
    digest: bytes = field(default=b"", repr=False)
    duplicate: str = ""
    family: str = ""
    read: int = 0
    signals: list[str] = field(default_factory=list)


def _check_dirs(parents: tuple) -> None:
    if any(_directory(p) != stamp for p, stamp in parents):
        raise ScopeError("Directory changed")


def _inspect(root: Path, e: _Entry, with_evidence: bool) -> None:
    if e.reason:
        return
    p = root / e.relative
    try:
        _check_dirs(e.parents)
        before = p.lstat()
        if _special(before) or not stat.S_ISREG(before.st_mode) or _version(before) != e.stamp:
            raise ScopeError("File changed")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(p, flags), "rb", buffering=0) as stream:
            live = os.fstat(stream.fileno())
            if not stat.S_ISREG(live.st_mode) or _version(live) != e.stamp:
                raise ScopeError("File changed")
            data = stream.read(e.size)
            e.read = len(data)
            if len(data) != e.size or _version(os.fstat(stream.fileno())) != e.stamp:
                raise ScopeError("File changed")
        _check_dirs(e.parents)
        if _version(p.lstat()) != e.stamp:
            raise ScopeError("File changed")
    except (OSError, ScopeError, ValueError):
        e.reason = "changed_or_unavailable"
        return
    e.digest = hashlib.sha256(data).digest()
    e.kind, e.confidence = detect(p.name, data)
    e.role, e.reason = inspect_policy(e.relative, e.kind, e.confidence, e.flags)
    if with_evidence:
        from .evidence import signals
        e.signals = signals(p.name, data, e.kind)


def _inventory(scope: Scope, limits: Limits):
    # Inherit obvious managed locations even when the selected root is a
    # subfolder. Use only the path supplied, never list its parents.
    inherited = frozenset().union(*(folder_flags(p.name, set()) for p in scope.root.parents))
    pending = [(scope.root, 0, inherited - {"cache"}, scope.chain)]
    files, taken, seen = [], 0, 0
    omitted, blocked, existing = Counter(), set(), set()
    truncated = False
    visited = set()
    while pending and not truncated:
        directory, depth, flags, parents = pending.pop()
        try:
            _check_dirs(parents)
            ident = parents[-1][1]
            if ident in visited:
                omitted["directory_alias"] += 1
                continue
            visited.add(ident)
            names = []
            with os.scandir(directory) as iterator:
                for item in iterator:
                    seen += 1
                    if seen > limits.max_files * 4 + 512:
                        truncated = True
                        break
                    names.append(item.name)
            _check_dirs(parents)
        except (OSError, ScopeError):
            if not depth:
                raise ScopeError("Cannot enumerate selected folder") from None
            omitted["unavailable_folder"] += 1
            continue
        if truncated:
            break
        local = flags | folder_flags(directory.name, set(names))
        if not depth:
            existing.update(_fold(n) for n in names)
            if any(inspect_policy(p.name + "/item.jpg", "jpeg", "verified", frozenset())[0] == "sensitive"
                   for p, _ in parents if p.name):
                local = local | {"incomplete"}
        children = []
        for name in sorted(names, key=lambda n: (_fold(n), n)):
            p = directory / name
            rel = p.relative_to(scope.root).as_posix()
            key = family_key(rel)
            if _unsafe(name):
                omitted["private_or_hidden"] += 1
                blocked.add(key)
                continue
            try:
                s = p.lstat()
            except OSError:
                omitted["unavailable_entry"] += 1
                blocked.add(key)
                continue
            if _special(s) or s.st_dev != scope.chain[-1][1][0] or not s.st_ino:
                omitted["link_or_special"] += 1
                blocked.add(key)
                continue
            if stat.S_ISDIR(s.st_mode):
                if depth >= limits.max_depth:
                    omitted["depth_limit"] += 1
                    continue
                children.append((p, depth + 1, local, parents + ((p, _ident(s)),)))
                continue
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                omitted["link_or_special"] += 1
                blocked.add(key)
                continue
            if len(files) >= limits.max_files:
                truncated = True
                break
            reason = ""
            if not s.st_size:
                reason = "empty"
            elif s.st_size > limits.file_bytes:
                reason = "size_limit"
            elif taken + s.st_size > limits.max_bytes:
                reason = "byte_limit"
            else:
                taken += s.st_size
            files.append(_Entry(rel, s.st_size, s.st_mtime_ns, local, _version(s), parents, reason))
        pending.extend(reversed(children))
    if truncated:
        omitted["entry_limit"] += 1
    return files, omitted, blocked, existing, truncated


def _link(files, blocked, truncated):
    families, duplicates = defaultdict(list), defaultdict(list)
    for e in files:
        families[family_key(e.relative)].append(e)
        if e.digest:
            duplicates[e.size, e.digest].append(e)
    for i, (key, group) in enumerate(families.items(), 1):
        hold = key in blocked or any(e.reason for e in group)
        for e in group:
            e.family = f"F{i:05d}"
            if not e.reason and (hold or truncated):
                e.reason = "incomplete" if truncated else "linked"
    sizes = []
    for (size, _), group in duplicates.items():
        if len(group) > 1:
            sizes.append((size, len(group)))
            for e in group:
                e.duplicate = f"D{len(sizes):05d}"
    return sizes


def _target(existing: set[str]) -> str:
    index, name = 1, "Organized"
    while _fold(name) in existing:
        index += 1
        name = f"Organized ({index})"
    return name


class Preview:
    """In-memory snapshot. Only view() can opt in to showing relative names."""

    def __init__(self, files, omitted, sizes, existing, disclose):
        self._rows, self._skips, self._sizes = files, omitted, sizes
        self._disclose = disclose
        self._base = _target(existing)

    def view(self, mode: str = "source", *, show: str = "all", offset: int = 0,
             limit: int = 20) -> dict:
        """Page through previews without reopening any files."""
        if mode not in MODES or show not in VIEWS:
            raise ValueError("Unknown grouping mode or filter")
        if type(limit) is not int or not 0 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("Use offset >= 0 and limit between 0 and 100")
        family_bins = defaultdict(set)
        for e in self._rows:
            if e.reason:
                continue
            label = category(e.kind)
            if mode == "month":
                try:
                    label = datetime.fromtimestamp(e.mtime / 1e9, timezone.utc).strftime("%Y-%m")
                except (OSError, OverflowError, ValueError):
                    label = "undated"
            family_bins[e.family].add(label)
        stats, reasons, kinds = Counter(), Counter(), Counter()
        items, used, matched = [], set(), 0
        for i, e in enumerate(self._rows, 1):
            kinds[e.kind] += 1
            if e.reason:
                reasons[e.reason] += 1
            action, dest, bucket = "hold", "", ""
            if not e.reason:
                if mode == "source" and "/" in e.relative:
                    action = "same"
                else:
                    action = "propose"
                    bins = family_bins[e.family]
                    bucket = next(iter(bins)) if len(bins) == 1 else "paired"
                    name = Path(e.relative).name
                    prefix = self._base + "/" + bucket + "/"
                    dest, attempt = prefix + name, 1
                    while _fold(dest) in used:
                        attempt += 1
                        dest = f"{prefix}{Path(name).stem} ({attempt}){Path(name).suffix}"
                    used.add(_fold(dest))
            stats[action] += 1
            if show not in ("all", action) and not (show == "duplicates" and e.duplicate):
                continue
            matched += 1
            if matched <= offset or len(items) >= limit:
                continue
            row = dict(id=f"I{i:05d}", family=e.family, kind=e.kind, confidence=e.confidence,
                       role=e.role, action=action, reason=e.reason, group=bucket, size=e.size,
                       duplicate_group=e.duplicate or None)
            if e.signals:
                row["signals"] = list(e.signals)
            if self._disclose:
                row.update(path=e.relative, proposed_path=dest or None)
            items.append(row)
        summary = dict(files=len(self._rows), bytes_read=sum(e.read for e in self._rows),
                       checked=sum(bool(e.digest) for e in self._rows),
                       actions={x: stats[x] for x in ("hold", "same", "propose")},
                       by_kind=dict(kinds), hold_reasons=dict(reasons), skipped=dict(self._skips),
                       duplicate_groups=len(self._sizes),
                       duplicate_pairs=sum(n * (n - 1) // 2 for _, n in self._sizes),
                       repeated_bytes=sum(size * (n - 1) for size, n in self._sizes))
        return dict(schema_version=1, read_only=True, names_visible=self._disclose,
                    mode=mode, summary=summary, show=show, matched=matched, items=items,
                    next_offset=offset + len(items) if limit and offset + len(items) < matched else None)


def _scan(scope: Scope, limits: Limits, include_names: bool) -> Preview:
    if type(include_names) is not bool:
        raise TypeError("include_names must be a boolean")
    scope.check()
    files, skipped, blocked, existing, truncated = _inventory(scope, limits)
    with ThreadPoolExecutor(max_workers=limits.workers) as pool:
        list(pool.map(lambda e: _inspect(scope.root, e, limits.evidence), files))
    scope.check()
    sizes = _link(files, blocked, truncated)
    return Preview(files, skipped, sizes, existing, include_names)


def scan(root: str | os.PathLike, *, limits: Limits | None = None, include_names: bool = False) -> Preview:
    """Inspect one explicitly selected local folder and return a read-only snapshot."""
    return _scan(Scope.select(root), limits or Limits(), include_names)
