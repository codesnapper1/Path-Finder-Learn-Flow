from __future__ import annotations

from functools import lru_cache
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def recommendation_policy() -> dict:
    configured=str(os.getenv('PATHFINDER_RECOMMENDATION_POLICY_PATH') or '').strip()
    path=Path(configured).expanduser() if configured else ROOT/'config'/'recommendation_policy.json'
    raw=json.loads(path.read_text(encoding='utf-8'))
    weights={str(k):float(v) for k,v in (raw.get('rank_weights') or {}).items()}
    required={'coverage','level_fit','preference_fit','quality','semantic_similarity','credibility','time_fit','session_fit','feedback_fit'}
    if set(weights)!=required or any(v<0 for v in weights.values()) or abs(sum(weights.values())-1)>1e-6:
        raise RuntimeError('Recommendation weights must contain the documented components and sum to 1.0')
    thresholds={str(k):float(v) for k,v in (raw.get('thresholds') or {}).items()}
    if any(value<0 or value>1 for value in thresholds.values()):
        raise RuntimeError('Recommendation policy thresholds must be between 0 and 1')
    return {**raw,'rank_weights':weights,'thresholds':thresholds}


def threshold(name: str) -> float:
    values=recommendation_policy().get('thresholds') or {}
    if name not in values:raise RuntimeError(f'Missing recommendation threshold: {name}')
    return float(values[name])
