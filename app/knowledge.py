from __future__ import annotations
import json
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'


def knowledge_mode() -> str:
    """Production never treats bundled demo knowledge as current source truth."""
    configured=str(os.getenv('PATHFINDER_KNOWLEDGE_MODE') or '').strip().lower()
    if configured in {'dynamic','hybrid','demo'}:return configured
    return 'dynamic' if str(os.getenv('PATHFINDER_ENV') or '').strip().lower()=='production' else 'hybrid'


def runtime_data_dir() -> Path:
    configured=str(os.getenv('PATHFINDER_RUNTIME_DATA_DIR') or '').strip()
    return Path(configured).expanduser() if configured else DATA/'runtime'


def _load(name: str, default):
    p = DATA / name
    try:
        return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default
    except Exception:
        return default


def _load_governed(name: str, default):
    mode=knowledge_mode();runtime=runtime_data_dir()/name
    if mode in {'dynamic','hybrid'} and runtime.exists():
        try:return json.loads(runtime.read_text(encoding='utf-8'))
        except Exception:return default if mode=='dynamic' else _load(name,default)
    return default if mode=='dynamic' else _load(name,default)


@lru_cache(maxsize=1)
def skill_rows() -> list[dict]:
    return [x for x in _load_governed('skill_taxonomy.json', []) if isinstance(x, dict) and x.get('name')]


@lru_cache(maxsize=1)
def skill_map() -> dict[str, dict]:
    return {x['name']: x for x in skill_rows()}


@lru_cache(maxsize=1)
def prerequisite_edges() -> list[dict]:
    return [x for x in _load_governed('prerequisite_edges.json', []) if isinstance(x, dict) and x.get('from') and x.get('to')]


@lru_cache(maxsize=1)
def prerequisite_evidence() -> dict:
    raw = _load('prerequisite_evidence.json', {'sources': {}, 'edges': []})
    return raw if isinstance(raw, dict) else {'sources': {}, 'edges': []}


@lru_cache(maxsize=1)
def prerequisite_promotions() -> dict:
    raw = _load('prerequisite_promotions.json', {'promotions': []})
    return raw if isinstance(raw, dict) else {'promotions': []}


@lru_cache(maxsize=1)
def resource_catalog() -> list[dict]:
    return [x for x in _load_governed('resource_catalog.json', []) if isinstance(x, dict) and x.get('id') and x.get('title')]


@lru_cache(maxsize=1)
def source_registry() -> dict:
    raw = _load('source_registry.json', {'sources': []})
    return raw if isinstance(raw, dict) else {'sources': []}


@lru_cache(maxsize=1)
def dataset_manifest() -> dict:
    raw = _load('dataset_manifest.json', {'datasets': []})
    return raw if isinstance(raw, dict) else {'datasets': []}


def clear_caches():
    skill_rows.cache_clear(); skill_map.cache_clear(); prerequisite_edges.cache_clear()
    prerequisite_evidence.cache_clear(); prerequisite_promotions.cache_clear(); resource_catalog.cache_clear()
    source_registry.cache_clear(); dataset_manifest.cache_clear()
    try:
        from .credibility import clear_credibility_cache
        clear_credibility_cache()
    except Exception:
        pass
    try:
        from .engine import clear_engine_caches
        clear_engine_caches()
    except Exception:
        pass
    try:
        from .retrieval import reset_index
        reset_index()
    except Exception:
        pass


def knowledge_status() -> dict:
    edges = prerequisite_edges(); ev = prerequisite_evidence().get('edges', []) or []
    resources = resource_catalog()
    providers = sorted({str(x.get('provider') or '').strip() for x in resources if str(x.get('provider') or '').strip()})
    external = [x for x in resources if x.get('source_type') != 'pathfinder_generated']
    sources = [x for x in source_registry().get('sources', []) if isinstance(x, dict)]
    datasets = [x for x in dataset_manifest().get('datasets', []) if isinstance(x, dict)]
    open_sources = [x for x in sources if x.get('access_mode') in {'open_dataset', 'open_resource', 'official_api'}]
    link_only = [x for x in sources if x.get('access_mode') in {'link_only', 'verification_link_only'}]
    return {
        'skills': len(skill_rows()), 'authored_edges': len(edges), 'evidence_edges': len(ev),
        'resources': len(resources), 'external_resources': len(external), 'providers': providers,
        'source_registry_count': len(sources), 'dataset_manifest_count': len(datasets),
        'open_sources': len(open_sources), 'link_only_sources': len(link_only),
        'source_registry_checked_at': source_registry().get('checked_at'),
        'legal_modes': sorted({str(x.get('access_mode')) for x in sources if x.get('access_mode')}),
        'catalog_mode': 'data-driven', 'knowledge_mode':knowledge_mode(),
        'runtime_catalog_present':(runtime_data_dir()/'resource_catalog.json').exists(),'raw_training_data_bundled': False,
        'note': 'Only licensed or permissioned metadata is ingested. Restricted platforms are discoverable through official links without scraping.'
    }
