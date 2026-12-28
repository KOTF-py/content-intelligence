"""Start Content Intelligence by Scabera. Requires Python 3.11+ and Docker Compose v2 by default."""

import argparse
import base64
import hashlib
from ipaddress import IPv6Address
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess as sp
import sys
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

root = Path(__file__).resolve().parent
private = root / ".csip"
backend = root / "backend"
web = root / "frontend"
env_file = private / "server.env"
control = private / "installation.json"
setup = private / "setup-code"
compose = [
    "docker",
    "compose",
    "--env-file",
    str(private / "compose.env"),
    "-f",
    "compose.selfhost.yml",
]
opener = build_opener(ProxyHandler({}))


def create(path, content):
    with open(
        path,
        "x",
        encoding="utf-8",
        opener=lambda name, flags: os.open(name, flags, 0o600),
    ) as f:
        f.write(content)


def check_new_ports(args):
    # Existing installations may already own their ports during a restart.
    web_port = args.port or 3000
    ports = [(web_port, "--port")]
    if args.native:
        api_port = args.api_port or 8001
        if api_port == web_port:
            sys.exit("Choose different ports for --port and --api-port.")
        ports.append((api_port, "--api-port"))
    for port, option in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                sys.exit(
                    f"Port {port} is unavailable. Choose a free port with {option} "
                    "and rerun the installer. No installation settings were written."
                )


def check_docker(check_only):
    plugin = compose[0] == "docker"
    cli = ["docker", "compose"] if plugin else ["docker-compose"]
    if sp.run(cli + ["version"], capture_output=True).returncode:
        sys.exit("Docker Compose is unavailable. Install the Compose plugin and retry.")
    if check_only:
        return
    probe = ["docker", "info", "--format", "{{.OSType}}"] if plugin else cli + ["ls", "--quiet"]
    engine = sp.run(probe, capture_output=True, text=True)
    if engine.returncode or (plugin and engine.stdout.strip() != "linux"):
        sys.exit("Start Docker with Linux containers, then rerun the installer.")


def normalize_origin(value, local_port):
    """Match the browser's Origin header and the OAuth callback base."""
    local = f"http://127.0.0.1:{local_port}"
    if value.removesuffix("/") == local:
        return local
    error = "Use an HTTPS origin or the default loopback address."
    try:
        url = urlsplit(value)
        port = url.port
        host = url.hostname
        if host and ":" in host:
            if not url.netloc.endswith("]") and "]:" not in url.netloc:
                sys.exit(error)
            host = f"[{IPv6Address(host)}]"
        elif host:
            host = host.encode("idna").decode("ascii")
    except ValueError:
        sys.exit(error)
    if (
        url.scheme != "https"
        or not host
        or url.path not in ("", "/")
        or url.username is not None
        or port == 0
        or url.netloc.endswith(":")
        or any(not c.isprintable() or c in " ?#$%\\" for c in value)
    ):
        sys.exit(error)
    suffix = f":{port}" if port not in (None, 443) else ""
    return f"https://{host}{suffix}"


def initial(args):
    port = args.port or 3000
    origin = args.origin or f"http://127.0.0.1:{port}"
    state = {
        "origin": origin,
        "port": port,
        "native": args.native,
        "api_port": args.api_port or 8001,
    }
    dbkey = secrets.token_hex(32)
    code = secrets.token_urlsafe(24)
    db = f"postgresql+asyncpg://csip:{dbkey}@postgres:5432/csip"
    redis = "redis://redis:6379/0"
    if args.native:
        db = os.getenv("CSIP_DATABASE_URL", "")
        redis = os.getenv("CSIP_REDIS_URL", "")
        if not db.startswith("postgresql+asyncpg://") or not redis.startswith(
            ("redis://", "rediss://")
        ):
            sys.exit(
                "Native mode needs CSIP_DATABASE_URL (postgresql+asyncpg) and CSIP_REDIS_URL. Use dedicated empty services."
            )
    private.mkdir(mode=0o700, exist_ok=True)
    env = {
        "CSIP_DEBUG": "false",
        "CSIP_ALLOW_ANONYMOUS_AUTH": "false",
        "CSIP_LOCAL_AUTH": "true",
        "CSIP_PUBLIC_ORIGIN": origin,
        "CSIP_CORS_ORIGINS": origin,
        "CSIP_SETUP_DIGEST": hashlib.sha256(code.encode()).hexdigest(),
        "CSIP_CONNECTOR_KEY": base64.urlsafe_b64encode(
            secrets.token_bytes(32)
        ).decode(),
        "CSIP_DATABASE_URL": db,
        "CSIP_REDIS_URL": redis,
        "CSIP_RATE_LIMIT_STORAGE_URL": redis,
        "CSIP_GOOGLE_REDIRECT_URI": origin + "/search",
        "CSIP_GOOGLE_CLIENT_ID": "",
        "CSIP_GOOGLE_CLIENT_SECRET": "",
        "CSIP_WORDPRESS_ORIGINS": "",
        "CSIP_OPENAI_API_KEY": "",
        "CSIP_OLLAMA_HOST": "127.0.0.1" if state["native"] else "host.docker.internal",
        "CSIP_DATAFORSEO_LOGIN": "",
        "CSIP_DATAFORSEO_PASSWORD": "",
    }
    create(env_file, "".join(k + "=" + v + "\n" for k, v in env.items()))
    create(
        private / "compose.env",
        f"CSIP_PRIVATE_DB={dbkey}\nCSIP_PRIVATE_PORT={port}\n"
        f"CSIP_PRIVATE_PROJECT=csip-{secrets.token_hex(8)}\n",
    )
    create(setup, code)
    create(control, json.dumps(state))
    return state


