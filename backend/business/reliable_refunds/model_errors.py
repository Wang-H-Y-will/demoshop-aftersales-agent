"""Allowlisted model diagnostics; never retain provider messages or raw bodies."""
import re

def model_error_details(exc):
    status=getattr(exc,"status_code",None)
    if type(status) is not int:status=None
    body=getattr(exc,"body",None)
    error=body.get("error",body) if isinstance(body,dict) else {}
    if not isinstance(error,dict):error={}
    text=str(error.get("message",""))  # Inspect only; never return/log this text.
    category="model_unavailable";retry=True
    if "thinking mode does not support this tool_choice" in text.lower():category="thinking_tool_choice_incompatible";retry=False
    elif status==400 or status==422:category="invalid_model_request";retry=False
    elif status in {401,403}:category="model_authentication_failed";retry=False
    elif status==402:category="model_quota_unavailable";retry=False
    elif status==429:category="model_rate_limited"
    elif "timeout" in type(exc).__name__.lower():category="model_timeout"
    elif isinstance(exc,ValueError):category="invalid_classification_output"
    # Provider identifiers may echo untrusted input. Only known fixed codes/params
    # are retained; do not use a generic character regex as a privacy filter.
    code=error.get("code")
    if code not in {"invalid_request_error","invalid_api_key","insufficient_quota","rate_limit_exceeded","model_not_found","context_length_exceeded"}:code=None
    param=error.get("param")
    if param not in {"tool_choice","response_format","model","messages","tools","max_tokens"}:param=None
    match=re.search(r"request_id:\s*([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})",text,re.I)
    return {"http_status":status,"error_category":category,"provider_error_code":code,"provider_parameter":param,"provider_request_id":match[1] if match else None,"retryable":retry}
