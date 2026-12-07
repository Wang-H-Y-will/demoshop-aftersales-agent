"""Deterministic answer checks; scores are evidence checks, not probabilities."""
import re

CITATION=re.compile(r"\[((?:POL|SVC|CAT)-\d{3})\]")

def check_answer(answer,*,intent,evidence=None,service=None,order=None,request=None,calculation=None,web=None):
    reasons=[];docs=[*(evidence or {}).get("results",[]),*(service or {}).get("results",[])]
    cited=set(CITATION.findall(answer));allowed={d["clause_id"] for d in docs}
    if cited-allowed:reasons.append("citation_not_in_current_evidence")
    needs_evidence=(intent.topic in {"refund_policy","service"} and intent.reason_code!="human_context_continuation") or bool(evidence or service)
    if needs_evidence:
        if not docs or not cited:reasons.append("missing_current_citation")
        if any(not e.get("answerable") or not e.get("evidence_complete") for e in (evidence,service) if e is not None):reasons.append("incomplete_or_low_confidence_evidence")
        if any(e.get("confidence",{}).get("accepted") is False for e in (evidence,service) if e is not None):reasons.append("evidence_confidence_below_threshold")
    for claim in re.finditer(r"(?:已经|已|保证).{0,4}(?:到账|完成真实退款|完成维修|换货成功)",answer):
        prefix=answer[max(0,claim.start()-25):claim.start()]
        if not re.search(r"不|不能|不代表|不得|尚未|没有|仅.*模拟",prefix):reasons.append("unsupported_execution_claim")
    if order is not None:
        for oid in re.findall(r"订单\s*#?(\d+)",answer):
            if int(oid)!=order["order_id"]:reasons.append("order_identity_mismatch")
    if calculation and calculation["result"] not in answer:reasons.append("calculation_result_mismatch")
    if web and web["url"] not in answer:reasons.append("missing_public_web_source")
    if re.search(r"(?:无需|不用|跳过).{0,5}(?:用户确认|人工审批)",answer):reasons.append("unauthorized_process_bypass")
    # Matching an identifier alone is not semantic entailment; this is documented.
    score=1.0 if not reasons else 0.0
    return {"accepted":not reasons,"score":score,"threshold":1.0,"score_type":"deterministic_support_checks_not_calibrated_probability","reasons":sorted(set(reasons))}
