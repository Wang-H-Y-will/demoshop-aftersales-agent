"""Project-local caches; environment credentials stay in environment."""
from pathlib import Path
import os
ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT
WORKSPACE_CACHE = ROOT / ".cache"
SHARED_LLM_ENV = ROOT / ".unused_shared_env"
def find_workspace_root(start=ROOT):
    return start
def apply_e_drive_env():
    for key, value in {"HF_HOME": ROOT / ".cache/huggingface", "HF_HUB_CACHE": ROOT / ".cache/huggingface/hub",
                       "UV_CACHE_DIR": ROOT / ".cache/uv", "PIP_CACHE_DIR": ROOT / ".cache/pip"}.items():
        Path(value).mkdir(parents=True, exist_ok=True)
        os.environ.setdefault(key, str(value))
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
apply_e_drive_env()
