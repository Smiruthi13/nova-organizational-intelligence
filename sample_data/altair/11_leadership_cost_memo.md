---
title: Leadership Memo - 2027 Cloud Cost Plan
type: document
team: Leadership
authors: Hannah Weber
visibility: leadership
date: 2026-08-19
---
# Leadership memo: 2027 cloud cost plan (confidential)

The board asked us to reduce cloud spend by 20 percent in 2027.

We decided to consolidate the per-team staging environments into two shared staging clusters, because per-team staging now costs 31 percent of the non-production budget.

We also decided to purchase three-year reserved instances for the Postgres fleet, saving an estimated 380 thousand USD per year.

Risk: shared staging previously blocked releases; Platform must add deploy slots to avoid the problems seen in 2025.
