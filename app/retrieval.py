from __future__ import annotations
from collections import Counter
import hashlib, json, math, re
from functools import lru_cache
from .knowledge import DATA
from .ml_models import course_similarity

DIM = 384
_WORD_RE = re.compile(r'[a-z0-9+#.]{2,}')
_BM25_K1 = 1.5
_BM25_B = 0.75


def _tokens(text: str):
    text=(text or '').lower()
    words=re.findall(r'[a-z0-9+#.]{2,}', text)
    grams=[]
    compact=re.sub(r'\s+',' ',text)
    for w in words:
        if len(w)>=4:
            grams.extend(w[i:i+3] for i in range(len(w)-2))
    return words + grams


def hashed_embedding(text: str, dim: int = DIM) -> list[float]:
    v=[0.0]*dim
    for tok in _tokens(text):
        h=hashlib.blake2b(tok.encode('utf-8'),digest_size=8).digest()
        n=int.from_bytes(h,'big'); idx=n%dim; sign=-1.0 if (n>>8)&1 else 1.0
        v[idx]+=sign
    norm=math.sqrt(sum(x*x for x in v)) or 1.0
    return [x/norm for x in v]


def cosine(a,b):
    if not a or not b:return 0.0
    return max(-1.0,min(1.0,sum(float(x)*float(y) for x,y in zip(a,b))))


def resource_text(r:dict)->str:
    return ' '.join([
        str(r.get('title') or ''), str(r.get('provider') or ''), str(r.get('description') or ''),
        ' '.join(r.get('skills_taught') or []), ' '.join(r.get('skills_required') or [])
    ])


@lru_cache(maxsize=1)
def _index():
    p=DATA/'resource_embeddings.json'
    try:
        raw=json.loads(p.read_text(encoding='utf-8'))
        return raw if isinstance(raw,dict) else {}
    except Exception:return {}


@lru_cache(maxsize=1)
def _bm25_corpus() -> dict:
    """Precompute BM25 IDF and document lengths from the active resource catalog."""
    try:
        from .catalog import RESOURCES
        docs = RESOURCES
    except Exception:
        docs = []
    if not docs:
        return {'df': {}, 'n': 0, 'avgdl': 1.0, 'doc_tfs': {}, 'doc_lens': {}}
    df: Counter[str] = Counter()
    doc_tfs: dict[str, Counter[str]] = {}
    doc_lens: dict[str, int] = {}
    for r in docs:
        rid = str(r.get('id') or '')
        if not rid:
            continue
        title_toks = _WORD_RE.findall(str(r.get('title') or '').lower())
        skill_toks = _WORD_RE.findall(' '.join(r.get('skills_taught') or []).lower())
        body_toks = _WORD_RE.findall(resource_text(r).lower())
        # Field weighting: title and taught skills carry higher relevance than prose descriptions.
        weighted = body_toks + title_toks + skill_toks
        tf = Counter(weighted)
        doc_tfs[rid] = tf
        doc_lens[rid] = len(weighted)
        for tok in tf:
            df[tok] += 1
    n = len(doc_tfs)
    avgdl = (sum(doc_lens.values()) / n) if n else 1.0
    idf = {tok: math.log(1.0 + (n - count + 0.5) / (count + 0.5)) for tok, count in df.items()}
    return {'idf': idf, 'n': n, 'avgdl': max(1.0, avgdl), 'doc_tfs': doc_tfs, 'doc_lens': doc_lens}


def bm25_score(resource: dict, query: str) -> float:
    """Standard Okapi BM25 with title/skill field boost, normalized cleanly to [0, 1]."""
    corpus = _bm25_corpus()
    if not corpus['n']:
        return 0.0
    q_toks = set(_WORD_RE.findall(str(query or '').lower()))
    if not q_toks:
        return 0.0
    rid = str(resource.get('id') or '')
    tf = corpus['doc_tfs'].get(rid)
    if tf is None:
        toks = _WORD_RE.findall(resource_text(resource).lower())
        tf = Counter(toks)
        dl = len(toks)
    else:
        dl = corpus['doc_lens'][rid]
    idf = corpus['idf']
    avgdl = corpus['avgdl']
    score = 0.0
    for tok in q_toks:
        f = tf.get(tok, 0)
        if not f:
            continue
        tok_idf = idf.get(tok, 0.0)
        denom = f + _BM25_K1 * (1.0 - _BM25_B + _BM25_B * (dl / avgdl))
        score += tok_idf * ((f * (_BM25_K1 + 1.0)) / max(1e-9, denom))
    # Smooth saturation into [0, 1) without clipping rank differences at the top.
    return round(score / (score + 4.0), 6) if score > 0 else 0.0


def reciprocal_rank_fusion(rank_lists: list[list[str]], k: int = 60) -> dict[str, float]:
    """Combine heterogeneous rankers via Reciprocal Rank Fusion (Cormack et al., 2009)."""
    fused: dict[str, float] = {}
    for ranking in rank_lists:
        for rank_idx, item_id in enumerate(ranking, 1):
            fused[item_id] = fused.get(item_id, 0.0) + 1.0 / (k + rank_idx)
    return fused


def semantic_evidence(resource:dict, query:str)->dict:
    text = resource_text(resource)
    trained=course_similarity(query,text)
    if trained.get('available'):
        dense=float(trained.get('score') or 0.0)
    else:
        idx=_index(); vecs=idx.get('vectors') or {}; rid=resource.get('id')
        q=hashed_embedding(query, int(idx.get('dimension') or DIM));rv=vecs.get(rid)
        dense=max(0.0,cosine(q,rv if rv else hashed_embedding(text,len(q))))
    qwords=set(_WORD_RE.findall((query or '').lower()));rwords=set(_WORD_RE.findall(text.lower()))
    lexical=(len(qwords&rwords)/max(1,len(qwords))) if qwords else 0.0
    bm25=bm25_score(resource,query)
    skill_bonus=0.0
    for s in resource.get('skills_taught') or []:
        st=set(_WORD_RE.findall(str(s).lower()))
        if st and st<=qwords:skill_bonus=max(skill_bonus,1.0)
    score=round(max(0.0,min(1.0,.48*dense+.32*bm25+.10*lexical+.10*skill_bonus)),6)
    return {'score':score,'model':trained if trained.get('available') else {
        'available':False,'model_id':'deterministic-hashed-fallback','purpose':'deterministic semantic fallback'},
        'signals':{'dense':round(dense,6),'bm25':bm25,'lexical':round(lexical,6),'skill_bonus':round(skill_bonus,6)}}


def semantic_similarity(resource:dict, query:str)->float:
    return semantic_evidence(resource,query)['score']


def build_query(spec:dict, skill:str, objectives=None)->str:
    meta=(spec.get('skills') or {}).get(skill,{})
    return ' '.join([
        str(spec.get('goal_title') or ''), str(spec.get('goal_summary') or ''), skill,
        str(meta.get('description') or ''), ' '.join(spec.get('interests') or []),
        ' '.join(objectives or [])
    ])


def reset_index():
    _index.cache_clear()
    _bm25_corpus.cache_clear()
