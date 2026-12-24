"""教师上传资料处理：从 PDF / PPTX / DOCX / TXT / MD 中提取可检索正文（旧版 .ppt 不支持，会提示另存为 .pptx）。"""
import io
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ALLOWED_EXT = {"pdf", "ppt", "pptx", "docx", "txt", "md"}
PDF_MAX_PAGES = 40
PDF_MAX_SECONDS = 8.0
# 审批与处理阶段（后台）可读取更多页，便于整本教材/课本进入知识库
PDF_FULL_MAX_PAGES = 200
PDF_FULL_MAX_SECONDS = 30.0
# 扫描版 PDF 的 OCR 兜底：只识别前若干页，避免大文件处理时间过长
PDF_OCR_MAX_PAGES = 24
PDF_OCR_MAX_SECONDS = 40.0
PDF_TEXT_MIN_CHARS = 80
_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class DocumentProcessError(Exception):
    """文件无法提取为可读正文时抛出，消息可直接展示给教师。"""


def clean_text(text: str) -> str:
    text = (text or "").replace("\x00", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    # 去掉 PDF 页脚常见的“第 3 页”“3 / 12”行
    text = re.sub(r"(?m)^\s*(第\s*\d+\s*页|\d+\s*/\s*\d+)\s*$", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _ocr_pdf(data: bytes) -> str:
    """扫描版 PDF 兜底：用 PyMuPDF 渲染页面，再用 RapidOCR 识别中英文文本。"""
    global _OCR_ENGINE
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        import numpy as np
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        return ""
    try:
        with _OCR_LOCK:
            if _OCR_ENGINE is None:
                _OCR_ENGINE = RapidOCR()
            engine = _OCR_ENGINE
            doc = fitz.open(stream=data, filetype="pdf")
            try:
                parts = []
                started = time.monotonic()
                for idx, page in enumerate(doc):
                    if idx >= PDF_OCR_MAX_PAGES or time.monotonic() - started > PDF_OCR_MAX_SECONDS:
                        break
                    try:
                        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                        if pix.n == 3:
                            img = img[:, :, ::-1].copy()  # RGB -> BGR，RapidOCR 按 OpenCV 图像处理
                        result, _ = engine(img)
                    except Exception:
                        continue
                    if not result:
                        continue
                    rows = []
                    for item in result:
                        try:
                            box, text, score = item
                            rows.append((min(p[1] for p in box), min(p[0] for p in box), str(text)))
                        except Exception:
                            continue
                    rows.sort(key=lambda x: (round(x[0] / 12), x[1]))
                    page_text = "\n".join(t for _, _, t in rows if t.strip()).strip()
                    if page_text:
                        parts.append(page_text)
                return "\n\n".join(parts)
            finally:
                doc.close()
    except Exception:
        return ""


def _looks_like_garbled(text: str) -> bool:
    """粗略判断 PDF 文字层是否为乱码（正常中文/英文/数字占比过低或异常符号过多）。"""
    chars = [c for c in (text or "") if not c.isspace()]
    if len(chars) < 20:
        return False
    punctuation = set("，。；：、？！（）()《》“”‘’—…·,.;:!?\"'[]{}<>%+-=*/\\|_#@&$^~`")
    good = sum(1 for c in chars if ("\u4e00" <= c <= "\u9fff") or c.isalnum())
    bad = sum(1 for c in chars if not (("\u4e00" <= c <= "\u9fff") or c.isalnum() or c in punctuation))
    return (good / len(chars)) < 0.55 or (bad / len(chars)) > 0.16


def _pdf_text_layer(data: bytes, max_pages: int, max_seconds: float) -> str:
    """先用 PyMuPDF 读取文字层（对中文排版更稳定、速度快），不可用时回退 pypdf。"""
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        try:
            if getattr(doc, "needs_pass", False):
                if not doc.authenticate(""):
                    raise DocumentProcessError("PDF 已加密，无法提取正文，请上传未加密的文件")
            parts = []
            started = time.monotonic()
            for idx, page in enumerate(doc):
                if idx >= max_pages or time.monotonic() - started > max_seconds:
                    break
                try:
                    text = page.get_text("text") or ""
                except Exception:
                    continue
                if text.strip():
                    parts.append(text)
            return "\n\n".join(parts)
        finally:
            doc.close()
    except DocumentProcessError:
        raise
    except Exception:
        pass
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception:
                raise DocumentProcessError("PDF 已加密，无法提取正文，请上传未加密的文件")
        parts = []
        started = time.monotonic()
        for idx, page in enumerate(reader.pages):
            if idx >= max_pages or time.monotonic() - started > max_seconds:
                break
            try:
                text = page.extract_text() or ""
            except Exception:
                continue
            if text.strip():
                parts.append(text)
        return "\n\n".join(parts)
    except DocumentProcessError:
        raise
    except Exception:
        return ""


def _pdf_text(data: bytes, allow_ocr: bool = True) -> str:
    max_pages = PDF_FULL_MAX_PAGES if allow_ocr else PDF_MAX_PAGES
    max_seconds = PDF_FULL_MAX_SECONDS if allow_ocr else PDF_MAX_SECONDS
    text = _pdf_text_layer(data, max_pages, max_seconds)
    meaningful_len = len(re.sub(r"\s+", "", text))
    garbled = _looks_like_garbled(text)
    # 无文字层（扫描版）或文字层明显乱码时，尝试 OCR
    if allow_ocr and (meaningful_len < PDF_TEXT_MIN_CHARS or garbled):
        ocr_text = _ocr_pdf(data)
        ocr_len = len(re.sub(r"\s+", "", ocr_text))
        if ocr_len >= PDF_TEXT_MIN_CHARS and (
            meaningful_len < PDF_TEXT_MIN_CHARS or (garbled and not _looks_like_garbled(ocr_text))
        ):
            return ocr_text
    if meaningful_len >= PDF_TEXT_MIN_CHARS:
        return text
    if text.strip():
        return text
    # 兜底：如果本机有 pdftotext，再尝试一次
    exe = shutil.which("pdftotext")
    if exe:
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as fh:
                fh.write(data)
                tmp = fh.name
            proc = subprocess.run([exe, "-layout", "-enc", "UTF-8", tmp, "-"],
                                  capture_output=True, timeout=30)
            return proc.stdout.decode("utf-8", "ignore")
        except Exception:
            return ""
        finally:
            if tmp:
                try:
                    Path(tmp).unlink()
                except OSError:
                    pass
    return text


def _pptx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            slides = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
            slides.sort(key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)))
            parts = []
            for name in slides:
                root = ET.fromstring(z.read(name))
                paras = []
                for para in root.iter(_A + "p"):
                    txt = "".join(t.text or "" for t in para.iter(_A + "t")).strip()
                    if txt:
                        paras.append(txt)
                if paras:
                    parts.append("\n".join(paras))
            return "\n\n".join(parts)
    except zipfile.BadZipFile:
        raise DocumentProcessError("PPTX 文件损坏或不是有效的幻灯片文件")
    except Exception:
        raise DocumentProcessError("PPTX 解析失败，请检查文件是否完整")


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml")
        root = ET.fromstring(xml)
        lines = []
        for para in root.iter(_W + "p"):
            txt = "".join(t.text or "" for t in para.iter(_W + "t")).strip()
            if txt:
                lines.append(txt)
        return "\n".join(lines)
    except zipfile.BadZipFile:
        raise DocumentProcessError("DOCX 文件损坏或不是有效的 Word 文档")
    except Exception:
        raise DocumentProcessError("DOCX 解析失败，请检查文件是否完整")


