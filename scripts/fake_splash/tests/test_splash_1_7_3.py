"""Splash 1.7.3 in the fake: Inkling-2-Mini, the new serve options, the usage fields
that say what a request reused, and /status's disk write totals, count checks and
first-token part.

The fake models the newest engine, so the 1.6.0 and 1.4.1 test files keep their
releases' shape where it still holds.
"""

from __future__ import annotations

import importlib
import json
import sys

import pytest
from test_startup_and_signals import run_cli

from conftest import chat_body
from harness import PKG, FakeSplash

sys.path.insert(0, str(PKG))

INKLING = "unsloth/Inkling-2-Mini-GGUF:UD-Q4_K_M"
DENSE = "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M"
MOE = "unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M"
FLASH_NEXT = "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF:Q2_0"


def test_release_is_1_7_3():
    assert json.loads((PKG / "release.json").read_text())["version"] == "1.7.3"


def test_the_families_are_splash_1_7_6s():
    """1.7.3's six plus Qwen4-35B-A3B, which 1.7.6 adds between Flash-Next and Flint."""
    families = importlib.import_module("install.families")

    assert [f.name for f in families.FAMILIES] == [
        "Qwen3.8-27B",
        "Qwen3.6-35B-A3B",
        "Qwen3.5-122B-A10B",
        "Qwen3.8-Flash-Next",
        "Qwen4-35B-A3B",
        "Flint",
        "Inkling-2-Mini",
    ]
    qwen4 = families.named("Qwen4-35B-A3B")
    assert qwen4.draft_repo == "RadixArk/Qwen4-35B-A3B-Dflash2"
    assert qwen4.vision is True
    inkling = families.named("Inkling-2-Mini")
    assert inkling.draft_repo == "incoai/Inkling-2-Mini-DFlash2"
    # GGUF or an MLX conversion, with vision (its tower or a projector).
    assert inkling.vision is True


def test_inkling_serves_a_million_tokens_without_yarn(tmp_path):
    with FakeSplash(tmp_path, model=INKLING) as engine:
        status = engine.json("GET", "/status")[1]
        budget = status["memory_plan"]["budget"]
        # Its window is 1,048,576 tokens, the ceiling every family stays
        # within, and it has no RoPE to stretch.
        assert budget["context_bounds"]["window"] == 1_048_576
        assert status["identity"]["cache"]["rope_scaling"] is None
        model = status["memory_plan"]["model"]
        assert model["model_name"] == "Inkling-2-Mini"
        assert model["attention_layers"] == 48 and model["kv_heads"] == 8
        # 40 of its 48 applications slide over 1023 tokens.
        assert status["kv"]["window"]["window_pages"] == 32
        assert status["vision"] is True and status["reasoning_switch"] is True


def test_inkling_keeps_its_thinking_budget_out_of_the_request(tmp_path):
    # Its template opens the reasoning itself, so a budget caps nothing for it.
    with FakeSplash(tmp_path, model=INKLING, env={"FAKE_SPLASH_TEXT": "one two three"}) as engine:
        status, body = engine.json(
            "POST", "/v1/chat/completions", chat_body(max_tokens=8, thinking={"type": "enabled"})
        )
        assert status == 200
        assert body["usage"]["completion_tokens_details"]["reasoning_tokens"] == 8


@pytest.mark.parametrize(
    "args, message",
    [
        (["--cached-states", "fp8"], "invalid choice: 'fp8'"),
        (["--activations", "int8"], "invalid choice: 'int8'"),
        (["--max-concurrent-requests", "9"], "must be a number of requests from 1 to 8"),
        (["--max-concurrent-requests", "0"], "must be a number of requests from 1 to 8"),
        (["--host", "unix:"], "unix: needs the socket's path, such as unix:/tmp/splash.sock"),
        (
            ["--reasoning-effort", "low", "--default-reasoning-effort", "high"],
            "--default-reasoning-effort (SPLASH_DEFAULT_REASONING_EFFORT) sets the effort of "
            "requests that set none, and --reasoning-effort (SPLASH_REASONING_EFFORT) leaves "
            "none: it sets every request's",
        ),
        (["--chat-template-file", ""], "must name a Jinja chat template file"),
    ],
)
def test_serve_flag_validation(tmp_path, args, message):
    result = run_cli(tmp_path, "serve", "--model", MOE, *args)
    assert result.returncode == 2 and message in result.stderr


