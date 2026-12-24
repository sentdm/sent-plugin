---
name: sent-templates
description: Manage SMS, WhatsApp and RCS message templates through Sent MCP. Use to save a draft, submit a new template for review or check approval. Find templates by name or slug, inspect variables or delete a record. Route WhatsApp copywriting to waba-template-author and editor design to template-builder-ui.
---

# Sent Templates

Manage template records with `templates.create`, `templates.list`, `templates.get`, `templates.get_by_name`, and `templates.delete`.

## Establish connection and scope

Use client-managed OAuth 2.1/PKCE and never request or expose credentials. Surface the active organization and Sender Profile before creation or deletion; use `sent-account-readiness` if the connection context does not expose both.

Avoid repeating template body text or sample data unnecessarily. Prefer template identifiers, names, languages, channels, categories, and statuses in summaries.

An organization grant may select an owned Sender Profile with the tool schema's optional `profileId`; omit it to act as the authenticated account. Validate ownership with `sender_profiles.list` or `sender_profiles.get`, and use the same selector for preflight reads, mutations, and follow-up reads. Profile grants cannot use this selector. Reauthorize for a different organization or a profile outside the grant. Never invent scope fields or request credentials.

## Find and inspect templates

- Use `templates.list` with `search` for words in the name or slug, or a full ID. Combine it with `status`, `category` and pagination.
- Use `templates.get` for an exact template identifier.
- `templates.get_by_name` returns the newest owned exact display-name match, ignoring case. Use the list to resolve ambiguity before selecting an ID.

## Create a template

Use `waba-template-author` for copy and category advice. To save a record with `templates.create`, choose one content format.

- `body` supplies one text for every channel.
- `smsBody` and `whatsappBody` together customize the two texts. RCS and MMS use the SMS text.
- `definition` takes the full structured template. Keep the text shortcuts and `samples` out of this format.

Text shortcuts accept `{{name}}` variables and optional `samples` keyed by name. Omit `channels`. Sent can infer `name`, `category` and `language`. Set `submitForReview` to true for immediate review or leave it false for a draft. Where supported, `autoCreateForSp` applies to current and future profiles.

Preview the target, content and review choice. Get explicit confirmation immediately before creation. If the result is uncertain, check the list before a retry and get new confirmation. For a saved draft, use the Dashboard or REST API to request review later. Check `templates.get` for `APPROVED` before handing a send to `sent-messaging`.

## Delete a template

1. Resolve the request to one exact template.
2. Fetch that target first with `templates.get` or `templates.get_by_name`. Never delete from a guessed identifier, broad filter, or stale list result.
3. Show a delete preview with the selected organization, Sender Profile, exact template identifier, name, language, channel, category, and status. State that deletion is destructive; do not repeat its body.
4. Ask for explicit confirmation to delete this exact target. Earlier or general approval is not sufficient.
5. Call `templates.delete` immediately after confirmation. A change to target, scope, or record invalidates confirmation.

Never call `templates.delete` without fetching the target and obtaining explicit confirmation immediately before the call. Treat every retry as a new mutation: refetch the target, show a fresh preview, and obtain new explicit confirmation.

If the result is ambiguous, re-read the target when possible. Report uncertainty and do not retry automatically.
