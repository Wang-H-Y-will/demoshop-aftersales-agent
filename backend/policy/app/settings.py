"""Typed runtime settings; dotenv is non-secret compatibility input only."""
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from pydantic import BaseModel,ConfigDict,Field,SecretStr,field_validator,model_validator
from dotenv import dotenv_values
from .configuration import build_settings,snapshot

ROOT=Path(__file__).resolve().parents[1]
CONFIG_PATH=ROOT/"config/runtime.json"

def http_url(value):
    try:
        p=urlsplit(value)
        if p.scheme not in {"http","https"} or not p.hostname or p.username is not None or p.password is not None or p.query or p.fragment:raise ValueError()
        _=p.port
    except (ValueError,TypeError):raise ValueError("HTTP address must not contain credentials, query or fragment") from None
    return value.rstrip("/")

class Settings(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True,hide_input_in_errors=True)
    schema_version:Literal[1]=1
    llm_model:str=Field(default="deepseek-flash",min_length=1,max_length=100)
    llm_base_url:str="https://api.deepseek.com"
    llm_timeout_seconds:float=Field(default=90,gt=0,le=120)
    llm_attempts:int=Field(default=4,ge=1,le=4)
    llm_retry_backoff_budget_seconds:float=Field(default=8,ge=0,le=30)
    llm_temperature:float=Field(default=.2,ge=0,le=2)
    llm_api_key:SecretStr=Field(default=SecretStr(""),exclude=True,repr=False)
    port:int=Field(default=8001,ge=1,le=65535)
    retrieval:Literal["semantic","semantic_hybrid","keyword","vector","hybrid","bm25_semantic"]="vector"
    bm25_k1:float=Field(default=1.5,ge=1.2,le=2.)
    bm25_b:float=Field(default=.75,ge=.5,le=.8)
    bm25_candidate_pool:int=Field(default=15,ge=5,le=50)
    lexical_backend:Literal['bm25','minsearch']='bm25'
    query_rewrite_enabled:bool=False
    chunk_max_chars:int=Field(default=600,ge=100,le=4000)
    chunk_min_chars:int=Field(default=120,ge=0,le=1000)
    chunk_overlap_chars:int=Field(default=80,ge=0,le=500)
    chunk_neighbor_context:int=Field(default=1,ge=0,le=3)
    chunk_long_chars:int=Field(default=800,ge=100,le=8000)
    chunk_tiny_chars:int=Field(default=60,ge=0,le=1000)
    gate_enabled:bool=True
    gate_eval_path:str='rag_regression_240_v1_3_1.json'
    gate_num_results:int=Field(default=5,ge=5,le=20)
    gate_max_hit5_drop:float=Field(default=.03,ge=0,le=.1)
    gate_max_mrr_drop:float=Field(default=.03,ge=0,le=.1)
    gate_baseline_path:str='retrieval_baseline.json'
    # User explicitly enabled lexical reranking on 2026-11-12 despite decline.
    rerank_enabled:bool=True
    rerank_model:str=''
    rerank_revision:str=''
    rerank_model_dir:str=''
    rerank_candidate_pool:int=Field(default=12,ge=5,le=50)
    rerank_top_k:int=Field(default=5,ge=1,le=20)
    pii_scan_enabled:bool=True
    pii_policy:Literal['mask','tag','reject']='mask'
    pii_mask_keep:int=Field(default=1,ge=0,le=2)
    semantic_min_support:float=Field(default=.62,ge=0,le=1)
    lexical_min_support:float=Field(default=.08,ge=0,le=1)
    search_section_boost:float=Field(default=4,gt=0,le=20)
    search_keywords_boost:float=Field(default=2.5,gt=0,le=20)
    search_text_boost:float=Field(default=.8,gt=0,le=20)
    logging_enabled:bool=False
    use_pgvector:bool=False
    business_url:str="http://127.0.0.1:8000"
    cors_origins:list[str]=Field(default_factory=lambda:["*"])
    allowed_models:list[str]=Field(default_factory=list)
    insights_url:str="https://policy-refund-agent-grafana.onrender.com"
    github_url:str="https://github.com/zakard114/policy-refund-agent"
    ops_password:SecretStr=Field(default=SecretStr(""),exclude=True,repr=False)
    postgres_host:str="localhost"
    postgres_port:int=Field(default=5435,ge=1,le=65535)
    postgres_db:str="policy_refund_agent"
    postgres_user:str="pra"
    postgres_sslmode:Literal["disable","allow","prefer","require","verify-ca","verify-full"]="disable"
    postgres_password:SecretStr=Field(default=SecretStr(""),exclude=True,repr=False)
    _urls=field_validator("llm_base_url","business_url")(http_url)

    @model_validator(mode='after')
    def chunk_sizes(self):
        if not self.chunk_tiny_chars<=self.chunk_min_chars<=self.chunk_max_chars<=self.chunk_long_chars or self.chunk_overlap_chars>=self.chunk_max_chars:
            raise ValueError('Inconsistent chunk thresholds')
        if self.rerank_top_k>self.rerank_candidate_pool:raise ValueError('Rerank final K exceeds candidate pool')
        for value in (self.gate_eval_path,self.gate_baseline_path):
            if Path(value).is_absolute() or '..' in Path(value).parts:raise ValueError('Evaluation paths must stay in the data directory')
        return self

    @field_validator("logging_enabled","use_pgvector","query_rewrite_enabled","gate_enabled","rerank_enabled","pii_scan_enabled",mode="before")
    @classmethod
    def bool_value(cls,v):
        if isinstance(v,bool):return v
        if isinstance(v,str) and v.lower() in {"true","false"}:return v.lower()=="true"
        raise ValueError("Use true or false")

    @field_validator("allowed_models","cors_origins",mode="before")
    @classmethod
    def list_value(cls,v):return [i.strip() for i in v.split(",") if i.strip()] if isinstance(v,str) else v

