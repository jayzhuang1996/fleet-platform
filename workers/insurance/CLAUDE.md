# CLAUDE.md — P11 Insurance Package

## Your Role
Build the 0→1 entry product for the fleet business. This is the first thing a prospect
sees that demonstrates real dollar value. Every piece of it must be client-presentable.

## Critical Dependencies
- P0 must exist: clients, vehicles, pending_approvals, job_runs tables + RLS
- workers/_shared/db.py, supabase_client.py, job_runner.py must exist
- Supabase Storage bucket `documents` must be created

## Build Order
1. `supabase/migrations/001_insurance_tables.sql`
2. `supabase/migrations/002_rls_insurance.sql`
3. `workers/insurance/extract.py` — Claude API: PDF → JSON
4. `workers/insurance/enrich.py` — NHTSA VIN decode
5. `workers/insurance/package.py` — underwriting PDF generation
6. `workers/insurance/worker.py` — main job dispatcher
7. Test extract locally with a real insurance PDF
8. `workers/insurance/broker_call.py` — Vapi integration
9. Deploy to Railway
10. dbt model
11. Portal /insurance page

## Environment Variables
```
SUPABASE_URL=
SUPABASE_SERVICE_KEY=
DATABASE_URL=
ANTHROPIC_API_KEY=
VAPI_API_KEY=              # sign up at vapi.ai
VAPI_PHONE_NUMBER_ID=      # buy a number in Vapi dashboard
NEXT_PUBLIC_SUPABASE_URL=
NEXT_PUBLIC_SUPABASE_ANON_KEY=
```

## Database Migration
```sql
-- 001_insurance_tables.sql

CREATE TABLE IF NOT EXISTS public.insurance_policies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    vehicle_id UUID REFERENCES public.vehicles(id),
    broker TEXT,
    policy_number TEXT,
    premium_annual NUMERIC(10, 2),
    renewal_date DATE,
    coverage_type TEXT,         -- collision | comprehensive | liability | ...
    coverage_limit NUMERIC(12, 2),
    deductible NUMERIC(8, 2),
    document_url TEXT,          -- Supabase Storage path
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.broker_quotes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    broker_name TEXT NOT NULL,
    broker_phone TEXT,
    premium_quoted NUMERIC(10, 2),
    coverage_type TEXT,
    coverage_limit NUMERIC(12, 2),
    deductible NUMERIC(8, 2),
    valid_until DATE,
    notes TEXT,
    call_transcript TEXT,
    call_recording_url TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

```sql
-- 002_rls_insurance.sql
ALTER TABLE public.insurance_policies ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.insurance_policies
    FOR ALL USING (client_id = auth.uid());

ALTER TABLE public.broker_quotes ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.broker_quotes
    FOR ALL USING (client_id = auth.uid());
```

## PDF Extraction Worker
```python
# extract.py
import anthropic
import base64
from supabase import create_client
import os

client = anthropic.Anthropic(api_key=os.environ['ANTHROPIC_API_KEY'])

EXTRACTION_PROMPT = """
You are extracting data from a commercial fleet insurance renewal schedule.
Return a JSON object with this exact structure:
{
  "renewal_date": "YYYY-MM-DD or null",
  "broker": "broker company name or null",
  "vehicles": [
    {
      "vin": "17-char VIN or null",
      "plate": "license plate or null",
      "year": 2019,
      "make": "Ford",
      "model": "F-150",
      "premium_annual": 3200.00,
      "coverage_type": "collision+comprehensive",
      "coverage_limit": 1000000,
      "deductible": 1000
    }
  ],
  "total_premium_annual": 0.0
}
Return ONLY valid JSON. No markdown. No explanation.
"""

def extract_insurance_pdf(pdf_bytes: bytes) -> dict:
    pdf_b64 = base64.standard_b64encode(pdf_bytes).decode('utf-8')
    message = client.messages.create(
        model="claude-opus-4-8",   # best for document extraction
        max_tokens=4096,
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": "application/pdf",
                        "data": pdf_b64
                    }
                },
                {
                    "type": "text",
                    "text": EXTRACTION_PROMPT
                }
            ]
        }]
    )
    import json
    return json.loads(message.content[0].text)
```

## VIN Enrichment
```python
# enrich.py
import requests

def decode_vin(vin: str) -> dict:
    url = f"https://api.nhtsa.gov/vehicles/decodevinvalues/{vin}?format=json"
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        result = r.json()['Results'][0]
        return {
            'make': result.get('Make'),
            'model': result.get('Model'),
            'year': int(result.get('ModelYear', 0)) or None,
            'body_class': result.get('BodyClass'),
            'gvwr': result.get('GVWR'),
        }
    except Exception as e:
        print(f"VIN decode failed for {vin}: {e}")
        return {}
```

## Main Worker (job dispatcher)
```python
# worker.py
import sys
sys.path.insert(0, '../_shared')
from job_runner import run_loop
from extract import extract_insurance_pdf
from enrich import decode_vin
import psycopg2
import psycopg2.extras
import os
from supabase import create_client

supabase = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'])

