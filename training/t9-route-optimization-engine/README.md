# t9-route-optimization-engine
### Static VRP Solving → Dynamic Mid-Shift Re-Optimization → Portal Integration

---

## What problem does this solve?

This is the project from your dynamic re-routing scenario, built in three deliberately separated layers so each piece is learnable on its own instead of one overwhelming system:

**Layer 1 — Static routing (the "old tech" baseline).** Given a depot and N stops, compute the mathematically optimal (or near-optimal) route for each of M vehicles, respecting capacity and time-window constraints. This is the classic Vehicle Routing Problem (VRP) — genuinely 60-year-old operations research — solved today by fast open-source solvers instead of hand-tuned heuristics.

**Layer 2 — Dynamic re-optimization (the actual hard part).** Re-solve the same problem mid-shift when the world changes: a road closes, a stop gets cancelled, a driver flags fatigue. The engineering challenge isn't the math — it's re-solving fast enough (seconds, not minutes) and pushing the update to a driver without them noticing a 90-second freeze.

**Layer 3 — Portal integration.** Surface it: a dispatcher sees routes on a map, a disruption fires, the map updates live. This is the piece you specifically said you want to test — wiring a new capability into fleet-platform's existing Next.js portal + Supabase + job_runs architecture, not just running a script in a terminal.

---

## Why each tool exists

