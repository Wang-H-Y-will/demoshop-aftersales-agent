"""Read-only service/catalog evidence over HTTP; never a refund authority."""
import json
import os
from pathlib import Path
import re
import httpx
from .policy_client import PolicyUnavailable
from .settings import get_settings
from .call_accounting import Attempt

REFERENCE=Path(__file__).resolve().parents[1]/"data/service_knowledge_manifest.json"

def search_service_knowledge(query,*,max_context_characters=8000,transport=None):
    measured=Attempt("service_search_http","retrieval",corpus="service")
    expected=json.loads(REFERENCE.read_text(encoding="utf-8"));hashes={s["path"]:s["sha256"] for s in expected["sources"]}
    try:
        settings=get_settings()
        body={"query":query,"method":settings.service_retrieval,"num_results":5,"use_llm":False,"max_context_tokens":max_context_characters}
        with httpx.Client(timeout=settings.service_timeout_seconds,transport=transport,trust_env=False) as client:
            r=client.post(settings.policy_url+"/knowledge/search",json=body)
        r.raise_for_status()
        if len(r.content)>150000:raise ValueError("Response too large")
        data=r.json()
        if body['method']=='bm25_semantic':
            from .retrieval_contract import validate_hybrid
            validate_hybrid(data)
        if data.get("knowledge_id")!="demo-shop-service-knowledge" or data.get("knowledge_version")!=expected["version"] or data.get("sources_sha256")!=hashes:raise ValueError("Unreviewed knowledge source/version")
        if data.get("retrieval")!=body["method"] or not data.get("index_version") or data.get("execution_available") is not False:raise ValueError("Invalid knowledge authority")
        docs=data["results"];seen=set();cost=0
        if len(docs)>12:raise ValueError("Too many results")
        allowed={f'{prefix}-{n:03}' for prefix,count in expected.get('section_counts',{'SVC':20,'CAT':8}).items() for n in range(1,count+1)}
        for d in docs:
            cid=d["clause_id"];path=d["source"].removeprefix("data/")
            if cid not in allowed or cid in seen:raise ValueError("Invalid citation")
            if d["source_sha256"]!=hashes.get(path) or d["policy_version"]!=expected["version"] or d.get("authority")!="demo_service_information_not_refund_authorization":raise ValueError("Mixed authority")
            if not d["text"]:raise ValueError("Empty document")
            seen.add(cid);cost+=len(d["section"]+d["text"])
        if cost>max_context_characters or data.get("estimated_tokens")!=cost:raise ValueError("Invalid evidence budget")
        measured.finish(http_status=r.status_code,documents=len(docs),evidence_complete=data.get("evidence_complete"))
        return data
    except (httpx.HTTPError,ValueError,TypeError,KeyError) as exc:
        measured.finish(status="failed",error_code=type(exc).__name__)
        raise PolicyUnavailable("服务资料暂不可用或版本校验失败，请稍后重试或转人工核实。") from exc
