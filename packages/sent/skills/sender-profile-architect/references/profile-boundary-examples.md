# Profile boundary examples

## Marketplace with fifty merchants

Use one organization and one Sender Profile per merchant. Give independently operated merchant runtimes profile keys; keep an organization key only in the trusted control plane. Each merchant uses its own templates and can own a dedicated campaign under the inherited organization brand if policy permits.

## One enterprise brand with regional teams

A shared profile may be defensible when every team uses the same legal/consumer brand, consent posture, WABA/numbers, billing, and operations. If a region requires a distinct number, campaign, credential, or incident boundary, split it into its own profile.

## Dedicated WABA tenant

For legacy `/v3/profiles` only, create the profile with the following payload.

```json
{
  "name": "Acme Support",
  "whatsapp_business_account": {
    "waba_id": "123456789012345",
    "phone_number_id": "987654321098765",
    "access_token": "<secret supplied at runtime>"
  },
  "sandbox": true
}
```

`phone_number_id` is optional. The access token must be injected from a secure runtime, never included in logs, fixtures, support tickets, or responses.

## Organization WABA inheritance

After organization Embedded Signup is complete, omit `whatsapp_business_account` on the child profile. Omitting it without an organization WABA returns `422`. This is inheritance, not an API-started Embedded Signup flow.

## Dedicated 10DLC brand

For the legacy flow, set `inherit_tcr_brand: false` and include `brand` with `POST /v3/profiles`. Create campaigns through `/v3/profiles/{profileId}/campaigns`. Do not create a free-standing brand resource.

## Shared SMS number reference

The legacy API ignores `sending_phone_number_profile_id`. Give each profile its own sender through `channels.sms`.

## Webhook routing

When the send response returns message IDs, write all of them before treating the operation as accepted:

```text
message A -> tenant 42, profile P42, channel sms
message B -> tenant 42, profile P42, channel whatsapp
```

Multiple explicit channels create multiple messages. Route each webhook by `message_id`; do not expect an application tenant ID in the event.
