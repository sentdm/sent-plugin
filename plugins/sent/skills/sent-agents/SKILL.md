---
name: sent-agents
description: Build Sent AI agents for voice calls and two-way messaging across SMS, WhatsApp and RCS. Use for an AI receptionist, an outbound calling agent, lead qualification or automated follow-up texts after inbound calls. Create or revise a draft in plain language and find out what blocks deployment. Set greetings and call transfers, answer Composer questions and assign contacts where available. Route RCS carrier registration to rcs-agent-onboarding.
---

# Sent Agents for voice calls and messaging

A deployed Sent agent can answer inbound calls, make outbound calls and follow up by SMS, WhatsApp or RCS on supported channels. For example, an AI receptionist can greet callers, transfer urgent calls to a team member and text appointment reminders. MCP creates and edits drafts. Deploy through the Sent Dashboard or API.

Check the connected tool list first. Agent access depends on the account or an owned Sender Profile. If the requested tool is absent, explain what can be prepared offline. For an organization acting on an enabled profile, keep the same `profileId` throughout.

## Draft and inspect

1. Call `agents.create` with the user's `goal`, optionally `name` and `idempotencyKey`. Capture the returned agent ID. A draft sends nothing.
2. Use `agents.get` with `id` for an existing agent or to follow draft progress. Distinguish the running version from the draft. Report `readiness` errors, warnings and outstanding account steps when present.
3. While `composer.state` is `working`, recheck progress before editing. If it stays busy, return the ID and current state. For `waiting`, relay the Composer question. Report any block or failure instead of assuming completion.
4. Call `agents.update` with `id` and the requested change or answer in `message`. Check the resulting draft. Deployment happens in the Dashboard or API. Editing a live agent leaves its running version unchanged until deployment. Review the whole draft for other pending changes before deploying.

## Assign contacts

When available, `agents.add_contacts` takes `id` and a nonempty `contacts` array. Each entry has an E.164 `phone_number` and optional `context` object. Sent finds or creates each contact. A live agent starts conversations immediately. Draft and paused agents hold the contacts until activation. Report existing conversations separately from new assignments. The call supports `idempotencyKey`.

## Write workflow

Follow the plugin's existing write workflow. Preview the scope and payload and get explicit confirmation immediately before a write. For a retry, use a new preview and confirmation. Reuse a supplied idempotency key for the same operation.
