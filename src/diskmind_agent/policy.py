"""Conservative preview policy. No path is opened and no rule authorizes deletion."""

from __future__ import annotations

import re
import unicodedata


# Keep this list in sync with the formats the reader can actually verify.
_CATEGORIES = {
    "documents": {"docx", "xlsx", "pptx", "pdf"},
    "images": {"jpeg", "png", "webp", "gif", "tiff", "bmp"},
    "audio": {"wav"},
    "video": {"mp4", "mov"},
}
_ALIASES = {"jpg": "jpeg", "tif": "tiff"}
_GROUPS = {k: group for group, formats in _CATEGORIES.items() for k in formats}
_SUFFIXES = set(_GROUPS) | set(_ALIASES)

_PROJECT_MARKERS = {
    ".git", ".svn", ".hg", ".idea", ".vscode", ".gitignore", "pyproject.toml",
    "setup.py", "setup.cfg", "requirements.txt", "package.json", "cargo.toml",
    "makefile", "cmakelists.txt", "composer.json", "build.gradle", "pom.xml",
    "go.mod", "meson.build", "project.godot", "tsconfig.json",
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "cargo.lock",
    "pipfile", "pipfile.lock", "poetry.lock", "uv.lock", "environment.yml",
    "composer.lock", "gemfile", "gemfile.lock", "gradlew", "settings.gradle",
    "dockerfile", "compose.yaml", "docker-compose.yml", "renv.lock", "go.sum",
    "projectsettings", "pubspec.yaml", "angular.json",
}
_SYNC_MARKERS = {".sync", ".syncroot", ".sync-root", ".stfolder", ".stignore"}
_SOFTWARE_DIRS = {
    "program files", "program files (x86)", "programdata", "appdata", "system32",
    "syswow64", "windows", "applications", "bin", "lib", "libs", "libexec",
    "runtime", "plugins", "drivers", "site-packages", "node_modules", "dist-packages",
    "software", "system", "packages", "programs", "application support", "user data",
    "conda-meta", "venv", ".venv", "$recycle.bin", "system volume information",
}
_LIBRARY_SUFFIXES = (
    ".photoslibrary", ".photolibrary", ".musiclibrary", ".library", ".bundle",
    ".lrdata", ".lrcat-data", ".aplibrary", ".fcpbundle", ".imovielibrary", ".photolibrarydb",
)
_DANGEROUS = set(
    "exe dll sys msi msp appx com scr cmd bat vbs ps1 sh py reg inf jar js lnk url "
    "ocx so dylib pyd pyc docm xlsm pptm xlam dotm".split()
)
_BACKUP = {"bak", "bkp", "backup", "old", "orig", "save", "swp"}
_TEMP = {"tmp", "temp", "part", "partial", "download", "crdownload", "lock", "lck"}
_SUBTITLES = {"srt", "vtt", "ass", "ssa", "sub", "idx", "smi", "sup"}
_SIDECARS = _SUBTITLES | {
    "xmp", "aae", "json", "xml", "nfo", "thm", "lrv", "cue", "sfl",
    "sha256", "md5", "sig",
}
_WRAPPERS = _SIDECARS | _BACKUP | _TEMP
_PRIVATE = set(
    "passport passports ssn identity idcard health medical diagnosis insurance salary payroll "
    "tax taxes taxreturn bank banking statement contract contracts private sensitive confidential "
    "financial finance invoice invoices password passwords secrets secret credentials wallet "
    "payslip payslips paycheck paychecks paystub paystubs wages pension income revenue "
    "idcard nationalid identitycard visa biometric biometrics prescription patient patients "
    "recovery codes keys keychain".split()
)
_PRIVATE.update("checkup checkups clinical clinic hospital radiology laboratory prescriptions "
                "mortgage licence license licenses nda resume paysheet statements".split())
_PRIVATE_EXT = set("pem key p12 pfx kdbx gpg asc ppk ovpn env".split())
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)")
_LANGUAGE = re.compile(
    r"(?:[a-z]{2}|eng|chi|zho|jpn|kor|spa|por|fre|fra|ger|deu|ita|rus|ara|hin|und)"
    r"(?:[-_](?:[a-z]{2,4}|\d{3})){0,2}"
)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def category(kind: str) -> str:
    """Return a display category independently of whether the entry is eligible."""
    kind = kind.lower()
    return _GROUPS.get(_ALIASES.get(kind, kind), "other")


