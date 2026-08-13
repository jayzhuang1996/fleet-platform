# T2 — TTC Real-Time Pipeline (Training Project)

## One-Line Purpose
Stream live Toronto TTC bus positions into Supabase every 20 seconds using a
Railway-deployed Python worker — without GeoTab, without hardware, using real vehicles.

## Why We're Building This
The fleet business requires real-time data pipelines (telematics, recall monitoring,
fuel prices). This project teaches that pattern using free, live, public data:
1,500 real vehicles moving around Toronto right now, no API key needed.

The TTC feed is structurally identical to GeoTab telematics. When a real fleet
client arrives, you swap the data source URL. The pipeline, tables, and dbt models
stay the same.

## End Outcome (when complete)
- Railway worker polls TTC API every 20 seconds, writes to Supabase
- `vehicle_positions` table accumulates live rows in real-time
- Studio shows rows appearing without refreshing
- dbt model `analytics.vehicle_utilization` summarizes activity per vehicle per day
- One portal page shows a live-updating list of active vehicles (Realtime subscription)
- You understand: polling loops, upsert patterns, Railway cron deployment, Realtime

## Learning Path
1. Call the TTC API manually in a Python script, print the response
2. Understand the data structure (vehicle_id, lat, lon, speed, heading, timestamp)
3. Design the Supabase table schema + unique constraint for upsert
4. Write the polling loop (while True → fetch → upsert → sleep 20)
5. Dockerize the worker
6. Deploy to Railway as a background service (not a cron — runs continuously)
7. Write the dbt utilization model
8. Add a Realtime subscription in Next.js (vehicles update live without refresh)

## Fleet Business Connection
This IS p14-telematics in disguise. The only difference is the data source:

```
TTC (training):     fetch from TTC API → same table schema → same dbt model
GeoTab (production): fetch from MyGeotab API → same table schema → same dbt model
```

The vehicle_positions table and the utilization dbt model built here copy directly
into the fleet platform with no changes.

The Realtime subscription pattern built here is used in the fleet portal's
approval inbox (pending_approvals updates live when a worker inserts a new row).

## Tech Stack

### Data Source
```
TTC API (no key needed):
  URL: https://retro.umoiq.com/service/publicJSONFeed?command=vehicleLocations&a=ttc&t=0
  Returns: JSON array of ~1,500 vehicle objects
  Updates: every 20 seconds
  Fields: id, routeTag, lat, lon, speedKmHr, heading, secsSinceReport
```

### Worker (Railway)
```
Python 3.11, runs continuously (not cron)
Libraries: requests, supabase-py, python-dotenv
Pattern: while True → fetch → upsert → sleep(20)
Railway: "Worker" service type, not "Cron"
```

### Database (Supabase)
```
Schema: public
Table: vehicle_positions
  id UUID PK, vehicle_id TEXT, route TEXT,
  latitude NUMERIC(9,6), longitude NUMERIC(9,6),
  speed_kmh NUMERIC(5,1), heading INT,
  timestamp TIMESTAMPTZ, source TEXT DEFAULT 'ttc'
  UNIQUE(vehicle_id, timestamp)

Index: (vehicle_id, timestamp DESC) for fast per-vehicle queries
```

### dbt Model
```
analytics.vehicle_utilization (TABLE, refreshed daily)
  vehicle_id, activity_date,
  position_pings, max_speed_kmh, avg_speed_kmh,
  idle_pings (speed < 2 kmh), active_hours,
  first_seen, last_seen
```

### Portal Page
```
Next.js: /vehicles/live (or add to existing portal)
Realtime subscription on vehicle_positions
Shows: table of active vehicles, last position, speed, route
Updates without page refresh
```

## Key Files to Create
```
t2-ttc-pipeline/
├── workers/
│   └── ttc-poller/
│       ├── worker.py         ← polling loop
│       ├── Dockerfile
│       └── requirements.txt
├── supabase/
│   └── migrations/
│       └── 001_vehicle_positions.sql
├── dbt/
│   └── models/
│       ├── staging/
│       │   └── stg_vehicle_positions.sql
│       └── marts/
│           └── vehicle_utilization.sql
└── portal/                   ← minimal page, or add to t1 portal
    └── app/
        └── vehicles/
            └── page.tsx
```

## Railway Deployment
This worker runs continuously, not on a schedule:
- Service type: Web Service or Worker (not Cron Job)
- Root directory: `workers/ttc-poller`
- Build command: `docker build`
- The container never exits — it loops forever polling the TTC

## Does NOT Connect to the Fleet Portal
Like T1, this is standalone training. The patterns transfer, not the data.
When building p14-telematics for real, reference this project for the
Dockerfile, polling loop, and dbt model structure.
