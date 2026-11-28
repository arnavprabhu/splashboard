"""Splash 1.7.3 in the manager: the support range, the new engine options, the
reasoning-effort conflict, the Neural Engine recalibration, the SSD cache's split
reads and write totals, and the cached state a request reuses.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import FastAPI

from splash_gui.engine import discovery
from splash_gui.metrics.live import MetricsHub
from splash_gui.models import catalog as cat
from splash_gui.proxy.shapes import UsageCapture
from splash_gui.settings import parsers as p
from splash_gui.settings.validation import REASONING_EFFORT_CONFLICT, validate_document

from .fakeengine import MODEL, MODEL_27B
from .test_flags import MLX, launch
from .test_metrics_live import status as base_status
from .test_proxy import usage_row

INKLING = "unsloth/Inkling-2-Mini-GGUF:UD-Q4_K_M"
FLINT = "unsloth/flint-GGUF:UD-Q4_K_XL"


def test_the_supported_range_is_1_7_3() -> None:
    assert discovery.SUPPORTED_RANGE == ">=1.7.3 <1.8.0"
    assert discovery.support_for((1, 7, 3)) == "supported"
    assert discovery.support_for((1, 7, 9)) == "supported"
    assert discovery.support_for((1, 7, 2)) == "too_old"
    assert discovery.support_for((1, 8, 0)) == "untested"


def test_the_new_defaults_pass_no_flag(paths) -> None:
    spec = launch(paths)
    for flag in (
        "--cached-states",
        "--activations",
        "--max-concurrent-requests",
        "--reasoning-effort",
        "--chat-template-file",
    ):
        assert flag not in spec.argv


@pytest.mark.parametrize(
    "serve, flag, value",
    [
        ({"cached_states": "exact"}, "--cached-states", "exact"),
        ({"activations": "bf16"}, "--activations", "bf16"),
        ({"chat_template_file": "/tmp/t.jinja"}, "--chat-template-file", "/tmp/t.jinja"),
    ],
)
def test_a_setting_becomes_its_flag(paths, serve: dict[str, Any], flag: str, value: str) -> None:
    spec = launch(paths, model_serve=serve)
    assert spec.argv[spec.argv.index(flag) + 1] == value


def test_the_requests_at_once_reach_the_engine(paths) -> None:
    spec = launch(paths, glob={"serve": {"max_concurrent_requests": 8}})
    assert spec.argv[spec.argv.index("--max-concurrent-requests") + 1] == "8"


def test_reasoning_effort_and_the_default_cannot_go_together() -> None:
    # An effort for every request and a default for the requests that ask for one
    # are contradictory; the engine refuses both flags, and so does the settings file.
    result = validate_document(
        {
            "version": 4,
            "global": {"serve": {"reasoning_effort": "low"}},
            "models": {MLX: {"serve": {"default_reasoning_effort": "high"}}},
        }
    )
    assert [(i.key, i.code) for i in result.errors] == [
        ("serve.default_reasoning_effort", "conflict")
    ]
    assert "--reasoning-effort" in REASONING_EFFORT_CONFLICT


def test_reasoning_effort_alone_reaches_every_request(paths) -> None:
    spec = launch(paths, glob={"serve": {"reasoning_effort": "none"}})
    assert spec.argv[spec.argv.index("--reasoning-effort") + 1] == "none"


def test_the_option_limits_are_the_engines() -> None:
    assert p.CACHED_STATES == ("int8", "exact") and p.ACTIVATIONS == ("auto", "bf16")
    assert (p.DEFAULT_CONCURRENT_REQUESTS, p.MAX_CONCURRENT_REQUESTS) == (4, 8)


def test_inkling_is_a_family_with_its_geometry() -> None:
    assert cat.family_guess(INKLING) == "Inkling-2-Mini"
    assert cat.family_guess("mlx-community/Inkling-2-Mini-4bit") == "Inkling-2-Mini"
    # 48 applications over 8 KV heads of 128, 40 of them sliding over 1023 tokens.
    assert cat.KV_GEOMETRY["Inkling-2-Mini"] == (48, 8, 128)
    assert cat.WINDOWED_KV["Inkling-2-Mini"] == (40, 1023)
    assert cat.FAMILY_DRAFT_BYTES["Inkling-2-Mini"] == 990_000_000
    # It loads from a GGUF or an MLX conversion, with vision.
    assert cat.projector({"mmproj-Q8_0.gguf": None}, "Inkling-2-Mini") == "mmproj-Q8_0.gguf"
    assert cat.projector({"mmproj-Q8_0.gguf": None}, "Qwen3.8-27B") is None


def test_the_disk_metrics_split_their_reads_and_keep_write_totals(app: FastAPI) -> None:
    hub = app.state.manager.metrics
    assert isinstance(hub, MetricsHub)
    status = base_status(
        disk__spilled_kv_read_bytes=70,
        disk__weights_read_bytes=30,
        disk__written_last_hour_bytes=64,
        disk__written_last_day_bytes=128,
        disk__off_reason="1.3 GiB available on /System/Volumes/Data is too little",
    )
    disk = hub.derive(status, 100.0).disk
    assert (disk.written_last_hour_bytes, disk.written_last_day_bytes) == (64, 128)
    assert disk.off_reason is not None and disk.off_reason.startswith("1.3 GiB available")
    # The rates need a previous sample; the totals do not.
    assert disk.spilled_kv_read_bps is None and disk.weights_read_bps is None


def test_the_neural_engine_is_calibrated_only_for_a_dense_model() -> None:
    # --recalibrate-ane is a dense family's option (the engine ignores it otherwise).
    assert frozenset({"Qwen3.8-27B"}) == cat.DENSE_FAMILIES
    assert cat.family_guess("unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M") not in cat.DENSE_FAMILIES
    assert cat.family_guess(FLINT) not in cat.DENSE_FAMILIES


# --- the cached state a request reuses ---------------------------------------------------------


def capture(shape: Any, payload: dict[str, Any], *, stream: bool) -> UsageCapture:
    usage = UsageCapture(shape, "/v1/x", stream=stream)
    if stream:
        usage.feed(f"event: {payload.get('type', '')}\ndata: {json.dumps(payload)}\n\n".encode())
    else:
        usage.feed(json.dumps(payload).encode())
    usage.finish()
    return usage


def test_each_shape_reports_the_cached_state_it_reused() -> None:
    """Chat states it in `prompt_tokens_details`, Responses in
    `input_tokens_details` and Messages at the usage's own level."""
    chat = capture(
        "chat",
        {
            "usage": {
                "prompt_tokens": 40,
                "completion_tokens": 5,
                "prompt_tokens_details": {
                    "cached_tokens": 32,
                    "prefix_tokens": 32,
                    "state_source": "disk",
                    "lost_state": True,
                },
            }
        },
        stream=False,
    )
    assert (chat.cached_tokens, chat.prefix_tokens, chat.state_source, chat.lost_state) == (
        32,
        32,
        "disk",
        True,
    )
    responses = {
        "object": "response",
        "status": "completed",
        "output": [{"type": "message"}],
        "usage": {
            "input_tokens": 40,
            "input_tokens_details": {
                "cached_tokens": 32,
                "prefix_tokens": 30,
                "state_source": "memory",
                "lost_state": False,
            },
            "output_tokens": 5,
        },
    }
    for stream, payload in (
        (False, responses),
        (True, {"type": "response.completed", "response": responses}),
    ):
        usage = capture("responses", payload, stream=stream)
        assert (usage.cached_tokens, usage.prefix_tokens, usage.state_source) == (32, 30, "memory")
        assert usage.lost_state is False
    messages = {
        "type": "message",
        "content": [{"type": "text", "text": "hi"}],
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 40,
            "cache_read_input_tokens": 32,
            "output_tokens": 5,
            "prefix_tokens": 32,
            "state_source": "disk",
            "lost_state": False,
        },
    }
    usage = capture("messages", messages, stream=False)
    assert (usage.cached_tokens, usage.prefix_tokens, usage.state_source) == (32, 32, "disk")


