# t8-integration-contract-tests
### Catching Upstream API Drift Before It Breaks Production

---

## What problem does this solve?

Every project above (t3, t4, t6, t7) builds a working integration — but "works today" and "stays stable" are different problems. Third-party APIs change field names, deprecate endpoints, silently alter response shapes, or degrade without notice. If your only test is "run it against the live API and see if it works," you (a) can't run tests in CI without live credentials and real API calls on every push, and (b) only find out a vendor broke something when a client's data pipeline silently produces garbage in production.

This project wraps the API clients you already built (GeoTab, Motive, FMCSA, QuickBooks) with contract tests: recorded real responses replayed in CI, plus schema validation that fails loudly the moment a vendor's response shape changes from what your code expects.

---

## Why each tool exists

| Tool | Why |
|---|---|
| **`vcrpy` (VCR.py)** | Records real HTTP interactions once as "cassettes," replays them in every subsequent test run — no live API calls needed in CI, but tests exercise real recorded response shapes, not hand-typed fixtures |
| **Pydantic** | Define the expected response schema for each vendor endpoint explicitly — parsing raises immediately if a field is missing or the wrong type, instead of your code silently getting `None` three layers downstream |
| **`pytest`** | Test runner — one cassette-backed test per API call your integrations depend on |
| **GitHub Actions (or Railway's CI)** | Run the full contract-test suite on every push, entirely offline, in seconds |
| **A scheduled "cassette refresh" job** | Periodically re-record cassettes against the live sandbox (weekly, manual trigger) — this is what actually catches vendor drift, since replaying old cassettes only proves your *parsing* code, not that the vendor still matches it |

---

## What you'll understand when done

- The difference between a unit test (tests your logic in isolation) and a contract test (tests that your assumptions about an external system's shape still hold) — and why integrations specifically need the second kind
- Why hand-typed JSON fixtures drift from reality silently, while VCR cassettes recorded from real API calls don't — you're testing against what the vendor actually sent at some point, not what you assumed they'd send
- How Pydantic validation turns "silent wrong data three steps downstream" into "loud failure at the parsing boundary," which is the entire difference between a stable production integration and a flaky one
- Why cassettes need periodic re-recording against the live sandbox — a passing test suite full of stale cassettes gives false confidence
- How this fits the graduated risk model: use real sandbox calls during initial development (t3–t7), then freeze the expected shape as a contract test so CI never needs live credentials again

---

## Data source

No new data source — this project wraps the sandboxes you already have access to from t3 (GeoTab demo), t4 (QuickBooks sandbox), t6 (FMCSA webkey), and t7 (Motive/Samsara sandboxes). The point is testing methodology, not new data.

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Pick one existing client (e.g., t3's GeoTab `GetFeed` call) and write a Pydantic model for its expected response shape | ✋ Review the schema against real response data |
| 2 | Write a `pytest` test with `vcrpy` wrapping a real call — first run records the cassette, subsequent runs replay it | ✋ Confirm test passes offline (turn off wifi, rerun) |
| 3 | Repeat for QuickBooks (t4), FMCSA (t6), and one Motive/Samsara call (t7) — one cassette-backed contract test per critical endpoint | ✋ Full suite green, offline |
| 4 | Deliberately break a Pydantic model (rename a field) and confirm the test fails loudly instead of the code silently coercing `None` | ✋ Confirm the failure message is actually useful |
| 5 | Wire the suite into GitHub Actions (or your CI of choice) — runs on every push, no live credentials needed | ✋ Confirm a push triggers the suite and it's fast (<30s) |
| 6 | Build a separate, manually-triggered "cassette refresh" job that re-records against the live sandbox and diffs the new response against the old cassette | ✋ Run it once, review a real diff |
| 7 | Simulate real drift: manually edit a cassette to remove a field the vendor "deprecated," confirm your Pydantic model catches it on the next refresh | ✋ Confirm the failure surfaces clearly, not as a downstream data-quality bug |

---

## End state

A contract-test suite that runs in CI in seconds without live API calls, catches vendor schema drift the moment you refresh cassettes against the sandbox, and turns "the pipeline is producing weird numbers, better go debug it" into "CI told me GeoTab renamed a field before it ever reached a client's dashboard." This is what makes an integration *stable*, not just *working*.
