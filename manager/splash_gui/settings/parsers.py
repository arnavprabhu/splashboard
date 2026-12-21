"""Mirrors of Splash's option parsers.

Each function reproduces the logic and error message of its counterpart in
splash/server/serve_options.py, server/origins.py, server/frontend.py and
install/models.py at tag 1.8.0, so the GUI refuses exactly what Splash refuses.
The parity test runs both under Splash's bundled Python when it is installed.
Functions raise `ValueError` where Splash raises `argparse.ArgumentTypeError`.
"""

from __future__ import annotations

import ipaddress
import math
import os
import re
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

# serve_options.py
REASONING_EFFORTS: tuple[str, ...] = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
# The models' native window, the most context without --max-context, and the
# most --max-context takes (serve_options.py MAX_CONTEXT_TOKENS, 1.7.6): Qwen4-35B-A3B's
# own window, and past the others' native window what YaRN stretches it to
# (1,010,000 of them at most, which the engine checks).
MAX_CONTEXT_TOKENS = 262144
MAX_SERVED_CONTEXT_TOKENS = 1048576
# --cache-history-spacing (1.7.5): the SSD cache's sparse history's spacing, 8K by
# default and 4K at least (serve_options.py DEFAULT/MIN_CACHE_HISTORY_SPACING).
DEFAULT_CACHE_HISTORY_SPACING = 8192
MIN_CACHE_HISTORY_SPACING = 4096
# --shutdown-timeout (1.7.4): what a stop gives running requests to finish, 5 s by
# default and 15 at most; 0 or off ends them at once.
DEFAULT_SHUTDOWN_TIMEOUT_S = 5.0
MAX_SHUTDOWN_TIMEOUT_S = 15.0
# The suffixes of a --max-context: K, 1024 tokens, and M, a million.
_CONTEXT_UNITS = {"K": 1024, "M": 1000000}
VERIFY_ROWS: tuple[str, ...] = ("auto", "all")
DEFAULT_MAX_REQUEST_BYTES = 128 * 1024 * 1024
# --queue-size (1.9.0): auto, None here, admits twice the lanes, at least 32
# (serve_options.py queue_size).
DEFAULT_QUEUE_SIZE = 32
# --decode-gap (1.9.0): the longest a decode lane waits between steps while others
# prefill, whole milliseconds 1 to 30000 (SUPERVISION.loop_stall_ms, 500).
DEFAULT_DECODE_GAP_MS = 500
MAX_DECODE_GAP_MS = 30_000
# --ple-file-cache (on|off from 1.8.0; auto, the default, from 1.9.0) and
# --strict-thinking (a switch from 1.7.8; auto|on|off from 1.9.0, off by default).
PLE_FILE_CACHE: tuple[str, ...] = ("auto", "on", "off")
STRICT_THINKING: tuple[str, ...] = ("off", "auto", "on")
DEFAULT_DECODE_SHARE = 0.5  # the engine's default when --decode-share is absent
# --gpu-share (1.8.1): the share of time the engine keeps the GPU at work, a whole
# percent 50 to 100; 100 (the default) owes no pause. protocol.py LEAST_GPU_SHARE_PERCENT.
DEFAULT_GPU_SHARE = 100
LEAST_GPU_SHARE_PERCENT = 50
# --idle-release's default, "10m" (serve_options.py help; 1.2.1 release notes).
DEFAULT_IDLE_RELEASE = "10m"
DEFAULT_IDLE_RELEASE_S = 600.0
# nvfp4 (1.8.0) is Qwen4-35B-A3B's alone: the engine refuses it for another family.
KV_FORMATS: tuple[str, ...] = ("int8", "bf16", "nvfp4")
NVFP4_KV_FAMILIES = frozenset({"Qwen4-35B-A3B"})
STATE_FORMATS: tuple[str, ...] = ("fp32", "bf16")
# --cached-states and --activations (serve_options.py, 1.7.0 and 1.7.1). From 1.7.4
# --activations has no default of its own: a start without it takes the model's
# (bf16 for Inkling 2 and, from 1.7.6, Qwen4-35B-A3B; auto for the others), which the
# settings call "default" and never pass.
CACHED_STATES: tuple[str, ...] = ("int8", "exact")
ACTIVATIONS: tuple[str, ...] = ("auto", "bf16")
ACTIVATION_SETTINGS: tuple[str, ...] = ("default", *ACTIVATIONS)
BF16_ACTIVATION_FAMILIES = frozenset({"Inkling-2-Mini", "Qwen4-35B-A3B", "Muse-Glimmer-1.5-30B"})
# --weights (1.7.4): original loads every weight as its files store it; auto loads
# BF16 and F16 projections, experts and the output head as Q8_0.
WEIGHTS: tuple[str, ...] = ("original", "auto")
# The requests the engine decodes at once: four unless --max-concurrent-requests
# says otherwise, 64 at most from 1.9.0 (serve_options.py DEFAULT/MAX_CONCURRENT_REQUESTS).
DEFAULT_CONCURRENT_REQUESTS = 4
MAX_CONCURRENT_REQUESTS = 64
# server/backend.py THINK_END and protocol.py MAX_THINKING_END_TOKENS.
THINK_END = "</think>"
MAX_THINKING_END_TOKENS = 64
# images.py
MIN_IMAGE_PIXELS = 65_536
MAX_IMAGE_PIXELS = 4_194_304
# frontend.py
MIN_FLOAT32_SUBNORMAL = float.fromhex("0x1p-149")
FLOAT32_MAX = float.fromhex("0x1.fffffep127")
PRIORITIES: tuple[str, ...] = ("foreground", "normal", "background")
MAX_STOP_SEQUENCES = 4
# models.py
REPO_ID = re.compile(
    r"[A-Za-z0-9_](?:[A-Za-z0-9._-]*[A-Za-z0-9_])?/"
    r"[A-Za-z0-9_](?:[A-Za-z0-9._-]{0,94}[A-Za-z0-9_])?"
)
VARIANT_SEPARATOR = ":"
VARIANT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# origins.py
ANY_ORIGIN = "*"
DEFAULT_PORTS = {"http": 80, "https": 443}

