from __future__ import annotations
import hashlib, json, os, subprocess, sys, time, urllib.request, webbrowser
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
VENV=ROOT/'.venv'
REQ=ROOT/'requirements.txt'
LOCK=ROOT/'.pathfinder.lock'
PORT=8000
URL=f'http://127.0.0.1:{PORT}'
APP_URL=URL+'/app'


def healthy(timeout=1.5):
    try:
        with urllib.request.urlopen(URL+'/api/health',timeout=timeout) as r:
            if r.status!=200:return False
            data=json.loads(r.read().decode('utf-8'))
            # Keep the launcher compatible when the product subtitle/version changes.
            # Health is defined by the endpoint's explicit ok flag, not an exact UI product label.
            return data.get('ok') is True and str(data.get('product','')).startswith('Career PathFinder')
    except Exception:return False


def acquire_lock():
    LOCK.parent.mkdir(parents=True,exist_ok=True)
    fh=open(LOCK,'a+b')
    if os.name=='nt':
        import msvcrt
        try:
            # msvcrt locks bytes, so ensure byte 0 exists before attempting the non-blocking lock.
            fh.seek(0,os.SEEK_END)
            if fh.tell()==0:
                fh.write(b'0');fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(),msvcrt.LK_NBLCK,1)
            return fh
        except OSError:
            fh.close();return None
    else:
        import fcntl
        try:fcntl.flock(fh,fcntl.LOCK_EX|fcntl.LOCK_NB);return fh
        except OSError:fh.close();return None


def vpython():
    return VENV/('Scripts/python.exe' if os.name=='nt' else 'bin/python')


def system_runtime_ready():
    """Fast path for machines where the tiny runtime is already installed."""
    try:
        subprocess.check_call([sys.executable,'-c','import fastapi,uvicorn,pydantic'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False

def ensure_env():
    py=vpython()
    if not py.exists() and system_runtime_ready():
        print('[PathFinder] Using the existing Python runtime (FastAPI/Uvicorn already installed).')
        return Path(sys.executable)
    if not py.exists():
        print('[PathFinder] Creating virtual environment once…')
        subprocess.check_call([sys.executable,'-m','venv',str(VENV)])
    digest=hashlib.sha256(REQ.read_bytes()).hexdigest()
    marker=VENV/'.requirements.sha256'
    if not marker.exists() or marker.read_text().strip()!=digest:
        print('[PathFinder] Installing/updating dependencies (only runs when requirements change)…')
        subprocess.check_call([str(py),'-m','pip','install','--disable-pip-version-check','-q','-r',str(REQ)])
        marker.write_text(digest)
    return py


def open_app():
    """Open the app once using the native Windows shell when available."""
    try:
        if os.name == 'nt':
            os.startfile(APP_URL)  # type: ignore[attr-defined]
        else:
            webbrowser.open(APP_URL, new=1, autoraise=True)
    except Exception:
        webbrowser.open(APP_URL, new=1, autoraise=True)


def spawn_server(py, env):
    """Start Uvicorn independently so the launcher can exit after readiness."""
    logs = ROOT / 'logs'
    logs.mkdir(exist_ok=True)
    log_path = logs / 'server.log'
    log = open(log_path, 'ab', buffering=0)
    cmd = [
        str(py), '-m', 'uvicorn', 'app.main:app',
        '--host', '127.0.0.1', '--port', str(PORT), '--log-level', 'warning'
    ]
    kwargs = dict(cwd=ROOT, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
    if os.name == 'nt':
        flags = 0
        flags |= getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        flags |= getattr(subprocess, 'DETACHED_PROCESS', 0)
        flags |= getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        proc = subprocess.Popen(cmd, creationflags=flags, **kwargs)
    else:
        proc = subprocess.Popen(cmd, start_new_session=True, **kwargs)
    return proc, log_path, log


def log_tail(path: Path, lines: int = 28) -> str:
    try:
        text = path.read_text(encoding='utf-8', errors='replace').splitlines()
        return "\n".join(text[-lines:])
    except Exception as e:
        return f"Could not read server log: {e}"


def main():
    lock = acquire_lock()
    if not lock:
        print('[PathFinder] Already starting. Please use the window that is opening.')
        time.sleep(1.0)
        return 0

    try:
        if healthy():
            print('[PathFinder] Already running. Opening the existing app...')
            open_app()
            time.sleep(.4)
            return 0

        py = ensure_env()
        env = os.environ.copy()
        env['PYTHONPATH'] = str(ROOT)

        print('[PathFinder] Starting server...')
        proc, log_path, log_handle = spawn_server(py, env)
        try:
            # Visible progress instead of a silent blinking cursor.
            started = time.monotonic()
            last_stage = -1
            while time.monotonic() - started < 50:
                if healthy():
                    print('\r[PathFinder] Ready. Opening http://127.0.0.1:8000/app' + ' ' * 12)
                    open_app()
                    time.sleep(.6)
                    return 0

                if proc.poll() is not None:
                    raise RuntimeError(f'Server stopped during startup. See {log_path}')

                elapsed = time.monotonic() - started
                stage = int(elapsed // 2)
                if stage != last_stage:
                    dots = '.' * ((stage % 3) + 1)
                    print(f'\r[PathFinder] Loading application{dots:<3}', end='', flush=True)
                    last_stage = stage
                time.sleep(.2)

            raise RuntimeError(f'Server did not become healthy within 50 seconds. See {log_path}')
        finally:
            try:
                log_handle.close()
            except Exception:
                pass

    except KeyboardInterrupt:
        return 0
    except Exception as e:
        print('\n[PathFinder] Startup failed:', e)
        log_path = ROOT / 'logs' / 'server.log'
        print('\n[PathFinder] Last server log lines:')
        print('-' * 72)
        print(log_tail(log_path))
        print('-' * 72)
        print('[PathFinder] Full log:', log_path)
        input('Press Enter to close...')
        return 1
    finally:
        try:
            lock.close()
        except Exception:
            pass

if __name__=='__main__':raise SystemExit(main())
