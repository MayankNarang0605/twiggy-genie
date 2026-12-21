"""Start isolated FastAPI + Next.js production server and run Playwright E2E tests."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"

sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from seed.seed_db import seed_database


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for(url: str, timeout: float = 45.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if 200 <= resp.status < 400:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"Timed out waiting for {url}")


def main() -> int:
    tmp_dir = Path(tempfile.mkdtemp(prefix="twiggy_pw_"))
    db_file = tmp_dir / "pw_e2e.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    engine = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionMaker() as db:
        seed_database(db)
    engine.dispose()

    back_port = free_port()
    front_port = free_port()
    back_url = f"http://127.0.0.1:{back_port}"
    front_url = f"http://127.0.0.1:{front_port}"

    back_env = dict(os.environ)
    back_env["DATABASE_URL"] = db_url
    back_env["BCRYPT_ROUNDS"] = "4"
    back_env["APP_ENV"] = "test"
    back_env["ALLOWED_ORIGINS"] = f"{front_url},http://localhost:{front_port}"

    front_env = dict(os.environ)
    front_env["NEXT_PUBLIC_API_URL"] = back_url
    front_env["BACKEND_API_URL"] = back_url
    front_env["E2E_BASE_URL"] = front_url

    npx_cmd = "npx.cmd" if os.name == "nt" else "npx"
    back_log_path = tmp_dir / "uvicorn.log"
    back_log = open(back_log_path, "w", encoding="utf-8")
    back_proc = subprocess.Popen(
        [
            str(BACKEND_DIR / ".venv" / "Scripts" / "python.exe"),
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(back_port),
            "--log-level",
            "info",
        ],
        cwd=str(BACKEND_DIR),
        env=back_env,
        stdout=back_log,
        stderr=subprocess.STDOUT,
    )
    front_proc = subprocess.Popen(
        [npx_cmd, "next", "start", "-H", "127.0.0.1", "-p", str(front_port)],
        cwd=str(FRONTEND_DIR),
        env=front_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        try:
            wait_for(f"{back_url}/health", timeout=60.0)
        except Exception:
            back_log.flush()
            print(f"uvicorn exit={back_proc.poll()} log:\n{back_log_path.read_text(encoding='utf-8', errors='replace')[-2000:]}", file=sys.stderr)
            raise
        wait_for(f"{front_url}/login", timeout=60.0)
        res = subprocess.run(
            [npx_cmd, "playwright", "test"],
            cwd=str(FRONTEND_DIR),
            env=front_env,
        )
        return res.returncode
    finally:
        for proc in (front_proc, back_proc):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
        back_log.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
