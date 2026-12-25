"""设计规格解析器。

只做“结构化”，不做语义猜测：
- 支持 YAML frontmatter 与 Markdown 元数据表；
- 去掉 Markdown/HTML 模板注释，但保留原始行号；
- 按 Markdown 标题建立章节树，保留标题路径；
- 抽取 bullet（含行号）、代码块（含前置上下文）、RFC2119 语句。

“哪些内容算任务”由上层 ``analysis.py`` 决定，解析器只负责把文档变得可追溯。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BULLET = re.compile(r"^(?P<indent>\s*)(?:[-*+]|\d+[.)])\s+(?P<text>.+?)\s*$")
_CODE_FENCE = re.compile(r"^```(?P<lang>[A-Za-z0-9_+-]*)\s*$")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_RFC_KEYWORDS = re.compile(r"\b(shall|must|should|may|required|not\s+allowed)\b|应当|必须|不得", re.IGNORECASE)
_TABLE_ROW = re.compile(r"^\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*$")
_REQ_ID = re.compile(
    r"^(?:\[?(?P<id>(?:[A-Z][A-Z0-9]*(?:\s+[A-Z][A-Z0-9]*)*[-_]\s*\d+)|"
    r"(?:[A-Z]-\d+)|(?:R\d+)|(?:\d+(?:\.\d+)+))\]?)"
    r"\s*[:.)\-–—]?\s+",
    re.IGNORECASE,
)


def normalize_requirement_id(value: str) -> str:
    """把 PDF/表格抽取出的需求 ID 规范成稳定、可检索的形式。

    真实 SRS 常出现 ``BPV6-001``、``UDPC L-001``、``HDTN BPSP-001``
    以及 ``BPV6- 005`` 这类被 PDF 拆开的形式。统一为去掉空白、
    用连字符分段的大写 ID，但保留原始语义和前缀。
    """
    value = value.strip()
    value = re.sub(r"\s*[-_]\s*", "-", value)
    value = re.sub(r"\s+", "-", value)
    return value.upper()


@dataclass
class Bullet:
    text: str
    line: int
    indent: int = 0
    checked: bool = False


@dataclass
class CodeBlock:
    lang: str
    content: str
    line: int
    context: str = ""
    context_line: int = 0


@dataclass
class Section:
    number: str
    level: int
    title: str
    path: list[str]
    line: int
    uid: str = ""
    text: str = ""
    bullets: list[str] = field(default_factory=list)
    bullet_items: list[Bullet] = field(default_factory=list)
    code_blocks: list[CodeBlock] = field(default_factory=list)

    @property
    def key(self) -> str:
        return " / ".join(self.path)

    def has(self, *words: str) -> bool:
        haystack = (self.title + " " + self.text).lower()
        return all(word.lower() in haystack for word in words)


@dataclass
class SpecDocument:
    title: str
    raw: str
    sections: list[Section]
    line_count: int
    metadata: dict[str, str] = field(default_factory=dict)
    source_format: str = "markdown"

    def find(self, title_part: str) -> Section | None:
        """按标题包含关系查找第一个章节。"""
        needle = title_part.lower().strip()
        for section in self.sections:
            if needle in section.title.lower():
                return section
        return None

    def find_all(self, title_part: str) -> list[Section]:
        needle = title_part.lower().strip()
        return [s for s in self.sections if needle in s.title.lower()]

    def section_text(self, title_part: str) -> str:
        section = self.find(title_part)
        return section.text if section else ""

    def requirements(self) -> list[tuple[str, str]]:
        """返回 (章节 key, 语句)，只收含 RFC2119 关键词的句子。"""
        result: list[tuple[str, str]] = []
        for section in self.sections:
            for sentence in split_sentences(section.text):
                if _RFC_KEYWORDS.search(sentence):
                    result.append((section.key, sentence.strip()))
        return result


def normalize_whitespace(text: str) -> str:
    """把连续空白压成单空格，便于跨行引用做包含匹配。"""
    return re.sub(r"\s+", " ", text).strip()


def _clean_heading(text: str) -> str:
    """去掉标题里的 HTML 锚点/标签，但不改变标题语义。"""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"`", "", text)
    return normalize_whitespace(text)


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    parts = re.split(r"(?<=[.!?。！？])\s+", text)
    return [part.strip() for part in parts if part.strip()]


def split_paragraphs(text: str) -> list[str]:
    """按空行切段，忽略代码围栏本身；保留段落文本用于摘录。"""
    chunks: list[str] = []
    current: list[str] = []
    in_code = False
    for line in text.splitlines():
        if _CODE_FENCE.match(line):
            in_code = not in_code
            continue
        if in_code:
            continue
        if line.strip():
            current.append(line.strip())
        elif current:
            chunks.append(" ".join(current))
            current = []
    if current:
        chunks.append(" ".join(current))
    return chunks


def _strip_comments(text: str) -> str:
    """删除 HTML 注释但保留原有行号：用等量换行替换多行注释。"""
    return _COMMENT.sub(lambda match: "\n" * match.group(0).count("\n"), text)


def _clean_markdown_cell(value: str) -> str:
    value = re.sub(r"\*\*|`", "", value).strip()
    return value.strip()


def _extract_metadata(lines: list[str]) -> dict[str, str]:
    metadata: dict[str, str] = {}
    # YAML frontmatter
    start = 0
    if lines and lines[0].strip() == "---":
        for index in range(1, min(len(lines), 200)):
            if lines[index].strip() == "---":
                for row in lines[1:index]:
                    match = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.+?)\s*$", row)
                    if match:
                        metadata[match.group(1).strip()] = _clean_markdown_cell(match.group(2))
                start = index + 1
                break
    # Markdown 元数据表（通常在第一个二级标题之前）
    for line in lines[start:]:
        if re.match(r"^##\s+", line):
            break
        match = _TABLE_ROW.match(line)
        if not match:
            continue
        key = _clean_markdown_cell(match.group(1))
        value = _clean_markdown_cell(match.group(2))
        if not key or set(key) <= {"-", ":"}:
            continue
        if len(key) <= 40 and len(value) <= 300:
            metadata.setdefault(key, value)
    return metadata


def _format_metadata(metadata: dict[str, str]) -> dict[str, str]:
    """把常见键名归一化，方便渲染与读取。"""
    normalized: dict[str, str] = {}
    aliases = {
        "spec-number": "identifier",
        "spec number": "identifier",
        "spec-id": "identifier",
        "spec id": "identifier",
        "id": "identifier",
        "title": "title",
        "status": "status",
        "authors": "authors",
        "author": "authors",
        "owning-sig": "owning_group",
        "owning sig": "owning_group",
        "owning_group": "owning_group",
        "participating-sigs": "participating_groups",
        "participating sigs": "participating_groups",
        "reviewers": "reviewers",
        "approvers": "approvers",
        "see-also": "see_also",
        "replaces": "replaces",
        "superseded-by": "superseded_by",
    }
    for key, value in metadata.items():
        normalized[aliases.get(key.lower(), key)] = value
    return normalized


def _number_sections(headings: list[tuple[int, str]]) -> list[str]:
    counters = [0, 0, 0, 0, 0, 0]
    numbers: list[str] = []
    for level, _ in headings:
        index = level - 1
        counters[index] += 1
        for deeper in range(index + 1, 6):
            counters[deeper] = 0
        parts = [str(value) for value in counters[: index + 1] if value]
        numbers.append(".".join(parts))
    return numbers


def _para_context(lines: list[str], start: int) -> tuple[str, int]:
    """返回给定位置之前最后一个自然段及其起始行。"""
    index = start - 1
    while index >= 0 and not lines[index].strip():
        index -= 1
    if index < 0:
        return "", 0
    end = index
    while index >= 0 and lines[index].strip():
        index -= 1
    start_index = index + 1
    # 代码块紧跟在标题下方时，标题不是有效的“上下文段落”；
    # 让调用方回退到章节首段，避免把 "### API" 当成任务描述。
    if _HEADING.match(lines[end]):
        return "", 0
    return " ".join(line.strip() for line in lines[start_index:end + 1]), start_index + 1


def parse_markdown(text: str, fallback_title: str = "未命名设计规格") -> SpecDocument:
    cleaned = _strip_comments(text)
    lines = cleaned.splitlines()
    metadata = _format_metadata(_extract_metadata(lines))

    # 第一遍：找出所有标题及其行号。
    heading_rows: list[tuple[int, int, str]] = []  # (line_idx, level, title)
    for index, line in enumerate(lines):
        match = _HEADING.match(line)
        if match:
            heading_rows.append((index, len(match.group(1)), _clean_heading(match.group(2))))

    numbers = _number_sections([(level, title) for _, level, title in heading_rows])

    # 文档标题：第一个一级标题，否则 metadata/title，最后取文件名。
    title = metadata.get("title") or fallback_title
    for _, level, heading in heading_rows:
        if level == 1:
            title = heading
            break

    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    current: Section | None = None
    current_lines: list[str] = []
    current_bullets: list[str] = []
    current_bullet_items: list[Bullet] = []
    current_codes: list[CodeBlock] = []
    in_code = False
    code_lang = ""
    code_start = 0
    code_lines: list[str] = []
    code_context = ""
    code_context_line = 0
    last_bullet: Bullet | None = None
    bullet_blank_pending = False

    def flush() -> None:
        nonlocal current, current_lines, current_bullets, current_bullet_items, current_codes, last_bullet
        if current is not None:
            current.text = "\n".join(current_lines).strip()
            current.bullets = list(current_bullets)
            current.bullet_items = list(current_bullet_items)
            current.code_blocks = list(current_codes)
            sections.append(current)
        current_lines = []
        current_bullets = []
        current_bullet_items = []
        current_codes = []
        last_bullet = None

    heading_lookup = {
        line_index: (level, heading, numbers[pos])
        for pos, (line_index, level, heading) in enumerate(heading_rows)
    }

    for index, line in enumerate(lines):
        if index in heading_lookup:
            flush()
            level, heading, number = heading_lookup[index]
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))
            current = Section(
                number=number,
                level=level,
                title=heading,
                path=[item[1] for item in stack],
                line=index + 1,
                uid=f"{number}:{index + 1}",
            )
            in_code = False
            last_bullet = None
            continue

        if current is None:
            continue

        fence = _CODE_FENCE.match(line)
        if fence:
            last_bullet = None
            if in_code:
                current_codes.append(
                    CodeBlock(
                        lang=code_lang,
                        content="\n".join(code_lines),
                        line=code_start,
                        context=code_context,
                        context_line=code_context_line,
                    )
                )
                in_code = False
                code_lines = []
            else:
                in_code = True
                code_lang = fence.group("lang")
                code_start = index + 1
                code_lines = []
                code_context, code_context_line = _para_context(lines, index)
            current_lines.append(line)
            continue

        if in_code:
            code_lines.append(line)
            current_lines.append(line)
            continue

        if not line.strip():
            bullet_blank_pending = bool(last_bullet)
            current_lines.append(line)
            continue

        bullet = _BULLET.match(line)
        if bullet:
            raw_text = bullet.group("text").strip()
            indent = len(bullet.group("indent"))
            # 缩进子条目是上一条需求的明细，不单独成为需求/任务。
            if indent > 0 and current_bullet_items and last_bullet is not None and indent > last_bullet.indent:
                appended = " ".join(part.strip() for part in raw_text.splitlines() if part.strip())
                last_bullet.text = normalize_whitespace(f"{last_bullet.text}；{appended}")
                current_bullet_items[-1].text = last_bullet.text
                if current_bullets:
                    current_bullets[-1] = last_bullet.text
                bullet_blank_pending = False
                current_lines.append(line)
                continue
            checked = bool(re.match(r"^\[[ xX]\]\s*", raw_text))
            text_value = re.sub(r"^\[[ xX]\]\s*", "", raw_text).strip()
            item = Bullet(
                text=text_value,
                line=index + 1,
                indent=indent,
                checked=checked,
            )
            current_bullets.append(text_value)
            current_bullet_items.append(item)
            last_bullet = item
            bullet_blank_pending = False
        elif last_bullet is not None:
            indent = len(line) - len(line.lstrip())
            if bullet_blank_pending and indent > last_bullet.indent:
                # 空行后缩进的表格/说明仍属于上一条 bullet。
                appended = " ".join(part.strip() for part in line.splitlines() if part.strip())
                last_bullet.text = normalize_whitespace(f"{last_bullet.text} {appended}")
                if current_bullet_items:
                    current_bullet_items[-1].text = last_bullet.text
                if current_bullets:
                    current_bullets[-1] = last_bullet.text
                bullet_blank_pending = False
            elif not bullet_blank_pending and indent >= last_bullet.indent:
                # Markdown 允许无缩进的 lazy continuation；合并到同一需求。
                appended = " ".join(part.strip() for part in line.splitlines() if part.strip())
                last_bullet.text = normalize_whitespace(f"{last_bullet.text} {appended}")
                if current_bullet_items:
                    current_bullet_items[-1].text = last_bullet.text
                if current_bullets:
                    current_bullets[-1] = last_bullet.text
            else:
                last_bullet = None
        current_lines.append(line)

    flush()

    return SpecDocument(
        title=title,
        raw=cleaned,
        sections=sections,
        line_count=len(lines),
        metadata=metadata,
        source_format="markdown" if heading_rows else "text",
    )


_RFC_HEADING = re.compile(r"^(?P<num>\d+(?:\.\d+)*)\.\s+(?P<title>[A-Z][^\n]{2,90})$")
_RST_UNDERLINE = re.compile(r"^(?P<char>[=\-^~#*+])(?P=char){2,}\s*$")
_MDX_IMPORT = re.compile(r"^(?:import|export)\s+.+?;?\s*$", re.MULTILINE)
_MDX_TAG = re.compile(r"</?[A-Za-z][^>]*>")


def _parse_rfc_text(text: str, fallback_title: str) -> SpecDocument:
    """把 IETF RFC 的固定宽度文本转成可读的 Markdown 章节。

    RFC 的章节号（``1.``、``1.1.``）和 Markdown 标题不是同一套语法。
    这里只做确定性的标题归一化，并清掉页眉/页脚；不推断规范语义。
    """
    lines = text.replace("\f", "\n").splitlines()
    converted: list[str] = []
    for line in lines:
        stripped = line.strip()
        if re.match(r"^RFC\s+\d+\b", stripped) and re.search(r"\b(19|20)\d{2}$", stripped):
            converted.append("")
            continue
        if re.search(r"\[Page\s+\d+\]\s*$", stripped):
            converted.append("")
            continue
        converted.append(line)

    heading_count = 0
    for index, line in enumerate(converted):
        # RFC 正文标题顶格；缩进的 "10. Verify..." 通常是有序步骤/列表，
        # 不能当成章节标题，否则会生成 "设计 10. Verify..." 的假任务。
        match = _RFC_HEADING.match(line)
        if not match:
            continue
        title = match.group("title").strip()
        # 目录行带引导点/页码，不能当成章节标题。
        if re.search(r"\.{4,}\s*\d+\s*$", line) or re.search(r"\s+\d+\s*$", line):
            continue
        level = min(6, match.group("num").count(".") + 2)
        converted[index] = f"{'#' * level} {match.group('num')}. {title}"
        heading_count += 1
    if not heading_count:
        converted.insert(0, f"# {fallback_title}")
    else:
        converted.insert(0, f"# {fallback_title}")
    parsed = parse_markdown("\n".join(converted), fallback_title=fallback_title)
    parsed.source_format = "rfc-text"
    return parsed


def _parse_rst(text: str, fallback_title: str) -> SpecDocument:
    """把 reStructuredText 的下划线标题转成 Markdown 标题。

    PEP 和不少工程规范用 RST 写作；只处理标题层级，不执行 Sphinx 指令。
    """
    lines = text.splitlines()
    marker_levels: dict[str, int] = {}
    converted = list(lines)
    for index in range(len(lines) - 1):
        title = lines[index].strip()
        underline = lines[index + 1].strip()
        if not title or not _RST_UNDERLINE.match(underline):
            continue
        if len(underline) < len(title):
            continue
        marker = underline[0]
        level = marker_levels.setdefault(marker, len(marker_levels) + 1)
        # 前置的文档标题占 level 1；RST 的第一级章节应落到 level 2，
        # 否则 parse_markdown 会把所有一级章节当成文档上下文。
        converted[index] = f"{'#' * min(level + 1, 6)} {title}"
        converted[index + 1] = ""
    converted.insert(0, f"# {fallback_title}")
    parsed = parse_markdown("\n".join(converted), fallback_title=fallback_title)
    parsed.source_format = "rst"
    return parsed


def _parse_mdx(text: str, fallback_title: str) -> SpecDocument:
    """MDX/JSX 规格的轻量归一化：去掉 import/export 和组件标签，保留正文。"""
    cleaned = _MDX_IMPORT.sub("", text)
    cleaned = _MDX_TAG.sub("", cleaned)
    parsed = parse_markdown(cleaned, fallback_title=fallback_title)
    parsed.source_format = "mdx"
    return parsed


def _parse_html(text: str, fallback_title: str) -> SpecDocument:
    """把 HTML 规范转成 Markdown 结构。

    真实规范页面（Confluence、W3C、OpenStack）通常把导航、页头和目录和
    正文放在同一个 DOM 里。这里优先定位 main/article/wiki-content，再剔除
    TOC、侧栏和页面元数据，避免把 “Space shortcuts / Child pages / Status”
    当成设计章节。转换后的行号是转换文本行号，不是源码行号。
    """
    try:
        from bs4 import BeautifulSoup
    except ImportError as exc:  # pragma: no cover - exercised only on minimal installs
        raise ValueError("HTML 规格需要安装 beautifulsoup4；请先转换为 Markdown 或安装该依赖。") from exc

    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style", "nav", "noscript", "svg"]):
        tag.decompose()

    content = None
    for class_name in ("main-content", "wiki-content", "markdown-body"):
        matches = soup.find_all(class_=class_name)
        if matches:
            content = max(matches, key=lambda node: len(node.get_text(" ", strip=True)))
            break
    if content is None:
        content = soup.find("article") or soup.find("main") or soup.body or soup

    # Confluence/W3C 的侧栏、目录和页面操作区不是规格正文。
    for tag in content.find_all(["header", "footer", "aside"]):
        tag.decompose()
    for class_name in (
        "toc-macro", "aui-nav", "acs-nav", "acs-side-bar", "content-navigation",
        "main-header", "page-metadata", "contextual-nav-child-pages",
        "ia-secondary-content", "space-shortcuts",
    ):
        for tag in content.find_all(class_=class_name):
            tag.decompose()

    title_h1 = soup.find("h1")
    page_title = normalize_whitespace(soup.title.get_text(" ", strip=True)) if soup.title else ""
    h1_title = normalize_whitespace(title_h1.get_text(" ", strip=True)) if title_h1 else ""
    if h1_title and (not page_title or page_title.lower().startswith(h1_title.lower())):
        title = h1_title
    else:
        title = page_title or h1_title
    title = title or fallback_title
    lines = [f"# {title}"]
    seen_headings: set[tuple[int, str]] = set()
    for node in content.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "tr", "pre"]):
        name = node.name
        if name == "p" and node.find_parent("li"):
            continue
        value = normalize_whitespace(node.get_text(" ", strip=True))
        if not value:
            continue
        if name == "pre":
            code = node.get_text("\n", strip=True)
            if code:
                lines.extend(["```text", code, "```"])
            continue
        if name.startswith("h") and name[1:].isdigit():
            level = min(6, int(name[1:]) + 1)
            if value == title and name == "h1":
                continue
            heading_key = (level, value)
            if heading_key in seen_headings:
                continue
            seen_headings.add(heading_key)
            lines.append(f"{'#' * level} {value}")
        elif name == "li":
            lines.append(f"- {value}")
        elif name == "tr":
            cells = [normalize_whitespace(cell.get_text(" ", strip=True)) for cell in node.find_all(["th", "td"])]
            if cells and any(cells):
                lines.append("| " + " | ".join(cells) + " |")
        else:
            lines.append(value)
    parsed = parse_markdown("\n".join(lines), fallback_title=title)
    parsed.source_format = "html"
    return parsed


def parse_spec(text: str, fallback_title: str = "未命名设计规格", source_name: str = "") -> SpecDocument:
    """按文件名/内容选择解析器，供 CLI 统一调用。

    这是格式适配层，不改变“只做结构化、不做语义猜测”的边界。
    """
    suffix = Path(source_name).suffix.lower() if source_name else ""
    stripped = text.lstrip()
    if suffix == ".mdx":
        return _parse_mdx(text, fallback_title)
    if suffix in {".html", ".htm"} or stripped.lower().startswith(("<!doctype html", "<html")):
        return _parse_html(text, fallback_title)
    if suffix == ".rst" or (
        not re.search(r"^(#{1,6})\s+", text, re.MULTILINE)
        and len(re.findall(r"^([=\-^~#*+])\1{2,}\s*$", text, re.MULTILINE)) >= 2
    ):
        return _parse_rst(text, fallback_title)
    if suffix in {".txt", ".text"} or (
        not re.search(r"^(#{1,6})\s+", text, re.MULTILINE)
        and len(re.findall(r"^\d+(?:\.\d+)*\.\s+[A-Z]", text, re.MULTILINE)) >= 2
    ):
        return _parse_rfc_text(text, fallback_title)
    return parse_markdown(text, fallback_title=fallback_title)


def extract_requirement_id(text: str) -> tuple[str, str]:
    """从条目开头提取需求 ID；返回 (规范 ID, 去掉 ID 后的正文)。"""
    match = _REQ_ID.match(text.strip())
    if not match:
        return "", text.strip()
    return normalize_requirement_id(match.group("id")), text[match.end():].strip()


def iter_symbols(code_blocks: Iterable[CodeBlock]) -> list[str]:
    """从 Go/IDL/TypeScript 代码块里抽取类型、接口、函数和字段名。"""
    symbols: list[str] = []
    for block in code_blocks:
        content = block.content
        for match in re.finditer(r"\b(?:type|class|interface|struct|message|service|function|def)\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:struct|interface|class)?\s*[\({]", content):
            _append_symbol(symbols, match.group(1))
        for match in re.finditer(r"\bfunc\s*(?:\(\s*\w+\s+\*?([A-Za-z_][A-Za-z0-9_]*)\s*\))?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(", content):
            receiver, name = match.group(1), match.group(2)
            if receiver:
                _append_symbol(symbols, receiver)
            _append_symbol(symbols, name)
        for match in re.finditer(r"\bdef\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", content):
            _append_symbol(symbols, match.group(1))
        for match in re.finditer(r"^\s*([A-Z][A-Za-z0-9_]*)\s+[\[\]\*A-Za-z]", content, re.MULTILINE):
            _append_symbol(symbols, match.group(1))
        for match in re.finditer(r"^\s*([a-z][A-Za-z0-9_]*)\s*:\s*[A-Za-z]", content, re.MULTILINE):
            _append_symbol(symbols, match.group(1))
    return symbols


def _append_symbol(symbols: list[str], name: str) -> None:
    if not name or name in {"if", "for", "switch", "return", "func", "type", "struct", "interface"}:
        return
    if name not in symbols:
        symbols.append(name)


def extract_heading_terms(section: Section) -> list[str]:
    """从章节标题中去掉模板性词，保留可用于任务命名的术语。"""
    stopwords = {
        "optional", "design", "details", "implementation", "proposal", "api",
        "test", "plan", "requirements", "overview", "summary", "introduction",
        "设计", "实现", "方案", "接口", "测试", "计划", "需求", "概述",
    }
    tokens = re.split(r"[\s/、，,：:()（）-]+", section.title)
    return [token for token in tokens if token and token.lower() not in stopwords]


def to_dict(value: Any) -> Any:
    """小工具：把 dataclass 递归转成可 JSON 序列化的对象。"""
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, list):
        return [to_dict(item) for item in value]
    if isinstance(value, dict):
        return {key: to_dict(item) for key, item in value.items()}
    return value
