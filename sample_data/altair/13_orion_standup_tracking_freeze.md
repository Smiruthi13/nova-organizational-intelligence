---
title: Orion Daily Standup - Beta Load Problems
type: meeting
project: Orion
team: Customer Experience team
attendees: Sofia Alvarez, Ravi Shah, Ben Carter
date: 2026-11-25
---
# Orion standup — 25 November 2026

Ravi: Yesterday's beta load test failed badly. Above roughly 2,000 concurrent customer sessions the live tracking map freezes and the tracking gateway starts returning 504 gateway timeouts.
Ben: I looked at the database side. Postgres connections are maxed out and PgBouncer shows a long queue of waiting clients.
Sofia: And when the gateway recovers, all browser clients reconnect in a loop at the same moment and it falls over again.
Ravi: The issue is blocking the public beta. I'll keep investigating the gateway connection handling today.
Ben: I'm going to try raising the Postgres max_connections, but that feels like a band-aid.
