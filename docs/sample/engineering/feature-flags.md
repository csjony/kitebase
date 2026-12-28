---
title: Feature flags
---
# Feature flags

We use feature flags to ship code dark and turn it on gradually.

## Creating a flag

Create flags in the flag service with an owner and an expiry date no more than 90 days out.
Name them `team.feature`, for example `bookings.waitlist`.

## Rolling out

Turn a flag on for internal accounts first, then 5% of clinics, then 50%, then everyone. Watch the
dashboards for a day between steps. A flag can be switched off in seconds, which is the fastest
way to stop a bad feature without a deploy.

## Cleaning up

Remove the flag and the old code path within two weeks of reaching 100%. Expired flags show up
in the weekly engineering report.
