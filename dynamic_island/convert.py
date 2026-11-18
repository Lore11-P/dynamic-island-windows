from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from xml.sax.saxutils import escape

from PySide6.QtCore import QObject, Signal

from . import platform

CREATE_NO_WINDOW = platform.CREATE_NO_WINDOW

IMAGE_EXTS = {
    "jpg", "jpeg", "png", "webp", "gif", "heic", "heif", "avif", "svg",
    "tiff", "tif", "bmp", "psd", "raw", "cr2", "nef", "arw", "dng",
}
VIDEO_EXTS = {"mp4", "mkv", "mov", "avi", "webm", "wmv", "m4v", "flv", "3gp", "mts", "m2ts"}
AUDIO_EXTS = {"mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff", "aif", "mid", "midi"}
DOC_EXTS = {"txt", "pdf", "docx", "doc", "odt", "rtf", "md", "markdown", "pages", "epub", "mobi", "tex"}
THREED_EXTS = {"obj", "stl", "fbx", "glb", "gltf", "blend", "3ds", "dae", "step", "stp", "ply"}
ARCHIVE_EXTS = {"zip", "rar", "7z", "tar", "gz", "tgz", "tbz2", "txz", "bz2", "xz", "iso", "dmg"}

RAW_EXTS = {"raw", "cr2", "nef", "arw", "dng"}
TRIMESH_EXTS = {"obj", "stl", "ply", "glb", "gltf"}
BLENDER_EXTS = {"fbx", "blend"}

IMAGE_TARGETS = [
    ("jpg", "JPG"), ("png", "PNG"), ("webp", "WebP"), ("gif", "GIF"),
    ("heic", "HEIC"), ("avif", "AVIF"), ("tiff", "TIFF"), ("bmp", "BMP"),
    ("psd", "PSD"), ("svg", "SVG"), ("raw", "RAW"),
]
VIDEO_TARGETS = [
    ("mp4", "MP4"), ("mkv", "MKV"), ("mov", "MOV"), ("avi", "AVI"),
    ("webm", "WebM"), ("wmv", "WMV"), ("m4v", "M4V"), ("flv", "FLV"),
    ("3gp", "3GP"), ("mts", "MTS"), ("m2ts", "M2TS"),
]
AUDIO_TARGETS = [
    ("mp3", "MP3"), ("wav", "WAV"), ("flac", "FLAC"), ("aac", "AAC"),
    ("m4a", "M4A"), ("ogg", "OGG"), ("opus", "OPUS"), ("wma", "WMA"),
    ("aiff", "AIFF"), ("mid", "MIDI"),
]
DOC_TARGETS = [
    ("pdf", "PDF"), ("docx", "DOCX"), ("doc", "DOC"), ("odt", "ODT"),
    ("rtf", "RTF"), ("txt", "TXT"), ("md", "Markdown"), ("pages", "Pages"),
    ("epub", "EPUB"), ("mobi", "MOBI"), ("tex", "TeX"),
]
THREED_TARGETS = [
    ("obj", "OBJ"), ("stl", "STL"), ("fbx", "FBX"), ("glb", "GLB"),
    ("gltf", "glTF"), ("blend", "BLEND"), ("3ds", "3DS"), ("dae", "DAE"),
    ("step", "STEP"), ("stp", "STP"), ("ply", "PLY"),
]
ARCHIVE_TARGETS = [
    ("zip", "ZIP"), ("rar", "RAR"), ("7z", "7Z"), ("tar", "TAR"),
    ("gz", "GZ"), ("tgz", "TGZ"), ("bz2", "BZ2"), ("xz", "XZ"),
    ("iso", "ISO"), ("dmg", "DMG"),
]

