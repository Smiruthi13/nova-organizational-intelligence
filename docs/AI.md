# AI implementation

NOVA uses two kinds of models, each for the job it is best at.

| Model | Where it runs | Role | Cost |
|---|---|---|---|
| `BAAI/bge-small-en-v1.5` (384-d sentence embeddings, ONNX via fastembed) | Local CPU | Semantic search, discovery similarity, conflict candidate pairing, version alignment, recurring-issue clustering | Free |
| Generative LLM via Adaption (default `qwen4-35b-a3b`; any OpenAI-compatible model can be configured) | Remote API | Knowledge extraction, grounded answer generation, discovery explanations, conflict verification, project briefs | Metered credits, with a total budget and a daily cap |
| Optional local LLM via Ollama (`qwen3:4b`) | Local CPU, development only | Same roles as above, for free offline experiments. Refused in production | Free |

When the embedding model cannot load (for example, offline on first run), a deterministic hashing embedder takes over automatically. It uses feature-hashed word, bigram and character-trigram features.

## Where generative AI adds value

1. **Knowledge extraction** (`extract.py`, `llm_extract`).
   - One call per document, capped at 14k characters and 1,400 output tokens.
   - It returns typed knowledge units, rationales and entities as JSON.
   - **Each unit must include a verbatim quote.** NOVA checks the quote against the document with trigram coverage of at least 0.6 and **discards** units that fail. A model that invents a decision cannot get it into memory.
   - The heuristic extractor always runs as well, and its entities are merged in.
2. **Grounded answers** (`answer.py`).
   - The model sees only the top passages, numbered `[S1]…[S6]`, plus the last turns of the conversation.
   - The system prompt requires a citation for every claim, a preference for newer sources when sources disagree, a mention of superseded sources, and `insufficient: true` when the passages do not answer the question.
   - The server then verifies every citation quote, strips unknown references and computes a **grounding score**. The UI shows that score, along with a ✓ or ⚠ on each citation.
3. **Discovery explanation** (on demand, at most 260 tokens).
   - The model explains *why* a historical record matters and *how to apply it*, plus a caveat.
   - The decision to surface the record is made **before** this step, by transparent signals, so the LLM explains the discovery but cannot invent one.
4. **Conflict verification** (on demand). The model classifies a flagged pair as conflict, outdated or compatible. A "compatible" verdict auto-dismisses the flag.
5. **Project brief** (on demand). The model summarises a project's current decisions, risks and lessons, citing unit ids `[M#]`.

## Forgotten Knowledge Discovery

**Triggers:**
- every new *issue* or *decision* unit at ingest;
- free text typed into the Radar (no stored trigger).

**Candidates** are knowledge units that meet all of these:
- strictly older than the trigger;
- from a different document;
- not another version of the same document;
- not already linked to the trigger by a conflict or supersedes link.

For each candidate NOVA computes five signals:

| Signal | Computation |
|---|---|
| semantic | Embedding cosine, rescaled from the model's typical range (0.55–0.86) to 0–1 |
| lexical | IDF-weighted share of distinctive stemmed terms in common, so rare words such as `pgbouncer` count more than common ones |
| entities | Shared entities weighted by type: technology 1.0, topic 0.6, person and team 0.4, project 0.25 |
| fit | Whether the candidate helps with the trigger. For an issue: solution 1.0, lesson 0.9, issue 0.75, decision 0.5. For a decision: decision 1.0, lesson 0.85. |
| forgotten | 0.7 × min(1, age/180 days) + 0.3 / (1 + access count) |

```
relevance = 0.5·semantic + 0.3·lexical + 0.2·entities
score     = relevance·(0.55 + 0.45·fit) + 0.06·forgotten + 0.04·cross_project (+ 0.12 reversal)
```

**Decision reversal.** A sixth signal covers decisions. A new decision or proposal that names an entity an older decision explicitly rejected (*"instead of / rather than / rejected / over X"*) receives +0.12, and an explanation starting "Careful — this proposes X, which was explicitly rejected …". In the sample data, the Dec 2026 email proposing Google Maps for Orion surfaces the June 2025 Beacon decision that chose MapLibre *instead of Google Maps Platform* (cost and offline maps). Embeddings alone miss this case, because the old decision is phrased around the option that was *chosen*.

**Issue → fix chaining.** If the best match is a similar *past issue*, NOVA follows it to the solution or lesson recorded in the same historical document. This is how the Orion load-test failure (Nov 2026) reaches the Atlas fix from Mar 2025 ("switch PgBouncer to transaction pooling…").

**Gate.** Matches below the threshold are suppressed, so NOVA stays silent rather than guess. The thresholds are:
- 0.54 at ingest;
- 0.34 for the explicit Radar;
- 0.50 for the panel shown next to answers.