_SIZE_UNITS = {
    unit + suffix: 1024**power
    for power, unit in enumerate(("K", "M", "G"), 1)
    for suffix in ("", "B", "IB")
}
# A size's number: whole, or with a fraction before a unit (2.5G).
_SIZE_NUMBER = re.compile(r"\d+(\.\d+)?")


def _token_count(text: str) -> int:
    """An uppercase token count with an optional K or M suffix; 0 for text that is none."""
    number, multiplier = text, 1
    if text[-1:] in _CONTEXT_UNITS:
        number, multiplier = text[:-1], _CONTEXT_UNITS[text[-1]]
    try:
        return int(number) * multiplier
    except ValueError:
        return 0


def parse_max_context(value: str) -> int | None:
    """'auto' (None), or a token count with an optional K (1024 tokens) or M
    (a million) suffix, up to MAX_SERVED_CONTEXT_TOKENS: the most any family serves,
    its native window or, past it, what YaRN stretches it to."""
    normalized = value.strip().upper()
    if normalized == "AUTO":
        return None
    tokens = _token_count(normalized)
    if not 1 <= tokens <= MAX_SERVED_CONTEXT_TOKENS:
        raise ValueError(
            f"must be 'auto' or a token count up to {MAX_SERVED_CONTEXT_TOKENS}, "
            "such as 100K or 1M (K = 1024 tokens, M = 1000000 tokens)"
        )
    return tokens


def parse_cache_history_spacing(value: str) -> int:
    """A token count with an optional K or M suffix, from MIN_CACHE_HISTORY_SPACING up
    to MAX_SERVED_CONTEXT_TOKENS."""
    tokens = _token_count(value.strip().upper())
    if not MIN_CACHE_HISTORY_SPACING <= tokens <= MAX_SERVED_CONTEXT_TOKENS:
        raise ValueError(
            f"must be a token count from 4K up to {MAX_SERVED_CONTEXT_TOKENS}, "
            "such as 8K or 16K (K = 1024 tokens)"
        )
    return tokens


def parse_max_memory(value: str) -> int | None:
    """'auto' (None), or a byte count with an optional K, M or G suffix; a count
    with a suffix may have a fraction (2.5G), rounded down to whole bytes."""
    normalized = value.strip().upper()
    if normalized == "AUTO":
        return None
    multiplier = 1
    for suffix in sorted(_SIZE_UNITS, key=len, reverse=True):
        if normalized.endswith(suffix):
            normalized, multiplier = normalized[: -len(suffix)], _SIZE_UNITS[suffix]
            break
    number = _SIZE_NUMBER.fullmatch(normalized)
    size = 0
    if number and (multiplier > 1 or not number.group(1)):
        size = int(Decimal(normalized) * multiplier)
    if not 1 <= size <= 2**63 - 1:
        raise ValueError("must be 'auto' or a positive byte count such as 32G or 2.5G")
    return size