def extract_file_text(ext: str, data: bytes, allow_ocr: bool = True) -> str:
    ext = (ext or "").lower()
    if not data:
        return ""
    if ext in {"txt", "md"}:
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="ignore")
    if ext == "pdf":
        return _pdf_text(data, allow_ocr=allow_ocr)
    if ext == "pptx":
        return _pptx_text(data)
    if ext == "ppt":
        raise DocumentProcessError("暂不支持旧版 .ppt 格式，请在 PowerPoint 中另存为 .pptx 后重新上传")
    if ext == "docx":
        return _docx_text(data)
    raise DocumentProcessError("仅支持 pdf、ppt、pptx、docx、txt、md 格式")


def process_file(ext: str, data: bytes, provided_content: str = "", allow_ocr: bool = False) -> tuple[str, str]:
    """返回 (清洗后的正文, 处理失败原因)。失败原因非空时正文可能只有教师手填内容。"""
    provided = clean_text(provided_content or "")
    if not data:
        return provided, ""
    try:
        extracted = clean_text(extract_file_text(ext, data, allow_ocr=allow_ocr))
    except DocumentProcessError as exc:
        return provided, str(exc)
    if extracted and provided and provided not in extracted:
        return f"{provided}\n\n{extracted}", ""
    return extracted or provided, ""
