# P13 — Recall Monitor

## One-Line Purpose
Every morning at 6am, check every vehicle VIN against the Transport Canada and NHTSA recall
databases. Flag any new open recalls, push them to the portal, and send Jay an alert.

## Why We're Building This
Recalls are a hidden liability. Fleet owners with 20+ vehicles rarely know their current
recall status. One uninspected vehicle causes a crash = liability exposure.
Jay surfaces this for free as part of the retainer — it costs nothing to run and creates
immediate, ongoing visible value every single week a new recall is found.

This is also the simplest possible pipeline to explain to a client:
"Every morning I check if any of your vehicles have a safety recall you don't know about."
No sales pitch needed.

## End Outcome (when complete)
- Railway cron runs every day at 6am
- Worker queries every VIN across all active clients against NHTSA recall API
- Any new recalls are written to `recall_events` table
- Portal page `/recalls` shows open recalls per vehicle
- Jay gets an email/Slack alert if any new recall is found
- dbt model `analytics.open_recalls` feeds the portal recall count badge

## Real Business Value
- Takes 10 minutes to surface during a client call: "Did you know truck #4 has an open
  brake recall from GM? It's been open for 8 months."
- Client can't unsee that. They renew.
- This data point appears in the quarterly report automatically.
- Zero marginal cost per additional vehicle after setup.

## Fleet Business Connection
- Powers the `/recalls` portal page (p0 portal already has the route stub)
- Contributes to `vehicle_health_score` dbt model (open recall = risk deduction)
- Shows up in the quarterly PDF report (p8) as "Compliance: Open Recalls"
- Feeds the insurance underwriting package (p11) — recalls affect renewal rates
- The VIN list comes from `vehicles` table (p0-fleet-foundation)

## Tech Stack

### Data Source
```
NHTSA Recalls API (US vehicles, free, no key):
  GET https://api.nhtsa.gov/recalls/recallsByVehicle?make={make}&model={model}&modelYear={year}
  OR: https://api.nhtsa.gov/complaints/complaintsByVehicle/recalls?vin={vin}

Transport Canada (Canadian vehicles):
  https://wwwapps.tc.gc.ca/Saf-Sec-Sur/7/VRDB-BDRV/search-recherche/results.aspx
  Note: TC doesn't have a clean REST API — may need scraping or CSV download approach.
  Start with NHTSA only (covers most North American fleet vehicles).
```

### Worker (Railway Cron)
```
Schedule: 0 6 * * *  (every day at 6am ET)
Type: one-shot cron (not continuous loop)
Runtime: Python 3.11
Pattern: load all VINs → batch NHTSA API calls → compare to known recalls → write new ones
```

### Database
```
Table: recall_events
  id UUID, client_id UUID, vehicle_id UUID,
  vin TEXT, recall_id TEXT (NHTSA campaign number),
  component TEXT, summary TEXT, consequence TEXT,
  remedy TEXT, status TEXT DEFAULT 'open',  -- open | resolved | waived
  source TEXT DEFAULT 'nhtsa',
  first_seen_at TIMESTAMPTZ DEFAULT NOW(),
  resolved_at TIMESTAMPTZ,
  UNIQUE(vehicle_id, recall_id)  -- no duplicates on re-run

Table: recall_checks (audit log)
  id UUID, client_id UUID, vehicle_count INT,
  new_recalls_found INT, run_at TIMESTAMPTZ, duration_ms INT
```

### dbt Model
```sql
-- analytics.open_recalls (VIEW — always fresh)
SELECT
    v.client_id, v.id AS vehicle_id, v.vin, v.plate, v.make, v.model, v.year,
    COUNT(*) FILTER (WHERE re.status = 'open') AS open_recall_count,
    MAX(re.first_seen_at) AS most_recent_recall,
    ARRAY_AGG(re.component) FILTER (WHERE re.status = 'open') AS open_components
FROM public.vehicles v
LEFT JOIN public.recall_events re ON re.vehicle_id = v.id
GROUP BY v.client_id, v.id, v.vin, v.plate, v.make, v.model, v.year
```

## Key Files to Create
```
p13-recall-monitor/
├── workers/
│   └── recall-monitor/
│       ├── worker.py           ← main cron job logic
│       ├── nhtsa.py            ← NHTSA API client
│       ├── Dockerfile
│       └── requirements.txt
├── supabase/
│   └── migrations/
│       ├── 001_recall_events.sql
│       └── 002_rls_recall_events.sql
└── dbt/
    └── models/
        ├── staging/
        │   └── stg_recall_events.sql
        └── marts/
            └── open_recalls.sql
```

## Railway Deployment
```
Service type: Cron Job
Schedule:     0 6 * * *   (6am UTC, which is ~2am ET — runs before anyone wakes up)
Root dir:     workers/recall-monitor
Start cmd:    python worker.py
```

The script runs, does its work, and exits. Railway relaunches it on schedule.
This is different from t2-ttc-pipeline which runs forever.

## Portal Integration (minimal)
The portal `/recalls` page (already stubbed in p0) queries:
```typescript
const { data } = await supabase
  .schema('analytics')
  .from('open_recalls')
  .select('*')
  .gt('open_recall_count', 0)
  .order('open_recall_count', { ascending: false })
```

The badge on the nav sidebar counts total open recalls across the fleet:
```typescript
const { count } = await supabase
  .from('recall_events')
  .select('*', { count: 'exact', head: true })
  .eq('status', 'open')
```

## Definition of Done
- [ ] worker.py runs locally and writes recall_events rows to Supabase
- [ ] Same VIN checked twice produces no duplicate rows (UNIQUE constraint works)
- [ ] Deployed to Railway as a cron job (verify it fires at scheduled time)
- [ ] dbt `open_recalls` view returns correct counts per vehicle
- [ ] Portal `/recalls` page shows open recalls (use a test vehicle with a known recall)
- [ ] Recall count badge appears in the sidebar
- [ ] Jay receives an alert (email or Slack) when a new recall is found
