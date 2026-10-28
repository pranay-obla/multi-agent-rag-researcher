"""PDF -> cleaned, section-aware chunks with section and page metadata.

Pipeline per paper:
1. Extract text blocks with font size/weight (PyMuPDF "dict" mode).
2. Drop noise: the arXiv margin stamp, running headers/footers, page numbers, figure/table
   number runs.
3. Detect section headings from font cues: larger than the body text, or bold at body size with
   a section number ("3.2 Method"). Everything before the Abstract/Introduction is front matter.
4. Stop at the References heading, or at the first appendix heading when a PDF puts appendices before the bibliography (main text only).
5. Split each section into ~512-token chunks (15% overlap) with LangChain's recursive splitter and
   record the pages each chunk spans, so answers can cite "[arXiv:2210.03629, 3.2 Methods, p.4]".

Usage:
    python -m src.rag.chunking --pdf-dir data/pdfs --out data/chunks.jsonl
"""

import argparse
import bisect
import collections
import csv
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pymupdf
import tiktoken
from langchain_text_splitters import RecursiveCharacterTextSplitter

CHUNK_TOKENS = 512
CHUNK_OVERLAP = 75  # ~15%
MIN_SECTION_TOKENS = 50  # smaller sections are merged into the next one
ENCODING_NAME = "cl100k_base"  # tokenizer of text-embedding-3-small

BOLD_FONT = re.compile(r"bold|medi|cmbx|sfbx|black|semibold|heavy|\bTB\b", re.I)
SECTION_NUMBER = re.compile(r"^(?P<num>(\d{1,2}|[A-H])(\.\d{1,2}){0,3})\.?\s*(?P<title>\S.*)?$")
REFERENCES = re.compile(r"^(\d+\.?\s*)?(references|bibliography|literature cited)$", re.I)
FRONT_MATTER_END = re.compile(r"^(\d+\.?\s*)?(abstract|introduction)\b|^(\d{1,2}|[IVX]{1,4})\.?\s", re.I)
# IEEE-style headings are body-size and not bold, so they are recognized by shape: "II. RELATED WORK"
ROMAN_HEADING = re.compile(r"^[IVX]{1,4}\.\s+[A-Z][A-Z0-9 ,:&\-]{2,70}$")
# Unnumbered headings that numbered papers still use; any other unnumbered "heading" in a numbered
# paper is large text inside a figure ("ResNet", "Transformer") and is ignored.
STANDARD_UNNUMBERED = re.compile(
    r"^(abstract|introduction|related work|background|preliminaries|methods?|methodology|approach|experiments?|"
    r"results|evaluation|discussion|conclusions?|limitations?|broader impacts?|impact statement|ethics statement|"
    r"ethical (considerations|concerns|statement)|acknowledg|author contributions?|reproducibility|future work|"
    r"ai use statement)",
    re.I,
)
# First appendix heading: "Appendix ...", "A Cooperative Role-Playing", "A. Datasets", "A.1 Prompts"
APPENDIX_START = re.compile(r"^(appendix|appendices|supplementary)\b|^A(\.\d+)*\.?\s+[A-Z]", re.I)
SKIP_SECTIONS = re.compile(r"acknowledg|author contributions?|funding", re.I)
ARXIV_STAMP = re.compile(r"^arXiv:\d{4}\.\d{4,5}")
BARE_NUMBER = re.compile(r"\s*\d{1,2}(\.\d{1,2})*\.?\s*")
MIN_TAIL_TOKENS = 100  # a section's last chunk smaller than this is merged into the previous chunk

ENCODING = tiktoken.get_encoding(ENCODING_NAME)


@dataclass
class Line:
    text: str
    size: float
    bold: bool


@dataclass
class Block:
    page: int
    lines: list[Line]

    @property
    def text(self) -> str:
        return join_lines([line.text for line in self.lines])


@dataclass
class Section:
    label: str
    detected: bool  # False for front matter and the fallback when no heading was found
    paragraphs: list[tuple[int, str]] = field(default_factory=list)  # (page, text)


@dataclass
class Chunk:
    chunk_id: str
    arxiv_id: str
    title: str
    topic: str
    section: str
    section_detected: bool
    page_start: int
    page_end: int
    n_tokens: int
    text: str


def n_tokens(text: str) -> int:
    return len(ENCODING.encode(text, disallowed_special=()))


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("­", "")  # ligatures, soft hyphens


