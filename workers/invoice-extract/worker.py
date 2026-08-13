"""
Invoice extract worker — entry point.

Polls job_runs for queued 'invoice_extract' jobs and runs the full pipeline:

  preprocess → classify → extract → ATA map → insert

Run locally:   python worker.py
Run on Railway: this file is the process entrypoint (Procfile or railway.toml)
"""

import sys
import json
import tempfile
from pathlib import Path

# Make _shared importable from the parent directory
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Load .env for local runs (no-op in Railway where vars are injected)
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / "_shared" / ".env")

import psycopg2.extras
from _shared.db import get_conn, release_conn
from _shared.job_runner import run_loop
from _shared.supabase_client import get_client

import preprocessor
import classifier
import extractor
import normalizer
from classifier import Route
from normalizer import ExtractionResult


# ── Confidence threshold — below this, send to pending_approvals ──────────────

CONFIDENCE_THRESHOLD = 0.85


# ── DB helpers ────────────────────────────────────────────────────────────────

def _client_is_test(conn, client_id: str) -> bool:
    """Read client_type from clients table. Defaults to True (safe)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT client_type FROM public.clients WHERE id = %s", (client_id,)
        )
        row = cur.fetchone()
        return (row[0] != "real") if row else True


def _flag_for_review(conn, client_id: str, review_type: str, payload: dict) -> None:
    """
    Write a row to pending_approvals.

    review_type is one of:
      'bad_document'   — rejected at classification or extraction
      'low_confidence' — extracted but model wasn't confident enough
      'anomaly'        — extracted cleanly but data looks wrong (future: anomaly.py)
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.pending_approvals (client_id, type, payload)
            VALUES (%s, %s, %s)
            """,
            (client_id, review_type, psycopg2.extras.Json(payload)),
        )
        conn.commit()


def _insert_invoice(
    conn, client_id: str, raw_document_id: str | None,
    doc_type: str, inv: normalizer.ExtractedInvoice, is_test: bool
) -> str:
    """Insert one invoice + its line items. Returns the new invoice UUID."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.invoices
              (client_id, raw_document_id, doc_type,
               invoice_number, invoice_date,
               subtotal, tax, total, currency,
               confidence, is_test)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                client_id, raw_document_id, doc_type,
                inv.invoice_number, inv.invoice_date,
                inv.subtotal, inv.tax, inv.total, inv.currency,
                inv.confidence, is_test,
            ),
        )
        invoice_id = str(cur.fetchone()[0])

        for line in inv.lines:
            cur.execute(
                """
                INSERT INTO public.invoice_lines
                  (invoice_id, client_id,
                   description, line_type, qty, unit_price, amount,
                   ata_number, is_test)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    invoice_id, client_id,
                    line.description, line.line_type.value,
                    line.qty, line.unit_price, line.amount,
                    line.ata_number, is_test,
                ),
            )

        conn.commit()
        return invoice_id


def _insert_fuel_receipt(
    conn, client_id: str, raw_document_id: str | None,
    fr: normalizer.ExtractedFuelReceipt, is_test: bool
) -> str:
    """Insert one fuel receipt. Returns the new UUID."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.fuel_receipts
              (client_id, raw_document_id,
               transaction_date, card_number, fuel_type,
               litres, price_per_litre, amount, currency,
               odometer, data_quality, confidence, is_test)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                client_id, raw_document_id,
                fr.transaction_date, fr.card_number, fr.fuel_type.value,
                fr.litres, fr.price_per_litre, fr.amount, fr.currency,
                fr.odometer, fr.data_quality.value, fr.confidence, is_test,
            ),
        )
        receipt_id = str(cur.fetchone()[0])
        conn.commit()
        return receipt_id


# ── Main handler — called once per job by run_loop() ─────────────────────────

