#!/usr/bin/env python3
# Derived from Splash (github.com/incoai/splash, Apache-2.0), modified by the Splashboard authors.
# See LICENSE.splash and NOTICE in scripts/fake_splash.
"""Fake splash/install/launcher.py: `splash --version`, `splash serve` and
the agent subcommands, with the real argument parsing, help text and
launcher checks (locks, port probe, device check, installer run).

`serve` runs the fake installer (install/models.py prepare) for the
selection, as the real launcher does, then the fake server in this process
(the real one execs server/server.py, so the PID is the same either way).
Set FAKE_SPLASH_SKIP_INSTALL=1 to skip the installer step.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "install"

from server import serve_options

from . import models as model_artifacts
from . import paths

PORT = serve_options.DEFAULT_PORT
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)
# install/clients.py INSTALL_URLS keys, in its order.
CLIENTS = ("claude", "opencode", "codex", "hermes", "pi")
DESCRIPTION = "Serve in the foreground, or connect an installed agent to the local server."


class LauncherError(RuntimeError):
    """A refusal of the launcher's. said: whether the program that failed printed
    it already (launcher.py, 1.6.0), so the launcher does not print it again."""

    def __init__(self, message: str, *, said: bool = False):
        super().__init__(message)
        self.said = said


class StopSignal(KeyboardInterrupt):
    def __init__(self, number: int):
        super().__init__(number)
        self.number = number


def _interrupt(number: int, _frame: object) -> None:
    raise StopSignal(number)


def _run_held(command: list[str], *, relay: Any = None, **options: Any) -> int:
    """launcher.py _run_held: spawn with the stop signals blocked. With `relay`,
    each line of its output goes there as it comes (1.6.0)."""
    signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
    if relay is not None:
        options |= {"stdout": subprocess.PIPE, "text": True, "errors": "replace"}
    try:
        with subprocess.Popen(command, **options) as program:
            try:
                signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)
                for line in program.stdout if relay is not None and program.stdout else ():
                    relay(line)
                return program.wait()
            except BaseException:
                program.kill()
                raise
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)


def _base_url(port: int) -> str:
    return f"http://127.0.0.1:{port}"


def _request_json(path: str, timeout: float = 2, *, port: int = PORT) -> Any:
    request = urllib.request.Request(_base_url(port) + path)
    if key := os.environ.get("SPLASH_API_KEY"):
        request.add_header("Authorization", f"Bearer {key}")
    try:
        # 1.6.0: the server is on loopback, so no proxy receives its key.
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise LauncherError("Splash authentication failed; set SPLASH_API_KEY to the server's key") from None
        return None
    except (OSError, UnicodeDecodeError, ValueError, http.client.HTTPException):
        return None


def _version() -> str:
    return "Splash " + str(json.loads((paths.ROOT / "release.json").read_text())["version"])


def _parse_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def _local_path(value: str) -> str:
    """launcher.py _local_path (1.5.0): absolute, a GGUF's own name kept."""
    return str(Path(value).expanduser().absolute())


# server/protocol.py LEAST_GPU_SHARE_PERCENT (1.8.1).
LEAST_GPU_SHARE_PERCENT = 50


