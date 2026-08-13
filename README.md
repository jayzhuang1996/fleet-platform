# fleet-platform — Monorepo

## What We're Building

A fractional fleet controller platform for GTA trades companies (HVAC, plumbing, pest control,
couriers) with 10–50 vehicles. Jay operates as the fractional controller — clients never touch
a dashboard. Jay's AI-powered backend handles invoice auditing, compliance tracking, insurance
renewals, recall monitoring, and quarterly reporting. Clients get one monthly report and one
invoice.

## Repo Structure

```
fleet-platform/
├── apps/portal/          ← Next.js 14 → Vercel (one app, two audiences)
├── workers/
│   ├── _shared/          ← shared Python utilities (all workers import from here)
│   ├── foundation/       ← p0: schema docs, migration reference, shared infra
│   ├── invoice-extract/  ← p1
│   ├── vin-sweep/        ← p2
│   ├── insurance/        ← p11
│   ├── recall-monitor/   ← p13
│   └── ...               ← p3–p10, p12, p14–p16 added as built
├── data/dbt/             ← one dbt project, all models for all workers
│   └── models/
│       ├── staging/      ← views over public.* (fast, no storage)
│       ├── intermediate/ ← joins between staging models
│       └── marts/        ← tables the portal reads (nightly refresh)
├── supabase/
│   └── migrations/       ← ALL schema changes here, in order, never edited after run
└── training/             ← standalone learning projects (not deployed to prod)
    ├── t1-taxi-analytics/
    └── t2-ttc-pipeline/
```

One git repo. Railway points to each worker subdirectory. Vercel points to `apps/portal`.
`supabase/migrations/` is the single source of truth for all schema changes.

---

## Architecture — How Everything Connects

```
┌─────────────────────────────────────────────────────────────────────────┐
│  PORTAL (Next.js on Vercel)  — apps/portal/                             │
│                                                                          │
│  /(client)/          ← what fleet owners see (RLS enforced)             │
│    /dashboard        ← TCO summary, cost per km, top alerts             │
│    /vehicles         ← fleet list, health scores, recall status         │
│    /invoices         ← invoice history, approval inbox                  │
│    /compliance       ← registration, CVOR, inspection calendar          │
│    /recalls          ← open recall alerts per vehicle (p13)             │
│    /insurance        ← renewal status, broker quotes (p11)              │
│    /reports          ← quarterly PDF reports (p8)                       │
│                                                                          │
│  /(admin)/           ← Jay only (middleware checks ADMIN_EMAIL)         │
│    /admin/clients    ← onboard new client, view all clients             │
│    /admin/jobs       ← job_runs monitor (what's queued/running/failed)  │
│    /admin/pipeline   ← worker health, last run times                    │
│    /admin/onboard    ← run VIN sweep + snapshot for a prospect          │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ reads from analytics.* schema only
                                │ writes to job_runs only
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  SUPABASE (Postgres + Storage + Auth + Realtime)                        │
│                                                                          │
│  public schema (raw data — workers write here)                          │
│    clients, vehicles, drivers, vendors, prospects                       │
│    invoices, invoice_lines, fuel_transactions, odometer_readings        │
│    compliance_events, recall_events, fuel_prices, telematics_snapshots  │
│    pending_approvals, job_runs, documents                               │
│                                                                          │
│  analytics schema (dbt builds here — portal reads here)                 │
│    fleet_cost_per_km, vehicle_health_score, compliance_dashboard        │
│    recall_risk, fuel_vs_market, monthly_tcm_report, open_recalls        │
│                                                                          │
│  Storage buckets: documents/, recordings/, reports/                     │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ job_runs is the message bus
                    ┌───────────┴────────────┐
                    ▼                        ▼
┌───────────────────────────┐  ┌────────────────────────────────────────┐
│  RAILWAY (Python workers) │  │  RAILWAY (cron jobs — no portal needed) │
│                           │  │                                         │
│  p1-invoice-extract/      │  │  p12-fuel-prices/  (every Monday 8am)  │
│  p2-vin-sweep/            │  │  p13-recall-monitor/ (every day 6am)   │
│  p3-tco-dashboard/        │  │  p14-telematics/   (every 30 seconds)  │
│  p4-prospector/           │  │  p15-pred-maintenance/ (every day 7am) │
│  p6-voice-agent/          │  │                                         │
│  p7-compliance/           │  └────────────────────────────────────────┘
│  p8-report-generator/     │
│  p11-insurance-package/   │
└───────────────────────────┘
```

---

## Shared Infrastructure (set up once in p0, referenced by all)

### Environment Variables (all projects use these)
```
SUPABASE_URL=https://[ref].supabase.co
SUPABASE_SERVICE_KEY=...          # service role — bypasses RLS (workers only)
SUPABASE_ANON_KEY=...             # anon — RLS enforced (portal only)
DATABASE_URL=postgresql://postgres:[pw]@db.[ref].supabase.co:5432/postgres
DATABASE_URL_POOLED=postgresql://postgres.[ref]:[pw]@aws-0-us-east-1.pooler.supabase.com:6543/postgres
ANTHROPIC_API_KEY=...
ADMIN_EMAIL=jay@yourdomain.com    # portal middleware uses this
```

