"""教师上传资料处理：从 PDF / PPTX / DOCX / TXT / MD 中提取可检索正文（旧版 .ppt 不支持，会提示另存为 .pptx）。"""
import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ALLOWED_EXT = {"pdf", "ppt", "pptx", "docx", "txt", "md"}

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


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception:
                raise DocumentProcessError("PDF 已加密，无法提取正文，请上传未加密的文件")
        parts = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:
                continue
        text = "\n\n".join(p for p in parts if p.strip())
        if text.strip():
            return text
    except DocumentProcessError:
        raise
    except Exception:
        text = ""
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


def extract_file_text(ext: str, data: bytes) -> str:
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
        return _pdf_text(data)
    if ext == "pptx":
        return _pptx_text(data)
    if ext == "ppt":
        raise DocumentProcessError("暂不支持旧版 .ppt 格式，请在 PowerPoint 中另存为 .pptx 后重新上传")
    if ext == "docx":
        return _docx_text(data)
    raise DocumentProcessError("仅支持 pdf、ppt、pptx、docx、txt、md 格式")


def process_file(ext: str, data: bytes, provided_content: str = "") -> tuple[str, str]:
    """返回 (清洗后的正文, 处理失败原因)。失败原因非空时正文可能只有教师手填内容。"""
    provided = clean_text(provided_content or "")
    if not data:
        return provided, ""
    try:
        extracted = clean_text(extract_file_text(ext, data))
    except DocumentProcessError as exc:
        return provided, str(exc)
    if extracted and provided and provided not in extracted:
        return f"{provided}\n\n{extracted}", ""
    return extracted or provided, ""
