---
title: Database migrations
---
# Database migrations

Schema changes ship as migrations in `db/migrations`, applied by the deploy pipeline before the
new code starts.

## Expand, then contract

Every migration must work with both the old and the new code, because both run during a
rollout. To rename a column: add the new column, write to both, backfill, switch reads, and only
drop the old column in a later deploy.

## Long-running changes

Adding an index on a large table must use `create index concurrently`. Backfills over a million
rows run as a background job in batches of 5,000, not inside the migration.

## Reverting

Migrations are forward-only in production. If a deploy with a migration has to be reverted, keep
the schema change and revert only the code. Write a new migration to undo the schema if needed.
