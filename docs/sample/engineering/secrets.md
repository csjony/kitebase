---
title: Secrets and credentials
---
# Secrets and credentials

Credentials live in the secrets manager, never in code, tickets or chat.

## Using a secret

Services read secrets at start-up through their service account. Engineers can read production
secrets only through a break-glass request, which pages the security lead and is logged.

## If a secret leaks

If a credential is pasted into a public place, a commit or a chat, rotate it immediately and tell
the security lead. Deleting the message is not enough. Rotation steps for each provider are in the
security runbook.

## Rotation

API keys for third parties are rotated every 90 days. Database passwords rotate automatically.
