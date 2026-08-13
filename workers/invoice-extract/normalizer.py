"""
Pydantic models that define the canonical shape of every extracted document.

Every path through the pipeline — Gemini, Claude, CSV parser — produces
an ExtractionResult. Nothing downstream cares where the data came from;
it only ever sees these models.

ATA mapping is also here: map_ata() takes a line description and returns
the closest ATA number from the 87-row lookup table.
"""

from __future__ import annotations
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, model_validator


# ── Enumerations ──────────────────────────────────────────────────────────────

class DocType(str, Enum):
    single_receipt  = "single_receipt"
    fleet_statement = "fleet_statement"
    maintenance     = "maintenance"
    csv             = "csv"
    other           = "other"
    rejected        = "rejected"   # inappropriate / unrelated document

class LineType(str, Enum):
    labour = "labour"
    parts  = "parts"
    tax    = "tax"
    fee    = "fee"
    other  = "other"

class FuelType(str, Enum):
    regular = "regular"
    premium = "premium"
    diesel  = "diesel"
    other   = "other"

class DataQuality(str, Enum):
    full         = "full"          # litres + odometer + amount — full picture
    no_odometer  = "no_odometer"   # litres + amount, odometer missing
    amount_only  = "amount_only"   # just a dollar amount (e.g. credit card statement)


# ── Line item inside a maintenance invoice ────────────────────────────────────

class InvoiceLine(BaseModel):
    description: Optional[str]  = None
    line_type:   LineType        = LineType.other
    qty:         Optional[float] = None
    unit_price:  Optional[float] = None
    amount:      Optional[float] = None
    ata_number:  Optional[int]   = None   # populated by map_ata() after extraction


# ── One maintenance / general invoice ─────────────────────────────────────────

class ExtractedInvoice(BaseModel):
    vendor_name:    Optional[str]   = None
    invoice_number: Optional[str]   = None
    invoice_date:   Optional[str]   = None   # ISO format: YYYY-MM-DD
    due_date:       Optional[str]   = None
    subtotal:       Optional[float] = None
    tax:            Optional[float] = None
    total:          Optional[float] = None
    currency:       str             = "CAD"
    lines:          list[InvoiceLine] = Field(default_factory=list)
    confidence:     float           = Field(ge=0.0, le=1.0, default=0.0)

    @model_validator(mode="after")
    def penalise_inconsistent_totals(self) -> "ExtractedInvoice":
        """If subtotal + tax doesn't match total, drop confidence — likely a misread."""
        if self.subtotal is not None and self.tax is not None and self.total is not None:
            expected = round(self.subtotal + self.tax, 2)
            if abs(expected - self.total) > 0.10:
                self.confidence = min(self.confidence, 0.70)
        return self


# ── One fuel transaction ───────────────────────────────────────────────────────

class ExtractedFuelReceipt(BaseModel):
    vendor_name:     Optional[str]   = None
    transaction_date: Optional[str]  = None   # YYYY-MM-DD
    card_number:     Optional[str]   = None   # last 4 digits only
    fuel_type:       FuelType        = FuelType.regular
    litres:          Optional[float] = None
    price_per_litre: Optional[float] = None
    amount:          Optional[float] = None
    currency:        str             = "CAD"
    odometer:        Optional[int]   = None
    data_quality:    DataQuality     = DataQuality.full
    confidence:      float           = Field(ge=0.0, le=1.0, default=0.0)

    @model_validator(mode="after")
    def infer_data_quality(self) -> "ExtractedFuelReceipt":
        if self.litres and self.odometer and self.amount:
            self.data_quality = DataQuality.full
        elif self.litres and self.amount:
            self.data_quality = DataQuality.no_odometer
        else:
            self.data_quality = DataQuality.amount_only
        return self

    @model_validator(mode="after")
    def penalise_impossible_price(self) -> "ExtractedFuelReceipt":
        """Flag if computed price/litre doesn't match stated price/litre."""
        if self.litres and self.amount and self.price_per_litre:
            computed = round(self.amount / self.litres, 4)
            if abs(computed - self.price_per_litre) > 0.05:
                self.confidence = min(self.confidence, 0.75)
        return self


# ── Top-level result returned by extractor.py ─────────────────────────────────

class ExtractionResult(BaseModel):
    doc_type:         DocType
    invoices:         list[ExtractedInvoice]     = Field(default_factory=list)
    fuel_receipts:    list[ExtractedFuelReceipt] = Field(default_factory=list)
    rejected:         bool                       = False
    rejection_reason: Optional[str]              = None
    raw_model_output: Optional[str]              = None   # raw JSON for debugging


# ── ATA code mapping ──────────────────────────────────────────────────────────
# Maps common repair keywords to ATA numbers from the 87-row lookup table.
# Ordered from most-specific to least-specific so the first match wins.

_ATA_KEYWORDS: dict[int, list[str]] = {
    99: ["oil change", "oil filter", "lube service", "engine oil"],
    13: ["brake", "brakes", "brake pad", "rotor", "caliper", "brake line"],
    17: ["tire", "tires", "tyre", "tyres", "flat repair", "tire rotation"],
    18: ["wheel", "bearing", "wheel bearing", "hub"],
    42: ["coolant", "cooling system", "radiator", "thermostat", "water pump", "antifreeze"],
    43: ["exhaust", "muffler", "catalytic", "dpf", "egr"],
    44: ["fuel pump", "fuel filter", "fuel injector", "fuel system"],
    45: ["engine", "piston", "head gasket", "timing chain", "timing belt", "valve"],
    41: ["air filter", "air intake", "cabin filter", "air cleaner"],
    26: ["transmission", "gearbox", "trans fluid", "cvt"],
    23: ["clutch", "clutch plate", "pressure plate"],
    24: ["drive shaft", "driveshaft", "u-joint", "cv joint", "cv axle"],
    75: ["transfer case", "4wd", "4x4"],
    15: ["steering", "suspension", "strut", "tie rod", "ball joint", "control arm"],
    16: ["alignment", "wheel alignment"],
     6: ["shock", "shocks", "shock absorber"],
    31: ["battery", "alternator", "starter motor", "charging"],
    34: ["light", "lights", "headlight", "taillight", "bulb", "lighting"],
    52: ["accessory", "accessories", "remote start", "dash cam"],
     1: ["hvac", "air conditioning", "ac", "heater", "blower"],
     3: ["instrument", "gauge", "speedometer", "odometer sensor"],
     4: ["windshield", "glass", "window"],
    88: ["inspection", "mvi", "safety check", "e-test", "emissions test"],
     9: ["pm service", "preventative maintenance", "scheduled service"],
    10: ["belt", "serpentine belt", "drive belt"],
}

_MISC_ATA = 19   # fallback: MISC


def map_ata(description: str) -> Optional[int]:
    """
    Return the best-matching ATA number for a repair line description.
    Returns MISC (19) if nothing matches. Returns None if description is empty.
    """
    if not description:
        return None
    desc = description.lower()
    for ata_num, keywords in _ATA_KEYWORDS.items():
        if any(kw in desc for kw in keywords):
            return ata_num
    return _MISC_ATA


def apply_ata_mapping(result: ExtractionResult) -> ExtractionResult:
    """
    Walk every invoice line in the result and fill in ata_number
    if it's not already set. Called by worker.py after extraction.
    """
    for invoice in result.invoices:
        for line in invoice.lines:
            if line.ata_number is None:
                line.ata_number = map_ata(line.description or "")
    return result