def test_the_reasoning_effort_reaches_a_request_that_sets_none(tmp_path):
    with FakeSplash(
        tmp_path, model=DENSE, args=("--reasoning-effort", "none"), env={"FAKE_SPLASH_REASONING": "auto"}
    ) as engine:
        status, body = engine.json("POST", "/v1/chat/completions", chat_body(max_tokens=8))
        assert status == 200
        # none turns thinking off for every request.
        assert body["usage"]["completion_tokens_details"]["reasoning_tokens"] == 0


def test_a_cached_turn_says_what_it_reused(tmp_path):
    with FakeSplash(tmp_path, model=MOE) as engine:
        first = chat_body(" ".join(f"word{i}" for i in range(200)), reasoning_effort="none")
        answer = engine.json("POST", "/v1/chat/completions", first)[1]["choices"][0]["message"]["content"]
        # The follow-up resumes from the state the first turn left.
        status, body = engine.json(
            "POST",
            "/v1/chat/completions",
            {
                "messages": [
                    *first["messages"],
                    {"role": "assistant", "content": answer},
                    {"role": "user", "content": "and then?"},
                ],
                "reasoning_effort": "none",
            },
        )
        assert status == 200
        details = body["usage"]["prompt_tokens_details"]
        assert details["prefix_tokens"] > 0
        assert details["state_source"] == "memory"
        assert details["lost_state"] is False


def test_status_reports_the_disk_s_write_totals_and_read_split(tmp_path):
    with FakeSplash(tmp_path, model=FLASH_NEXT, args=("--max-cache-disk", "1G")) as engine:
        engine.json("POST", "/v1/chat/completions", chat_body(max_tokens=24))
        disk = engine.json("GET", "/status")[1]["disk"]
        assert set(disk) >= {
            "spilled_kv_read_bytes",
            "weights_read_bytes",
            "written_last_hour_bytes",
            "written_last_day_bytes",
        }
        assert disk["read_bytes"] == disk["spilled_kv_read_bytes"] + disk["weights_read_bytes"]
        assert "off_reason" not in disk


def test_a_start_without_the_ssd_cache_says_why(tmp_path):
    with FakeSplash(tmp_path, model=DENSE, args=("--max-cache-disk", "0")) as engine:
        disk = engine.json("GET", "/status")[1]["disk"]
        assert disk["capacity_bytes"] == 0
        assert "too little beyond the 10.0 GiB it keeps free" in disk["off_reason"]


def test_status_counts_its_checks_and_the_pipelines_it_built(tmp_path):
    with FakeSplash(tmp_path, model=DENSE) as engine:
        status = engine.json("GET", "/status")[1]
        assert set(status["memory_governor"]["count_checks"]) == {
            "covered",
            "overcounted",
            "short_releases",
        }
        assert status["metal"]["pipelines_created_while_serving"] == 0
        assert status["state"]["idle_cached_cells"] >= 0
        assert status["warmup"]["prefill_row_classes"] is True
        assert status["memory_plan"]["budget"]["default_lanes_context_tokens"] == 0
        parts = status["metrics"]["ttft_parts_ms"]
        assert "unit_wait" in parts and "own_prefill" in parts


def test_metrics_name_the_split_reads_and_the_write_totals(tmp_path):
    with FakeSplash(tmp_path, model=FLASH_NEXT, args=("--max-cache-disk", "1G")) as engine:
        engine.json("POST", "/v1/chat/completions", chat_body(max_tokens=24))
        text = engine.request("GET", "/metrics")[2].decode()
        for series in (
            "splash_disk_spilled_kv_read_bytes_total",
            "splash_disk_weights_read_bytes_total",
            "splash_disk_written_last_hour_bytes",
            "splash_disk_written_last_day_bytes",
        ):
            assert series in text, series
