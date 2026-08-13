# t7-multi-vendor-telematics-adapter
### Normalizing Multiple Telematics Vendors Behind One Interface

---

## What problem does this solve?

t3 built a real, production-shaped GeoTab worker — but a real fleet advisory business doesn't get to pick its clients' telematics vendor. One client runs GeoTab, another runs Motive (formerly KeepTruckin), another runs Samsara. All three expose the same underlying concepts (vehicle locations, trips, engine faults, driver events) through completely different auth schemes, data shapes, and delivery models: GeoTab is session-auth + polling, Motive is OAuth2 + polling, Samsara is OAuth2 + **webhook push** (event-driven, not polled).

This project builds the adapter layer: one internal schema, one `TelematicsProvider` interface, three implementations behind it. This is the actual architecture problem of a multi-tenant fleet analytics firm — the moment you sign a client on a different vendor than your first client, you either have this abstraction or you have a fork in your codebase per vendor.

---

## Why each tool exists

| Tool | Why |
|---|---|
| **Traccar demo server** | Session-auth polling — real, live, moving GPS data from a device you control (your own phone), zero gatekeeping |
| **Your own OSRM simulator, exposed behind a hand-rolled OAuth2 layer** | Poll-based, OAuth2-secured "Vendor #2" — you write both sides (the fake vendor's token endpoint and your client), guaranteeing real moving data without depending on any real vendor's hardware requirements |
| **Your own OSRM simulator, exposed as a webhook pusher** | "Vendor #3," push-based instead of polled — reuses t5's HMAC-signing/verification pattern, guarantees real moving data arriving as events instead of on request |
| **Python `Protocol` / ABC** | Define `TelematicsProvider` as an interface: `get_vehicles()`, `get_current_location(vehicle_id)`, `get_recent_faults(vehicle_id)` — each vendor implements it differently underneath |
| **Supabase `telematics_snapshots`** | One normalized table all three adapters write into — same schema regardless of source vendor |

---

## What you'll understand when done

- Why an adapter/interface pattern earns its complexity the moment you have more than one vendor — and why building it for a single vendor first (t3) before generalizing is the right order, not premature abstraction
- The concrete difference between polling (you ask, on your schedule) and webhook push (they tell you, on theirs) as integration architectures, and why some vendors only offer one
- How to normalize wildly different vendor field names/units (e.g., odometer in km vs. miles, different fault code taxonomies) into one internal schema without losing vendor-specific detail you might need later
- How `source_system` as a column (not a separate table per vendor) keeps your downstream dbt models vendor-agnostic — same pattern from t2-fuel-pipeline, now proven across three real telematics APIs instead of one
- Where the abstraction leaks: what happens when Samsara pushes a webhook and GeoTab needs polling on the same "get me current status" request from the portal

---

## Data source — fully self-sufficient by design (Aug 2026)

Every real telematics vendor (GeoTab, Samsara, Motive) has a gap for this specific project: GeoTab and Samsara gate sandbox access behind partner approval, and Motive's dummy fleet gives you real records but no moving GPS (that requires physical ELD hardware). None of that should block a project whose actual point is the *adapter pattern*, not any specific vendor's API — so the three "vendors" below are guaranteed available today, with real moving data, because you control all three:

- **Vendor #1 (poll-based, session auth) — Traccar demo server** (`demo.traccar.org`, open self-registration). Install the free Traccar Client app on your own phone and walk/drive around — genuinely live, moving GPS data from a real device, polled via Traccar's real REST API.
- **Vendor #2 (poll-based, OAuth2) — your own OSRM simulator, wrapped in a hand-rolled OAuth2 layer.** Reuse t3's OSRM-based simulator worker (real road-network routes, interpolated GPS pings), but put it behind a small FastAPI service that implements the OAuth2 authorization-code flow yourself (issue a `code`, exchange it for a token, expire and refresh it) — same shape as t4's QuickBooks flow, same shape Motive's real API would present, except you own both sides so there's no dependency on anyone else's account setup or hardware.
- **Vendor #3 (push-based, webhook) — the same OSRM simulator, reconfigured to push instead of being polled.** On an interval, it POSTs signed vehicle-event payloads to your webhook endpoint (reuse t5's HMAC-signing/verification pattern exactly). This is the event-driven counterpart to polling — real moving data, arriving as events instead of on request.

**Optional bonus, strictly after the core project works:** if you later get approved for GeoTab's MyPreview demo database, Samsara's Technology Partner sandbox, or want to layer Motive's real OAuth2 flow on top of its dummy-fleet static records, port the corresponding adapter over — the `TelematicsProvider` interface won't change, only the implementation underneath it. Treat this as a nice-to-have stretch goal, not a requirement — the project is complete and fully demonstrates the adapter pattern without it.

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Define the `TelematicsProvider` interface: `get_vehicles()`, `get_current_location()`, `get_recent_faults()`, `get_trips()` | ✋ Review interface shape before implementing anything |
| 2 | Wrap t3's Traccar worker to conform to the interface (refactor, don't rewrite) | ✋ Confirm identical output through the new interface |
| 3 | Build the OAuth2 layer around your OSRM simulator (Vendor #2): a minimal `/authorize` + `/token` endpoint issuing and refreshing tokens (reuse t4's client-side refresh logic) | ✋ Complete a full authorize→exchange→refresh cycle against your own server |
| 4 | Implement `Vendor2Provider` against the interface — map field names/units to your internal schema | ✋ Compare output shape to Vendor #1's (Traccar) for the same conceptual data |
| 5 | Reconfigure a second OSRM simulator instance to push instead of being polled (Vendor #3) — has its own HMAC signing key, POSTs vehicle events to your endpoint on an interval | ✋ Confirm signed payloads arrive |
| 6 | Register the webhook endpoint (reuse t5's signature verification + idempotency pattern) | ✋ Trigger an event, confirm it lands normalized in `telematics_snapshots` |
| 7 | Implement `Vendor3Provider` — note it's push-driven, so `get_current_location()` reads the *last received* webhook snapshot instead of calling out live | ✋ Confirm the interface still works even though the underlying mechanism is inverted |
| 8 | Build a `clients` table mapping each simulated client to their provider type, and one worker loop that dispatches to the right adapter per client | ✋ Simulate 3 clients, one per vendor, verify all three land in the same normalized table |
| 9 | Write one dbt staging model on top of `telematics_snapshots` that's completely agnostic to which vendor the data came from | ✋ Confirm the model works identically regardless of `source_system` |

---

## End state

One normalized telematics layer fed by three structurally different vendor integrations — two polling (different auth), one push. This is the actual shape fleet-platform's `p14-telematics` worker needs the moment you sign a second client on a different GPS provider than your first.
