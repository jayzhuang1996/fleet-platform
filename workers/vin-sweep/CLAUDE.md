# CLAUDE.md — P2 VIN Sweep

## Your Role
Build the onboarding pipeline that seeds a new client's fleet into the database.
This runs once per client (or re-runs when they add vehicles). Speed and correctness
of VIN decoding matter — bad VIN data corrupts every downstream project.

## Critical Dependencies
- P0 must exist: `clients`, `vehicles` tables with RLS, `job_runs` message bus
- `workers/_shared/db.py`, `supabase_client.py`, `job_runner.py` must exist
- Supabase Storage bucket `documents` must exist

## Build Order
1. `supabase/migrations/001_vin_sweep_results.sql`
2. `workers/vin-sweep/nhtsa.py` — VIN decode (can copy from p13 if it exists)
3. `workers/vin-sweep/extract_vins.py` — PDF/CSV → VIN list
4. `workers/vin-sweep/worker.py` — job handler
5. Test locally with a list of 5 test VINs
6. Deploy to Railway
7. Wire portal admin button
8. dbt `fleet_profile` model

## Environment Variables
```
SUPABASE_URL=
SUPABASE_SERVICE_KEY=
DATABASE_URL=
ANTHROPIC_API_KEY=    # for PDF extraction (same as p11)
```

## Database Migration
```sql
-- 001_vin_sweep_results.sql
CREATE TABLE IF NOT EXISTS public.vin_sweep_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    job_run_id UUID REFERENCES public.job_runs(id),
    total_vins INT NOT NULL DEFAULT 0,
    decoded_success INT NOT NULL DEFAULT 0,
    decoded_failed INT NOT NULL DEFAULT 0,
    recalls_found INT NOT NULL DEFAULT 0,
    failed_vins JSONB DEFAULT '[]',    -- list of VINs that couldn't be decoded
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- vehicles table extended columns (add to p0 migration or run here)
ALTER TABLE public.vehicles
    ADD COLUMN IF NOT EXISTS body_class TEXT,
    ADD COLUMN IF NOT EXISTS gvwr TEXT,
    ADD COLUMN IF NOT EXISTS fuel_type TEXT,
    ADD COLUMN IF NOT EXISTS vehicle_type TEXT,
    ADD COLUMN IF NOT EXISTS drive_type TEXT,
    ADD COLUMN IF NOT EXISTS engine TEXT;
```

## NHTSA Client
```python
# nhtsa.py
import requests
import time

NHTSA_DECODE = "https://api.nhtsa.gov/vehicles/decodevinvalues"
NHTSA_RECALLS = "https://api.nhtsa.gov/recalls/recallsByVehicle"

def decode_vin(vin: str) -> dict | None:
    try:
        r = requests.get(f"{NHTSA_DECODE}/{vin}?format=json", timeout=10)
        r.raise_for_status()
        raw = r.json()['Results'][0]
        if raw.get('ErrorCode', '0') != '0' and not raw.get('Make'):
            return None
        return {
            'make': raw.get('Make') or None,
            'model': raw.get('Model') or None,
            'year': int(raw['ModelYear']) if raw.get('ModelYear', '').isdigit() else None,
            'body_class': raw.get('BodyClass') or None,
            'gvwr': raw.get('GVWR') or None,
            'fuel_type': raw.get('FuelTypePrimary') or None,
            'vehicle_type': raw.get('VehicleType') or None,
            'drive_type': raw.get('DriveType') or None,
            'engine': raw.get('EngineModel') or None,
        }
    except Exception as e:
        print(f"Decode failed for {vin}: {e}")
        return None

def get_recall_count(make: str, model: str, year: int) -> int:
    try:
        url = f"{NHTSA_RECALLS}?make={make}&model={model}&modelYear={year}"
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        return len(r.json().get('results', []))
    except Exception:
        return 0
```

## VIN Extraction from PDF/CSV
```python
# extract_vins.py
import anthropic
import base64
import csv
import io
import os

client = anthropic.Anthropic(api_key=os.environ['ANTHROPIC_API_KEY'])

VIN_EXTRACT_PROMPT = """
Extract all VINs (Vehicle Identification Numbers) from this document.
VINs are 17-character alphanumeric codes. Also extract the license plate if visible next to the VIN.
Return a JSON array:
[{"vin": "1FTFW1EG0BFA12345", "plate": "ABC123"}, ...]
Return ONLY valid JSON. No explanation.
"""

def extract_from_pdf(pdf_bytes: bytes) -> list[dict]:
    pdf_b64 = base64.standard_b64encode(pdf_bytes).decode('utf-8')
    msg = client.messages.create(
        model="claude-opus-4-8",
        max_tokens=2048,
        messages=[{
            "role": "user",
            "content": [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64}},
                {"type": "text", "text": VIN_EXTRACT_PROMPT}
            ]
        }]
    )
    import json
    return json.loads(msg.content[0].text)

def extract_from_csv(csv_bytes: bytes) -> list[dict]:
    text = csv_bytes.decode('utf-8')
    reader = csv.DictReader(io.StringIO(text))
    results = []
    for row in reader:
        # Find the VIN column (case-insensitive, common names)
        vin = None
        for key in row:
            if key.strip().upper() in ('VIN', 'VIN_NUMBER', 'VEHICLE_ID', 'VIN NUMBER'):
                vin = row[key].strip()
                break
        if vin and len(vin) == 17:
            results.append({'vin': vin, 'plate': row.get('PLATE', row.get('LICENSE_PLATE', ''))})
    return results
```

