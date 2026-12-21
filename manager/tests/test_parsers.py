"""Validation parity with Splash's own parsers."""

from __future__ import annotations

import json
import subprocess
import textwrap
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from splash_gui.settings import parsers as p

from .conftest import HAVE_SPLASH, SPLASH_PKG, SPLASH_PYTHON

# (our parser name, Splash expression, inputs)
CASES: dict[str, tuple[str, list[str]]] = {
    "parse_max_context": (
        "serve_options.parse_max_context",
        [
            "auto",
            "AUTO",
            " auto ",
            "100K",
            "100k",
            "4K",
            "256K",
            "257K",
            "262144",
            "262145",
            "0",
            "-1",
            "1",
            "abc",
            "",
            "1.5K",
            "512K",
            "1M",
            "1m",
            "986K",
            "987K",
            "1010000",
            "1010001",
            "1048576",
            "1048577",
            "1024K",
            "1025K",
            "2M",
            "1.5M",
            "+1M",
            " 1_000 ",
            "M",
        ],
    ),
    "parse_max_memory": (
        "serve_options.parse_max_memory",
        [
            "auto",
            "32G",
            "32GB",
            "32GiB",
            "32gib",
            "28g",
            "1",
            "0",
            "-5",
            "1.5G",
            "G",
            "128M",
            "9223372036854775807",
            "9223372036854775808",
            "1T",
            " 64 K ",
            "2.5G",
            "2.5",
            "0.5K",
            "1.0009765625K",
            "1.99999999999999999999999999999G",
            ".5G",
            "5.G",
            "1_000",
            "+5",
            "1e3K",
            "8589934591.99999999G",
            "8589934592G",
        ],
    ),
    "parse_expert_memory": (
        "serve_options.parse_expert_memory",
        ["auto", "AUTO", "off", " OFF ", "16G", "2.5G", "0", "-1", "", "none", "1.5"],
    ),
    "parse_ple_memory": (
        "serve_options.parse_ple_memory",
        ["auto", "off", "2G", "512M", "0", "x"],
    ),
    "parse_sparse_kv_memory": (
        "serve_options.parse_sparse_kv_memory",
        ["auto", "off", "1200M", "1.5G", "0", ""],
    ),
    "parse_max_cache_disk": (
        "serve_options.parse_max_cache_disk",
        [
            "0",
            " 0 ",
            "0G",
            "5G",
            "32G",
            "auto",
            "AUTO",
            " auto ",
            "",
            "-1",
            "1.5G",
        ],
    ),
    "parse_max_cache_disk_writes": (
        "serve_options.parse_max_cache_disk_writes",
        ["0", " 0 ", "0G", "200G", "25g", "auto", "", "-1", "1.5G"],
    ),
    "parse_thinking_token_budget": (
        "serve_options.parse_thinking_token_budget",
        ["0", "12000", " 7 ", "-1", "1.5", "", "abc", "+3"],
    ),
    "parse_request_size": ("serve_options.parse_request_size", ["128M", "auto", "0", "1", "1G"]),
    "parse_request_timeout": (
        "serve_options.parse_request_timeout",
        [
            "3600",
            "0",
            "-1",
            "nan",
            "inf",
            "1e3",
            "abc",
            "0.5",
            "30m",
            "2H",
            " 90s ",
            "1.5h",
            "0m",
            "m",
            "off",
        ],
    ),
    "parse_idle_release": (
        "serve_options.parse_idle_release",
        ["10m", "off", "OFF", "600", "90s", "2h", "0", "-1m", "nan", "x", ""],
    ),
    "parse_queue_size": (
        "serve_options.parse_queue_size",
        ["32", "0", "-1", "1.5", "abc", "1", "auto", " AUTO "],
    ),
    "parse_decode_gap": (
        "serve_options.parse_decode_gap",
        ["500", "0", "1", "30000", "30001", "1.5", "x", ""],
    ),
    "parse_strict_thinking": (
        "serve_options.parse_strict_thinking",
        ["auto", "on", "off", "1", "true", "0", "false", " ON ", "maybe", ""],
    ),
    "parse_decode_share": (
        "serve_options.parse_decode_share",
        [
            "0.5",
            "0",
            "-0.1",
            "nan",
            "inf",
            "2",
            "x",
        ],
    ),
    "parse_gpu_share": (
        "serve_options.parse_gpu_share",
        ["50", "100", "75", "49", "101", "0", "-1", "75.5", "abc", "", " 75 "],
    ),
    "parse_max_image_pixels": (
        "serve_options.parse_max_image_pixels",
        [
            "65536",
            "65535",
            "4194304",
            "4194305",
            "abc",
            "1000000",
        ],
    ),
    "parse_served_model_name": (
        "serve_options.parse_served_model_name",
        [
            "qwen27",
            "",
            "a b",
            "a%b",
            "a?b",
            "a#b",
            "a\\b",
            "a/b",
            "a//b",
            "./x",
            "x/..",
            "café",
            "tab\tx",
            "-x",
            "org/model:tag",
        ],
    ),
    "parse_reasoning_effort": (
        "serve_options.parse_reasoning_effort",
        [
            "none",
            "minimal",
            "max",
            "xhigh",
            "off",
            "Off",
            "huge",
            "",
            "High",
        ],
    ),
    "parse_allowed_origin": (
        "serve_options.parse_allowed_origin",
        [
            "*",
            "tauri://localhost",
            "http://localhost:3000",
            "tauri://*",
            "http://*.example.com",
            "localhost",
            "http://x/path",
            "https://EXAMPLE.com",
            "http://[::1]:8080",
            "",
        ],
    ),
    "parse_cache_history_spacing": (
        "serve_options.parse_cache_history_spacing",
        ["8K", "4K", "4095", "4096", "16k", "1M", "1048576", "1048577", "0", "", "x", "2K"],
    ),
    "parse_shutdown_timeout": (
        "serve_options.parse_shutdown_timeout",
        ["5", "0", "off", "OFF", "15", "15s", "15.5", "16", "1m", "-1", "", "x", "0.5"],
    ),
    "parse_api_key": ("serve_options.parse_api_key", ["abc", "a b", "", "é", "sk-1"]),
    "parse_port": ("launcher._parse_port", ["8000", "0", "1", "65535", "65536", "x"]),
    "split_model_id": (
        "models.split_model_id",
        [
            "mlx-community/Qwen3.8-27B-4bit",
            "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M",
            "qwen",
            "a/b:",
            "a/b:x..y",
            "a--b/c",
            "a/b.git",
            "incoai/Qwen3.8-27B-Splash",
            "a/b/c",
            "prism-ml/Ternary-Bonsai-2-27B-gguf:PQ2_0",
        ],
    ),
}


