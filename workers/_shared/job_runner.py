"""
Universal job polling loop used by every worker in this repo.

HOW A WORKER USES THIS:

    from _shared.job_runner import run_loop

    def handle(client_id: str, payload: dict, conn) -> dict:
        # do the actual work (extract invoice, sync GeoTab, etc.)
        return {"rows_inserted": 5, "cost_usd": 0.012}

    if __name__ == "__main__":
        run_loop(job_type="invoice_extract", handler_fn=handle)

The loop:
  1. Claims one queued job atomically using FOR UPDATE SKIP LOCKED
     (safe for multiple concurrent workers on the same table)
  2. Calls handler_fn with (client_id, payload, conn)
  3. Marks the job done with result + timing + cost
  4. On exception: marks the job failed and logs the error
  5. Sleeps poll_interval seconds, then repeats
"""

import time
import traceback
import psycopg2
import psycopg2.extras
from _shared.db import get_conn, release_conn


def _claim_next_job(conn, job_type: str) -> tuple | None:
    """
    Atomically picks up exactly one queued job.

    FOR UPDATE SKIP LOCKED means two workers can poll at the same time
    without getting the same job — each one skips rows the other has locked.

    Returns (job_id, client_id, payload) or None if the queue is empty.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE job_runs
               SET status     = 'running',
                   updated_at = NOW()
             WHERE id = (
                 SELECT id
                   FROM job_runs
                  WHERE status = 'queued'
                    AND type   = %s
                  ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                  LIMIT 1
             )
             RETURNING id, client_id, payload
            """,
            (job_type,),
        )
        conn.commit()
        return cur.fetchone()  # None if queue was empty


def _mark_done(
    conn,
    job_id: str,
    result: dict,
    cost_usd: float = 0.0,
    duration_ms: int = 0,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE job_runs
               SET status      = 'done',
                   result      = %s,
                   cost_usd    = %s,
                   duration_ms = %s,
                   updated_at  = NOW()
             WHERE id = %s
            """,
            (psycopg2.extras.Json(result), cost_usd, duration_ms, job_id),
        )
        conn.commit()


def _mark_failed(conn, job_id: str, error: Exception) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE job_runs
               SET status     = 'failed',
                   error      = %s,
                   updated_at = NOW()
             WHERE id = %s
            """,
            (traceback.format_exc(), job_id),
        )
        conn.commit()


def run_loop(
    job_type: str,
    handler_fn,
    poll_interval: int = 5,
) -> None:
    """
    Blocking loop — runs forever until the process is killed.
    Deploy one Railway service per worker type.

    handler_fn signature:
        def handle(client_id: str, payload: dict, conn) -> dict:
            ...
            return {"key": "value"}   # stored in job_runs.result

    cost_usd in the returned dict is stored in job_runs.cost_usd
    if the handler includes it. Everything else goes into result JSONB.
    """
    print(f"[{job_type}] worker started — polling every {poll_interval}s")

    while True:
        conn = None
        try:
            conn = get_conn()
            row = _claim_next_job(conn, job_type)

            if row is None:
                time.sleep(poll_interval)
                continue

            job_id, client_id, payload = row
            print(f"[{job_type}] claimed {job_id} for client {client_id}")

            start = time.time()
            try:
                result: dict = handler_fn(str(client_id), payload or {}, conn)
                duration_ms = int((time.time() - start) * 1000)
                cost_usd = float(result.pop("cost_usd", 0.0))
                _mark_done(conn, job_id, result, cost_usd, duration_ms)
                print(f"[{job_type}] done {job_id} in {duration_ms}ms  cost=${cost_usd:.4f}")

            except Exception as exc:
                _mark_failed(conn, job_id, exc)
                print(f"[{job_type}] FAILED {job_id}: {exc}")

        except psycopg2.OperationalError as exc:
            # DB connection dropped (Supabase idle timeout, network blip, etc.)
            # Log and loop — get_conn() will open a fresh connection next iteration.
            print(f"[{job_type}] DB connection lost, reconnecting in {poll_interval}s: {exc}")

        finally:
            if conn is not None:
                release_conn(conn)

        time.sleep(poll_interval)
