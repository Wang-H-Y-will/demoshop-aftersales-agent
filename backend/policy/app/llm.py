"""Configured DeepSeek/OpenAI-compatible client and versioned policy RAG prompts."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field

from openai import OpenAI

import app.env_paths  # noqa: F401
from app.config import get_model_name, load_app_env, retrieval_method
from app.hybrid import retrieve
from app.settings import get_settings,diagnostics
from app.prompt_registry import registry
import hashlib
from app.call_accounting import Attempt,usage_of
from app.usage_tracking import scope,summary

SUPPORT_SYSTEM_PROMPT = registry().get("refund_answer").text

_client: OpenAI | None = None

# Client errors that can never succeed on retry (auth, quota/billing, routing).
NON_RETRYABLE_STATUS = frozenset({400, 401, 402, 403, 404, 422})
# Transient conditions worth another attempt.
RETRYABLE_STATUS = frozenset({408, 409, 429})
_TRANSIENT_NAME_HINTS = (
    "RateLimit",
    "APIConnection",
    "APITimeout",
    "ConnectError",
    "ReadTimeout",
    "Timeout",
    "InternalServerError",
)


@dataclass
class ChatResult:
    answer: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    elapsed_time: float = 0.0
    language: str = "English"
    search_query: str = ""
    retrieval_method: str = ""
    log_id: int | None = None
    citations: list[dict] = field(default_factory=list)
    retrieved_evidence: list[dict] = field(default_factory=list)
    evidence_complete: bool = False
    runtime_assets: dict = field(default_factory=dict)
    usage_summary: dict = field(default_factory=dict)
    validation: dict = field(default_factory=dict)
    retrieval_diagnostics: dict = field(default_factory=dict)


def get_llm_client() -> OpenAI:
    global _client
    if _client is None:
        settings=get_settings()
        api_key=settings.llm_api_key.get_secret_value()
        base_url=settings.llm_base_url
        if not api_key:
            raise RuntimeError(
                "Missing compatible LLM API key. Set DEEPSEEK_API_KEY "
                "in the Windows environment, then restart the app."
            )
        kwargs: dict = {"api_key": api_key, "timeout": settings.llm_timeout_seconds,"max_retries":0}
        if base_url:
            kwargs["base_url"] = base_url
        elif api_key == "ollama":
            # Avoid silent fall-through to api.openai.com with a placeholder key.
            raise RuntimeError(
                "OPENAI_API_KEY is 'ollama' but OPENAI_BASE_URL / LLM_BASE_URL is unset. "
                "For Groq set PRA_LLM_BACKEND=groq and GROQ_*; "
                "for Ollama set OLLAMA_BASE_URL (e.g. http://host.docker.internal:11434/v1)."
            )
        _client = OpenAI(**kwargs)
    return _client


def get_model() -> str:
    return get_model_name()


def llm_status_code(exc: BaseException) -> int | None:
    """HTTP status behind an SDK exception, if it exposes one."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def is_retryable_error(exc: BaseException) -> bool:
    status = llm_status_code(exc)
    if status is not None:
        if status in NON_RETRYABLE_STATUS:
            return False
        return status in RETRYABLE_STATUS or status >= 500
    name = type(exc).__name__
    return any(hint in name for hint in _TRANSIENT_NAME_HINTS)


def describe_llm_failure(exc: BaseException) -> str:
    """Short, user-safe reason — never includes keys, URLs, or stack traces."""
    status = llm_status_code(exc)
    if status in (401, 403):
        return "The language model provider rejected the request (authentication)."
    if status == 402:
        return (
            "The language model provider reports unavailable quota or billing. "
            "Please check the configured account; no refill time is assumed."
        )
    if status == 429:
        return (
            "The language model provider is rate limiting requests. "
            "Please try again in a moment."
        )
    if status is not None and status >= 500:
        return "The language model provider is currently unavailable."
    if status == 404:
        return "The configured language model is not available from the provider."
    return "The language model is temporarily unavailable."


def chat(
    system: str,
    user: str,
    *,
    model: str | None = None,
    temperature: float | None = None,
    max_retries: int | None = None,
    retry_budget_s: float | None = None,
    call_path: str = "policy_generation",
) -> ChatResult:
    with scope("policy_model_chat") as accounting:
        result=_chat(system,user,model=model,temperature=temperature,max_retries=max_retries,retry_budget_s=retry_budget_s,call_path=call_path)
        result.usage_summary=summary(accounting)
        known=result.usage_summary["known_tokens"]
        complete=result.usage_summary["usage_state"]=="reported"
        result.prompt_tokens=known["input_tokens"] if complete else None
        result.completion_tokens=known["output_tokens"] if complete else None
        result.total_tokens=known["total_tokens"] if complete else None
        return result

