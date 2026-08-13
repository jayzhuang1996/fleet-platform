# CLAUDE.md — P1 Invoice Extraction

## Your Role
Build the pipeline that turns raw PDF invoices into structured database rows with anomaly flags.
This is the core data-capture mechanism for the entire fleet audit business.

The extraction must be robust — invoices from different vendors look completely different
(tire shops, dealerships, fuel cards, body shops). Claude handles the variance.
Your job is to wire the pipeline correctly and ensure the HITL review flow works.

## Critical Dependencies
- P0 must exist: `clients`, `vehicles`, `vendors`, `pending_approvals`, `job_runs` + RLS
- `workers/_shared/db.py`, `supabase_client.py`, `job_runner.py` must exist
- Supabase Storage bucket `documents` must exist

## Build Order
1. `supabase/migrations/001_invoices.sql`
2. `supabase/migrations/002_rls_invoices.sql`
3. `workers/invoice-extract/extractor.py` — Claude PDF → JSON
4. `workers/invoice-extract/linker.py` — match to vehicles + vendors
5. `workers/invoice-extract/anomaly.py` — flag rules + pending_approval insert
6. `workers/invoice-extract/worker.py` — job handler wiring everything together
7. Test locally with 3 real invoice PDFs (different vendor types)
8. Deploy to Railway
9. Portal /invoices page upload + review flow
10. dbt models

## Environment Variables
```
SUPABASE_URL=
SUPABASE_SERVICE_KEY=
DATABASE_URL=
ANTHROPIC_API_KEY=
```

## Database Migration
```sql
-- 001_invoices.sql

CREATE TABLE IF NOT EXISTS public.invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    vehicle_id UUID REFERENCES public.vehicles(id),
    vendor_id UUID REFERENCES public.vendors(id),
    document_url TEXT NOT NULL,            -- Supabase Storage path
    invoice_number TEXT,
    invoice_date DATE,
    subtotal NUMERIC(10, 2),
    tax NUMERIC(10, 2),
    total NUMERIC(10, 2),
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | disputed | paid
    human_verified BOOL NOT NULL DEFAULT false,
    extraction_cost_usd NUMERIC(8, 4),
    raw_extraction JSONB,                  -- full Claude response, for debugging
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_invoices_client_date ON public.invoices(client_id, invoice_date DESC);
CREATE INDEX idx_invoices_vehicle ON public.invoices(vehicle_id);
CREATE INDEX idx_invoices_verified ON public.invoices(client_id, human_verified);

CREATE TABLE IF NOT EXISTS public.invoice_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_id UUID NOT NULL REFERENCES public.invoices(id) ON DELETE CASCADE,
    client_id UUID NOT NULL REFERENCES public.clients(id),
    description TEXT,
    type TEXT,                             -- labour | parts | fuel | tax | other
    quantity NUMERIC(8, 3),
    unit_price NUMERIC(10, 2),
    amount NUMERIC(10, 2)
);

CREATE INDEX idx_invoice_lines_invoice ON public.invoice_lines(invoice_id);
CREATE INDEX idx_invoice_lines_client ON public.invoice_lines(client_id, type);
```

```sql
-- 002_rls_invoices.sql
ALTER TABLE public.invoices ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.invoices
    FOR ALL USING (client_id = auth.uid());

ALTER TABLE public.invoice_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.invoice_lines
    FOR ALL USING (client_id = auth.uid());
```

