"""Reviewed DemoShop v1.3.1 wording, unchanged v1.1 executable eligibility."""
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation

POLICY_ID = "demo-shop-refund"
POLICY_VERSION = "1.3.1"
RULE_VERSION = "demo-shop-python-1.1"
BJ = timezone(timedelta(hours=8))


def now_bj():
    return datetime.now(BJ)


def evaluate(order: dict, *, today: date | None = None, active_request: bool = False) -> dict:
    today = today or now_bj().date()
    reasons, missing, clauses = [], [], {"POL-001", "POL-005"}
    if order.get("order_status") == "REFUNDED":
        reasons.append("already_refunded")
        clauses.add("POL-007")
    if active_request or order.get("order_status") == "PENDING_REFUND":
        reasons.append("active_request")
        clauses.add("POL-007")
    purchased = received = None
    for field in ("order_date", "receipt_date"):
        try:
            value = date.fromisoformat(order.get(field) or "")
            if field == "order_date":
                purchased = value
            else:
                received = value
        except (ValueError, TypeError):
            missing.append(field)
    clauses.add("POL-002")
    if received and (received > today or (purchased and received < purchased)):
        missing.append("receipt_date_verification")
    elif received and (today - received).days > 7:
        reasons.append("outside_window")
    if order.get("customer_damage") is None:
        missing.append("customer_damage")
    elif order["customer_damage"]:
        reasons.append("customer_damage")
    if order.get("label_intact") is None:
        missing.append("label_intact")
    elif not order["label_intact"]:
        reasons.append("label_not_intact")
    clauses.add("POL-003")
    category = order.get("category")
    if category not in {"electronics", "general"}:
        missing.append("category")
    elif category == "electronics":
        clauses.add("POL-004")
        if order.get("power_state") not in {"on", "off"}:
            missing.append("power_state")
        elif order["power_state"] == "on":
            if order.get("defect_status") == "none":
                reasons.append("powered_without_defect")
            elif order.get("defect_status") != "confirmed":
                missing.append("defect_status")
    route = None
    try:
        amount = Decimal(str(order.get("price")))
        if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
            raise InvalidOperation
        if order.get("currency") != "CNY":
            missing.append("currency")
        route = "manual"
    except (InvalidOperation, ValueError, TypeError):
        missing.append("price")
    decision = "ineligible" if reasons else ("need_more_info" if missing else "eligible")
    if decision == "eligible":
        clauses.update({"POL-006", "POL-007"})
    return {"decision": decision, "reason_codes": reasons, "missing_fields": sorted(set(missing)),
            "route": route if decision == "eligible" else None, "evaluated_date": today.isoformat(),
            "policy_id": POLICY_ID, "policy_version": POLICY_VERSION, "rule_version": RULE_VERSION,
            "clause_ids": sorted(clauses)}
