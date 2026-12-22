"""Grounded question answering with server-side citation verification.

Flow: follow-up resolution -> hybrid retrieval -> relevance gate (abstain when
memory has nothing) -> LLM answer as JSON with [S#] citations and verbatim
quotes -> every quote is checked against the cited passage -> grounding score.
Without an LLM (or when the budget is used up) an extractive answer is built
from the best-matching sentences, still fully cited.
"""
from __future__ import annotations

import json
import logging
import re
import time

from . import discovery
from .llm import LLMUnavailable
from .extract import RATIONALE, classify_sentence, strip_label
from .retrieval import HOW_RX, WHY_RX, Scope, search_chunks, search_memories
from .text import fuzzy_contains, keywords, split_sentences

log = logging.getLogger("nova.answer")

FOLLOWUP_RX = re.compile(r"^(and|but|also|what about|how about|why|so|then|ok|okay)\b|\b(it|its|that|this|they|them|those|these|he|she|their)\b", re.I)

ANSWER_SYSTEM = """You are NOVA, an organizational memory assistant. Answer ONLY from the numbered sources.
Return JSON: {"answer": "markdown, concise, cite every claim like [S1] or [S2][S3]",
"citations": [{"id": "S1", "quote": "exact short verbatim span from S1 supporting the answer"}],
"confidence": "high|medium|low", "insufficient": false, "follow_ups": ["<=2 short follow-up questions"]}
Rules: never invent facts, names, numbers or dates; if sources disagree, say so and prefer the newer one, naming both;
mention when a source is superseded; if the sources do not answer the question set "insufficient": true and say what is missing."""


def resolve_followup(question: str, history: list[dict]) -> tuple[str, str]:
    """Returns (retrieval_query, extra_terms). Short or pronoun-led follow-ups
    inherit keywords from the previous user turn; no LLM call needed."""
    prev = [m for m in history if m["role"] == "user"]
    if not prev:
        return question, ""
    words = len(question.split())
    if words <= 7 or FOLLOWUP_RX.search(question):
        last = prev[-1]["content"]
        extra = " ".join(sorted(keywords(last) - keywords(question)))[:200]
        return question, extra
    return question, ""


def gate(nova, passages: list[dict]) -> tuple[bool, float]:
    """Relevance gate: abstain unless retrieval found semantically close or
    lexically overlapping passages. Returns (relevant, top cosine)."""
    top_cos = max((p["cos"] for p in passages), default=0.0)
    lexical_hits = sum(1 for p in passages if p["lexical"] and p["overlap"] >= 0.34)
    return bool(passages) and (top_cos >= _cos_threshold(nova) or lexical_hits >= 1), top_cos


