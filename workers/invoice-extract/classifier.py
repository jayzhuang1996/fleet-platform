"""
Document classification — runs BEFORE extraction.

Two paths, no model needed for one of them:

  CSV / Excel  → detect by file extension alone, route to csv_parser.py
  Image / PDF  → quick Gemini Flash call on the first page only, route to extractor.py
                 or reject immediately (inappropriate / unrelated / unreadable)

Why classify before extracting?
  Extraction is expensive (reads every page, returns detailed JSON).
  Classification is cheap (one small image, one yes/no question).
  Rejecting a photo of someone's dog costs ~$0.0001.
  Extracting it costs ~$0.01 and produces garbage.
"""

import os
import json
import base64
from pathlib import Path
from enum import Enum
from dataclasses import dataclass
from typing import Optional

from google import genai as _genai
from google.genai import types as _types
from normalizer import DocType

_client = _genai.Client(api_key=os.environ["GEMINI_API_KEY"])
_MODEL  = "gemini-2.5-flash"


# ── Route tells the worker which handler to call next ────────────────────────

class Route(str, Enum):
    vision = "vision"   # → extractor.py (images and PDFs)
    csv    = "csv"      # → csv_parser.py (CSV and Excel)
    reject = "reject"   # → pending_approvals, stop here


@dataclass
class ClassificationResult:
    doc_type:         DocType
    route:            Route
    rejection_reason: Optional[str] = None


# ── File type sets ────────────────────────────────────────────────────────────

_CSV_EXTENSIONS   = {".csv", ".xlsx", ".xls"}
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}


# ── Classification prompt — intentionally short and cheap ─────────────────────
#
# We are NOT extracting anything here. One question: is this a vehicle expense
# document, and if so, what kind? First page only.

_PROMPT = """
Look at this document image. Determine what type of business document it is.

Return ONLY a JSON object — no markdown, no explanation:
{
  "doc_type": "single_receipt" | "fleet_statement" | "maintenance" | "other" | "rejected",
  "rejected": false,
  "rejection_reason": null
}

REJECT (rejected=true) when the document is:
- Not a business document: personal photo, selfie, ID card, pet, landscape
- Inappropriate or explicit content
- Completely unreadable or blank image
- A non-vehicle expense: grocery receipt, restaurant bill, medical invoice

ACCEPT with the correct doc_type:
- single_receipt   → one fuel fill-up at a gas station or fuel stop
- fleet_statement  → fuel card statement listing multiple transactions
- maintenance      → vehicle repair or service invoice (mechanic, dealer, tire shop, oil change)
- other            → vehicle-related but none of the above: toll, parking, registration fee,
                     accident repair estimate, roadside assistance

Return ONLY the JSON.
"""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _mime(path: str) -> str:
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png",  ".webp": "image/webp",
        ".pdf": "application/pdf",
    }.get(Path(path).suffix.lower(), "image/jpeg")


def _parse(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text.strip())


# ── Core classification logic ─────────────────────────────────────────────────

def _classify_image(path: str) -> ClassificationResult:
    """
    Send the first page of a document to Gemini Flash for classification.
    Uses only the first page — classification doesn't need the full document.
    """
    with open(path, "rb") as f:
        image_bytes = f.read()

    response = _client.models.generate_content(
        model=_MODEL,
        contents=[
            _types.Part.from_text(text=_PROMPT),
            _types.Part.from_bytes(data=image_bytes, mime_type=_mime(path)),
        ],
    )

    result = _parse(response.text)

    if result.get("rejected"):
        return ClassificationResult(
            doc_type=DocType.rejected,
            route=Route.reject,
            rejection_reason=result.get("rejection_reason") or "rejected by classifier",
        )

    try:
        doc_type = DocType(result["doc_type"])
    except (KeyError, ValueError):
        doc_type = DocType.other

    return ClassificationResult(doc_type=doc_type, route=Route.vision)


# ── Public API ────────────────────────────────────────────────────────────────

def classify(path: str) -> ClassificationResult:
    """
    Classify a single file and return which route to take.

    CSV/Excel files are identified by extension alone — no model call needed.
    Images and PDFs go through a quick Gemini Flash classification.
    Unknown extensions are rejected immediately.

    Args:
        path: absolute path to the file on disk

    Returns:
        ClassificationResult with route and doc_type set
    """
    suffix = Path(path).suffix.lower()

    # ── CSV / Excel: extension is enough, no model needed ────────────────────
    if suffix in _CSV_EXTENSIONS:
        print(f"[classifier] {Path(path).name} → csv (by extension)")
        return ClassificationResult(doc_type=DocType.csv, route=Route.csv)

    # ── Image / PDF: ask Gemini ───────────────────────────────────────────────
    if suffix in _IMAGE_EXTENSIONS:
        result = _classify_image(path)
        print(
            f"[classifier] {Path(path).name} → {result.route.value} "
            f"({result.doc_type.value})"
            + (f" reason={result.rejection_reason}" if result.rejection_reason else "")
        )
        return result

    # ── Unknown extension: reject without spending a model call ───────────────
    print(f"[classifier] {Path(path).name} → reject (unsupported type: {suffix})")
    return ClassificationResult(
        doc_type=DocType.rejected,
        route=Route.reject,
        rejection_reason=f"unsupported file type: {suffix}",
    )
