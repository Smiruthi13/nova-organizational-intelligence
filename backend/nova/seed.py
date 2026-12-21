"""Loads the fictional 'Altair Logistics' sample organisation.

Files of every supported type are parsed first and ingested in document-date
order, so forgotten-knowledge discovery sees history the way it happened.
"""
from __future__ import annotations

import mimetypes
from pathlib import Path

from .config import ROOT
from .text import SUPPORTED_EXTENSIONS, extract_metadata, parse_file

SAMPLE_DIR = ROOT / "sample_data" / "altair"


def sample_files(directory: Path = SAMPLE_DIR) -> list[tuple[str, Path, str, bytes]]:
    items = []
    for f in sorted(Path(directory).iterdir()):
        if f.suffix.lower() not in SUPPORTED_EXTENSIONS or not f.is_file():
            continue
        data = f.read_bytes()
        text = parse_file(f.name, data)
        meta, _ = extract_metadata(text, f.name)
        items.append((meta.doc_date or "9999", f, text, data))
    items.sort(key=lambda x: (x[0], x[1].name))
    return [(d, f, t, b) for d, f, t, b in items]


def seed(nova, use_llm: bool | None = None, directory: Path = SAMPLE_DIR, keep_originals: bool = True) -> list[dict]:
    results = []
    for _, f, text, data in sample_files(directory):
        binary = f.suffix.lower() in (".pdf", ".docx", ".eml")
        results.append(nova.ingest(text, filename=f.name, use_llm=use_llm,
                                   original=data if (keep_originals and binary) else None,
                                   content_type=mimetypes.guess_type(f.name)[0] or ""))
    return results
