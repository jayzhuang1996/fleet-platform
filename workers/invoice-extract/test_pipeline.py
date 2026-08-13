"""
Quick pipeline test — runs one file through preprocess → classify → extract → ATA map.
Does NOT touch the database. Prints results to stdout.

Usage:
    python test_pipeline.py /path/to/file.png
"""

import sys
import json
import tempfile
from pathlib import Path

# load .env from _shared/
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / "_shared" / ".env")

import preprocessor
import classifier
import extractor
import normalizer
from classifier import Route


def test(file_path: str):
    print(f"\n{'='*60}")
    print(f"FILE:  {Path(file_path).name}")
    print(f"{'='*60}\n")

    with tempfile.TemporaryDirectory() as tmp:

        # Step 1 — preprocess
        print("[ 1 ] PREPROCESS")
        standard = preprocessor.preprocess(file_path, tmp)
        print(f"      → {Path(standard).name}\n")

        # Step 2 — classify
        print("[ 2 ] CLASSIFY")
        cls = classifier.classify(standard)
        print(f"      doc_type : {cls.doc_type.value}")
        print(f"      route    : {cls.route.value}")
        if cls.rejection_reason:
            print(f"      reason   : {cls.rejection_reason}")
        print()

        if cls.route == Route.reject:
            print("      ✗ rejected at classifier — stopping.")
            return

        if cls.route == Route.csv:
            print("      → CSV path (not yet implemented in test)")
            return

        # Step 3 — extract
        print("[ 3 ] EXTRACT  (Gemini Flash → Claude fallback if confidence < 0.85)")
        result = extractor.extract([standard])
        print()

        if result.rejected:
            print(f"      ✗ rejected by extractor: {result.rejection_reason}")
            return

        # Step 4 — ATA mapping
        print("[ 4 ] ATA MAP")
        result = normalizer.apply_ata_mapping(result)
        print()

        # Results
        print("[ 5 ] RESULTS")
        print(f"      doc_type       : {result.doc_type.value}")
        print(f"      invoices       : {len(result.invoices)}")
        print(f"      fuel_receipts  : {len(result.fuel_receipts)}")
        print()

        for i, inv in enumerate(result.invoices, 1):
            print(f"  INVOICE {i}")
            print(f"    vendor       : {inv.vendor_name}")
            print(f"    invoice_no   : {inv.invoice_number}")
            print(f"    date         : {inv.invoice_date}")
            print(f"    subtotal     : {inv.subtotal}")
            print(f"    tax          : {inv.tax}")
            print(f"    total        : {inv.total}")
            print(f"    currency     : {inv.currency}")
            print(f"    confidence   : {inv.confidence}")
            print(f"    lines        : {len(inv.lines)}")
            for ln in inv.lines:
                ata = f"ATA {ln.ata_number}" if ln.ata_number else "ATA —"
                print(f"      [{ata}] {ln.line_type.value:6s}  ${ln.amount or 0:>8.2f}  {ln.description}")
            print()

        for i, fr in enumerate(result.fuel_receipts, 1):
            print(f"  FUEL RECEIPT {i}")
            print(f"    vendor       : {fr.vendor_name}")
            print(f"    date         : {fr.transaction_date}")
            print(f"    fuel_type    : {fr.fuel_type.value}")
            print(f"    litres       : {fr.litres}")
            print(f"    ppl          : {fr.price_per_litre}")
            print(f"    amount       : {fr.amount}")
            print(f"    odometer     : {fr.odometer}")
            print(f"    data_quality : {fr.data_quality.value}")
            print(f"    confidence   : {fr.confidence}")
            print()

    print("="*60)


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "/Users/jayzhuang/Downloads/01.png"
    test(path)