Workers use `DATABASE_URL` (port 5432, direct, for transactions).
Portal uses `SUPABASE_ANON_KEY` via supabase-js (PostgREST, PgBouncer-handled).

### Shared Python utilities (workers/_shared/)
Every Python worker imports from `workers/_shared/`:
- `db.py` — psycopg2 connection pool
- `supabase_client.py` — supabase-py client with service role key
- `job_runner.py` — base polling loop (poll job_runs → claim → execute → mark done)
- `claude_client.py` — Anthropic API wrapper

### job_runs table — the message bus
```sql
job_runs(
  id UUID, client_id UUID, type TEXT,
  status TEXT,   -- queued | running | done | failed
  payload JSONB, -- input for the worker
  result JSONB,  -- output from the worker
  cost_usd NUMERIC, duration_ms INT, error TEXT,
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
)
```
Portal enqueues a job → Railway worker claims it → writes result → portal reads it.
Cron jobs self-enqueue on a schedule (no portal trigger needed).

---

## Portal: One App, Two Audiences

**Location:** `p0-fleet-foundation/portal/` — deployed to Vercel

**Technology:** Next.js 14 (App Router), TypeScript, Tailwind, supabase-js, Recharts

**Route structure:**
```
app/
├── (auth)/login/         ← magic link login (GoTrue)
├── (client)/             ← RLS filters all data to auth.uid()
│   └── middleware.ts     ← redirect to login if no session
├── (admin)/              ← Jay only
│   └── middleware.ts     ← redirect if email != ADMIN_EMAIL
└── api/                  ← serverless API routes (enqueue jobs, webhooks)
```

**Rule:** portal reads from `analytics.*` schema only. It never reads `public.*` directly
except `pending_approvals` (the HITL inbox, too time-sensitive for dbt refresh).

---

## All Projects (17 total)

### Training (learn the stack)
| Folder | Purpose | Status |
|--------|---------|--------|
| t1-taxi-analytics | dbt + Supabase + Vercel end-to-end | Priority 1 |
| t2-ttc-pipeline | Real-time streaming + Railway | Priority 2 |

### Foundation
| Folder | Purpose | Status |
|--------|---------|--------|
| p0-fleet-foundation | Schema + auth + portal skeleton | Priority 3 |

### Bucket 1 — Cost Savings
| Folder | Purpose |
|--------|---------|
| p1-invoice-extract | PDF → structured invoice rows |
| p2-vin-sweep | Insurance schedule → decoded VINs + recalls |
| p3-tco-dashboard | Cost per km per vehicle + approval inbox |
| p7-compliance-calendar | Registration, CVOR, inspection tracking |
| p8-report-generator | Quarterly TCO PDF auto-generated |
| p11-insurance-package | Underwriting package + broker outreach | Priority 5 |

### Intelligence Layer (continuous pipelines)
| Folder | Purpose |
|--------|---------|
| p12-fuel-prices | NRCan weekly fuel price pipeline |
| p13-recall-monitor | NHTSA/TC daily recall check | Priority 4 |
| p14-telematics | TTC/GeoTab real-time vehicle positions |
| p15-pred-maintenance | Predictive maintenance risk scoring |

### Bucket 2 — Revenue Generation
| Folder | Purpose |
|--------|---------|
| p4-prospector | GTA fleet prospect scoring + scoring |
| p5-outreach | Outreach sequencer + CASL compliance |
| gtm-hubspot-sync | MVP enrichment (PhantomBuster/Hunter.io/Claude, no Clay) + HubSpot sync + `/admin/gtm` control tower — surfacing/action layer for p4 + p5 (internal only, never sold; see `workers/gtm-hubspot-sync/README.md`) |
| p6-voice-agent | Vapi missed-call + after-hours AI |
| p9-pricing-audit | Invoice vs market rate comparison |
| p10-reactivation | Dormant customer reactivation engine |

### Advanced
| Folder | Purpose |
|--------|---------|
| p16-ev-transition | EV vs ICE TCO modeler (NREL API) |

---

## Data Hierarchy (what every project's tables plug into)

```
Layer 0 — IDENTITY:       clients, auth.users (same UUID)
Layer 1 — MASTER DATA:    vehicles, drivers, vendors, prospects
Layer 2 — RAW EVENTS:     documents (Storage), job_runs
Layer 3 — TRANSACTIONS:   invoices, invoice_lines, fuel_transactions,
                          odometer_readings, compliance_events, call_logs
Layer 4 — INTELLIGENCE:   recall_events, fuel_prices, telematics_snapshots
Layer 5 — ANALYTICS:      analytics.* views + tables (dbt builds these)
Layer 6 — PORTAL:         reads Layer 5 only
```

Every table in Layers 1–4 has `client_id UUID REFERENCES clients(id)`.
RLS policy on every table: `USING (client_id = auth.uid())`.
Adding client #50 = one INSERT to clients + one GoTrue user invite.
