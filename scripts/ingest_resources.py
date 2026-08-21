#!/usr/bin/env python3
"""Import permitted course/resource metadata from CSV or JSON into PathFinder's data catalog.

This intentionally stores metadata + source links only. It does not scrape or redistribute
restricted lesson text/videos. Column names are normalized from common dataset variants.
"""
from __future__ import annotations
import argparse,csv,hashlib,json,re
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

ALIASES={
 'title':['title','course_title','name'],'provider':['provider','organization','university','partner'],
 'url':['url','course_url','link'],'description':['description','summary','about'],
 'skills_taught':['skills_taught','skills','skill','topics'],'skills_required':['skills_required','prerequisites','prerequisite_skills'],
 'difficulty':['difficulty','level'],'duration_hours':['duration_hours','hours','duration'],'format':['format','type','delivery'],
 'cost':['cost','pricing'],'quality_prior':['quality_prior','quality','score']
}

def pick(row,key,default=''):
    lower={str(k).lower():v for k,v in row.items()}
    for a in ALIASES[key]:
        if a in lower and str(lower[a]).strip():return lower[a]
    return default

def split_list(v):
    if isinstance(v,list):return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r'[,;|/]',str(v or '')) if x.strip()]

def num(v,default):
    try:return float(re.search(r'\d+(?:\.\d+)?',str(v)).group())
    except:return default

def source_type(provider,url):
    host=urlparse(str(url)).netloc.lower();p=str(provider).lower()
    if any(x in host for x in ('docs.python.org','developer.mozilla.org','react.dev','typescriptlang.org','numpy.org','pandas.pydata.org','scikit-learn.org','docs.docker.com','fastapi.tiangolo.com')):return 'official_documentation'
    if any(x in p for x in ('university','harvard','stanford','mit')):return 'university'
    if any(x in host for x in ('coursera.org','edx.org','kaggle.com')):return 'established_platform'
    return 'unknown'

def normalize(row,i,policy):
    title=str(pick(row,'title')).strip();url=str(pick(row,'url')).strip();provider=str(pick(row,'provider')).strip() or (urlparse(url).netloc if url else 'Unknown provider')
    skills=split_list(pick(row,'skills_taught'))
    parsed=urlparse(url)
    if not title or not skills or parsed.scheme not in {'http','https'} or not parsed.netloc:return None
    slug=re.sub(r'[^a-z0-9]+','-',title.lower()).strip('-')[:55]
    return {'id':f'import-{slug}-{i}','title':title,'provider':provider,'url':url,'kind':'course','description':str(pick(row,'description')).strip()[:1200],
            'skills_taught':skills,'primary_skill':skills[0],'skills_required':split_list(pick(row,'skills_required')),
            'difficulty':max(1,min(5,num(pick(row,'difficulty'),2.5))),'duration_hours':max(.25,num(pick(row,'duration_hours'),3)),
            'duration_basis':'Imported provider/dataset metadata when available; otherwise importer fallback estimate','format':str(pick(row,'format','reading')).strip().lower() or 'reading',
            'cost':str(pick(row,'cost','unknown')).strip().lower() or 'unknown','source_type':source_type(provider,url),
            'quality_prior':max(0,min(1,num(pick(row,'quality_prior'),.75))),'quality_basis':'Imported quality signal or conservative fallback; not treated as accreditation.',
            'dataset_id':policy['dataset_id'],'access_mode':'link_only' if policy['link_only'] else 'open_dataset',
            'license_id':policy['license_id'],'license_url':policy['source_url'],'commercial_use':policy['commercial_use'],
            'checked_at':policy['checked_at'],'license_verified':not policy['link_only'],
            'license_note':('Metadata/link only; no lesson content was imported.' if policy['link_only'] else 'Imported under the declared dataset license; item-level exceptions remain authoritative.')}

def read_rows(path):
    if path.suffix.lower()=='.csv':
        with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
    raw=json.loads(path.read_text(encoding='utf-8'))
    if isinstance(raw,dict):raw=raw.get('courses') or raw.get('resources') or raw.get('items') or []
    return raw if isinstance(raw,list) else []

def main():
    ap=argparse.ArgumentParser(description='License-gated PathFinder metadata importer')
    ap.add_argument('input');ap.add_argument('--output',default='data/resource_catalog.json');ap.add_argument('--append',action='store_true')
    ap.add_argument('--dataset-id',required=True,help='Stable identifier recorded on every imported row')
    ap.add_argument('--license-id',help='SPDX or documented source license identifier')
    ap.add_argument('--source-url',required=True,help='Official dataset, terms or license URL')
    ap.add_argument('--checked-at',default=date.today().isoformat());ap.add_argument('--link-only',action='store_true',help='Import public metadata links only when reuse rights are restricted')
    ap.add_argument('--commercial-use',choices=['yes','no','unknown'],default='unknown')
    args=ap.parse_args()
    if not args.link_only and not args.license_id:
        ap.error('--license-id is required unless --link-only is used')
    source=urlparse(args.source_url)
    if source.scheme not in {'http','https'} or not source.netloc:ap.error('--source-url must be an absolute http(s) URL')
    policy={'dataset_id':re.sub(r'[^a-zA-Z0-9_.-]+','-',args.dataset_id)[:120],
            'license_id':args.license_id or 'platform-terms','source_url':args.source_url,'checked_at':args.checked_at,
            'link_only':args.link_only,'commercial_use':True if args.commercial_use=='yes' else False if args.commercial_use=='no' else None}
    inp=Path(args.input);out=Path(args.output);raw_rows=read_rows(inp)
    rows=[x for i,r in enumerate(raw_rows,1) if isinstance(r,dict) for x in [normalize(r,i,policy)] if x]
    rejected=len([r for r in raw_rows if isinstance(r,dict)])-len(rows)
    base=[]
    if args.append and out.exists():base=json.loads(out.read_text(encoding='utf-8'))
    merged={str(x.get('url') or x.get('id')):x for x in base if isinstance(x,dict)}
    for x in rows:merged[str(x.get('url') or x['id'])]=x
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(list(merged.values()),indent=2,ensure_ascii=False),encoding='utf-8')
    digest=hashlib.sha256(inp.read_bytes()).hexdigest()
    print(f'Imported {len(rows)} rows; rejected {rejected}; catalog now has {len(merged)} resources -> {out}')
    print(f'Input SHA-256: {digest}; dataset={policy["dataset_id"]}; license={policy["license_id"]}; link_only={policy["link_only"]}')
if __name__=='__main__':main()