def handle_insurance_extract(client_id, payload, conn):
    # Download PDF from Supabase Storage
    document_url = payload['document_url']
    response = supabase.storage.from_('documents').download(document_url)
    pdf_bytes = response

    # Extract structured data
    extracted = extract_insurance_pdf(pdf_bytes)

    # Upsert vehicles + insurance policies
    for v in extracted.get('vehicles', []):
        # Enrich VIN
        if v.get('vin'):
            enriched = decode_vin(v['vin'])
            v.update({k: val for k, val in enriched.items() if val and not v.get(k)})

        # Upsert vehicle
        vehicle_result = supabase.table('vehicles').upsert({
            'client_id': client_id,
            'vin': v.get('vin'),
            'plate': v.get('plate'),
            'year': v.get('year'),
            'make': v.get('make'),
            'model': v.get('model'),
        }, on_conflict='vin').execute()

        vehicle_id = vehicle_result.data[0]['id'] if vehicle_result.data else None

        # Insert insurance policy
        if vehicle_id:
            supabase.table('insurance_policies').insert({
                'client_id': client_id,
                'vehicle_id': vehicle_id,
                'broker': extracted.get('broker'),
                'premium_annual': v.get('premium_annual'),
                'renewal_date': extracted.get('renewal_date'),
                'coverage_type': v.get('coverage_type'),
                'coverage_limit': v.get('coverage_limit'),
                'deductible': v.get('deductible'),
                'document_url': document_url,
            }).execute()

    # Queue approval for underwriting package
    supabase.table('pending_approvals').insert({
        'client_id': client_id,
        'type': 'insurance_package_ready',
        'payload': {
            'vehicle_count': len(extracted.get('vehicles', [])),
            'total_premium': extracted.get('total_premium_annual'),
            'renewal_date': extracted.get('renewal_date'),
        }
    }).execute()

    return {
        'vehicles_extracted': len(extracted.get('vehicles', [])),
        'total_premium': extracted.get('total_premium_annual'),
    }

if __name__ == "__main__":
    run_loop('insurance_extract', handle_insurance_extract)
```

## Vapi Broker Call
```python
# broker_call.py
import requests
import os

VAPI_API_KEY = os.environ['VAPI_API_KEY']
VAPI_PHONE_NUMBER_ID = os.environ['VAPI_PHONE_NUMBER_ID']

def call_broker(client_id: str, broker_name: str, broker_phone: str, fleet_summary: dict):
    script = f"""
    Hi, my name is Jay. I'm a fleet management consultant calling on behalf of a commercial
    fleet client with {fleet_summary['vehicle_count']} vehicles.
    I'm looking to get a competitive quote for their commercial auto insurance renewal.
    Their current annual premium is approximately ${fleet_summary['current_premium']:,.0f}.
    Would you be able to provide a quote? I can send the vehicle schedule by email.
    """

    payload = {
        "phoneNumberId": VAPI_PHONE_NUMBER_ID,
        "customer": {"number": broker_phone, "name": broker_name},
        "assistant": {
            "model": {
                "provider": "anthropic",
                "model": "claude-haiku-4-5-20251001",  # fast + cheap for voice
                "messages": [{"role": "system", "content": script}]
            },
            "voice": {"provider": "11labs", "voiceId": "adam"},
            "recordingEnabled": True,
        },
        "metadata": {"client_id": client_id, "broker_name": broker_name}
    }

    r = requests.post(
        "https://api.vapi.ai/call/phone",
        headers={"Authorization": f"Bearer {VAPI_API_KEY}"},
        json=payload
    )
    r.raise_for_status()
    return r.json()['id']  # call_id for tracking
```

## Portal Upload Flow
```typescript
// app/(client)/insurance/page.tsx (upload section)
async function uploadInsuranceDoc(file: File) {
  const supabase = createClient()
  const { data: { session } } = await supabase.auth.getSession()
  const path = `${session!.user.id}/insurance/${Date.now()}_${file.name}`

  // Upload to Storage
  await supabase.storage.from('documents').upload(path, file)

  // Enqueue extraction job
  await fetch('/api/jobs', {
    method: 'POST',
    body: JSON.stringify({ type: 'insurance_extract', payload: { document_url: path } })
  })
}
```

```typescript
// app/api/jobs/route.ts
import { createServerComponentClient } from '@supabase/auth-helpers-nextjs'
import { NextRequest, NextResponse } from 'next/server'

export async function POST(req: NextRequest) {
  const supabase = createServerComponentClient({ cookies })
  const { data: { session } } = await supabase.auth.getSession()
  if (!session) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })

  const { type, payload } = await req.json()
  await supabase.from('job_runs').insert({
    client_id: session.user.id,
    type,
    payload,
    status: 'queued'
  })
  return NextResponse.json({ ok: true })
}
```

## What NOT to Build
- Don't build email delivery of the underwriting package yet (portal link is enough for MVP)
- Don't automate Vapi calls without HITL approval first (Jay must review before any call)
- Don't build policy comparison for more than 4 brokers (diminishing returns)
- Don't try to parse Transport Canada or DMV records — focus on what clients bring you

## Definition of Done
- [ ] Migrations run without error
- [ ] Upload flow works: client uploads PDF → job queued → worker claims it
- [ ] PDF extraction returns correct vehicle list and premiums
- [ ] VINs are decoded and vehicles table is populated
- [ ] pending_approvals row created for Jay to review
- [ ] After Jay approves, broker_call.py initiates a Vapi call
- [ ] Vapi webhook writes transcript to broker_quotes table
- [ ] /insurance portal page shows current premiums vs broker quotes
- [ ] savings estimate is visually prominent on the page
