"""Build the exact `splash serve` argv and environment.

Like Splash's own `serve_argv`, an option is passed only when its value differs
from Splash's default, so the command line shows what was actually chosen
(`--max-cache-disk 0` included: the SSD cache is on unless it is turned off). The
internal key goes in the environment only; `--host`/`--allowed-*` and the user's
API key are never passed to the engine (the manager enforces them on its port).
"""

from __future__ import annotations

import os
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..paths import FAKE_DATA_ENV, tmp_dir_for
from ..secrets import REDACTED, SecretName, SecretStore
from ..settings import parsers as p
from ..settings.effective import EffectiveServe, effective_serve
from ..settings.model import ExtraFlag
from ..settings.store import SettingsStore
from ..settings.validation import (
    HISTORY_NEEDS_CACHE,
    PERSISTENT_NEEDS_CACHE,
    REASONING_EFFORT_CONFLICT,
    WRITES_NEED_CACHE,
    managed_flag_for,
    nvfp4_refusal,
)

ENGINE_HOST = "127.0.0.1"
INTERNAL_PORT_RANGE = range(18000, 19000)

# Inherited variables the manager always replaces or removes: Splash reads SPLASH_*
# itself (SPLASH_DEFAULT_REASONING_EFFORT would silently become the default), and a
# stray PYTHONPATH/PYTHONHOME would break the bundled Python.
_SCRUBBED_PREFIXES = ("SPLASH_",)
_SCRUBBED = frozenset({"PYTHONPATH", "PYTHONHOME", "HF_HUB_CACHE", "HF_HUB_OFFLINE", "TMPDIR"})
SECRET_ENV = frozenset({"SPLASH_API_KEY", "HF_TOKEN"})


class LaunchError(ValueError):
    """The effective settings cannot produce a valid command (validation should prevent it)."""


@dataclass(frozen=True)
class LaunchSpec:
    argv: tuple[str, ...]
    env: Mapping[str, str]
    # Variables the manager set (as opposed to inherited), for display.
    set_env: tuple[str, ...]
    directories: tuple[Path, ...] = field(default_factory=tuple)

    def display(self) -> str:
        """The command line plus the variables the manager set, secrets redacted."""
        parts = [
            f"{k}={REDACTED if k in SECRET_ENV else shlex.quote(self.env[k])}" for k in self.set_env
        ]
        return " ".join([*parts, shlex.join(self.argv)])

    def redacted_env(self) -> dict[str, str]:
        return {k: (REDACTED if k in SECRET_ENV else self.env[k]) for k in self.set_env}


