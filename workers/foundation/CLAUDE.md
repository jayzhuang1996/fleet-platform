# CLAUDE.md — P0 Fleet Foundation

## Your Role
You are building the infrastructure that every other fleet project depends on.
Be precise with SQL — wrong RLS policies will either expose one client's data to another
(security disaster) or block the portal from reading anything (broken app).
Test both cases explicitly.

## Critical Rule
The same UUID must exist in BOTH `auth.users` (GoTrue) AND `public.clients`.
The GoTrue trigger handles this automatically on signup. Never create a clients row manually
without also creating the corresponding GoTrue user — they must stay in sync.

## Build Order (do not skip steps)
1. Create Supabase project (one project, one database, forever)
2. Run `supabase/migrations/001_core_tables.sql`
3. Run `supabase/migrations/002_job_runs.sql`
4. Run `supabase/migrations/003_rls_policies.sql`
5. Run `supabase/migrations/004_auth_trigger.sql`
6. Test: invite yourself via GoTrue, verify clients row is auto-created
7. Create portal skeleton (Next.js App Router)
8. Implement (auth)/login magic link
9. Implement (client)/dashboard — empty state is fine
10. Implement (admin)/clients — just a list of clients table rows
11. Implement middleware for both route groups
12. Deploy to Vercel
13. Create `workers/_shared/` utilities
14. Test job_runs: INSERT a queued row, verify `job_runner.py` claims it

## Environment Variables
```
# Supabase
SUPABASE_URL=https://[ref].supabase.co
SUPABASE_SERVICE_KEY=eyJ...              # service_role — workers only
NEXT_PUBLIC_SUPABASE_URL=               # same as SUPABASE_URL
NEXT_PUBLIC_SUPABASE_ANON_KEY=eyJ...   # anon key — portal only

# Database (for dbt and psycopg2 workers)
DATABASE_URL=postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres

# Portal
ADMIN_EMAIL=jay@yourdomain.com
```

## Core Migration (do NOT change column names — all workers depend on these)
```sql
-- 001_core_tables.sql

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE IF NOT EXISTS public.clients (
    id UUID PRIMARY KEY,          -- MUST match auth.users.id
    email TEXT UNIQUE NOT NULL,
    company_name TEXT,
    onboarded_at TIMESTAMPTZ DEFAULT NOW(),
    active BOOLEAN DEFAULT true
);

CREATE TABLE IF NOT EXISTS public.vehicles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    vin TEXT UNIQUE,
    plate TEXT,
    year INT,
    make TEXT,
    model TEXT,
    trim TEXT,
    status TEXT DEFAULT 'active',  -- active | inactive | sold
    assigned_driver_id UUID,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.drivers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT,
    license_number TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.vendors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    type TEXT,     -- maintenance | fuel | body_shop | tire | ...
    phone TEXT,
    email TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

```sql
-- 002_job_runs.sql

CREATE TABLE IF NOT EXISTS public.job_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID REFERENCES public.clients(id),
    type TEXT NOT NULL,    -- invoice_extract | vin_sweep | recall_check | ...
    status TEXT NOT NULL DEFAULT 'queued',  -- queued | running | done | failed
    payload JSONB DEFAULT '{}',
    result JSONB,
    cost_usd NUMERIC(10, 4),
    duration_ms INT,
    error TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_job_runs_status_type ON public.job_runs(status, type, created_at);

CREATE TABLE IF NOT EXISTS public.pending_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    type TEXT NOT NULL,     -- invoice_line_disputed | vendor_change | compliance_override
    payload JSONB NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected
    actioned_by TEXT,
    actioned_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pending_approvals_status ON public.pending_approvals(client_id, status);
```

```sql
-- 003_rls_policies.sql
-- RLS on every table that has client_id

ALTER TABLE public.vehicles ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.vehicles
    FOR ALL USING (client_id = auth.uid());

ALTER TABLE public.drivers ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.drivers
    FOR ALL USING (client_id = auth.uid());

ALTER TABLE public.vendors ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.vendors
    FOR ALL USING (client_id = auth.uid());

ALTER TABLE public.pending_approvals ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_isolation" ON public.pending_approvals
    FOR ALL USING (client_id = auth.uid());

-- job_runs: clients can read their own; they can't insert (only workers insert)
ALTER TABLE public.job_runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY "client_read_own" ON public.job_runs
    FOR SELECT USING (client_id = auth.uid());

-- clients table: users can only read their own row
ALTER TABLE public.clients ENABLE ROW LEVEL SECURITY;
CREATE POLICY "read_own" ON public.clients
    FOR SELECT USING (id = auth.uid());
```

## Shared Python Utilities (`workers/_shared/`)
```python
# db.py — psycopg2 connection pool
import os
import psycopg2
from psycopg2 import pool

_pool = None

def get_pool():
    global _pool
    if _pool is None:
        _pool = pool.ThreadedConnectionPool(
            minconn=1, maxconn=5,
            dsn=os.environ['DATABASE_URL']
        )
    return _pool

def get_conn():
    return get_pool().getconn()

def release_conn(conn):
    get_pool().putconn(conn)
```

```python
# job_runner.py — base polling loop (all workers extend this)
import time
import psycopg2
from db import get_conn, release_conn

def claim_next_job(conn, job_type: str):
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE job_runs SET status='running', updated_at=NOW()
            WHERE id = (
                SELECT id FROM job_runs
                WHERE status='queued' AND type=%s
                ORDER BY created_at ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            )
            RETURNING id, client_id, payload
        """, (job_type,))
        conn.commit()
        return cur.fetchone()

def mark_done(conn, job_id, result, cost_usd, duration_ms):
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE job_runs
            SET status='done', result=%s, cost_usd=%s, duration_ms=%s, updated_at=NOW()
            WHERE id=%s
        """, (psycopg2.extras.Json(result), cost_usd, duration_ms, job_id))
        conn.commit()

def mark_failed(conn, job_id, error):
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE job_runs SET status='failed', error=%s, updated_at=NOW()
            WHERE id=%s
        """, (str(error), job_id))
        conn.commit()

def run_loop(job_type: str, handler_fn, poll_interval: int = 5):
    print(f"Worker starting: type={job_type}")
    while True:
        conn = get_conn()
        try:
            row = claim_next_job(conn, job_type)
            if row:
                job_id, client_id, payload = row
                import time
                start = time.time()
                try:
                    result = handler_fn(client_id, payload, conn)
                    duration_ms = int((time.time() - start) * 1000)
                    mark_done(conn, job_id, result, result.get('cost_usd', 0), duration_ms)
                except Exception as e:
                    mark_failed(conn, job_id, e)
                    print(f"Job {job_id} failed: {e}")
        finally:
            release_conn(conn)
        time.sleep(poll_interval)
```

## What NOT to Build
- No complex UI in the portal at this stage — empty states with "coming soon" are fine
- No analytics schema yet — dbt models are added per project
- No email templates yet — GoTrue default magic link email is fine for development
- Don't add tables for specific projects (invoices, recall_events, etc.) — those come in p1, p13, etc.

## Definition of Done
- [ ] All 4 migrations run without error
- [ ] GoTrue trigger auto-creates a clients row
- [ ] Magic link login works in browser
- [ ] (client)/dashboard accessible when logged in, redirects to login when not
- [ ] (admin)/clients redirects non-ADMIN_EMAIL users to /dashboard
- [ ] job_runner.py claims a queued row and marks it done
- [ ] Portal deployed to Vercel and accessible at a real URL
- [ ] Service role key is NEVER exposed to the browser or committed to git
