"""Knowledge-unit and entity extraction.

Two extractors share one output format:
* HeuristicExtractor — rule based, free, always available.
* LLM extraction — one compact call per document. Every unit the model
  returns must carry a verbatim quote that is verified against the source text;
  unverifiable units are discarded (anti-hallucination gate).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from .llm import LLMClient, LLMUnavailable
from .text import STOPWORDS, Chunk, fuzzy_contains, keywords, split_sentences, tokenize

log = logging.getLogger("nova.extract")

MEMORY_TYPES = ("decision", "issue", "solution", "lesson", "action", "event", "fact")


@dataclass
class Unit:
    type: str
    title: str
    statement: str
    evidence: str
    rationale: str = ""
    chunk_ordinal: int | None = None
    mem_date: str = ""
    confidence: float = 0.6
    origin: str = "heuristic"


@dataclass
class Extraction:
    summary: str
    units: list[Unit]
    entities: dict[str, str] = field(default_factory=dict)  # name -> type
    origin: str = "heuristic"


# ------------------------------------------------------------------ rules

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("solution", re.compile(r"\b(fix(es)?\b|(we|was|were|been|is|got|they|team) fixed\b|fixed (it|this|that|the issue|by)\b|resolved|resolution|solution|workaround|mitigat\w*|solved|patch(ed)?|we (added|switched|changed|replaced|introduced)|now handles?)", re.I)),
    ("lesson", re.compile(r"\b(lessons? learn\w*|learned that|in hindsight|next time|takeaway|should have|we recommend|recommend\w*|best practice|never (again|trust|hold|use)|always use|must use)", re.I)),
    ("decision", re.compile(r"\b(decided|decision|agreed|we will (use|adopt|move|migrate|switch|standardi[sz]e|keep|drop)|approved|chose|chosen|selected|going with|will adopt|standardi[sz]e on|switch(ed)? to|moving to|migrate to|sign[- ]off|rejected|deprecat\w*|policy is|is now required|must now|is raised to|is lowered to|considering|propos(e|ed|al|ing) (to|that|we)|i propose|we should (use|adopt|move|switch|migrate)|would like (us )?to (use|adopt|switch|move|migrate)|suggest (that )?we (use|adopt|move|switch|migrate|sign up|go with))", re.I)),
    ("issue", re.compile(r"\b(issue|bug|problem|incident|outage|fail(ure|s|ed|ing)?|errors?|spikes?|timeouts?|time[- ]outs?|timing out|times out|leak\w*|crash\w*|degrad\w*|blocker|blocking|bottleneck|regression|exhaust\w*|stall\w*|broken|unstable|dropp(ed|ing)|slow(er|ness)?|freez\w*|froze|maxed out|overload\w*|saturat\w*|stuck|hangs?|delayed|lost|overwritten|thundering herd|reconnect storm|retry storm|kept retrying|went down|was down|duplicat\w*|backlog|piled up|in a loop|root[- ]cause|caused by|the cause|turned out|5\d\d)\b", re.I)),
    ("action", re.compile(r"\b(action items?|todo|to-do|will (send|prepare|draft|follow up|schedule|investigate|write|share|add|create|implement|document|update|set up|request|keep)|owner\s*:|due\s*:|by (monday|tuesday|wednesday|thursday|friday|eod|end of))", re.I)),
    ("event", re.compile(r"\b(launched|released|shipped|kicked off|went live|go-live|milestone|completed|onboarded|signed (a|the) contract|deadline|target is)", re.I)),
    ("fact", re.compile(r"\b(must|is required|are required|required for|mandatory|optional for|at least \d+|no longer required|per (customer|user|key|month|year)|limit is|costs? \d|\d+ percent)", re.I)),
]

HEADING_TYPES = [
    (re.compile(r"decision", re.I), "decision"),
    (re.compile(r"resolution|fix|solution|remediation|what we changed", re.I), "solution"),
    (re.compile(r"root cause|what went wrong|symptom|impact|what happened|problem|issue", re.I), "issue"),
    (re.compile(r"lesson|takeaway|learn", re.I), "lesson"),
    (re.compile(r"action item|next step|todo", re.I), "action"),
    (re.compile(r"rationale|recommendation", re.I), "lesson"),
]
STRONG = ("decision", "solution", "lesson")
LABELS = {"decision": "decision", "decisions": "decision", "action": "action", "action item": "action", "issue": "issue",
          "problem": "issue", "lesson": "lesson", "lesson learned": "lesson", "lessons learned": "lesson", "resolution": "solution",
          "fix": "solution", "solution": "solution", "root cause": "issue", "risk": "issue", "note": None, "update": None,
          "proposal": "decision", "question": None, "answer": None, "agreed": "decision", "approved": "decision"}
SPEAKER = re.compile(r"^\s*(?:\*\*)?([A-Z][a-z]+(?: [A-Z][a-z]+)?)(?:\*\*)?\s*:\s+")

RATIONALE = re.compile(r"\b(because|since|due to|so that|in order to|the reason|reasoning|rationale|as it|given that|which means)\b", re.I)

TECH_TERMS = {
    "postgres", "postgresql", "mysql", "redis", "kafka", "rabbitmq", "kubernetes", "k8s", "docker", "aws", "gcp", "azure",
    "s3", "lambda", "terraform", "grafana", "prometheus", "datadog", "react", "vue", "angular", "node", "node.js", "python",
    "go", "golang", "java", "rust", "typescript", "graphql", "grpc", "rest", "nginx", "envoy", "istio", "elasticsearch",
    "opensearch", "mongodb", "dynamodb", "snowflake", "bigquery", "airflow", "spark", "pgbouncer", "jenkins", "github actions",
    "sentry", "okta", "sso", "oauth", "jwt", "websocket", "websockets", "mqtt", "cdn", "cloudflare", "stripe", "salesforce",
    "jira", "confluence", "slack", "hikaricp", "celery", "fastapi", "django", "flask", "spring", "openai", "llm", "ota",
    "firmware", "linux", "android", "ios", "sqlite", "kibana", "pagerduty", "vault", "helm", "argocd", "ci/cd",
}

NOT_ENTITIES = {
    "the", "we", "our", "this", "that", "it", "they", "i", "a", "an", "and", "but", "so", "if", "also", "next", "action",
    "decision", "decisions", "summary", "notes", "attendees", "agenda", "update", "status", "background", "context",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
    "december", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "q1", "q2", "q3", "q4",
    "yes", "no", "ok", "thanks", "hi", "hello", "re", "fwd", "subject", "from", "to", "date", "owner", "due", "team",
    "root cause", "lessons learned", "action items", "impact", "timeline", "resolution", "problem", "issue", "risk",
    "after", "before", "during", "when", "then", "because", "however", "for", "with", "all", "any", "each", "both",
    "please", "note", "todo", "done", "open", "closed", "high", "low", "medium", "p1", "p2", "p0", "eod", "tbd", "n/a",
}


def _title(sentence: str, max_words: int = 10) -> str:
    s = re.sub(r"^\W+|\s+", " ", sentence).strip()
    s = re.sub(r"^(decision|issue|lesson|action|resolution|root cause|fix|note)\s*[:\-–]\s*", "", s, flags=re.I)
    words = s.split()
    t = " ".join(words[:max_words])
    t = t[:1].upper() + t[1:]
    t = t.rstrip(".,;:")
    return (t + "…") if len(words) > max_words else t


def classify_sentence(sentence: str, heading: str = "", label: str | None = None) -> str | None:
    if len(sentence) < 25 or len(sentence) > 600:
        return None
    if label:
        return label
    by_pattern = next((typ for typ, rx in PATTERNS if rx.search(sentence)), None)
    by_heading = next((typ for rx, typ in HEADING_TYPES if heading and rx.search(heading)), None)
    if by_pattern in STRONG:
        return by_pattern
    return by_heading or by_pattern


def strip_label(sentence: str) -> tuple[str, str | None]:
    """Removes a leading 'Speaker:' or 'Decision:' prefix; label words set the type."""
    m = SPEAKER.match(sentence)
    if not m:
        return sentence, None
    word = m.group(1).lower()
    rest = sentence[m.end():]
    if word in LABELS:
        return rest, LABELS[word]
    return rest, None


class HeuristicExtractor:
    max_units = 30

    def extract(self, body: str, chunks: list[Chunk], meta_people: list[str], project: str) -> Extraction:
        units: list[Unit] = []
        seen: set[frozenset] = set()
        for ch in chunks:
            sents = split_sentences(ch.text)
            for i, s in enumerate(sents):
                s_clean, label = strip_label(s)
                s_clean = re.sub(r"^[-*•]\s*", "", s_clean)
                s2, label2 = strip_label(s_clean)  # "Priya: Decision: ..."
                if label2:
                    s_clean, label = s2, label2
                typ = classify_sentence(s_clean, ch.heading, label)
                if not typ:
                    continue
                kw = frozenset(keywords(s_clean))
                if len(kw) < 3 or any(len(kw & k) / max(1, len(kw | k)) > 0.7 for k in seen):
                    continue
                seen.add(kw)
                rationale = ""
                if RATIONALE.search(s_clean):
                    m = RATIONALE.search(s_clean)
                    rationale = s_clean[m.start():].strip()
                elif i + 1 < len(sents) and RATIONALE.search(sents[i + 1]) and typ in ("decision", "solution"):
                    rationale = sents[i + 1].strip()
                conf = 0.55 + (0.15 if ch.heading and any(rx.search(ch.heading) for rx, _ in HEADING_TYPES) else 0) + (0.1 if rationale else 0)
                stmt = s_clean.strip()
                stmt = stmt[:1].upper() + stmt[1:]
                units.append(Unit(typ, _title(s_clean), stmt, s.strip(), rationale, ch.ordinal, confidence=round(min(conf, 0.85), 2)))
        # keep the strongest units, preferring scarce, high-value types
        order = {"decision": 0, "solution": 1, "lesson": 2, "issue": 3, "event": 4, "action": 5, "fact": 6}
        units.sort(key=lambda u: (order.get(u.type, 9), -u.confidence))
        units = units[: self.max_units]
        units.sort(key=lambda u: (u.chunk_ordinal or 0))
        summary = summarize(body)
        return Extraction(summary, units, extract_entities(body, meta_people, project), "heuristic")


def summarize(body: str, n: int = 2) -> str:
    sents = [s for s in split_sentences(re.sub(r"(?m)^#+\s.*$", "", body)) if len(s) > 40 and not s.endswith(":")]
    return " ".join(sents[:n])[:400]


def extract_entities(body: str, people: list[str], project: str) -> dict[str, str]:
    ents: dict[str, str] = {}
    for p in people:
        p = p.strip()
        if 2 < len(p) < 40:
            ents[p] = "person"
    if project:
        ents[project] = "project"
    # speakers in transcripts: "Name:" at line start
    for m in re.finditer(r"(?m)^\s*(?:\*\*)?([A-Z][a-z]+(?: [A-Z][a-z]+)?)(?:\*\*)?\s*:\s", body):
        name = m.group(1)
        if name.lower() not in NOT_ENTITIES:
            ents.setdefault(name, "person")
    for m in re.finditer(r"\b(?:Project|project)\s+([A-Z][A-Za-z0-9]+)", body):
        ents.setdefault(m.group(1), "project")
    for m in re.finditer(r"\b([A-Z][a-z]+ (?:team|Team|squad|Squad))\b", body):
        ents.setdefault(m.group(1).title(), "team")
    lower = body.lower()
    for term in TECH_TERMS:
        if re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", lower):
            # keep the original casing from the text
            m = re.search(r"(?i)(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", body)
            name = m.group(0) if m else term
            if term in ("go", "rest", "node", "sso", "cdn") and not re.search(r"\b(Go|REST|Node|SSO|CDN)\b", body):
                continue
            ents.setdefault(name if not name.islower() else name.capitalize() if len(name) > 3 else name.upper(), "technology")
    # Capitalised multi-word phrases / CamelCase identifiers, counted
    counts: dict[str, int] = {}
    for m in re.finditer(r"\b([A-Z][a-zA-Z0-9]+(?:[ -][A-Z][a-zA-Z0-9]+){0,3})\b", body):
        phrase = m.group(1).strip()
        first = phrase.split()[0].lower()
        if phrase.lower() in NOT_ENTITIES or first in STOPWORDS or first in NOT_ENTITIES or len(phrase) < 3:
            continue
        # skip sentence-initial single common words
        start = m.start()
        prev = body[max(0, start - 2):start]
        if " " not in phrase and (start == 0 or re.search(r"[.!?\n:]\s?$", prev) or prev.endswith("\n")) and not re.search(r"[A-Z].*[A-Z]|\d", phrase):
            continue
        counts[phrase] = counts.get(phrase, 0) + 1
    for phrase, c in counts.items():
        if c >= 2 or re.search(r"[a-z][A-Z]|[A-Z]{2,}|\d", phrase):
            if phrase not in ents:
                ents[phrase] = "technology" if re.search(r"[a-z][A-Z]|[A-Z]{2,}|\d", phrase) and " " not in phrase else "topic"
    # speakers are often first names only: map "Ravi" to "Ravi Shah" when unambiguous
    full = [n for n, t in ents.items() if t == "person" and " " in n]
    for name in [n for n, t in ents.items() if t == "person" and " " not in n]:
        matches = [f for f in full if f.split()[0].lower() == name.lower()]
        if len(matches) == 1:
            ents.pop(name)
    # merge case variants
    out: dict[str, str] = {}
    lower_seen: dict[str, str] = {}
    priority = {"person": 0, "project": 1, "team": 2, "technology": 3, "org": 4, "topic": 5}
    for name, typ in ents.items():
        key = name.lower()
        if key in lower_seen:
            prev = lower_seen[key]
            if priority[typ] < priority[out[prev]]:
                out[prev] = typ
            continue
        lower_seen[key] = name
        out[name] = typ
    return dict(list(out.items())[:60])


# ------------------------------------------------------------------ LLM

EXTRACT_SYSTEM = """You extract organizational memory from a document. Output JSON only:
{"summary": "<=2 sentences",
 "units": [{"type": "decision|issue|solution|lesson|action|event|fact",
            "title": "<=10 words",
            "statement": "one self-contained sentence, name the system/project",
            "rationale": "why (from the text) or empty",
            "quote": "EXACT verbatim span copied from the document that supports it"}],
 "entities": [{"name": "...", "type": "person|project|team|technology|org|topic"}]}
