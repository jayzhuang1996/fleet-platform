"""
Supabase Python client — uses the SERVICE KEY, which bypasses Row Level Security.

This is the right credential for workers. Workers need to read and write
records across ALL clients, not just one — so the RLS restriction
(client_id = auth.uid()) would block every query if we used the anon key.

The service key is a server-side secret. It must:
  - NEVER be committed to git
  - NEVER be sent to the browser
  - NEVER be logged

Set it as an environment variable on Railway, not in code.
"""

import os
from supabase import create_client, Client

_client: Client | None = None


def get_client() -> Client:
    """
    Returns a lazily initialised Supabase client with the service key.
    Safe to call from any worker thread — the client is thread-safe once built.
    """
    global _client
    if _client is None:
        url = os.environ["SUPABASE_URL"]
        service_key = os.environ["SUPABASE_SERVICE_KEY"]
        _client = create_client(url, service_key)
    return _client
