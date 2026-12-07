"""Versioned DemoShop clauses; complete parent clauses remain evidence."""
from __future__ import annotations
import hashlib
import json
import re
from app.config import DATA_DIR, POLICY_PATH

def load_manifest() -> dict:
    manifest = json.loads((DATA_DIR / "policy_manifest.json").read_text(encoding="utf-8"))
    if hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest() != manifest["source_sha256"]:
        raise ValueError("Policy source hash differs from reviewed manifest; review required")
    return manifest

def load_policies() -> list[dict]:
    manifest = load_manifest()
    from .parsers import parse_file
    text = parse_file(POLICY_PATH).body
    result = []
    for match in re.finditer(r"^## (POL-\d{3})[：:]([^\n]+)\n(.*?)(?=^## |\Z)", text, re.M | re.S):
        clause_id, title, body = match.groups()
        result.append({"id": f"{manifest['policy_id']}:{manifest['policy_version']}:{clause_id}",
                       "section": f"{clause_id}：{title.strip()}", "clause_id": clause_id,
                       "text": body.strip().rstrip("-\n "), "keywords": title.strip(),
                       "source": manifest["source"], "policy_id": manifest["policy_id"],
                       "policy_version": manifest["policy_version"], "effective_from": manifest["effective_from"],
                       "source_sha256": manifest["source_sha256"], "chunk_version": manifest["chunk_version"],
                       "category": "electronics" if clause_id == "POL-004" else "all"})
    expected=set(manifest.get('clause_ids',[f'POL-{i:03}' for i in range(1,9)]))
    if {d['clause_id'] for d in result}!=expected or len(result)!=len(expected):
        raise ValueError("Policy clause inventory differs from reviewed manifest")
    return result

def load_chunks() -> list[dict]:
    """H3 chunks avoid silent truncation; evidence expands to full parents."""
    from .chunking import chunks_for_parent
    return [chunk for parent in load_policies() for chunk in chunks_for_parent(parent,version='pol-h3-v2')]
