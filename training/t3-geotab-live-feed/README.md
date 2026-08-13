# t3-geotab-live-feed
### GeoTab Polling Worker — Live Data into a Multi-Tenant Warehouse

---

## What problem does this solve?

A fleet advisory business with 20 clients needs data from 20 separate GeoTab databases flowing into one warehouse, continuously, without human intervention. The data has to be current enough to stop an invoice before it's paid — which means when a shop calls at 2pm saying "Truck 7 needs $1,400 in brake work," you need to know the truck's odometer reading from 30 seconds ago, not from last month's CSV export.

This project builds that worker:

1. Connect to GeoTab's API using a service account (demo account — no real client needed)
2. Poll `GetFeed` every 30 seconds, adaptively
3. Persist the `toVersion` token so the worker survives restarts without re-processing old data
4. Write GPS logs, trips, engine faults, and exceptions into Supabase
5. Simulate multiple clients — the same worker handles all of them

---

## Why each tool exists

| Tool | Why |
|---|---|
| **mygeotab Python SDK** | Official GeoTab client — handles authentication, session management, `GetFeed` calls |
| **psycopg2** | Write rows into Supabase via direct Postgres connection |
| **Supabase** | Multi-tenant warehouse — same database as t1/t2, different tables |
| **python-dotenv** | Credentials per "client" stored as env vars |
| **GeoTab demo API** | `demo.geotab.com` — public, no account needed, real data structure |

---

## What you'll understand when done

- The difference between polling and webhooks in practice — you write the polling loop yourself
- How the `toVersion` token works: GeoTab's version-based incremental sync pattern
- How to build a multi-tenant worker that loops through clients without spinning up separate processes
- What GeoTab data actually looks like: `LogRecord` (GPS), `Trip`, `ExceptionEvent`, `FaultData` types
- How adaptive polling works — why you call immediately when data is waiting vs back off when parked
- Why this architecture scales to 50+ clients without adding infrastructure

---

## Data source — reality check (Aug 2026)

The old "public" `demo@geotab.com` / `demo` credentials that used to circulate in tutorials are no longer a reliable path in. GeoTab now routes sandbox-style access through **MyPreview** (`myadmin.geotab.com`), which is built for existing Customers/Partners testing pre-production releases — not an open developer signup. There is a **"Create a Demo Database"** option inside that flow (10–50 simulated vehicles, no partner status required) that's worth trying first since it's genuinely self-serve, but treat it as a bonus, not the primary path — don't let it block you starting this project.

**Primary path — build the vendor yourself:**

1. **Traccar demo server** (`demo.traccar.org`) — open self-registration, no gatekeeping, no waiting on anyone's approval. Traccar is a real open-source GPS platform with its own REST API and WebSocket push. Install the free **Traccar Client** app on your own phone, register a device, and you have one genuinely live, real GPS feed to poll or subscribe to. This teaches the same session-based-API skill GeoTab would — different vendor name, identical muscle. One real device isn't enough to practice multi-tenant polling at volume, which is where step 2 comes in.

2. **Self-built OSRM + simulator worker** — for the 10–50 simulated vehicles you actually need to practice multi-client polling: download a free Ontario/GTA OpenStreetMap extract from Geofabrik, run OSRM locally in Docker (free, unlimited, no API key), compute a real road-network route between a depot and N random stops per vehicle, then write a small worker that walks each vehicle along its route and interpolates a GPS point every few seconds — physically plausible pings on real roads, not straight-line teleporting. This *is* the vendor now: you decide whether it exposes a `GetFeed`-style poll endpoint (mirroring GeoTab exactly) or pushes via webhook (mirroring Samsara for t7). Building "the fake vendor" is itself excellent practice — you'll understand incremental-sync tokens and polling cadence better having implemented both sides.

3. **Kaggle "Levin Vehicle Telematics" dataset** (`kaggle.com/datasets/yunlevin/levin-vehicle-telematics`) — real sensor data from ~30 vehicles over 4 months: GPS-derived speed, accelerometer readings, coolant temp, diagnostic trouble codes. OSRM simulation won't give you realistic fault codes or sensor noise — this dataset does. Use it as a **replay** source: read historical rows and emit them at real-time pace, exactly the shape a live feed would arrive in, to exercise your ingestion pipeline against real-world sensor irregularities (gaps, corrupt rows, out-of-order timestamps).

This database has real-looking fleet data: multiple vehicles, historical trips, fault codes, exceptions — whichever combination of the above you use, you'll have everything you'd see in a real client's database, without waiting on a vendor's approval queue.

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Connect to demo API, authenticate, pull the vehicle list | ✋ Review vehicle data |
| 2 | Call `GetFeed` once manually — see what a raw response looks like | ✋ Understand the token |
| 3 | Create Supabase tables: `gps_logs`, `trips`, `engine_faults`, `feed_cursors` | ✋ Verify schema |
| 4 | Write `poll_once.py` — single GetFeed call → parse → insert into Supabase | ✋ Verify rows |
| 5 | Add `toVersion` persistence: read cursor from `feed_cursors`, write it back after each poll | ✋ Restart worker, verify no duplicates |
| 6 | Build the adaptive loop: immediate re-poll when full page returned, back off when empty | ✋ Watch it run for 5 minutes |
| 7 | Add multi-client support: `clients` table in Supabase, worker loops through all rows | ✋ Simulate 3 clients |
| 8 | Add error handling: session expiry re-auth, transient network failures, dead client detection | ✋ Kill the network, verify recovery |
| 9 | Deploy to Railway — worker runs 24/7 without your laptop | ✋ Verify data flowing in Supabase after 1 hour |

---

## End state

A Railway-deployed polling worker pulling live GeoTab data into Supabase for multiple simulated clients. This is the core of the fleet platform's data layer — the same worker that will connect to real client databases once you have them.