BLENDER_SCRIPT = r'''
import sys
import bpy

args = sys.argv[sys.argv.index("--") + 1:]
src, dst, sext, dext = args

if sext == "blend":
    bpy.ops.wm.open_mainfile(filepath=src)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if sext == "obj":
        bpy.ops.wm.obj_import(filepath=src)
    elif sext == "stl":
        bpy.ops.wm.stl_import(filepath=src)
    elif sext == "fbx":
        bpy.ops.import_scene.fbx(filepath=src)
    elif sext in ("glb", "gltf"):
        bpy.ops.import_scene.gltf(filepath=src)
    elif sext == "ply":
        bpy.ops.wm.ply_import(filepath=src)
    else:
        sys.stderr.write("unsupported import\n")
        sys.exit(1)

if dext == "obj":
    bpy.ops.wm.obj_export(filepath=dst)
elif dext == "stl":
    bpy.ops.wm.stl_export(filepath=dst)
elif dext == "fbx":
    bpy.ops.export_scene.fbx(filepath=dst)
elif dext in ("glb", "gltf"):
    bpy.ops.export_scene.gltf(filepath=dst, export_format=("GLB" if dext == "glb" else "GLTF_SEPARATE"))
elif dext == "ply":
    bpy.ops.wm.ply_export(filepath=dst)
elif dext == "blend":
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    sys.stderr.write("unsupported export\n")
    sys.exit(1)
'''


def _module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _which(*names: str) -> Path | None:
    for name in names:
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def _find_blender() -> Path | None:
    found = _which("blender")
    if found:
        return found
    if not platform.IS_WINDOWS:
        return None
    base = Path(r"C:\Program Files\Blender Foundation")
    if base.is_dir():
        candidates = sorted(base.glob("Blender */blender.exe"), reverse=True)
        if candidates:
            return candidates[0]
    return None


def _find_sevenzip() -> Path | None:
    found = _which("7z", "7za")
    if found:
        return found
    if not platform.IS_WINDOWS:
        return None
    candidate = Path(r"C:\Program Files\7-Zip\7z.exe")
    return candidate if candidate.exists() else None


def _find_rar() -> Path | None:
    found = _which("rar")
    if found:
        return found
    if not platform.IS_WINDOWS:
        return None
    candidate = Path(r"C:\Program Files\WinRAR\rar.exe")
    return candidate if candidate.exists() else None


def _find_soffice() -> Path | None:
    found = _which("soffice", "libreoffice")
    if found:
        return found
    if not platform.IS_WINDOWS:
        return None
    candidates = [
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    ]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.extend([
            Path(local) / "LibreOffice" / "program" / "soffice.exe",
            Path(local) / "Programs" / "LibreOffice" / "program" / "soffice.exe",
        ])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


class Tools:
    def __init__(self):
        self.ffmpeg = _which("ffmpeg")
        self.blender = _find_blender()
        self.sevenzip = _find_sevenzip()
        self.rar = _find_rar()
        self.soffice = _find_soffice()
        self.pillow = _module("PIL")
        self.heif = _module("pillow_heif")
        self.rawpy = _module("rawpy")
        self.pandoc = _module("pypandoc")
        self.pypdf = _module("pypdf")
        self.pdfium = _module("pypdfium2")
        self.reportlab = _module("reportlab")
        self.svg = _module("svglib") and _module("reportlab")
        self.trimesh = _module("trimesh")


_TOOLS: Tools | None = None


def get_tools() -> Tools:
    global _TOOLS
    if _TOOLS is None:
        _TOOLS = Tools()
    return _TOOLS


def _ext(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".tar.gz"):
        return "tgz"
    if name.endswith(".tar.bz2"):
        return "tbz2"
    if name.endswith(".tar.xz"):
        return "txz"
    return path.suffix.lower().lstrip(".")


def _category(ext: str) -> str:
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in DOC_EXTS:
        return "document"
    if ext in THREED_EXTS:
        return "3d"
    if ext in ARCHIVE_EXTS:
        return "archive"
    return ""


