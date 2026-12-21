"""Text utilities: file parsing, metadata, chunking, sentences, tokens."""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

STOPWORDS = set("""
a about above after again against all also am an and any are as at be because been before being below between both
but by can could did do does doing down during each few for from further had has have having he her here hers him his
how i if in into is it its itself just me more most my no nor not now of off on once only or other our ours out over
own same she should so some such than that the their theirs them then there these they this those through to too under
until up very was we were what when where which while who whom why will with would you your yours yourself shall may
might must us via per within without across upon get got let lets also however therefore thus etc e.g i.e vs one two
new use used using make made need needs needed like still yet well much many any every next last week month year day
""".split())

SUPPORTED_EXTENSIONS = {".txt", ".md", ".markdown", ".pdf", ".docx", ".html", ".htm", ".csv", ".json", ".log", ".eml", ".vtt", ".srt"}


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def norm_space(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text).strip()


# ---------------------------------------------------------------- parsing

def parse_file(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return _reflow_pdf("\n".join((p.extract_text() or "") for p in reader.pages))
    if name.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(data))
        parts = []
        for p in d.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            if style.startswith("heading"):
                level = re.sub(r"\D", "", style) or "2"
                parts.append("#" * min(int(level), 4) + " " + t)
            else:
                parts.append(t)
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n\n".join(parts)
    if name.endswith(".eml"):
        return _parse_email(data)
    text = data.decode("utf-8", errors="replace")
    if name.endswith((".html", ".htm")):
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
        text = re.sub(r"(?i)<br\s*/?>|</p>|</h\d>|</li>", "\n", text)
        text = re.sub(r"<[^>]+>", " ", text)
    if name.endswith((".vtt", ".srt")):
        text = _parse_captions(text)
    return text


_HEADER_RX = re.compile(r"^(title|type|kind|project|team|authors?|attendees|participants|date|visibility|from|to|subject)\s*:", re.I)


def _reflow_pdf(text: str) -> str:
    """PDF text is hard-wrapped: re-join broken sentences and mark short title lines as headings."""
    lines = [ln.rstrip() for ln in text.replace("\r", "").split("\n")]
    out: list[str] = []
    for ln in lines:
        st = ln.strip()
        if not st:
            if out and out[-1] != "":
                out.append("")
            continue
        prev = out[-1] if out else ""
        if prev and prev != "" and not prev.startswith("#") and not _HEADER_RX.match(prev) \
                and not re.search(r"[.!?:;]$", prev) and (st[0].islower() or st[0].isdigit() or st[0] in "($%,"):
            out[-1] = prev + " " + st
        else:
            out.append(st)
    # short line without end punctuation, between complete sentences -> heading
    res = []
    for i, ln in enumerate(out):
        nxt = out[i + 1] if i + 1 < len(out) else ""
        prev = res[-1] if res else ""
        if (ln and len(ln) < 60 and not re.search(r"[.!?:;,]$", ln) and not _HEADER_RX.match(ln) and ln[0].isupper()
                and nxt and nxt[0].isupper() and (not prev or prev == "" or re.search(r"[.!?]$", prev) or _HEADER_RX.match(prev))
                and len(ln.split()) <= 8):
            if res and res[-1] != "":
                res.append("")
            res.append("## " + ln)
        else:
            res.append(ln)
    return "\n".join(res).strip()