Each discovery stores its full signal breakdown, shared terms and entities, and a template explanation. The UI shows all of it.

**Feedback.** Users mark discoveries *useful* or *dismissed*. Insights reports this as **discovery precision**.

## Evaluation

`sample_data/eval.json` is a golden set over the fictional Altair Logistics organization. Run it from **Insights → Evaluation on the golden set** or with `scripts/nova_cli.py eval`.

| Metric | Free | Current result |
|---|---|---|
| Retrieval hit@1 / hit@5 / MRR, 17 questions | ✓ | 1.00 / 1.00 / 1.00 |
| Abstention on unanswerable questions | ✓ | 1.00 (2/2) |
| Discovery hit@3, 4 ingest triggers + 3 radar queries | ✓ | 1.00 (7/7) |
| Conflict recall (planted rate-limit contradiction) | ✓ | 1.00 |
| Evolution (policy v1 → v2 detected) | ✓ | ✓ |
| AI answers: key-fact coverage, citation verification rate, expected-source citation | uses credits | run with `--llm` once a key is set |

**Read these numbers honestly.** The golden set is small and synthetic. I wrote it, and I tuned the thresholds (relevance gate 0.64, discovery 0.54) on this same data, so the scores show the pipeline works end to end. They are **not** a measure of how well NOVA generalises.

Before relying on NOVA in a real organization:
- add questions written by its people to `eval.json`;
- use the discovery feedback precision in Insights as the real-world signal.

The automated tests (`tests/`) use a fake LLM transport. They check:
- that extraction drops invented units;
- that unverifiable citations are flagged and unknown references removed;
- caching and cost accounting;
- that the budget hard stop falls back to extractive answers;
- that the API key never appears in any response.

## Responsible handling

- **Secrets.** The API key is read lazily from the environment and is not part of any serialised settings object. Every endpoint reports only `api_key_configured: true/false`, and errors never echo request headers. A test asserts the key does not appear in API output.
- **Hallucination controls:**
  - verbatim-quote verification for extracted units and answer citations;
  - the relevance gate abstains when nothing relevant exists;
  - grounding and confidence are shown with every answer;
  - discovery is decided by explainable signals, not by the LLM.
- **History is preserved, not overwritten.** Superseded versions and units are kept and labelled. Conflicts are flagged for human review rather than auto-resolved.
- **Access.** Persona-based visibility filters every retrieval path, including the AI's context, so the model never sees passages the current persona cannot see.
- **Data minimisation.** Only the top passages go to the provider, never whole corpora. Everything else (indexing, embeddings, discovery, analytics) stays on the machine.
- **Spend.** There is a hard budget stop, a response cache, per-call token caps and a full usage log (purpose, tokens, cost, latency, errors).

## Cost and spend control

Embeddings, search, discovery, conflict rules, the graph and analytics are **local and free**.
Estimated costs for the sample organisation with `qwen4-35b-a3b` (0.06 / 0.36 credits per
million input / output tokens; prompt sizes from the code's caps):

| Action | Approx. tokens | Approx. credits |
|---|---|---|
| AI extraction, per document | 1.5k in / 0.6k out | ≈ 0.0003 |
| One grounded answer | 2.5k in / 0.4k out | ≈ 0.0003 |
| Discovery / conflict explanation | 0.4k in / 0.2k out | ≈ 0.0001 |

- Identical requests are served from the response cache at no cost.
- `NOVA_CREDIT_BUDGET` is an all-time hard stop; `NOVA_DAILY_CREDIT_CAP` bounds daily spend
  (2 in production); per-IP rate limits apply to AI endpoints.
- If the provider reports `usage.cost`, NOVA records that value instead of its estimate.
- Usage is **internal**: regular users never see credits, tokens, call counts or model names.
  Operators read it with `scripts/nova_cli.py usage` or `GET /api/usage` (admin token); the
  budget and daily limit are set in Settings after unlocking with the admin token.

## Local models (Ollama)

- `ollama` is a provider like any other, selectable in **Settings** when `NOVA_ALLOW_LOCAL_LLM` is on (the default in development, always off in production).
- NOVA asks Ollama once per model for its capabilities. For *thinking* models such as `qwen3:4b`, it sends `reasoning_effort=low` and adds `OLLAMA_REASONING_TOKENS` (default 2048) to the output budget, so the answer is not cut off by the reasoning.
- Only the final `content` is used: reasoning is never shown or cached.
- An empty answer is logged as an error, never cached, and the caller falls back to its non-LLM path.
- Measured on the target laptop (CPU only, about 7 tokens/s): a connection test takes about 20 s. A full grounded answer can take several minutes and may exhaust the budget, in which case the cited extractive answer is returned. Local AI is for offline development; the hosted demo uses Adaption.
