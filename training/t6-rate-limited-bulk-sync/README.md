# t6-rate-limited-bulk-sync
### Backoff, Jitter, Circuit Breakers, and Dead-Letter Handling Against a Real Rate-Limited API

---

## What problem does this solve?

p13-recall-monitor and p2-vin-sweep both hit NHTSA's public APIs, but a daily cron for one client's 20 vehicles never exercises real rate-limit pressure. The failure mode that actually takes down production integrations isn't "the API is down" — it's "the API is fine but you're calling it too fast for 50 clients' worth of vehicles at once, and now you're getting 429s, or worse, silently truncated/wrong data because you didn't back off and the provider started shedding load."

This project deliberately builds against a real API with meaningful rate limits (FMCSA's QCMobile/SAFER carrier lookup, which requires a free webkey and does enforce limits) at a volume big enough to actually trigger 429s, so you build backoff, jitter, and circuit-breaking against real signals instead of imagined ones.

---

## Why each tool exists

| Tool | Why |
|---|---|
| **FMCSA QCMobile API** | Free webkey signup, real carrier/safety data, genuinely rate-limited — the point of this project |
| **NHTSA Recalls API** | Public, unauthenticated, used as the second data source to cross-reference — practice combining a rate-limited source with an unlimited one in the same pipeline |
| **`tenacity` (Python)** | Retry library with exponential backoff + jitter — implement backoff manually once by hand first, then compare to what `tenacity` gives you for free |
| **`pybreaker` or hand-rolled circuit breaker** | Trip after N consecutive failures, stop hammering a struggling upstream, half-open probe to recover |
| **Supabase `sync_failures` table** | Dead-letter queue — records that failed permanently get logged for manual review, not retried forever |

---

## What you'll understand when done

- The difference between a 429 (rate limited — back off and retry) and a 5xx (server struggling — back off *more* and maybe stop entirely) and a 4xx like 404 (permanent — don't retry, dead-letter it)
- Why naive exponential backoff without jitter causes synchronized retry storms when you have multiple workers — and how adding random jitter fixes it
- How a circuit breaker protects the *upstream* API as much as it protects you — tripping open after repeated failures instead of continuing to hammer a struggling service
- How to respect `Retry-After` headers when a provider sends them, instead of guessing your own backoff schedule
- Bulk-sync design: processing 500+ carrier lookups without either (a) blowing through the rate limit in the first 10 seconds or (b) processing them so conservatively serially that a full sync takes hours

---

## Data source

**FMCSA QCMobile API** — `mobile.fmcsa.dot.gov`, free webkey via self-service signup, no cost:
- Carrier safety snapshot lookups by DOT number — real rate limits you'll actually hit at volume
- Good synthetic load: generate a list of 500 random valid DOT numbers (public FMCSA data dumps exist for this) and bulk-sync them

**NHTSA Recalls API** — public, no auth, already used in p13 — reused here as the "always-available" counterpart data source to combine with the rate-limited FMCSA calls in the same pipeline run.

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Get an FMCSA webkey, make one manual carrier lookup, inspect the response shape | ✋ Confirm real data returned |
| 2 | Write a naive bulk loop over 500 DOT numbers with no backoff — watch it get rate-limited | ✋ Observe the 429s happening |
| 3 | Add exponential backoff by hand (no library): retry with doubling delay on 429 | ✋ Confirm sync completes, note how long it takes |
| 4 | Add jitter to the backoff — randomize the delay within a range instead of a fixed schedule | ✋ Compare retry timing patterns before/after |
| 5 | Respect `Retry-After` header when present instead of your own guess | ✋ Confirm you honor the provider's stated wait time |
| 6 | Add a circuit breaker: after 5 consecutive failures, stop calling for 60 seconds, then half-open (one probe request) before resuming | ✋ Force 5 failures, verify the breaker trips |
| 7 | Add concurrency control: bounded worker pool (e.g. 5 concurrent requests) instead of fully serial or fully parallel | ✋ Time the sync at different concurrency levels |
| 8 | Add the dead-letter table: after 3 failed attempts on a specific record, log it and move on instead of blocking the whole batch | ✋ Force one permanent failure, confirm the rest of the batch still completes |
| 9 | Cross-reference: join the FMCSA carrier data against NHTSA recall data for the same set of vehicles in one combined report | ✋ Review combined output |

---

## End state

A bulk-sync worker that can process hundreds of records against a genuinely rate-limited upstream without either melting down or crawling, survives partial failures without losing the whole batch, and behaves correctly whether the upstream is happy, degraded, or actively rejecting requests. This is the resilience layer every high-volume integration in fleet-platform eventually needs once you're past 10 clients.