| Tool | Why |
|---|---|
| **OSRM (Open Source Routing Machine)** | Self-hosted, free, unlimited road-network routing on real OpenStreetMap data — computes actual drive times/distances between stops, not straight-line guesses. No API key, no per-request cost, no rate limit. |
| **VROOM (Vehicle Routing Open-source Optimization Machine)** | MIT-licensed C++ VRP solver with a clean HTTP API — feed it a depot, vehicles (with capacity/time windows), and jobs (stops with their own time windows); it returns optimized routes in milliseconds by calling out to OSRM for real travel times under the hood. |
| **Amazon Last-Mile Routing Research Challenge dataset** | 9,184 real historical delivery routes across 5 US metros, free via `aws s3 sync --no-sign-request` — realistic stop counts, time windows, and package data instead of made-up numbers |
| **CVRPLIB / Solomon benchmark instances** | Classic academic VRP test instances with known optimal/best-found solutions — lets you verify your solver setup is actually finding good routes, not just *a* route |
| **Open-Meteo API** | Free, no-key weather API — real weather data to overlay as a plausible disruption trigger (e.g., "if precipitation > X mm/hr on this segment, increase its travel-time weight") |
| **Next.js + Leaflet** (already in fleet-platform's portal stack) | Map rendering — Leaflet is free, open-source, no API key required for the base map tiles (OpenStreetMap tiles), and pairs naturally with OSRM/VROOM's OSM-based coordinate system |
| **Supabase Realtime** | Push route updates to the portal the instant a re-optimization completes — the same "live update" mechanism the portal already uses elsewhere, now driven by a routing event instead of a job_runs poll |

---

## What you'll understand when done

- What a VRP solver actually needs as input (a distance/time matrix, vehicle capacities, time windows) and why the "matrix" part is why OSRM and VROOM are a pair, not two unrelated tools
- The difference between solving a VRP once (Layer 1) and re-solving it under time pressure with most of the previous solution still valid (Layer 2) — why you don't throw away the whole route, you perturb it
- How to model a "disruption" as a constraint change VROOM can consume: a closed road becomes a very high edge weight in OSRM, not a special case in your own code
- Why the driver-facing side has to be "here's your new route," not "here's a diff of your route" — the UX simplicity requirement that shapes the whole delivery layer, same principle Onfleet's differentiation is built on
- How to wire a computationally real backend process into fleet-platform's existing job_runs + Supabase + portal architecture without inventing a new pattern for it

---

## Data sources

**Road network (free, unlimited):**
- OpenStreetMap extract for Ontario/GTA via Geofabrik (`download.geofabrik.de/north-america/canada/ontario.html`) — pick a small sub-region (e.g., just Toronto) to keep OSRM's preprocessing fast
- Run OSRM locally via Docker — no API key, no rate limit, no cost, ever

**Realistic stop patterns and time windows (real-world, free):**
- 2021 Amazon Last-Mile Routing Research Challenge dataset — `aws s3 sync --no-sign-request s3://amazon-last-mile-challenges/almrrc2021/ ./data/` (~3.1GB). Real route/stop/package-level data for 9,184 historical routes across 5 metros. CC BY-NC 4.0 licensed — free for this kind of learning project. Use the stop counts, sequencing, and time-window patterns as realistic input shapes even though the actual coordinates are US, not Toronto (reproject stop *patterns*, not literal coordinates, onto your GTA depot).

**Solver validation (free, classic academic benchmarks):**
- CVRPLIB / Solomon instances via the `vrplib` Python package — 56 instances with known best-found solutions. Solve these first, compare your solver's output against the published optimal, before trusting your setup on your own synthetic data.

**Disruption inputs (free, real):**
- Open-Meteo (`open-meteo.com`) — free, no API key, real historical + forecast weather data for any lat/lon, used to overlay a real (not fabricated) weather signal onto specific route segments
- Road closures: simulated by you (there's no free, real-time, granular incident feed without a paid tier from Google/HERE/TomTom) — inject a closure by setting a specific OSM way's weight to effectively infinite in your local OSRM instance and re-request the route; this is a completely legitimate way to test the *system's* response even though the closure itself is synthetic
- Driver fatigue: simulated flag — you already have p15-pred-maintenance's risk-scoring pattern in the main repo to borrow the "rising risk score over time" shape from; here it just triggers a stop-reassignment instead of a maintenance alert

---

## Build order

### Layer 1 — Static VRP

| Step | What | Stop before next step |
|---|---|---|
| 1 | Get OSRM running locally in Docker against a small Ontario/GTA extract | ✋ Query one route manually via OSRM's HTTP API, confirm sane drive times |
| 2 | Get VROOM running, pointed at your local OSRM instance | ✋ Solve a trivial 1-vehicle, 3-stop problem by hand-typed input, sanity-check the output |
| 3 | Download 2–3 Solomon/CVRPLIB instances via `vrplib`, solve them with VROOM, compare against published best-found solutions | ✋ Confirm you're within a few % of known-optimal |
| 4 | Pull a slice of the Amazon Last-Mile dataset, reshape it onto a synthetic GTA depot (real stop *counts* and *time windows*, projected onto real Toronto coordinates) | ✋ Review the reshaped input |
| 5 | Solve the full 40-vehicle, ~25-stops-each problem from your original scenario using this reshaped data | ✋ Visualize the routes (even just matplotlib) before building any UI |

### Layer 2 — Dynamic re-optimization

| Step | What | Stop before next step |
|---|---|---|
| 6 | Inject a road closure (max-weight one OSM way near a busy route), re-request the affected vehicle's route | ✋ Confirm the new route actually avoids the closure |
| 7 | Add an Open-Meteo weather overlay — increase travel-time weight on segments under a precipitation threshold | ✋ Compare route timing with/without weather active |
| 8 | Add a synthetic "driver fatigue" flag on one vehicle after N simulated hours — reassign 1–2 of that vehicle's remaining stops to a nearby under-capacity vehicle and re-solve both affected routes (not the whole fleet) | ✋ Confirm only the 2 affected vehicles' routes change |
| 9 | Build the re-optimization loop: a background worker that watches for disruption events (closure/weather/fatigue) and re-solves only the affected subset of vehicles, not the entire 40-vehicle problem every time | ✋ Time a re-solve — should be seconds, not the full initial solve time |

### Layer 3 — Portal integration

| Step | What | Stop before next step |
|---|---|---|
| 10 | Add a `routes` + `route_stops` table to Supabase, `client_id` on every row (same multi-tenant pattern as the rest of fleet-platform) | ✋ Verify schema |
| 11 | Build a simple portal page: Leaflet map, render all 40 vehicles' routes as colored polylines pulled from `route_stops` | ✋ Confirm it renders against your Layer 1 static solve |
| 12 | Wire Supabase Realtime: when the Layer 2 worker re-solves a route, the portal map updates the affected polyline live, no page refresh | ✋ Trigger a disruption from a terminal, watch the map update in the browser |
| 13 | Add a manual "trigger disruption" button in the admin portal (close a road, flag a driver fatigued) — lets you demo the whole system end-to-end without touching code | ✋ Full demo: click button, watch two vehicles' routes change on the map within seconds |

---

## On the TREK repo you flagged

Not much to borrow architecturally — TREK's "route optimisation" is a simple auto-sort-and-export-to-Google-Maps feature for a travel itinerary app (nearest-neighbor ordering of places, not a capacitated VRP solver, no time windows, no re-optimization, no telematics). The one thing worth glancing at is how it renders routes with Leaflet/Mapbox GL and handles GPX/KML import — a reasonable reference for Layer 3's map UI — but the actual optimization engine underneath your project (VROOM/OSRM) is a different order of problem than what TREK solves.

---

## End state

A locally-run engine that solves a real 40-vehicle VRP against real road-network data, re-optimizes a specific subset of routes in seconds when a disruption fires (road closure, weather, driver fatigue), and pushes the update live to a portal map — the full shape of the scenario you described, built on entirely free data sources and self-hosted tools, with a clean seam (VROOM/OSRM behind an interface) if you ever want to swap in a paid provider's live traffic feed later.