def _chat(system,user,*,model=None,temperature=None,max_retries=None,retry_budget_s=None,call_path="policy_generation"):
    settings=get_settings()
    temperature=settings.llm_temperature if temperature is None else temperature
    max_retries=settings.llm_attempts if max_retries is None else max_retries
    retry_budget_s=settings.llm_retry_backoff_budget_seconds if retry_budget_s is None else retry_budget_s
    setup=Attempt("policy_client_setup","control")
    try:client=get_llm_client();setup.finish()
    except Exception as exc:setup.finish(status="failed",error_code=type(exc).__name__);raise
    model_name = model or get_model()
    start = time.perf_counter()
    response = None
    for attempt in range(max_retries):
        measured=Attempt(call_path,model=model_name,attempt=attempt+1,actual_system_sha256=hashlib.sha256(system.encode()).hexdigest())
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
            )
            measured.finish(response)
            break
        except Exception as exc:  # noqa: BLE001 — retry transient API/network errors
            measured.finish(exc,status="failed",error_code=type(exc).__name__)
            if not is_retryable_error(exc) or attempt == max_retries - 1:
                raise
            delay = min(2.0 ** attempt, 4.0)
            if (time.perf_counter() - start) + delay > retry_budget_s:
                raise
            time.sleep(delay)
    if response is None:  # pragma: no cover
        raise RuntimeError("LLM chat failed without response")
    elapsed = time.perf_counter() - start
    usage = usage_of(response)
    answer = (response.choices[0].message.content or "").strip()
    return ChatResult(
        answer=answer,
        model=model_name,
        prompt_tokens=usage["input_tokens"],
        completion_tokens=usage["output_tokens"],
        total_tokens=usage["total_tokens"],
        runtime_assets={"config_sha256":diagnostics()["sha256"],"prompts":registry().snapshot(),"actual_system_sha256":hashlib.sha256(system.encode()).hexdigest()},
        elapsed_time=elapsed,
    )


def format_context(results: list[dict]) -> str:
    """Join minsearch hits into one context block for the LLM."""
    if not results:
        return "(No matching policy sections found.)"

    blocks: list[str] = []
    for i, doc in enumerate(results, 1):
        section = doc.get("section", "Unknown section")
        body = (doc.get("text") or "").strip()
        blocks.append(f"[{i}] {section}\n{body}")
    return "\n\n".join(blocks)


def answer_question(question: str, *, num_results: int = 3, system: str | None = None,
                    method: str | None = None, model: str | None = None,
                    max_context_tokens: int = 12000, history=()) -> ChatResult:
    with scope("policy_answer") as accounting:
        result=_answer_question(question,num_results=num_results,system=system,method=method,model=model,max_context_tokens=max_context_tokens,history=history)
        accounting["outcome"]="completed" if result.citations else "needs_clarification" if result.validation.get('reason')=='needs_clarification' else "refused"
        accounting['db'].update_task('local',accounting['task_id'],accounting['outcome'],validation=result.validation,retrieval={'route':result.retrieval_diagnostics.get('routing',{}).get('route'),'raw_clause_ids':[d['clause_id'] for d in result.retrieval_diagnostics.get('retrieval_trace',[])]})
        result.usage_summary=summary(accounting)
        if result.usage_summary["model_attempts"]==0:result.prompt_tokens=result.completion_tokens=result.total_tokens=0
        elif result.usage_summary['usage_state']=='reported':
            known=result.usage_summary['known_tokens'];result.prompt_tokens=known['input_tokens'];result.completion_tokens=known['output_tokens'];result.total_tokens=known['total_tokens']
        else:result.prompt_tokens=result.completion_tokens=result.total_tokens=None
        return result

def _answer_question(question,*,num_results=3,system=None,method=None,model=None,max_context_tokens=12000,history=()):
    from app.rag_answer import answer
    return answer(question,num_results=num_results,system=system,method=method,model=model,max_context_tokens=max_context_tokens,history=history)


def answer_service_question(question,prepared,*,method,model,num_results,max_context_tokens):
    return _answer_question(question,method=method,model=model,num_results=num_results,max_context_tokens=max_context_tokens)


def _maybe_log(result: ChatResult, user_question: str) -> ChatResult:
    # Module 5-2: persist metrics (never raises — DB outage must not break Q&A)
    try:
        from app.database import log_conversation

        result.log_id = log_conversation(
            user_question=user_question,
            agent_answer=result.answer,
            latency_ms=int(result.elapsed_time * 1000),
            used_citations=result.citations,
            background=False,
        )
    except Exception:  # noqa: BLE001
        result.log_id = None
    return result


if __name__ == "__main__":
    query = "How can I get a refund?"
    result = answer_question(query)
    print(f"question: {query}")
    print(f"model: {result.model}")
    print(f"tokens: {result.prompt_tokens}+{result.completion_tokens} ({result.elapsed_time:.2f}s)")
    print(f"\nanswer:\n{result.answer}")
