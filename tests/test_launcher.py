from pathlib import Path
import importlib.util

spec=importlib.util.spec_from_file_location('pathfinder_launcher',Path(__file__).resolve().parents[1]/'scripts'/'launcher.py')
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)

def test_single_instance_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher,'LOCK',tmp_path/'one.lock')
    one=launcher.acquire_lock()
    assert one is not None
    two=launcher.acquire_lock()
    assert two is None
    one.close()
