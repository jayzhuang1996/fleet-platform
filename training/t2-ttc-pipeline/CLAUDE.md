# CLAUDE.md — T2 TTC Real-Time Pipeline

## Your Role
Building a real-time streaming pipeline using live public data. No fleet data, no clients —
this is practice for p14-telematics. Prioritize correctness of the polling loop and upsert
pattern over any frontend polish.

## What to Build (in order)
1. `workers/ttc-poller/worker.py` — polling loop that writes to Supabase every 20 seconds
2. `supabase/migrations/001_vehicle_positions.sql` — create table + index
3. `workers/ttc-poller/Dockerfile` — container for Railway
4. `dbt/models/staging/stg_vehicle_positions.sql` — staging view
5. `dbt/models/marts/vehicle_utilization.sql` — daily utilization table
6. `portal/app/vehicles/page.tsx` — minimal page with Realtime subscription

## Environment Variables Needed
```
SUPABASE_URL=
SUPABASE_SERVICE_KEY=         # workers use service role (bypasses RLS)
DATABASE_URL=                 # for dbt: postgresql://postgres:[pw]@db.[ref].supabase.co:5432/postgres
NEXT_PUBLIC_SUPABASE_URL=     # portal
NEXT_PUBLIC_SUPABASE_ANON_KEY=
```

## The Polling Loop Pattern
```python
import time
import requests
from supabase import create_client
import os

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
TTC_URL = "https://retro.umoiq.com/service/publicJSONFeed?command=vehicleLocations&a=ttc&t=0"

supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)

def fetch_and_upsert():
    response = requests.get(TTC_URL, timeout=10)
    data = response.json()
    vehicles = data.get('vehicle', [])
    if not vehicles:
        return

    rows = [{
        'vehicle_id': v['id'],
        'route': v['routeTag'],
        'latitude': float(v['lat']),
        'longitude': float(v['lon']),
        'speed_kmh': float(v.get('speedKmHr', 0)),
        'heading': int(v.get('heading', 0)),
        'source': 'ttc'
    } for v in vehicles]

    supabase.table('vehicle_positions').upsert(
        rows,
        on_conflict='vehicle_id'   # one row per vehicle, always latest position
    ).execute()
    print(f"Upserted {len(rows)} vehicles")

if __name__ == "__main__":
    print("TTC poller starting...")
    while True:
        try:
            fetch_and_upsert()
        except Exception as e:
            print(f"Error: {e}")
        time.sleep(20)
```

## Database Migration
```sql
-- supabase/migrations/001_vehicle_positions.sql
CREATE TABLE IF NOT EXISTS public.vehicle_positions (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    vehicle_id TEXT NOT NULL,
    route TEXT,
    latitude NUMERIC(9,6),
    longitude NUMERIC(9,6),
    speed_kmh NUMERIC(5,1),
    heading INT,
    source TEXT DEFAULT 'ttc',
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(vehicle_id)  -- one row per vehicle (latest position only)
);

CREATE INDEX IF NOT EXISTS idx_vehicle_positions_route
    ON public.vehicle_positions(route);

-- Enable Realtime for this table in Supabase Studio:
-- Dashboard → Database → Replication → supabase_realtime publication → add vehicle_positions
```

## Realtime Subscription Pattern (portal)
```typescript
// portal/app/vehicles/page.tsx
'use client'
import { useEffect, useState } from 'react'
import { createClient } from '@/lib/supabase/client'

export default function LiveVehicles() {
  const [vehicles, setVehicles] = useState<any[]>([])
  const supabase = createClient()

  useEffect(() => {
    // Load initial data
    supabase.from('vehicle_positions')
      .select('*')
      .order('updated_at', { ascending: false })
      .then(({ data }) => setVehicles(data ?? []))

    // Subscribe to changes
    const channel = supabase
      .channel('vehicles')
      .on('postgres_changes', {
        event: '*',
        schema: 'public',
        table: 'vehicle_positions'
      }, (payload) => {
        setVehicles(prev => {
          const updated = prev.filter(v => v.vehicle_id !== payload.new.vehicle_id)
          return [...updated, payload.new].sort((a, b) =>
            new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
          )
        })
      })
      .subscribe()

    return () => supabase.removeChannel(channel)
  }, [])

  return (
    <div>
      <h1>Live TTC Vehicles ({vehicles.length} active)</h1>
      <table>
        <thead>
          <tr><th>Vehicle</th><th>Route</th><th>Speed</th><th>Last seen</th></tr>
        </thead>
        <tbody>
          {vehicles.slice(0, 50).map(v => (
            <tr key={v.vehicle_id}>
              <td>{v.vehicle_id}</td>
              <td>{v.route}</td>
              <td>{v.speed_kmh} km/h</td>
              <td>{new Date(v.updated_at).toLocaleTimeString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
```

## Railway Deployment
This is a background worker (not a web server, not a cron):
- Service type: "Worker" or "Web" (if Railway requires a port, add a dummy HTTP health endpoint)
- Root directory: `workers/ttc-poller`
- Start command: `python worker.py`
- Always On: yes (it never exits)

```dockerfile
# Dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY worker.py .
CMD ["python", "worker.py"]
```

```txt
# requirements.txt
requests==2.31.0
supabase==2.0.3
python-dotenv==1.0.0
```

## dbt Staging + Mart
```sql
-- stg_vehicle_positions.sql
{{ config(materialized='view') }}
SELECT
    vehicle_id,
    route,
    latitude,
    longitude,
    speed_kmh,
    heading,
    source,
    updated_at
FROM {{ source('raw', 'vehicle_positions') }}
WHERE vehicle_id IS NOT NULL

-- vehicle_utilization.sql (mart — run daily)
{{ config(materialized='table') }}
-- NOTE: the vehicle_positions table only keeps LATEST position per vehicle
-- For this mart to work you need a vehicle_position_history table
-- that appends rows. Add that as a second table if you want historical analytics.
-- Skip this model for the basic training outcome.
```

## What NOT to Build
- No history table unless you want the advanced version (just latest position is enough)
- No auth (this is training data)
- No map visualization (a table is enough)
- No dbt models on top of latest-only data — they'd only have one row per vehicle

## Definition of Done
- [ ] `worker.py` runs locally and rows appear in Supabase Studio
- [ ] Worker deployed to Railway as a background service
- [ ] Rows update every ~20 seconds (check `updated_at` column)
- [ ] Portal page shows live vehicles updating without refresh
- [ ] You can explain: upsert vs insert, Realtime subscription lifecycle, Railway worker vs cron
