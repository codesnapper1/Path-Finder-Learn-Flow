"""Fail-fast deployment configuration/DB connectivity check.
Run after setting production environment variables:
    python scripts/check_deployment.py
"""
from pathlib import Path
import os, sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
except Exception:
    pass

from app import db
from app.main import _validate_deployment_config


def main():
    print('PathFinder deployment check')
    print('  environment:', os.getenv('PATHFINDER_ENV','development'))
    print('  storage:', db.storage_info()['backend'])
    try:
        _validate_deployment_config()
        db.init_db()
        print('  database: connected and indexes initialized')
        print('  health: configuration valid')
    except Exception as exc:
        print('  FAILED:', str(exc))
        return 1
    finally:
        db.close_db()
    return 0

if __name__=='__main__':
    raise SystemExit(main())
