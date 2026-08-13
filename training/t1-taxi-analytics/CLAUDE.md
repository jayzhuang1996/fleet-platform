# CLAUDE.md — T1 Taxi Analytics

## Your Role
You are helping build a training project. The goal is learning dbt + Supabase + Vercel,
not shipping a product. Prioritize clarity and understanding over cleverness.

## What to Build (in order)
1. `load_data.py` — downloads Jan 2024 yellow + green taxi parquet, loads into Supabase `prod` schema
2. `profiles.yml` — dbt postgres profile pointing to Supabase port 5432
3. Verify the existing dbt project runs: `dbt deps && dbt seed && dbt run && dbt test`
4. `portal/` — minimal Next.js app with one page reading `analytics.fct_monthly_zone_revenue`
5. Deploy portal to Vercel

## Environment Variables Needed
```
SUPABASE_URL=
SUPABASE_DB_PASSWORD=       # for dbt profiles.yml
DATABASE_URL=               # postgresql://postgres:[pw]@db.[ref].supabase.co:5432/postgres
NEXT_PUBLIC_SUPABASE_URL=   # for portal
NEXT_PUBLIC_SUPABASE_ANON_KEY=
```

## Key Decisions Already Made
- Use `prod` schema for raw data (matches sources.yml `schema: prod` for non-BigQuery targets)
- Use `analytics` schema for dbt output
- Port 5432 for dbt (direct, not pooled — needs DDL permissions)
- No auth on the portal (public training data)
- Recharts for the chart (already in the fleet portal's stack)

## Data Loading Script Pattern
```python
import pandas as pd
from sqlalchemy import create_engine, text

engine = create_engine(DATABASE_URL)
with engine.connect() as conn:
    conn.execute(text("CREATE SCHEMA IF NOT EXISTS prod"))
    conn.commit()

df = pd.read_parquet("https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet")
df.to_sql("yellow_tripdata", engine, schema="prod", if_exists="replace",
          index=False, chunksize=5000, method="multi")
```

## dbt profiles.yml Location
Place at `~/.dbt/profiles.yml` OR at `t1-taxi-analytics/profiles.yml` and run
`dbt run --profiles-dir .` from the taxi_rides_ny directory.

## Portal Pattern (keep it minimal)
```typescript
// app/page.tsx
const { data } = await supabase
  .schema('analytics')
  .from('fct_monthly_zone_revenue')
  .select('revenue_month, pickup_zone, total_amount, trip_count')
  .order('revenue_month', { ascending: false })
  .limit(50)
```

## What NOT to Build
- No auth (not needed for training data)
- No complex UI (one chart is enough)
- No custom dbt models (use the existing zoomcamp models as-is)
- No RLS policies (training project, not multi-tenant)

## Definition of Done
- [ ] `dbt run` completes with 0 errors
- [ ] `dbt test` passes
- [ ] `analytics.fct_trips` has rows in Supabase Studio
- [ ] Portal deployed to Vercel shows the chart with real data
- [ ] You can explain what each dbt materialization type does
