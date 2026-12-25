"""设计规格文件读取适配层。

文本格式（Markdown/MDX/RST/RFC/HTML）由标准库直接读取；PDF 和 DOCX 是
可选输入插件：只有检测到对应扩展名时才导入可选依赖，核心任务分解链路
不会因为缺少 PDF/Word 库而无法运行。
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree

MAX_INPUT_BYTES = 20 * 1024 * 1024


def _read_text_bytes(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    if len(data) > MAX_INPUT_BYTES:
        raise ValueError(
            f"输入文件 {len(data)} 字节，超过上限 {MAX_INPUT_BYTES} 字节；"
            "请拆分规格或先做格式精简。"
        )
    if not data.strip():
        raise ValueError("输入文件为空。")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    elif data.startswith(b"\xef\xbb\xbf"):
        encodings = ("utf-8-sig",)
    else:
        encodings = ("utf-8", "gb18030")
    for encoding in encodings:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError(
        "无法识别输入编码；当前支持 UTF-8（含 BOM）、UTF-16（带 BOM）和 GB18030。"
        "请先将文件转成 UTF-8。"
    )


def _read_docx(path: Path) -> str:
    """读取 DOCX 正文。

    优先使用 python-docx；未安装时用标准库解析 OOXML，至少保留段落文本，
    这不是排版还原，而是把规格正文送进结构化解析器。
    """
    try:
        from docx import Document  # type: ignore

        document = Document(str(path))
        parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        text = "\n".join(parts)
    except ImportError:
        text = _read_docx_xml(path)
    if not text.strip():
        raise ValueError("DOCX 中没有可读取的正文。")
    return text


def _read_docx_xml(path: Path) -> str:
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml")
    except (KeyError, OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"无法读取 DOCX：{exc}") from exc
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ValueError(f"DOCX 正文 XML 损坏：{exc}") from exc
    paragraphs: list[str] = []
    for paragraph in root.findall(".//w:p", namespace):
        text = "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace))
        if text.strip():
            paragraphs.append(text.strip())
    return "\n".join(paragraphs)


def _read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:
        raise ValueError(
            "PDF 输入需要安装可选依赖：pip install 'spec2plan[documents]'；"
            "或先把 PDF 转为 Markdown/文本。"
        ) from exc
    try:
        reader = PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception as exc:
                raise ValueError(
                    "PDF 已加密，无法读取正文；请先解密，或导出为文本/Markdown 后再输入。"
                ) from exc
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:  # pypdf exposes several parser-specific exceptions
        if isinstance(exc, ValueError):
            raise
        raise ValueError(f"无法读取 PDF：{exc}") from exc
    text_pages = sum(1 for page in pages if page.strip())
    total_pages = len(pages)
    text = "\n\n".join(page for page in pages if page.strip())
    if not text.strip():
        raise ValueError(
            f"PDF 共 {total_pages} 页，但没有可提取的文本；扫描件需要先做 OCR，"
            "不能把空白文本送进需求抽取。"
        )
    # 部分扫描页会静默丢掉需求；超过一半页面无文本时拒绝生成，而不是输出
    # 一份看起来完整、实际漏章的“工业计划”。
    if total_pages >= 3 and text_pages / total_pages < 0.5:
        raise ValueError(
            f"PDF 共 {total_pages} 页，仅 {text_pages} 页有可提取文本；"
            "其余页面可能是扫描图。请先做 OCR 或导出为文本/Markdown，"
            "避免静默漏掉规格章节。"
        )
    return text


def read_spec_file(path: Path | str) -> tuple[str, str]:
    """返回 ``(正文, 来源编码/格式)``。

    文本格式返回实际解码编码；PDF/DOCX 返回 ``pdf-text`` / ``docx``，
    以便文档控制字段区分“原始格式”和“实际编码”。
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _read_pdf(path), "pdf-text"
    if suffix == ".docx":
        return _read_docx(path), "docx"
    if suffix == ".doc":
        raise ValueError("不支持旧版 .doc；请转换为 .docx 或 PDF。")
    return _read_text_bytes(path)
