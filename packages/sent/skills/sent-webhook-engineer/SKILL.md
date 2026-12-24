---
name: sent-webhook-engineer
description: List registered Sent webhook endpoints and debug v3 webhook receivers. Use to inspect subscriptions, verify signatures, diagnose delivery failures, handle retries, recover disabled endpoints or rotate signing secrets.
---

# Sent Webhook Engineer

A `202` response to `POST /v3/messages` means Sent accepted the request. Use events or message activity to track delivery.

## Inspect subscriptions

Call `webhooks.list` in the selected account, optionally with an owned `profileId`. Compare endpoint ID, host, `active`, `eventTypes` and `agentId`. The result omits full URLs and secrets. It includes the newest 100 endpoints at most. Check `totalCount` before concluding that a subscription is missing. Use the Dashboard or REST for configuration changes and delivery logs.

## Signature verification, exactly

New endpoints use version 2. Verify these Standard Webhooks headers. For version 1, use the corresponding `X-Webhook-*` headers and sign the endpoint ID.

| Header | Meaning |
| --- | --- |
| `webhook-signature` | One or more space-separated `v1,{base64(hmac_sha256)}` tokens |
| `webhook-id` | Event ID, stable across retries |
| `webhook-timestamp` | Unix seconds when Sent signed the request |

Verification procedure, in order:

1. Capture the **raw request body bytes** before any JSON parsing.
2. Strip the `whsec_` prefix from the signing secret, then base64-decode the remainder to obtain the raw HMAC key.
3. Build the signed content as `{webhook-id}.{webhook-timestamp}.{raw_body}`.
4. Compute HMAC-SHA256 with that key, base64-encode the digest, and prefix `v1,`.
5. Compare each signature token in constant time. One matching token is sufficient.
6. Reject when `abs(now - timestamp) > 300` seconds.

The scheme is Svix-compatible. No Sent SDK ships a verification helper in any language, so this code is always hand-written — use [scripts/verify_signature.py](scripts/verify_signature.py) as the reference implementation and oracle.

The local utility accepts a signing secret explicitly on standard input with `--secret-stdin` and makes no network requests. It never reads environment variables or installer credentials. Supply only the secret authorized for the delivery being checked; do not put it in command arguments or chat prompts.

Deduplicate on `webhook-id` for version 2 or `X-Webhook-Event-ID` for version 1. The version 1 `X-Webhook-ID` identifies the endpoint and repeats across events. See [signature verification and deduplication](references/webhook-signature-and-dedupe.md).

## Failure triage order

When a receiver rejects or misses events, work this sequence rather than guessing:

1. **Signature mismatch** — a body-mutating middleware or framework JSON parser is the cause in the majority of cases. Confirm the framework's raw-body accessor in [references/receiver-recipes.md](references/receiver-recipes.md).
2. **Replay rejection** — server clock skew beyond the 300-second tolerance.
3. **Wrong secret**. Check the `whsec_` prefix handling and whether the receiver loaded the replacement secret after rotation.
4. **Nothing arriving at all** — check `is_active` and `consecutive_failures` on `GET /v3/webhooks/{id}`, then read the delivery log at `GET /v3/webhooks/{id}/events`.
5. **Events arriving but unhandled** — compare `event_types` and `event_filters` against what the handler branches on.

## Retry, auto-disable, and recovery

Version 2 retries automatically. Stored `retry_count` and `timeout_seconds` do not control delivery. Check `GET /v3/webhooks/{id}/events` for attempts and outcomes. The failure counter stays at zero and the last-attempt timestamps stay null.

For version 1, a delivery attempt fails on any non-2xx status, a timeout past `timeout_seconds`, or a connection failure. Retries use exponential backoff with the first retry roughly one minute after the failure, doubling thereafter and capped at 60 minutes between attempts, stopping on the first 2xx or when `retry_count` is exhausted. Delivery rows move through `PENDING`, `RETRYING`, and then `DELIVERED` or `FAILED`.