def _available(tools: Tools, category: str, src_ext: str, target: str) -> tuple[bool, str]:
    if category == "image":
        if target == "psd":
            return False, "scrittura PSD non supportata"
        if target == "svg":
            return False, "serve vettorializzazione"
        if target == "raw":
            return False, "RAW è un formato di acquisizione"
        if src_ext in RAW_EXTS and not tools.rawpy:
            return False, "rawpy non installato"
        if not tools.pillow:
            return False, "Pillow non installato"
        if target in ("heic", "avif") and not tools.heif:
            return False, "pillow-heif non installato"
        if src_ext == "svg":
            if target == "pdf":
                return (tools.svg, "svglib non installato" if not tools.svg else "")
            if not tools.svg or not tools.pdfium:
                return False, "svglib/pypdfium2 non installati"
        return True, ""

    if category in ("video", "audio"):
        if src_ext in ("mid", "midi"):
            return False, "sintesi MIDI non supportata"
        if target in ("mid", "midi"):
            return False, "richiede trascrizione MIDI"
        if not tools.ffmpeg:
            return False, "ffmpeg non trovato"
        return True, ""

    if category == "document":
        if target in ("pages", "mobi"):
            reason = {"pages": "Pages non supportato", "mobi": "serve Calibre"}[target]
            return False, reason
        if src_ext in ("pages", "mobi"):
            return False, "formato sorgente non supportato"

        office_src = src_ext in ("docx", "doc", "odt", "rtf", "txt")
        if target in ("png", "jpg"):
            if src_ext != "pdf":
                return False, "solo da PDF"
            return (tools.pdfium, "pypdfium2 non installato" if not tools.pdfium else "")

        if src_ext == "pdf":
            if target in ("docx", "doc", "odt", "rtf"):
                if tools.soffice:
                    return True, ""
                if target != "doc" and tools.pandoc and tools.pypdf:
                    return True, ""
                return False, "serve LibreOffice"
            if target in ("txt", "md"):
                return (tools.pypdf, "pypdf non installato" if not tools.pypdf else "")
            if target in ("epub", "tex"):
                ok = tools.pandoc and tools.pypdf
                return (ok, "pandoc/pypdf non installati" if not ok else "")
            return False, "non supportato"

        if target == "pdf":
            if office_src and tools.soffice:
                return True, ""
            if src_ext in ("md", "markdown", "tex", "epub") and tools.pandoc and tools.soffice:
                return True, ""
            if src_ext in ("txt", "md", "markdown") and tools.reportlab:
                return True, ""
            if tools.reportlab and tools.pandoc and src_ext != "doc":
                return True, ""
            return False, "serve LibreOffice o reportlab"

        if target in ("docx", "doc", "odt", "rtf", "txt"):
            if office_src and tools.soffice:
                return True, ""
            if target == "doc":
                return False, "converti prima in DOCX"
            if src_ext in ("txt", "md", "markdown") and target == "txt":
                return True, ""
            if src_ext in ("docx", "odt", "rtf", "txt", "md", "markdown", "tex", "epub") and target in ("docx", "odt", "rtf"):
                return (tools.pandoc, "pandoc non installato" if not tools.pandoc else "")
            if src_ext in ("docx", "odt", "rtf") and target == "txt":
                return (tools.pandoc, "pandoc non installato" if not tools.pandoc else "")
            return False, "non supportato"

        if target in ("md", "epub", "tex"):
            if src_ext in ("txt", "md", "markdown") and target == "md":
                return True, ""
            if src_ext == "doc":
                return False, "converti prima in DOCX"
            if target == "md" and src_ext in ("docx", "odt", "rtf", "epub", "tex") and tools.pandoc:
                return True, ""
            if target in ("epub", "tex") and src_ext in ("docx", "odt", "rtf", "epub", "tex", "md", "markdown", "txt") and tools.pandoc:
                return True, ""
            return False, "pandoc non installato"
        return False, "non supportato"

    if category == "3d":
        if target in ("3ds", "dae"):
            return False, "modulo Blender non disponibile"
        if target in ("step", "stp"):
            return False, "serve FreeCAD"
        if src_ext in ("3ds", "dae", "step", "stp"):
            return False, "formato sorgente non supportato"
        if src_ext in TRIMESH_EXTS and target in TRIMESH_EXTS:
            return (tools.trimesh, "trimesh non installato" if not tools.trimesh else "")
        if src_ext in BLENDER_EXTS and target in BLENDER_EXTS:
            return (tools.blender is not None, "Blender non trovato" if not tools.blender else "")
        if (src_ext in TRIMESH_EXTS and target in BLENDER_EXTS) or (
                src_ext in BLENDER_EXTS and target in TRIMESH_EXTS):
            ok = tools.trimesh and tools.blender is not None
            return (bool(ok), "servono Blender e trimesh" if not ok else "")
        return False, "conversione non supportata"

    if category == "archive":
        if target in ("iso", "dmg"):
            return False, "creazione non supportata"
        if target in ("gz", "bz2", "xz"):
            return False, "solo file singolo: usa TGZ"
        if target == "rar":
            return (tools.rar is not None, "WinRAR non trovato" if not tools.rar else "")
        if target in ("zip", "7z", "tar", "tgz"):
            return (tools.sevenzip is not None, "7-Zip non trovato" if not tools.sevenzip else "")
        return False, "non supportato"

    return False, "non supportato"


