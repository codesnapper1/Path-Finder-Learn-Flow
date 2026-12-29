from __future__ import annotations

"""Evidence-first credibility and legal provenance for learning resources.

The score describes how confidently PathFinder can identify and audit a resource.
It is intentionally not a claim about accreditation, learning outcomes or reviews.
"""

from datetime import date, datetime
from functools import lru_cache
import json
from pathlib import Path
import threading
from urllib.parse import quote_plus, urlparse

DATA = Path(__file__).resolve().parents[1] / "data"
_SCORE_CACHE_LOCK = threading.Lock()
_SCORE_CACHE: dict[tuple, dict] = {}
_MAX_SCORE_CACHE = 4096

AUTHORITY = {
    "official_documentation": 1.0,
    "official_training": .98,
    "government_funded_education": .96,
    "government_education": .96,
    "university": .95,
    "nonprofit_education": .91,
    "established_platform": .82,
    "community_open_source": .74,
    "pathfinder_generated": .48,
    "unknown": .48,
}


@lru_cache(maxsize=1)
def source_registry() -> dict:
    try:
        raw = json.loads((DATA / "source_registry.json").read_text(encoding="utf-8"))
    except Exception:
        raw = {"schema_version": "unavailable", "sources": []}
    rows = [x for x in raw.get("sources", []) if isinstance(x, dict) and x.get("id")]
    return {"schema_version": raw.get("schema_version", "1.0"), "checked_at": raw.get("checked_at"),
            "sources": rows, "by_id": {x["id"]: x for x in rows}}


def _host(url: str) -> str:
    try:
        host = (urlparse(str(url or "")).hostname or "").lower().rstrip(".")
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _domain_matches(host: str, allowed: list[str]) -> bool:
    return bool(host) and any(host == d.lower() or host.endswith("." + d.lower()) for d in allowed)


def source_for_resource(resource: dict) -> dict | None:
    registry = source_registry()
    explicit = str(resource.get("provider_id") or "").strip()
    if explicit in registry["by_id"]:
        return registry["by_id"][explicit]
    host = _host(resource.get("url", ""))
    matches = [s for s in registry["sources"] if _domain_matches(host, s.get("official_domains") or [])]
    return max(matches, key=lambda s: max((len(x) for x in s.get("official_domains") or [""])), default=None)


def _freshness(checked, max_age_days=365) -> tuple[float, str]:
    if not checked:
        return .52, "No verification date"
    try:
        d = datetime.fromisoformat(str(checked).replace("Z", "+00:00")).date()
        age = max(0, (date.today() - d).days)
        if age <= max(30, int(max_age_days or 365)):
            return 1.0, f"Checked {age} days ago"
        if age <= max(180, int(max_age_days or 365) * 2):
            return .72, f"Recheck due ({age} days old)"
        return .42, f"Stale verification ({age} days old)"
    except Exception:
        return .45, "Invalid verification date"


def _rights(resource: dict, source: dict | None) -> tuple[float, str, str]:
    license_id = str(resource.get("license_id") or (source or {}).get("license_id") or "").strip()
    access = str(resource.get("access_mode") or (source or {}).get("access_mode") or "link_only")
    verified = bool(resource.get("license_verified"))
    if access in {"link_only", "verification_link_only", "authenticated_api"}:
        return .82 if source else .62, license_id or "link-only", "Metadata/link use only"
    if license_id and license_id not in {"reuse-not-confirmed", "platform-terms", "all-rights-reserved"}:
        return 1.0 if verified or source else .82, license_id, "Reuse terms identified"
    if license_id in {"reuse-not-confirmed", "all-rights-reserved"}:
        return .42, license_id, "Reuse restricted or unconfirmed"
    return .5, "unknown", "License evidence missing"


def _score_cache_key(r: dict) -> tuple | None:
    rid = r.get("id")
    if not rid:
        return None
    return (
        date.today().isoformat(),
        str(rid),
        str(r.get("source_type") or ""),
        str(r.get("provider_id") or ""),
        str(r.get("provider") or ""),
        str(r.get("url") or ""),
        str(r.get("title") or ""),
        str(r.get("description") or ""),
        str(r.get("dataset_id") or ""),
        str(r.get("license_id") or ""),
        bool(r.get("license_verified")),
        str(r.get("access_mode") or ""),
        str(r.get("checked_at") or ""),
        str(r.get("format") or ""),
        str(r.get("duration_hours") or ""),
        str(r.get("difficulty") or ""),
        str(r.get("cost") or ""),
        bool(r.get("official_domain")),
        bool(r.get("provider_verified")),
        str(r.get("quality", r.get("quality_prior", ""))),
        str(r.get("quality_basis") or ""),
        tuple(r.get("skills_taught") or ()),
        r.get("skills_required") is not None,
    )


def clear_credibility_cache() -> None:
    source_registry.cache_clear()
    with _SCORE_CACHE_LOCK:
        _SCORE_CACHE.clear()


def score_resource(resource: dict) -> dict:
    r = resource or {}
    key = _score_cache_key(r)
    if key is not None:
        with _SCORE_CACHE_LOCK:
            hit = _SCORE_CACHE.get(key)
            if hit is not None:
                return hit
    result = _compute_score_resource(r)
    if key is not None:
        with _SCORE_CACHE_LOCK:
            if len(_SCORE_CACHE) >= _MAX_SCORE_CACHE:
                _SCORE_CACHE.clear()
            _SCORE_CACHE[key] = result
    return result


