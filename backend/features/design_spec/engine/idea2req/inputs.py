"""Bounded, immutable inputs. Client paths are labels, never filesystem destinations."""
import hashlib
import io
import json
import re
import stat
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import ZipFile

from .profile_router import RISKS
from .schemas import InputReference, utc_now

MB = 1024 * 1024
MAX_FILES = 5000
MAX_TEXT = 400_000
PART_CHARS = 4000
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:sk-[\w-]{16,}|gh[pousr]_[\w-]{16,}|AKIA[A-Z0-9]{16})"
    r"|(?:password|passwd|api[_-]?key|secret|access[_-]?token|authorization|密码|密钥)['\"]?\s*[:=]\s*\S+"
    r"|://[^/\s]+:[^/\s]+@|Bearer\s+[\w.-]{10,}", re.I,
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class InputError(ValueError):
    """A safe, user-facing diagnostic without parser internals."""


def safe_name(name):
    if (not name or len(name) > 500 or re.search(r'[\\:*?"<>|\x00-\x1f]', name)
            or any(not part or part in (".", "..") or part.endswith((" ", "."))
                   for part in name.split("/"))):
        raise InputError("文件路径不安全，请使用普通相对路径")
    return name


def archive_entries(archive):
    infos = archive.infolist()
    if len(infos) > MAX_FILES:
        raise InputError("压缩包条目超过 5000 个")
    total, seen = 0, set()
    for item in infos:
        if item.orig_filename != item.filename:
            raise InputError("压缩包路径不安全")
        name = safe_name(item.filename.removesuffix("/"))
        mode = stat.S_IFMT(item.external_attr >> 16)
        if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or item.external_attr & 0x400:
            raise InputError("压缩包不允许链接或特殊文件")
        if item.flag_bits & 1:
            raise InputError("不支持加密文件，请先解密")
        if name.casefold() in seen:
            raise InputError("压缩包中存在重复路径")
        seen.add(name.casefold())
        total += item.file_size
        if total > 64 * MB or item.file_size > max(MB, 150 * item.compress_size):
            raise InputError("压缩包解压后过大或压缩比异常")
    return [i for i in infos if not i.is_dir()]


def save_input(root, name, source, size, sha256, rows, **metadata):
    header: dict[str, Any] = dict(
        name=name, source=source, size=size, sha256=sha256, parsed_at=utc_now().isoformat(),
        count=len(rows), **metadata,
    )
    content = json.dumps({"header": header, "rows": rows}, ensure_ascii=False).encode()
    key = digest(content)
    directory = root / "inputs"
    if directory.is_symlink() or directory.resolve() != root.resolve() / "inputs":
        raise InputError("输入存储目录不安全")
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / (uuid4().hex + ".tmp")
    with temporary.open("xb") as file:
        file.write(content)
    temporary.replace(directory / (key + ".json"))
    return InputReference(**header, input_id=key)


def load_input(root, key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        raise InputError("输入编号无效")
    path = root / "inputs" / (key + ".json")
    try:
        if path.is_symlink() or path.resolve() != root.resolve() / "inputs" / path.name:
            raise InputError("输入路径不安全")
        content = path.read_bytes()
    except OSError:
        raise InputError("导入资料不存在，请重新选择文件") from None
    if digest(content) != key:
        raise InputError("导入资料指纹不符，请重新导入")
    item = json.loads(content)
    return InputReference(**item["header"], input_id=key), item["rows"]


def paragraphs(data, suffix):
    if suffix in (".txt", ".md", ".markdown", ".csv", ".tsv", ".json"):
        text = data.decode("utf-8-sig")
        if "\x00" in text:
            raise InputError("文档不是有效的 UTF-8 文本")
        heading = "正文"
        for n, line in enumerate(text.splitlines(), 1):
            if suffix != ".txt" and line.startswith("#"):
                heading = line.lstrip("# ").strip()[:80] or "正文"
            yield heading, f"第 {n} 行", line
    elif suffix == ".docx":
        from defusedxml.ElementTree import fromstring
        if data.startswith(b"\xd0\xcf\x11\xe0"):
            raise InputError("DOCX 已加密或为旧版格式，请另存为未加密 DOCX")
        with ZipFile(io.BytesIO(data)) as archive:
            archive_entries(archive)
            if archive.getinfo("word/document.xml").file_size > 8 * MB:
                raise InputError("DOCX 正文过大")
            xml = fromstring(archive.read("word/document.xml"), forbid_dtd=True)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        heading = "正文"
        for n, para in enumerate(xml.iter(ns + "p"), 1):
            line = "".join(t.text or "" for t in para.iter(ns + "t"))
            style = para.find(".//" + ns + "pStyle")
            if style is not None and style.get(ns + "val", "").lower().startswith(("heading", "标题")):
                heading = line[:80] or "正文"
            yield heading, f"第 {n} 段", line
    elif suffix == ".pdf":
        from pypdf import PdfReader
        pdf = PdfReader(io.BytesIO(data), strict=True)
        if pdf.is_encrypted:
            raise InputError("PDF 已加密，请先解密")
        if len(pdf.pages) > 300:
            raise InputError("PDF 超过 300 页")
        for n, page in enumerate(pdf.pages, 1):
            yield f"第 {n} 页", "", page.extract_text()
    else:
        raise InputError("请选择 MD、TXT、CSV、TSV、JSON、DOCX 或 PDF 文档")


def import_document(root, name, data):
    safe_name(name)
    if "/" in name or SECRET.search(name):
        raise InputError("请使用不含敏感信息的文档名称")
    if len(data) > 4 * MB:
        raise InputError("单份文档不能超过 4 MiB")
    if not data:
        raise InputError("文档为空")
    rows, chars, heading = [], 0, None
    try:
        for section, pos, text in paragraphs(data, Path(name).suffix.lower()):
            text = text.strip()
            if not text:
                continue
            if SECRET.search(text):
                raise InputError("文档可能含有凭据，请脱敏后导入")
            chars += len(text)
            if chars > MAX_TEXT:
                raise InputError("文档正文超过 40 万字，请分拆")
            for start in range(0, len(text), PART_CHARS):
                part = text[start:start + PART_CHARS]
                if section == heading and len(rows[-1]["text"]) + len(part) < PART_CHARS:
                    rows[-1]["text"] += "\n" + part
                else:
                    rows.append({"location": f"{section} {pos}".strip(), "text": part})
                heading = section
    except UnicodeDecodeError:
        raise InputError("文档编码无效，请使用 UTF-8") from None
    except InputError:
        raise
    except Exception:
        raise ValueError("文档损坏或格式无法解析") from None
    if not rows:
        raise InputError("文档为空或没有可提取的文字，扫描件请先识别文字")
    risks = [label for label, pattern in RISKS.items() if any(re.search(pattern, r["text"], re.I) for r in rows)]
    return save_input(root, name, "document", len(data), digest(data), rows, characters=chars, risks=risks)
