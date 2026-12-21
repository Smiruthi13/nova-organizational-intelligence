---
title: Beacon Mobile App Retrospective - Offline Sync
type: meeting
project: Beacon
team: Mobile team
attendees: Aisha Karim, Leo Martins, Grace Okafor
date: 2025-10-21
---
# Beacon sprint 14 retrospective

## What went wrong
Drivers using the Beacon app in areas with no signal edited delivery notes offline. When they reconnected, some edits were silently overwritten. The issue was that our sync used last-write-wins on the whole record with device timestamps, and device clocks were often minutes off.

## What we changed
We resolved it by switching to per-field merge using server-assigned timestamps, and the app now shows a conflict banner when two edits touch the same field. Data loss reports dropped to zero in the two weeks after the fix.

## Lessons learned
Lesson: never trust device clocks for conflict resolution. Use server timestamps or vector clocks. Whole-record last-write-wins is unsafe for collaborative offline editing.

## Decision
We decided to adopt the same per-field merge library for the warehouse tablet app in 2026 because it shares the offline sync problem.
