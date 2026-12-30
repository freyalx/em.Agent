"""Bootstrap two separate environments and run the local competition workspace."""

import argparse
import hashlib
import platform as host_platform
import signal
import os
import shutil
import subprocess
import sys
from pathlib import Path
from time import sleep

ROOT = Path(__file__).resolve().parents[1]
DATA = (
    Path(os.getenv("EM_RUNTIME_DIR", ROOT / ".local" / "demo")).expanduser().resolve()
)
STATE = Path(os.getenv("EM_STATE_DIR", DATA)).expanduser().resolve()
FRONTEND = ROOT / "frontend"


def python_for(name):
    return DATA / name / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install(python, args, *, force=False, lock=None, inputs=()):
    uv = shutil.which("uv")
    files = [ROOT / "backend" / f for f in inputs]
    if lock and sys.platform == "linux" and host_platform.machine() == "x86_64":
        constraint = ROOT / "backend" / f"constraints-{lock}-linux.txt"
        args = [*args, "-c", str(constraint)]
        files.append(constraint)
    marker = python.parent.parent / ".emagent-deps"
    digest = hashlib.sha256(repr(args).encode())
    for path in files:
        digest.update(path.read_bytes())
    if (
        not force
        and python.is_file()
        and marker.exists()
        and marker.read_text() == digest.hexdigest()
    ):
        return
    marker.unlink(missing_ok=True)
    if not python.exists():
        create = (
            [uv, "venv", "--python", sys.executable]
            if uv
            else [sys.executable, "-m", "venv"]
        )
        subprocess.run([*create, str(python.parent.parent)], check=True)
    command = (
        [uv, "pip", "install", "--python", str(python)]
        if uv
        else [str(python), "-m", "pip", "install"]
    )
    subprocess.run(command + args, check=True)
    marker.write_text(digest.hexdigest())


