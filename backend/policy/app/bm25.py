"""Local BM25 with positive smoothed IDF, stable ties and reviewed-source caching."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
import json
import math

from .tfidf import tokenize, chunk_blob


@dataclass
class Bm25Index:
    docs: list[dict]
    docs_by_id: dict[str, dict]
    tf: dict[str, dict[str, int]]
    doc_len: dict[str, int]
    df: dict[str, int]
    avgdl: float
    postings: dict[str, dict[str, int]]

    def search(self, query, top_n, *, k1=1.5, b=.75):
        if not math.isfinite(k1) or k1 <= 0 or not math.isfinite(b) or not 0 <= b <= 1:
            raise ValueError('Invalid BM25 parameters')
        if top_n <= 0 or not self.docs or self.avgdl == 0:
            return []
        scores = defaultdict(float)
        for term in dict.fromkeys(tokenize(query)):
            entries = self.postings.get(term, {})
            if not entries:
                continue
            idf = math.log1p((len(self.docs) - self.df[term] + .5) / (self.df[term] + .5))
            for did, frequency in entries.items():
                norm = k1 * (1 - b + b * self.doc_len[did] / self.avgdl)
                scores[did] += idf * frequency * (k1 + 1) / (frequency + norm)
        # Document order resolves equal scores deterministically, independently of query term order.
        order = {str(doc['id']): i for i, doc in enumerate(self.docs)}
        ranked = sorted(scores, key=lambda did: (-scores[did], order[did]))
        return [{**self.docs_by_id[did], 'bm25_score': scores[did]} for did in ranked[:top_n]
                if math.isfinite(scores[did]) and scores[did] > 0]


def build_bm25(docs):
    by_id = {str(d['id']): dict(d) for d in docs}
    if len(by_id) != len(docs) or '' in by_id:
        raise ValueError('Duplicate or empty BM25 document identity')
    tf, lengths, df, postings = {}, {}, Counter(), defaultdict(dict)
    for did, doc in by_id.items():
        counts = Counter(tokenize(chunk_blob(doc)))
        tf[did] = dict(counts)
        lengths[did] = sum(counts.values())
        df.update(counts.keys())
        for term, count in counts.items():
            postings[term][did] = count
    return Bm25Index(list(by_id.values()), by_id, tf, lengths, dict(df),
                     sum(lengths.values()) / max(1, len(docs)), dict(postings))


@lru_cache(maxsize=8)
def _cached(serialized, normalization_sha256):
    return build_bm25(json.loads(serialized))


def search_bm25(query, top_n, *, docs, k1=1.5, b=.75):
    from .normalization import synonyms_hash
    # Full reviewed content/metadata and normalization hash invalidate the whole
    # index, including imported documents, deletions and global df/average length.
    serialized = json.dumps(docs, sort_keys=True, ensure_ascii=False)
    return _cached(serialized, synonyms_hash()).search(query, top_n, k1=k1, b=b)
