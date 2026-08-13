# CLAUDE.md — P13 Recall Monitor

## Your Role
Build a Railway cron job that checks every fleet vehicle VIN against the NHTSA recall API
and writes new findings to Supabase. This is one-shot (exits when done), not a continuous loop.

## Build Order
1. `supabase/migrations/001_recall_events.sql` — create tables
2. `supabase/migrations/002_rls_recall_events.sql` — RLS policies
3. `workers/recall-monitor/nhtsa.py` — NHTSA API client
4. `workers/recall-monitor/worker.py` — main cron logic
5. Test locally: python worker.py (needs test vehicles in DB)
6. Deploy to Railway as a Cron Job
7. `dbt/models/marts/open_recalls.sql` — dbt view
8. Add `/recalls` page to portal

## Depends On
- P0 must exist first: `clients`, `vehicles` tables + RLS must be set up
- `workers/_shared/db.py`, `supabase_client.py` must exist

## Environment Variables
```
SUPABASE_URL=
SUPABASE_SERVICE_KEY=     # worker uses service role (bypasses RLS to read all clients' VINs)
DATABASE_URL=             # for direct Postgres inserts
SLACK_WEBHOOK_URL=        # optional — alert when new recalls found
```

## Database Migration
```sql
-- 001_recall_events.sql
CREATE TABLE IF NOT EXISTS public.recall_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    vehicle_id UUID NOT NULL REFERENCES public.vehicles(id),
    vin TEXT NOT NULL,
    recall_id TEXT NOT NULL,       -- NHTSA campaign number
    component TEXT,
    summary TEXT,
    consequence TEXT,
    remedy TEXT,
    status TEXT NOT NULL DEFAULT 'open',  -- open | resolved | waived
    source TEXT NOT NULL DEFAULT 'nhtsa',
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    UNIQUE(vehicle_id, recall_id)
);

CREATE INDEX idx_recall_events_client ON public.recall_events(client_id, status);
CREATE INDEX idx_recall_events_vehicle ON public.recall_events(vehicle_id, status);

CREATE TABLE IF NOT EXISTS public.recall_checks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_count INT,
    new_recalls_found INT,
    run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    duration_ms INT
);
```

```sql
-- 002_rls_recall_events.sql
ALTER TABLE public.recall_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.recall_events
    FOR ALL USING (client_id = auth.uid());

-- recall_checks has no client_id (it's Jay's ops table) — Jay reads via service role only
-- No RLS needed on recall_checks
```

## NHTSA API Client
```python
# nhtsa.py
import requests
from typing import Optional

NHTSA_BASE = "https://api.nhtsa.gov"

def get_recalls_by_vin(vin: str) -> list[dict]:
    """
    Returns list of recalls for a VIN.
    NHTSA API: GET /recalls/recallsByVehicle?make=...&model=...&modelYear=...
    But VIN lookup is more reliable:
    """
    url = f"{NHTSA_BASE}/vehicles/decodevinvaluesextended/{vin}?format=json"
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        decoded = r.json()['Results'][0]
        make = decoded.get('Make', '')
        model = decoded.get('Model', '')
        year = decoded.get('ModelYear', '')

        if not all([make, model, year]):
            return []

        recall_url = f"{NHTSA_BASE}/recalls/recallsByVehicle?make={make}&model={model}&modelYear={year}"
        r2 = requests.get(recall_url, timeout=10)
        r2.raise_for_status()
        return r2.json().get('results', [])
    except Exception as e:
        print(f"NHTSA API error for VIN {vin}: {e}")
        return []

def parse_recall(raw: dict, vin: str) -> dict:
    return {
        'vin': vin,
        'recall_id': raw.get('NHTSACampaignNumber', ''),
        'component': raw.get('Component', ''),
        'summary': raw.get('Summary', ''),
        'consequence': raw.get('Consequence', ''),
        'remedy': raw.get('Remedy', ''),
    }
```