## Main Worker
```python
# worker.py
import sys
sys.path.insert(0, '../_shared')
from job_runner import run_loop
from nhtsa import decode_vin, get_recall_count
from extract_vins import extract_from_pdf, extract_from_csv
import time
import os
from supabase import create_client

supabase = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'])

def handle_vin_sweep(client_id: str, payload: dict, conn):
    document_url = payload.get('document_url')
    raw_vins = payload.get('vins', [])  # can also pass VINs directly

    # Pull VINs from document if provided
    if document_url:
        file_bytes = supabase.storage.from_('documents').download(document_url)
        if document_url.endswith('.csv'):
            raw_vins = extract_from_csv(file_bytes)
        else:
            raw_vins = extract_from_pdf(file_bytes)

    stats = {'total': len(raw_vins), 'success': 0, 'failed': 0, 'recalls': 0, 'failed_vins': []}

    for entry in raw_vins:
        vin = entry.get('vin', '').strip().upper()
        if not vin or len(vin) != 17:
            stats['failed'] += 1
            stats['failed_vins'].append(vin)
            continue

        decoded = decode_vin(vin)
        if not decoded:
            stats['failed'] += 1
            stats['failed_vins'].append(vin)
            continue

        # Recall count (quick check)
        recall_count = 0
        if decoded.get('make') and decoded.get('model') and decoded.get('year'):
            recall_count = get_recall_count(decoded['make'], decoded['model'], decoded['year'])
            stats['recalls'] += recall_count

        # Upsert vehicle
        supabase.table('vehicles').upsert({
            'client_id': client_id,
            'vin': vin,
            'plate': entry.get('plate'),
            **decoded
        }, on_conflict='vin').execute()

        stats['success'] += 1
        time.sleep(0.5)  # rate limit

    # Write audit row
    import psycopg2.extras
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO public.vin_sweep_results
                (client_id, total_vins, decoded_success, decoded_failed, recalls_found, failed_vins)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            client_id, stats['total'], stats['success'],
            stats['failed'], stats['recalls'],
            psycopg2.extras.Json(stats['failed_vins'])
        ))
        conn.commit()

    return {
        'total': stats['total'],
        'decoded': stats['success'],
        'failed': stats['failed'],
        'recalls_found': stats['recalls'],
    }

if __name__ == "__main__":
    run_loop('vin_sweep', handle_vin_sweep)
```

## Portal Admin Trigger
```typescript
// app/(admin)/clients/[id]/page.tsx — Run VIN Sweep button
async function runVinSweep(clientId: string, file?: File) {
  let documentUrl: string | undefined
  if (file) {
    const path = `${clientId}/vin-sweep/${Date.now()}_${file.name}`
    await supabase.storage.from('documents').upload(path, file)
    documentUrl = path
  }

  await fetch('/api/jobs', {
    method: 'POST',
    body: JSON.stringify({
      type: 'vin_sweep',
      client_id: clientId,
      payload: { document_url: documentUrl }
    })
  })
}
```

## Test VINs (real vehicles with known data)
```python
# Use these for local testing
TEST_VINS = [
    "1FTFW1EG0BFA12345",  # Ford F-150
    "1GNSCBEC5CR123456",  # Chevy Suburban
    "3C6UD5CL5CG123456",  # Ram 2500
    "1N6AA1E59HN123456",  # Nissan Titan
    "INVALID_VIN_12345",  # should fail gracefully
]
```

## What NOT to Build
- Don't build VIN validation beyond length check (NHTSA handles decoding errors)
- Don't store the raw NHTSA response — only extract the fields you need
- Don't decode recalls in this worker beyond a count (p13 handles the full recall pipeline)
- Don't build a UI for manual VIN entry one-by-one — bulk only

## Definition of Done
- [ ] worker.py runs locally with TEST_VINS and populates vehicles table
- [ ] Failed VINs logged in vin_sweep_results, don't crash the sweep
- [ ] PDF extraction pulls VINs correctly from a real insurance schedule
- [ ] No duplicate vehicles on second run (UNIQUE on vin)
- [ ] Admin panel button triggers job and shows Realtime status update
- [ ] After sweep, /vehicles portal page shows populated fleet
- [ ] dbt `fleet_profile` view returns correct breakdown by type and age
