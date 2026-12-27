"""生成不含视频的独立轻量提交版：静态幻灯片 + 演讲者备注 PDF。

原始 PPTX、MP4 和 Git 历史保持不变。输出目录与 ZIP 位于仓库根目录的
``submission/`` 下，便于单独上传和核对体积。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable

import pymupdf as fitz
from pypdf import PdfReader, PdfWriter
from pptx import Presentation
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
import win32com.client


ROOT = Path(__file__).resolve().parents[2]
PRESENTATION = ROOT / "presentation"
SOURCE_PPTX = PRESENTATION / "正式展示" / "第三阶段展示_按周分工版.pptx"
SOURCE_NOTES = PRESENTATION / "正式展示" / "放映说明.md"
SOURCE_PREVIEW = PRESENTATION / "正式展示" / "第三阶段展示_逐页预览.png"
FONT_PATH = Path(r"C:\Windows\Fonts\msyh.ttc")
FONT_NAME = "MicrosoftYaHei"
PACKAGE_NAME = "拾光书店数据库设计-轻量提交版"
PDF_NAME = "第三阶段展示_轻量版.pdf"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
EXCLUDED_TOP_LEVEL = {".git", ".vs", ".venv", ".runner", "presentation", "submission"}
CACHE_PARTS = {"__pycache__", ".pytest_cache"}


ROOT_NOTICE = """# 轻量提交版说明

本目录是拾光书店数据库课程设计的独立轻量提交版本。它保留应用源码、SQL、
测试、报告、ER 图、课程材料和数据库验收证据；为控制体积，不包含 `.git`
历史、视频录屏和嵌入视频的完整 PPTX。

## 展示材料

展示内容集中在 `presentation/正式展示/第三阶段展示_轻量版.pdf`：

- 前 40 页是原 PPT 的静态页面，视频所在页保留其海报或静态画面；
- 随后 40 页对应每页的演讲者备注，完整保留讲稿、观察要点和使用提示；
- 最后附轻量版说明和原放映说明；PDF 中不嵌入音视频。

完整母版中的十段原始录屏和可播放 PPT 保留在原项目存档中，没有复制进本包。
轻量 PDF 适合评阅页面、截图、讲稿和操作口径，不能在页面内播放完整录屏。

## 复现入口

程序、数据库对象及两条数据流程的复现命令见根目录 `README.md`，各层环境、
目录和验收证据仍分别保留在 `app/README.md`、`db/` 与 `docs/`。
"""


LIGHT_PRESENTATION_README = """# 第三阶段展示材料（轻量提交版）

当前使用：[第三阶段展示_轻量版.pdf](正式展示/第三阶段展示_轻量版.pdf)。