def handle(client_id: str, payload: dict, conn) -> dict:
    """
    Full pipeline for one job.

    Expected payload keys:
      storage_path     path inside the Supabase 'documents' bucket
      raw_document_id  UUID of the raw_documents row (optional)

    Falls back to file_path for jobs queued the old way (local path).

    Returns a dict stored in job_runs.result.
    """
    storage_path    = payload.get("storage_path")
    raw_document_id = payload.get("raw_document_id")
    is_test         = _client_is_test(conn, client_id)

    # ── 1. Preprocess ─────────────────────────────────────────────────────────
    with tempfile.TemporaryDirectory() as tmp_dir:

        # Download from Supabase Storage when the portal submitted the job.
        # Falls back to a direct local path for jobs queued the old (test) way.
        if storage_path:
            file_bytes = get_client().storage.from_("documents").download(storage_path)
            local_name = Path(storage_path).name
            local_path = str(Path(tmp_dir) / local_name)
            Path(local_path).write_bytes(file_bytes)
            file_path = local_path
        else:
            file_path = payload.get("file_path", "")

        standard_path = preprocessor.preprocess(file_path, tmp_dir)

        # ── 2. Classify ───────────────────────────────────────────────────────
        # Determine document type and which route to take.
        # Rejected documents stop here — no extraction cost wasted.

        cls = classifier.classify(standard_path)

        if cls.route == Route.reject:
            _flag_for_review(conn, client_id, "bad_document", {
                "file_path":       file_path,
                "raw_document_id": raw_document_id,
                "reason":          cls.rejection_reason,
            })
            return {"status": "rejected", "reason": cls.rejection_reason, "cost_usd": 0.0}

        # ── 3a. CSV path ──────────────────────────────────────────────────────
        # csv_parser.py not built yet — queued for next sprint.

        if cls.route == Route.csv:
            print(f"[worker] CSV route not yet implemented — skipping {file_path}")
            return {"status": "csv_pending", "cost_usd": 0.0}

        # ── 3b. Vision path ───────────────────────────────────────────────────
        # Send to Gemini Flash (with Claude fallback if confidence is low).
        # All pages of one document go in as a single list.

        result: ExtractionResult = extractor.extract([standard_path])

        # If the extractor itself decided to reject (e.g. content was identified
        # as inappropriate by the vision model, not just the classifier)
        if result.rejected:
            _flag_for_review(conn, client_id, "bad_document", {
                "file_path":       file_path,
                "raw_document_id": raw_document_id,
                "reason":          result.rejection_reason,
            })
            return {"status": "rejected", "reason": result.rejection_reason, "cost_usd": 0.0001}

        # ── 4. ATA mapping ────────────────────────────────────────────────────
        # Fill in ata_number on every invoice line based on description keywords.

        result = normalizer.apply_ata_mapping(result)

        # ── 5. Insert or flag ─────────────────────────────────────────────────
        # Low confidence → pending_approvals for human review.
        # High confidence → straight into invoices / fuel_receipts.

        invoices_inserted      = 0
        fuel_receipts_inserted = 0
        flagged                = 0

        for inv in result.invoices:
            if inv.confidence < CONFIDENCE_THRESHOLD:
                _flag_for_review(conn, client_id, "low_confidence", {
                    "raw_document_id": raw_document_id,
                    "type":            "invoice",
                    "extracted":       inv.model_dump(),
                })
                flagged += 1
            else:
                _insert_invoice(
                    conn, client_id, raw_document_id,
                    cls.doc_type.value, inv, is_test
                )
                invoices_inserted += 1

        for fr in result.fuel_receipts:
            if fr.confidence < CONFIDENCE_THRESHOLD:
                _flag_for_review(conn, client_id, "low_confidence", {
                    "raw_document_id": raw_document_id,
                    "type":            "fuel_receipt",
                    "extracted":       fr.model_dump(),
                })
                flagged += 1
            else:
                _insert_fuel_receipt(
                    conn, client_id, raw_document_id, fr, is_test
                )
                fuel_receipts_inserted += 1

    return {
        "status":                 "done",
        "invoices_inserted":      invoices_inserted,
        "fuel_receipts_inserted": fuel_receipts_inserted,
        "flagged_for_review":     flagged,
        "cost_usd":               0.0003,  # approximate; update when token tracking added
    }


# ── Entrypoint ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    run_loop(job_type="invoice_extract", handler_fn=handle, poll_interval=5)