def prepare_frontend(npm, force):
    """Keep the host node_modules untouched when launching a mounted checkout."""
    if not os.getenv("EM_RUNTIME_DIR"):
        if force or not (FRONTEND / "node_modules").is_dir():
            subprocess.run([npm, "ci"], cwd=FRONTEND, check=True)
        if force or not (FRONTEND / "dist/index.html").exists():
            subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
        return FRONTEND
    # The cache contains only copies of build inputs. Recreate the source
    # projection on every change, so deleted files cannot survive in a build.
    base = DATA / "frontend"
    base.mkdir(parents=True, exist_ok=True)
    manifests = ("package-lock.json", "package.json")
    installed = base / ".npm-installed"
    modified = (
        force
        or not installed.exists()
        or not (base / "node_modules/.bin/vite").exists()
    )
    for name in manifests:
        dest = base / name
        content = (FRONTEND / name).read_bytes()
        if not dest.exists() or dest.read_bytes() != content:
            dest.write_bytes(content)
            modified = True
    if modified:
        installed.unlink(missing_ok=True)
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=base, check=True)
        installed.touch()
    entries = [
        FRONTEND / name
        for name in (
            *manifests,
            "index.html",
            "vite.config.ts",
            "tsconfig.json",
            "playwright.config.ts",
        )
    ]
    for folder in ("public", "src", "tests"):
        entries.extend(sorted(f for f in (FRONTEND / folder).rglob("*") if f.is_file()))
    digest = hashlib.sha256()
    for path in entries:
        digest.update(str(path.relative_to(FRONTEND)).encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    work = base / digest.hexdigest()[:20]
    built = work / ".build-ok"
    if modified or not built.exists() or not (work / "dist/index.html").is_file():
        built.unlink(missing_ok=True)
        for path in entries:
            dest = work / path.relative_to(FRONTEND)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        if not (work / "node_modules").exists():
            (work / "node_modules").symlink_to(
                base / "node_modules", target_is_directory=True
            )
        subprocess.run([npm, "run", "build"], cwd=work, check=True)
        built.touch()
    (base / "active-build").write_text(str(work), encoding="utf8")
    return work


def lock_local_state():
    """Only the single owner of the local SQLite file may recover interrupted runs."""
    import fcntl

    lock = (STATE / ".backend.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise SystemExit(
            "当前数据目录已有工作台在运行。请先关闭它，或用 EM_STATE_DIR 指定独立目录。"
        )
    return lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sdk",
        type=Path,
        help="Trusted local AgentSociety SDK source directory or wheel",
    )
    parser.add_argument("--install-only", action="store_true")
    parser.add_argument(
        "--port", type=int, default=15207 if sys.platform == "linux" else 15197
    )
    parser.add_argument(
        "--api-port", type=int, default=18132 if sys.platform == "linux" else 18122
    )
    parser.add_argument(
        "--provider",
        choices=["offline", "codex_cli", "http"],
        default=os.getenv("EM_LLM_PROVIDER", "offline"),
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="Refresh the isolated runtime dependencies",
    )
    parser.add_argument(
        "--sdk-python",
        type=Path,
        help="Use an existing AgentSociety Python environment without changing it",
    )
    options = parser.parse_args()
    if options.sdk and options.sdk_python:
        parser.error("Choose --sdk or --sdk-python")
    if options.sdk:
        options.sdk = options.sdk.expanduser().resolve(strict=True)
    override = options.sdk_python or (
        os.environ.get("EM_SOCIETY_PYTHON") if not options.sdk else None
    )
    engine = (
        Path(override).expanduser().absolute()
        if override
        else python_for("society-local" if options.sdk else "society")
    )
    os.chdir(ROOT)
    api = python_for("api")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    node = shutil.which("node")
    if not npm or not node:
        raise SystemExit("Install Node.js 22.12+ and npm inside the same OS as the API")
    platform, version = subprocess.check_output(
        [node, "-p", "process.platform+' '+process.versions.node"], text=True
    ).split()
    if (sys.platform == "linux" and platform != "linux") or tuple(
        map(int, version.split(".")[:2])
    ) < (22, 12):
        raise SystemExit(
            "Use native Node.js >=22.12. Do not reuse Windows node.exe in WSL."
        )
    DATA.mkdir(parents=True, exist_ok=True)
    STATE.mkdir(parents=True, exist_ok=True)
    # Hold the file descriptor until both child processes have exited.
    if (
        sys.platform == "linux"
        and not options.install_only
        and "DATABASE_URL" not in os.environ
    ):
        state_lock = lock_local_state()
    else:
        state_lock = None
    refresh = options.install or options.install_only or bool(options.sdk)
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Start installation with Python 3.12")
    if override and not engine.is_file():
        raise SystemExit(f"Cannot find SDK interpreter: {engine}")
    if not override:
        install(
            engine,
            [str(options.sdk)] if options.sdk else ["agentsociety2==2.9.3"],
            force=refresh,
            lock=None if options.sdk else "society",
        )
    install(
        api,
        ["-r", "backend/requirements-competition.txt"],
        force=refresh,
        lock="api",
        inputs=("requirements.txt", "requirements-competition.txt"),
    )
    env = dict(
        os.environ,
        PYTHONUTF8="1",
        EM_ENGINE="agentsociety",
        EM_SOCIETY_PYTHON=str(engine),
        EM_ORCHESTRATOR="openjiuwen",
        EM_LLM_PROVIDER=options.provider,
        EM_API_TARGET=f"http://127.0.0.1:{options.api_port}",
        HF_HUB_OFFLINE="1",
        LITELLM_LOCAL_MODEL_COST_MAP="True",
        MEM0_TELEMETRY="False",
        ANONYMIZED_TELEMETRY="False",
    )
    if "DATABASE_URL" not in env and "EM_STORAGE" not in env:
        env.setdefault("EM_RECOVER_LOCAL_RUNS", "1")
    env.setdefault("DATABASE_URL", "sqlite:///" + (STATE / "workspace.db").as_posix())
    env.setdefault("EM_STORAGE", str(STATE / "files"))
    subprocess.run(
        [
            engine,
            "-I",
            "-X",
            "utf8",
            "backend/app/integrations/agentsociety/business_runner.py",
            "--check",
        ],
        env=env,
        check=True,
    )
    frontend = prepare_frontend(npm, refresh)
    if options.install_only:
        return
    if options.provider == "http" and not all(
        env.get(k) for k in ("EM_LLM_URL", "EM_LLM_MODEL", "EM_LLM_KEY")
    ):
        raise SystemExit(
            "Set EM_LLM_URL, EM_LLM_MODEL and EM_LLM_KEY for HTTP model access"
        )
    if options.provider == "codex_cli" and not shutil.which(
        env.get("EM_CODEX_BIN", "codex")
    ):
        raise SystemExit("Set EM_CODEX_BIN to your logged-in local Codex executable")
    if options.provider == "offline":
        print(
            "Offline hints only. Use --provider http or --provider codex_cli for extraction and chat."
        )
    subprocess.run([api, "-m", "alembic", "upgrade", "head"], env=env, check=True)

    def stop(*_args):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    processes = []
    try:
        processes.append(
            subprocess.Popen(
                [
                    api,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--app-dir",
                    "backend",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(options.api_port),
                ],
                env=env,
            )
        )
        from urllib.request import urlopen

        for _ in range(120):
            if processes[0].poll() is not None:
                raise SystemExit("Backend stopped")
            try:
                with urlopen(env["EM_API_TARGET"] + "/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            sleep(1)
        else:
            raise SystemExit("Backend did not become ready")
        processes.append(
            subprocess.Popen(
                [
                    node,
                    "node_modules/vite/bin/vite.js",
                    "preview",
                    "--strictPort",
                    "--port",
                    str(options.port),
                ],
                cwd=frontend,
                env={
                    key: value
                    for key, value in env.items()
                    if not key.startswith("EM_") or key == "EM_API_TARGET"
                },
            )
        )
        while all(p.poll() is None for p in processes):
            sleep(1)
        raise SystemExit("A service stopped")
    except KeyboardInterrupt:
        pass
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                process.wait()
        if state_lock is not None:
            state_lock.close()


if __name__ == "__main__":
    main()
