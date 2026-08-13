# t5-webhook-stability
### Signature Verification, Idempotency, and Safe Retries for Inbound Webhooks

---

## What problem does this solve?

p6-voice-agent already depends on Vapi sending webhooks for call events, and HMAC-signed webhooks are how nearly every production API pushes events at you (payment providers, telematics platforms with push mode, e-sign services). Get this wrong and you get one of two failure modes that are both bad: (1) you trust unsigned payloads and someone spoofs a fake "invoice paid" event, or (2) the provider retries a webhook you already processed (all major providers do — Stripe retries for 72 hours) and you double-charge, double-alert, or double-count a fuel transaction.

This project builds a bulletproof webhook receiver once, against Stripe (because its CLI gives you a perfect local sandbox with signed, replayable events), so the pattern is muscle memory before you touch Vapi's or any telematics vendor's HMAC scheme for real.

---

## Why each tool exists

| Tool | Why |
|---|---|
| **Stripe CLI (`stripe listen`, `stripe trigger`)** | Forwards real Stripe-signed webhook events to localhost without needing a public tunnel — the cleanest webhook sandbox available for free |
| **FastAPI / Flask** | Minimal webhook receiver — raw request body access matters (signature verification needs unparsed bytes, not the JSON-decoded object) |
| **Supabase `webhook_events` table** | `event_id UNIQUE` constraint — the actual idempotency mechanism, not application logic |
| **Redis or Postgres `SELECT ... FOR UPDATE SKIP LOCKED`** | Background job dispatch — verify + enqueue + return 200 immediately, never process inline |
| **`stripe events resend`** | Replay the exact bytes of a previously delivered event — the only reliable way to test your idempotency store against a real signed payload |

---

## What you'll understand when done

- Why signature verification must happen against raw, unparsed bytes — and why "verify then `json.loads()`" is the correct order, never the reverse
- The idempotency pattern that actually works in production: `event_id` as a unique DB constraint, insert-or-skip, not an in-memory set (which dies on restart and doesn't survive multiple worker instances)
- Why you ACK (return 200) the instant the event is verified and queued — not after your business logic finishes — and what breaks if you don't (the provider times out and retries, compounding the problem)
- How to safely replay a webhook against your own handler for debugging, without breaking idempotency guarantees
- The difference between "at-least-once delivery" (what every webhook provider promises) and "exactly-once processing" (what your idempotency layer has to manufacture yourself)

---

## Data source

**Stripe CLI, test mode** — 100% free, no real payment methods needed:
- `stripe listen --forward-to localhost:8000/webhook` — starts a local tunnel, prints the signing secret for that session
- `stripe trigger payment_intent.succeeded` (and other event types) — generates canonically correct, properly signed test events
- `stripe events resend evt_xxx` — re-delivers the exact bytes of a past event, ideal for idempotency testing
- Zero external account setup beyond a free Stripe account in test mode

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Install Stripe CLI, `stripe listen`, note the signing secret | ✋ Confirm events arriving raw at a `print()`-only endpoint |
| 2 | Implement signature verification by hand against raw bytes (don't use the SDK helper yet — understand the HMAC comparison first) | ✋ Trigger event, verify signature check passes |
| 3 | Swap in the official Stripe SDK verifier, confirm identical result | ✋ Compare both approaches |
| 4 | Create `webhook_events` table: `event_id UNIQUE`, `payload JSONB`, `status`, `received_at` | ✋ Verify schema |
| 5 | Insert-or-skip on `event_id` before doing anything else — return 200 either way | ✋ Fire the same event twice via `stripe events resend`, confirm second is skipped |
| 6 | Move business logic (e.g., "mark invoice paid") to a background job triggered after insert, not inline in the handler | ✋ Confirm webhook responds in <200ms |
| 7 | Simulate a slow/crashing handler — verify Stripe's retry doesn't create duplicate side effects | ✋ Kill the worker mid-processing, restart, confirm no double-processing |
| 8 | Add a dead-letter path: after N failed processing attempts, flag the event for manual review instead of retrying forever | ✋ Force a permanent failure, verify it lands in the dead-letter state |

---

## End state

A webhook receiver that correctly verifies signatures against raw bytes, is immune to duplicate delivery, responds fast enough to never trigger provider-side retries under normal load, and fails safely instead of silently when something breaks downstream. Port this directly onto Vapi's `X-Vapi-Signature` HMAC scheme next, and later onto Samsara's webhook push events (see t7).