def _items(tools: Tools, category: str, src_ext: str, targets) -> list[dict]:
    out: list[dict] = []
    for ext, label in targets:
        if ext == src_ext:
            out.append({"ext": ext, "label": label, "available": False,
                        "reason": "stesso formato"})
            continue
        available, reason = _available(tools, category, src_ext, ext)
        out.append({"ext": ext, "label": label, "available": available,
                    "reason": reason})
    return out


def _groups_for(path: str | Path, tools: Tools) -> list[tuple[str, list[dict]]]:
    src = Path(path)
    ext = _ext(src)
    if ext in IMAGE_EXTS:
        return [
            ("Immagine", _items(tools, "image", ext, IMAGE_TARGETS)),
            ("Documento", _items(tools, "image", ext, [("pdf", "PDF")])),
        ]
    if ext in VIDEO_EXTS:
        return [
            ("Video", _items(tools, "video", ext, VIDEO_TARGETS)),
            ("Audio", _items(tools, "video", ext, AUDIO_TARGETS)),
            ("Immagine", _items(tools, "video", ext, [("gif", "GIF")])),
        ]
    if ext in AUDIO_EXTS:
        return [("Audio", _items(tools, "audio", ext, AUDIO_TARGETS))]
    if ext in DOC_EXTS:
        groups = [("Documento", _items(tools, "document", ext, DOC_TARGETS))]
        if ext == "pdf":
            groups.append(("Immagine", _items(
                tools, "document", ext,
                [("png", "PNG (1\u00aa pagina)"), ("jpg", "JPG (1\u00aa pagina)")],
            )))
        return groups
    if ext in THREED_EXTS:
        return [("3D", _items(tools, "3d", ext, THREED_TARGETS))]
    if ext in ARCHIVE_EXTS:
        return [("Archivio", _items(tools, "archive", ext, ARCHIVE_TARGETS))]
    return []


def _output_path(src: Path, ext: str) -> Path:
    name = src.name
    low = name.lower()
    base = src.stem
    for suffix in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if low.endswith(suffix):
            base = name[:-len(suffix)]
            break
    candidate = src.with_name(f"{base}.{ext}")
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        candidate = src.with_name(f"{base} ({index}).{ext}")
        if not candidate.exists():
            return candidate
    return src.with_name(f"{base}_{uuid.uuid4().hex[:6]}.{ext}")


def _run(cmd: list[str], cwd: str | None = None, timeout: int = 1800) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("conversione scaduta")
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(message[-600:] or f"comando terminato con codice {proc.returncode}")
    return proc


def _require(path: Path, allow_empty: bool = False) -> Path:
    if not path.exists():
        raise RuntimeError("file di output non creato")
    if not allow_empty and path.stat().st_size <= 0:
        raise RuntimeError("file di output vuoto")
    return path


def _pandoc_convert(src: Path, target: str, out: Path) -> None:
    import pypandoc

    formats = {
        "txt": "plain", "md": "gfm", "tex": "latex",
        "docx": "docx", "odt": "odt", "rtf": "rtf", "epub": "epub",
    }
    fmt = formats.get(target, target)
    extra = [] if fmt == "plain" else ["--standalone"]
    try:
        pypandoc.convert_file(str(src), fmt, outputfile=str(out), extra_args=extra)
    except Exception as exc:
        raise RuntimeError(f"pandoc: {exc}") from exc


def _pdf_text(src: Path) -> str:
    import pypdf

    try:
        reader = pypdf.PdfReader(str(src))
        text = "\n\n".join((page.extract_text() or "").strip() for page in reader.pages)
    except Exception as exc:
        raise RuntimeError(f"PDF non leggibile: {exc}") from exc
    if not text.strip():
        raise RuntimeError("PDF senza testo estraibile")
    return text