Rules: use only facts in the document; every unit needs an exact quote; at most 14 units, prefer decisions (with reasons), problems, their solutions and lessons; no speculation."""


def llm_extract(llm: LLMClient, title: str, body: str, chunks: list[Chunk], max_chars: int = 14000) -> Extraction | None:
    doc = body if len(body) <= max_chars else body[: max_chars] + "\n[...truncated]"
    try:
        res = llm.complete([{"role": "system", "content": EXTRACT_SYSTEM},
                            {"role": "user", "content": f"TITLE: {title}\n\nDOCUMENT:\n{doc}"}],
                           purpose="extract", max_tokens=1400, json_mode=True, temperature=0.0)
    except (LLMUnavailable, ValueError) as e:
        log.info("LLM extraction skipped: %s", e)
        return None
    data = res.data or {}
    units: list[Unit] = []
    for u in data.get("units", [])[:20]:
        typ = str(u.get("type", "")).lower().strip()
        quote = str(u.get("quote", "")).strip()
        statement = str(u.get("statement", "")).strip()
        if typ not in MEMORY_TYPES or not quote or not statement:
            continue
        support = fuzzy_contains(body, quote)
        if support < 0.6:  # quote not found in the document -> reject
            continue
        best, best_score = None, 0.0
        for ch in chunks:
            sc = fuzzy_contains(ch.text, quote)
            if sc > best_score:
                best, best_score = ch.ordinal, sc
        units.append(Unit(typ, str(u.get("title") or _title(statement))[:120], statement[:600], quote[:600],
                          str(u.get("rationale") or "")[:500], best, confidence=round(0.7 + 0.25 * support, 2), origin="llm"))
    ents = {}
    for e in data.get("entities", [])[:60]:
        name = str(e.get("name", "")).strip()
        typ = str(e.get("type", "topic")).lower()
        if name and len(name) < 60 and name.lower() in body.lower():
            ents[name] = typ if typ in ("person", "project", "team", "technology", "org", "topic") else "topic"
    if not units:
        return None
    return Extraction(str(data.get("summary", ""))[:500], units, ents, "llm")


def words_overlap(a: str, b: str) -> float:
    ka, kb = keywords(a), keywords(b)
    return len(ka & kb) / max(1, min(len(ka), len(kb)))


__all__ = ["HeuristicExtractor", "llm_extract", "Extraction", "Unit", "MEMORY_TYPES", "tokenize", "words_overlap"]
