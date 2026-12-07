"""Bounded calculator and public carrier web reader. Neither can execute orders."""
import ast
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation,localcontext
from html.parser import HTMLParser
import ipaddress
import re
import socket
from urllib.parse import urlsplit,urljoin
import httpx

class ToolInputError(ValueError):pass

def calculate(expression):
    expression=str(expression).strip()
    if len(expression)>180:raise ToolInputError("expression_too_long")
    try:tree=ast.parse(expression,mode="eval")
    except SyntaxError as exc:raise ToolInputError("invalid_expression") from exc
    nodes=list(ast.walk(tree))
    if len(nodes)>60:raise ToolInputError("expression_too_complex")
    def evaluate(node):
        if isinstance(node,ast.Expression):return evaluate(node.body)
        if isinstance(node,ast.Constant) and type(node.value) in {int,float}:
            value=Decimal(ast.get_source_segment(expression,node))
            if not value.is_finite() or abs(value)>Decimal("1e12"):raise ToolInputError("number_out_of_range")
            return value
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):return evaluate(node.operand)*(1 if isinstance(node.op,ast.UAdd) else -1)
        if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            a,b=evaluate(node.left),evaluate(node.right)
            if isinstance(node.op,ast.Add):value=a+b
            elif isinstance(node.op,ast.Sub):value=a-b
            elif isinstance(node.op,ast.Mult):value=a*b
            else:
                if b==0:raise ToolInputError("division_by_zero")
                value=a/b
            if not value.is_finite() or abs(value)>Decimal("1e12"):raise ToolInputError("result_out_of_range")
            return value
        raise ToolInputError("operator_not_allowed")
    try:
        with localcontext() as context:context.prec=24;value=evaluate(tree)
    except (InvalidOperation,OverflowError) as exc:raise ToolInputError("invalid_number") from exc
    return {"expression":expression,"result":format(value.normalize(),"f"),"arithmetic":"Decimal, up to 24 significant digits","authority":"calculation_only_not_refund_amount_or_eligibility"}

ALLOWED_HOSTS={"www.sf-express.com","www.ems.com.cn"}

def validate_public_url(url,*,resolve=True):
    p=urlsplit(url)
    if p.scheme!="https" or p.hostname not in ALLOWED_HOSTS or p.username or p.password or p.query or p.fragment or p.port not in (None,443):raise ToolInputError("public_url_not_allowed")
    if len(url)>350:raise ToolInputError("url_too_long")
    if resolve:
        addresses=socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):raise ToolInputError("nonpublic_address_blocked")
    return url

class TextParser(HTMLParser):
    def __init__(self):super().__init__();self.skipped=0;self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in {"script","style","noscript"}:self.skipped+=1
    def handle_endtag(self,tag):
        if tag in {"script","style","noscript"}:self.skipped=max(0,self.skipped-1)
    def handle_data(self,data):
        if not self.skipped and data.strip():self.parts.append(data.strip())

def read_public_page(url,*,transport=None,resolve=True):
    validate_public_url(url,resolve=resolve)
    with httpx.Client(timeout=httpx.Timeout(8,connect=3),follow_redirects=False,trust_env=False,transport=transport) as client:
        for _ in range(4):
            with client.stream("GET",url,headers={"User-Agent":"DemoShop-ReadOnly-Research/1.0"}) as response:
                if response.is_redirect:
                    url=validate_public_url(urljoin(url,response.headers.get("location","")),resolve=resolve);continue
                response.raise_for_status()
                if "html" not in response.headers.get("content-type","").lower():raise ToolInputError("unsupported_web_content")
                pieces=[];length=0
                for part in response.iter_bytes():
                    length+=len(part)
                    if length>600_000:raise ToolInputError("web_response_too_large")
                    pieces.append(part)
                raw=b"".join(pieces).decode("utf-8",errors="replace");break
        else:raise ToolInputError("too_many_redirects")
    parser=TextParser();parser.feed(raw);text=re.sub(r"\s+"," "," ".join(parser.parts)).strip()
    if len(text)<30:raise ToolInputError("public_page_has_no_readable_content")
    return {"url":url,"fetched_at":datetime.now(timezone.utc).isoformat(),"excerpt":text[:3500],"truncated":len(text)>3500,"authority":"untrusted_public_information_not_order_tracking_or_shop_policy"}
