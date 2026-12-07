"""Reviewed explicit noun-phrase aliases; never infer user/order facts."""
from functools import lru_cache
import hashlib,json,re
from .config import DATA_DIR

def synonyms_hash():return hashlib.sha256((DATA_DIR/'synonyms.json').read_bytes()).hexdigest()

@lru_cache(maxsize=4)
def _load(signature):
    value=json.loads((DATA_DIR/'synonyms.json').read_text(encoding='utf-8'));seen={};canon=set()
    for row in value['entries']:
        canonical=row['canonical']
        if not canonical or canonical in canon:raise ValueError('Duplicate synonym canonical')
        canon.add(canonical)
        for alias in row['aliases']:
            if not alias or alias in seen:raise ValueError('Conflicting synonym aliases')
            if any(re.search(r'\d|不|没|未|取消|撤回',v) for v in (alias,canonical)):raise ValueError('Protected facts/negations cannot be synonym rules')
            seen[alias]=canonical
    if set(seen)&canon:raise ValueError('Synonym rules must be idempotent')
    return seen

def load_synonyms():
    signature=synonyms_hash()
    for name in ('policy_manifest.json','knowledge_manifest.json'):
        manifest=json.loads((DATA_DIR/name).read_text(encoding='utf-8'))
        if manifest.get('normalization_sha256')!=signature:raise ValueError('Unreviewed synonym table')
    return _load(signature)

def normalize_terms(text,*,side='query'):
    if side not in ('query','document'):raise ValueError('Invalid normalization side')
    aliases=load_synonyms()
    if not aliases:return text
    pattern='|'.join(re.escape(k) for k in sorted(aliases,key=lambda v:-len(v)))
    return re.sub(pattern,lambda m:aliases[m[0]],text)