def _opt(flag: str, value: str) -> list[str]:
    # A value argparse would read as an option (an alias such as "-x") is joined with '='.
    return [f"{flag}={value}"] if value.startswith("-") else [flag, value]


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def serve_flags(
    serve: EffectiveServe,
    *,
    cache_dir: Path,
    extra_flags: Sequence[ExtraFlag] = (),
) -> list[str]:
    """Every option after `--model/--port/--host/--no-webui`, in a fixed order."""
    if refusal := p.package_refusal(serve.model):
        raise LaunchError(refusal)
    if serve.announce_served_name and not serve.served_model_names:
        raise LaunchError("--announce-served-name needs --served-model-name")
    cache_disk = p.parse_max_cache_disk(serve.max_cache_disk)
    if serve.persistent_cache and cache_disk == 0:
        raise LaunchError(PERSISTENT_NEEDS_CACHE)
    cache_writes = p.parse_max_cache_disk_writes(serve.max_cache_disk_writes)
    if cache_writes and cache_disk == 0:
        raise LaunchError(WRITES_NEED_CACHE)
    spacing = p.parse_cache_history_spacing(serve.cache_history_spacing)
    if spacing != p.DEFAULT_CACHE_HISTORY_SPACING and cache_disk == 0:
        raise LaunchError(HISTORY_NEEDS_CACHE)
    if serve.kv_format == "nvfp4" and (refusal := nvfp4_refusal(serve.model)):
        raise LaunchError(refusal)

    argv: list[str] = []
    if serve.revision:
        argv += _opt("--revision", serve.revision)
    if serve.draft_model:
        argv += _opt("--draft-model", serve.draft_model)
    if serve.draft_revision:
        argv += _opt("--draft-revision", serve.draft_revision)
    if serve.language_only:
        argv.append("--language-only")
    if serve.offline:
        argv.append("--offline")
    for alias in serve.served_model_names:
        argv += _opt("--served-model-name", p.parse_served_model_name(alias))
    if serve.announce_served_name:
        argv.append("--announce-served-name")
    if serve.default_reasoning_effort is not None:
        if serve.reasoning_effort is not None:
            # Splash refuses both: the second sets every request's effort, which
            # leaves none for the first to default.
            raise LaunchError(REASONING_EFFORT_CONFLICT)
        argv += [
            "--default-reasoning-effort",
            p.parse_reasoning_effort(serve.default_reasoning_effort),
        ]
    if serve.reasoning_effort is not None:
        argv += ["--reasoning-effort", p.parse_reasoning_effort(serve.reasoning_effort)]
    if serve.thinking_token_budget is not None:
        argv += [
            "--thinking-token-budget",
            str(p.parse_thinking_token_budget(str(serve.thinking_token_budget))),
        ]
    if serve.thinking_end_text is not None:
        argv += _opt("--thinking-end-text", p.check_thinking_end_text(serve.thinking_end_text))
    if p.parse_strict_thinking(serve.strict_thinking) != "off":
        argv += ["--strict-thinking", serve.strict_thinking]
    if p.parse_kv_format(serve.kv_format) != "int8":
        argv += ["--kv-format", serve.kv_format]
    if p.parse_state_format(serve.state_format) != "fp32":
        argv += ["--state-format", serve.state_format]
    if p.parse_cached_states(serve.cached_states) != "int8":
        argv += ["--cached-states", serve.cached_states]
    # "default" passes nothing: the model's own (bf16 for Inkling 2 and Qwen4).
    if serve.activations != "default":
        argv += ["--activations", p.parse_activations(serve.activations)]
    if p.parse_weights(serve.weights) != "original":
        argv += ["--weights", serve.weights]
    if p.parse_ple_file_cache(serve.ple_file_cache) != "auto":
        argv += ["--ple-file-cache", serve.ple_file_cache]
    if serve.loop_adapter:
        argv += _opt("--loop-adapter", p.parse_loop_adapter(serve.loop_adapter))
    if serve.lora:
        argv += _opt("--lora", p.parse_lora(serve.lora))
    if serve.chat_template_file:
        argv += _opt("--chat-template-file", p.parse_chat_template_file(serve.chat_template_file))
    if p.parse_max_memory(serve.max_memory) is not None:
        argv += ["--max-memory", serve.max_memory.strip()]
    # The streamed stores: auto, Splash's default, passes nothing; off and a size do.
    for flag, text, parse in (
        ("--expert-memory", serve.expert_memory, p.parse_expert_memory),
        ("--ple-memory", serve.ple_memory, p.parse_ple_memory),
        ("--sparse-kv-memory", serve.sparse_kv_memory, p.parse_sparse_kv_memory),
    ):
        if (store := parse(text)) is not None:
            argv += [flag, store if isinstance(store, str) else text.strip()]
    # Auto is Splash's default; 0 (off) and a size are passed.
    if cache_disk is not None:
        argv += ["--max-cache-disk", serve.max_cache_disk.strip()]
    if cache_writes:
        argv += ["--max-cache-disk-writes", serve.max_cache_disk_writes.strip()]
    if spacing != p.DEFAULT_CACHE_HISTORY_SPACING:
        argv += ["--cache-history-spacing", serve.cache_history_spacing.strip()]
    if serve.persistent_cache:
        argv += ["--persistent-cache", "--cache-dir", str(cache_dir)]
    if p.parse_max_context(serve.max_context) is not None:
        argv += ["--max-context", serve.max_context.strip()]
    if p.parse_decode_share(repr(serve.decode_share)) != p.DEFAULT_DECODE_SHARE:
        argv += ["--decode-share", _number(serve.decode_share)]
    if p.parse_decode_gap(str(serve.decode_gap)) != p.DEFAULT_DECODE_GAP_MS:
        argv += ["--decode-gap", str(serve.decode_gap)]
    if p.parse_gpu_share(str(serve.gpu_share)) != p.DEFAULT_GPU_SHARE:
        argv += ["--gpu-share", str(serve.gpu_share)]
    if p.parse_request_size(serve.max_request_size) != p.DEFAULT_MAX_REQUEST_BYTES:
        argv += ["--max-request-size", serve.max_request_size.strip()]
    if p.parse_max_image_pixels(str(serve.max_image_pixels)) != p.MAX_IMAGE_PIXELS:
        argv += ["--max-image-pixels", str(serve.max_image_pixels)]
    if serve.request_timeout is not None:
        argv += ["--request-timeout", _number(p.parse_request_timeout(repr(serve.request_timeout)))]
    if serve.queue_size is not None:
        argv += ["--queue-size", str(p.parse_queue_size(str(serve.queue_size)))]
    requests = p.parse_concurrent_requests(str(serve.max_concurrent_requests))
    if requests != p.DEFAULT_CONCURRENT_REQUESTS:
        argv += ["--max-concurrent-requests", str(requests)]
    if p.parse_idle_release(serve.idle_release) != p.DEFAULT_IDLE_RELEASE_S:
        argv += ["--idle-release", serve.idle_release.strip()]
    if p.parse_shutdown_timeout(serve.shutdown_timeout) != p.DEFAULT_SHUTDOWN_TIMEOUT_S:
        argv += ["--shutdown-timeout", serve.shutdown_timeout.strip()]
    if serve.disable_ane:
        argv.append("--disable-ane")
    if p.parse_verify_rows(serve.verify_rows) != "auto":
        argv += ["--verify-rows", serve.verify_rows]
    if serve.allow_idle_sleep:
        argv.append("--allow-idle-sleep")
    for extra in extra_flags:
        # Validation refuses these on save; refuse here too so a hand-edited
        # settings.json cannot rebind the engine (`--hos 0.0.0.0`) or put a key on
        # its command line (`--api-k …`) through an argparse abbreviation.
        managed = managed_flag_for(extra.flag)
        if managed is not None:
            raise LaunchError(f"{extra.flag} in engine.extra_flags overrides {managed}")
        argv += [extra.flag] if extra.value is None else _opt(extra.flag, extra.value)
    return argv