def join_lines(lines: list[str]) -> str:
    """Join wrapped lines, re-attaching words hyphenated across a line break."""
    out = ""
    for line in (normalize(l).strip() for l in lines):
        if not line:
            continue
        if out.endswith("-") and line[:1].islower():
            out = out[:-1] + line
        else:
            out = f"{out} {line}" if out else line
    return out


def extract_blocks(pdf_path: Path) -> list[Block]:
    blocks = []
    with pymupdf.open(pdf_path) as doc:
        for page_no, page in enumerate(doc, start=1):
            for raw in page.get_text("dict")["blocks"]:
                lines = []
                for raw_line in raw.get("lines", []):
                    # Whitespace-only spans carry the spaces, so keep them for the text...
                    text = "".join(span["text"] for span in raw_line["spans"]).strip()
                    # ...but judge the font only from spans with visible characters.
                    visible = [span for span in raw_line["spans"] if span["text"].strip()]
                    if not text or not visible:
                        continue
                    lines.append(
                        Line(
                            text=text,
                            size=round(max(span["size"] for span in visible), 1),
                            bold=all(span["flags"] & 16 or BOLD_FONT.search(span["font"]) for span in visible),
                        )
                    )
                # PyMuPDF sometimes groups a heading with the lines around it; start a new block
                # wherever font size or weight changes so a heading always opens its own block.
                # A bare section number ("3") stays with the title line that follows it.
                start = 0
                for i in range(1, len(lines) + 1):
                    font_change = i < len(lines) and (
                        abs(lines[i].size - lines[i - 1].size) >= 0.9 or lines[i].bold != lines[i - 1].bold
                    )
                    if i == len(lines) or (font_change and not BARE_NUMBER.fullmatch(lines[i - 1].text)):
                        blocks.append(Block(page=page_no, lines=lines[start:i]))
                        start = i
    return blocks


def size_bucket(size: float) -> float:
    """Round to 0.5 pt: justified body text can come out as 10.8, 10.9 and 11.0 pt in one paper."""
    return round(size * 2) / 2


@dataclass
class FontProfile:
    body: float
    heading_sizes: set[float]


def font_profile(blocks: list[Block]) -> FontProfile:
    """Body size = most common size on the first pages (appendices often use smaller type).

    Heading sizes = sizes clearly larger than the body that cover under 5% of the characters;
    a size used for more text than that is body text set in a slightly larger font, not headings.
    """
    first_pages = min(5, max(block.page for block in blocks))
    early, overall = collections.Counter(), collections.Counter()
    for block in blocks:
        for line in block.lines:
            bucket = size_bucket(line.size)
            overall[bucket] += len(line.text)
            if block.page <= first_pages:
                early[bucket] += len(line.text)
    body = early.most_common(1)[0][0]
    total = sum(overall.values())
    return FontProfile(body, {s for s, n in overall.items() if s >= body + 0.75 and n / total < 0.05})


def repeated_lines(blocks: list[Block]) -> set[str]:
    """Running headers/footers: the same short line (digits ignored) on at least 3 pages and 30% of pages."""
    pages_by_line = collections.defaultdict(set)
    for block in blocks:
        for line in block.lines:
            if len(line.text) < 120:
                pages_by_line[re.sub(r"\d+", "#", line.text.lower())].add(block.page)
    n_pages = max(block.page for block in blocks)
    return {key for key, pages in pages_by_line.items() if len(pages) >= max(3, 0.3 * n_pages)}


def is_noise(block: Block, running: set[str]) -> bool:
    text = block.text
    if ARXIV_STAMP.match(text) or re.fullmatch(r"[\d\s\W]{0,12}", text):
        return True
    if all(re.sub(r"\d+", "#", line.text.lower()) in running for line in block.lines):
        return True
    # Figure axes and table bodies: mostly very short lines or few letters.
    short = sum(len(line.text) <= 8 for line in block.lines)
    letters = sum(ch.isalpha() for ch in text)
    return (len(block.lines) >= 3 and short / len(block.lines) > 0.6) or letters < 0.45 * len(text)


def heading_of(block: Block, fonts: FontProfile) -> tuple[str, int] | None:
    """If the block opens with a heading, return (label, number of lines it uses), else None.

    A heading is an optional bare number line ("1" above "INTRODUCTION") plus up to three title
    lines in the same font (long titles wrap). The longest candidate that passes is used.
    """
    lines = block.lines
    title_at = 1 if BARE_NUMBER.fullmatch(lines[0].text) and len(lines) > 1 else 0
    style = lines[title_at]
    same_style = title_at + 1
    while (same_style < len(lines) and same_style - title_at < 3
           and abs(lines[same_style].size - style.size) < 0.9 and lines[same_style].bold == style.bold):
        same_style += 1
    for end in range(same_style, title_at, -1):
        label = heading_label(join_lines([line.text for line in lines[:end]]), style, fonts)
        if label:
            return label, end
    return None