def parse_max_cache_disk(value: str) -> int | None:
    """'auto' (None), 0 for no SSD cache, or a byte count with an optional K, M
    or G suffix."""
    if value.strip() == "0":
        return 0
    try:
        return parse_max_memory(value)
    except ValueError:
        raise ValueError("use auto, 0 to disable, or a size such as 16G") from None


def parse_max_cache_disk_writes(value: str) -> int:
    """0 for no write budget, or a byte count a day with an optional K, M or G
    suffix."""
    if value.strip() == "0":
        return 0
    try:
        size = parse_max_memory(value)
    except ValueError:
        size = None
    if size is None:
        raise ValueError("use 0 for no limit, or a size such as 200G")
    return size


def _memory_size(value: str, example: str, choices: tuple[str, ...]) -> int | str | None:
    """'auto' (None), one of `choices` in lowercase, or a byte count with an
    optional K, M or G suffix: the memory of a store the engine plans itself when
    it is auto. The engine refuses a size below the store's smallest when it
    starts."""
    normalized = value.strip().lower()
    if normalized == "auto":
        return None
    if normalized in choices:
        return normalized
    try:
        return parse_max_memory(value)
    except ValueError:
        options = ", ".join(("auto", *choices))
        raise ValueError(f"use {options}, or a size such as {example}") from None


def parse_ple_memory(value: str) -> int | str | None:
    """--ple-memory: the RAM row cache of a Qwen3.8-Flash-Next GGUF's PLE table."""
    return _memory_size(value, "2G", ("off",))


def parse_expert_memory(value: str) -> int | str | None:
    """--expert-memory: the RAM slots of a MoE model's routed experts."""
    return _memory_size(value, "16G", ("off",))


def parse_sparse_kv_memory(value: str) -> int | str | None:
    """--sparse-kv-memory: the RAM cache of the KV blocks a block-sparse model reads
    from the SSD; it has no off."""
    return _memory_size(value, "1200M", ())


def parse_verify_rows(value: str) -> str:
    # argparse choices=("auto", "all")
    if value not in VERIFY_ROWS:
        raise ValueError(f"invalid choice: {value!r} (choose from 'auto', 'all')")
    return value


def parse_cache_dir(value: str) -> Path:
    if not value.strip():
        raise ValueError("must name a directory")
    return Path(value).expanduser().absolute()


def parse_request_size(value: str) -> int:
    try:
        size = parse_max_memory(value)
    except ValueError:
        size = None
    if size is None:
        raise ValueError("must be a positive byte count such as 128M")
    return size


# The units a duration takes after its number; seconds without one.
_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600}


def _duration_seconds(value: str) -> float | None:
    """A duration in seconds, written as seconds or with an s, m or h suffix;
    None unless positive and finite."""
    text = value.strip().lower()
    unit = _DURATION_UNITS.get(text[-1:])
    try:
        seconds = float(text[:-1]) * unit if unit else float(text)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def parse_request_timeout(value: str) -> float:
    if (seconds := _duration_seconds(value)) is None:
        raise ValueError("must be a positive duration such as 30m, 2h or 3600")
    return seconds


def parse_idle_release(value: str) -> float:
    """--idle-release in seconds, math.inf for off."""
    if value.strip().lower() == "off":
        return math.inf
    if (seconds := _duration_seconds(value)) is None:
        raise ValueError("must be off or a positive duration such as 30m, 2h or 600")
    return seconds


def parse_shutdown_timeout(value: str) -> float:
    """--shutdown-timeout in seconds: 0 (or off) ends running requests at once."""
    if value.strip().lower() in ("0", "off"):
        return 0.0
    seconds = _duration_seconds(value)
    if seconds is None or seconds > MAX_SHUTDOWN_TIMEOUT_S:
        raise ValueError(
            f"must be off, 0 or a duration of at most {MAX_SHUTDOWN_TIMEOUT_S:g} "
            "seconds such as 5 or 10s"
        )
    return seconds


def parse_queue_size(value: str) -> int | None:
    """serve_options.py parse_queue_size: auto (None) or a positive number."""
    if value.strip().lower() == "auto":
        return None
    try:
        size = int(value)
    except ValueError:
        size = 0
    if size <= 0:
        raise ValueError("must be 'auto' or a positive number of requests such as 32")
    return size


