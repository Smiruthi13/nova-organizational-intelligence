---
title: Project Orion Kickoff Meeting
type: meeting
project: Orion
team: Customer Experience team
attendees: Sofia Alvarez, Ravi Shah, Ben Carter, Priya Raman
date: 2026-04-10
---
# Project Orion kickoff — 10 April 2026

Sofia: Orion is the new customer portal for live shipment and robot tracking. Customers want to watch their orders move through the warehouse in real time.
Ravi: For live updates I propose websockets from the browser to a new tracking gateway, backed by Postgres through PgBouncer.
Ben: Agreed. Decision: Orion will use websockets for the live tracking map and Postgres via PgBouncer for shipment state.
Priya: Platform can give you a PgBouncer instance. Use the standard config template.
Sofia: Target is a public beta in November with up to 3,000 concurrent customer sessions.
Ravi: We decided to build the frontend in React because the team already knows it.

## Action items
- Ravi will set up the tracking gateway skeleton.
- Ben will request the PgBouncer instance from Platform.