def ask(nova, question: str, scope: Scope, conversation_id: int | None = None, mode: str = "auto",
        persist: bool = True, client_id: str = "") -> dict:
    t0 = time.perf_counter()
    question = question.strip()
    if conversation_id and not nova.db.scalar("SELECT id FROM conversations WHERE id=? AND client_id=?", (conversation_id, client_id)):
        conversation_id = None  # stale id from the client: start a fresh conversation
    if conversation_id:
        history = nova.db.all("SELECT role, content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 6",
                              (conversation_id,))[::-1]
    else:
        history = []
    query, extra = resolve_followup(question, history)
    passages = search_chunks(nova, query, scope, k=6, extra_terms=extra)
    memories = search_memories(nova, query + " " + extra, scope, k=5)

    relevant, top_cos = gate(nova, passages)

    result: dict
    if not relevant:
        result = {"answer": "I could not find anything in organizational memory that answers this. "
                            "It may be a knowledge gap — consider adding a document that covers it.",
                  "citations": [], "sources": [], "confidence": "none", "insufficient": True,
                  "method": "abstain", "grounding": 0.0, "follow_ups": []}
    else:
        use_llm = mode != "extractive" and nova.llm.available()
        result = None
        if use_llm:
            try:
                result = _llm_answer(nova, question, history, passages)
            except (LLMUnavailable, ValueError) as e:
                result = _extractive_answer(question + " " + extra, passages, nova)
                log.warning("AI answer unavailable, using extractive answer: %s", str(e)[:200])
                result["notice"] = "AI answer is temporarily unavailable; showing an answer built directly from your sources."
        if result is None:
            result = _extractive_answer(question + " " + extra, passages, nova)

    # proactive: related forgotten knowledge not already in the answer
    used_sources = {p["source_id"] for p in passages}
    result["forgotten"] = discovery.radar(nova, question, scope, persist=False, exclude_sources=used_sources, limit=2,
                                         threshold=discovery.ANSWER_THRESHOLD) if relevant else []
    result["memories"] = memories
    result["retrieval"] = {"query": query, "expanded_with": extra, "top_cos": round(top_cos, 3),
                           "passages": len(passages), "scope": scope.__dict__}
    result["latency_ms"] = int((time.perf_counter() - t0) * 1000)

    if not persist:
        return result
    # persist conversation + analytics
    with nova.db.tx() as c:
        if not conversation_id:
            conversation_id = c.insert("INSERT INTO conversations(title, client_id) VALUES (?,?)", (question[:80], client_id))
        c.execute("INSERT INTO messages(conversation_id, role, content) VALUES (?,?,?)", (conversation_id, "user", question))
        c.execute("INSERT INTO messages(conversation_id, role, content, payload) VALUES (?,?,?,?)",
                  (conversation_id, "assistant", result["answer"], json.dumps(result, default=str)))
        c.execute("INSERT INTO query_log(query, mode, top_score, answered, grounding, latency_ms) VALUES (?,?,?,?,?,?)",
                  (question, result.get("method", ""), top_cos, int(not result.get("insufficient")), result.get("grounding", 0),
                   result["latency_ms"]))
    cited_sources = {s["source_id"] for s in result.get("sources", []) if s.get("cited")}
    if cited_sources:
        ids = [r["id"] for r in nova.db.all(
            f"SELECT id FROM memories WHERE source_id IN ({','.join('?' * len(cited_sources))})", list(cited_sources))]
        nova.touch_memories(ids)
    result["conversation_id"] = conversation_id
    return result


def _cos_threshold(nova) -> float:
    # hashing vectors have lower absolute similarities than neural ones
    return 0.18 if nova.embedder.name.startswith("hashing") else 0.64


def _source_entries(passages: list[dict]) -> list[dict]:
    return [{"ref": f"S{i + 1}", "chunk_id": p["chunk_id"], "source_id": p["source_id"], "title": p["title"],
             "kind": p["kind"], "project": p["project"], "date": p["date"], "version": p["version"],
             "superseded": p["superseded"], "heading": p["heading"], "text": p["text"], "score": p["score"],
             "cos": p["cos"], "cited": False} for i, p in enumerate(passages)]


ACTION_RX = re.compile(r"\b(will (send|prepare|draft|follow up|schedule|write|share|add|create|implement|document|update|set up|request|keep)|first topic|second topic|next topic)\b", re.I)


def _outdated_evidence(nova, sentences: list[str]) -> set[str]:
    """Sentences whose knowledge unit is the older side of an open conflict."""
    rows = nova.db.all("""SELECT m.id, m.evidence, l.detail FROM links l JOIN memories m ON m.id IN (l.from_memory, l.to_memory)
                          WHERE l.relation='contradicts' AND l.status!='dismissed'""")
    out = set()
    for r in rows:
        newer = json.loads(r["detail"] or "{}").get("newer_memory")
        if newer and newer != r["id"]:
            for s in sentences:
                if fuzzy_contains(r["evidence"], s) >= 0.9 or fuzzy_contains(s, strip_label(r["evidence"])[0]) >= 0.9:
                    out.add(s)
    return out


