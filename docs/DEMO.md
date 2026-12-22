# Reproducible demo walkthrough (about 8 minutes)

The sample dataset is **Altair Logistics**, a fictional warehouse-robotics company. It has 18 documents in five formats (Markdown, **PDF**, **Word**, a **VTT meeting transcript** and an **email**), dated Sep 2024 to Dec 2026, across four projects (Atlas, Beacon, Orion, Ledger). The dataset contains seven planted situations:
- a **forgotten fix:** the Atlas incident (Mar 2025) solved the same problem Orion hits in Nov 2026;
- a **policy that evolves:** the security policy v1 → v2;
- a **contradiction:** the API rate limit is 100 in one document and 250 in another;
- a **repeated decision:** Postgres vs MongoDB, decided in Atlas, reconsidered in Orion;
- a **leadership-only** document;
- a **forgotten postmortem across formats:** the 2024 Ledger PDF on a webhook retry storm, and the Orion sprint-14 retro transcript (Dec 2026) where the team asks, "Has anyone at Altair dealt with webhook retries like this before?";
- a **decision about to be reversed:** a Dec 2026 email proposes Google Maps for Orion, although a 2025 Word decision record chose MapLibre *instead of* Google Maps Platform for cost and offline reasons.

## 0. Start

Run `.\run.ps1`, open http://127.0.0.1:8000, then click **Load the sample company** on Home (or **Settings → Load the sample company**). Ingestion takes 10–40 s, depending on the CPU. On the hosted demo, the data is already loaded.

Home then shows:
- 18 documents;
- about 100 key points (knowledge units);
- around 15 new discoveries;
- 1 contradiction.

First-time visitors also see a three-step **"New to NOVA?"** guide; the **?** button in the top bar opens it again with a glossary.

## 1. Forgotten Knowledge Discovery (the core innovation)

Go to **Discoveries**.

1. Find the card triggered by *Orion Daily Standup — "Postgres connections are maxed out and PgBouncer shows a long queue of waiting clients."* It links to the **Atlas postmortem fix**: *"switching PgBouncer from session mode to transaction pooling and raising the pool size to 80"*, from 623 days earlier and another project.
2. Point out the parts of the card:
   - the side-by-side evidence quotes;
   - the five signal bars (under **Why this match?**);
   - the shared entities (PgBouncer, Postgres);
   - the plain-language explanation.
3. Also show the card that traces *"clients reconnect in a loop"* to the jittered-backoff fix.
4. Show the *Orion Design Review* card (considering MongoDB). It surfaces **ADR-007**, where Postgres was chosen *because* the dashboard needs joins, which is exactly Orion's open question.
5. **Check before you start** (radar). Type: *"Our warehouse tablet app loses edits made offline when workers reconnect."* Click **Search past work**. NOVA finds the Beacon retrospective lesson, which comes from another team and is 14 months old.
6. **Across formats:** find the card triggered by *Orion Sprint 14 Retrospective* (the VTT transcript). It answers the team's own question with the 2024 **PDF** postmortem lesson: *"every outbound event must carry an idempotency key…"*. In **Documents**, open the PDF and click **Download original** to show that the file itself is preserved.
7. **Reversal warning:** find the card triggered by the *Google Maps proposal* email. It reads *"Careful — this proposes Google Maps Platform, which was explicitly rejected 1.5 years ago…"* and links to the Word decision record with its $14,000-per-month cost rationale.
8. If an AI key is configured, click **Explain with AI** to get *why it matters* and *how to apply it*. Then mark a card **Useful**, which feeds the precision metric.

## 2. Grounded Q&A

Go to **Ask**.

1. Ask *"Why did we choose Postgres over MongoDB for Atlas?"*. Click a numbered source: the **Sources** panel (a slide-over on smaller screens) highlights the verified quote. Point out the **Backed by sources** meter and the answer badge.
2. Follow up with *"and what are the consequences?"*. NOVA resolves the follow-up from the conversation (the "Used your previous question for context" note).
3. Ask *"What is the current public API rate limit per customer key?"*. The answer is 250. The older value of 100 is in a conflicting source.
4. Ask the same question with **Options → As of date** set to 2026-01-01. The answer is 100: time travel through memory.
5. Ask *"Who won the company football tournament?"*. NOVA abstains and logs a knowledge gap instead of inventing an answer.

## 3. Memory evolution, conflicts and decisions

Go to **Memory**.

1. **Contradictions.** The rate-limit value conflict (100 vs 250) is shown, with the newer statement marked. Use **Yes, they disagree** or **Not a contradiction** (and **Check with AI** if a key is set).
2. **Decisions.** Each decision appears with its reasoning, verbatim evidence and the people involved. Decisions recorded without a rationale are flagged as a gap.
3. **Timeline.** Issues, decisions and solutions by month. Outdated (superseded) items are struck through.
4. In **Documents**, open *Access Security Policy v2*, then **What changed in v2?**:
   - the line diff shows the changes (rotation removed, MFA mandatory for contractors);
   - the v1 key points are marked outdated but kept.

## 4. Access, graph and analytics

1. Switch **Viewing as** to *Team member*. The leadership cost memo disappears from Documents, search, answers and Connections.
2. **Connections** (knowledge graph). Click *PgBouncer* (or pick it from **Most connected**): the panel shows connected people and projects and the documents that mention it.
3. **Insights:**
   - new knowledge per month;
   - what's in memory;
   - questions NOVA couldn't answer (the football question);
   - click **Run accuracy check** to show retrieval, abstention, discovery and conflict metrics.

## 5. Ingest something new (live)

In **Documents → Or paste text instead**, paste this text with project *Orion* and date *2026-12-18*:

> Orion sync. We decided to drop websocket reconnect retries to a fixed 1 second interval to make the map feel snappier. The tracking gateway is timing out again under load.

The ingest result reports new discoveries:
- the *fixed 1 second retry* decision is linked to the Beacon thundering-herd incident;
- the timeout issue is linked to the Atlas fix.

This shows that NOVA warns the team before the mistake repeats.
