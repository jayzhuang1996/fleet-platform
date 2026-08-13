# P2 — VIN Sweep

## One-Line Purpose
Given a client's insurance schedule or vehicle list, decode every VIN to get make/model/year/GVWR,
pull recall status, and populate the `vehicles` table — seeding the entire fleet database
from a single document in under 5 minutes.

## Why We're Building This
Every fleet project downstream needs a populated `vehicles` table. VINs are the master key:
they unlock make/model/year, recall history, NHTSA compliance data, and insurance groupings.

Without this project, onboarding a new client means manually entering every vehicle.
With it, a client hands Jay a PDF → 20 minutes later every vehicle is decoded, tagged,
and ready for invoice extraction, recall monitoring, and compliance tracking.

This is also the fastest way to generate a deliverable in the first client meeting:
show them their own fleet decoded, with known recalls flagged, in real-time.

## End Outcome (when complete)
- Client (or Jay via admin panel) uploads a PDF or CSV of VINs/plates
- Worker calls NHTSA VIN decode API for every vehicle
- Workers table in Supabase is fully populated: make, model, year, body_class, GVWR, fuel_type
- Open recalls flagged immediately (calls same NHTSA logic as p13)
- Summary card shown in portal: "21 vehicles decoded, 3 open recalls, 2 VINs unresolved"
- Jay gets a Slack ping when the sweep completes

## Fleet Business Connection
- Seeds `vehicles` table for every other project (p1, p3, p7, p8, p11, p13, p14, p15)
- The first concrete deliverable Jay can show a new client (same-day)
- Recall data from here feeds p13-recall-monitor's initial state
- Insurance schedule input here is the same document p11 uses (share the extraction step)
- VIN decode data (GVWR, body class) affects insurance underwriting and compliance categories

## Business Scenario
```
Day 1 client meeting:
  Client: "Here's our renewal schedule, I think we have 22 trucks."
  Jay: runs p2-vin-sweep on the PDF during the meeting
  30 minutes later: "You have 21 active vehicles. 4 have open recalls you didn't know about.
  One was manufactured in 2011 and is likely past optimal TCO threshold."
  Client: "...when can you start?"
```

## Tech Stack

### Input Sources
```
Option A: Insurance renewal schedule PDF (most common — client already has it)
Option B: CSV with VIN column (from existing fleet software or spreadsheet)
Option C: Manual VIN entry via admin portal (edge cases)
```

### Worker (Railway — triggered by job_runs)
```
Type: one-shot job (not continuous, not cron)
Trigger: portal POST to /api/jobs with type='vin_sweep'
Runtime: Python 3.11
Depends on: workers/_shared/ from p0
```

### NHTSA VIN Decode API
```
URL: https://api.nhtsa.gov/vehicles/decodevinvalues/{vin}?format=json
Fields extracted:
  Make, Model, ModelYear, BodyClass, GVWR, FuelTypePrimary,
  VehicleType, DriveType, EngineModel, EngineCylinders
Rate: ~2 VINs/second (be polite: 0.5s sleep between calls)
Cost: free, no API key
```

### Database
```sql
-- vehicles table (from p0, extended by this project)
-- Fields populated by VIN sweep:
  vin TEXT UNIQUE
  make TEXT, model TEXT, year INT, trim TEXT
  body_class TEXT    -- Pickup | Van | SUV | Truck
  gvwr TEXT          -- e.g., "Class 3: 10,001 - 14,000 lb"
  fuel_type TEXT     -- Gasoline | Diesel | Electric | Hybrid
  vehicle_type TEXT  -- TRUCK | MPV | PASSENGER CAR

-- vin_sweep_results (audit log per sweep)
vin_sweep_results(
    id UUID, client_id UUID, job_run_id UUID,
    total_vins INT, decoded_success INT, decoded_failed INT,
    recalls_found INT, created_at TIMESTAMPTZ
)
```

### dbt Model
```sql
-- analytics.fleet_profile (VIEW)
-- Breaks down the fleet by vehicle type, age, fuel type
SELECT
    client_id,
    COUNT(*) AS total_vehicles,
    COUNT(*) FILTER (WHERE fuel_type = 'Diesel') AS diesel_count,
    COUNT(*) FILTER (WHERE fuel_type = 'Gasoline') AS gas_count,
    AVG(EXTRACT(YEAR FROM NOW()) - year) AS avg_age_years,
    COUNT(*) FILTER (WHERE EXTRACT(YEAR FROM NOW()) - year > 7) AS aging_vehicles,
    SUM(CASE WHEN gvwr LIKE 'Class 3%' OR gvwr LIKE 'Class 4%'
             OR gvwr LIKE 'Class 5%' THEN 1 ELSE 0 END) AS medium_duty_count
FROM public.vehicles
WHERE status = 'active' AND year IS NOT NULL
GROUP BY client_id
```

## Key Files to Create
```
p2-vin-sweep/
├── workers/
│   └── vin-sweep/
│       ├── worker.py            ← job handler: fetch → decode → upsert
│       ├── nhtsa.py             ← NHTSA decode client (reuse from p13)
│       ├── extract_vins.py      ← PDF/CSV → VIN list (Claude API for PDF)
│       ├── Dockerfile
│       └── requirements.txt
├── supabase/
│   └── migrations/
│       └── 001_vin_sweep_results.sql   ← audit log table (vehicles table from p0)
└── dbt/
    └── models/
        └── marts/
            └── fleet_profile.sql
```

## Portal Integration
Admin panel (`/admin/clients/[id]`) has a "Run VIN Sweep" button:
- Uploads PDF or CSV via Supabase Storage
- POSTs to `/api/jobs` with `type='vin_sweep'`
- Shows sweep status (Realtime subscription on job_runs)
- After completion: shows summary card + links to /vehicles

Client portal `/vehicles` page is populated by this sweep.

## Relationship to P11
P11 (insurance) and P2 (VIN sweep) both extract vehicles from a PDF.
- P11 extracts insurance-specific fields (premium, renewal date, coverage)
- P2 decodes VINs to get vehicle specs from NHTSA
- In practice, the same PDF triggers both jobs in sequence
- Share `extract_vins.py` between the two projects via `workers/_shared/`

## Definition of Done
- [ ] worker.py runs locally: reads a test VIN list, decodes all, upserts to vehicles table
- [ ] PDF extraction correctly pulls VIN column from a real insurance schedule
- [ ] Duplicate runs don't create duplicate vehicle rows (UNIQUE on vin)
- [ ] vin_sweep_results audit row created per run
- [ ] Portal admin button triggers the job and shows real-time status
- [ ] dbt `fleet_profile` view returns correct breakdown
- [ ] Summary card shows in portal after sweep completes