def wait(url, seconds=100):
    for _ in range(seconds):
        try:
            with opener.open(url, timeout=2) as res:
                return json.load(res)
        except (OSError, ValueError):
            time.sleep(1)
    sys.exit("Startup check failed at " + url + ". Inspect the service logs.")


def ready(state):
    status = wait(f"http://127.0.0.1:{state['port']}/api/v1/account")
    if "setup" not in status:
        sys.exit("Unexpected account response. Check whether the port is occupied.")
    print("Content Intelligence by Scabera is ready. Open " + state["origin"], flush=True)
    if status["setup"]:
        print(
            "Copy the one-time setup code from .csip/setup-code into the owner form.",
            flush=True,
        )
    else:
        print("Sign in with your existing account.", flush=True)


def native(state, rebuild, recover=False):
    venv = private / "venv"
    python = str(venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    front = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CSIP_", "NEXT_PUBLIC_", "CLERK_"))
    }
    server = front.copy()
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("CSIP_"):
            k, v = line.split("=", 1)
            server[k] = v
    server["PYTHONUTF8"] = "1"
    if recover:
        if not Path(python).is_file():
            sys.exit("Start the native installation before resetting the owner password.")
        recovery_command([python, "recover_owner.py"], cwd=backend, env=server)
        return
    uv = shutil.which("uv")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not uv or not npm:
        sys.exit("Native mode requires uv and Node 24 with npm.")
    worker = server.copy()
    worker["CSIP_WORKER_ONLY"] = "true"
    for name in (
        "CSIP_CONNECTOR_KEY",
        "CSIP_SETUP_DIGEST",
        "CSIP_GOOGLE_CLIENT_ID",
        "CSIP_GOOGLE_CLIENT_SECRET",
        "CSIP_GOOGLE_REDIRECT_URI",
        "CSIP_WORDPRESS_ORIGINS",
    ):
        worker[name] = ""
    front.update(
        NEXT_TELEMETRY_DISABLED="1",
        NEXT_PUBLIC_CSIP_AUTH="local",
        CSIP_NATIVE="true",
        CSIP_SERVER_API_ORIGIN=f"http://127.0.0.1:{state['api_port']}",
    )
    if not Path(python).exists():
        sp.run([uv, "venv", "--python", "3.11", str(venv)], check=True, env=front)
    stamp = private / "built"
    if rebuild or not (
        stamp.exists()
        and (web / ".next/BUILD_ID").exists()
        and (web / "node_modules").exists()
    ):
        stamp.unlink(missing_ok=True)
        sp.run(
            [uv, "pip", "install", "--python", python, "-r", "requirements.txt"],
            cwd=backend,
            env=front,
            check=True,
        )
        sp.run([npm, "ci", "--no-audit", "--no-fund"], cwd=web, env=front, check=True)
        sp.run([npm, "run", "build"], cwd=web, env=front, check=True)
        stamp.touch()
    (private / "stop.request").unlink(missing_ok=True)
    children = []
    try:
        children.append(
            sp.Popen(
                [
                    python,
                    "-m",
                    "uvicorn",
                    "main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(state["api_port"]),
                    "--no-access-log",
                ],
                cwd=backend,
                env=server,
            )
        )
        wait(front["CSIP_SERVER_API_ORIGIN"] + "/health/ready")
        children.append(
            sp.Popen(
                [
                    python,
                    "-m",
                    "celery",
                    "-A",
                    "tasks.celery_app",
                    "worker",
                    "--pool=solo",
                    "--loglevel=warning",
                    "-Q",
                    "default,crawl,seo,analysis",
                ],
                cwd=backend,
                env=worker,
            )
        )
        children.append(
            sp.Popen(
                [
                    "node",
                    "node_modules/next/dist/bin/next",
                    "start",
                    "--hostname",
                    "127.0.0.1",
                    "--port",
                    str(state["port"]),
                ],
                cwd=web,
                env=front,
            )
        )
        # Wait for the worker itself, not just its TCP broker.
        for _ in range(8):
            if any(child.poll() is not None for child in children):
                sys.exit(
                    "A Content Intelligence service exited during startup. Check the preceding log."
                )
            try:
                probe = sp.run(
                    [
                        python,
                        "-m",
                        "celery",
                        "-A",
                        "tasks.celery_app",
                        "inspect",
                        "ping",
                        "-t",
                        "3",
                    ],
                    cwd=backend,
                    env=worker,
                    timeout=22,
                    capture_output=True,
                )
                if probe.returncode == 0 and b"pong" in probe.stdout.lower():
                    break
            except sp.TimeoutExpired:
                pass
            time.sleep(2)
        else:
            sys.exit(
                "The worker did not answer its readiness probe. Check the configured Redis service."
            )
        ready(state)
        print("Keep this terminal open. Press Ctrl+C to stop.", flush=True)
        while all(child.poll() is None for child in children):
            if (private / "stop.request").exists():
                (private / "stop.request").unlink()
                return
            time.sleep(1)
        sys.exit("A Content Intelligence service exited. See the preceding log.")
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=20)


