# P1 — Invoice Extraction

## One-Line Purpose
Client drops a maintenance or fuel invoice PDF into the portal. A Railway worker sends it
to Claude, extracts every line item into structured rows, flags anything anomalous,
and queues a human-in-the-loop review before the data is trusted.

## Why We're Building This
Invoice auditing is the core value delivery of the retainer. Most trades fleet owners:
- Get 30–80 invoices per month across maintenance, fuel, tires, body work
- Never look at line items — they just pay whatever arrives
- Routinely pay for parts they didn't receive, labour rates above contract, or duplicate billings
- Lose $3K–$15K/year to unreviewed invoices on a 20-vehicle fleet

This project captures every invoice in structured form, making the audit possible.
Without structured data, auditing is just Jay reading PDFs manually. With it, it's
a dbt query away.

## End Outcome (when complete)
- Client uploads an invoice PDF via the portal (drag-and-drop or email forwarding)
- Worker extracts: vendor, vehicle, date, line items (part/labour/description/amount)
- Claude flags anomalies: labour rate spike, duplicate line item, VIN mismatch
- Jay reviews flagged items in the HITL inbox (`/invoices` → pending_approvals)
- After Jay approves, the invoice is marked `human_verified = true`
- dbt models on verified invoices only → cost per km, cost per vendor, anomaly trends
- Monthly: Jay runs an audit report showing what was found and what was recovered

## Fleet Business Connection
- The primary data source for p3-tco-dashboard (cost per vehicle)
- Anomaly flags create entries in pending_approvals (the shared HITL inbox from p0)
- Verified invoices feed `analytics.fleet_cost_per_km` and `analytics.cost_by_vendor`
- The audit findings go into the quarterly PDF report (p8)
- Vendor names extracted here seed the `vendors` dimension table
- Invoice → vendor → vehicle linkage enables true per-vehicle cost tracking

## Business Scenario
```
Month 1 delivery to client:
  - 47 invoices processed
  - 3 flagged anomalies: 2 duplicate labour lines, 1 parts markup 40% above estimate
  - Recovered or disputed: $1,840
  - Jay's retainer: $1,900/month
  Client: "You paid for yourself in month 1."
```

## Tech Stack

### Input Sources
```
Option A: Portal upload (client drags PDF to /invoices page)
Option B: Email forwarding (client forwards invoice emails to a dedicated address)
          → Postmark/SendGrid inbound webhook → /api/webhooks/email → Storage + job_runs
Option C: Bulk upload (Jay uploads a ZIP of PDFs during onboarding)
Start with Option A only. Add email forwarding after the core works.
```

### Worker (Railway — triggered by job_runs)
```
Type: one-shot job (not continuous, not cron)
Trigger: job_runs row type='invoice_extract', payload: { document_url: '...' }
Claude model: claude-opus-4-8 (best document understanding)
Runtime: Python 3.11
```

### Claude Extraction Prompt (structured output)
```
Extract all line items from this invoice into JSON.
Return exactly:
{
  "vendor": "...",
  "invoice_date": "YYYY-MM-DD",
  "invoice_number": "...",
  "vehicle_vin": "... or null",
  "vehicle_plate": "... or null",
  "subtotal": 0.00,
  "tax": 0.00,
  "total": 0.00,
  "line_items": [
    {
      "description": "...",
      "type": "labour | parts | fuel | tax | other",
      "quantity": 1.0,
      "unit_price": 0.00,
      "amount": 0.00
    }
  ],
  "anomalies": [
    {
      "type": "duplicate_line | labour_spike | markup | vin_mismatch | other",
      "description": "Plain English description of the concern",
      "severity": "low | medium | high"
    }
  ]
}
```

### Database
```sql
invoices(
    id UUID, client_id UUID, vehicle_id UUID,
    vendor_id UUID, document_url TEXT,
    invoice_number TEXT, invoice_date DATE,
    subtotal NUMERIC(10,2), tax NUMERIC(10,2), total NUMERIC(10,2),
    status TEXT DEFAULT 'pending',  -- pending | approved | disputed | paid
    human_verified BOOL DEFAULT false,
    extraction_cost_usd NUMERIC(8,4),
    created_at TIMESTAMPTZ
)

invoice_lines(
    id UUID, invoice_id UUID, client_id UUID,
    description TEXT, type TEXT,
    quantity NUMERIC(8,3), unit_price NUMERIC(10,2), amount NUMERIC(10,2)
)
```

