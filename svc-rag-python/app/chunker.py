from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field


@dataclass
class DocumentChunk:
    chunk_id: str
    doc_id: str
    title: str
    industry: str
    service: str
    acl_group: str
    content: str
    heading: str = ""
    metadata: dict[str, str] = field(default_factory=dict)


def chunk_markdown(
    doc_id: str,
    title: str,
    markdown: str,
    industry: str,
    service: str,
    acl_group: str = "engineering",
    max_chars: int = 520,
) -> list[DocumentChunk]:
    """Structure-aware Markdown chunker splitting on headings first, then paragraph boundaries."""
    sections = re.split(r"\n(?=#{1,3}\s+)", markdown.strip())
    chunks: list[DocumentChunk] = []

    for section in sections:
        lines = section.strip().splitlines()
        if not lines:
            continue
        heading = lines[0].lstrip("#").strip() if lines[0].startswith("#") else title
        body = "\n".join(lines[1:] if lines[0].startswith("#") else lines).strip()
        if not body:
            continue

        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        buffer = ""
        part = 0
        for para in paragraphs:
            if buffer and len(buffer) + len(para) + 2 > max_chars:
                part += 1
                digest = hashlib.sha256(f"{doc_id}:{heading}:{part}:{buffer}".encode()).hexdigest()[:10]
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{doc_id}-{digest}",
                        doc_id=doc_id,
                        title=title,
                        industry=industry,
                        service=service,
                        acl_group=acl_group,
                        heading=heading,
                        content=f"[{heading}] {buffer}",
                        metadata={"part": str(part), "source": doc_id},
                    )
                )
                buffer = para
            else:
                buffer = f"{buffer}\n\n{para}".strip()

        if buffer:
            part += 1
            digest = hashlib.sha256(f"{doc_id}:{heading}:{part}:{buffer}".encode()).hexdigest()[:10]
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{doc_id}-{digest}",
                    doc_id=doc_id,
                    title=title,
                    industry=industry,
                    service=service,
                    acl_group=acl_group,
                    heading=heading,
                    content=f"[{heading}] {buffer}",
                    metadata={"part": str(part), "source": doc_id},
                )
            )
    return chunks
