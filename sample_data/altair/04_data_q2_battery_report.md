---
title: Q2 2025 Fleet Analytics Report
type: report
project: Atlas
team: Data team
authors: Mei Lin
date: 2025-07-15
---
# Q2 2025 Fleet Analytics Report

## Highlights
Fleet utilisation rose to 81 percent. Mean mission time dropped 9 percent after the new path planner shipped in May.

## Battery degradation
Batteries in robots operating in cold-storage zones degrade 2.4 times faster than in ambient zones. Robots in cold storage reached 80 percent capacity after 14 months instead of 30 months.

## Recommendation
We recommend rotating robots between cold-storage and ambient zones every 6 weeks, which the model predicts will extend battery life by 35 percent.

## Data retention issue
A problem surfaced while preparing this report: raw telemetry older than 90 days had already been deleted by the Kafka retention policy, so we could not analyse the first winter season. Lesson learned: define analytics retention requirements before setting retention on raw event topics. The hourly Parquet archive is now kept for 3 years.
