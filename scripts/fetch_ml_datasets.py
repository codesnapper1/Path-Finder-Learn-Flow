#!/usr/bin/env python3
from __future__ import annotations

"""Download only approved, checksummed ML datasets from the governance registry."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "ml_dataset_registry.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(row: dict, output_dir: Path, force: bool = False) -> dict:
    if not row.get("approved") or not row.get("sha256") or not row.get("download_url"):
        raise RuntimeError(f"Dataset {row.get('id')} is not approved for automated acquisition")
    destination = output_dir / str(row["filename"])
    if destination.exists() and not force and sha256(destination) == row["sha256"]:
        return {"dataset_id": row["id"], "path": str(destination), "sha256": row["sha256"], "cached": True}
    temporary = destination.with_suffix(destination.suffix + ".partial")
    download_url=str(row["download_url"]);parsed=urlparse(download_url)
    allowed={str(host).lower() for host in row.get('download_domains') or []}
    if parsed.scheme!='https' or not parsed.hostname or parsed.hostname.lower() not in allowed:
        raise RuntimeError(f"Dataset {row['id']} download URL is outside its approved HTTPS domains")
    request = Request(download_url, headers={"User-Agent": "PathFinder-ML-Dataset-Fetcher/1.0"})
    # URL is HTTPS and its host is constrained by the signed-off dataset registry.
    with urlopen(request, timeout=120) as response, temporary.open("wb") as handle:  # nosec B310
        while chunk := response.read(1024 * 1024):
            handle.write(chunk)
    actual = sha256(temporary)
    if actual != row["sha256"]:
        temporary.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for {row['id']}: expected {row['sha256']}, received {actual}")
    temporary.replace(destination)
    return {"dataset_id": row["id"], "path": str(destination), "sha256": actual, "cached": False}


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch governed PathFinder ML datasets")
    parser.add_argument("--dataset", action="append", help="Dataset id; repeat to fetch several. Defaults to all approved datasets.")
    parser.add_argument("--output-dir", default="data/raw/ml", help="Raw-data directory (git-ignored)")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    requested = set(args.dataset or [])
    rows = [row for row in registry.get("datasets", []) if row.get("approved") and (not requested or row.get("id") in requested)]
    if requested - {row.get("id") for row in rows}:
        raise SystemExit("Unknown or unapproved dataset id(s): " + ", ".join(sorted(requested - {row.get("id") for row in rows})))
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    results = [fetch(row, output_dir, args.force) for row in rows]
    (output_dir / "fetch_manifest.json").write_text(json.dumps({"datasets": results}, indent=2), encoding="utf-8")
    print(json.dumps({"datasets": results}, indent=2))


if __name__ == "__main__":
    main()
