---
title: API style guide
---
# API style guide

Our public API is JSON over HTTPS, versioned in the path (`/v2/...`).

## Naming

Resources are plural nouns in snake_case: `/v2/appointments`, `/v2/clinic_locations`. Use
standard methods: `GET` to read, `POST` to create, `PATCH` to update, `DELETE` to remove.

## Errors

Errors return a problem object with `type`, `title`, `detail` and, for validation errors, an
`errors` list naming each field. Never return a 200 with an error inside.

## Pagination

List endpoints use cursor pagination with `limit` (default 50, maximum 200) and `next_cursor`.
Offset pagination is not allowed on new endpoints.

## Breaking changes

A breaking change needs a new version. Old versions stay supported for twelve months after the
new one ships, and clients are emailed three times before shutdown.