def heading_label(text: str, style: Line, fonts: FontProfile) -> str | None:
    if len(text) > 120 or len(text) < 3 or not re.search(r"[A-Za-z]{3}", text) or text.endswith((".", ",", ";")):
        return None
    if ROMAN_HEADING.match(text):
        numeral, title = text.split(" ", 1)
        return f"{numeral} {soften_caps(title.strip())}"
    numbered = SECTION_NUMBER.match(text)
    title = numbered.group("title") if numbered and numbered.group("title") else text
    if re.match(r"[a-z)]", title):
        return None  # a wrapped sentence ("long-term interactions with us") or list item ("1) Feedback"), not a title
    larger = size_bucket(style.size) in fonts.heading_sizes
    has_number = bool(numbered and numbered.group("title") and re.match(r"\d", numbered.group("num")))
    # ICLR-style subsections ("3.1 SETUP") are body-size small caps, not bold: numbered + all caps.
    caps_subsection = has_number and "." in numbered.group("num") and title.isupper() and len(re.sub(r"\W", "", title)) >= 4
    if not (larger or caps_subsection or (style.bold and style.size >= fonts.body - 0.2 and has_number)):
        return None
    # Headings are short title-like phrases, not sentences (16 words allows small caps split as "WE BAR E N A").
    if len(text.split()) > 16:
        return None
    return soften_caps(text) if text.isupper() else text


SMALL_WORDS = {"A", "AN", "AND", "AS", "AT", "BY", "FOR", "IN", "OF", "ON", "OR", "THE", "TO", "VIA", "VS"}


def soften_caps(text: str) -> str:
    """'RELATED WORK' -> 'Related Work' while keeping acronyms: '4 MCP' stays '4 MCP', 'RAG' stays 'RAG'."""
    words = []
    for word in text.split():
        letters = re.sub(r"[^A-Za-z]", "", word)
        keep = 0 < len(letters) <= 3 and letters.upper() not in SMALL_WORDS
        words.append(word if keep else word.capitalize() if word[:1].isalpha() else word.title())
    return " ".join(words)


def top_number(label: str) -> int | None:
    match = re.match(r"(\d{1,2})(\.|\s|$)", label)
    return int(match.group(1)) if match else None


def to_sections(blocks: list[Block]) -> tuple[list[Section], str | None]:
    """Split blocks into sections up to the end of the main text.

    Returns (sections, cut) where cut is "references", "appendix" (some PDFs put appendices
    before the bibliography) or None if neither boundary was found.
    """
    fonts = font_profile(blocks)
    running = repeated_lines(blocks)
    numbered_paper = sum(
        1 for block in blocks
        if (heading := heading_of(block, fonts)) and re.match(r"(\d|[IVX]{1,4}\.)", heading[0])
    ) >= 3
    total_chars = sum(len(block.text) for block in blocks)

    sections = [Section(label="Front matter", detected=False)]
    in_front_matter = True
    last_top = 0
    seen_chars = 0
    for block in blocks:
        text = block.text
        seen_chars += len(text)
        # The heading can share a block with the first reference ("REFERENCES Michael Ahn, ..."), so test line 1.
        if REFERENCES.match(normalize(block.lines[0].text).strip()) and seen_chars > 0.1 * total_chars:
            return sections, "references"
        if is_noise(block, running):
            continue
        heading = heading_of(block, fonts)
        if heading and last_top >= 2 and APPENDIX_START.match(heading[0]):
            return sections, "appendix"
        if (heading and numbered_paper and not re.match(r"(\d|[IVX]{1,4}\.)", heading[0])
                and not STANDARD_UNNUMBERED.match(heading[0])):
            heading = None
        if heading and in_front_matter and block.page == 1 and not FRONT_MATTER_END.match(heading[0]):
            heading = None  # title, author names and affiliations are often in large type
        # Section numbers only move forward a little; "75.4 Leetcode Hard" is a table row, not section 75.
        if heading and (top := top_number(heading[0])) is not None:
            if top > last_top + 2:
                heading = None
            else:
                last_top = max(last_top, top)
        if heading:
            label, used = heading
            in_front_matter = False
            sections.append(Section(label=label, detected=True))
            text = join_lines([line.text for line in block.lines[used:]])
        if text:
            sections[-1].paragraphs.append((block.page, text))
    return sections, None


