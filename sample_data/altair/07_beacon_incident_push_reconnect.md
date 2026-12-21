---
title: Incident Report - Beacon Push Gateway Overload After Deploy
type: incident
project: Beacon
team: Mobile team
authors: Leo Martins
date: 2025-12-09
---
# Incident: Beacon push gateway overload after deploy

## What happened
After the 2 December backend deploy, every Beacon app instance lost its websocket connection and reconnected within the same second. The push gateway CPU hit 100 percent and real-time delivery updates were delayed by up to 20 minutes.

## Root cause
The client reconnect logic used a fixed 1 second retry interval, so 60,000 devices reconnected in lockstep, a thundering herd.

## Fix
We fixed it by adding exponential backoff with full jitter to the mobile reconnect logic and by draining connections gradually during deploys. Leo noted that the Atlas team had solved a similar reconnect storm earlier, but nobody found their write-up at the time.

## Lesson
Lesson learned: any client that holds a websocket must use jittered exponential backoff, and deploys must drain connections gradually.
