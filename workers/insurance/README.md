# P11 — Insurance Package

## One-Line Purpose
Consolidate a client's fleet onto one unified policy with one renewal date. Automate the
underwriting package creation and use a Vapi voice agent to get competing broker quotes —
delivering $9K–$30K in annual savings before Jay even signs a retainer.

## Why We're Building This
This is the strongest 0→1 entry hook in the fleet business.

The problem is concrete and large:
- A 20-vehicle fleet pays $60K–$120K/year in commercial auto insurance
- Most trades companies have 3–5 separate policies (vehicles added at different times,
  different brokers, different renewal dates)
- Competitive quoting saves 15–25% = $9K–$30K per year
- The consolidation bonus is permanent: one renewal date means policy bundling savings

Jay can pitch this in the first meeting without needing GeoTab access, without reading
a single invoice, and without any existing client data. Just their current insurance
schedule (a 1-page document most fleet owners have).

The payback pitch: "I will save you more than my retainer in the first renewal alone."

## End Outcome (when complete)
- Client uploads their insurance renewal schedule (PDF) to the portal
- Worker extracts vehicle list, current premiums, renewal dates
- Worker decodes every VIN (NHTSA API), pulls recall and claims history
- Worker generates a professional underwriting package (PDF)
- Vapi voice agent calls 3–4 pre-selected commercial brokers with the package
- Broker quotes returned → comparison table inserted into portal
- Client sees their savings estimate + renewal recommendation in the portal
- Jay reviews and approves before anything is sent to the client

## Fleet Business Connection
- This is the entry product that gets Jay a signed retainer
- The VIN sweep done here flows into p2-vin-sweep and p13-recall-monitor
- The extracted vehicle list is the seed data for `vehicles` table (first data population)
- The insurance savings proof of concept becomes part of p8's quarterly report
- The broker call recordings can be stored in Supabase Storage for reference
- Claims history pulled here feeds `analytics.vehicle_health_score`

## Revenue Impact Modeled
```
Client: 20 vehicles, $80K annual premium (current, fragmented)
Consolidated + retendered: $60K → saves $20K/year
Jay charges: $2,250/month retainer = $27K/year
Client ROI: insurance savings alone nearly pay for the retainer
Net-net for client: $7K gain year 1, recurring forever after
```

## Tech Stack

### Step 1: Document Upload
```
Portal: client uploads PDF to Supabase Storage → bucket: documents/
Worker trigger: portal POSTs to /api/jobs with type='insurance_extract'
              payload: { document_url: '...', client_id: '...' }
```

### Step 2: Insurance Extraction Worker
```
Python worker (Railway) claims job_run type='insurance_extract'
Claude API: extracts structured data from PDF
Output: list of vehicles with premiums, renewal dates, coverage types
Writes to: insurance_policies table + vehicles table (seeds fleet)
```

### Step 3: VIN Enrichment
```
Same worker: for each VIN, calls NHTSA decode API
Adds: make, model, year, body class, GVWR
Updates vehicles table with decoded fields
```

### Step 4: Underwriting Package Generation
```
Worker type='insurance_package'
Claude API: generates professional PDF-ready summary
Contents: fleet profile, loss run summary, vehicle schedule, renewal targets
Output: PDF stored to Supabase Storage → documents/underwriting_packages/
```

### Step 5: Broker Outreach (Vapi Voice Agent)
```
Vapi API: AI phone call to broker
Script: introduces Jay, describes fleet, asks for a quote
After call: Vapi webhook sends transcript + summary to /api/webhooks/vapi
Worker writes: broker_quotes table
Portal shows: quote comparison table, estimated savings
```

### Database
```sql
insurance_policies(
    id UUID, client_id UUID, vehicle_id UUID,
    broker TEXT, policy_number TEXT, premium_annual NUMERIC,
    renewal_date DATE, coverage_type TEXT, coverage_limit NUMERIC,
    deductible NUMERIC, document_url TEXT,
    created_at TIMESTAMPTZ
)

broker_quotes(
    id UUID, client_id UUID, broker_name TEXT, broker_phone TEXT,
    premium_quoted NUMERIC, coverage_type TEXT, coverage_limit NUMERIC,
    deductible NUMERIC, valid_until DATE, notes TEXT,
    call_transcript TEXT, call_recording_url TEXT,
    created_at TIMESTAMPTZ
)
```

### dbt Models
```sql
-- analytics.insurance_summary (VIEW)
-- Per client: current premium, best quote, estimated savings, renewal date
SELECT
    c.id AS client_id, c.company_name,
    SUM(ip.premium_annual) AS current_total_premium,
    MIN(bq.premium_quoted) AS best_quote,
    SUM(ip.premium_annual) - MIN(bq.premium_quoted) AS estimated_savings,
    MIN(ip.renewal_date) AS next_renewal_date,
    COUNT(DISTINCT ip.vehicle_id) AS vehicles_insured
FROM public.clients c
LEFT JOIN public.insurance_policies ip ON ip.client_id = c.id
LEFT JOIN public.broker_quotes bq ON bq.client_id = c.id
GROUP BY c.id, c.company_name
```

## Key Files to Create
```
p11-insurance-package/
├── workers/
│   └── insurance/
│       ├── worker.py             ← main job handler
│       ├── extract.py            ← Claude API: PDF → structured data
│       ├── enrich.py             ← NHTSA VIN decode
│       ├── package.py            ← generate underwriting PDF
│       ├── broker_call.py        ← Vapi integration
│       ├── Dockerfile
│       └── requirements.txt
├── supabase/
│   └── migrations/
│       ├── 001_insurance_tables.sql
│       └── 002_rls_insurance.sql
└── dbt/
    └── models/
        └── marts/
            └── insurance_summary.sql
```

## Portal Integration
The `/insurance` route (already stubbed in p0) shows:
1. Upload button for insurance renewal schedule
2. Current premium breakdown per vehicle
3. Broker quote comparison table
4. Savings estimate highlight card
5. Renewal date countdown

HITL checkpoint: Jay approves the underwriting package before the voice agent calls brokers.
`pending_approvals` row type='insurance_package_ready' holds the package URL until Jay clicks approve.

## What Makes This the Right 0→1 Product
- No GeoTab hardware needed
- Works from a PDF the client already has
- Tangible dollar savings = obvious ROI
- Deliverable in 2 weeks from first conversation
- Creates the vehicle database automatically (seed data for everything else)
- Justifies retainer before any other service is delivered

## Definition of Done
- [ ] Client can upload a PDF to the portal
- [ ] Worker extracts vehicle list and current premiums
- [ ] VIN enrichment populates vehicles table correctly
- [ ] Underwriting package PDF is generated and stored
- [ ] Vapi calls one broker and logs the transcript
- [ ] Broker quote appears in the portal
- [ ] savings estimate shows on the /insurance page
- [ ] HITL approval flow works (Jay approves before broker calls)
- [ ] dbt insurance_summary view returns correct totals