def _parse_gpu_share(value: str) -> int:
    """server/serve_options.py parse_gpu_share (1.8.1): a whole percent, 50 to 100."""
    try:
        percent = int(value)
    except ValueError:
        percent = 0
    if not LEAST_GPU_SHARE_PERCENT <= percent <= 100:
        raise argparse.ArgumentTypeError(f"must be a whole percent from {LEAST_GPU_SHARE_PERCENT} to 100")
    return percent


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """install/launcher.py parse_args (1.5.0), with the same help text and groups.
    An agent command takes its own --port (#311); the agent's --port goes after --.
    From 1.5.0 serve takes no abbreviated option names, and --model-dir serves local
    files (with --mmproj, a GGUF's projector) without the Hub."""
    argv = list(sys.argv[1:] if argv is None else argv)
    client_args: list[str] = []
    is_client = bool(argv and argv[0] in CLIENTS)
    if not is_client and "--" in argv:
        boundary = argv.index("--")
        argv, client_args = argv[:boundary], argv[boundary + 1 :]
    parser = argparse.ArgumentParser(
        prog="splash",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Quick start:\n"
            "  splash serve --model unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M\n"
            "  splash opencode  # in another terminal, after Ready\n\n"
            "Use splash serve --help for server settings. An agent command takes\n"
            "--port PORT for a server on another port and passes every other\n"
            "argument, including --help, to the installed agent. To pass the\n"
            "agent's own --port, start its arguments with --:\n"
            "  splash opencode --port 8001 -- --port 4096"
        ),
    )
    parser.add_argument("--version", action="version", version=_version())
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser(
        "serve",
        help="run the local server; Ctrl+C stops it",
        description="Load an upstream or local model with its DFlash2 draft, and serve in the foreground.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  splash serve --model unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M\n"
            "  splash serve --model unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M --max-context 128K\n\n"
            "SIZE is bytes, or a number with K, M or G (1024-based), such as 28G.\n"
            "DURATION is seconds, or a number with s, m or h, such as 30m.\n\n"
            "After Ready, open http://127.0.0.1:PORT in a browser on this Mac, or\n"
            "connect an installed agent; both reach the server on loopback, which\n"
            "the default --host and 0.0.0.0 include. The startup summary and\n"
            "/status report the effective context limit; a client may impose a\n"
            "smaller one. Keep this terminal open; Ctrl+C stops serving."
        ),
        allow_abbrev=False,
    )
    groups = serve_options.option_groups(server)
    model = groups["model"]
    model.add_argument(
        "--model",
        type=serve_options.parse_model_id,
        required=True,
        metavar="OWNER/REPO[:VARIANT]",
        help="upstream Hugging Face model, with a GGUF variant after ':' (e.g. :UD-Q4_K_M); "
        "with --model-dir, the ID reported by the API",
    )
    model.add_argument(
        "--model-dir",
        type=_local_path,
        metavar="PATH",
        help="prepare a local GGUF file or GGUF/MLX model directory without Hub access",
    )
    model.add_argument(
        "--mmproj",
        type=_local_path,
        metavar="FILE",
        help="local GGUF vision projector (requires --model-dir)",
    )
    # 1.8.1: a local PEFT LoRA adapter, applied at runtime.
    model.add_argument(
        "--lora",
        type=_local_path,
        metavar="DIR",
        help="local PEFT LoRA adapter directory for a Hub or local model, "
        "applied at runtime without changing its weights",
    )
    model.add_argument(
        "--revision",
        metavar="REVISION",
        help="model branch, tag or commit (default: the repository's default branch)",
    )
    model.add_argument(
        "--draft-model",
        type=model_artifacts.parse_draft_model,
        metavar="DRAFT",
        help="override the family's default DFlash2 draft with a repository or local "
        "directory containing BF16 draft weights (a local directory with --model-dir)",
    )
    # 1.8.0: the draft's branch, tag or commit.
    model.add_argument(
        "--draft-revision",
        metavar="REVISION",
        help="draft repository branch, tag or commit (default: its default branch)",
    )
    model.add_argument(
        "--language-only",
        action="store_true",
        help="skip vision preparation and loading; image and PDF input is refused",
    )
    model.add_argument(
        "--offline",
        action="store_true",
        help="start the installed model without contacting the Hugging Face Hub (as HF_HUB_OFFLINE=1)",
    )
    groups["network"].add_argument(
        "--port",
        type=_parse_port,
        help=f"HTTP port (default: SPLASH_PORT or {serve_options.DEFAULT_PORT})",
    )
    # 1.8.1: the share of the time the engine keeps the GPU at work.
    groups["requests"].add_argument(
        "--gpu-share",
        type=_parse_gpu_share,
        default=100,
        metavar="PERCENT",
        help="the share of the time the engine keeps the GPU at work, "
        f"{LEAST_GPU_SHARE_PERCENT} to 100: below 100 each command, prefill "
        "or decode, owes a pause of its time times 100 / PERCENT - 1, which "
        "the engine waits once 50 ms is owed, so that the GPU draws less "
        "power and the fans may slow down while answers come about that "
        "much slower (default: 100, no pauses)",
    )
    serve_options.add_serve_arguments(server, groups)
    for name in CLIENTS:
        client = commands.add_parser(
            name,
            help=f"connect {name} to the running server",
            add_help=False,
            allow_abbrev=False,
        )
        client.add_argument(
            "--port",
            type=_parse_port,
            help=f"server port (default: SPLASH_PORT or {serve_options.DEFAULT_PORT})",
        )
    if is_client:
        # Only --port belongs to Splash; the agent keeps every other argument.
        args, client_args = parser.parse_known_args(argv)
        if client_args[:1] == ["--"]:
            client_args = client_args[1:]
    else:
        args = parser.parse_args(argv)
    # An explicit --port wins; SPLASH_PORT is read only without one.
    args.explicit_port = args.port is not None
    if not args.explicit_port:
        try:
            args.port = _parse_port(os.environ.get("SPLASH_PORT", str(serve_options.DEFAULT_PORT)))
        except argparse.ArgumentTypeError as error:
            parser.error(f"SPLASH_PORT: {error}")
    if args.command == "serve":
        if args.model_dir is not None:
            for flag, value in (("--revision", args.revision), ("--draft-revision", args.draft_revision)):
                if value is not None:
                    parser.error(f"{flag} cannot be used with --model-dir")
            if args.draft_model is not None and not Path(args.draft_model).is_dir():
                parser.error("--draft-model must be a local DFlash2 draft directory with --model-dir")
        elif args.mmproj is not None:
            parser.error("--mmproj requires --model-dir")
        if args.mmproj is not None and args.language_only:
            parser.error("--mmproj cannot be used with --language-only")
        serve_options.check_serve_arguments(parser, args)
    if client_args and args.command == "serve":
        parser.error("arguments after -- are only supported for coding clients")
    args.client_args = client_args
    return args