def _compute_score_resource(resource: dict) -> dict:
    r = resource or {}
    generated = str(r.get("source_type") or "unknown") == "pathfinder_generated"
    source = source_for_resource(r)
    host = _host(r.get("url", ""))
    official_domains = (source or {}).get("official_domains") or []
    # Registry domains are authoritative. A catalog row cannot self-assert its
    # way around a mismatching URL.
    official_domain = _domain_matches(host, official_domains) if source else bool(r.get("official_domain"))
    explicit_source_mismatch = bool(r.get("provider_id") and source and not official_domain and host)
    provider_verified = (bool(source) and official_domain) if source else bool(r.get("provider_verified"))
    authority = AUTHORITY.get(str(r.get("source_type") or "unknown"), .54)
    provider_legitimacy = 1.0 if provider_verified else .72 if official_domain else .48
    provenance_fields = ("provider", "url", "title", "description", "dataset_id")
    provenance = sum(bool(r.get(k)) for k in provenance_fields) / len(provenance_fields)
    metadata_fields = ("skills_taught", "format", "duration_hours", "difficulty", "cost")
    metadata = sum(bool(r.get(k) is not None and r.get(k) != "") for k in metadata_fields) / len(metadata_fields)
    rights, license_id, rights_label = _rights(r, source)
    freshness, freshness_label = _freshness(r.get("checked_at"), (source or {}).get("freshness_days", 365))
    curriculum = min(1.0, .45 + .18 * bool(r.get("description")) + .18 * bool(r.get("skills_taught")) + .19 * bool(r.get("skills_required") is not None))
    outcome_evidence = .78 if r.get("quality_basis") and "not a" in str(r.get("quality_basis")).lower() else .58
    if generated:
        provider_legitimacy, provenance, rights, freshness, outcome_evidence = .55, .7, 1.0, 1.0, .4

    components = {
        "provider_legitimacy": provider_legitimacy,
        "source_authority": authority,
        "course_provenance": provenance,
        "curriculum_transparency": curriculum,
        "license_integrity": rights,
        "freshness": freshness,
        "metadata_completeness": metadata,
        "outcome_evidence": outcome_evidence,
        "authority": authority,
        "quality_prior": max(0.0, min(1.0, float(r.get("quality", r.get("quality_prior", .7)) or .7))),
        "provenance": provenance,
        "metadata": metadata,
    }
    score = (.20 * provider_legitimacy + .16 * authority + .15 * provenance + .12 * curriculum +
             .14 * rights + .10 * freshness + .08 * metadata + .05 * outcome_evidence)
    limitations = []
    if not host and not generated:
        score = min(score, .50); limitations.append("No auditable official URL")
    if explicit_source_mismatch:
        score = min(score, .35); limitations.append("URL does not match the claimed provider registry domain")
    if not provider_verified and not generated:
        score = min(score, .64); limitations.append("Provider identity is not independently verified")
    if not r.get("checked_at") and not generated:
        score = min(score, .78); limitations.append("Availability has not been checked recently")
    if license_id in {"unknown", "reuse-not-confirmed"}:
        score = min(score, .74); limitations.append("Reuse rights are not confirmed; PathFinder stores a link only")
    if generated:
        score = min(score, .62); limitations.append("Generated companion, not an external course or credential")
    score = max(0.0, min(1.0, score))

    if generated:
        tier = "Generated"
    elif score >= .86 and provider_verified and official_domain and rights >= .8:
        tier = "Verified"
    elif score >= .74:
        tier = "Established"
    elif score >= .58:
        tier = "Source-linked"
    else:
        tier = "Limited evidence"
    evidence = [
        {"label": "Provider", "status": "verified" if provider_verified else "unverified",
         "detail": (source or {}).get("verification_method", "No registry match")},
        {"label": "Official URL", "status": "verified" if official_domain else "unverified",
         "detail": host or "Missing"},
        {"label": "Rights", "status": "verified" if rights >= .8 else "caution",
         "detail": f"{license_id} · {rights_label}"},
        {"label": "Freshness", "status": "verified" if freshness >= .8 else "caution",
         "detail": freshness_label},
    ]
    badges = []
    if provider_verified: badges.append("Provider verified")
    if official_domain: badges.append("Official domain")
    if rights >= .8: badges.append("Rights clear")
    if freshness >= .8: badges.append("Recently checked")
    return {
        "score": round(score, 3), "score_percent": round(score * 100), "tier": tier,
        "confidence": "high" if tier == "Verified" else "medium" if score >= .58 else "low",
        "components": {k: round(v, 3) for k, v in components.items()},
        "badges": badges, "evidence": evidence, "limitations": limitations,
        "source": {"id": (source or {}).get("id"), "name": (source or {}).get("name"),
                   "access_mode": r.get("access_mode") or (source or {}).get("access_mode", "link_only"),
                   "license_id": license_id, "host": host},
        "basis": "Evidence-based provenance score for provider identity, official URL, rights, freshness and metadata. It is not accreditation, learner satisfaction or guaranteed outcomes."
    }


def provider_searches(skill: str) -> list[dict]:
    """Return safe discovery links, not fabricated or pre-endorsed course records."""
    query = quote_plus(str(skill or "").strip()[:120])
    if not query:
        return []
    preferred = {"microsoft_learn", "swayam", "nptel", "mit_ocw", "openlearn", "coursera", "edx"}
    rows = []
    for source in source_registry()["sources"]:
        template = source.get("search_template")
        if not template or source.get("id") not in preferred or not source.get("enabled"):
            continue
        rows.append({
            "id": "search-" + source["id"], "provider_id": source["id"], "provider": source["name"],
            "title": f"Search {source['name']} for {skill}", "url": template.replace("{query}", query),
            "skill": skill, "kind": "provider_search", "access_mode": source.get("access_mode"),
            "license_id": source.get("license_id"), "verified_provider": True,
            "disclaimer": "Official provider search. Results are not pre-verified courses; check the course page, availability, price and credential terms."
        })
    return rows
