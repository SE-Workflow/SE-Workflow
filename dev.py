"""Run B locally; optionally start the read-only bridge next to idea2req."""
import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="启动任务分解工作区")
    parser.add_argument("--with-source", action="store_true", help="同时启动已配置的 idea2req 只读导出服务")
    args = parser.parse_args()
    py = ROOT / "backend/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not py.is_file() or not npm or not (ROOT / "frontend/node_modules/vite").is_dir():
        sys.exit("请先按 README 安装 backend/.venv 与 frontend 的依赖。")
    env_file = ["--env-file", str(ROOT / ".env")] if (ROOT / ".env").exists() else []
    def serve(app, port, path):
        return [str(py), "-m", "uvicorn", app, "--app-dir", str(path), "--host", "127.0.0.1", "--port", str(port), *env_file]
    commands = [(serve("app.main:app", 8010, ROOT / "backend"), ROOT),
                ([npm, "run", "dev"], ROOT / "frontend")]
    if args.with_source:
        commands.insert(0, (serve("source_gateway.main:app", 8766, ROOT), ROOT))
    processes = []
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        for command, cwd in commands:
            processes.append(subprocess.Popen(command, cwd=cwd, start_new_session=os.name != "nt"))
        while all(p.poll() is None for p in processes):
            time.sleep(.5)
        return next((p.returncode for p in processes if p.returncode is not None), 1)
    except KeyboardInterrupt:
        return 0
    finally:
        for proc in processes:
            if proc.poll() is None:
                if os.name != "nt":
                    os.killpg(proc.pid, signal.SIGTERM)
                else:
                    proc.terminate()
        for proc in processes:
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
