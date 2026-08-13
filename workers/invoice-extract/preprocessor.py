"""
Format normalisation — runs before classifier and extractor.

Converts any incoming file to a format the rest of the pipeline understands.
After this step, downstream code only ever sees: .jpg, .png, .pdf, .csv, .xlsx

  HEIC / HEIF  →  JPEG   (iPhone default photo format)
  TIFF / BMP   →  JPEG   (older scanners)
  XLS          →  XLSX   (old Excel, openpyxl reads xlsx)
  Everything else passes through unchanged.

Designed so adding a new format later (e.g. .docx) is one extra elif block
in preprocess() — classifier and extractor never change.
"""

from pathlib import Path


# ── Format groups ─────────────────────────────────────────────────────────────

# These pass through as-is — pipeline already handles them
_PASSTHROUGH = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".csv", ".xlsx"}

# These need conversion before anything else runs
_HEIC_FORMATS  = {".heic", ".heif"}
_RASTER_FORMATS = {".tiff", ".tif", ".bmp"}
_OLD_EXCEL      = {".xls"}


# ── Public API ────────────────────────────────────────────────────────────────

def preprocess(path: str, output_dir: str) -> str:
    """
    Normalise a file to a pipeline-compatible format.

    Args:
        path:       absolute path to the original file
        output_dir: directory to write converted files into (temp dir per job)

    Returns:
        Path to the file ready for the pipeline.
        May be the original path (no conversion needed) or a new converted path.
    """
    suffix = Path(path).suffix.lower()

    if suffix in _PASSTHROUGH:
        return path                          # nothing to do

    if suffix in _HEIC_FORMATS:
        return _heic_to_jpeg(path, output_dir)

    if suffix in _RASTER_FORMATS:
        return _raster_to_jpeg(path, output_dir)

    if suffix in _OLD_EXCEL:
        return _xls_to_xlsx(path, output_dir)

    # Unknown format — return unchanged; classifier will reject it cleanly
    return path


def is_supported(path: str) -> bool:
    """Quick check: does this file have any chance of being processed?"""
    suffix = Path(path).suffix.lower()
    return suffix in (
        _PASSTHROUGH | _HEIC_FORMATS | _RASTER_FORMATS | _OLD_EXCEL
    )


# ── Converters ────────────────────────────────────────────────────────────────

def _heic_to_jpeg(path: str, output_dir: str) -> str:
    """
    iPhone saves photos as HEIC by default.
    pillow-heif registers itself as a PIL opener so Image.open() just works.

    Install: pip install pillow-heif
    """
    try:
        import pillow_heif
        from PIL import Image
        pillow_heif.register_heif_opener()
    except ImportError:
        raise ImportError(
            "pillow-heif is required for HEIC conversion. "
            "Run: pip install pillow-heif"
        )

    out_path = str(Path(output_dir) / (Path(path).stem + ".jpg"))
    img = Image.open(path)
    img.convert("RGB").save(out_path, "JPEG", quality=92)
    print(f"[preprocessor] {Path(path).name} → {Path(out_path).name} (HEIC→JPEG)")
    return out_path


def _raster_to_jpeg(path: str, output_dir: str) -> str:
    """
    TIFF and BMP from older scanners or fax machines.
    Pillow handles both natively — no extra install needed.
    """
    from PIL import Image

    out_path = str(Path(output_dir) / (Path(path).stem + ".jpg"))
    img = Image.open(path)
    img.convert("RGB").save(out_path, "JPEG", quality=92)
    print(f"[preprocessor] {Path(path).name} → {Path(out_path).name} (raster→JPEG)")
    return out_path


def _xls_to_xlsx(path: str, output_dir: str) -> str:
    """
    Old .xls format (Excel 97-2003). Some legacy fuel card portals still export this.
    openpyxl can't read .xls directly but xlrd can; we convert to .xlsx in memory.

    Install: pip install xlrd openpyxl
    """
    try:
        import xlrd
        import openpyxl
    except ImportError:
        raise ImportError(
            "xlrd and openpyxl are required for XLS conversion. "
            "Run: pip install xlrd openpyxl"
        )

    out_path = str(Path(output_dir) / (Path(path).stem + ".xlsx"))
    wb_old = xlrd.open_workbook(path)
    wb_new = openpyxl.Workbook()

    for sheet_idx in range(wb_old.nsheets):
        ws_old = wb_old.sheet_by_index(sheet_idx)
        ws_new = wb_new.create_sheet(title=ws_old.name)
        for row in range(ws_old.nrows):
            for col in range(ws_old.ncols):
                ws_new.cell(row=row + 1, column=col + 1,
                            value=ws_old.cell_value(row, col))

    # remove default empty sheet openpyxl creates
    if "Sheet" in wb_new.sheetnames and len(wb_new.sheetnames) > 1:
        del wb_new["Sheet"]

    wb_new.save(out_path)
    print(f"[preprocessor] {Path(path).name} → {Path(out_path).name} (XLS→XLSX)")
    return out_path