该 PDF 由正式版 40 页幻灯片和 40 页演讲者备注合并，另附放映说明。其视频页
只保留静态海报或截图，不嵌入视频；本提交版不包含 MP4、完整 PPTX、历史源稿
及依赖这些媒体的制作脚本。完整母版保存在原项目存档中。
"""


def ensure_clean_target(output_root: Path, target: Path, zip_path: Path) -> None:
    if target.exists() or zip_path.exists():
        raise RuntimeError(f"轻量提交输出已存在，拒绝覆盖：{target} 或 {zip_path}")
    output_root.mkdir(parents=True, exist_ok=True)


def export_slides_pdf(source: Path, destination: Path) -> int:
    """由 PowerPoint 将全部 40 页导出为静态 PDF。"""
    app = win32com.client.gencache.EnsureDispatch("PowerPoint.Application")
    had_presentations = app.Presentations.Count > 0
    document = None
    try:
        document = app.Presentations.Open(str(source.resolve()), True, False, False)
        # 类型=PDF，屏幕意图，输出幻灯片，并显式包含隐藏的实录/附录页。
        document.ExportAsFixedFormat(
            Path=str(destination.resolve()),
            FixedFormatType=2,
            Intent=2,
            FrameSlides=False,
            HandoutOrder=1,
            OutputType=1,
            PrintHiddenSlides=True,
            # COM 的类型库把 PrintRange 标为对象，不能使用生成代码中的数值 0 默认值。
            PrintRange=None,
        )
    finally:
        if document is not None:
            document.Close()
        if not had_presentations and app.Presentations.Count == 0:
            app.Quit()
    reader = PdfReader(str(destination))
    if len(reader.pages) != 40:
        raise RuntimeError(f"PowerPoint 应导出 40 页，实际为 {len(reader.pages)} 页")
    return len(reader.pages)


def register_font() -> None:
    if not FONT_PATH.exists():
        raise RuntimeError(f"缺少中文字体：{FONT_PATH}")
    if FONT_NAME not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH), subfontIndex=0))


def wrap_text(text: str, font_size: float, width: float) -> list[str]:
    """按实际字宽折行；中文字符和拉丁字符均可处理。"""
    lines: list[str] = []
    for raw in text.replace("\r", "").split("\n"):
        raw = raw.rstrip()
        if not raw:
            lines.append("")
            continue
        current = ""
        for character in raw:
            candidate = current + character
            if current and pdfmetrics.stringWidth(candidate, FONT_NAME, font_size) > width:
                lines.append(current)
                current = character
            else:
                current = candidate
        if current:
            lines.append(current)
    return lines


def paginate_lines(lines: list[str], height: float, leading: float) -> list[list[str]]:
    capacity = max(1, int(height // leading))
    pages: list[list[str]] = []
    current: list[str] = []
    used = 0
    for line in lines:
        step = leading if line else leading * 0.55
        if used + step > height and current:
            pages.append(current)
            current = []
            used = 0
        current.append(line)
        used += step
    if current or not pages:
        pages.append(current)
    return pages


def render_text_page(
    pdf: canvas.Canvas,
    heading: str,
    continuation: str,
    lines: Iterable[str],
    font_size: float,
    leading: float,
    footer: str,
) -> None:
    width, height = 960, 540
    pdf.setFillColorRGB(0.078, 0.157, 0.247)
    pdf.rect(0, height - 52, width, 52, stroke=0, fill=1)
    pdf.setFillColorRGB(0.0, 0.498, 0.502)
    pdf.rect(0, 0, 8, height, stroke=0, fill=1)
    pdf.setFillColorRGB(1, 1, 1)
    pdf.setFont(FONT_NAME, 15)
    pdf.drawString(28, height - 33, heading)
    if continuation:
        pdf.setFont(FONT_NAME, 10)
        pdf.drawRightString(width - 28, height - 32, continuation)
    pdf.setFillColorRGB(0.12, 0.18, 0.25)
    pdf.setFont(FONT_NAME, font_size)
    y = height - 78
    for line in lines:
        if line:
            pdf.drawString(28, y, line)
            y -= leading
        else:
            y -= leading * 0.55
    pdf.setFillColorRGB(0.38, 0.44, 0.52)
    pdf.setFont(FONT_NAME, 8.5)
    pdf.drawString(28, 18, footer)
    pdf.drawRightString(width - 28, 18, "拾光书店数据库课程设计 · 轻量提交版")
    pdf.showPage()


def build_notes_pdf(
    source: Path, explanation: str, destination: Path
) -> dict[str, int | list[int]]:
    register_font()
    deck = Presentation(source)
    notes = [(slide.notes_slide.notes_text_frame.text or "").strip() for slide in deck.slides]
    if len(notes) != 40:
        raise RuntimeError(f"源演示文稿应为 40 页，实际为 {len(notes)} 页")

    pdf = canvas.Canvas(str(destination), pagesize=(960, 540), pageCompression=1)
    pdf.setTitle("拾光书店第三阶段展示轻量版讲稿与说明")
    pdf.setAuthor("林泽群、黄智亮、梁宇聪")
    pdf.setSubject("40 页静态幻灯片、逐页备注及放映说明；不嵌入视频")
    body_width, body_height = 900, 420
    note_font_size, note_leading = 10.5, 14.5
    note_pages = 0
    wrapped_counts: list[int] = []
    for index, note in enumerate(notes, 1):
        if not note:
            raise RuntimeError(f"幻灯片 {index} 缺少演讲者备注")
        lines = wrap_text(note, note_font_size, body_width)
        wrapped_counts.append(sum(bool(line) for line in lines))
        chunks = paginate_lines(lines, body_height, note_leading)
        for part, chunk in enumerate(chunks, 1):
            suffix = "" if len(chunks) == 1 else f"（{part}/{len(chunks)}）"
            render_text_page(
                pdf,
                f"讲稿与说明 · 幻灯片 {index:02d}/40{suffix}",
                "演讲者备注",
                chunk,
                note_font_size,
                note_leading,
                "备注完整保留；原视频录屏未包含在轻量 PDF 或提交包中。",
            )
            note_pages += 1

    intro = (
        "本 PDF 由正式版 40 页幻灯片与逐页演讲者备注合并而成。\n\n"
        "前 40 页为静态幻灯片；原视频页面保留海报或截图，PDF 不嵌入音视频。\n"
        "随后各页是原 PPT 的演讲者备注，包含讲稿、证据范围和讲解提示。\n"
        "末尾保留原放映说明及本轻量版的边界说明。\n\n"
        "完整 MP4、可播放 PPTX 和历史源稿保留在原项目母版中，不在本轻量提交包内。"
    )
    intro_chunks = paginate_lines(wrap_text(intro, 11.5, body_width), body_height, 16)
    explanation_pages = 0
    for part, chunk in enumerate(intro_chunks, 1):
        render_text_page(
            pdf,
            "轻量提交版说明",
            f"{part}/{len(intro_chunks)}",
            chunk,
            11.5,
            16,
            "静态幻灯片与演讲者备注；不含音视频媒体。",
        )
        explanation_pages += 1

    explanation = explanation.strip()
    explanation_lines = wrap_text(explanation, 10.2, body_width)
    explanation_chunks = paginate_lines(explanation_lines, body_height, 14)
    for part, chunk in enumerate(explanation_chunks, 1):
        render_text_page(
            pdf,
            "原放映说明（轻量 PDF 转录）",
            f"{part}/{len(explanation_chunks)}",
            chunk,
            10.2,
            14,
            "原文来自 presentation/正式展示/放映说明.md；视频未随本 PDF 嵌入。",
        )
        explanation_pages += 1
    pdf.save()
    return {
        "slide_count": len(notes),
        "note_characters": sum(map(len, notes)),
        "note_pages": note_pages,
        "explanation_pages": explanation_pages,
        "max_note_lines": max(wrapped_counts),
        "note_line_counts": wrapped_counts,
    }


def merge_pdf(slides: Path, notes: Path, destination: Path) -> list[int]:
    slide_reader = PdfReader(str(slides))
    note_reader = PdfReader(str(notes))
    writer = PdfWriter()
    for page in slide_reader.pages:
        writer.add_page(page)
    for page in note_reader.pages:
        writer.add_page(page)
    writer.add_metadata(
        {
            "/Title": "拾光书店第三阶段展示轻量版（静态页、讲稿与说明）",
            "/Author": "林泽群、黄智亮、梁宇聪",
            "/Subject": "40 页静态幻灯片与完整演讲者备注；不嵌入音视频",
            "/Creator": "PowerPoint + ReportLab + pypdf",
        }
    )
    with destination.open("wb") as stream:
        writer.write(stream)
    return [len(slide_reader.pages), len(note_reader.pages)]


def verify_merged_pdf(path: Path, slide_count: int, note_chars: int) -> dict[str, object]:
    reader = PdfReader(str(path))
    forbidden_annotations: list[str] = []
    forbidden_resources: list[str] = []
    for page in reader.pages:
        for reference in page.get("/Annots", []):
            annotation = reference.get_object()
            subtype = str(annotation.get("/Subtype", ""))
            if subtype in {"/Movie", "/RichMedia", "/Sound"}:
                forbidden_annotations.append(subtype)
        resources = page.get("/Resources", {})
        for key in ("/Movie", "/RichMedia", "/Sound"):
            if key in resources:
                forbidden_resources.append(key)
    attachments = list(reader.attachments or {})
    if forbidden_annotations or forbidden_resources or attachments:
        raise RuntimeError(
            "PDF 仍含媒体资源："
            f"annotations={forbidden_annotations}, resources={forbidden_resources}, "
            f"attachments={attachments}"
        )

    document = fitz.open(path)
    if len(document) <= slide_count:
        raise RuntimeError("合并 PDF 缺少备注页")
    blank_pages: list[int] = []
    for page_number in range(slide_count):
        page = document[page_number]
        pixmap = page.get_pixmap(matrix=fitz.Matrix(0.12, 0.12), colorspace=fitz.csRGB, alpha=False)
        samples = pixmap.samples
        # 静帧至少应包含背景与前景差异，不能是单色空白页。
        if len(set(samples[::97])) < 8:
            blank_pages.append(page_number + 1)
    if blank_pages:
        raise RuntimeError(f"静态幻灯片疑似空白页：{blank_pages}")
    text = "\n".join(document[index].get_text() for index in range(slide_count, len(document)))
    if "演讲者备注" not in text or "轻量提交版说明" not in text:
        raise RuntimeError("PDF 备注或说明页缺少可检索文字")
    if note_chars < 9000:
        raise RuntimeError(f"备注文字源数据异常，仅 {note_chars} 个字符")
    result = {
        "pages": len(document),
        "slide_pages": slide_count,
        "notes_and_instructions_pages": len(document) - slide_count,
        "blank_slide_pages": blank_pages,
        "embedded_attachments": attachments,
        "forbidden_media_annotations": forbidden_annotations,
        "forbidden_media_resources": forbidden_resources,
    }
    document.close()
    return result


def ignore_copy(directory: str, names: list[str]) -> set[str]:
    ignored = {name for name in names if name in CACHE_PARTS or name.endswith(".pyc")}
    if Path(directory).name == "presentation" and "制作工具" in names:
        ignored.add("制作工具")
    return ignored


def copy_source_tree(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for source in ROOT.iterdir():
        if source.name in EXCLUDED_TOP_LEVEL:
            continue
        destination = target / source.name
        if source.is_dir():
            shutil.copytree(source, destination, ignore=ignore_copy)
        else:
            shutil.copy2(source, destination)


def prepare_lightweight_presentation(package: Path, pdf: Path, explanation: str) -> None:
    presentation = package / "presentation"
    formal = presentation / "正式展示"
    formal.mkdir(parents=True)
    shutil.copy2(pdf, formal / PDF_NAME)
    shutil.copy2(SOURCE_PREVIEW, formal / SOURCE_PREVIEW.name)
    (formal / "放映说明.md").write_text(
        "# 按周分工版放映说明（轻量 PDF）\n\n"
        "完整视频未随轻量提交版保存。请使用同目录的 `"
        + PDF_NAME
        + "`：前 40 页为静态幻灯片，后续页面为逐页讲稿、轻量版说明和下列原放映说明。\n\n"
        "---\n\n"
        + explanation.strip()
        + "\n",
        encoding="utf8",
        newline="\n",
    )
    (presentation / "README.md").write_text(
        LIGHT_PRESENTATION_README, encoding="utf8", newline="\n"
    )
    shutil.copytree(PRESENTATION / "参考资料", presentation / "参考资料")


def build_zip(package: Path, zip_path: Path) -> dict[str, int]:
    files = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(package.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package.parent))
                files += 1
    with zipfile.ZipFile(zip_path) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"提交 ZIP 完整性失败：{bad}")
        files = len([name for name in archive.namelist() if not name.endswith("/")])
    return {"zip_files": files}


def package_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def validate_no_video_assets(package: Path) -> dict[str, object]:
    forbidden = [
        item
        for item in package.rglob("*")
        if item.is_file() and item.suffix.lower() in {".mp4", ".mov", ".avi", ".mkv", ".pptx"}
    ]
    if forbidden:
        raise RuntimeError(f"轻量提交版包含禁止的媒体或 PPTX：{forbidden}")
    if any("制作工具" in item.parts for item in package.rglob("*")):
        raise RuntimeError("轻量提交版不应复制依赖原始视频的制作工具")
    return {"forbidden_media_files": []}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=ROOT / "submission")
    args = parser.parse_args()
    output_root = args.output_root.resolve()
    package = output_root / PACKAGE_NAME
    zip_path = output_root / f"{PACKAGE_NAME}.zip"
    report_path = output_root / "轻量提交版检查结果.json"
    ensure_clean_target(output_root, package, zip_path)
    if report_path.exists():
        raise RuntimeError(f"检查结果文件已存在，拒绝覆盖：{report_path}")

    explanation = SOURCE_NOTES.read_text(encoding="utf8")
    with tempfile.TemporaryDirectory(prefix="week-lightweight-pdf-") as directory:
        work = Path(directory)
        slides_pdf = work / "slides.pdf"
        notes_pdf = work / "notes.pdf"
        merged_pdf = work / PDF_NAME
        slide_count = export_slides_pdf(SOURCE_PPTX, slides_pdf)
        notes_meta = build_notes_pdf(SOURCE_PPTX, explanation, notes_pdf)
        merged_counts = merge_pdf(slides_pdf, notes_pdf, merged_pdf)
        merged_slides = merged_counts[0]
        if merged_slides != slide_count:
            raise RuntimeError("合并前后幻灯片页数不一致")
        pdf_checks = verify_merged_pdf(
            merged_pdf, slide_count, int(notes_meta["note_characters"])
        )

        copy_source_tree(package)
        prepare_lightweight_presentation(package, merged_pdf, explanation)
        (package / "轻量提交版说明.md").write_text(ROOT_NOTICE, encoding="utf8", newline="\n")
        no_media = validate_no_video_assets(package)
        zip_meta = build_zip(package, zip_path)

    directory_bytes = package_size(package)
    zip_bytes = zip_path.stat().st_size
    if directory_bytes >= MAX_UPLOAD_BYTES or zip_bytes >= MAX_UPLOAD_BYTES:
        raise RuntimeError(
            f"输出超过 100 MiB：目录 {directory_bytes} bytes，ZIP {zip_bytes} bytes"
        )
    report = {
        "status": "PASS",
        "package": str(package.relative_to(ROOT)),
        "zip": str(zip_path.relative_to(ROOT)),
        "directory_bytes": directory_bytes,
        "directory_mib": round(directory_bytes / 1024 / 1024, 2),
        "zip_bytes": zip_bytes,
        "zip_mib": round(zip_bytes / 1024 / 1024, 2),
        "pdf_bytes": (package / "presentation" / "正式展示" / PDF_NAME).stat().st_size,
        "notes": notes_meta,
        "pdf_checks": pdf_checks,
        "media_checks": no_media,
        "archive_checks": zip_meta,
        "original_presentation_assets_modified": False,
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf8",
        newline="\n",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