def recovery_command(command, **kwargs):
    try:
        sp.run(command, check=True, **kwargs)
    except sp.CalledProcessError as error:
        sys.exit(error.returncode)
    except KeyboardInterrupt:
        sys.exit("Recovery interrupted.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--native",
        action="store_true",
        help="Use existing dedicated PostgreSQL+pgvector and Redis services.",
    )
    parser.add_argument(
        "--origin", help="HTTPS origin behind a private reverse proxy, set on first run"
    )
    parser.add_argument("--port", type=int)
    parser.add_argument("--api-port", type=int)
    parser.add_argument("--stop", action="store_true")
    parser.add_argument(
        "--recover-owner",
        action="store_true",
        help="Reset a forgotten password from the server console",
    )
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate Compose without starting services",
    )
    args = parser.parse_args()
    os.chdir(root)
    # A shell used for another Compose project must not select its volumes.
    for key in ("COMPOSE_PROJECT_NAME", "CSIP_PRIVATE_PROJECT", "CSIP_PRIVATE_DB", "CSIP_PRIVATE_PORT"):
        os.environ.pop(key, None)
    if args.recover_owner:
        if not control.exists() or not sys.stdin.isatty():
            sys.exit("Open a terminal in your installation folder to recover the owner.")
        state = json.loads(control.read_text())
        if state["native"]:
            native(state, False, True)
            return
        args.native = False
    if (
        not args.native
        and not shutil.which("docker")
        and shutil.which("docker-compose")
    ):
        compose[:2] = ["docker-compose"]
    if not args.native and not shutil.which(compose[0]):
        sys.exit(
            "Docker Compose v2 is required. Start Docker first or see docs/SELF_HOST.md for native mode."
        )
    if args.recover_owner:
        recovery_command(compose + ["exec", "backend", "python", "recover_owner.py"])
        return
    if args.stop:
        if not control.exists():
            sys.exit("No installation found.")
        if json.loads(control.read_text())["native"]:
            (private / "stop.request").touch()
            return
        sp.run(compose + ["stop"], check=True)
        return
    if any(
        p is not None and not 1024 <= p <= 65535 for p in (args.api_port, args.port)
    ):
        sys.exit("Choose a port from 1024 to 65535.")
    state = json.loads(control.read_text()) if control.exists() else None
    if args.origin is not None:
        args.origin = normalize_origin(args.origin, state["port"] if state else args.port or 3000)
    if state is None:
        check_new_ports(args)
    if not args.native:
        check_docker(args.check)
    if state is None:
        state = initial(args)
    if state["native"] != args.native or any(
        getattr(args, k) is not None and getattr(args, k) != state[k]
        for k in ("port", "origin", "api_port")
    ):
        sys.exit("Use the existing installation settings in .csip/installation.json.")
    if args.native:
        native(state, args.rebuild)
    else:
        sp.run(compose + ["config", "--quiet"], check=True)
        if not args.check:
            sp.run(
                compose + ["up", "--build", "-d", "--wait", "--wait-timeout", "360"],
                check=True,
            )
            ready(state)


if __name__ == "__main__":
    main()
