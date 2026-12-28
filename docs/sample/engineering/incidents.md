---
title: Incident response
---
# Incident response

An incident is anything that stops customers from booking, cancelling or paying, or exposes
data. When in doubt, declare one; it costs nothing to close it later.

## Severity levels

- **SEV1**: booking or payments down for most customers, or a data exposure. All hands, status
  page updated every 30 minutes.
- **SEV2**: a major feature down or badly degraded for some customers. Status page updated
  hourly.
- **SEV3**: a minor feature broken, with a workaround. No status page update.

## Roles

The person who declares the incident is the incident commander until they hand over. The
commander coordinates and decides; they do not debug. A second person writes the timeline.

## After the incident

SEV1 and SEV2 incidents get a blameless review within five working days. The review lists
causes, what went well, and follow-up actions with owners and dates.