def _serve_lock_owner(lock: Any) -> str:
    try:
        lock.seek(0)
        owner = json.load(lock)
    except (OSError, UnicodeError, ValueError):
        return ""
    if not isinstance(owner, dict):
        return ""
    pid, model, port = owner.get("pid"), owner.get("model"), owner.get("port")
    if (
        type(pid) is not int
        or pid <= 0
        or not isinstance(model, str)
        or not model
        or not model.isprintable()
        or type(port) is not int
        or not 1 <= port <= 65535
    ):
        return ""
    return f" (PID {pid}, model {model}, port {port})"


def _check_port(host: str, port: int) -> None:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((host, port))
        address = probe.getsockname()[0]
    if address == "0.0.0.0":  # noqa: S104 - install/launcher.py _check_port
        address = "127.0.0.1"
    with socket.socket() as client:
        client.settimeout(1)
        if client.connect_ex((address, port)) == 0:
            raise OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))


def _device_check() -> None:
    """launcher.py _ensure_installed: the engine's own device check runs
    before any download."""
    check = subprocess.run([str(paths.BINARY), "device-check"], capture_output=True, text=True, check=False)
    if check.returncode:
        report = check.stderr.strip()
        raise LauncherError(
            report.splitlines()[-1].removeprefix("error: ")
            if check.returncode > 0 and report
            else f"the engine's device check failed: {report or f'status {check.returncode}'}"
        )


def _ensure_installed(selection: model_artifacts.Selection) -> None:
    _device_check()
    if os.environ.get("FAKE_SPLASH_SKIP_INSTALL") == "1":
        return
    command = [
        str(paths.PYTHON),
        str(paths.ROOT / "install/models.py"),
        "--models",
        str(selection.models_root),
        "--model",
        selection.model,
        "prepare",
    ]
    for flag, value in (("--revision", selection.revision), ("--draft-model", selection.draft_model)):
        if value is not None:
            command[-1:-1] = [flag, value]
    if selection.language_only:
        command.insert(-1, "--language-only")
    # launcher.py _ensure_installed (1.6.0): the installer's messages go on to the
    # terminal; its failure, an error event, is the installer's own to print on
    # stderr, so the launcher says nothing more.
    failure = None

    def relay(line: str) -> None:
        nonlocal failure
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if isinstance(event, dict) and event.get("event") == "error":
            failure = event["message"]
        else:
            sys.stdout.write(line)
            sys.stdout.flush()

    if _run_held(command, cwd=paths.ROOT, relay=relay):
        if failure is None:
            raise LauncherError("model download or verification failed")
        raise LauncherError(failure, said=True)


