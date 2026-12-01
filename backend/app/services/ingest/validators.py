import re
from typing import Any, Optional, Tuple

STAGE_RANK = {
    "unpaid": 1,
    "to_ship": 2,
    "shipped": 3,
    "delivered": 4,
    "settled": 5,
    "refunded": 6,
    "cancelled": 6,
}

# Canonical source precedence: 3 = official XLSX/CSV export, 2 = settled screenshot, 1 = transient screenshot
SOURCE_PRIORITY = {
    "xlsx": 3,
    "csv": 3,
    "spreadsheet_orders": 3,
    "screenshot_settled": 2,
    "screenshot": 1,
    "image_orders": 1,
    "manual": 2,
}


def validate_order_id(raw_id: Any) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Strictly validate that Order ID is 10-22 digits without float truncation or scientific notation.
    Returns (is_valid, clean_id, reason).
    """
    if raw_id is None:
        return False, None, "Order ID is empty"
    text = str(raw_id).strip()
    if not text:
        return False, None, "Order ID is empty"
    if "e+" in text.lower() or "e-" in text.lower():
        return False, None, f"Invalid Order ID '{text}': scientific notation rejected"
    if text.endswith(".0"):
        return False, None, f"Invalid Order ID '{text}': trailing .0 float corruption rejected"

    cleaned = re.sub(r"\s+", "", text)
    if not re.match(r"^\d{10,22}$", cleaned):
        return False, None, f"Invalid Order ID '{text}': must be 10-22 digits"
    return True, cleaned, None


def normalize_stage(raw_stage: str) -> str:
    """Normalize TikTok status strings to canonical stage tokens."""
    if not raw_stage:
        return "unpaid"
    s = raw_stage.strip().lower()
    if any(k in s for k in ["refund", "return"]):
        return "refunded"
    if any(k in s for k in ["cancel", "failed", "ineligible"]):
        return "cancelled"
    if "pending settlement" in s:
        return "delivered"
    if any(k in s for k in ["settl", "paid out", "completed"]):
        return "settled"
    if any(k in s for k in ["deliver", "received", "processing"]):
        return "delivered"
    if any(k in s for k in ["transit", "shipp"]):
        return "shipped"
    if any(k in s for k in ["unpaid", "awaiting payment", "to pay", "pending payment"]):
        return "unpaid"
    if any(k in s for k in ["to ship", "to_ship", "awaiting shipment", "ready to ship", "pending"]):
        return "to_ship"
    return "unpaid"


def stage_rank(stage: str) -> int:
    return STAGE_RANK.get(stage, 1)


def is_stage_progression_valid(
    current_stage: Optional[str],
    incoming_stage: str,
    current_priority: int = 1,
    incoming_priority: int = 1,
) -> bool:
    """
    Monotonic guard:
    - Higher-priority source (e.g. XLSX=3 over screenshot=1) can correct stages
      except regressing an already settled order back to unpaid.
    - Equal/lower priority sources can advance stage (>= rank) or move terminal, never regress.
    """
    if not current_stage:
        return True
    cur_r = stage_rank(current_stage)
    inc_r = stage_rank(incoming_stage)
    if incoming_priority > current_priority:
        if current_stage == "settled" and incoming_stage == "unpaid":
            return False
        return True
    return inc_r >= cur_r


def validate_commission_tolerance(
    price: float = 0.0,
    quantity: int = 1,
    commission_rate: float = 0.10,
    est_commission: Optional[float] = None,
    tolerance: float = 0.25,
    tolerance_reason: Optional[list] = None,
    base_amount: Optional[float] = None,
) -> bool:
    """
    Verify math coherence between commission base (or price * quantity) * rate and commission.
    Accepts 25% tolerance or PHP 1.50 rounding variance. Returns bool.
    """
    if est_commission is None or est_commission == 0:
        return True

    calc_base = base_amount if (base_amount is not None and base_amount > 0) else (price * max(1, quantity))
    if calc_base <= 0 or commission_rate <= 0:
        return True

    expected = calc_base * commission_rate
    if expected == 0:
        return True

    diff = abs(expected - est_commission)
    if diff <= 1.50:
        return True
    rel_diff = diff / max(abs(expected), 1.0)
    if rel_diff > tolerance:
        if tolerance_reason is not None:
            tolerance_reason.append(
                f"Commission anomaly: base {calc_base:.2f} * rate {commission_rate:.4f} = {expected:.2f}, got {est_commission:.2f}"
            )
        return False
    return True


AnyStrOrNone = Optional[str]
