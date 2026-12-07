"""Persistent, non-secret local settings shared by service and operator entrypoints."""
import json
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CONFIG_PATH=ROOT/"data/local_runtime.json"


def configured_database_url():
    private=ROOT/"data/.postgres.local.json"
    if private.is_file():
        value=json.loads(private.read_text(encoding="utf-8"))
        if not value['business_url'].startswith('postgresql+psycopg://'):raise ValueError('Invalid PostgreSQL config')
        return value['business_url']
    from .settings import local_settings
    settings=local_settings(CONFIG_PATH)
    path=Path(settings.database_path)
    if not path.is_absolute():
        path=ROOT/path
    return "sqlite:///"+path.resolve().as_posix()


def database_url():
    """Explicit environment overrides remain available for isolated tests."""
    return os.getenv("DBOS_DATABASE_URL","").strip() or configured_database_url()
