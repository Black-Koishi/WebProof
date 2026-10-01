"""Supervise the isolated interview deployment and its reverse SSH tunnel."""
import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import time

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / 'temp' / 'local-demo'
STOP = ROOT / 'stop.request'
STATE = ROOT / 'supervisor.json'
LOCK = ROOT / 'supervisor.lock'


def main():
    import msvcrt
    ROOT.mkdir(parents=True, exist_ok=True)
    lock = LOCK.open('a+b')
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise SystemExit('Supervisor already running')
    STOP.unlink(missing_ok=True)
    # Prevent idle sleep only while the public demo is running; display may sleep.
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    web_python = str(REPO / '.venv' / 'Scripts' / 'python.exe')
    zhi_python = 'D:/conda/envs/zhicai/python.exe'
    commands = {
        'mailpit': ([str(ROOT / 'mailpit.exe'), '--listen', '127.0.0.1:8025', '--smtp', '127.0.0.1:1025', '--database', str(ROOT / 'mailpit.db'), '--disable-version-check'], ROOT),
        'webproof': ([web_python, '-m', 'uvicorn', 'backend.api:app', '--host', '127.0.0.1', '--port', '18010'], ROOT / 'webproof'),
        'zhicai': ([zhi_python, '-m', 'uvicorn', 'backend.api:app', '--host', '127.0.0.1', '--port', '18011'], ROOT / 'zhicai'),
        'zhicai-static': ([web_python, '-m', 'http.server', '18012', '--bind', '127.0.0.1', '--directory', str(ROOT / 'zhicai/frontend/dist')], ROOT),
        'tunnel': (['C:/Windows/System32/OpenSSH/ssh.exe', '-NT', '-i', str(Path.home() / '.ssh/id_ed25519'), '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ExitOnForwardFailure=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3', '-R', '127.0.0.1:18010:127.0.0.1:18010', '-R', '127.0.0.1:18011:127.0.0.1:18011', '-R', '127.0.0.1:18012:127.0.0.1:18012', 'root@114.55.113.111'], ROOT),
    }
    processes = {}
    logs = {}
    retry_at = {}
    def stop(*_):
        STOP.touch()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while not STOP.exists():
            for name, (cmd, cwd) in commands.items():
                proc = processes.get(name)
                if proc and proc.poll() is None:
                    continue
                if proc:
                    print(f'{name} exited {proc.returncode}; retrying in 5 seconds', flush=True)
                    logs.pop(name).close()
                    processes.pop(name)
                    retry_at[name] = time.monotonic() + 5
                if time.monotonic() < retry_at.get(name, 0):
                    continue
                env = os.environ.copy()
                # Avoid accidentally inheriting development DB or personal email settings.
                for key in list(env):
                    if key.startswith(('LLM_', 'VISION_', 'CLOUD_', 'EMAIL_', 'SMTP_', 'IMAP_', 'MAILPIT_', 'WEB_TEST_AGENT_', 'LANGSMITH_', 'CORS_', 'CJK_')):
                        env.pop(key, None)
                env.update(PYTHONUNBUFFERED='1', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
                logs[name] = (ROOT / f'{name}.log').open('ab', buffering=0)
                processes[name] = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=logs[name], stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
                print(f'{name} started PID {processes[name].pid}', flush=True)
            snapshot = {'pid': os.getpid(), 'updated_at': time.time(), 'processes': {n: {'pid': p.pid, 'running': p.poll() is None} for n, p in processes.items()}}
            temporary = STATE.with_suffix('.tmp')
            temporary.write_text(json.dumps(snapshot, indent=2), encoding='utf-8')
            temporary.replace(STATE)
            time.sleep(1)
    finally:
        for proc in processes.values():
            if proc.poll() is None:
                # Windows venv launchers may own a second Python process.
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        for proc in processes.values():
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        for log in logs.values():
            log.close()
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        STATE.unlink(missing_ok=True)
        STOP.unlink(missing_ok=True)
        lock.close()


if __name__ == '__main__':
    main()