def queue_size(size: int | None, lanes: int) -> int:
    """The requests the engine admits (serve_options.py queue_size): a size given is
    raised to the lanes; auto admits twice the lanes, at least 32."""
    if size is None:
        return max(DEFAULT_QUEUE_SIZE, 2 * lanes)
    return max(size, lanes)


def parse_decode_gap(value: str) -> int:
    """serve_options.py parse_decode_gap: whole milliseconds, 1 to 30000."""
    try:
        gap = int(value)
    except ValueError:
        gap = 0
    if not 1 <= gap <= MAX_DECODE_GAP_MS:
        raise ValueError(f"must be whole milliseconds from 1 to {MAX_DECODE_GAP_MS}")
    return gap


def parse_ple_file_cache(value: str) -> str:
    if value not in PLE_FILE_CACHE:
        raise ValueError("must be auto, on or off")
    return value


def parse_strict_thinking(value: str) -> str:
    """serve_options.py parse_strict_thinking: auto, on (1, true) or off (0, false)."""
    text = value.strip().lower()
    text = {"1": "on", "true": "on", "0": "off", "false": "off"}.get(text, text)
    if text not in STRICT_THINKING:
        raise ValueError("must be auto, on (or 1, true) or off (or 0, false)")
    return text


def parse_decode_share(value: str) -> float:
    try:
        share = float(value)
    except ValueError:
        share = math.nan
    if not math.isfinite(share) or share < 0:
        raise ValueError("must be a nonnegative number such as 0.5")
    return share


def parse_gpu_share(value: str) -> int:
    # serve_options.py parse_gpu_share (1.8.1): a whole percent, 50 to 100.
    try:
        percent = int(value)
    except ValueError:
        percent = 0
    if not LEAST_GPU_SHARE_PERCENT <= percent <= 100:
        raise ValueError(f"must be a whole percent from {LEAST_GPU_SHARE_PERCENT} to 100")
    return percent


def parse_max_image_pixels(value: str) -> int:
    try:
        pixels = int(value)
    except ValueError:
        pixels = 0
    if not MIN_IMAGE_PIXELS <= pixels <= MAX_IMAGE_PIXELS:
        raise ValueError(f"must be between {MIN_IMAGE_PIXELS} and {MAX_IMAGE_PIXELS} pixels")
    return pixels


def parse_served_model_name(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or any(not c.isprintable() or c.isspace() or c in "\\%?#" for c in value)
        or any(part in ("", ".", "..") for part in value.split("/"))
    ):
        raise ValueError(
            "model alias must be a non-empty name without whitespace or URL delimiters"
        )
    return value


def named_effort(name: str) -> str | None:
    """The effort `name` names (server/chat_format.py `named_effort`, 1.7.6): "off" is
    "none", as Qwen4's template names it; None for a name that is no effort."""
    if name == "off":
        return "none"
    return name if name in REASONING_EFFORTS else None


def parse_reasoning_effort(value: str) -> str:
    effort = named_effort(value)
    if effort is None:
        raise ValueError(f"must be one of {', '.join(REASONING_EFFORTS)}")
    return effort


def parse_thinking_token_budget(value: str) -> int:
    try:
        tokens = int(value)
    except ValueError:
        raise ValueError("must be a nonnegative integer") from None
    if tokens < 0:
        raise ValueError("must be a nonnegative integer")
    return tokens


def check_thinking_end_text(value: str) -> str:
    """--thinking-end-text as far as it can be checked without the model's
    tokenizer: it must end with </think> (server/backend.py
    `thinking_end_tokens`, which also refuses other special tokens and more than
    MAX_THINKING_END_TOKENS tokens when the engine starts). The text is passed on
    argv, which cannot hold a NUL, so that is the one character refused here."""
    if "\x00" in value:
        raise ValueError("must not contain a NUL character")
    if not value.endswith(THINK_END):
        raise ValueError(
            f"--thinking-end-text must end with {THINK_END} and hold no other special token"
        )
    return value


def parse_kv_format(value: str) -> str:
    # argparse choices=("int8", "bf16", "nvfp4")
    if value not in KV_FORMATS:
        raise ValueError(f"invalid choice: {value!r} (choose from 'int8', 'bf16', 'nvfp4')")
    return value