def _words(name: str) -> set[str]:
    return set(re.findall(r"[a-z]+", name))


def _context(name: str) -> set[str]:
    """Flags belonging to this directory itself, never to adjacent directories."""
    words = _words(name)
    result = set()
    if name in _SOFTWARE_DIRS or name.endswith((".app", ".framework", ".dist-info")):
        result.add("software")
    if name in {"src", "projects", "project", ".git", ".hg", ".svn", ".idea", ".vscode"}:
        result.add("project")
    if words & {"backup", "backups", "snapshot", "snapshots", "restore", "recovery",
                "windowsimagebackup", "filehistory", "timemachine", "backupsdb"} or any(
        token in name for token in ("备份", "備份", "快照", "恢复", "還原")
    ):
        result.add("backup")
    if words & {"cloud", "sync", "synced", "syncing", "cloudsync", "syncroot", "onedrive", "dropbox",
                "icloud", "syncthing", "nextcloud", "owncloud", "seafile", "boxsync", "pcloud",
                "googledrive", "gdrive", "megasync", "nutstore", "synology", "baidunetdisk"} or any(
        token in name for token in ("同步", "网盘", "雲端", "云盘", "雲盤", "坚果云", "堅果雲",
                                    "微云", "百度云", "云端", "阿里云")
    ) or bool(re.search(
        r"(?:^|[^a-z])(?:google|one|icloud|box|proton|amazon|synology|baidu)[\s_.-]*drive(?:$|[^a-z])", name
    )):
        result.add("sync")
    if name in {"library", "libraries", "photo library", "照片图库"} or name.endswith(_LIBRARY_SUFFIXES):
        result.add("library")
    if words & {"games", "game", "saves", "savegames", "savegame", "steamapps"} or any(
        token in name for token in ("游戏", "遊戲", "存档", "存檔")
    ):
        result.add("game")
    if words & {"cache", "caches", "temp", "tmp", "thumbnails", "pycache", "gpucache", "cacheddata"} or any(
        token in name for token in ("缓存", "緩存", "临时文件")
    ):
        result.add("cache")
    return result


def folder_flags(directory: str, names: set[str]) -> frozenset[str]:
    """Use a short folder name and immediate entries. Callers inherit parent flags.

    A project marker describes its parent. A self-contained library directory
    describes only its own contents. A loose installer on a desktop is not
    sufficient evidence that every adjacent file is part of that program.
    """
    result = _context(_fold(directory))
    names = {_fold(name) for name in names}
    if names & _PROJECT_MARKERS or any(
        n.endswith((".sln", ".vcxproj", ".csproj", ".rproj", ".xcodeproj")) for n in names
    ):
        result.add("project")
    if names & _SYNC_MARKERS:
        result.add("sync")
    if names & {"pyvenv.cfg", "conda-meta", "uninstall.exe", "install.log"} or (
        any(n.endswith(".exe") for n in names)
        and (names & {"bin", "lib", "plugins", "resources"} or any(n.endswith(".dll") for n in names))
    ):
        result.add("software")
    if names & {".backup", ".snapshot", "backup.manifest"}:
        result.add("backup")
    if any(n.endswith((".lrcat", ".librarydb", ".cosessiondb", ".cocatalogdb")) for n in names):
        result.add("library")
    if any(n.endswith((".sav", ".savegame", ".pak")) for n in names):
        result.add("game")
    return frozenset(result)


def _invalid(part: str) -> bool:
    return (
        not part or part in {".", ".."} or part.endswith((" ", "."))
        or bool(_RESERVED.match(part)) or any(c in '<>:"/\\|?*' for c in part)
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in part)
    )


