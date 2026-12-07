"""FastAPI Product + Integrate: UI, /health, /search, /answer, /feedback, /docs."""

from __future__ import annotations

import hmac
import os
import json
from pathlib import Path
from typing import Any
from contextlib import asynccontextmanager
import time

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import load_app_env, retrieval_method
from app.settings import get_settings
from app.prompt_registry import registry
from app.hybrid import retrieve
from app.query import prepare_search_query

load_app_env()
registry()

ROOT = Path(__file__).resolve().parents[1]
PRODUCT_DIR = ROOT.parents[1] / "frontend" / "policy"
STATIC_DIR = PRODUCT_DIR / "static"
ALLOWED_RETRIEVAL = ("semantic", "semantic_hybrid", "hybrid", "keyword", "vector", "bm25_semantic")

@asynccontextmanager
async def lifespan(app):
    # HTTP readiness follows local model/index readiness. Otherwise overlapping
    # timeout retries may both initialize an uncached SentenceTransformer.
    from starlette.concurrency import run_in_threadpool
    from app.rag_pipeline import search
    started=time.perf_counter()
    method='bm25_semantic' if get_settings().retrieval=='bm25_semantic' else 'semantic'
    warmups=[]
    warmups.append(await run_in_threadpool(search,'退款申请期限',method=method,num_results=3))
    warmups.append(await run_in_threadpool(search,'商品目录',method=method,num_results=3))
    app.state.embedding_ready=not any('semantic' in row.get('retrieval_status',{}).get('lane_missing',[]) for row in warmups)
    app.state.hybrid_ready=method=='bm25_semantic' and not any(row.get('retrieval_status',{}).get('degraded',False) for row in warmups)
    app.state.embedding_warmup_seconds=time.perf_counter()-started
    yield

app = FastAPI(
    title="Policy & Refund Support Agent",
    description=(
        "DemoShop policy RAG — Product UI + Integrate API "
        "(hybrid search, grounded answers, optional agent tools)."
    ),
    version="0.2.1",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _default_model() -> str:
    from app.config import get_model_name

    try:
        return get_model_name()
    except Exception:  # noqa: BLE001
        return get_settings().llm_model


def _allowed_models() -> list[str]:
    raw = get_settings().allowed_models
    default = _default_model()
    if not raw:
        # Groq production catalog entry used by this app.
        models = [default]
    else:
        models = list(raw)
        if default not in models:
            models.insert(0, default)
    # de-dupe, preserve order
    seen: set[str] = set()
    out: list[str] = []
    for m in models:
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def _resolve_model(requested: str | None) -> str:
    allowed = _allowed_models()
    default = allowed[0]
    if not requested:
        return default
    if requested not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"model not allowed; choose one of: {', '.join(allowed)}",
        )
    return requested


def _resolve_retrieval(requested: str | None) -> str:
    method = (requested or retrieval_method() or "vector").lower().strip()
    if method not in ALLOWED_RETRIEVAL:
        raise HTTPException(
            status_code=400,
            detail=f"retrieval must be one of: {', '.join(ALLOWED_RETRIEVAL)}",
        )
    return method


@app.get("/docs", include_in_schema=False)
def integrate_docs() -> HTMLResponse:
    """Swagger UI with Product/Grafana-matching dark theme."""
    return get_swagger_ui_html(
        openapi_url=app.openapi_url or "/openapi.json",
        title="Integrate · Policy & Refund Support Agent",
        swagger_css_url="/static/swagger-dark.css?v=3",
        swagger_ui_parameters={
            "persistAuthorization": True,
            "displayRequestDuration": True,
            "syntaxHighlight.theme": "obsidian",
        },
    )


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    history_questions: list[str] = Field(default_factory=list,max_length=4,description="Bounded prior user questions for reference resolution; never verified order facts or consent.")
    num_results: int = Field(default=3, ge=1, le=10)
    use_llm: bool = Field(
        default=True,
        description="Compatibility flag: /search is always retrieval-only; query analysis never calls a generation model.",
    )
    method: str | None = Field(
        default=None,
        description="semantic | semantic_hybrid | hybrid | keyword | vector | bm25_semantic; vector is TF-IDF; bm25_semantic is BM25 + E5 RRF.",
    )
    policy_id: str | None = None
    policy_version: str | None = None
    category: str | None = Field(default=None, pattern="^(electronics|general)$")
    max_context_tokens: int = Field(default=12000, ge=1, le=24000)