def test_a_reused_state_reaches_the_usage_row(harness_factory) -> None:
    h = harness_factory()
    assert h.load()["state"] == "ready"
    prompt = " ".join(["the quick brown fox jumps over the lazy dog"] * 12)
    chat = {"messages": [{"role": "user", "content": prompt}], "max_tokens": 4}
    first = h.client.post("/v1/chat/completions", json={**chat, "model": MODEL})
    assert first.status_code == 200, first.text
    second = h.client.post("/v1/chat/completions", json={**chat, "model": MODEL})
    assert second.status_code == 200, second.text
    row = usage_row(h, second.headers["x-splash-request-id"])
    assert row["cached_tokens"] and row["prefix_tokens"] == row["cached_tokens"]
    assert row["state_source"] == "memory"
    assert row["lost_state"] is False


# --- recalibrating the Neural Engine -----------------------------------------------------------


def test_recalibrating_the_neural_engine_reaches_the_next_start(harness_factory) -> None:
    h = harness_factory(installed=(MODEL_27B,))
    assert h.load(MODEL_27B)["state"] == "ready"
    response = h.client.post("/api/admin/engine/recalibrate-ane")
    assert response.status_code == 202, response.text
    assert h.wait_state("ready", timeout=30)["state"] == "ready"
    argv = h.fake("GET", "/_fake/state")["argv"]
    assert "--recalibrate-ane" in argv
    # The option is for that start alone: the next restart leaves it out.
    assert h.client.post("/api/admin/engine/restart").status_code == 202
    assert h.wait_state("ready", timeout=30)["state"] == "ready"
    assert "--recalibrate-ane" not in h.fake("GET", "/_fake/state")["argv"]


def test_recalibrating_is_refused_without_a_neural_engine_pass(harness_factory) -> None:
    h = harness_factory(installed=(MODEL_27B, FLINT))
    assert h.load(FLINT)["state"] == "ready"
    response = h.client.post("/api/admin/engine/recalibrate-ane")
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "no_neural_engine_pass"


def test_recalibrating_is_refused_with_the_neural_engine_off(harness_factory) -> None:
    h = harness_factory(installed=(MODEL_27B,))
    assert h.load(MODEL_27B)["state"] == "ready"
    h.patch_settings({"global": {"serve": {"disable_ane": True}}})
    response = h.client.post("/api/admin/engine/recalibrate-ane")
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "neural_engine_disabled"
