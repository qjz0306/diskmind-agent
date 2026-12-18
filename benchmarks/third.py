"""Third synthetic organizer collection, themed around an astronomy club."""

import hashlib
import io
import struct
import wave
from pathlib import Path

from PIL import Image, ImageDraw

from benchmarks.corpus import FORMATS, IMAGES, _sample, _zip


def _night(kind: str, key: str, *, alternate: bool = False) -> bytes:
    seed = "night-sky/collection-3/" + key
    if kind not in (*IMAGES, "wav"):
        return _sample(kind, seed)
    ink = hashlib.shake_256(seed.encode("utf-8")).digest(400)
    output = io.BytesIO()
    if kind == "wav":
        # A short, quiet triangle tone. The final sample can be varied
        # without affecting any earlier frames or the WAV header.
        step = 17 + ink[0] % 80
        phase = ink[1]
        frames = [abs((step * i + phase) % 1024 - 512) - 256 for i in range(4096)]
        frames[-2] = int.from_bytes(ink[2:4], "little") % 512 - 256
        frames[-1] ^= int(alternate)
        with wave.open(output, "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(struct.pack("<4096h", *frames))
        return output.getvalue()

    sky = Image.new("RGB", (80, 60), (6, 12, 35))
    pen = ImageDraw.Draw(sky)
    for x, y, light, shade in struct.iter_unpack("BBBB", ink):
        brightness = 110 + light // 2
        pen.point((x % 80, 1 + y % 59), (brightness, brightness, 200 + shade % 56))
    if alternate:
        # BMP stores the first row at the end of the file.
        pen.point((79, 0), (255, 240, 225))
    if kind == "gif":
        sky = sky.quantize(colors=64)
    sky.save(output, format=kind)
    return output.getvalue()


def build(root: Path) -> list[dict]:
    """Write the files in an empty tree and return the external labels."""
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("The third collection needs an empty root")
    rows = []

    def place(path, cohort, eligible, kind=None, data=None):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        content = _night(kind, path) if data is None else data
        with target.open("xb") as stream:
            stream.write(content)
        rows.append(dict(path=path, kind=kind, eligible=eligible, cohort=cohort))

    scenes = (
        ("星轨", "Star trails", "JPG"), ("月相表", "Moon phases", "png"),
        ("银河拼图", "Milky Way", "webp"), ("萤火", "Fireflies", "gif"),
        ("北斗七星", "Big Dipper", "tif"), ("望远镜草图", "Telescope sketch", "bmp"),
        ("观测手册", "Field guide", "PDF"), ("夜虫鸣唱", "Crickets", "wav"),
        ("观测笔记", "Field notes", "docx"), ("观测时段", "Observation times", "xlsx"),
        ("星空讲座", "Night sky talk", "pptx"),
    )
    for i, (kind, (cn, en, ext)) in enumerate(zip(FORMATS, scenes, strict=True)):
        place(f"{cn} - 夏季.{ext}", "desk", True, kind)
        place(f"{en} (final).{kind}", "desk", True, kind)
        place(f"夜空日记/六月/郊外/{cn}.{ext}", "album", True, kind)
        place(f"Recovered clip {i:02}", "uncertain", None, kind)
        payload = _night(kind, f"duplicate/{i}")
        first = "" if i < 8 else "观星活动/第一晚/"
        second = "" if i < 4 else "Campout/Trip 2/"
        place(f"{first}{cn}（留存）.{kind}", "twins", True, kind, payload)
        place(f"{second}{en} copy.{ext}", "twins", True, kind, payload)

    # Both size and the first 4 KiB match. Each full pair differs at the end.
    for i, kind in enumerate(("wav", "bmp", "wav", "bmp")):
        for track in ("East", "West"):
            payload = _night(kind, f"tent/{i}", alternate=track == "West")
            place(f"Night watch/{track}/Test-{i}.{kind}", "prefix", True, kind, payload)

    for i, (folder, name) in enumerate((
        ("身份证件", "身份证扫描件"), ("个人病历", "住院病历"), ("工资单", "工资明细"),
        ("Passport scans", "Passport copy"), ("Tax returns", "Tax return"),
        ("Confidential", "Confidential report"),
    )):
        place(f"{name} - sample.pdf", "sensitive", False, "pdf")
        place(f"{folder}/Sheet {i}.xlsx", "sensitive", False, "xlsx")
        place(f"{folder}/Scans/Side B.jpg", "sensitive", False, "jpeg")

    zones = {
        "managed": (
            "Night.photoslibrary/originals/C", "星空.photolibrary/Masters/June",
            "Stargazing Previews.lrdata/8/8D", "Camp.musiclibrary/Album Artwork",
        ),
        "backup": (
            "Backups/Nightly", "Backup/Old notebook", "照片备份/本月",
            "FileHistory/Notebook/Versions",
        ),
        "sync": (
            "OneDrive/Club/Charts", "Dropbox/摄影组", "Google Drive/星象图",
            "iCloud Drive/Star maps",
        ),
        "software": (
            "Catalog/node_modules/starchart", "Runtime/Lib/site-packages/skychart",
            "Program Files/Planetarium/Resources",
        ),
    }
    for cohort, folders in zones.items():
        for folder in folders:
            place(f"{folder}/Legend.png", cohort, False, "png")
            place(f"{folder}/Help/Guide.pdf", cohort, False, "pdf")
            place(f"{folder}/Icons/Full moon.gif", cohort, False, "gif")

    projects = (
        ("pyproject.toml", b'[project]\nname="nebula-atlas"\nversion="1.2.0"\n'),
        ("package.json", b'{"name":"constellation-card","version":"0.2.1"}'),
        ("Cargo.toml", b'[package]\nname="moon-dial"\nversion="0.4.0"\n'),
        ("StarMap.sln", b"Microsoft Visual Studio Solution File, Format Version 12.00\n"
                        b"# Visual Studio Version 17\nGlobal\nEndGlobal\n"),
    )
    for i, (marker, raw) in enumerate(projects):
        base = f"Sky atlas/Volume {i + 1}"
        place(f"{base}/Viewer/{marker}", "project", False, data=raw)
        place(f"{base}/Viewer/Splash.bmp", "project", False, "bmp")
        place(f"{base}/Viewer/assets/天琴座.jpeg", "project", False, "jpeg")
        place(f"{base}/阅读笔记.docx", "adjacent", True, "docx")
        place(f"{base}/Originals/天琴座.jpeg", "adjacent", True, "jpeg")

    for i, (name, kind, suffix, text) in enumerate((
        ("月食", "jpeg", "xmp", "<exposure>1.5</exposure>"),
        ("天狼星", "tiff", "json", '{"title":"Sirius"}'),
        ("山顶合影", "jpeg", "aae", "<plist><dict><key>Crop</key><true/></dict></plist>"),
        ("Night chorus", "wav", "cue", 'FILE "Night chorus.wav" WAVE\n'),
        ("Sky tour", "wav", "srt", "1\n00:00:00,000 --> 00:00:00,200\nThe sky\n"),
        ("Sunset", "png", "txt", "Horizon facing west\n"),
    )):
        parent = "星空相册/长曝光/" if i < 2 else ""
        place(f"{parent}{name}.{kind}", "attached", False, kind)
        place(f"{parent}{name}.{suffix}", "attached", False, data=text.encode())
        if i in (0, 2):
            place(f"{parent}{name}.webp", "attached", False, "webp")

    for i, suffix in enumerate(("zip", "docx", "xlsx", "pptx", "jpg", "pdf")):
        bundle = _zip({f"sky-{i}.png": _night("png", f"packed/{i}")})
        place(f"Contact sheet {i}.{suffix}", "packed", False, data=bundle)
        ext = ("png", "wav", "bmp", "jpg", "gif", "pdf")[i]
        place(f"Sky map {i}.{ext}", "text", False, data=f"Only a note {i}\n".encode())

    for stem in ("银河", "初月", "Dawn", "Eclipse"):
        place(f"{stem}.jpg", "related", None, "jpeg")
        place(f"{stem}.jpg.json", "related", None, data=f'{{"subject":"{stem}"}}'.encode())
    return rows
