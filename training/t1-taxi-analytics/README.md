# T1 — Taxi Analytics (Training Project)

## What This Is

A production-grade learning project. NYC taxi trip data, loaded into Supabase, transformed
by dbt, visualized in a Next.js portal deployed to Vercel.

The subject matter (taxi rides) doesn't matter. What matters is every technical pattern here
transfers 1:1 to the fleet platform. You build this first so you understand the system before
a real client's data is at stake.

---

## The Problem We're Solving (and How)

**Problem:** 3 million rows of raw taxi trip data. We need to turn it into something
a business can read — monthly revenue by pickup zone, trip counts, patterns.

**How we solve it, layer by layer:**

```
Raw Data (NYC TLC parquet files — public, no API key needed)
        ↓  Python + pandas loads it
Supabase prod schema  (raw, messy, exactly as downloaded)
        ↓  dbt transforms it
Supabase analytics schema  (clean, aggregated, query-ready)
        ↓  Next.js reads it
Vercel portal  (bar chart: monthly revenue by zone)
```

Each layer has one job. No layer skips ahead. This is the same architecture the fleet
platform uses — raw worker output → dbt models → portal reads analytics schema only.

---

## Why Each Tool Exists

**Python + pandas** — loads the parquet files into Postgres. One script, runs once.
The fleet equivalent: a Railway worker that loads invoice data or GeoTab pings.

**dbt** — transforms raw data into analytics tables using SQL. You write SELECT statements;
dbt handles creating the tables, tracking dependencies, and running tests.
The fleet equivalent: every model in `data/dbt/` that powers the portal.

**Supabase** — the database. Two schemas matter here:
- `prod` — raw data (Python writes here)
- `analytics` — clean data (dbt writes here, portal reads here)
The portal never touches `prod`. This separation is the rule across the entire fleet platform.

**Next.js on Vercel** — one page, one chart. Reads from `analytics.fct_monthly_zone_revenue`.
The fleet equivalent: every page in `apps/portal/`.

---

## What You Will Understand When This Is Done

Not just "it works" — you'll be able to explain:

1. **What dbt actually does**: it's a SQL compiler that turns `.sql` files into views and
   tables, tracks dependencies between them, and runs tests against the results.

2. **What a DAG is**: the dependency map dbt builds from your `ref()` calls.
   `fct_trips` depends on `int_trips_unioned` depends on `stg_yellow_tripdata`.
   dbt builds them in the right order automatically.

3. **Why staging → intermediate → marts**: staging cleans raw data, intermediate joins
   multiple staged sources, marts are the final tables the portal reads. Each layer absorbs
   schema changes from the layer below so nothing upstream breaks.

4. **What incremental models do**: instead of rebuilding 3M rows every night, an incremental
   model only processes new rows added since the last run. The fleet fact tables will use this.

5. **How the portal reads data**: supabase-js calls PostgREST, which talks to Postgres.
   The portal authenticates with the anon key (no RLS here — public data).
   The fleet portal adds RLS on top of this exact same pattern.

6. **What a production deployment looks like**: dbt running on a schedule, portal on Vercel,
   database on Supabase. You'll have hit every real deployment problem once in a safe context.

---

## Tech Stack

| Layer | Tool | Why |
|-------|------|-----|
| Data source | NYC TLC parquet files | Public, large enough to be real, no API key |
| Data loading | Python + pandas + SQLAlchemy | Same pattern as all fleet workers |
| Database | Supabase (separate project from fleet) | Isolated — mistakes here don't touch prod |
| Transformation | dbt-postgres | Same dbt version used in fleet platform |
| Frontend | Next.js 14 (App Router) | Identical to fleet portal stack |
| Deployment | Vercel (portal) | Same as fleet portal |

**Database schemas:**
- `prod.*` — raw taxi data, loaded by Python
- `analytics.*` — dbt output (views and tables the portal reads)

---

## Project Structure (what we'll build)

```
t1-taxi-analytics/
├── README.md                     ← this file
├── CLAUDE.md                     ← Claude Code context for this project
├── load_data.py                  ← downloads parquet → loads into prod schema
├── taxi_rides_ny/                ← dbt project (copied from zoomcamp, not modified)
│   ├── dbt_project.yml
│   ├── profiles.yml              ← dbt connection config (Supabase port 5432)
│   ├── models/
│   │   ├── staging/              ← views over prod.* (clean column names, types)
│   │   ├── intermediate/         ← joins between staging models
│   │   └── marts/                ← tables the portal reads
│   └── seeds/                    ← static lookup data (taxi zones)
└── portal/                       ← Next.js app
    ├── app/
    │   └── page.tsx              ← one bar chart: monthly revenue by zone
    └── package.json
```

---

## What This Is NOT

- Not a fleet business project. No client data, no invoices, no vehicles.
- Not a throwaway vibe-coding exercise. Every file is understood before it's written.
- Not a copy-paste of the zoomcamp code. The dbt models are reused but the loading
  script, portal, and deployment are built here from scratch.

---

## Build Order (incremental — each step has its own approval gate)

| Step | What | Why first |
|------|------|-----------|
| 1 | Create Supabase project + confirm connection | Nothing else works without this |
| 2 | Write and run `load_data.py` | Data must be in Postgres before dbt can read it |
| 3 | Configure dbt profiles + run `dbt debug` | Confirm dbt can connect before running models |
| 4 | Run `dbt run` and read the output | See the DAG execute, understand what each model built |
| 5 | Run `dbt test` and read the schema.yml | Understand what tests fire and why |
| 6 | Build the Next.js portal locally | Confirm the data is readable from the frontend |
| 7 | Deploy portal to Vercel | Production deployment, real URL |
| 8 | Verify end-to-end: parquet → Supabase → dbt → Vercel | Definition of done |

Each step stops for review before the next one starts.

---

## Fleet Platform Connection (why this transfers)

Every pattern here has a fleet equivalent:

| Here (taxi training) | Fleet platform |
|----------------------|----------------|
| `load_data.py` loads parquet | Railway worker loads GeoTab pings / invoice data |
| `prod.yellow_tripdata` | `public.telematics_snapshots` |
| `staging/stg_yellow_tripdata.sql` | `staging/stg_telematics.sql` |
| `marts/fct_trips.sql` (incremental) | `marts/vehicle_utilization.sql` (incremental) |
| `analytics.fct_monthly_zone_revenue` | `analytics.fleet_cost_per_km` |
| Portal reads analytics schema | Fleet portal reads analytics schema |
| Vercel deployment | Fleet portal on Vercel |

The taxi data goes away when training is done. The patterns stay.

---

## Environment Variables

```
# Database (dbt + load_data.py)
DATABASE_URL=postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres

# Portal (Next.js)
NEXT_PUBLIC_SUPABASE_URL=https://[ref].supabase.co
NEXT_PUBLIC_SUPABASE_ANON_KEY=...
```

No service role key needed — this project has no RLS (public training data, no multi-tenancy).

---

## Definition of Done

- [ ] `dbt run` completes with 0 errors, all models visible in Supabase Studio
- [ ] `dbt test` passes — you can explain what each test checked
- [ ] `analytics.fct_trips` has rows; `analytics.fct_monthly_zone_revenue` has rows
- [ ] Portal on Vercel shows the chart with real data, public URL works
- [ ] You can explain: what dbt did, what each schema holds, why the portal only reads analytics
