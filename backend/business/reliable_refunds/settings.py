"""Business operational settings; reviewed refund rules stay in their authority."""
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from pydantic import BaseModel,ConfigDict,Field,SecretStr,field_validator,model_validator
from .configuration import build_settings,snapshot,read_json,ConfigurationError

ROOT=Path(__file__).resolve().parents[1]
CONFIG_PATH=ROOT/"config/runtime.json"


def http_url(value):
    try:
        parsed=urlsplit(value)
        if parsed.scheme not in {"http","https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:raise ValueError()
        _=parsed.port
    except (ValueError,TypeError):raise ValueError("HTTP address without credentials, query or fragment required") from None
    return value.rstrip("/")


class Settings(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True,hide_input_in_errors=True)
    schema_version:Literal[1]=1
    llm_model:str=Field(default="deepseek-flash",min_length=1,max_length=100)
    llm_base_url:str="https://api.deepseek.com"
    llm_timeout_seconds:float=Field(default=30,gt=0,le=120)
    llm_max_retries:Literal[0]=0
    llm_api_key:SecretStr=Field(default=SecretStr(""),exclude=True,repr=False)
    port:int=Field(default=8000,ge=1,le=65535)
    staff_port:int=Field(default=8002,ge=1,le=65535)
    policy_url:str="http://127.0.0.1:8001"
    policy_retrieval:Literal["semantic","semantic_hybrid","keyword","vector","hybrid","bm25_semantic"]="vector"
    service_retrieval:Literal["semantic","semantic_hybrid","keyword","vector","hybrid","bm25_semantic"]="vector"
    policy_timeout_seconds:float=Field(default=5,gt=0,le=30)
    policy_connect_timeout_seconds:float=Field(default=2,gt=0,le=15)
    policy_retry_deadline_seconds:float=Field(default=12,gt=0,le=60)
    policy_attempts:int=Field(default=2,ge=1,le=2)
    library_timeout_seconds:float=Field(default=8,gt=0,le=30)
    service_timeout_seconds:float=Field(default=8,gt=0,le=30)
    max_model_rounds:int=Field(default=4,ge=1,le=8)
    max_tool_calls:int=Field(default=8,ge=1,le=16)
    max_write_calls:Literal[1]=1
    history_char_budget:int=Field(default=24000,ge=1000,le=96000)
    evidence_char_budget:int=Field(default=12000,ge=1,le=24000)
    service_evidence_char_budget:int=Field(default=8000,ge=1,le=24000)
    input_char_budget:int=Field(default=48000,ge=1000,le=192000)
    output_char_reserve:int=Field(default=8000,ge=0,le=64000)
    input_char_margin:int=Field(default=4000,ge=0,le=32000)
    intent_model_fallback:bool=True
    intent_review_policy:Literal["selective","all"]="selective"
    intent_max_output_tokens:int=Field(default=128,ge=64,le=512)
    generation_mode:Literal["real","simulated"]="real"
    intent_min_score:float=Field(default=.6,ge=0,le=1)
    refund_tools_enabled:bool=False
    identity_header_enabled:bool=False
    demo_user_id:str=Field(default="U001",pattern=r"^[A-Za-z0-9_-]{1,64}$")
    attachment_max_bytes:int=Field(default=20*1024*1024,ge=1024,le=20*1024*1024)
    attachment_max_per_order:int=Field(default=10,ge=1,le=20)
    attachment_order_max_bytes:int=Field(default=100*1024*1024,ge=1024,le=200*1024*1024)
    attachment_owner_max_bytes:int=Field(default=200*1024*1024,ge=1024,le=500*1024*1024)
    trace_directory:str="artifacts/agent_logs"
    trace_max_bytes:int=Field(default=5000000,ge=1000,le=50000000)
    trace_backups:int=Field(default=5,ge=1,le=10)
    _urls=field_validator("llm_base_url","policy_url")(http_url)

    @field_validator("refund_tools_enabled","identity_header_enabled","intent_model_fallback",mode="before")
    @classmethod
    def bool_value(cls,value):
        if isinstance(value,bool):return value
        if isinstance(value,str) and value.lower() in {"true","false"}:return value.lower()=="true"
        raise ValueError("Use true or false")

    @model_validator(mode="after")
    def coherent(self):
        if self.port==self.staff_port:raise ValueError("Ports must differ")
        if self.input_char_budget<=self.output_char_reserve+self.input_char_margin:raise ValueError("No input allocation remains")
        if self.policy_connect_timeout_seconds>self.policy_timeout_seconds:raise ValueError("Connect timeout exceeds total timeout")
        return self


ALIASES={
 "llm_model":("DEEPSEEK_MODEL","LLM_MODEL","OPENAI_MODEL"),"llm_base_url":("DEEPSEEK_BASE_URL","OPENAI_BASE_URL","LLM_BASE_URL"),"llm_api_key":("DEEPSEEK_API_KEY","OPENAI_API_KEY","LLM_API_KEY"),
 "llm_timeout_seconds":("LLM_TIMEOUT_SECONDS",),"llm_max_retries":("LLM_MAX_RETRIES",),"port":("PORT",),"staff_port":("STAFF_PORT",),"policy_url":("POLICY_SERVICE_URL",),"policy_retrieval":("POLICY_RETRIEVAL_METHOD",),
 "policy_timeout_seconds":("POLICY_TIMEOUT_SECONDS",),"policy_connect_timeout_seconds":("POLICY_CONNECT_TIMEOUT_SECONDS",),"policy_attempts":("POLICY_READ_ATTEMPTS",),
 "service_retrieval":("SERVICE_RETRIEVAL_METHOD",),
 "max_model_rounds":("AGENT_MAX_MODEL_ROUNDS",),"max_tool_calls":("AGENT_MAX_TOOL_CALLS",),"history_char_budget":("AGENT_HISTORY_CHAR_BUDGET",),
 "input_char_budget":("MODEL_INPUT_CHAR_BUDGET",),"output_char_reserve":("MODEL_OUTPUT_CHAR_RESERVE",),"input_char_margin":("MODEL_INPUT_CHAR_MARGIN",),
 "intent_model_fallback":("AGENT_INTENT_MODEL_FALLBACK",),"intent_review_policy":("AGENT_INTENT_REVIEW_POLICY",),"generation_mode":("AGENT_GENERATION_MODE",),"intent_min_score":("AGENT_INTENT_MIN_SCORE",),"refund_tools_enabled":("ENABLE_REFUND_TOOLS",),"identity_header_enabled":("DEMO_ALLOW_IDENTITY_HEADER",),"demo_user_id":("DEMO_USER_ID",),"trace_directory":("AGENT_LOG_DIR",)
}


def get_settings(*,environ=None,path=CONFIG_PATH):
    return build_settings(Settings,path,ALIASES,environ=environ)


def diagnostics():return snapshot(get_settings())


class StaffSettings(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True)
    enabled:bool=False
    staff_id:str="STAFF001"
    staff_label:str="客服演示员"
    session_hours:int=Field(default=8,ge=1,le=12)


class LocalSettings(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True)
    database_path:str=Field(min_length=1)
    staff_demo:StaffSettings=Field(default_factory=StaffSettings)


def local_settings(path):
    try:return LocalSettings.model_validate(read_json(path))
    except ValueError:raise ConfigurationError("Invalid local database/staff configuration") from None
