"""Compatibility functions backed by typed settings; credentials are not copied."""
from app.env_paths import ROOT
from app.settings import get_settings
DATA_DIR=ROOT/"data"
POLICY_PATH=DATA_DIR/"refund_policy.md"
EVAL_PATH=DATA_DIR/"eval_data.json"
def load_app_env():
    """Validate file/.env inputs without changing process environment."""
    get_settings()
def get_model_name():return get_settings().llm_model
def search_boost():
    s=get_settings()
    return {"section":s.search_section_boost,"keywords":s.search_keywords_boost,"text":s.search_text_boost}
def retrieval_method():return get_settings().retrieval