ALIASES={"query_rewrite_enabled":("PRA_QUERY_REWRITE_ENABLED",),"llm_model":("DEEPSEEK_MODEL","LLM_MODEL","OPENAI_MODEL"),"llm_base_url":("DEEPSEEK_BASE_URL","OPENAI_BASE_URL","LLM_BASE_URL"),"llm_api_key":("DEEPSEEK_API_KEY","OPENAI_API_KEY","LLM_API_KEY"),"llm_timeout_seconds":("LLM_TIMEOUT_SECONDS",),"llm_attempts":("PRA_LLM_ATTEMPTS",),"llm_retry_backoff_budget_seconds":("PRA_LLM_RETRY_BACKOFF_BUDGET_SECONDS",),"llm_temperature":("PRA_LLM_TEMPERATURE",),"port":("PORT",),"retrieval":("PRA_RETRIEVAL_METHOD",),"semantic_min_support":("PRA_SEMANTIC_MIN_SUPPORT",),"lexical_min_support":("PRA_LEXICAL_MIN_SUPPORT",),"search_section_boost":("PRA_SEARCH_SECTION_BOOST",),"search_keywords_boost":("PRA_SEARCH_KEYWORDS_BOOST",),"search_text_boost":("PRA_SEARCH_TEXT_BOOST",),"logging_enabled":("PRA_LOGGING_ENABLED",),"use_pgvector":("PRA_USE_PGVECTOR",),"business_url":("BUSINESS_SERVICE_URL",),"cors_origins":("PRA_CORS_ORIGINS",),"allowed_models":("PRA_ALLOWED_MODELS",),"insights_url":("PRA_INSIGHTS_URL",),"github_url":("PRA_GITHUB_URL",),"ops_password":("PRA_OPS_PASSWORD",),"postgres_host":("POSTGRES_HOST",),"postgres_port":("POSTGRES_PORT",),"postgres_db":("POSTGRES_DB",),"postgres_user":("POSTGRES_USER",),"postgres_sslmode":("POSTGRES_SSLMODE",),"postgres_password":("POSTGRES_PASSWORD",)}


ALIASES.update({k:('PRA_'+k.upper(),) for k in Settings.model_fields if k.startswith(('chunk_','gate_','rerank_','pii_'))})
ALIASES.update({k:('PRA_'+k.upper(),) for k in ('bm25_k1','bm25_b','bm25_candidate_pool','lexical_backend')})

@lru_cache(maxsize=4)
def local_env(path):
    values=dotenv_values(path,interpolate=False) if path.is_file() else {}
    allowed={n for field,names in ALIASES.items() if not Settings.model_fields[field].exclude for n in names}
    return {k:v for k,v in values.items() if k in allowed}

def get_settings(*,environ=None,path=CONFIG_PATH,dotenv_path=ROOT/".env"):
    return build_settings(Settings,path,ALIASES,environ=environ,secondary=local_env(dotenv_path))

def diagnostics():return snapshot(get_settings())
