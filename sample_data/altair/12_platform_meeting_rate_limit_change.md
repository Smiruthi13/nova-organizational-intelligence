---
title: Platform Sync - Gateway Capacity Review
type: meeting
project: Atlas
team: Platform team
attendees: Priya Raman, Daniel Brooks, Ravi Shah
date: 2026-10-05
---
# Platform sync — gateway capacity review, 5 October 2026

Daniel: The largest customers now peak at 180 requests per second after the bulk export feature launched.
Priya: The old limit is too tight. Decision: the public API rate limit is raised to 250 requests per second per customer API key, effective November 1.
Ravi: Orion will also call the public API from the tracking gateway, so please include us in the capacity plan.
Priya: Agreed. Daniel will update the Envoy configuration and the API docs.
