"""Explicit model-facing inputs and business capabilities, independent of tool code."""
from pydantic import BaseModel,ConfigDict,Field

class ToolInput(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)

class OrderInput(ToolInput):
    order_id:int=Field(strict=True,ge=1,le=999999999,description="用户本轮明确给出或服务端已核实选中的本人订单编号（正整数）；缺失时先询问，不得从示例或无关历史猜测。不是退款申请编号、会话编号或确认编号。",examples=[101,102])

class QueryInput(ToolInput):
    question:str=Field(min_length=1,max_length=4000,description="可独立理解的具体咨询问题；保留否定、金额与商品条件，不把用户陈述改成已核实事实。",examples=["电子产品已通电但缺陷已核实，退款还需满足什么条件？"])

class ServiceQueryInput(ToolInput):
    question:str=Field(min_length=1,max_length=4000,description="商品目录、发货配送、换货或维修的具体资料问题；此工具不读取私人订单、不执行服务、不授权退款。",examples=["店里有哪些商品？","电子产品维修支持期多久？"])

class RequestInput(ToolInput):
    request_id:str=Field(min_length=1,max_length=64,pattern=r"^[A-Za-z0-9_-]+$",description="从本人已有申请记录返回的request_id；不得把订单号填入此字段。只知道订单号时用tool_get_order_refund_status。",examples=["f577c27a163643a1a5878b312c446896"])

class TicketInput(ToolInput):
    ticket_id:str=Field(min_length=1,max_length=64,pattern=r"^[A-Za-z0-9_-]+$",description="从本人咨询列表获得的ticket_id，不是订单号或退款申请编号。",examples=["0123456789abcdef0123456789abcdef"])

class SubmitInput(OrderInput):
    confirmation_id:str=Field(min_length=1,max_length=64,pattern=r"^[A-Za-z0-9_-]+$",description="准备环节返回且已由用户在页面确认的编号；模型不能创建、猜测或代替用户确认。",examples=["0123456789abcdef0123456789abcdef"])
    idempotency_key:str=Field(min_length=1,max_length=128,description="同一次提交/重试保持相同的稳定键；不能换键绕过已有申请。",examples=["refund-101-confirmation-0123456789abcdef"])

class CalculatorInput(ToolInput):
    expression:str=Field(min_length=1,max_length=180,description="明确要求计算的四则表达式，仅数字、小数、括号和+ - * /；不能执行代码、修改退款金额或决定资格。",examples=["0.1+0.2","(1299.99-1000)/3"])

class WebInput(ToolInput):
    url:str=Field(min_length=8,max_length=350,pattern=r"^https://(?:www\.sf-express\.com|www\.ems\.com\.cn)(?::443)?(?:/[^?#]*)?$",description="用户明确要求读取的允许官网HTTPS地址；无登录、查询参数、片段或私人运单信息。",examples=["https://www.sf-express.com/chn/sc"])

class EmptyInput(ToolInput):pass

SCHEMAS={"tool_get_purchase_by_id":OrderInput,"tool_get_all_purchases":EmptyInput,"tool_search_policy":QueryInput,"tool_search_service_knowledge":ServiceQueryInput,"tool_evaluate_refund":OrderInput,"tool_get_order_refund_status":OrderInput,"tool_get_refund_status":RequestInput,"tool_prepare_refund":OrderInput,"tool_submit_refund":SubmitInput,"tool_get_support_tickets":EmptyInput,"tool_get_support_ticket":TicketInput,"tool_calculate":CalculatorInput,"tool_read_public_web":WebInput}
CAPABILITIES={"tool_get_purchase_by_id":{"owned_order"},"tool_get_all_purchases":{"owned_order_list"},"tool_search_policy":{"refund_policy"},"tool_search_service_knowledge":{"service_knowledge"},"tool_evaluate_refund":{"eligibility"},"tool_get_order_refund_status":{"request_status"},"tool_get_refund_status":{"request_status"},"tool_prepare_refund":{"owned_order","refund_policy","eligibility","prepare_refund"},"tool_submit_refund":{"submit_refund"},"tool_get_support_tickets":{"support_list"},"tool_get_support_ticket":{"support_detail"},"tool_calculate":{"calculate"},"tool_read_public_web":{"public_web"}}
ACTION_CAPABILITIES={"resolve_owned_order":{"owned_order","owned_order_list"},"retrieve_refund_policy":{"refund_policy"},"retrieve_service_knowledge":{"service_knowledge"},"evaluate_eligibility":{"eligibility"},"prepare_confirmation":{"prepare_refund"},"read_saved_request":{"request_status"},"calculate":{"calculate"},"read_public_web":{"public_web"},"submit_request":{"submit_refund"}}

def capability_names(name):return sorted(CAPABILITIES.get(name,set()))

def safe_arguments(arguments):
    """Only references and arithmetic enter telemetry; no queries/URLs/private text."""
    import hashlib,json,re
    result={"fields":sorted(arguments),"sha256":hashlib.sha256(json.dumps(arguments,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()}
    if type(arguments.get("order_id")) is int:result["order_id"]=arguments["order_id"]
    for key in ("request_id","confirmation_id","ticket_id"):
        if isinstance(arguments.get(key),str) and re.fullmatch(r"[a-f0-9]{32}",arguments[key]):result[key]=arguments[key]
    if isinstance(arguments.get("expression"),str) and re.fullmatch(r"[0-9.()+*/\s-]{1,180}",arguments["expression"]):result["expression"]=arguments["expression"]
    if isinstance(arguments.get("url"),str):result["url_sha256"]=hashlib.sha256(arguments["url"].encode()).hexdigest()
    return result
