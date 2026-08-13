# P0 — Fleet Foundation

## One-Line Purpose
Build the shared database schema, auth system, and portal skeleton that every other
fleet project plugs into. Nothing works without this project existing first.

## Why We're Building This
Every other project (p1 through p16) writes to the same Supabase database and reads
through the same Next.js portal. P0 creates the ground floor:
- The Supabase project (one, forever)
- Every shared table (clients, vehicles, job_runs, pending_approvals)
- GoTrue auth (magic link login)
- RLS policies on all tables
- The portal skeleton with (client) and (admin) route groups
- The shared Python utilities all workers import

Without P0, there is nothing to plug into.

## End Outcome (when complete)
- Supabase project created with all core tables and RLS enabled
- Jay can invite a test client via GoTrue magic link
- Test client logs into the portal and sees their (empty) dashboard
- Jay logs in and sees /admin panel showing all clients
- All shared Python utilities (`workers/_shared/`) exist and work
- `job_runs` table functions as message bus: insert a row, Railway worker picks it up
- `pending_approvals` table exists: the HITL inbox shared by all worker projects

## Build Order
P0 must be done before any other fleet project starts. Recommended order:
1. Create Supabase project
2. Run migrations (in order: clients → vehicles/drivers/vendors → transactions → job_runs)
3. Set up GoTrue (magic link, custom email templates)
4. Enable RLS + write policies
5. Test auth trigger (auto-create clients row on new user)
6. Create portal skeleton (Next.js, route groups, middleware)
7. Deploy portal to Vercel
8. Create `workers/_shared/` utilities
9. Smoke test: invite yourself, log in, see dashboard

## Fleet Business Connection
This IS the fleet business infrastructure. Every project delivered to a client
goes through P0's portal and database. When you onboard client #1:
- INSERT into clients
- Invite their email to GoTrue
- They get a magic link, log in, and see their vehicles
- All their data is isolated from other clients via RLS on client_id

Scaling from 1 to 50 clients = 50 INSERTs into clients. Nothing else changes.

## Database Schema

### Core Tables (every other project depends on these)
```sql
-- Layer 0: Identity
clients(id UUID, email TEXT, company_name TEXT, onboarded_at TIMESTAMPTZ, active BOOL)
-- id = GoTrue auth.uid() — same UUID, linked by GoTrue trigger

-- Layer 1: Master Data
vehicles(id UUID, client_id UUID, vin TEXT, plate TEXT, year INT, make TEXT,
         model TEXT, trim TEXT, status TEXT, assigned_driver_id UUID)
drivers(id UUID, client_id UUID, name TEXT, email TEXT, license_number TEXT)
vendors(id UUID, client_id UUID, name TEXT, type TEXT, phone TEXT, email TEXT)

-- Layer 2: Jobs
job_runs(id UUID, client_id UUID, type TEXT, status TEXT, payload JSONB,
         result JSONB, cost_usd NUMERIC, duration_ms INT, error TEXT,
         created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ)
-- status: queued | running | done | failed
-- type: invoice_extract | vin_sweep | recall_check | insurance_quote | ...

-- Layer 3: HITL Inbox
pending_approvals(id UUID, client_id UUID, type TEXT, payload JSONB, status TEXT,
                  actioned_by TEXT, actioned_at TIMESTAMPTZ, created_at TIMESTAMPTZ)
-- status: pending | approved | rejected
-- type: invoice_line_disputed | vendor_change | compliance_override | ...
```

### RLS Policy Template (applied to every table)
```sql
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;

CREATE POLICY "client_isolation" ON {table}
    FOR ALL USING (client_id = auth.uid());

-- Workers use service_role key — bypasses RLS
-- Portal uses anon key — RLS enforced
```

### GoTrue Trigger (auto-create clients on signup)
```sql
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS trigger AS $$
BEGIN
    INSERT INTO public.clients (id, email, created_at)
    VALUES (NEW.id, NEW.email, NOW());
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;

CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
```

## Portal Architecture

### Route Groups
```
apps/portal/app/
├── (auth)/
│   └── login/page.tsx          ← magic link form
├── (client)/
│   ├── layout.tsx               ← checks session, redirects to login
│   ├── dashboard/page.tsx       ← TCO summary (reads analytics.fleet_cost_per_km)
│   ├── vehicles/page.tsx        ← vehicle list + health scores
│   ├── invoices/page.tsx        ← invoice history + approval inbox
│   ├── compliance/page.tsx      ← registration + CVOR calendar
│   ├── recalls/page.tsx         ← open recall alerts (p13 data)
│   ├── insurance/page.tsx       ← renewal status + quotes (p11 data)
│   └── reports/page.tsx         ← quarterly PDFs (p8 data)
├── (admin)/
│   ├── layout.tsx               ← checks session + ADMIN_EMAIL env var
│   ├── clients/page.tsx         ← list all clients, onboard new
│   ├── jobs/page.tsx            ← job_runs monitor
│   └── pipeline/page.tsx        ← worker health dashboard
└── api/
    ├── jobs/route.ts            ← POST: enqueue a job_run
    └── webhooks/route.ts        ← receive Railway worker callbacks
```

### Admin Middleware
```typescript
// (admin)/layout.tsx
import { redirect } from 'next/navigation'
import { createServerComponentClient } from '@supabase/auth-helpers-nextjs'

export default async function AdminLayout({ children }) {
  const supabase = createServerComponentClient({ cookies })
  const { data: { session } } = await supabase.auth.getSession()

  if (!session) redirect('/login')
  if (session.user.email !== process.env.ADMIN_EMAIL) redirect('/dashboard')

  return <>{children}</>
}
```

## Tech Stack
```
Database:  Supabase (Postgres 15 + GoTrue + Realtime + Storage)
Portal:    Next.js 14 (App Router), TypeScript, Tailwind, supabase-js, Recharts
Workers:   Python 3.11, psycopg2, supabase-py, anthropic
Railway:   Hosts all Python workers + cron jobs
Vercel:    Hosts the portal
dbt:       Runs from Railway cron (dbt run --target prod)
```

## Key Files to Create
```
p0-fleet-foundation/
├── supabase/
│   └── migrations/
│       ├── 001_core_tables.sql       ← clients, vehicles, drivers, vendors
│       ├── 002_job_runs.sql          ← job_runs + pending_approvals
│       ├── 003_rls_policies.sql      ← RLS on every table
│       └── 004_auth_trigger.sql      ← GoTrue auto-create clients
├── workers/
│   └── _shared/
│       ├── db.py                     ← psycopg2 connection pool
│       ├── supabase_client.py        ← supabase-py + service role key
│       ├── job_runner.py             ← base polling loop
│       └── claude_client.py          ← Anthropic API wrapper
└── apps/
    └── portal/
        ├── app/
        │   ├── (auth)/login/
        │   ├── (client)/
        │   └── (admin)/
        ├── lib/
        │   └── supabase/
        │       ├── client.ts         ← browser client (anon key)
        │       └── server.ts         ← server client (service role)
        ├── package.json
        ├── next.config.ts
        └── tailwind.config.ts
```

## Definition of Done
- [ ] All migrations run successfully in Supabase Studio
- [ ] GoTrue trigger creates a clients row when a user signs up
- [ ] Magic link login works (test with your own email)
- [ ] /dashboard loads (empty state is fine)
- [ ] /admin loads only when logged in as ADMIN_EMAIL
- [ ] Any other email is redirected away from /admin
- [ ] job_runs table accepts an INSERT via Supabase Studio
- [ ] `workers/_shared/job_runner.py` claims the queued row correctly
- [ ] Portal deployed to Vercel
