# GTM — Enrichment MVP + HubSpot Sync + Control Tower
### Part A infrastructure (internal only — never sold, never shown to clients)

---

## One-Line Purpose

Build a cheap, self-owned enrichment pipeline (no Clay), sync the result into HubSpot, mirror HubSpot into Supabase, and surface it all in one admin portal screen that answers "what should I do today" with a one-click execute button.

---

## Why We're Building This — and why this replaced the Clay plan

`GTM_Service_Menu.md` already names this infrastructure — this worker is what makes **A1 (Universe List / p4-prospector)** and **A2 (Trigger Detection)** actually show up somewhere Jay looks every morning, instead of living only in a spreadsheet or a cron job's logs.

The original version of this spec routed research/enrichment through Clay. Reality check on that: Clay's advertised $185/mo Launch tier excludes per-provider **data credits**, which realistically run $1,600–$3,200/mo on top of the base fee at meaningful lead volume — not viable for an MVP. A second version priced out PhantomBuster + Hunter.io (~$90/mo minimum) — cheaper, but still a subscription-per-tool model, and PhantomBuster's specific value (authenticated-session scraping to beat LinkedIn/Instagram's defenses) solves a problem this project mostly doesn't have: **`Deal Sourcing.md`'s actual Layer 1 sources — registrant rosters, business registries, Google Business Profiles, company websites, MLS/rental listings — are all public web, no login required.**

**This version builds the enrichment layer directly on developer-first, pay-per-use APIs, reusing infrastructure already in this repo:**
- **Tavily** (search + content discovery, built for AI agents) finds the relevant URLs for a company — its Google Business Profile, website, a job-posting page — 1,000 free credits/mo, then $0.008/credit pay-as-you-go
- **Firecrawl** (URL → clean markdown) fetches full page content from those URLs — 1,000 free credits/mo, then $16/mo for 5,000 credits
- `_shared/claude_client.py` (already built) does the "research takeaways + scoring" step on that content — same LLM-extraction pattern as `workers/invoice-extract/classifier.py`, pointed at scraped text instead of a PDF
- Email finding: Claude first checks for an email already visible on a Firecrawl'd contact/about page (common for small trades companies); only falls back to Hunter.io's **pay-as-you-go** lookups (not its $34/mo plan) for the remainder
- PhantomBuster is **cut from MVP scope entirely** — revisit only if a specific signal genuinely requires authenticated LinkedIn/Instagram content later
- HubSpot, Supabase, dbt, and the admin portal stay exactly as originally scoped — none of that ever depended on the enrichment tool choice

**Total MVP cost: likely $0–35/mo** at this volume (both Tavily and Firecrawl's free tiers cover roughly 1,000 companies' worth of lookups each), vs. PhantomBuster+Hunter's $90/mo floor or Clay's $1,800+/mo. This is glue code you write yourself — three chained API calls in a Python worker — not a SaaS platform with its own UI to configure.

---

## End Outcome (when complete)

- A small enrichment worker: pulls a raw lead list (Apollo CSV export, manually for now), calls Tavily to find each company's relevant URLs, Firecrawl to pull clean content from them, Claude for research takeaways + fleet-ICP scoring + email extraction, writes the enriched+scored rows to HubSpot via its API (create/update contact + company + custom properties)
- HubSpot Private App token pulls all contacts/companies/deals nightly (full resync) and a webhook subscription pushes real-time changes as they happen
- `public.gtm_contacts`, `gtm_companies`, `gtm_deals`, `gtm_activities` tables in Supabase, normalized, `source_system='hubspot'` — **Supabase is a read mirror of HubSpot, not the system of record**; writes always go to HubSpot first, Supabase catches up on next sync
- dbt mart `analytics.gtm_priority_queue` — one row per company, ranked by intent
- Admin portal page `/admin/gtm` — company name, fleet estimate, pain signal, last contact, intent score, recommended action, one-click execute button
- Clicking `[Generate email]` enqueues an LLM drafting job; `[Disqualify]` writes back to HubSpot via the API so the CRM stays the source of truth

---

## Why each tool exists

| Tool | Why |
|---|---|
| **Tavily** | Search/discovery API purpose-built for AI agents — finds the URLs worth looking at per company (Google Business Profile, website, job postings) before you fetch anything |
| **Firecrawl** | Given a URL, returns clean markdown/structured content — turns a messy real webpage into text Claude can actually reason over |
| **Hunter.io** (pay-as-you-go, not the monthly plan) | Fallback email lookup only for companies where Claude can't find a visible email on the Firecrawl'd page itself |
| **PhantomBuster** *(cut from MVP — not in the build order below)* | Would only matter for authenticated LinkedIn/Instagram scraping, which none of `Deal Sourcing.md`'s actual Layer 1 sources require. Revisit only if a specific future signal needs it. |
| **Claude API** (`_shared/claude_client.py`, already built) | The "does this company mention a fleet manager," "write key takeaways," and "score against the fleet ICP rubric" steps — same extraction pattern already proven in `invoice-extract` |
| **HubSpot Private App token** (not full OAuth2) | This is *your own* HubSpot account, single-tenant — no client ever authorizes this connection, so no consent screen needed. Static, scoped bearer token from Settings → Integrations → Private Apps. |
| **HubSpot webhooks (CRM object subscriptions)** | Push notification the moment a deal stage changes, a contact replies, or a property updates. Reuse t5's signature-verification + idempotency pattern exactly — HubSpot signs payloads and guarantees at-least-once delivery, same as Stripe. |
| **HubSpot REST API (nightly full resync)** | Correctness backstop in case a webhook is missed (deploy restart, brief outage) |
| **Supabase / dbt** | Same warehouse, same staging → marts convention as every other worker in this repo |
| **`job_runs`** | The existing message bus — GTM actions are just a new `type` value, not a new execution mechanism |

---

## A note on Vapi — deliberately kept out of this project

Voice calling (AI-placed calls, transcription) is **not** part of this worker. It already exists as its own numbered project (`p6-voice-agent`) and is also used inside `p11-insurance`'s broker-calling flow — treat any future "AI calls this GTM lead" capability as an extension of `p6-voice-agent`, not something built here.

**What can be shared, if/when that connects to this pipeline later:**
- The webhook signature-verification + idempotency pattern (t5) — Vapi's webhook and HubSpot's webhook are the same shape, same fix
- `job_runs` as the trigger mechanism — a future `[Call]` button here would enqueue a job the same way `p11`'s broker call does
- The `_shared/claude_client.py` wrapper — if a call gets transcribed, summarizing it is the same LLM-extraction pattern used everywhere else

Don't build any of this now. Keep it as a clean seam to connect later, not a dependency today.

---

## Data source — how to actually get this running

1. **HubSpot account:** free tier is enough to start (contacts/companies/deals objects, Private Apps, and webhooks are all available on Free/Starter).
2. **Private App token:** HubSpot → Settings → Integrations → Private Apps → Create App → grant scopes (`crm.objects.contacts.read/write`, `crm.objects.companies.read/write`, `crm.objects.deals.read/write`).
3. **Webhook subscription:** HubSpot → your Private App → Webhooks tab → subscribe to `contact.propertyChange`, `deal.propertyChange`, `deal.creation` → point at your worker's `/webhooks/hubspot` endpoint.
4. **Universe list (discovery):** Apify's Google Maps Scraper actor (~$1.50–2.50/1,000 results, no monthly minimum) pulls the raw GTA universe list — name, address, phone, category, rating, review count, website — for "HVAC/plumbing/pest control/couriers in GTA." At 300–500 companies this costs under $1. Avoid SerpApi specifically (active Google DMCA lawsuit as of Dec 2025, hearing May 2026 — not a stable base to build on right now). Apollo CSV export remains a fine manual alternative/supplement.
5. **Enrichment inputs:** sign up for Tavily and Firecrawl (both instant, free tier, no card required) and get API keys — `TAVILY_API_KEY`, `FIRECRAWL_API_KEY`, `APIFY_API_TOKEN`.
6. **Seed data:** import 10–20 fake GTA fleet companies into HubSpot manually first (matches A1's "Universe List" fields) to have something real to sync and test the priority-queue scoring against before pointing this at real prospects.

---

## Database

```sql
CREATE TABLE public.gtm_companies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hubspot_id TEXT UNIQUE NOT NULL,
    company_name TEXT,
    fleet_estimate INT,              -- from your own enrichment worker
    industry TEXT,
    source_system TEXT DEFAULT 'hubspot',
    synced_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE public.gtm_deals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hubspot_id TEXT UNIQUE NOT NULL,
    company_id UUID REFERENCES public.gtm_companies(id),
    stage TEXT,                      -- 'Pilot', 'Discovery', 'Closed Won', ...
    amount NUMERIC,
    last_activity_at TIMESTAMPTZ,
    synced_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE public.gtm_activities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hubspot_id TEXT UNIQUE NOT NULL,
    company_id UUID REFERENCES public.gtm_companies(id),
    activity_type TEXT,               -- 'call', 'email', 'meeting', 'note'
    occurred_at TIMESTAMPTZ,
    summary TEXT
);

-- webhook event dedup — same idempotency pattern as t5
CREATE TABLE public.gtm_webhook_events (
    event_id TEXT PRIMARY KEY,
    received_at TIMESTAMPTZ DEFAULT NOW()
);
```

No `client_id` on any of this — it's explicitly not tenant data, which is exactly why it lives under `/(admin)/`, not `/(client)/`.

---

## dbt mart

```sql
-- analytics/gtm_priority_queue.sql
SELECT
    c.company_name,
    c.fleet_estimate,
    d.stage,
    d.amount,
    d.last_activity_at,
    CASE
        WHEN d.last_activity_at < NOW() - INTERVAL '7 days' THEN 'CALL'
        WHEN d.stage = 'Pilot' THEN 'FOLLOW UP'
        ELSE 'RESEARCH'
    END AS recommended_action
FROM public.gtm_companies c
LEFT JOIN public.gtm_deals d ON d.company_id = c.id
ORDER BY d.last_activity_at ASC NULLS FIRST
```

Start with a simple, explainable rule-based recommendation — same "rules before ML" discipline `Deal Sourcing.md` already argues for. Don't reach for a trained model until there's real outcome history to train on.

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Manually test Tavily search + Firecrawl extract against 5 real companies (a script, or even just their API playgrounds) — confirm the URLs/content you get back are actually useful before writing the pipeline | ✋ Review a sample of what comes back |
| 2 | Write the enrichment worker: Apollo CSV in → Tavily (find URLs) → Firecrawl (fetch content) → Claude API (takeaways + fleet-ICP scoring + email extraction) → Hunter.io pay-as-you-go fallback only if no email found → structured rows out | ✋ Review 10 enriched rows by hand |
| 3 | Create HubSpot Private App, get token, test one manual `GET /crm/v3/objects/companies` call | ✋ Confirm real data comes back |
| 4 | Extend the enrichment worker to push scored rows into HubSpot (create/update contact + company + custom properties) | ✋ Confirm rows appear correctly in HubSpot's UI |
| 5 | Create the four Supabase tables via a new migration | ✋ Verify schema |
| 6 | Write the nightly full-resync worker (Railway cron, same pattern as `p13-recall-monitor`) | ✋ Confirm a manual run populates all four tables |
| 7 | Register the webhook subscription, build `/webhooks/hubspot` with signature verification + `gtm_webhook_events` idempotency check (reuse t5 exactly) | ✋ Trigger a real change in HubSpot's UI, confirm it lands within seconds |
| 8 | Write the `gtm_priority_queue` dbt mart | ✋ Confirm recommended actions look sane against your seed data |
| 9 | Build `/admin/gtm` portal page — table view, one row per company, action buttons | ✋ Confirm it renders |
| 10 | Wire `[Generate email]` to enqueue an LLM drafting job; `[Disqualify]` to `PATCH` the HubSpot deal via API | ✋ Click each button once, confirm the round trip works |

---

## What NOT to build yet

- No Clay, no PhantomBuster, no $90+/mo enrichment platform — the point of this version is proving the MVP works on pay-per-use developer APIs first
- No authenticated social/LinkedIn scraping — not needed for `Deal Sourcing.md`'s actual Layer 1 sources, which are all public web
- No ML scoring — rule-based recommended actions are enough until there's real conversion history
- No auto-send outreach — every action button stages a job for Jay to review/approve, same HITL discipline as `p11`'s broker calls
- No Vapi/calling integration — that's `p6-voice-agent`'s territory, connect later via the shared seams noted above, not now
- No client-facing version of this — that's a separate future project (Part B), reusing this same shape against a client's own HubSpot/CRM later

---

## Definition of Done

- [ ] Enrichment worker turns a raw Apollo CSV into scored, structured rows without Clay
- [ ] Scored rows land correctly in HubSpot (contact + company + custom properties)
- [ ] Private App token pulls real HubSpot data into all four Supabase tables
- [ ] Webhook updates land within seconds of a change in HubSpot's UI, with no duplicates on resend
- [ ] `gtm_priority_queue` mart returns a ranked, explainable list
- [ ] `/admin/gtm` shows the control-tower view from the original scenario
- [ ] Action buttons round-trip through `job_runs` / HubSpot API correctly
- [ ] No `client_id` anywhere in this feature, and no Vapi/calling code — both confirmed out of scope for this project