def engine_env(
    *,
    internal_key: str,
    models_dir: Path,
    cache_dir: Path,
    offline: bool = False,
    hf_token: str | None = None,
    hf_endpoint: str | None = None,
    crash_trace: bool = False,
    base_env: Mapping[str, str] | None = None,
) -> tuple[dict[str, str], tuple[str, ...]]:
    """The engine's environment and the names of the variables the manager set."""
    base = dict(os.environ if base_env is None else base_env)
    env = {
        k: v
        for k, v in base.items()
        if (not k.startswith(_SCRUBBED_PREFIXES) and k not in _SCRUBBED) or k == FAKE_DATA_ENV
    }
    ours: dict[str, str] = {
        "HF_HUB_CACHE": str(models_dir),
        "TMPDIR": str(tmp_dir_for(cache_dir)),
        "SPLASH_API_KEY": p.parse_api_key(internal_key),
    }
    if hf_token:
        ours["HF_TOKEN"] = hf_token
    if offline:
        ours["HF_HUB_OFFLINE"] = "1"
    if hf_endpoint:
        ours["HF_ENDPOINT"] = hf_endpoint
    if crash_trace:
        ours["SPLASH_CRASH_TRACE"] = "1"
    ours["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(ours)
    return env, tuple(ours)


def build_launch(
    serve: EffectiveServe,
    *,
    cli: Path | str,
    internal_port: int,
    internal_key: str,
    models_dir: Path,
    cache_dir: Path,
    extra_flags: Sequence[ExtraFlag] = (),
    hf_token: str | None = None,
    hf_endpoint: str | None = None,
    crash_trace: bool = False,
    base_env: Mapping[str, str] | None = None,
) -> LaunchSpec:
    p.parse_model_id(serve.model)
    port = p.parse_port(str(internal_port))
    argv = [
        str(cli),
        "serve",
        "--model",
        serve.model,
        "--port",
        str(port),
        "--host",
        ENGINE_HOST,
        "--no-webui",
        *serve_flags(serve, cache_dir=cache_dir, extra_flags=extra_flags),
    ]
    env, set_env = engine_env(
        internal_key=internal_key,
        models_dir=models_dir,
        cache_dir=cache_dir,
        offline=serve.offline,
        hf_token=hf_token,
        hf_endpoint=hf_endpoint,
        crash_trace=crash_trace,
        base_env=base_env,
    )
    return LaunchSpec(
        argv=tuple(argv),
        env=env,
        set_env=set_env,
        directories=(models_dir, cache_dir, tmp_dir_for(cache_dir)),
    )


def build_launch_for_model(
    store: SettingsStore,
    secrets: SecretStore,
    model_id: str,
    *,
    cli: Path | str,
    internal_port: int,
    internal_key: str,
    base_env: Mapping[str, str] | None = None,
) -> LaunchSpec:
    """The launch for `model_id` from the current settings and Keychain secrets."""
    doc = store.current
    glob = doc.global_
    return build_launch(
        effective_serve(doc, model_id),
        cli=cli,
        internal_port=internal_port,
        internal_key=internal_key,
        models_dir=store.models_dir(),
        cache_dir=store.cache_dir(),
        extra_flags=glob.engine.extra_flags,
        hf_token=secrets.get(SecretName.HF_TOKEN),
        hf_endpoint=glob.hf.endpoint,
        crash_trace=glob.advanced.crash_trace,
        base_env=base_env,
    )
