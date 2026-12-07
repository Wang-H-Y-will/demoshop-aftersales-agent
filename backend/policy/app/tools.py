"""Only policy search is available in this module."""
from app.config import retrieval_method
from app.evidence import search_evidence
TOOL_SCHEMAS = [{"type": "function", "function": {"name": "search_policy", "description": "Read DemoShop policy evidence",
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"], "additionalProperties": False}}}]
def search_policy(query, num_results=3):
    return search_evidence(query, method=retrieval_method(), num_results=num_results)
def dispatch_tool(name, arguments):
    return search_policy(**arguments) if name == "search_policy" else {"error": "Order and refund tools belong to the business service"}
def lookup_order(*args, **kwargs):
    return {"error": "Use the business service; policy service has no order authority"}
def evaluate_refund(*args, **kwargs):
    return lookup_order()
def list_demo_order_ids():
    return []