def _doc_text(src: Path) -> str:
    ext = _ext(src)
    if ext == "pdf":
        return _pdf_text(src)
    if ext == "txt":
        return src.read_text(encoding="utf-8", errors="replace")
    if ext == "md" or ext == "markdown":
        if _module("pypandoc"):
            try:
                import pypandoc
                return pypandoc.convert_file(str(src), "plain")
            except Exception:
                pass
        return src.read_text(encoding="utf-8", errors="replace")
    if ext in ("docx", "odt", "rtf", "epub", "tex"):
        if not _module("pypandoc"):
            raise RuntimeError("pandoc non installato")
        import pypandoc
        try:
            return pypandoc.convert_file(str(src), "plain")
        except Exception as exc:
            raise RuntimeError(f"pandoc: {exc}") from exc
    raise RuntimeError("formato documento non supportato")


def _text_to_pdf(text: str, out: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer

    family = "Helvetica"
    font_path = Path(r"C:\Windows\Fonts\segoeui.ttf")
    if not font_path.exists():
        font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if font_path.exists():
        try:
            pdfmetrics.registerFont(TTFont("SegoeUI", str(font_path)))
            family = "SegoeUI"
        except Exception:
            pass
    style = ParagraphStyle("body", fontName=family, fontSize=11, leading=16)
    story = []
    lines = text.splitlines() or [""]
    for line in lines:
        story.append(Paragraph(escape(line) if line.strip() else "&nbsp;", style))
        story.append(Spacer(1, 4))
    doc = SimpleDocTemplate(
        str(out), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=20 * mm, bottomMargin=20 * mm,
    )
    doc.build(story)


def _pdf_page_image(src: Path, out: Path, target: str) -> None:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(src))
    try:
        page = doc[0]
        image = page.render(scale=2).to_pil()
        if target == "jpg":
            image.convert("RGB").save(out, "JPEG", quality=92, optimize=True)
        else:
            image.save(out, "PNG")
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _convert_image(src: Path, target: str, out: Path) -> Path:
    from PIL import Image, ImageOps, ImageSequence

    ext = _ext(src)
    if ext == "svg" and target == "pdf":
        from reportlab.graphics import renderPDF
        from svglib.svglib import svg2rlg

        drawing = svg2rlg(str(src))
        if drawing is None:
            raise RuntimeError("SVG non leggibile")
        renderPDF.drawToFile(drawing, str(out))
        return _require(out)

    if ext == "svg":
        from reportlab.graphics import renderPDF
        from svglib.svglib import svg2rlg
        import pypdfium2 as pdfium

        tmpdir = Path(tempfile.mkdtemp(prefix="island_svg_"))
        pdf = tmpdir / "render.pdf"
        try:
            drawing = svg2rlg(str(src))
            if drawing is None:
                raise RuntimeError("SVG non leggibile")
            renderPDF.drawToFile(drawing, str(pdf))
            doc = pdfium.PdfDocument(str(pdf))
            try:
                image = doc[0].render(scale=2).to_pil()
            finally:
                doc.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    elif ext in RAW_EXTS:
        import rawpy

        try:
            with rawpy.imread(str(src)) as raw:
                image = Image.fromarray(raw.postprocess())
        except Exception as exc:
            raise RuntimeError(f"RAW non leggibile: {exc}") from exc
    else:
        if ext in ("heic", "heif", "avif"):
            import pillow_heif
            pillow_heif.register_heif_opener()
        try:
            image = Image.open(src)
            if not getattr(image, "is_animated", False):
                image = ImageOps.exif_transpose(image)
        except Exception as exc:
            raise RuntimeError(f"immagine non leggibile: {exc}") from exc

    if target == "pdf":
        image.convert("RGB").save(out, "PDF", resolution=150)
    elif target == "gif":
        if getattr(image, "is_animated", False):
            frames = [frame.convert("P", palette=Image.Palette.ADAPTIVE)
                      for frame in ImageSequence.Iterator(image)]
            frames[0].save(out, "GIF", save_all=True, append_images=frames[1:],
                           duration=image.info.get("duration", 100),
                           loop=image.info.get("loop", 0))
        else:
            image.convert("P", palette=Image.Palette.ADAPTIVE).save(out, "GIF")
    elif target == "webp":
        if getattr(image, "is_animated", False):
            frames = [frame.convert("RGBA") for frame in ImageSequence.Iterator(image)]
            frames[0].save(out, "WEBP", save_all=True, append_images=frames[1:],
                           duration=image.info.get("duration", 100),
                           loop=image.info.get("loop", 0), quality=90, method=6)
        else:
            image.save(out, "WEBP", quality=90, method=6)
    elif target in ("heic", "avif"):
        image.convert("RGB").save(out, "HEIF" if target == "heic" else "AVIF", quality=90)
    elif target == "tiff":
        image.save(out, "TIFF", compression="tiff_lzw")
    elif target == "bmp":
        image.convert("RGB").save(out, "BMP")
    elif target == "jpg":
        image.convert("RGB").save(out, "JPEG", quality=92, optimize=True)
    elif target == "png":
        image.save(out, "PNG")
    else:
        raise RuntimeError("formato immagine non supportato")
    return _require(out)


