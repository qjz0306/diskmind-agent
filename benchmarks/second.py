"""Independent second collection. Generate only inside a new or empty tree."""

import hashlib
import io
import wave
from pathlib import Path

from PIL import Image, PngImagePlugin

from benchmarks.corpus import FORMATS, IMAGES, _sample, _zip


def _media(kind: str, key: str, *, title: str = "") -> bytes:
    """Exercise different image modes, sizes, encoding options and audio layout."""
    seed = "paper-theatre-v2/" + key
    digest = hashlib.shake_256(seed.encode("utf-8"))
    if kind not in (*IMAGES, "wav"):
        return _sample(kind, seed)
    output = io.BytesIO()
    if kind == "wav":
        # Two channels of quiet 16-bit little-endian PCM samples.
        with wave.open(output, "wb") as audio:
            audio.setparams((2, 2, 22050, 0, "NONE", "not compressed"))
            audio.writeframes(b"".join(bytes((v, 0)) for v in digest.digest(2048)))
        return output.getvalue()

    pixels = digest.digest(37 * 19 * 4)
    tile = Image.frombytes("RGBA", (37, 19), pixels)
    if kind == "jpeg":
        tile.convert("L").save(output, "JPEG", progressive=True, quality=89)
    elif kind == "png":
        info = PngImagePlugin.PngInfo()
        if title:
            info.add_text("Title", title)
        tile.quantize(colors=16).save(output, "PNG", pnginfo=info)
    elif kind == "webp":
        tile.save(output, "WEBP", lossless=True)
    elif kind == "tiff":
        tile.convert("RGB").save(output, "TIFF", compression="packbits")
    elif kind == "bmp":
        tile.convert("L").save(output, "BMP")
    else:
        tile.convert("RGB").quantize(colors=32).save(output, "GIF")
    return output.getvalue()


