"""One authoritative JSON pointer publishes both semantic libraries together."""
import json
from contextvars import ContextVar
from contextlib import contextmanager
from .config import DATA_DIR

_candidate = ContextVar('candidate_index_bundle',default=None)

@contextmanager
def candidate_bundle(policy,knowledge):
    token=_candidate.set({'policy':policy,'knowledge':knowledge})
    try:yield
    finally:_candidate.reset(token)

def read_pointer(kind,fallback):
    candidate=_candidate.get()
    if candidate is not None:return candidate[kind]
    # Explicit isolated pointer overrides used by integration tests remain local.
    if fallback.parent.resolve()!=DATA_DIR.resolve():return json.loads(fallback.read_text(encoding='utf-8'))
    bundle=DATA_DIR/'index_manifest.json'
    if bundle.exists():
        value=json.loads(bundle.read_text(encoding='utf-8'))
        if value.get('schema_version')==2:
            if value.get('status')!='ok':raise ValueError('No verified active index generation')
            return value[kind+'_index']
    return json.loads(fallback.read_text(encoding='utf-8'))