def parse_state_format(value: str) -> str:
    # argparse choices=("fp32", "bf16")
    if value not in STATE_FORMATS:
        raise ValueError(f"invalid choice: {value!r} (choose from 'fp32', 'bf16')")
    return value


def parse_cached_states(value: str) -> str:
    # argparse choices=("int8", "exact")
    if value not in CACHED_STATES:
        raise ValueError(f"invalid choice: {value!r} (choose from 'int8', 'exact')")
    return value


def parse_activations(value: str) -> str:
    # argparse choices=("auto", "bf16")
    if value not in ACTIVATIONS:
        raise ValueError(f"invalid choice: {value!r} (choose from 'auto', 'bf16')")
    return value


def parse_weights(value: str) -> str:
    # argparse choices=("original", "auto")
    if value not in WEIGHTS:
        raise ValueError(f"invalid choice: {value!r} (choose from 'original', 'auto')")
    return value


# serve_options.py LOOP_ADAPTER_FILES: a loop adapter's folder holds both.
LOOP_ADAPTER_FILES = ("loop_adapter_mlx.json", "loop_adapter_mlx.safetensors")
_HUB_REPO = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")


def parse_loop_adapter(value: str) -> str:
    """--loop-adapter (1.7.7, a Hub folder from 1.7.8): a local folder holding
    loop_adapter_mlx.json, or a Hub repository's folder as OWNER/REPO:FOLDER
    (serve_options.py parse_loop_adapter). A local folder comes back absolute."""
    path = Path(value).expanduser().absolute()
    if value.strip() and (path / LOOP_ADAPTER_FILES[0]).is_file():
        return str(path)
    repo, colon, folder = value.partition(":")
    folder = folder.strip("/")
    if colon and _HUB_REPO.fullmatch(repo) and folder and ".." not in folder.split("/"):
        return f"{repo}:{folder}"
    raise ValueError(
        "must name a folder holding loop_adapter_mlx.json, or one of a Hub "
        "repository as OWNER/REPO:FOLDER"
    )


def parse_concurrent_requests(value: str) -> int:
    # serve_options.py parse_concurrent_requests: 1 to 8.
    try:
        requests = int(value)
    except ValueError:
        requests = 0
    if not 1 <= requests <= MAX_CONCURRENT_REQUESTS:
        raise ValueError(f"must be a number of requests from 1 to {MAX_CONCURRENT_REQUESTS}")
    return requests


def parse_chat_template_file(value: str) -> str:
    # serve_options.py parse_chat_template_file: a Jinja template's path.
    if not value.strip():
        raise ValueError("must name a Jinja chat template file")
    return value.strip()


def parse_lora(value: str) -> str:
    """--lora (1.8.1): a local PEFT LoRA adapter's directory. launcher.py
    _local_path: absolute, its parent resolved, the folder's own name kept; the
    engine checks the adapter's files as it loads them."""
    # abspath, not resolve(): '..' collapses as Splash's does, but the folder's own link stays.
    path = Path(os.path.abspath(Path(value).expanduser()))  # noqa: PTH100
    return str(path.parent.resolve() / path.name)


def parse_api_key(value: str) -> str:
    # server/http_security.py validate_api_key
    if not value or any(ord(char) <= 32 or ord(char) >= 127 for char in value):
        raise ValueError("API key must contain only visible ASCII characters")
    return value


def parse_port(value: str) -> int:
    # install/launcher.py _parse_port
    try:
        port = int(value)
    except ValueError:
        raise ValueError("port must be an integer from 1 to 65535") from None
    if not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    return port


# origins.py ---------------------------------------------------------------


def parse_authority(value: str) -> tuple[str, int | None]:
    if not value or any(ord(char) <= 32 or ord(char) >= 127 for char in value):
        raise ValueError("invalid authority")
    parsed = urlsplit("//" + value)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("invalid authority")
    return parsed.hostname.lower().rstrip("."), parsed.port


def parse_origin(value: str) -> tuple[str, str, int | None]:
    if "*" in value or any(ord(char) <= 32 or ord(char) >= 127 for char in value):
        raise ValueError("invalid origin")
    parsed = urlsplit(value)
    if not parsed.scheme or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("invalid origin")
    host, port = parse_authority(parsed.netloc)
    return (parsed.scheme, host, DEFAULT_PORTS.get(parsed.scheme) if port is None else port)