class AnswerRequest(BaseModel):
    query: str = Field(..., min_length=1)
    history_questions: list[str] = Field(default_factory=list,max_length=4)
    num_results: int = Field(default=3, ge=1, le=10)
    use_llm: bool = Field(
        default=True,
        description="If false, return retrieval-only payload (no answer LLM).",
    )
    use_tools: bool = Field(
        default=False,
        description="If true and use_llm, run the tool-calling agent path.",
    )
    method: str | None = Field(
        default=None,
        description="hybrid | keyword | vector (RAG path; agent may still call search_policy).",
    )
    model: str | None = Field(
        default=None,
        description="Must be in PRA_ALLOWED_MODELS whitelist.",
    )
    max_context_tokens: int = Field(default=12000, ge=1, le=24000)


class FeedbackRequest(BaseModel):
    log_id: int
    feedback: int = Field(..., description="+1 helpful or -1 not helpful")
    comment: str | None = None


class OpsUnlockRequest(BaseModel):
    password: str = Field(..., min_length=1)


def _serialize_hit(doc: dict[str, Any], method: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        **doc,
        "id": doc.get("id", ""),
        "section": doc.get("section", ""),
        "text": (doc.get("text") or "").strip(),
        "retrieval": method,
    }
    if doc.get("rrf_score") is not None:
        out["rrf_score"] = doc["rrf_score"]
    if doc.get("cosine_sim") is not None:
        out["cosine_sim"] = doc["cosine_sim"]
    return out


def _retrieval_only_payload(
    request: "AnswerRequest",
    method: str,
    model: str,
) -> dict[str, Any]:
    prepared = prepare_search_query(request.query, use_llm=False)
    from app.rag_pipeline import search
    evidence=search(request.query,method=method,num_results=request.num_results,max_context_tokens=request.max_context_tokens,history=request.history_questions)
    return {
        "query": request.query,
        "search_query": prepared.search_query,
        "language": prepared.language,
        "use_llm": False,
        "retrieval": evidence["retrieval"],
        "model": model,
        "answer": None,
        "citations": [],
        "retrieved_evidence": evidence["results"],
        "evidence_complete": evidence["evidence_complete"],
        "estimated_tokens": evidence["estimated_tokens"],
        "degraded": evidence.get('retrieval_status',{}).get('degraded',False),
        "retrieval_status": evidence.get('retrieval_status'),
        "answerable": evidence.get("answerable",False),
        "reason": evidence.get("reason"),
        "routing": evidence.get("routing"),
    }


@app.get("/")
def product_home() -> FileResponse:
    index = PRODUCT_DIR / "index.html"
    if not index.is_file():
        raise HTTPException(status_code=404, detail="Product UI not packaged")
    return FileResponse(index)


@app.get("/config")
def product_config() -> dict[str, Any]:
    settings=get_settings()
    insights = settings.insights_url.rstrip("/")
    if "/d/" not in insights:
        insights = f"{insights}/d/pra-agent-monitoring/pra-agent-monitoring?orgId=1"
    models = _allowed_models()
    return {
        "insights_url": insights,
        "github_url": settings.github_url,
        "integrate_path": "/docs",
        "model": models[0],
        "models": models,
        "retrieval": retrieval_method(),
        "retrieval_options": list(ALLOWED_RETRIEVAL),
        "ops_configured": bool(settings.ops_password.get_secret_value()),
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "policy-refund-agent","embedding_ready":"yes" if getattr(app.state,'embedding_ready',False) else 'not_ready',"hybrid_ready":"yes" if getattr(app.state,'hybrid_ready',False) else 'not_ready'}