def merge_small(sections: list[Section]) -> list[Section]:
    """Fold sections with almost no text (e.g. a heading directly followed by a subheading) into the next."""
    merged, carry = [], []
    for section in sections:
        paragraphs = carry + section.paragraphs
        if n_tokens(" ".join(p for _, p in paragraphs)) < MIN_SECTION_TOKENS:
            carry = paragraphs
            continue
        merged.append(Section(section.label, section.detected, paragraphs))
        carry = []
    if carry and merged:
        merged[-1].paragraphs.extend(carry)
    return merged


def locate(text: str, pieces: list[str]) -> list[tuple[int, int]]:
    """Character span of each chunk in the section text.

    LangChain's add_start_index subtracts chunk_overlap (75 *tokens* here) from a *character*
    offset before searching, so it skips past ~12% of chunks and reports -1. Chunks come out in
    order, so searching forward from the previous chunk's start finds each one.
    """
    spans, search_from = [], 0
    for piece in pieces:
        start = text.find(piece, search_from)
        if start < 0:
            raise ValueError(f"chunk not found in its section text: {piece[:60]!r}")
        spans.append((start, start + len(piece)))
        search_from = start + 1
    return spans


def chunk_paper(pdf_path: Path, meta: dict, splitter: RecursiveCharacterTextSplitter) -> tuple[list[Chunk], dict]:
    sections, cut = to_sections(extract_blocks(pdf_path))
    detected_headings = [s.label for s in sections if s.detected]
    sections = [s for s in merge_small(sections) if not SKIP_SECTIONS.search(s.label)]
    chunks: list[Chunk] = []
    for section in sections:
        text, offsets, pages = "", [], []
        for page, paragraph in section.paragraphs:
            offsets.append(len(text))
            pages.append(page)
            text += paragraph + "\n\n"
        text = text.strip()
        spans = locate(text, splitter.split_text(text))
        # A short leftover at the end of a section becomes part of the previous chunk instead.
        if len(spans) >= 2 and n_tokens(text[spans[-1][0]:spans[-1][1]]) < MIN_TAIL_TOKENS:
            spans[-2:] = [(spans[-2][0], max(spans[-2][1], spans[-1][1]))]
        for start, end in spans:
            chunk_text = text[start:end]
            first = pages[max(bisect.bisect_right(offsets, start) - 1, 0)]
            last = pages[max(bisect.bisect_right(offsets, end - 1) - 1, 0)]
            chunks.append(
                Chunk(
                    chunk_id=f"{meta['arxiv_id']}#{len(chunks):03d}",
                    arxiv_id=meta["arxiv_id"],
                    title=meta["official_title"],
                    topic=meta["topic"],
                    section=section.label,
                    section_detected=section.detected,
                    page_start=first,
                    page_end=last,
                    n_tokens=n_tokens(chunk_text),
                    text=chunk_text,
                )
            )
    report = {
        "arxiv_id": meta["arxiv_id"],
        "cut": cut,
        # Every heading detected, including ones later merged into the next section for having almost no text.
        "headings": detected_headings,
        "chunks": len(chunks),
    }
    return chunks, report


def make_splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        encoding_name=ENCODING_NAME,
        chunk_size=CHUNK_TOKENS,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", ". ", "; ", ", ", " ", ""],
        # Papers about tokenizers quote "<|endoftext|>" literally; count it as plain text.
        disallowed_special=(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pdf-dir", type=Path, default=Path("data/pdfs"))
    parser.add_argument("--papers", type=Path, default=Path("data/papers_verified.csv"))
    parser.add_argument("--out", type=Path, default=Path("data/chunks.jsonl"))
    parser.add_argument("--report", type=Path, default=Path("data/chunk_report.json"))
    args = parser.parse_args()

    with args.papers.open(newline="") as f:
        papers = list(csv.DictReader(f))
    splitter = make_splitter()
    reports, total = [], 0
    with args.out.open("w") as out:
        for meta in papers:
            chunks, report = chunk_paper(args.pdf_dir / f"{meta['arxiv_id']}.pdf", meta, splitter)
            for chunk in chunks:
                out.write(json.dumps(asdict(chunk)) + "\n")
            reports.append(report)
            total += len(chunks)
    args.report.write_text(json.dumps(reports, indent=1))
    print(f"{len(papers)} papers -> {total} chunks in {args.out}; per-paper report in {args.report}")


if __name__ == "__main__":
    main()