def serve(args: argparse.Namespace, argv: list[str]) -> int:
    for number in STOP_SIGNALS:
        signal.signal(number, _interrupt)
    if args.offline:
        os.environ["HF_HUB_OFFLINE"] = "1"
    paths.RUNTIME.mkdir(parents=True, exist_ok=True)
    with (
        (paths.RUNTIME / "serve.lock").open("a+") as installation,
        (paths.RUNTIME / f"serve-{args.port}.lock").open("a+") as lock,
    ):
        try:
            fcntl.flock(installation, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LauncherError(
                "Splash installation is busy; stop the running server or wait for the upgrade to finish"
            ) from None
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LauncherError(
                f"Splash is already serving{_serve_lock_owner(lock)}; stop it with Ctrl+C first"
            ) from None
        lock.seek(0)
        lock.truncate()
        json.dump({"pid": os.getpid(), "model": args.model, "port": args.port}, lock)
        lock.flush()
        try:
            _check_port(args.host, args.port)
        except OSError as error:
            raise LauncherError(f"cannot bind {args.host}:{args.port}: {error}") from None
        if args.model_dir is not None:
            # launcher.py _prepare_local_model (1.5.0): the fake checks only that the
            # files exist; it serves them as the model the ID names.
            _device_check()
            for path in (args.model_dir, args.mmproj):
                if path is not None and not Path(path).exists():
                    # launcher.py _prepare_local_model (1.6.0) words the refusal itself.
                    raise LauncherError(f"cannot prepare {args.model_dir}: {path} is not a file")
        else:
            selection = model_artifacts.Selection.of(
                paths.MODELS,
                args.model,
                revision=args.revision,
                language_only=args.language_only,
                draft_model=args.draft_model,
            )
            _ensure_installed(selection)
        from server import fake_server

        return fake_server.serve(args, argv)


def coding_client(args: argparse.Namespace) -> int:
    """Reads /v1/models like the real launcher and prints its banners, then
    prints the client it would exec as one JSON line instead of exec'ing."""
    listing = _request_json("/v1/models", port=args.port)
    if listing is None:
        message = (
            f"No ready Splash server at {_base_url(args.port)}. "
            "Run 'splash serve --model <HF_REPO_ID>' in another terminal first."
        )
        # OpenCode and Hermes have a --port of their own, which goes after --.
        if args.explicit_port:
            message += f" If --port was meant for {args.command} itself, put it after --."
        raise LauncherError(message)
    models = listing.get("data", []) if isinstance(listing, dict) else []
    if (
        not isinstance(models, list)
        or not models
        or not isinstance(models[0], dict)
        or models[0].get("owned_by") != "splash"
        or type(models[0].get("context_length")) is not int
        or models[0]["context_length"] <= 0
    ):
        raise LauncherError("Could not identify the local Splash server")
    model, context = models[0].get("id"), models[0]["context_length"]
    print(f"Starting {args.command}: {model} · {context:,} context tokens", flush=True)
    if args.command == "claude":
        print("Claude hosted WebSearch is unavailable. WebFetch, local tools and MCP are unchanged.", flush=True)
    elif args.command == "codex":
        print(
            "Codex hosted WebSearch is disabled: Splash does not provide "
            "OpenAI's search service. Local tools and MCP are unchanged.",
            flush=True,
        )
    print(
        json.dumps(
            {
                "fake_exec": args.command,
                "base_url": _base_url(args.port),
                "model": model,
                "context": context,
                "input_modalities": models[0].get("input_modalities"),
                "args": args.client_args,
            }
        ),
        flush=True,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(raw)
    try:
        return serve(args, raw) if args.command == "serve" else coding_client(args)
    except LauncherError as error:
        if not error.said:
            print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except StopSignal as stop:
        return 128 + stop.number
    except KeyboardInterrupt:
        return 128 + signal.SIGINT


if __name__ == "__main__":
    raise SystemExit(main())
