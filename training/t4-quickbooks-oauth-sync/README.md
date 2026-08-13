# t4-quickbooks-oauth-sync
### OAuth2 Authorization Code Flow + Token Refresh, Multi-Tenant

---

## What problem does this solve?

Every real integration you'll eventually build for fleet-platform clients — accounting sync, insurance broker portals, fuel card providers — uses OAuth2, not a static API key. GeoTab (t3) uses session-based auth, which is the easy case: log in once, get a session ID, done. OAuth2 is harder and it's what production SaaS APIs actually use: a client authorizes your app once through a consent screen, you get a short-lived access token + a long-lived refresh token, and you have to silently refresh that access token forever without the client re-authorizing — for 50 different clients, each with their own token pair, stored securely, refreshed independently, without ever mixing up whose token is whose.

This project builds that pattern end-to-end using QuickBooks Online, because it's 100% OAuth2 (no API key fallback exists), it's free to test against, and — practically — you will need exactly this integration later when fleet-platform clients want their fleet spend synced to their own QBO for tax purposes.

---

## Why each tool exists

| Tool | Why |
|---|---|
| **Intuit Developer Portal** | Free account, auto-provisions a sandbox QBO company with sample data, up to 5 sandbox companies per account — simulate multiple "clients" |
| **`intuit-oauth` (Python) or raw `requests`** | Handles the authorization code exchange; doing it once by hand with raw `requests` first is the point — don't skip straight to the SDK |
| **Supabase `oauth_tokens` table** | Store `access_token`, `refresh_token`, `expires_at`, `client_id` — same multi-tenant pattern as t3's `feed_cursors` |
| **`cryptography` (Fernet)** | Encrypt tokens at rest — a refresh token is a permanent credential to someone's accounting data, treat it like a password |
| **ngrok or Cloudflare Tunnel** | QuickBooks requires a real HTTPS redirect URI for the OAuth consent screen, even in sandbox — a local tunnel makes `localhost:3000/callback` reachable |

---

## What you'll understand when done

- The full OAuth2 authorization code flow, done manually before you let a library hide it: redirect → consent → code → token exchange
- Why access tokens are short-lived (1 hour for QBO) and refresh tokens are the thing you actually persist and protect
- How to refresh a token *before* it expires (not reactively on a 401) without racing yourself if two workers refresh simultaneously — advisory locking or a `refreshing` flag
- What happens when a client revokes access from their end (QBO refresh tokens expire after 100 days of inactivity) — your worker has to detect this and re-request consent, not crash silently
- Encrypting credentials at rest instead of storing plaintext tokens in Postgres

---

## Data source

**Intuit Developer Portal** — `developer.intuit.com`, free signup, immediate sandbox access:
- Auto-provisioned sandbox QBO company pre-loaded with sample invoices, customers, vendors, chart of accounts
- Create up to 5 sandbox companies → simulate 5 different "fleet-platform clients" each connecting their own QBO
- OAuth 2.0 only — Client ID + Client Secret from Keys & Credentials, redirect URI you control
- Builder Tier (free): 500,000 API calls/month, sandbox calls don't count against it at all

---

## Build order

| Step | What | Stop before next step |
|---|---|---|
| 1 | Register app on Intuit Developer Portal, get Client ID/Secret, create 2 sandbox companies | ✋ Confirm both sandboxes visible |
| 2 | Set up ngrok, point redirect URI at `https://<ngrok>.ngrok.io/callback` | ✋ Verify tunnel reachable |
| 3 | Build the raw authorization URL by hand, complete consent flow for sandbox company #1 | ✋ Inspect the returned `code` |
| 4 | Exchange `code` for `access_token` + `refresh_token` via raw `requests.post` | ✋ Print and inspect both tokens |
| 5 | Create `oauth_tokens` table in Supabase, store encrypted tokens keyed by `client_id` | ✋ Verify encrypted at rest |
| 6 | Write `qbo_client.py` — wraps a GET to `/v3/company/{realmId}/query` using the stored access token | ✋ Pull real sandbox invoices |
| 7 | Add auto-refresh: check `expires_at` before every call, refresh if within 5 min of expiry, update stored token | ✋ Force an expiry, verify silent refresh |
| 8 | Repeat consent flow for sandbox company #2 — verify both clients' tokens coexist without collision | ✋ Pull invoices for both independently |
| 9 | Simulate revocation (disconnect app from QBO sandbox UI) — verify your worker detects the failed refresh and flags the client as `needs_reauth` instead of crashing | ✋ Confirm graceful failure state |

---

## End state

A worker that holds OAuth2 connections open for multiple simulated clients simultaneously, refreshes tokens silently, and degrades gracefully (not silently, not with a crash) when a client revokes access. This is the exact shape of every future non-telematics integration on fleet-platform: insurance brokers, fuel cards, accounting.
