#!/usr/bin/env python3
from __future__ import annotations

"""Build an expiring runtime catalog from a governed OER dataset.

The output belongs under data/runtime/ and is intentionally git-ignored. Production
therefore starts from source acquisition instead of a bundled list of recommendations.
"""

import argparse
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "ml_dataset_registry.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh PathFinder's governed runtime learning-resource catalog")
    parser.add_argument("--oercommons", required=True)
    parser.add_argument("--output", default="data/runtime/resource_catalog.json")
    parser.add_argument("--max-records", type=int, default=0, help="Optional operational limit; zero keeps every approved item")
    args = parser.parse_args()
    source = Path(args.oercommons)
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    policy = next(row for row in registry["datasets"] if row["id"] == "hf-common-pile-oercommons-9b330516")
    if not policy.get("approved") or sha256(source) != policy.get("sha256"):
        raise SystemExit("OERCommons source is not approved or failed its checksum gate")
    accepted = set(policy.get("accepted_item_licenses") or [])
    rows = []
    with gzip.open(source, "rt", encoding="utf-8") as handle:
        for line in handle:
            item = json.loads(line)
            metadata = item.get("metadata") or {}
            license_name = metadata.get("license")
            title = re.sub(r"\s+", " ", str(metadata.get("title") or "")).strip()
            url = str(metadata.get("url") or item.get("id") or "").strip()
            if license_name not in accepted or not title or not url.startswith("https://oercommons.org/"):
                continue
            text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
            description = text[len(title):].strip(" :-") if text.lower().startswith(title.lower()) else text
            resource_id = "oer-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]
            rows.append({
                "id": resource_id,
                "title": title[:240],
                "provider": str(metadata.get("author") or "OER Commons contributor")[:160],
                "provider_id": "oercommons",
                "url": url,
                "kind": "open_educational_resource",
                "description": description[:900],
                "primary_skill": title[:80],
                "skills_taught": [title[:120]],
                "skills_required": [],
                "format": "reading",
                "cost": "free",
                "source_type": "community_open_source",
                "quality_prior": 0.68,
                "quality_basis": "Dynamically acquired OER metadata; relevance is model-ranked and educational outcomes are not asserted.",
                "dataset_id": policy["id"],
                "access_mode": "open_resource",
                "license_id": "Public-Domain" if license_name == "Public Domain" else "CC-BY-4.0",
                "license_url": "https://creativecommons.org/publicdomain/mark/1.0/" if license_name == "Public Domain" else "https://creativecommons.org/licenses/by/4.0/",
                "commercial_use": True,
                "checked_at": date.today().isoformat(),
                "license_verified": True,
                "provider_verified": True,
                "official_domain": True,
                "license_note": "Item-level license retained from the governed OERCommons dataset; verify the source page if metadata changes."
            })
            if args.max_records and len(rows) >= args.max_records:
                break
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {"generated_at": date.today().isoformat(), "dataset_id": policy["id"], "source_sha256": policy["sha256"], "records": len(rows), "output_sha256": sha256(output), "expires_after_days": 30}
    output.with_name("catalog_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