Anomalies go to `pending_approvals` (from p0) with `type='invoice_anomaly'`.

### dbt Models
```sql
-- analytics.cost_by_vehicle (TABLE, nightly refresh)
SELECT
    v.client_id, v.id AS vehicle_id, v.vin, v.plate, v.make, v.model,
    SUM(il.amount) AS total_cost_ytd,
    COUNT(DISTINCT i.id) AS invoice_count,
    SUM(il.amount) FILTER (WHERE il.type = 'labour') AS labour_cost,
    SUM(il.amount) FILTER (WHERE il.type = 'parts') AS parts_cost
FROM public.vehicles v
JOIN public.invoices i ON i.vehicle_id = v.id AND i.human_verified = true
JOIN public.invoice_lines il ON il.invoice_id = i.id
WHERE i.invoice_date >= DATE_TRUNC('year', NOW())
GROUP BY v.client_id, v.id, v.vin, v.plate, v.make, v.model

-- analytics.vendor_spend (TABLE, nightly refresh)
SELECT
    v2.client_id, v2.id AS vendor_id, v2.name AS vendor_name, v2.type,
    COUNT(DISTINCT i.id) AS invoice_count,
    SUM(i.total) AS total_spend,
    AVG(i.total) AS avg_invoice_amount,
    MAX(i.invoice_date) AS last_invoice_date
FROM public.vendors v2
JOIN public.invoices i ON i.vendor_id = v2.id AND i.human_verified = true
WHERE i.invoice_date >= DATE_TRUNC('year', NOW())
GROUP BY v2.client_id, v2.id, v2.name, v2.type
```

## Key Files to Create
```
p1-invoice-extract/
├── workers/
│   └── invoice-extract/
│       ├── worker.py            ← job handler: download → extract → write
│       ├── extractor.py         ← Claude API: PDF → structured JSON
│       ├── linker.py            ← match vendor_name → vendors table, vin → vehicles
│       ├── anomaly.py           ← anomaly detection rules + pending_approval creation
│       ├── Dockerfile
│       └── requirements.txt
├── supabase/
│   └── migrations/
│       ├── 001_invoices.sql
│       └── 002_rls_invoices.sql
└── dbt/
    └── models/
        ├── staging/
        │   └── stg_invoices.sql
        └── marts/
            ├── cost_by_vehicle.sql
            └── vendor_spend.sql
```

## HITL Flow (Human-in-the-Loop)
```
1. Invoice uploaded → job queued → worker extracts
2. If anomalies found: INSERT into pending_approvals (type='invoice_anomaly')
3. Portal /invoices page shows pending review items (Realtime subscription)
4. Jay reviews each flag: approve / dispute / dismiss
5. On approval: invoice.human_verified = true
6. dbt models only aggregate human_verified = true invoices
```

This ensures no bad data enters the analytics layer without Jay's sign-off.

## Portal Integration
```
/invoices page:
  - Upload zone (drag PDF or click)
  - "Awaiting review" tab: invoices with anomalies in pending_approvals
  - "Verified" tab: human_verified = true invoices
  - Quick stats: monthly spend, top vendor, anomalies found this month

/invoices/[id] page:
  - Full line item table
  - Anomaly cards with approve/dispute buttons
  - Side panel: vehicle it belongs to, vendor history
```

## Definition of Done
- [ ] Upload PDF → job queued → worker extracts → invoice + lines in Supabase
- [ ] Anomalies create pending_approvals rows
- [ ] /invoices page shows awaiting review items
- [ ] Jay can approve or dispute from the portal
- [ ] Approved invoices set human_verified = true
- [ ] dbt `cost_by_vehicle` aggregates only verified invoices
- [ ] Vendor linkage works: "Jiffy Lube" → vendors table row
- [ ] VIN or plate on invoice links to correct vehicle row
