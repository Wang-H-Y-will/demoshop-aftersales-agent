"""Customer-facing service explanations, grounded in the reviewed Python rules."""
from datetime import date
from .support import CATEGORIES

REASONS={"already_refunded":"这笔订单已保存模拟退款结果。","active_request":"这笔订单已有售后申请，可直接查看进度。","outside_window":"已超过签收后第7天的普通退款申请期限。","customer_damage":"已核实存在客户造成的损坏。","label_not_intact":"商品标签不完整。","powered_without_defect":"电子商品已通电，且已核实不存在产品缺陷。"}
MISSING={"receipt_date":"签收日期","receipt_date_verification":"签收日期真实性","order_date":"购买日期","customer_damage":"客户损坏情况","label_intact":"标签完整情况","category":"商品类别","power_state":"通电情况","defect_status":"产品缺陷核实结果","price":"实付金额","currency":"订单币种"}

def options(store,owner,order_id):
    from .business import application_allowed
    order=store.order(owner,order_id);q=store.eligibility(owner,order_id)
    current=next((r for r in store.requests(owner) if r["order_id"]==order_id and r["status"] not in {"rejected","expired"}),None)
    checks=[]
    def add(title,state,detail,clause):checks.append({"title":title,"state":state,"detail":detail,"clause_id":clause})
    missing=set(q["missing_fields"]);reasons=set(q["reason_codes"])
    receipt=order.get("receipt_date")
    days=(date.fromisoformat(q["evaluated_date"])-date.fromisoformat(receipt)).days if receipt and not {"receipt_date","receipt_date_verification"}&missing else None
    add("签收期限","unknown" if days is None else "fail" if "outside_window" in reasons else "pass","签收日期需要核实。" if days is None else f"签收后第{days}天；第0至第7天可继续核对其他条件。","POL-002")
    add("商品状况","unknown" if "customer_damage" in missing else "fail" if "customer_damage" in reasons else "pass","需要核实是否存在客户损坏。" if "customer_damage" in missing else "已核实有客户损坏。" if order["customer_damage"] else "记录确认没有客户损坏。","POL-003")
    add("商品标签","unknown" if "label_intact" in missing else "fail" if "label_not_intact" in reasons else "pass","标签完整情况待核实。" if "label_intact" in missing else "商品标签完整。" if order["label_intact"] else "商品标签不完整。","POL-003")
    if order.get("category")=="electronics":
        add("电子商品使用情况","unknown" if {"power_state","defect_status"}&missing else "fail" if "powered_without_defect" in reasons else "pass","通电或缺陷情况待核实，用户陈述不能代替核实结果。" if {"power_state","defect_status"}&missing else "未通电，可继续核对其他条件。" if order["power_state"]=="off" else "已通电且确认有缺陷，仅豁免通电限制。" if order["defect_status"]=="confirmed" else "已通电且确认无产品缺陷，不符合本版条件。","POL-004")
    elif order.get("category")=="general":add("一般商品条件","pass","一般商品不要求通电或电子产品缺陷信息。","POL-004")
    can_apply=not current and application_allowed(q)
    action="view_request" if current else "prepare_refund" if can_apply else "read_policy"
    return {"order":order,"eligibility":q,"checks":checks,"current_request":current,"next_action":action,"can_apply":can_apply,
            "reasons":[REASONS.get(r,r) for r in q["reason_codes"] if not (current and r=="active_request")],
            "missing":[MISSING.get(k,k) for k in q["missing_fields"]],
            "route_description":"所有金额退款申请均须客服人工审批。资料不足可先申请待核实；资格核实通过且人工批准后，才继续模拟处理。咨询不会提交申请。",
            "support_categories":CATEGORIES}

def guide(question):
    import re
    rules=[("verification",r"人工核实|协助核实"),("complaint",r"投诉|申诉"),("repair",r"维修|保修"),("exchange",r"换货"),("delivery",r"物流|快递|配送|包裹"),("other",r"转人工|人工客服|找客服|真人|发票")]
    for category,pattern in rules:
        if re.search(pattern,question):
            opening={"verification":"我可以帮您把需要核实的订单信息交给客服跟进。","complaint":"我可以帮助记录您遇到的问题，交给客服跟进。","repair":"您可以提交维修咨询，请客服核实具体情况。","exchange":"您可以提交换货咨询，请客服核实可采用的方式。","delivery":"您可以提交物流问题咨询，请客服协助核实。"}.get(category,"需要人工帮助时，可以在这里给客服留言。")
            return {"category":category,"title":CATEGORIES[category],"content":opening+"点击‘转接人工客服001’，无需填写咨询表单，在当前聊天框继续说即可。客服回复也会显示在这里。"+("这里暂不能提供确切的物流轨迹或换货维修资格，需要客服进一步核实。" if category in {"delivery","exchange","repair"} else "转接后等待客服实际回复；尚未回复时会保留您的消息。")}
    return None


def wants_human_help(question):
    """An actual handoff request, rather than mentioning an earlier human reply."""
    import re
    if re.search(r"人工审批|人工审核",question) and not re.search(r"转接|找客服|联系|人工客服",question):return False
    if re.search(r"刚才|之前|接着|接续|继续",question) and not re.search(r"转接|重新联系|再找|需要人工",question):return False
    return bool(re.search(r"(?:要|想|需要|请|希望).{0,8}(?:人工|真人|客服|投诉)|(?:转|联系|找|接通).{0,6}(?:人工|真人|客服)|协助核实|人工核实",question))
