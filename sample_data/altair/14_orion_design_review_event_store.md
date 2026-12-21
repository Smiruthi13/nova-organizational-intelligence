---
title: Orion Design Review - Tracking Event Store
type: document
project: Orion
team: Customer Experience team
authors: Ravi Shah, Ben Carter
date: 2026-12-02
---
# Orion design review: tracking event store

## Proposal
Tracking events have a flexible shape, so we are considering MongoDB for the Orion shipment tracking event store and the tracking dashboard queries.

## Open question
The customer dashboard needs to join shipments, warehouse zones and robot missions. We have not benchmarked join-heavy queries yet.

## Decision needed
We need to decide between MongoDB and Postgres for tracking events before the December 15 architecture board.