VIDEO_FLAGS = {
    "mp4": (["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"],
            ["-c:a", "aac", "-b:a", "192k"], ["-movflags", "+faststart"]),
    "mkv": (["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"],
            ["-c:a", "aac", "-b:a", "192k"], []),
    "mov": (["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"],
            ["-c:a", "aac", "-b:a", "192k"], ["-movflags", "+faststart"]),
    "m4v": (["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"],
            ["-c:a", "aac", "-b:a", "192k"], []),
    "webm": (["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0"],
             ["-c:a", "libopus", "-b:a", "128k"], []),
    "avi": (["-c:v", "mpeg4", "-q:v", "5"], ["-c:a", "libmp3lame", "-q:a", "4"], []),
    "wmv": (["-c:v", "wmv2", "-b:v", "2M"], ["-c:a", "wmav2", "-b:a", "192k"], []),
    "flv": (["-c:v", "flv1", "-q:v", "5"], ["-c:a", "libmp3lame", "-q:a", "4"], []),
    "3gp": (["-c:v", "libx264", "-preset", "medium", "-crf", "24", "-pix_fmt", "yuv420p"],
            ["-c:a", "aac", "-b:a", "96k"], []),
    "mts": (["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"],
            ["-c:a", "aac", "-b:a", "192k"], ["-f", "mpegts"]),
    "m2ts": (["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"],
             ["-c:a", "aac", "-b:a", "192k"],
             ["-f", "mpegts", "-mpegts_m2ts_mode", "1"]),
}

AUDIO_FLAGS = {
    "mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    "wav": ["-c:a", "pcm_s16le"],
    "flac": ["-c:a", "flac", "-compression_level", "5"],
    "aac": ["-c:a", "aac", "-b:a", "192k", "-f", "adts"],
    "m4a": ["-c:a", "aac", "-b:a", "192k"],
    "ogg": ["-c:a", "libvorbis", "-q:a", "5"],
    "opus": ["-c:a", "libopus", "-b:a", "128k"],
    "wma": ["-c:a", "wmav2", "-b:a", "192k"],
    "aiff": ["-c:a", "pcm_s16be"],
}