def _sensitive(part: str) -> bool:
    return bool(_words(part) & _PRIVATE) or any(
        x in part for x in ("隐私", "私密", "机密", "身份证", "護照", "护照", "证件", "合同",
                           "银行", "工资", "病历", "发票", "密码", "密钥", "私钥", "助记词",
                           "薪资", "薪水", "税单", "报税", "个税", "纳税", "病史", "诊断", "处方",
                           "医疗", "保密", "社保", "财务", "保险", "居住证", "驾驶证", "户口", "出生证",
                           "体检", "健檢", "體檢", "病患", "门诊", "住院", "化验", "检查报告", "检验报告",
                           "医保", "病例", "病案", "银行卡", "征信", "房产证", "结婚证", "简历", "签证")
    )


def inspect_policy(
    relative: str, kind: str, confidence: str, flags: frozenset[str],
) -> tuple[str, str]:
    """Return a role and hold reason. Only an empty reason permits a preview."""
    parts = [_fold(p) for p in relative.split("/")]
    if any(_invalid(part) for part in parts):
        return "unknown", "invalid_path"
    leaf = parts[-1]
    suffixes = leaf.split(".")[1:]
    if "incomplete" in flags:
        return "unknown", "incomplete"
    if any(_sensitive(p) for p in parts) or _PRIVATE_EXT.intersection(suffixes):
        return "sensitive", "sensitive"
    context = set(flags)
    for directory in parts[:-1]:
        context.update(_context(directory))
    for reason, role in (
        ("backup", "backup"), ("sync", "backup"), ("game", "game"),
        ("project", "project"), ("library", "software"), ("cache", "software"),
        ("software", "software"),
    ):
        if reason in context:
            return role, reason
    if context:
        return "unknown", "unknown_context"
    if _BACKUP.intersection(suffixes) or "backup" in _context(leaf):
        return "backup", "backup"
    if _DANGEROUS.intersection(suffixes):
        return "software", "software"
    if leaf.startswith(("~", ".~", ".#")) or leaf.endswith(("~", "#")) or _TEMP.intersection(suffixes):
        return "unknown", "temporary"
    if any(p.startswith(".") for p in parts):
        return "unknown", "hidden"
    if _SIDECARS.intersection(suffixes):
        return "unknown", "companion"
    if confidence == "conflict" or _SUFFIXES.intersection(suffixes[:-1]):
        return "unknown", "conflict"
    if category(kind) == "other":
        return "unknown", "unsupported_type"
    if confidence != "verified":
        return "unknown", "not_verified"
    # Never let Unicode normalization turn a look-alike extension into a match.
    ext = relative.rsplit("/", 1)[-1].rpartition(".")[2].lower()
    kind = kind.lower()
    if not suffixes or not ext.isascii() or _ALIASES.get(ext, ext) != _ALIASES.get(kind, kind):
        return "unknown", "conflict"
    return "personal", ""


def family_key(relative: str) -> str:
    """Match sidecars, subtitles, and lock files conservatively within one parent.

    The key is only for grouping. It must never be used as a path or as
    evidence that two objects contain the same bytes.
    """
    prefix, sep, leaf = _fold(relative).rpartition("/")
    leaf = leaf.removeprefix(".~lock.").removeprefix("~$").removeprefix("._")
    leaf = leaf.lstrip(".~#").rstrip("~#")
    parts = leaf.split(".")
    subtitle = False
    wrapped = False
    while len(parts) > 1 and parts[-1] in _WRAPPERS:
        suffix = parts.pop()
        subtitle |= suffix in _SUBTITLES
        wrapped = True
    if subtitle:
        # Only strip one language tag. Earlier short components may belong
        # to the title, for example "trailer.cut.en.srt".
        language_seen = False
        while len(parts) > 1:
            tag = parts[-1]
            if tag not in {"forced", "default", "sdh", "cc", "commentary"}:
                if language_seen or not _LANGUAGE.fullmatch(tag):
                    break
                language_seen = True
            parts.pop()
    if len(parts) > 1 and (not wrapped or parts[-1] in _SUFFIXES):
        parts.pop()
    # An unfamiliar extra suffix can still be an attachment to a known file.
    if len(parts) > 1 and parts[-1] in _SUFFIXES:
        parts.pop()
    return prefix + sep + ".".join(parts)