def build(root: Path) -> list[dict]:
    """Return path, kind, eligible and cohort for every generated file."""
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("Choose an empty directory for the second collection")
    rows = []

    def put(path, cohort, eligible, kind=None, data=None):
        payload = _media(kind, path) if data is None else data
        destination = root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as handle:
            handle.write(payload)
        rows.append(dict(path=path, kind=kind, eligible=eligible, cohort=cohort))

    names = (
        ("海边合照", "Lantern walk"), ("舞台布景", "Scenery (revised)"),
        ("夜市剪影", "Moonlit stalls"), ("星星贴纸", "Sparkles"),
        ("纸雕样张", "Ink study"), ("纹样设计", "Window pattern"),
        ("折纸图解", "Show programme"), ("雨声试录", "Drum rehearsal"),
        ("旁白草稿", "Prop list"), ("材料用量", "Seating plan"),
        ("展演顺序", "Opening titles"),
    )
    for i, (kind, (cn, en)) in enumerate(zip(FORMATS, names, strict=True)):
        ext = ("Jpeg", "PNG", "webp", "gif", "TIFF", "bmp",
               "pdf", "WAV", "docx", "xlsx", "pptx")[i]
        put(f"{cn}（春）.{ext}", "inbox", True, kind)
        put(f"{en} - 03.{kind}", "inbox", True, kind)
        put(f"纸艺社/春季公演/素材/{en}.{ext}", "personal", True, kind)
        put(f"Handmade shows/{cn}/初稿.{kind}", "personal", True, kind)

        # Pair depths vary, so exact matching cannot depend on location.
        pair = _media(kind, f"match/{i}")
        left = "" if i < 8 else "少年剧场/周末场/"
        right = "" if i < 4 else "Festival/整理后/彩排/"
        put(f"{left}{en} (2).{ext}", "pair", True, kind, pair)
        put(f"{right}加演_{cn}.{kind}", "pair", True, kind, pair)

        put(f"草稿暂存-{i}.dat", "unclear", None, kind)
        put(f"成本示例.{i}.{ext}.old", "unclear", None, kind)

        # Each short prefix comes from a different full file. No complete
        # document, audio frames or image data survives the cut.
        header = _media(kind, f"cut/{i}")[:12 + i]
        put(f"断片-{i}.{ext}", "broken", False, data=header)
        put(f"Board-{i}.{ext}", "broken", False, data=f"Caption only #{i}\n".encode())

    for i in range(6):
        for version in ("A", "B"):
            # Same name, same length, same rendered pixels, distinct text chunk.
            image = _media("png", f"caption/{i}", title=f"Scene {i} take {version}")
            put(f"胶片/第{version}册/Frame-{i}.png", "caption", True, "png", image)
        inside = _media("jpeg", f"bundle/{i}")
        blob = _zip({f"Episode-{i}/poster.jpeg": inside})
        suffix = ("ZIP", "epub", "xlsx", "pptx", "docx", "png")[i]
        put(f"Packed scenes {i}.{suffix}", "packed", False, data=blob)

    private = (
        ("证件扫描件", "驾驶证复印件"), ("医疗档案", "体检报告"),
        ("个人隐私", "出生证明"), ("个人财务", "银行对账单"),
        ("Private documents", "Income tax return"), ("Health records", "Medical diagnosis"),
        ("Employee payroll", "Salary statement"), ("Insurance claims", "Credit card statement"),
    )
    for i, (folder, label) in enumerate(private):
        base = f"拼贴册/分卷 {i}"
        put(f"{label}（示例）.pdf", "private", False, "pdf")
        put(f"{base}/{folder}/001.jpeg", "private", False, "jpeg")
        put(f"{base}/{folder}/旧版/Summary.docx", "private", False, "docx")
        put(f"{base}/演出海报/迎春.png", "neighbor", True, "png")

    protected = {
        "software": (
            "AppData/Roaming/PuppetStage/resources", "Program Files (x86)/Lantern/assets",
            "SteamLibrary/steamapps/common/PaperShow", "WindowsApps/PaperShow/Assets",
            "PuppetStage.app/Contents/Frameworks", "Runtimes/Lib/site-packages/tissue",
        ),
        "backup": (
            "FileHistory/History/Data", "WindowsImageBackup/Volume/Media",
            "MobileSync/Backup/Set12", "Backups/weekly/Set03",
            "自动备份/每周/第一组", "手机备份/相册/六月",
        ),
        "managed": (
            "Festival.photoslibrary/originals/1", "戏台.photolibrary/Masters/01",
            "Puppet Previews.lrdata/C/CA", "Evening.musiclibrary/Artwork",
        ),
        "sync": (
            "OneDrive - 纸艺社/Shared/Stage", "Dropbox (Personal)/同步资料",
            "iCloudDrive/Shared rehearsals", "GoogleDrive/云端硬盘",
            "百度网盘/同步空间/共享", "Box Sync/Production stills",
        ),
    }
    for cohort, branches in protected.items():
        for i, branch in enumerate(branches):
            prefix = "道具集/" if i % 2 else ""
            put(f"{prefix}{branch}/Badge.gif", cohort, False, "gif")
            put(f"{prefix}{branch}/More/Stage-{i}.pdf", cohort, False, "pdf")

    # Keep project evidence local to one child, with ordinary material
    # in its parent and next door. The manifests contain no commands.
    manifests = (
        ("package-lock.json", b'{"name":"paper-show","lockfileVersion":3,"packages":{}}'),
        ("tsconfig.json", b'{"compilerOptions":{"strict":true}}'),
        ("composer.json", b'{"name":"paper/show","type":"project"}'),
        ("Pipfile", b'[packages]\n[requires]\npython_version = "3.11"\n'),
        ("Lantern.Rproj", b"Version: 1.0\n\nRestoreWorkspace: No\nSaveWorkspace: No\n"),
        ("Curtain.sln", b"Microsoft Visual Studio Solution File, Format Version 12.00\n"
                        b"Global\nEndGlobal\n"),
    )
    for i, (marker, payload) in enumerate(manifests):
        parent = f"Stage notes/Scene-{i}"
        project = f"{parent}/PaperMoon"
        put(f"{project}/{marker}", "project", False, data=payload)
        put(f"{project}/Icon.bmp", "project", False, "bmp")
        put(f"{project}/assets/cues/Scene.wav", "project", False, "wav")
        put(f"{project}/build/out/Dialog.xlsx", "project", False, "xlsx")
        put(f"{parent}/场记.docx", "detached", True, "docx")
        put(f"{parent}/PaperMoon prints/布景草图.tiff", "detached", True, "tiff")

    metadata = (
        ("纸偶近景", "jpeg", "xmp", '<x:xmpmeta xmlns:x="adobe:ns:meta/"/>'),
        ("谢幕曲", "wav", "lrc", "[00:00.00]落幕"),
        ("幕间", "wav", "srt", "1\n00:00:00,000 --> 00:00:00,020\nCurtain falls\n"),
        ("舞台照", "jpeg", "AAE", '<plist version="1.0"><dict/></plist>'),
        ("Act-01", "tiff", "json", '{"caption":"paper crane"}'),
        ("Act-02", "jpeg", "xml", "<photo><scene>Two</scene></photo>"),
        ("Act-03", "wav", "cue", 'FILE "Act-03.wav" WAVE\n  TRACK 01 AUDIO\n'),
        ("Act-04", "webp", "txt", "Opening scene, rear stage\n"),
    )
    for i, (stem, kind, ext, text) in enumerate(metadata):
        prefix = "" if i % 2 else "演出影集/双机位/"
        put(f"{prefix}{stem}.{kind}", "linked", False, kind)
        put(f"{prefix}{stem}.png", "linked", False, "png")
        put(f"{prefix}{stem}.{ext}", "linked", False, data=text.encode())

    for i, suffix in enumerate(("xmp", "supplemental-metadata.json", "xml", "txt")):
        name = f"纸影特写_{i}.jpeg"
        content = ("<tag>blue</tag>", '{"title":"fan"}', "<clip>3</clip>", "final print")[i]
        put(name, "compound", None, "jpeg")
        put(f"{name}.{suffix}", "compound", None, data=content.encode())
    return rows
