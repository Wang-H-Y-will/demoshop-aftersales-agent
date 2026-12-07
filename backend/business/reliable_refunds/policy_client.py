"""Bounded read-only HTTP integration; verifies reviewed policy evidence."""
from __future__ import annotations
import json
import os
from pathlib import Path
import time
import httpx
from .settings import get_settings
from .call_accounting import Attempt

MANIFEST = Path(__file__).resolve().parents[1] / "data/rule_manifest.json"


class PolicyUnavailable(Exception):
    pass


def policy_library(*,transport=None):
    """Only reviewed policy text crosses into the customer portal."""
    manifest=json.loads(MANIFEST.read_text(encoding="utf-8"))
    try:
        settings=get_settings()
        with httpx.Client(timeout=settings.library_timeout_seconds,transport=transport,trust_env=False) as client:
            r=client.get(settings.policy_url+"/library")
        r.raise_for_status()
        if len(r.content)>200000:raise ValueError("library too large")
        value=r.json();m=value["manifest"]
        if any(m.get(k)!=manifest[k] for k in ("policy_id","policy_version","source_sha256")):raise ValueError("policy mismatch")
        docs=value["clauses"]
        expected=set(manifest.get('clause_ids',[f'POL-{i:03}' for i in range(1,9)]))
        if len(docs)!=len(expected) or {d["clause_id"] for d in docs}!=expected:raise ValueError("incomplete library")
        for d in docs:
            if not d.get("text") or any(d.get(k)!=manifest[k] for k in ("policy_id","policy_version","source_sha256")):raise ValueError("mixed library")
        return {"policy_id":m["policy_id"],"policy_version":m["policy_version"],"effective_from":m["effective_from"],"clauses":[{k:d[k] for k in ("clause_id","section","text")} for d in docs]}
    except (httpx.HTTPError,ValueError,KeyError,TypeError) as exc:raise PolicyUnavailable("正式政策暂时不可读取，请稍后重试；订单及已有售后仍可查询。") from exc


def search_policy(query: str, *, category=None, max_context_tokens=12000, transport=None):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    settings=get_settings()
    body = {"query": query, "num_results": 7, "use_llm": False, "method": settings.policy_retrieval,
            "policy_id": manifest["policy_id"], "policy_version": manifest["policy_version"],
            "max_context_tokens": max_context_tokens}
    if category:
        body["category"] = category
    url = settings.policy_url + "/search"
    deadline = time.monotonic() + settings.policy_retry_deadline_seconds
    for attempt in range(settings.policy_attempts):
        measured=Attempt("policy_search_http","retrieval",attempt=attempt+1,corpus="refund_policy")
        try:
            with httpx.Client(timeout=httpx.Timeout(settings.policy_timeout_seconds, connect=settings.policy_connect_timeout_seconds), transport=transport, trust_env=False) as client:
                response = client.post(url, json=body)
            if response.status_code >= 500 and attempt == 0 and time.monotonic() < deadline:
                measured.finish(status="failed",error_code="http_5xx",http_status=response.status_code)
                continue
            response.raise_for_status()
            if len(response.content) > 200000:
                raise ValueError("response too large")
            evidence = response.json()
            if not isinstance(evidence, dict) or evidence.get("retrieval") != body["method"]:
                raise ValueError("retrieval mismatch")
            if body['method']=='bm25_semantic':
                from .retrieval_contract import validate_hybrid
                validate_hybrid(evidence)
            for key in ("policy_id", "policy_version", "source_sha256"):
                if evidence.get(key) != manifest[key]:
                    raise ValueError("policy mismatch")
            docs = evidence.get("results")
            if body["method"] == "semantic" and (not evidence.get("index_version") or not evidence.get("embedding_model") or not evidence.get("embedding_revision")):
                raise ValueError("missing semantic provenance")
            expected=set(manifest.get('clause_ids',[f'POL-{i:03}' for i in range(1,9)]))
            if not isinstance(docs, list) or len(docs) > len(expected):
                raise ValueError("invalid evidence count")
            actual_size = sum(len(d.get("text", "")) + len(d.get("section", "")) for d in docs)
            if actual_size > max_context_tokens or evidence.get("estimated_tokens") != actual_size:
                raise ValueError("evidence exceeds or misreports budget")
            seen = set()
            for doc in docs:
                if not isinstance(doc, dict) or not doc.get("text") or not doc.get("source"):
                    raise ValueError("invalid evidence shape")
                for key in ("policy_id", "policy_version", "source_sha256"):
                    if doc.get(key) != manifest[key]:
                        raise ValueError("mixed evidence version")
                clause = doc.get("clause_id")
                if clause not in expected or clause in seen:
                    raise ValueError("invalid or duplicated clause")
                seen.add(clause)
                if body["method"] == "semantic" and any(doc.get(key) != evidence.get(key) for key in ("index_version","embedding_model","embedding_revision")):
                    raise ValueError("mixed semantic provenance")
            measured.finish(http_status=response.status_code,documents=len(docs),evidence_complete=evidence.get("evidence_complete"))
            return evidence
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            measured.finish(status="failed",error_code=type(exc).__name__)
            if isinstance(exc, httpx.TransportError) and attempt == 0 and time.monotonic() < deadline:
                continue
            raise PolicyUnavailable("政策服务不可用或证据校验失败，当前无法取得可靠政策依据。") from exc
    raise PolicyUnavailable("政策服务不可用")
