#!/usr/bin/env python3
from __future__ import annotations
import argparse,json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.retrieval import hashed_embedding,resource_text,DIM

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--catalog',default='data/resource_catalog.json');ap.add_argument('--output',default='data/resource_embeddings.json');ap.add_argument('--model',default='builtin-hash-ngrams');args=ap.parse_args()
    rows=json.loads(Path(args.catalog).read_text(encoding='utf-8'))
    model=args.model
    if model!='builtin-hash-ngrams':
        try:
            from sentence_transformers import SentenceTransformer
            enc=SentenceTransformer(model);texts=[resource_text(r) for r in rows];vec=enc.encode(texts,normalize_embeddings=True).tolist();dim=len(vec[0]) if vec else 0
            vectors={r['id']:v for r,v in zip(rows,vec)};algo='sentence-transformer'
        except Exception as e:
            raise SystemExit(f'Could not load sentence-transformers model {model}: {e}')
    else:
        dim=DIM;vectors={r['id']:hashed_embedding(resource_text(r),DIM) for r in rows};algo='feature-hash-v1'
    Path(args.output).write_text(json.dumps({'algorithm':algo,'model':model,'dimension':dim,'vectors':vectors},separators=(',',':')),encoding='utf-8')
    print(f'Built {len(vectors)} vectors with {model} -> {args.output}')
if __name__=='__main__':main()
