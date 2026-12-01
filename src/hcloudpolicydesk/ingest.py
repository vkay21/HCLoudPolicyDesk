"""Policy ingestion: PDF -> clean text -> section-aware chunks tagged with department & source.

Design choice: the policies are short and organised by headed sections, so we first split
on section headings and then apply the 800-1000 char / ~150 overlap splitter to any section
that is longer than ``chunk_size``. Each chunk is prefixed with "<Document> - <Section>" so a
chunk retrieved on its own still says where it comes from (better retrieval and citations).
"""
from __future__ import annotations

import hashlib
import logging
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from .config import Settings, get_settings

log = logging.getLogger(__name__)

# Which department owns which policy. Extend when a customer adds documents.
DEPARTMENT_BY_SOURCE = {
    "HR_Policy.pdf": "HR",
    "Travel_Policy.pdf": "Finance",
    "Expense_Policy.pdf": "Finance",
    "IT_Support_Guide.pdf": "IT Support",
}
_KEYWORD_DEPARTMENTS = [("hr", "HR"), ("travel", "Finance"), ("expense", "Finance"), ("finance", "Finance"),
                        ("it_", "IT Support"), ("support", "IT Support")]


def department_for(source: str) -> str:
    if source in DEPARTMENT_BY_SOURCE:
        return DEPARTMENT_BY_SOURCE[source]
    low = source.lower()
    for kw, dept in _KEYWORD_DEPARTMENTS:
        if kw in low:
            return dept
    raise ValueError(f"Cannot infer department for '{source}'. Add it to DEPARTMENT_BY_SOURCE.")


@dataclass
class Chunk:
    id: str
    text: str
    metadata: dict = field(default_factory=dict)


@dataclass
class Section:
    title: str
    body: str


def _is_heading(line: str) -> bool:
    s = line.strip()
    return (
        0 < len(s) <= 40
        and not s.endswith((".", ":", ","))
        and s[0].isupper()
        and not s.startswith("\x7f")
        and len(s.split()) <= 5
    )


def clean_pdf_text(raw: str) -> tuple[str, list[Section]]:
    """Return (document title, sections) from pypdf output.

    pypdf hard-wraps lines and renders bullets as '\\x7f' on their own line; we re-join
    wrapped lines, turn bullets into '- ', and split on headings.
    """
    lines = [ln.rstrip() for ln in raw.splitlines()]
    lines = [ln for ln in lines if ln.strip()]
    title = lines[0].strip() if lines else "Untitled"
    start = 1
    # A title can wrap onto a second line (e.g. "...Expense Reimbursement" / "Policy").
    markers = [i for i, ln in enumerate(lines[:4]) if ln.strip().lower() == "fictional company policy."]
    if markers and markers[0] > 1:
        title = " ".join(ln.strip() for ln in lines[: markers[0]])
        start = markers[0]
    body_lines = [ln for ln in lines[start:] if ln.strip().lower() != "fictional company policy."]

    sections: list[Section] = []
    current_title, buf = "Overview", []
    pending_bullet = False
    for ln in body_lines:
        s = ln.strip()
        if s == "\x7f":
            pending_bullet = True
            continue
        if not pending_bullet and _is_heading(s):
            if buf:
                sections.append(Section(current_title, "\n".join(buf)))
            current_title, buf = s, []
            continue
        if pending_bullet:
            buf.append(f"- {s.lstrip(chr(127)).strip()}")
            pending_bullet = False
        elif buf and not buf[-1].endswith((".", ":")):
            buf[-1] = f"{buf[-1]} {s}"          # re-join a hard-wrapped line
        else:
            buf.append(s)
    if buf:
        sections.append(Section(current_title, "\n".join(buf)))
    return title, sections


def _stable_id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def chunk_document(source: str, raw_text: str, settings: Settings | None = None) -> list[Chunk]:
    settings = settings or get_settings()
    department = department_for(source)
    title, sections = clean_pdf_text(raw_text)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap, separators=["\n", ". ", " ", ""]
    )
    chunks: list[Chunk] = []
    for sec_idx, sec in enumerate(sections):
        header = f"{title} - {sec.title}"
        pieces = [sec.body] if len(sec.body) <= settings.chunk_size else splitter.split_text(sec.body)
        for i, piece in enumerate(pieces):
            text = f"{header}\n{piece}"
            chunks.append(Chunk(
                id=_stable_id(source, sec.title, str(i)),
                text=text,
                metadata={
                    "department": department,
                    "source": source,
                    "doc_title": title,
                    "section": sec.title,
                    "section_index": sec_idx,
                    "part": i,
                },
            ))
    return chunks


def read_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _download_from_s3(uri: str) -> Path:
    import boto3  # imported lazily: only needed when S3 is configured

    m = re.match(r"s3://([^/]+)/?(.*)", uri)
    if not m:
        raise ValueError(f"Invalid S3 URI: {uri}")
    bucket, prefix = m.group(1), m.group(2)
    s3 = boto3.client("s3")
    target = Path(tempfile.mkdtemp(prefix="hcloudpolicydesk_s3_"))
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.lower().endswith(".pdf"):
                dest = target / Path(key).name
                s3.download_file(bucket, key, str(dest))
                log.info("Downloaded s3://%s/%s", bucket, key)
    return target


def load_policy_chunks(settings: Settings | None = None) -> list[Chunk]:
    settings = settings or get_settings()
    folder = _download_from_s3(settings.policies_s3_uri) if settings.policies_s3_uri else Path(settings.policies_dir)
    pdfs = sorted(folder.glob("*.pdf"))
    if not pdfs:
        raise FileNotFoundError(f"No policy PDFs found in {folder}")
    chunks: list[Chunk] = []
    for pdf in pdfs:
        doc_chunks = chunk_document(pdf.name, read_pdf(pdf), settings)
        log.info("%s -> %d chunks (%s)", pdf.name, len(doc_chunks), department_for(pdf.name))
        chunks.extend(doc_chunks)
    return chunks
