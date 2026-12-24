---
name: sent-analytics
description: Find Sent phone numbers and sender IDs, including numbers that take voice calls or receive SMS replies. Use for channel availability, recipient number lookup, SMS and WhatsApp volume by date, all-time deliverability and current contact count. Use messaging-performance-analyzer for message-level delivery failures.
---

# Sent Analytics

Use `numbers.lookup`, `dashboard.messages_sent`, `dashboard.deliverability`, and `dashboard.contacts` for analytics and paid external number lookup. `numbers.lookup` is state-changing and non-idempotent, even though it does not send a message.

## Establish context

Use client-managed OAuth 2.1/PKCE. Never request or expose a token, API key, authorization header, client ID, or secret. Identify the active organization and Sender Profile when the client exposes them.

Minimize sensitive output: mask phone numbers, aggregate where possible, and omit contact, KYC, account, and message-body data that is not needed to answer the question.

An organization grant may select an owned Sender Profile with the tool schema's optional `profileId`; omit it to act as the authenticated account. Validate ownership with `sender_profiles.list` or `sender_profiles.get`, and use the same selector for preflight reads, mutations, and follow-up reads. Profile grants cannot use this selector. Reauthorize for a different organization or a profile outside the grant. Never invent scope fields or request credentials.

## List sending numbers

Use `numbers.list` for the account’s own numbers and sender IDs. Optionally filter by ISO-2 `country` or an owned `profileId`. Report active outbound channels from `sendsOn`, reply channels from `receivesOn` and pending setup from `settingUpOn`. An empty list means there are no numbers in scope.

## Look up a number

Preview the account and masked target, explain the charge and external lookup, and get explicit confirmation immediately before `numbers.lookup`. A retry can incur another charge and requires new confirmation.

Use `numbers.lookup` to obtain available capability, formatting, type, or routing signals for the supplied number. A lookup describes capability; it is not evidence of opt-in, consent, ownership, identity, or permission to message. State that distinction whenever the result could be used to plan outreach. The paid lookup allowance is 1000 calls per authenticated account scope per UTC day, shared across acting profiles and resetting at 00:00 UTC. Respect quota errors; do not rotate profiles or retry in a loop. Temporary quota-check failure can allow lookup through, which does not make it free.

## Query dashboard metrics

1. For `dashboard.messages_sent` supply an inclusive `from` and exclusive `to` in ISO 8601 with timezone, covering a date range of up to 365 days. Results count delivered or read outbound SMS and WhatsApp. UTC buckets are hourly through 14 days and daily for longer windows. Data can lag by an hour.
2. `dashboard.deliverability` returns an all-time outbound percentage: `(SENT + DELIVERED + READ) / (all except FILTERED and BLOCKED)`. It is not a date-bounded delivery-only success rate. Do not invent date filters or claim a last-week comparison from this scalar.
3. `dashboard.contacts` returns the current total contact count. One snapshot does not establish contact growth, activity, or a historical trend.
4. Keep comparisons on the same organization, acting profile, supported time window, timezone, channel coverage, and grain. State the tool's actual scope: date range/timezone for volume, all-time for deliverability, snapshot for contacts.

Label processing and delivery states according to the evidence; never collapse accepted into delivered. Use exported message-level evidence or another documented source for unsupported historical comparisons.

## Choose aggregate analytics or diagnosis

Use this skill for dashboard totals, rates, and trends. Use `messaging-performance-analyzer` when the request involves message-level delivery records, funnel drop-off, error-code clustering, or root-cause diagnosis. A deliverability dashboard can locate a change; it does not by itself prove the operational cause.