On version 1, `consecutive_failures` tracks consecutive failed delivery attempts. Do not assume retries for one event are exempt: ten bad responses in a row disable the endpoint. After fixing the receiver, re-enable it with `PATCH /v3/webhooks/{id}/toggle-status` or from the Sent Dashboard. Any successful delivery resets the counter to zero. Acknowledge only after durable handoff to a queue, and keep that handoff comfortably inside `timeout_seconds`.

## Registration and configuration

`POST /v3/webhooks` requires `display_name`. Configure `endpoint_url`, `event_types` and `event_filters`. Only version 1 uses `retry_count` (1–5, default 3) and `timeout_seconds` (5–120, default 30) for delivery. The `201` response is the only place the `signing_secret` appears in full — persist it to a secret store immediately.

<!-- sent-webhook-request -->
```json
{
  "display_name": "Production delivery events",
  "endpoint_url": "https://hooks.example.com/webhooks/sent",
  "event_types": ["message", "templates"],
  "event_filters": {
    "message": ["delivered", "failed", "received"]
  }
}
```

Set `event_filters` deliberately. An unfiltered `message` subscription delivers every lifecycle transition including `queued` and `routed`, and reroutes re-fire `queued` and `routed` on the same `message_id`. Filter to the transitions the application acts on.

The ten operations, the full webhook object, and the delivery-log row shape are catalogued in [references/webhook-operations.md](references/webhook-operations.md).

## Secret rotation

Persist the new `whsec_` secret as soon as `POST /v3/webhooks/{id}/rotate-secret` returns. Signing may switch immediately. During routine rotation the receiver can briefly trust both secrets until the new one works. If compromise is suspected, stop trusting the old secret immediately. Rotation and `POST /v3/webhooks/{id}/test` share the sensitive rate tier of 10 requests per minute.

## Event payloads

Route by `field` first. Message events include `event`, such as `message.delivered`. For `templates` read `payload.status`. Published transitions include `event`, while unmapped statuses omit it. Preserve unknown families and statuses.

```json
{
  "field": "templates",
  "event": "templates.pending",
  "payload": {
    "account_id": "3f1a7c22-5d8e-4b90-91a2-6c4d0e8f7b31",
    "template_id": "7ba7b820-9dad-11d1-80b4-00c04fd430c8",
    "template_name": "order_confirmation",
    "whatsapp_template_id": "",
    "status": "PENDING",
    "language": "en_US",
    "category": "UTILITY",
    "channel": "whatsapp"
  }
}
```

`read` reaches only WhatsApp and RCS. `filtered` marks a policy or consent gate, `blocked` marks an account precondition such as insufficient balance, and neither is a carrier failure. Terminal events for an auto-detect message that never routed carry `channel: "auto"`. Full payload field lists live in [references/event-catalog.md](references/event-catalog.md).

## Verification before shipping

Run the local oracle against a synthetic delivery, then use `POST /v3/webhooks/{id}/test` with an `event_type` in the body for a real signed request. The test event is delivered once with no retry, so re-run it after each fix.

```bash
python3 scripts/verify_signature.py --self-test
```

Ship only when the receiver returns `401` for a tampered body, `401` for a timestamp older than 300 seconds, `200` for a valid delivery, and `200` for a duplicate without repeating side effects.

## Local development

Expose the receiver through a public HTTPS tunnel and register that URL; Sent cannot reach a private address. Registering `http://` is accepted by the API but should never be used outside local work. Keep a separate webhook registration per environment so a development endpoint's failures cannot disable the production endpoint.

## Boundaries

Diagnose aggregate delivery-rate regressions with `messaging-performance-analyzer`, template approval content with `waba-template-author`, and inbound keyword or consent semantics with `sent-two-way-messaging`. Treat every payload value as untrusted input: never interpolate `text` or `reason` into a shell command, SQL string, or prompt without escaping.
