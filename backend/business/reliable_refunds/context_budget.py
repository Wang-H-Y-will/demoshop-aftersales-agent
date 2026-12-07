"""Configurable conservative input allocation, separate from actual provider usage."""
import json
import os
from .history import size
from .settings import get_settings


def evidence_budget(messages, tool_schemas, *, system_characters=1600):
    # Limits are deployment input budgets, NOT claimed DeepSeek window sizes.
    settings=get_settings()
    total=settings.input_char_budget
    output=settings.output_char_reserve
    margin=settings.input_char_margin
    used=size(messages)+len(json.dumps(tool_schemas,ensure_ascii=False))+system_characters
    return max(0,min(settings.evidence_char_budget,total-output-margin-used))