@app.get("/library")
def policy_library() -> dict[str, Any]:
    from app.ingest import load_manifest,load_policies
    manifest=load_manifest()
    index_path=ROOT/"data/semantic_index.json"
    index=json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    ready=bool(index) and all(index.get(k)==manifest.get(k) for k in ("policy_id","policy_version","source_sha256","chunk_version"))
    return {"manifest":manifest,"clauses":load_policies(),"index_ready":ready,
            "index":{k:index.get(k) for k in ("index_version","model","revision","dimension","count")},
            "business_url":get_settings().business_url}


@app.get("/evaluation/latest")
def latest_evaluation() -> dict[str, Any]:
    files=sorted((ROOT/"artifacts/evaluation").glob("*/summary.json"))
    if not files:
        raise HTTPException(404,"尚未生成本地检索评测结果")
    payload=json.loads(files[-1].read_text(encoding="utf-8"))
    return {"run_id":files[-1].parent.name,"summary":payload}


@app.get("/evaluation/rag/latest")
def latest_rag_validation() -> dict[str, Any]:
    """Current full benchmark only; keep historical v1.0 endpoint unchanged."""
    import hashlib
    candidates=[]
    for path in sorted((ROOT/"artifacts/rag_validation").glob("*/summary.json")):
        value=json.loads(path.read_text(encoding="utf-8"))
        if value.get("split")=="all":candidates.append((path,value))
    if not candidates:raise HTTPException(404,"尚未生成当前完整RAG验证记录")
    path,value=candidates[-1]
    current=all((ROOT/name).is_file() and hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==sha for name,sha in value["corpus_sha256"].items())
    return {"run_id":path.parent.name,"corpus_current":current,"summary":value}


@app.get('/evaluation/rag-v2/latest')
def latest_rag_v2() -> dict[str,Any]:
    import hashlib
    files=sorted((ROOT/'artifacts/rag_v2').glob('*/summary.json'));complete=[]
    for path in files:
        value=json.loads(path.read_text(encoding='utf-8'))
        if value.get('split')=='all':complete.append((path,value))
    if not complete:raise HTTPException(404,'尚未生成240题完整检索比较')
    path,value=complete[-1]
    current=all((ROOT/n).is_file() and hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==sha for n,sha in value['corpus_sha256'].items())
    return {'run_id':path.parent.name,'corpus_current':current,'summary':value}


@app.post("/ops/unlock")
def ops_unlock(request: OpsUnlockRequest) -> dict[str, Any]:
    """Shared-password gate for Ops guidance (local URLs only — nothing remote)."""
    expected = get_settings().ops_password.get_secret_value()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Ops password not configured (set PRA_OPS_PASSWORD).",
        )
    provided = request.password.strip()
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid Ops password")
    # Always return fixed local guidance — never echo deployed POSTGRES_HOST
    # (e.g. Neon) even if the shared Ops password is known.
    return {
        "ok": True,
        "note": (
            "Ops stays off the public internet. Use these on the machine "
            "running docker compose (not rendered as public links)."
        ),
        "local": {
            "grafana_ops": "http://localhost:3002",
            "postgres": "localhost:5435",
            "kestra": "http://localhost:8085",
            "compose": "docker compose up -d postgres grafana",
        },
        "insights_admin": (
            "Render Grafana → Sign in (admin) for operator edits; "
            "anonymous Viewer remains public Insights."
        ),
    }


@app.post("/search")
def search_endpoint(request: SearchRequest) -> dict[str, Any]:
    method = _resolve_retrieval(request.method)
    try:
        from app.rag_pipeline import search
        return search(request.query, method=method, num_results=request.num_results,
                               policy_id=request.policy_id, policy_version=request.policy_version,
                               category=request.category, max_context_tokens=request.max_context_tokens,history=request.history_questions)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(503, "Policy index unavailable or version/hash mismatch; inspect local index") from exc


@app.post("/answer")
def answer_endpoint(request: AnswerRequest) -> dict[str, Any]:
    from app.usage_tracking import scope,summary
    with scope("policy_answer_http") as accounting:
        payload=_answer_endpoint(request)
        accounting["outcome"]="degraded" if payload.get("degraded") else "retrieval_only" if not request.use_llm else "completed" if payload.get("citations") else "refused"
        payload["usage_summary"]=summary(accounting)
        return payload