## Claude Extractor
```python
# extractor.py
import anthropic
import base64
import json
import os

client = anthropic.Anthropic(api_key=os.environ['ANTHROPIC_API_KEY'])

SYSTEM = """You are extracting data from a vehicle maintenance or fleet service invoice.
Be precise with amounts. If a field is not present, use null. Do not guess or infer values
that aren't clearly stated in the document."""

PROMPT = """Extract this invoice into the following JSON structure. Return ONLY valid JSON.

{
  "vendor": "company name",
  "invoice_date": "YYYY-MM-DD or null",
  "invoice_number": "string or null",
  "vehicle_vin": "17-char VIN or null",
  "vehicle_plate": "license plate or null",
  "vehicle_description": "year make model if mentioned, or null",
  "subtotal": 0.00,
  "tax": 0.00,
  "total": 0.00,
  "line_items": [
    {
      "description": "what was done or supplied",
      "type": "labour or parts or fuel or tax or other",
      "quantity": 1.0,
      "unit_price": 0.00,
      "amount": 0.00
    }
  ],
  "anomalies": [
    {
      "type": "duplicate_line or labour_spike or markup or vin_mismatch or other",
      "description": "plain English description of the concern",
      "severity": "low or medium or high"
    }
  ]
}"""

def extract_invoice(pdf_bytes: bytes) -> tuple[dict, float]:
    pdf_b64 = base64.standard_b64encode(pdf_bytes).decode('utf-8')
    response = client.messages.create(
        model="claude-opus-4-8",
        max_tokens=4096,
        system=SYSTEM,
        messages=[{
            "role": "user",
            "content": [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64}},
                {"type": "text", "text": PROMPT}
            ]
        }]
    )
    result = json.loads(response.content[0].text)
    # Calculate cost: ~$15/M input tokens, ~$75/M output tokens for Opus
    cost_usd = (response.usage.input_tokens * 15 + response.usage.output_tokens * 75) / 1_000_000
    return result, cost_usd
```

## Vendor + Vehicle Linker
```python
# linker.py
from supabase import Client

def find_or_create_vendor(supabase: Client, client_id: str, vendor_name: str) -> str | None:
    if not vendor_name:
        return None
    # Try exact match first
    result = supabase.table('vendors').select('id').eq('client_id', client_id).eq('name', vendor_name).limit(1).execute()
    if result.data:
        return result.data[0]['id']
    # Try case-insensitive fuzzy match
    result = supabase.table('vendors').select('id, name').eq('client_id', client_id).ilike('name', f'%{vendor_name[:10]}%').limit(3).execute()
    if result.data:
        return result.data[0]['id']
    # Create new vendor
    new = supabase.table('vendors').insert({'client_id': client_id, 'name': vendor_name}).execute()
    return new.data[0]['id'] if new.data else None

def find_vehicle(supabase: Client, client_id: str, vin: str | None, plate: str | None) -> str | None:
    if vin:
        result = supabase.table('vehicles').select('id').eq('client_id', client_id).eq('vin', vin).limit(1).execute()
        if result.data:
            return result.data[0]['id']
    if plate:
        result = supabase.table('vehicles').select('id').eq('client_id', client_id).eq('plate', plate).limit(1).execute()
        if result.data:
            return result.data[0]['id']
    return None
```

## Anomaly Handler
```python
# anomaly.py
from supabase import Client
import json

HIGH_LABOUR_RATE_THRESHOLD = 250.00  # $/hour — flag if unit_price exceeds this

def check_anomalies(extracted: dict, existing_anomalies: list) -> list:
    anomalies = list(existing_anomalies)  # Claude's own flags

    line_items = extracted.get('line_items', [])
    descriptions = [l['description'].lower() for l in line_items if l.get('description')]

    # Duplicate line items
    seen = {}
    for item in line_items:
        key = (item.get('description', '').lower(), item.get('amount', 0))
        if key in seen:
            anomalies.append({
                'type': 'duplicate_line',
                'description': f"Duplicate line: '{item.get('description')}' appears more than once",
                'severity': 'high'
            })
        seen[key] = True

    # Labour rate spike
    for item in line_items:
        if item.get('type') == 'labour' and item.get('unit_price', 0) > HIGH_LABOUR_RATE_THRESHOLD:
            anomalies.append({
                'type': 'labour_spike',
                'description': f"Labour rate ${item['unit_price']:.2f}/hr exceeds threshold (${HIGH_LABOUR_RATE_THRESHOLD:.2f}/hr)",
                'severity': 'medium'
            })

    return anomalies

def create_approval_requests(supabase: Client, client_id: str, invoice_id: str, anomalies: list):
    high_medium = [a for a in anomalies if a['severity'] in ('high', 'medium')]
    if not high_medium:
        return
    supabase.table('pending_approvals').insert({
        'client_id': client_id,
        'type': 'invoice_anomaly',
        'payload': {
            'invoice_id': invoice_id,
            'anomaly_count': len(high_medium),
            'anomalies': high_medium
        }
    }).execute()
```