def _llm_answer(nova, question: str, history: list[dict], passages: list[dict]) -> dict:
    sources = _source_entries(passages)
    ctx = []
    for s in sources:
        flag = " (SUPERSEDED by a newer version)" if s["superseded"] else ""
        text = s["text"] if len(s["text"]) < 1600 else s["text"][:1600] + "…"
        ctx.append(f"[{s['ref']}] {s['title']} | {s['kind']} | {s['project'] or '-'} | {s['date'] or 'undated'}{flag}\n{text}")
    msgs = [{"role": "system", "content": ANSWER_SYSTEM}]
    for h in history[-4:]:
        msgs.append({"role": h["role"], "content": h["content"][:600]})
    msgs.append({"role": "user", "content": "SOURCES:\n\n" + "\n\n".join(ctx) + f"\n\nQUESTION: {question}"})
    res = nova.llm.complete(msgs, purpose="answer", max_tokens=700, json_mode=True, temperature=0.1)
    data = res.data or {}
    answer = str(data.get("answer", "")).strip()
    if not answer:
        raise ValueError("empty answer")
    by_ref = {s["ref"]: s for s in sources}
    verified, checked = [], []
    for c in data.get("citations", []) or []:
        ref = str(c.get("id", "")).strip().strip("[]")
        quote = str(c.get("quote", "")).strip()
        s = by_ref.get(ref)
        support = fuzzy_contains(s["text"], quote) if s and quote else 0.0
        entry = {"ref": ref, "quote": quote, "support": round(support, 2), "verified": support >= 0.6}
        checked.append(entry)
        if entry["verified"]:
            verified.append(entry)
            s["cited"] = True
    # refs used inline in the answer text
    inline = set(re.findall(r"\[(S\d+)\]", answer))
    unknown = [r for r in inline if r not in by_ref]
    for r in unknown:
        answer = answer.replace(f"[{r}]", "")
    for r in inline:
        if r in by_ref:
            by_ref[r]["cited"] = True
    claims = [s for s in split_sentences(answer) if len(s) > 20]
    cited_claims = [s for s in claims if re.search(r"\[S\d+\]", s)]
    quote_rate = len(verified) / len(checked) if checked else 0.0
    claim_rate = len(cited_claims) / len(claims) if claims else 0.0
    grounding = round(0.6 * quote_rate + 0.4 * claim_rate, 2)
    confidence = str(data.get("confidence", "medium")).lower()
    if grounding < 0.5 and confidence == "high":
        confidence = "medium"
    return {"answer": answer, "citations": checked, "sources": sources, "confidence": confidence,
            "insufficient": bool(data.get("insufficient")), "method": "llm", "grounding": grounding,
            "follow_ups": [str(f) for f in (data.get("follow_ups") or [])][:2],
            "llm": {"model": res.model, "cached": res.cached, "cost": res.cost,
                    "tokens": res.prompt_tokens + res.completion_tokens}}


def _extractive_answer(question: str, passages: list[dict], nova=None) -> dict:
    """Credit-free answer: ranks sentences of the best passages by query-term
    coverage, weighted by passage relevance and by question intent (a 'how did we
    fix' question prefers solution sentences, a 'why' question prefers reasons)."""
    sources = _source_entries(passages)
    qkw = keywords(question)
    why, how = bool(WHY_RX.search(question)), bool(HOW_RX.search(question))
    top_score = max((s["score"] for s in sources), default=1.0) or 1.0
    scored = []
    for s in sources[:5]:
        weight = (s["score"] / top_score) ** 2
        for sent in split_sentences(s["text"]):
            sent = re.sub(r"^[-*•]\s*", "", sent).strip()
            body, _ = strip_label(sent)
            if len(body) < 30 or ACTION_RX.search(body):  # skip chatter and to-do lines
                continue
            ov = len(qkw & keywords(sent)) / max(1, len(qkw))
            typ = classify_sentence(strip_label(sent)[0])
            bonus = 0.0
            if how and typ in ("solution", "lesson"):
                bonus += 0.35
            if why and (typ == "decision" or RATIONALE.search(sent)):
                bonus += 0.35
            if ov > 0 or bonus:
                scored.append(((ov + bonus) * weight, sent, s))
    scored.sort(key=lambda x: -x[0])
    picked, seen = [], set()
    for _, sent, s in scored:
        k = frozenset(keywords(sent))
        if k in seen:
            continue
        seen.add(k)
        picked.append((sent, s))
        if len(picked) >= 4:
            break
    if not picked:
        picked = [(split_sentences(sources[0]["text"])[0], sources[0])]
    outdated = _outdated_evidence(nova, [p for p, _ in picked]) if nova else set()
    lines = []
    for sent, s in picked:
        s["cited"] = True
        note = " *(superseded version)*" if s["superseded"] else ""
        if sent in outdated:
            note += " *(contradicted by a newer statement)*"
        lines.append(f"- {sent} [{s['ref']}]{note}")
    answer = "Most relevant statements found in memory:\n\n" + "\n".join(lines)
    return {"answer": answer, "citations": [{"ref": s["ref"], "quote": sent, "support": 1.0, "verified": True} for sent, s in picked],
            "sources": sources, "confidence": "medium" if scored else "low", "insufficient": False,
            "method": "extractive", "grounding": 1.0, "follow_ups": []}
