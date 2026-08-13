# t2-fuel-pipeline
### Fuel Card Ingestion, Cross-Reference, and Anomaly Detection

---

## What problem does this solve?

A fleet company uses a fuel card for every truck. At the end of the month, nobody actually knows whether those transactions are legitimate. Cards get shared. Drivers fill personal vehicles. Tanks get "overfilled" on paper. A 20-truck trades company spending $8,000/month on fuel loses $160–240/month to misuse on average — and nobody catches it because the fuel card report is a spreadsheet nobody reads.

This project builds the pipeline that catches it automatically:

1. Ingest fuel card transaction reports (CSV via email)
2. Load them into a structured database alongside GPS data
3. Cross-reference every fill transaction against where the truck actually was
4. Flag anomalies: wrong location, tank overfill, non-fuel spend, card shared between vehicles

The same pipeline runs for 50 clients — one worker, one schema, `client_id` on every row.

---

## Why each tool exists

| Tool | Why |
|---|---|
| **Python / pandas** | Parse CSV files with inconsistent column names, handle date formats, validate data before loading |
| **psycopg2 + COPY** | Bulk-load transaction rows fast (same pattern as t1) |
| **Supabase / Postgres** | Store fuel transactions alongside vehicle records for SQL cross-reference |
| **dbt** | Build the anomaly detection logic as testable SQL models — staging cleans, intermediate joins, mart flags |
| **python-dotenv** | Keep credentials out of code |

---

## What you'll understand when done

- How email-based data ingestion works (the "email → parse → load" pattern used for Petro-Canada and shop invoices)
- How to build a multi-tenant ingestion pipeline that handles multiple clients from one process
- How to cross-reference two data sources (fuel card + GPS) in SQL to detect anomalies
- How dbt tests catch data quality issues before they reach the portal
- Why `source_system` and `client_id` columns matter for a multi-source warehouse

---

## Data sources (no account needed)

**Fuel card side:** WEX publishes sample CSV import files with real column structures. We also generate synthetic Petro-Canada-format CSVs using Python's `Faker` library — same fields, fake data, tests the full pipeline.

**GPS side:** The GeoTab public demo API (`demo.geotab.com`) has real-looking vehicle location data accessible without an account. We pull a week of GPS logs and use them as the "ground truth" for location cross-reference.

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Understand the fuel card CSV schema — what columns exist, what they mean | ✋ Review with Jay |
| 2 | Write `generate_test_data.py` — creates synthetic fuel transactions for 3 test vehicles | ✋ Review output |
| 3 | Create Supabase schema: `fuel_transactions`, `vehicles` tables with `client_id` | ✋ Verify in Supabase |
| 4 | Write `ingest_fuel_csv.py` — parses CSV, maps card # → vehicle, loads via COPY | ✋ Verify rows loaded |
| 5 | Pull GPS sample data from GeoTab demo API into `gps_logs` table | ✋ Verify rows loaded |
| 6 | Write dbt staging models: `stg_fuel_transactions`, `stg_gps_logs` | ✋ Run + verify |
| 7 | Write dbt intermediate model: `int_fuel_with_location` — joins fill event to nearest GPS ping | ✋ Run + verify |
| 8 | Write dbt mart: `fct_fuel_anomalies` — flags wrong location, overfill, frequency anomalies | ✋ Review flagged rows |
| 9 | Add dbt schema tests: not_null, unique, distance threshold assertions | ✋ All tests pass |

---

## End state

A working pipeline that ingests a fuel card CSV, cross-references it against GPS data, and outputs a table of flagged anomalies. This is exactly what runs in production for fleet clients — same code, real data.
