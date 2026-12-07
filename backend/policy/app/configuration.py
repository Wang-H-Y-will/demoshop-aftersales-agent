"""Validated file + explicit-environment layering without leaking input values."""
from functools import lru_cache
import hashlib
import json
import os
from pydantic import ValidationError


class ConfigurationError(ValueError):
    pass


def _unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ConfigurationError("Duplicate configuration field")
        result[k]=v
    return result


@lru_cache(maxsize=8)
def read_json(path):
    try:
        value=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=_unique)
        if not isinstance(value,dict):raise ValueError()
        return value
    except (OSError,ValueError,TypeError):
        raise ConfigurationError("Invalid or missing configuration file") from None


def build_settings(model,path,aliases,*,environ=None,secondary=None):
    env=os.environ if environ is None else environ;secondary=secondary or {}
    values=dict(read_json(path));fields=model.model_fields
    if set(values)-set(fields) or any(fields[k].exclude for k in values):
        raise ConfigurationError("Unknown or secret field in non-secret configuration")
    for field,names in aliases.items():
        # All explicit aliases outrank .env values, including different spellings.
        value=next((env[n].strip() for n in names if isinstance(env.get(n),str) and env[n].strip()),None)
        if value is None and not fields[field].exclude:
            value=next((secondary[n].strip() for n in names if isinstance(secondary.get(n),str) and secondary[n].strip()),None)
        if value is not None:values[field]=value
    try:return model.model_validate(values)
    except ValidationError as exc:
        names=sorted({str(e["loc"][0]) if e["loc"] else "settings_consistency" for e in exc.errors(include_input=False)})
        raise ConfigurationError("Invalid configuration fields: "+", ".join(names)) from None


def snapshot(settings):
    # Secret fields and potentially credential-bearing database URLs are excluded.
    value=settings.model_dump(mode="json")
    return {"schema_version":1,"values":value,"sha256":hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()}