## Main Worker
```python
# worker.py
import sys
sys.path.insert(0, '../_shared')
from job_runner import run_loop
from extractor import extract_invoice
from linker import find_or_create_vendor, find_vehicle
from anomaly import check_anomalies, create_approval_requests
import os
from supabase import create_client

supabase = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'])

def handle_invoice_extract(client_id: str, payload: dict, conn):
    document_url = payload['document_url']

    # Download PDF from Storage
    pdf_bytes = supabase.storage.from_('documents').download(document_url)

    # Extract with Claude
    extracted, cost_usd = extract_invoice(pdf_bytes)

    # Link to existing records
    vendor_id = find_or_create_vendor(supabase, client_id, extracted.get('vendor'))
    vehicle_id = find_vehicle(supabase, client_id, extracted.get('vehicle_vin'), extracted.get('vehicle_plate'))

    # Write invoice
    invoice_result = supabase.table('invoices').insert({
        'client_id': client_id,
        'vehicle_id': vehicle_id,
        'vendor_id': vendor_id,
        'document_url': document_url,
        'invoice_number': extracted.get('invoice_number'),
        'invoice_date': extracted.get('invoice_date'),
        'subtotal': extracted.get('subtotal'),
        'tax': extracted.get('tax'),
        'total': extracted.get('total'),
        'extraction_cost_usd': cost_usd,
        'raw_extraction': extracted,
    }).execute()

    invoice_id = invoice_result.data[0]['id']

    # Write line items
    lines = [{
        'invoice_id': invoice_id,
        'client_id': client_id,
        'description': l.get('description'),
        'type': l.get('type', 'other'),
        'quantity': l.get('quantity'),
        'unit_price': l.get('unit_price'),
        'amount': l.get('amount'),
    } for l in extracted.get('line_items', [])]

    if lines:
        supabase.table('invoice_lines').insert(lines).execute()

    # Check anomalies and create HITL requests
    all_anomalies = check_anomalies(extracted, extracted.get('anomalies', []))
    create_approval_requests(supabase, client_id, invoice_id, all_anomalies)

    return {
        'invoice_id': invoice_id,
        'total': extracted.get('total'),
        'line_item_count': len(lines),
        'anomaly_count': len(all_anomalies),
        'cost_usd': cost_usd,
    }

if __name__ == "__main__":
    run_loop('invoice_extract', handle_invoice_extract)
```

## Portal Upload Flow
```typescript
// app/(client)/invoices/page.tsx — upload zone
async function uploadInvoice(file: File) {
  const supabase = createClient()
  const { data: { session } } = await supabase.auth.getSession()
  const path = `${session!.user.id}/invoices/${Date.now()}_${file.name}`

  await supabase.storage.from('documents').upload(path, file)

  await fetch('/api/jobs', {
    method: 'POST',
    body: JSON.stringify({ type: 'invoice_extract', payload: { document_url: path } })
  })
}
```

## dbt Staging Model
```sql
-- stg_invoices.sql
{{ config(materialized='view') }}
SELECT
    i.id, i.client_id, i.vehicle_id, i.vendor_id,
    i.invoice_number, i.invoice_date, i.total,
    i.status, i.human_verified,
    il.description, il.type AS line_type, il.amount
FROM public.invoices i
JOIN public.invoice_lines il ON il.invoice_id = i.id
WHERE i.human_verified = true    -- staging only shows verified invoices
```

## What NOT to Build
- Don't build email ingestion yet (portal upload is enough for MVP)
- Don't auto-approve any invoice without HITL — even if no anomalies found
- Don't try to match vendor names with fuzzy NLP — simple string match is enough
- Don't store invoice PDFs anywhere except Supabase Storage (never in the DB)
- Don't build a dispute resolution workflow yet — just flag it and let Jay handle offline

## Definition of Done
- [ ] Migration runs without error
- [ ] worker.py processes a real invoice PDF and writes invoice + lines to Supabase
- [ ] Anomalies create pending_approvals rows
- [ ] Vendor linked or created correctly
- [ ] Vehicle linked by VIN or plate (null if not found — don't crash)
- [ ] Portal /invoices upload works end-to-end
- [ ] Pending review tab shows invoices with anomalies
- [ ] Jay can approve from portal → human_verified flips to true
- [ ] dbt staging model only returns human_verified = true rows
- [ ] extraction_cost_usd logged per invoice (track Claude spend)