def parse_allowed_origin(value: str) -> str | tuple[str, str, int | None]:
    if value == ANY_ORIGIN:
        return ANY_ORIGIN
    if "*" in value:
        raise ValueError(
            f"{value} is not an origin: only a bare '*' admits every origin; "
            "origins are matched exactly, so patterns such as tauri://* or "
            "http://*.example.com are not supported"
        )
    try:
        return parse_origin(value)
    except ValueError:
        raise ValueError(
            f"{value} is not an origin: expected a scheme and a host, as in "
            "tauri://localhost or http://localhost:3000, or '*' for every origin"
        ) from None


def parse_allowed_host(value: str) -> str:
    """A name for the manager's Host allowlist. Splash takes any text here and
    lowercases it; the GUI also refuses values that could never match a Host."""
    try:
        host, port = parse_authority(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a host name such as mymac.local") from None
    if port is not None:
        raise ValueError(f"{value!r}: give the host name without a port")
    return host


# models.py -----------------------------------------------------------------


def validate_repo_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not REPO_ID.fullmatch(value)
        or "--" in value
        or ".." in value
        or value.endswith(".git")
    ):
        raise ValueError("model must be a full Hugging Face repository ID (owner/repo)")
    return value


def split_model_id(value: object) -> tuple[str, str | None]:
    """owner/repo[:variant] -> (repository ID, variant or None)."""
    if not isinstance(value, str):
        raise ValueError("model must be a full Hugging Face repository ID (owner/repo)")
    repo_id, separator, variant = value.partition(VARIANT_SEPARATOR)
    validate_repo_id(repo_id)
    if not separator:
        return repo_id, None
    if not VARIANT.fullmatch(variant) or ".." in variant:
        raise ValueError(
            "model variant must be a short name such as UD-Q4_K_M "
            f"(owner/repo{VARIANT_SEPARATOR}VARIANT)"
        )
    return repo_id, variant


def parse_model_id(value: str) -> str:
    split_model_id(value)
    return value


def parse_draft_model(value: str) -> str:
    if value and (local := Path(value).expanduser()).is_dir():
        return str(local.resolve())
    try:
        return validate_repo_id(value)
    except ValueError:
        raise ValueError(
            "must be a local DFlash2 draft directory or a Hugging Face repository ID (owner/repo)"
        ) from None


def is_commit(value: str | None) -> bool:
    """A 40-hex revision never moves: the model is pinned."""
    return value is not None and re.fullmatch(r"[0-9a-fA-F]{40}", value) is not None


SPLASH_PACKAGE = re.compile(r"incoai/[A-Za-z0-9._-]+-Splash")
# The MLX model that loads the same weights as each family's Splash package
# (install/models.py `PACKAGE_REPLACEMENTS`).
PACKAGE_REPLACEMENTS = {
    "Qwen3.8-27B": "mlx-community/Qwen3.8-27B-4bit",
    "Qwen3.6-35B-A3B": "mlx-community/Qwen3.6-35B-A3B-4bit",
}


def package_refusal(model_id: str) -> str | None:
    """Why Splash refuses a Splash package (`incoai/*-Splash`, the prebuilt format
    that predated upstream loading), in Splash's words (install/models.py
    `refuse_package`); None for any other model. Splash decides from the repo's
    manifest.json; these names are the official packages and their community kin."""
    repo_id = model_id.partition(VARIANT_SEPARATOR)[0]
    if SPLASH_PACKAGE.fullmatch(repo_id) is None:
        return None
    family = "Qwen3.6-35B-A3B" if "35b-a3b" in repo_id.lower() else "Qwen3.8-27B"
    return (
        f"{repo_id} is a Splash package, which Splash no longer loads; serve the MLX model "
        f"of its family instead: splash serve --model {PACKAGE_REPLACEMENTS[family]}"
    )


# Bind addresses -------------------------------------------------------------


def is_loopback_host(host: str) -> bool:
    if host.strip().lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip().strip("[]")).is_loopback
    except ValueError:
        return False


def parse_bind_host(value: str) -> str:
    """`server.host`: an IP address to bind (127.0.0.1, 0.0.0.0, a LAN IP) or localhost."""
    text = value.strip()
    if text.lower() == "localhost":
        return "localhost"
    try:
        return str(ipaddress.ip_address(text.strip("[]")))
    except ValueError:
        raise ValueError(f"{value!r} is not an IP address such as 127.0.0.1 or 0.0.0.0") from None