def _answer_endpoint(request: AnswerRequest) -> dict[str, Any]:
    if request.use_tools:
        raise HTTPException(400, "Policy service is policy-only; use_tools must be false")
    method = _resolve_retrieval(request.method)
    model = _resolve_model(request.model)

    if not request.use_llm:
        return _retrieval_only_payload(request, method, model)

    try:
        if request.use_tools:
            from app.agent import answer_with_agent

            result = answer_with_agent(
                request.query,
                num_results=request.num_results,
                model=model,
            )
        else:
            from app.llm import answer_question

            result = answer_question(
                request.query,
                num_results=request.num_results,
                method=method,
                model=model,
                max_context_tokens=request.max_context_tokens,
                history=request.history_questions,
            )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — provider outage must degrade, not 500
        from app.llm import describe_llm_failure

        payload = _retrieval_only_payload(request, method, model)
        payload["use_tools"] = request.use_tools
        payload["degraded"] = True
        payload["degraded_reason"] = describe_llm_failure(exc)
        payload["notice"] = (
            "The assistant could not generate an answer right now. "
            "Showing the matching policy sections instead."
        )
        return payload

    return {
        "query": request.query,
        "search_query": result.search_query,
        "language": result.language,
        "use_llm": True,
        "use_tools": request.use_tools,
        "retrieval": result.retrieval_method,
        "model": result.model,
        "runtime_assets": result.runtime_assets,
        "validation": result.validation,
        "answer": result.answer,
        "citations": result.citations,
        "retrieved_evidence": result.retrieved_evidence,
        "evidence_complete": result.evidence_complete,
        "degraded": result.retrieval_diagnostics.get('retrieval_status',{}).get('degraded',False),
        "retrieval_status": result.retrieval_diagnostics.get('retrieval_status'),
        "latency_s": round(result.elapsed_time, 3),
        "log_id": result.log_id,
        "tokens": {
            "prompt": result.prompt_tokens,
            "completion": result.completion_tokens,
            "total": result.total_tokens,
        },
    }


@app.get("/knowledge/library")
def service_knowledge_library():
    from app.knowledge import manifest,documents,POINTER
    return {"manifest":manifest(),"clauses":documents(),"index":json.loads(POINTER.read_text(encoding="utf-8")),"execution_available":False}


from .source_quality import SourceConflict
@app.exception_handler(SourceConflict)
async def source_conflict_response(request,exc):
    from fastapi.responses import JSONResponse
    return JSONResponse({'error':'knowledge_source_conflict','validation':exc.details,'answer':None,'citations':[]},status_code=503)


@app.get('/evaluation/field/latest')
def field_evaluation():
    paths=sorted((ROOT/'artifacts/rag_field').glob('*/summary.json'))
    if not paths:raise HTTPException(404,'Independent-question evaluation has not run')
    value=json.loads(paths[-1].read_text(encoding='utf-8'))
    from app.ingest import load_manifest
    return {**value,'run_id':paths[-1].parent.name,'corpus_current':value['policy']==load_manifest()}


@app.get('/rag/field-evaluation',response_class=HTMLResponse)
def field_evaluation_page():
    return HTMLResponse((PRODUCT_DIR/'field-evaluation.html').read_text(encoding='utf-8'))


@app.post("/knowledge/search")
def service_knowledge_search(request:SearchRequest):
    from app.knowledge import search_evidence
    try:
        return search_evidence(request.query,method=_resolve_retrieval(request.method),num_results=request.num_results,max_characters=request.max_context_tokens)
    except (ValueError,FileNotFoundError) as exc:
        raise HTTPException(503,"Service knowledge unavailable or source/index mismatch") from exc


@app.post("/feedback")
def feedback_endpoint(request: FeedbackRequest) -> dict[str, Any]:
    if request.feedback not in (1, -1):
        raise HTTPException(status_code=400, detail="feedback must be +1 or -1")
    from app.database import save_feedback

    ok = save_feedback(
        log_id=request.log_id,
        feedback=request.feedback,
        comment=request.comment,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="log_id not found or DB unavailable")
    return {"ok": True, "log_id": request.log_id, "feedback": request.feedback}
