---
title: ADR-007 Telemetry Metadata Storage
type: document
project: Atlas
team: Platform team
authors: Priya Raman, Tomas Ilves
date: 2025-02-20
---
# ADR-007: Telemetry metadata storage for the Atlas robot fleet

## Context
Atlas streams telemetry from 1,400 warehouse robots. Raw sensor events flow through Kafka. We need a store for robot metadata, mission assignments and maintenance history that the operations dashboard queries with many joins (robot -> mission -> warehouse zone -> maintenance ticket).

## Options considered
MongoDB was evaluated because the event payloads are semi-structured. Postgres was evaluated because most dashboard queries are relational and the team already operates Postgres in production.

## Decision
We decided to use Postgres for telemetry metadata and keep Kafka as the event stream. Raw high-frequency sensor payloads stay in Kafka topics and are compacted into hourly Parquet files.

## Rationale
We chose Postgres because the operations dashboard needs multi-table joins and transactional updates to mission state, and because the Platform team has five years of Postgres operating experience versus none with MongoDB. A MongoDB prototype needed application-side joins that made the dashboard 3x slower in our benchmark. JSONB columns cover the semi-structured fields.

## Consequences
Schema migrations are required for new telemetry fields. We accept this cost. Revisit if write volume exceeds 20k rows per second.