def _ours(name: str, value: str) -> list[Any]:
    fn: Callable[[str], Any] = getattr(p, name)
    try:
        result = fn(value)
    except ValueError as error:
        return ["err", str(error)]
    return ["ok", json.loads(json.dumps(result, default=str))]


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("parse_max_context", "100K", ["ok", 102400]),
        ("parse_max_context", "auto", ["ok", None]),
        ("parse_max_context", "257K", ["ok", 263168]),
        ("parse_max_context", "1M", ["ok", 1000000]),
        ("parse_max_context", "1010001", ["ok", 1010001]),
        ("parse_max_context", "1024K", ["ok", 1048576]),
        (
            "parse_max_context",
            "1048577",
            [
                "err",
                "must be 'auto' or a token count up to 1048576, such as 100K or 1M "
                "(K = 1024 tokens, M = 1000000 tokens)",
            ],
        ),
        ("parse_reasoning_effort", "off", ["ok", "none"]),
        ("parse_cache_history_spacing", "16K", ["ok", 16384]),
        (
            "parse_cache_history_spacing",
            "2K",
            [
                "err",
                "must be a token count from 4K up to 1048576, such as 8K or 16K (K = 1024 tokens)",
            ],
        ),
        ("parse_shutdown_timeout", "off", ["ok", 0.0]),
        ("parse_shutdown_timeout", "10s", ["ok", 10.0]),
        (
            "parse_shutdown_timeout",
            "16",
            ["err", "must be off, 0 or a duration of at most 15 seconds such as 5 or 10s"],
        ),
        ("parse_kv_format", "nvfp4", ["ok", "nvfp4"]),
        ("parse_weights", "auto", ["ok", "auto"]),
        (
            "parse_weights",
            "q8",
            ["err", "invalid choice: 'q8' (choose from 'original', 'auto')"],
        ),
        (
            "parse_loop_adapter",
            "sliderforthewin/Looped-Qwen4-35B-A3B:mlx/default_t2",
            ["ok", "sliderforthewin/Looped-Qwen4-35B-A3B:mlx/default_t2"],
        ),
        (
            "parse_loop_adapter",
            "a/b:../x",
            [
                "err",
                "must name a folder holding loop_adapter_mlx.json, or one of a Hub "
                "repository as OWNER/REPO:FOLDER",
            ],
        ),
        ("parse_max_memory", "32GiB", ["ok", 32 * 1024**3]),
        ("parse_max_memory", "1.5G", ["ok", 1536 * 1024**2]),
        (
            "parse_max_memory",
            " 64 K ",
            ["err", "must be 'auto' or a positive byte count such as 32G or 2.5G"],
        ),
        (
            "parse_max_memory",
            "2.5",
            ["err", "must be 'auto' or a positive byte count such as 32G or 2.5G"],
        ),
        ("parse_expert_memory", "auto", ["ok", None]),
        ("parse_expert_memory", "OFF", ["ok", "off"]),
        ("parse_expert_memory", "16G", ["ok", 16 * 1024**3]),
        ("parse_expert_memory", "0", ["err", "use auto, off, or a size such as 16G"]),
        ("parse_ple_memory", "x", ["err", "use auto, off, or a size such as 2G"]),
        ("parse_sparse_kv_memory", "1200M", ["ok", 1200 * 1024**2]),
        ("parse_sparse_kv_memory", "off", ["err", "use auto, or a size such as 1200M"]),
        ("parse_verify_rows", "all", ["ok", "all"]),
        (
            "parse_verify_rows",
            "All",
            ["err", "invalid choice: 'All' (choose from 'auto', 'all')"],
        ),
        ("parse_max_cache_disk", "0", ["ok", 0]),
        ("parse_max_cache_disk", "auto", ["ok", None]),
        ("parse_max_cache_disk", "16G", ["ok", 16 * 1024**3]),
        ("parse_max_cache_disk", "-1", ["err", "use auto, 0 to disable, or a size such as 16G"]),
        ("parse_max_cache_disk_writes", "0", ["ok", 0]),
        ("parse_max_cache_disk_writes", "200G", ["ok", 200 * 1024**3]),
        (
            "parse_max_cache_disk_writes",
            "auto",
            ["err", "use 0 for no limit, or a size such as 200G"],
        ),
        ("parse_thinking_token_budget", "12000", ["ok", 12000]),
        ("parse_thinking_token_budget", "-1", ["err", "must be a nonnegative integer"]),
        ("parse_state_format", "bf16", ["ok", "bf16"]),
        (
            "parse_state_format",
            "fp16",
            ["err", "invalid choice: 'fp16' (choose from 'fp32', 'bf16')"],
        ),
        (
            "check_thinking_end_text",
            "\n\nAnswer now.\n</think>",
            ["ok", "\n\nAnswer now.\n</think>"],
        ),
        (
            "check_thinking_end_text",
            "</think>\n",
            ["err", "--thinking-end-text must end with </think> and hold no other special token"],
        ),
        (
            "check_thinking_end_text",
            "a\x00</think>",
            ["err", "must not contain a NUL character"],
        ),
        (
            "check_thinking_end_text",
            "\u00a0Done \U0001f469\u200d\U0001f4bb\u2028\r</think>",
            ["ok", "\u00a0Done \U0001f469\u200d\U0001f4bb\u2028\r</think>"],
        ),
        (
            "parse_request_timeout",
            "0",
            ["err", "must be a positive duration such as 30m, 2h or 3600"],
        ),
        ("parse_request_timeout", "30m", ["ok", 1800.0]),
        ("parse_idle_release", "off", ["ok", float("inf")]),
        ("parse_idle_release", "2h", ["ok", 7200.0]),
        (
            "parse_idle_release",
            "0",
            ["err", "must be off or a positive duration such as 30m, 2h or 600"],
        ),
        (
            "parse_queue_size",
            "0",
            ["err", "must be 'auto' or a positive number of requests such as 32"],
        ),
        ("parse_decode_share", "0", ["ok", 0.0]),
        ("parse_gpu_share", "50", ["ok", 50]),
        ("parse_gpu_share", "100", ["ok", 100]),
        (
            "parse_gpu_share",
            "49",
            ["err", "must be a whole percent from 50 to 100"],
        ),
        (
            "parse_gpu_share",
            "101",
            ["err", "must be a whole percent from 50 to 100"],
        ),
        (
            "parse_gpu_share",
            "75.5",
            ["err", "must be a whole percent from 50 to 100"],
        ),
        ("parse_max_image_pixels", "65535", ["err", "must be between 65536 and 4194304 pixels"]),
        (
            "parse_served_model_name",
            "a b",
            ["err", "model alias must be a non-empty name without whitespace or URL delimiters"],
        ),
        (
            "parse_served_model_name",
            "x/..",
            ["err", "model alias must be a non-empty name without whitespace or URL delimiters"],
        ),
        ("parse_allowed_origin", "tauri://localhost", ["ok", ["tauri", "localhost", None]]),
        ("parse_allowed_origin", "http://localhost", ["ok", ["http", "localhost", 80]]),
        ("parse_allowed_origin", "*", ["ok", "*"]),
        (
            "split_model_id",
            "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M",
            ["ok", ["unsloth/Qwen3.8-27B-GGUF", "UD-Q4_K_M"]],
        ),
        (
            "split_model_id",
            "qwen",
            ["err", "model must be a full Hugging Face repository ID (owner/repo)"],
        ),
    ],
)
def test_known_outcomes(name: str, value: str, expected: list[Any]) -> None:
    assert _ours(name, value) == expected


