"""
Vision extraction layer.

Primary:  Gemini 2.5 Flash  (~$0.001 per invoice — cheap)
Fallback: Gemini 2.5 Pro    (~$0.01  per invoice — only fires for hard cases)

Sends ALL pages of one document group in a single API call so the model
sees the full context (e.g. a 3-page dealer invoice with parts on page 2
and totals on page 3).
"""

import os
import json
import base64
from pathlib import Path
from typing import Optional

from google import genai as _genai
from google.genai import types as _types

from normalizer import ExtractionResult

# ── Configure Gemini at import time ──────────────────────────────────────────
_client    = _genai.Client(api_key=os.environ["GEMINI_API_KEY"])
_MODEL_FLASH = "gemini-2.5-flash"
_MODEL_PRO   = "gemini-2.5-pro"

CONFIDENCE_THRESHOLD = 0.85   # below this → escalate to Pro

# ── Extraction prompt (shared by both models) ─────────────────────────────────
_PROMPT = """
You are a fleet management AI. Analyze the attached document image(s) and extract structured data.

Return ONLY a valid JSON object — no markdown, no explanation, no code fences.

JSON structure:
{
  "doc_type": "single_receipt" | "fleet_statement" | "maintenance" | "other" | "rejected",
  "rejected": false,
  "rejection_reason": null,
  "fuel_receipts": [],
  "invoices": []
}

REJECTION RULES — set rejected=true if the document is:
- Not a business document (personal photo, ID, unrelated image)
- Explicit/inappropriate content
- Completely unreadable
- A document unrelated to vehicle expenses

FUEL RECEIPT fields (one object per transaction):
{
  "vendor_name": "Petro-Canada",
  "transaction_date": "2024-01-15",
  "card_number": "4402",
  "fuel_type": "regular" | "premium" | "diesel" | "other",
  "litres": 87.42,
  "price_per_litre": 1.649,
  "amount": 144.16,
  "currency": "CAD",
  "odometer": 142880,
  "confidence": 0.95
}

MAINTENANCE INVOICE fields (one object per invoice):
{
  "vendor_name": "Valvoline",
  "invoice_number": "INV-12345",
  "invoice_date": "2024-01-15",
  "due_date": null,
  "subtotal": 290.00,
  "tax": 52.30,
  "total": 342.30,
  "currency": "CAD",
  "confidence": 0.92,
  "lines": [
    {
      "description": "Brake pad replacement front",
      "line_type": "parts" | "labour" | "tax" | "fee" | "other",
      "qty": 1,
      "unit_price": 120.00,
      "amount": 120.00
    }
  ]
}

Rules:
- Set confidence between 0 and 1 based on how clearly you can read the document
- For fleet statements with multiple transactions, produce one fuel_receipt object per transaction
- If a field is not visible or not applicable, use null
- Dates must be ISO format YYYY-MM-DD
- card_number: last 4 digits only, never full card number
- All amounts in the same currency as the document (default CAD)
"""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _mime(path: str) -> str:
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png",  ".webp": "image/webp",
        ".pdf": "application/pdf",
    }.get(Path(path).suffix.lower(), "image/jpeg")


def _b64(path: str) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode()


def _parse_json(raw: str) -> dict:
    """Strip accidental markdown fences before parsing."""
    text = raw.strip()
    if text.startswith("```"):
        parts = text.split("```")
        text = parts[1]
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text.strip())


def _min_confidence(result: ExtractionResult) -> float:
    scores = (
        [i.confidence for i in result.invoices] +
        [f.confidence for f in result.fuel_receipts]
    )
    return min(scores) if scores else 1.0


# ── Gemini extraction ─────────────────────────────────────────────────────────

def _extract_gemini(image_paths: list[str], model: str = _MODEL_FLASH) -> ExtractionResult:
    contents: list = [_types.Part.from_text(text=_PROMPT)]
    for path in image_paths:
        with open(path, "rb") as f:
            contents.append(_types.Part.from_bytes(data=f.read(), mime_type=_mime(path)))

    response = _client.models.generate_content(model=model, contents=contents)
    raw = response.text
    data = _parse_json(raw)
    result = ExtractionResult(**data)
    result.raw_model_output = raw
    return result


# ── Public API ────────────────────────────────────────────────────────────────

def extract(image_paths: list[str]) -> ExtractionResult:
    """
    Extract structured data from a document group (all pages together).

    Tries Gemini Flash first. Escalates to Claude only if the lowest
    confidence score across all extracted records falls below the threshold.

    Args:
        image_paths: ordered list of file paths — all pages of ONE invoice/receipt

    Returns:
        ExtractionResult with invoices and/or fuel_receipts populated
    """
    if not image_paths:
        raise ValueError("image_paths must not be empty")

    result = _extract_gemini(image_paths, model=_MODEL_FLASH)

    if result.rejected:
        print(f"[extractor] document rejected by Gemini Flash: {result.rejection_reason}")
        return result

    low = _min_confidence(result)
    if low < CONFIDENCE_THRESHOLD:
        print(f"[extractor] low confidence {low:.2f} — escalating to Gemini Pro")
        result = _extract_gemini(image_paths, model=_MODEL_PRO)

    print(f"[extractor] done — doc_type={result.doc_type} "
          f"invoices={len(result.invoices)} fuel={len(result.fuel_receipts)} "
          f"confidence={_min_confidence(result):.2f}")
    return result
