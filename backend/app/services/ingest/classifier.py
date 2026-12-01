import io
import os


def _read_spreadsheet_headers_lower(filename: str, file_bytes: bytes) -> list[str]:
    ext = os.path.splitext(filename)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl

            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
            ws = wb.active
            for row in ws.iter_rows(min_row=1, max_row=3, values_only=True):
                vals = [str(c).strip().lower() for c in row if c is not None and str(c).strip()]
                if len(vals) >= 2:
                    wb.close()
                    return vals
            wb.close()
        except Exception:
            pass
    sample = file_bytes[:8192].decode("utf-8", errors="ignore").lower()
    first_lines = sample.splitlines()[:3]
    tokens: list[str] = []
    for line in first_lines:
        tokens.extend(part.strip().strip('"').strip("'") for part in line.split(",") if part.strip())
    return tokens


def classify_file(filename: str, file_bytes: bytes) -> str:
    """
    Classify file type deterministically without AI:
    - spreadsheet_orders
    - spreadsheet_content
    - spreadsheet_sales
    - image_orders
    - unknown
    """
    ext = os.path.splitext(filename)[1].lower()

    if ext in [".png", ".jpg", ".jpeg", ".webp", ".heic", ".bmp"]:
        return "image_orders"

    if ext in [".csv", ".xlsx", ".xls", ".xlsm"]:
        headers = _read_spreadsheet_headers_lower(filename, file_bytes)
        joined = " | ".join(headers)
        if not joined:
            joined = file_bytes[:4096].decode("utf-8", errors="ignore").lower()

        if "order id" in joined or "order_id" in joined or "order settlement status" in joined:
            return "spreadsheet_orders"
        if "buffer_post_id" in joined or "hook_style" in joined or "content_log" in joined:
            return "spreadsheet_content"
        if "sales_log" in joined or "settled_orders" in joined:
            return "spreadsheet_sales"
        if "sku id" in joined or "commission" in joined:
            return "spreadsheet_orders"

        return "spreadsheet_orders"

    return "unknown"