def test_allowed_origin_pattern_message() -> None:
    kind, message = _ours("parse_allowed_origin", "tauri://*")
    assert kind == "err"
    assert "patterns such as tauri://* or http://*.example.com are not supported" in message


def test_package_refusal() -> None:
    """Splash packages get Splash 1.3.1's refusal with their family's MLX model."""
    assert p.package_refusal("incoai/Qwen3.8-27B-Splash") == (
        "incoai/Qwen3.8-27B-Splash is a Splash package, which Splash no longer loads; serve "
        "the MLX model of its family instead: splash serve --model mlx-community/Qwen3.8-27B-4bit"
    )
    refusal = p.package_refusal("incoai/Qwen3.6-35B-A3B-Splash:Q4")
    assert refusal and refusal.endswith("mlx-community/Qwen3.6-35B-A3B-4bit")
    assert p.package_refusal("mlx-community/Qwen3.8-27B-4bit") is None
    assert p.package_refusal("incoai/Qwen3.8-27B-DFlash2") is None


def test_commit_pin_detection() -> None:
    assert p.is_commit("a" * 40)
    assert not p.is_commit("main")
    assert not p.is_commit(None)


def test_bind_hosts() -> None:
    assert p.parse_bind_host("0.0.0.0") == "0.0.0.0"  # noqa: S104
    assert p.is_loopback_host("127.0.0.1")
    assert p.is_loopback_host("::1")
    assert p.is_loopback_host("localhost")
    assert not p.is_loopback_host("0.0.0.0")  # noqa: S104
    with pytest.raises(ValueError):
        p.parse_bind_host("my mac")