## Main Worker
```python
# worker.py
import os
import time
import psycopg2
import psycopg2.extras
from datetime import datetime
from nhtsa import get_recalls_by_vin, parse_recall

DATABASE_URL = os.environ['DATABASE_URL']

def get_all_vehicles(conn):
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT v.id, v.client_id, v.vin, v.make, v.model, v.year
            FROM public.vehicles v
            JOIN public.clients c ON c.id = v.client_id
            WHERE v.vin IS NOT NULL AND v.status = 'active' AND c.active = true
        """)
        return cur.fetchall()

def upsert_recall(conn, vehicle, recall_data):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO public.recall_events
                (client_id, vehicle_id, vin, recall_id, component, summary,
                 consequence, remedy, status, source)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'open', 'nhtsa')
            ON CONFLICT (vehicle_id, recall_id) DO NOTHING
            RETURNING id
        """, (
            vehicle['client_id'], vehicle['id'], vehicle['vin'],
            recall_data['recall_id'], recall_data['component'],
            recall_data['summary'], recall_data['consequence'], recall_data['remedy']
        ))
        conn.commit()
        return cur.fetchone() is not None  # True if new recall was inserted

def main():
    start = time.time()
    conn = psycopg2.connect(DATABASE_URL)
    vehicles = get_all_vehicles(conn)
    print(f"Checking {len(vehicles)} vehicles...")

    new_recall_count = 0
    for vehicle in vehicles:
        if not vehicle['vin']:
            continue
        recalls = get_recalls_by_vin(vehicle['vin'])
        for raw in recalls:
            recall_data = parse_recall(raw, vehicle['vin'])
            if recall_data['recall_id'] and upsert_recall(conn, vehicle, recall_data):
                new_recall_count += 1
                print(f"NEW RECALL: {vehicle['vin']} — {recall_data['component']}")
        time.sleep(0.5)  # rate limit: 2 VINs per second

    duration_ms = int((time.time() - start) * 1000)
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO public.recall_checks (vehicle_count, new_recalls_found, duration_ms)
            VALUES (%s, %s, %s)
        """, (len(vehicles), new_recall_count, duration_ms))
        conn.commit()

    if new_recall_count > 0:
        notify_slack(new_recall_count, len(vehicles))

    print(f"Done. {new_recall_count} new recalls found across {len(vehicles)} vehicles in {duration_ms}ms")
    conn.close()

def notify_slack(new_count, total_vehicles):
    webhook = os.environ.get('SLACK_WEBHOOK_URL')
    if not webhook:
        return
    import requests
    requests.post(webhook, json={
        'text': f":rotating_light: *{new_count} new recall(s) found* across {total_vehicles} vehicles. Check the portal."
    })

if __name__ == "__main__":
    main()
```

## Railway Cron Setup
```
Service type: Cron Job
Schedule:     0 6 * * *
Root dir:     workers/recall-monitor
Start cmd:    python worker.py
```
The script exits on completion. Railway handles the schedule.

## dbt Model
```sql
-- open_recalls.sql
{{ config(materialized='view') }}
SELECT
    v.client_id,
    v.id AS vehicle_id,
    v.vin,
    v.plate,
    v.make,
    v.model,
    v.year,
    COUNT(re.id) FILTER (WHERE re.status = 'open') AS open_recall_count,
    MAX(re.first_seen_at) AS most_recent_recall_date,
    STRING_AGG(re.component, ', ') FILTER (WHERE re.status = 'open') AS open_components
FROM public.vehicles v
LEFT JOIN public.recall_events re ON re.vehicle_id = v.id
GROUP BY v.client_id, v.id, v.vin, v.plate, v.make, v.model, v.year
```

## Testing Locally
To test without Railway, use a real VIN with a known recall:
- 2015 Toyota Camry VIN: 4T1BF1FK5FU050001 (Takata airbag recall)
- Insert a test vehicle with this VIN into your vehicles table
- Run `python worker.py` — should find the recall and write it

## What NOT to Build
- Don't build Transport Canada scraping yet (NHTSA covers most fleet vehicles)
- Don't build email notifications yet (Slack webhook is enough for MVP)
- Don't build a "mark as resolved" UI yet (service role UPDATE is fine for now)
- Don't worry about rate limits beyond the 0.5s sleep (NHTSA is lenient)

## Definition of Done
- [ ] Migration runs without error
- [ ] worker.py runs locally and writes recall rows
- [ ] Duplicate runs produce no duplicate rows
- [ ] Railway cron fires at 6am and logs appear
- [ ] dbt view returns correct counts
- [ ] Portal `/recalls` page shows data