def _parse_captions(text: str) -> str:
    """WebVTT / SRT -> 'Speaker: line' transcript. A leading NOTE block may carry 'Key: value' metadata."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"(?m)^\d+\s*$|^[\d:.,]+ --> [\d:.,]+.*$|^WEBVTT.*$|^NOTE\s*$", "", text)
    text = re.sub(r"<v(?:\.[\w.-]+)?\s+([^>]+)>", r"\1: ", text)   # <v Lena Fischer>text -> Lena Fischer: text
    text = re.sub(r"</?[a-z][^>]*>", "", text)
    lines = [ln.strip() for ln in text.split("\n")]
    out: list[str] = []
    for ln in lines:
        if not ln:
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(ln)
    # cues are separated by blank lines; join them into one line per utterance, keep the header block separate
    result, header_done = [], False
    for ln in out:
        if not header_done:
            result.append(ln)
            if ln == "" and any(":" in x for x in result):
                header_done = True
            continue
        if ln:
            result.append(ln)
    return "\n".join(result).strip()


def _parse_email(data: bytes) -> str:
    """RFC 822 message -> 'From/To/Subject/Date' header lines + plain-text body."""
    from email import policy
    from email.parser import BytesParser
    from email.utils import parsedate_to_datetime

    msg = BytesParser(policy=policy.default).parsebytes(data)
    date = ""
    if msg["date"]:
        try:
            date = parsedate_to_datetime(str(msg["date"])).date().isoformat()
        except (TypeError, ValueError):
            date = ""
    part = msg.get_body(preferencelist=("plain", "html"))
    body = part.get_content() if part is not None else ""
    if part is not None and part.get_content_type() == "text/html":
        body = re.sub(r"<[^>]+>", " ", body)
    headers = [f"From: {msg['from'] or ''}", f"To: {msg['to'] or ''}", f"Subject: {msg['subject'] or ''}"]
    if date:
        headers.append(f"Date: {date}")
    for h, key in (("X-Project", "Project"), ("X-Team", "Team"), ("X-Visibility", "Visibility")):
        if msg[h]:
            headers.append(f"{key}: {msg[h]}")
    return "\n".join(headers) + "\n\n" + body.strip()


# ---------------------------------------------------------------- metadata

@dataclass
class Meta:
    title: str = ""
    kind: str = ""
    project: str = ""
    team: str = ""
    authors: str = ""
    doc_date: str = ""
    visibility: str = ""
    extra: dict = field(default_factory=dict)


_FM_KEYS = {"title": "title", "type": "kind", "kind": "kind", "project": "project", "team": "team",
            "author": "authors", "authors": "authors", "attendees": "authors", "participants": "authors",
            "date": "doc_date", "visibility": "visibility", "from": "authors"}


def parse_date(value: str) -> str:
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%Y-%m"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    m = re.search(r"(20\d\d|19\d\d)-(\d\d)-(\d\d)", value)
    if m:
        return m.group(0)
    return ""


def extract_metadata(text: str, filename: str = "") -> tuple[Meta, str]:
    """Reads YAML-ish front matter (--- ... ---) or leading 'Key: value' header lines."""
    meta = Meta()
    body = text.replace("\r\n", "\n")
    m = re.match(r"^\s*---\n(.*?)\n---\n", body, re.S)
    header_lines: list[str] = []
    if m:
        header_lines = m.group(1).splitlines()
        body = body[m.end():]
    else:
        lines = body.split("\n")
        i = 0
        while i < min(len(lines), 12):
            ln = lines[i].strip()
            if re.match(r"^(title|type|kind|project|team|authors?|attendees|participants|date|visibility|from|to|subject)\s*:", ln, re.I):
                header_lines.append(ln)
                i += 1
            elif not ln and header_lines:
                i += 1
                # documents that put a blank line between header lines (e.g. Word paragraphs)
                nxt = next((x.strip() for x in lines[i:i + 2] if x.strip()), "")
                if not _HEADER_RX.match(nxt):
                    break
            elif not ln:
                i += 1
            else:
                break
        if header_lines:
            body = "\n".join(lines[i:])
    for ln in header_lines:
        if ":" not in ln:
            continue
        k, _, v = ln.partition(":")
        k = k.strip().lower()
        v = v.strip().strip('"')
        if k == "subject" and not meta.title:
            meta.title = v
            continue
        attr = _FM_KEYS.get(k)
        if attr:
            if attr == "doc_date":
                v = parse_date(v) or v
            setattr(meta, attr, v)
        else:
            meta.extra[k] = v
    if not meta.title:
        h = re.search(r"(?m)^#\s+(.+)$", body)
        if h:
            meta.title = h.group(1).strip()
        elif filename:
            meta.title = re.sub(r"[_-]+", " ", filename.rsplit(".", 1)[0]).strip().title()
        else:
            first = body.strip().split("\n", 1)[0]
            meta.title = first[:80] or "Untitled note"
    if not meta.doc_date:
        d = re.search(r"\b(20\d\d-\d\d-\d\d)\b", body[:2000])
        if d:
            meta.doc_date = d.group(1)
    if not meta.kind:
        header_keys = {ln.partition(":")[0].strip().lower() for ln in header_lines}
        meta.kind = "email" if {"from", "to", "subject"} & header_keys else guess_kind(meta.title + " " + filename, body)
    return meta, body.strip()


def guess_kind(title: str, body: str) -> str:
    t = title.lower()
    head = body[:1500].lower()
    if re.search(r"incident|postmortem|post-mortem|outage|rca\b", t):
        return "incident"
    if re.search(r"meeting|standup|sync|retro|minutes|transcript", t) or re.search(r"(?m)^\s*[A-Z][a-z]+( [A-Z][a-z]+)?:\s", body[:1500]) and "attendees" in head:
        return "meeting"
    if re.search(r"^(re:|fwd:)|email", t) or re.search(r"(?m)^(from|to|subject):", head):
        return "email"
    if re.search(r"report|review|analysis|quarterly|q\d", t):
        return "report"
    if re.search(r"design|rfc|spec|adr|architecture|proposal", t):
        return "document"
    return "note"


def series_key(title: str) -> str:
    """Stable key used to recognise new versions of the same document."""
    t = title.lower()
    t = re.sub(r"\b(v|version|rev)\s*\d+(\.\d+)*\b", " ", t)
    t = re.sub(r"\b(draft|final|updated|update|revised)\b", " ", t)
    t = re.sub(r"\(.*?\)", " ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


# ---------------------------------------------------------------- chunking

@dataclass
class Chunk:
    ordinal: int
    heading: str
    text: str


def chunk_text(body: str, target: int = 900, overlap_sentences: int = 1) -> list[Chunk]:
    """Splits on markdown headings, then packs paragraphs up to ~target chars.
    Overlaps by one sentence so facts spanning a boundary remain retrievable."""
    sections: list[tuple[str, str]] = []
    current_heading = ""
    buf: list[str] = []
    for line in body.split("\n"):
        h = re.match(r"^#{1,6}\s+(.+)$", line.strip())
        if h:
            if "".join(buf).strip():
                sections.append((current_heading, "\n".join(buf).strip()))
            buf = []
            current_heading = h.group(1).strip()
        else:
            buf.append(line)
    if "".join(buf).strip():
        sections.append((current_heading, "\n".join(buf).strip()))

    chunks: list[Chunk] = []
    for heading, text in sections:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        pieces: list[str] = []
        for p in paras:
            if len(p) <= target * 1.3:
                pieces.append(p)
            else:  # very long paragraph: split by sentences
                cur = ""
                for s in split_sentences(p):
                    if len(cur) + len(s) > target and cur:
                        pieces.append(cur.strip())
                        cur = ""
                    cur += " " + s
                if cur.strip():
                    pieces.append(cur.strip())
        cur = ""
        for piece in pieces:
            if cur and len(cur) + len(piece) > target:
                chunks.append(Chunk(len(chunks), heading, cur.strip()))
                tail = split_sentences(cur)[-overlap_sentences:] if overlap_sentences else []
                tail_text = " ".join(tail)
                cur = (tail_text + "\n\n" if tail_text and len(tail_text) < 300 else "") + piece
            else:
                cur = (cur + "\n\n" + piece) if cur else piece
        if cur.strip():
            chunks.append(Chunk(len(chunks), heading, cur.strip()))
    return chunks


_ABBREV = r"(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\bMr)(?<!\bDr)(?<!\bMs)(?<!\betc)"


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s*\n\s*[-*•]\s+", "\n", text)  # bullets become line breaks
    parts: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        for s in re.split(_ABBREV + r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", line):
            s = s.strip()
            if s:
                parts.append(s)
    return parts


# ---------------------------------------------------------------- tokens

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_+#.\-]*[A-Za-z0-9+#]|[A-Za-z]|\d+(?:\.\d+)?")


def tokenize(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def stem(word: str) -> str:
    """Very small suffix stripper; good enough for overlap signals."""
    for suf in ("ations", "ation", "ingly", "ings", "ing", "edly", "ies", "ied", "es", "ed", "ly", "s"):
        if len(word) > len(suf) + 3 and word.endswith(suf):
            return word[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
    return word


def keywords(text: str) -> set[str]:
    return {stem(w) for w in tokenize(text) if w not in STOPWORDS and len(w) > 2 and not w.isdigit()}


def fts_query(text: str, max_terms: int = 24) -> str:
    """Builds a safe OR query for FTS5 from free text."""
    seen: list[str] = []
    for w in tokenize(text):
        w = re.sub(r"[^a-z0-9]", "", w)
        if len(w) < 2 or w in STOPWORDS or w in seen:
            continue
        seen.append(w)
        if len(seen) >= max_terms:
            break
    return " OR ".join(f'"{w}"' for w in seen)


def today() -> str:
    return date.today().isoformat()


def days_between(a: str, b: str) -> int | None:
    try:
        return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)
    except (ValueError, TypeError):
        return None


def fuzzy_contains(haystack: str, needle: str, threshold: float = 0.8) -> float:
    """Returns how much of `needle` appears verbatim-ish in `haystack` (0..1).
    Used to verify that model-supplied quotes really exist in the source."""
    if not needle.strip():
        return 0.0
    h = " ".join(tokenize(haystack))
    n = " ".join(tokenize(needle))
    if not n:
        return 0.0
    if n in h:
        return 1.0
    ntoks = n.split()
    if len(ntoks) < 3:
        return 1.0 if all(t in h.split() for t in ntoks) else 0.0
    # share of needle trigrams found in haystack
    grams = {" ".join(ntoks[i:i + 3]) for i in range(len(ntoks) - 2)}
    htoks = h.split()
    hgrams = {" ".join(htoks[i:i + 3]) for i in range(len(htoks) - 2)}
    return len(grams & hgrams) / max(1, len(grams))
