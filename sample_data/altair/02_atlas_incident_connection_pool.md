---
title: Incident Postmortem - Atlas Telemetry Gateway Timeouts
type: incident
project: Atlas
team: Platform team
authors: Tomas Ilves, Grace Okafor
date: 2025-03-12
---
# Postmortem: Atlas telemetry gateway timeouts (INC-2291)

## Summary
On 2025-03-10 the Atlas telemetry gateway returned 504 gateway timeouts for 47 minutes during the morning shift ramp-up, when more than 2,000 robots and dashboard clients connected at once. The live fleet map froze for operators in three warehouses.

## Impact
Operators lost live robot positions for 47 minutes. Two missions were manually aborted. No data was lost because Kafka buffered the events.

## Timeline
06:58 shift ramp-up starts. 07:02 first 504 errors. 07:10 on-call paged. 07:31 database connections found maxed out. 07:49 mitigation applied.

## Root cause
The root cause was database connection pool exhaustion. PgBouncer ran in session pooling mode with a default pool size of 20, so every websocket session held a Postgres connection for its whole lifetime. When clients dropped, they all retried at the same instant, creating a reconnect storm that kept the pool exhausted.

## Resolution
We fixed it by switching PgBouncer from session mode to transaction pooling mode and raising the pool size to 80. We also added exponential backoff with random jitter to the websocket client reconnect logic, so clients no longer reconnect in lockstep. After the fix the gateway handled 5,000 concurrent connections in load tests with p99 latency of 180 ms.

## Lessons learned
Lesson learned: load tests must include reconnect storms, not only steady-state traffic. Never hold a database connection for the lifetime of a websocket session. We recommend transaction pooling for any service that serves long-lived websocket clients.

## Action items
- Tomas will add a reconnect-storm scenario to the load test suite.
- Grace will add an alert when PgBouncer waiting clients exceed 50.