def _convert_media(src: Path, target: str, out: Path, tools: Tools) -> Path:
    if not tools.ffmpeg:
        raise RuntimeError("ffmpeg non trovato")
    base = [str(tools.ffmpeg), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-i", str(src)]
    if target == "gif":
        vf = ("fps=12,scale=480:-2:flags=lanczos,"
              "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse")
        cmd = base + ["-vf", vf, "-an", "-loop", "0", str(out)]
    elif target in AUDIO_FLAGS:
        cmd = base + ["-vn", "-map", "0:a:0", *AUDIO_FLAGS[target], str(out)]
    elif target in VIDEO_FLAGS:
        vflags, aflags, extra = VIDEO_FLAGS[target]
        cmd = base + ["-map", "0:v:0", "-map", "0:a:0?", *vflags, *aflags, *extra, str(out)]
    else:
        raise RuntimeError("formato media non supportato")
    _run(cmd)
    return _require(out)


def _libreoffice_convert(src: Path, target: str, out: Path, tools: Tools,
                         infilter: str | None = None) -> Path:
    if not tools.soffice:
        raise RuntimeError("LibreOffice non trovato")
    filters = {
        "pdf": "pdf",
        "docx": "docx",
        "doc": "doc:MS Word 97",
        "odt": "odt",
        "rtf": "rtf",
        "txt": "txt:Text",
    }
    filt = filters.get(target)
    if not filt:
        raise RuntimeError("formato documento non supportato")
    tmpdir = Path(tempfile.mkdtemp(prefix="island_lo_"))
    profile = tmpdir / "profile"
    outdir = tmpdir / "out"
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        profile_url = "file:///" + profile.as_posix().lstrip("/")
        cmd = [str(tools.soffice), f"-env:UserInstallation={profile_url}",
               "--headless", "--norestore"]
        if infilter:
            cmd.append(f"--infilter={infilter}")
        cmd += ["--convert-to", filt, "--outdir", str(outdir), str(src)]
        _run(cmd, timeout=900)
        produced = outdir / f"{src.stem}.{target}"
        if not produced.exists():
            candidates = sorted(outdir.glob(f"*.{target}"),
                                key=lambda p: p.stat().st_mtime)
            produced = candidates[-1] if candidates else None
        if produced is None or not produced.exists():
            raise RuntimeError("LibreOffice non ha creato il file")
        shutil.move(str(produced), str(out))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return _require(out)


def _convert_document(src: Path, target: str, out: Path) -> Path:
    ext = _ext(src)
    tools = get_tools()
    if ext == "pdf":
        if target in ("png", "jpg"):
            _pdf_page_image(src, out, target)
            return _require(out)
        if target in ("docx", "doc", "odt", "rtf") and tools.soffice:
            _libreoffice_convert(src, target, out, tools, infilter="writer_pdf_import")
            return _require(out)
        text = _pdf_text(src)
        if target in ("txt", "md"):
            out.write_text(text, encoding="utf-8")
            return _require(out, allow_empty=True)
        if target in ("docx", "odt", "rtf", "epub", "tex"):
            tmpdir = Path(tempfile.mkdtemp(prefix="island_pdf_"))
            tmp = tmpdir / "text.md"
            try:
                tmp.write_text(text, encoding="utf-8")
                _pandoc_convert(tmp, target, out)
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
            return _require(out)
        raise RuntimeError("conversione documento non supportata")

    if ext in ("md", "markdown", "tex", "epub") and target == "pdf" and tools.soffice and tools.pandoc:
        tmpdir = Path(tempfile.mkdtemp(prefix="island_doc_"))
        tmp_docx = tmpdir / "document.docx"
        try:
            _pandoc_convert(src, "docx", tmp_docx)
            _libreoffice_convert(tmp_docx, "pdf", out, tools)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return _require(out)

    if ext in ("docx", "doc", "odt", "rtf", "txt") and target in (
            "pdf", "docx", "doc", "odt", "rtf", "txt") and tools.soffice:
        _libreoffice_convert(src, target, out, tools)
        return _require(out)

    if target == "pdf":
        text = _doc_text(src)
        _text_to_pdf(text, out)
        return _require(out)
    if target == "txt":
        text = _doc_text(src)
        out.write_text(text, encoding="utf-8")
        return _require(out, allow_empty=True)
    if target == "md":
        if ext in ("txt", "md", "markdown"):
            text = _doc_text(src)
            out.write_text(text, encoding="utf-8")
            return _require(out, allow_empty=True)
        _pandoc_convert(src, "md", out)
        return _require(out)
    if target in ("docx", "odt", "rtf", "epub", "tex"):
        _pandoc_convert(src, target, out)
        return _require(out)
    raise RuntimeError("conversione documento non supportata")


def _blender_convert(src: Path, out: Path, sext: str, target: str, tools: Tools) -> None:
    if not tools.blender:
        raise RuntimeError("Blender non trovato")
    tmpdir = Path(tempfile.mkdtemp(prefix="island_blender_"))
    script = tmpdir / "convert.py"
    script.write_text(BLENDER_SCRIPT, encoding="utf-8")
    try:
        _run([str(tools.blender), "--background", "--python", str(script),
              "--", str(src), str(out), sext, target], timeout=1800)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    _require(out)


def _convert_3d(src: Path, target: str, out: Path, tools: Tools) -> Path:
    sext = _ext(src)
    if target in ("3ds", "dae", "step", "stp") or sext in ("3ds", "dae", "step", "stp"):
        raise RuntimeError("conversione 3D non supportata")
    if sext in TRIMESH_EXTS and target in TRIMESH_EXTS:
        import trimesh
        mesh = trimesh.load(str(src))
        mesh.export(str(out))
        return _require(out)
    if sext in BLENDER_EXTS and target in BLENDER_EXTS:
        _blender_convert(src, out, sext, target, tools)
        return _require(out)

    tmpdir = Path(tempfile.mkdtemp(prefix="island_3d_"))
    tmp_obj = tmpdir / "mesh.obj"
    try:
        if sext in TRIMESH_EXTS and target in BLENDER_EXTS:
            import trimesh
            mesh = trimesh.load(str(src))
            mesh.export(str(tmp_obj))
            _blender_convert(tmp_obj, out, "obj", target, tools)
        elif sext in BLENDER_EXTS and target in TRIMESH_EXTS:
            _blender_convert(src, tmp_obj, sext, "obj", tools)
            import trimesh
            mesh = trimesh.load(str(tmp_obj))
            mesh.export(str(out))
        else:
            raise RuntimeError("conversione 3D non supportata")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return _require(out)


def _convert_archive(src: Path, target: str, out: Path, tools: Tools) -> Path:
    if not tools.sevenzip:
        raise RuntimeError("7-Zip non trovato")
    if target not in ("zip", "7z", "tar", "tgz", "rar"):
        raise RuntimeError("formato archivio non supportato")
    tmpdir = Path(tempfile.mkdtemp(prefix="island_arc_"))
    try:
        _run([str(tools.sevenzip), "x", "-y", f"-o{tmpdir}", str(src)])
        if target == "rar":
            if not tools.rar:
                raise RuntimeError("WinRAR non trovato")
            _run([str(tools.rar), "a", "-r", "-ep1", str(out), "*"], cwd=str(tmpdir))
        elif target == "tgz":
            tar = tmpdir.parent / f"{tmpdir.name}.tar"
            try:
                _run([str(tools.sevenzip), "a", "-ttar", str(tar), "*"], cwd=str(tmpdir))
                _run([str(tools.sevenzip), "a", "-tgzip", str(out), str(tar)])
            finally:
                tar.unlink(missing_ok=True)
        else:
            flag = {"zip": "-tzip", "7z": "-t7z", "tar": "-ttar"}[target]
            _run([str(tools.sevenzip), "a", flag, str(out), "*"], cwd=str(tmpdir))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return _require(out)


def convert_file(path: str | Path, target: str) -> Path:
    src = Path(path)
    if not src.exists():
        raise RuntimeError("file non trovato")
    tools = get_tools()
    ext = _ext(src)
    category = _category(ext)
    out = _output_path(src, target)
    if category == "image":
        return _convert_image(src, target, out)
    if category in ("video", "audio"):
        return _convert_media(src, target, out, tools)
    if category == "document":
        return _convert_document(src, target, out)
    if category == "3d":
        return _convert_3d(src, target, out, tools)
    if category == "archive":
        return _convert_archive(src, target, out, tools)
    raise RuntimeError("formato non supportato")


class ConversionManager(QObject):
    started = Signal(str, str, str)
    finished = Signal(str, str, str)
    failed = Signal(str, str, str, str)

    def __init__(self):
        super().__init__()
        self.tools = get_tools()
        self._jobs: dict[str, str] = {}
        self._lock = threading.Lock()

    def groups_for(self, path: str | Path) -> list[tuple[str, list[dict]]]:
        return _groups_for(path, self.tools)

    def can_convert(self, path: str | Path) -> bool:
        return bool(self.groups_for(path))

    def is_busy(self, path: str | Path) -> bool:
        src = os.path.abspath(str(path))
        with self._lock:
            return src in self._jobs

    def start(self, path: str | Path, target: str) -> bool:
        src = os.path.abspath(str(path))
        with self._lock:
            if src in self._jobs:
                return False
        groups = self.groups_for(src)
        available = any(
            item["ext"] == target and item["available"]
            for _title, items in groups for item in items
        )
        if not available:
            return False
        job = uuid.uuid4().hex
        with self._lock:
            self._jobs[src] = job
        self.started.emit(job, src, target)
        threading.Thread(target=self._run, args=(job, src, target), daemon=True).start()
        return True

    def _run(self, job: str, src: str, target: str) -> None:
        try:
            out = convert_file(src, target)
            self.finished.emit(job, src, str(out))
        except Exception as exc:
            self.failed.emit(job, src, target, str(exc)[:400])
        finally:
            with self._lock:
                self._jobs.pop(src, None)
