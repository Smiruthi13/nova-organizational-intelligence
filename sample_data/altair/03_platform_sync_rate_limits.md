---
title: Platform Sync - API Rate Limits and Staging
type: meeting
project: Atlas
team: Platform team
attendees: Priya Raman, Tomas Ilves, Daniel Brooks, Mei Lin
date: 2025-05-08
---
# Platform weekly sync — 8 May 2025

Priya: First topic is the public API. Two customers hammered the robots endpoint last week and slowed everyone down.
Daniel: We need per-customer limits. I measured normal usage at around 40 requests per second for the biggest customer.
Priya: Then let's decide. We agreed to set the public API rate limit to 100 requests per second per customer API key, enforced at the Envoy gateway. That gives the largest customer more than double their normal peak.
Mei: Should we return 429 with a Retry-After header?
Priya: Yes. Decision: the gateway returns HTTP 429 with a Retry-After header when the limit is exceeded.
Tomas: Second topic, staging. Shared staging keeps breaking because three teams deploy to it.
Daniel: Proposal is one staging environment per team.
Priya: Approved. We will move to one staging environment per team because shared staging blocked releases four times last month.

## Action items
- Daniel will implement the Envoy rate limit filter by May 20.
- Mei will document the 429 behaviour in the public API docs.
- Tomas will create the per-team staging environments.