_SPLASH_SCRIPT = textwrap.dedent(
    """
    import argparse, json, sys
    from server import serve_options
    from install import launcher, models
    cases = json.load(sys.stdin)
    out = {}
    for name, (expr, values) in cases.items():
        module, attr = expr.split(".")
        fn = getattr({"serve_options": serve_options, "launcher": launcher,
                      "models": models}[module], attr)
        rows = []
        for value in values:
            try:
                rows.append(["ok", json.loads(json.dumps(fn(value), default=str))])
            except (argparse.ArgumentTypeError, models.ModelError) as error:
                rows.append(["err", str(error)])
        out[name] = rows
    json.dump(out, sys.stdout)
    """
)


@pytest.mark.skipif(not HAVE_SPLASH, reason="Splash is not installed via Homebrew")
def test_parity_with_splash_parsers(tmp_path: Path) -> None:
    """Run every case through Splash's own parsers (bundled Python) and compare."""
    result = subprocess.run(
        [str(SPLASH_PYTHON), "-P", "-c", _SPLASH_SCRIPT],
        input=json.dumps(CASES),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={"PYTHONPATH": str(SPLASH_PKG), "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(tmp_path)},
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    theirs = json.loads(result.stdout)
    mismatches = []
    for name, (_, values) in CASES.items():
        for value, expected in zip(values, theirs[name], strict=True):
            ours = _ours(name, value)
            if ours != expected:
                mismatches.append((name, value, ours, expected))
    assert not mismatches, mismatches
