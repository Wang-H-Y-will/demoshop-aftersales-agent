"""Rebuild the policy search index and write a verification manifest.

Used by Kestra flow ``flows/ingest_policy.yaml`` (K-2) and for local smoke checks::

    uv run --no-sync python -m app.rebuild_index
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from app.config import DATA_DIR, POLICY_PATH, retrieval_method
from app.hybrid import rebuild_vector_index, retrieve
from app.ingest import load_policies
from app.search import build_index

MANIFEST_PATH = DATA_DIR / "index_manifest.json"


def _policy_sha256() -> str:
    return hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest()


from .managed_ingest import rebuild


def main() -> None:
    import argparse
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--incremental',action='store_true')
    mode.add_argument('--full',action='store_true')
    parser.add_argument('--accept-baseline',action='store_true')
    parser.add_argument('--no-gate',action='store_true')
    args=parser.parse_args()
    from .managed_ingest import rebuild as managed_rebuild
    manifest = managed_rebuild(incremental=not args.full,accept_baseline=args.accept_baseline,no_gate=args.no_gate)
    print(f"status={manifest['status']}")
    print(f"sections={manifest['section_count']}")
    print(f"vector_chunks={manifest['vector_chunks']}")
    print(f"retrieval={manifest['retrieval_method']} used={manifest['smoke_retrieval_used']}")
    if manifest.get("vector_error"):
        print(f"vector_error={manifest['vector_error']}")
    print(f"policy_sha256={manifest['policy_sha256'][:12]}…")
    print(f"manifest={MANIFEST_PATH}")
    for i, hit in enumerate(manifest["smoke_hits"], 1):
        print(f"  smoke[{i}] {hit['section']}")


if __name__ == "__main__":
    main()
