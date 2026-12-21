"""Splash 1.7.4 to 1.8.0 in the fake: Qwen4-35B-A3B and its 1,048,576-token window,
NVFP4 KV for it alone, each model's own activations, the stop drain, the reuse ends
in usage and /status, and the fields /status gained and lost.

The fake models the newest engine, so the older test files keep their releases'
shape where it still holds.
"""

from __future__ import annotations

import importlib
import json
import signal
import sys
import threading
import time
import urllib.request

from test_startup_and_signals import run_cli

from conftest import chat_body
from harness import PKG, FakeSplash

sys.path.insert(0, str(PKG))

QWEN4 = "unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M"
DENSE = "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M"
INKLING = "unsloth/Inkling-2-Mini-GGUF:UD-Q4_K_M"


def test_qwen4_is_a_family_with_its_own_draft():
    families = importlib.import_module("install.families")

    # Muse-Glimmer-1.5-30B follows them from 1.9.0.
    assert [f.name for f in families.FAMILIES][:7] == [
        "Qwen3.8-27B",
        "Qwen3.6-35B-A3B",
        "Qwen3.5-122B-A10B",
        "Qwen3.8-Flash-Next",
        "Qwen4-35B-A3B",
        "Flint",
        "Inkling-2-Mini",
    ]
    qwen4 = families.named("Qwen4-35B-A3B")
    assert qwen4.draft_repo == "incoai/Qwen4-35B-A3B-DFlash2"
    assert qwen4.vision is True


def test_the_new_serve_options_parse_as_splash_does(tmp_path):
    for args, message in (
        (["--max-context", "1048577"], "must be 'auto' or a token count up to 1048576"),
        (["--cache-history-spacing", "2K"], "--cache-history-spacing"),
        (["--max-cache-disk", "0", "--cache-history-spacing", "16K"], "--cache-history-spacing needs the SSD cache"),
        (["--shutdown-timeout", "16"], "--shutdown-timeout"),
        (["--weights", "q4"], "--weights"),
    ):
        result = run_cli(tmp_path, "serve", "--model", QWEN4, *args)
        assert result.returncode == 2 and message in result.stderr, (args, result.stderr)


def test_qwen4_serves_its_whole_window_without_yarn(tmp_path):
    with FakeSplash(tmp_path, model=QWEN4, args=["--no-webui", "--max-context", "1024K"]) as engine:
        status = engine.json("GET", "/status")[1]
        assert status["maximum_context_tokens"] == 1_048_576
        assert status["identity"]["cache"]["rope_scaling"] is None
        assert status["memory_plan"]["model"]["model_name"] == "Qwen4-35B-A3B"
        # Its own activations are BF16, like Inkling's.
        assert status["identity"]["cache"]["activations"] == "bf16"
        # A PLE table and experts that can stream, as Flash-Next's.
        assert status["memory_plan"]["budget"]["streamed_table_bytes"] > 0


def test_other_families_stop_at_the_yarn_ceiling(tmp_path):
    result = run_cli(tmp_path, "serve", "--model", DENSE, "--max-context", "1024K", "--no-webui")
    assert result.returncode == 1
    allowed = int(result.stderr.rsplit("pass at most ", 1)[1].split()[0])
    assert allowed <= 1_010_000


def test_nvfp4_kv_is_qwen4_s_alone(tmp_path):
    with FakeSplash(tmp_path / "qwen4", model=QWEN4, args=["--no-webui", "--kv-format", "nvfp4"]) as engine:
        kv = engine.json("GET", "/status")[1]["identity"]["kv"]
        assert (kv["format"], kv["quantization"], kv["scale_type"]) == ("nvfp4", "e2m1_block16", "float8_e4m3")
    result = run_cli(tmp_path / "dense", "serve", "--model", DENSE, "--kv-format", "nvfp4", "--no-webui")
    assert result.returncode == 1
    assert (
        "--kv-format nvfp4 is the KV format Qwen4-35B-A3B was trained with; Qwen3.8-27B takes int8 or bf16"
        in result.stderr
    )


def test_activations_follow_the_model_unless_given(tmp_path):
    with FakeSplash(tmp_path / "dense", model=DENSE) as engine:
        assert engine.json("GET", "/status")[1]["identity"]["cache"]["activations"] == "auto"
    with FakeSplash(tmp_path / "inkling", model=INKLING) as engine:
        assert engine.json("GET", "/status")[1]["identity"]["cache"]["activations"] == "bf16"
    with FakeSplash(tmp_path / "given", model=INKLING, args=["--no-webui", "--activations", "auto"]) as engine:
        assert engine.json("GET", "/status")[1]["identity"]["cache"]["activations"] == "auto"


def test_usage_and_status_say_why_reuse_ended(tmp_path):
    with FakeSplash(tmp_path, model=DENSE) as engine:
        body = chat_body(" ".join(f"word{i}" for i in range(200)), reasoning_effort="none")
        reply = engine.json("POST", "/v1/chat/completions", body)[1]
        first = reply["usage"]["prompt_tokens_details"]
        assert first["reuse_end"] == "nothing_matched" and first["reuse_end_tokens"] == 0
        answer = reply["choices"][0]["message"]["content"]
        follow_up = {
            "messages": [
                *body["messages"],
                {"role": "assistant", "content": answer},
                {"role": "user", "content": "and then?"},
            ],
            "reasoning_effort": "none",
        }
        second = engine.json("POST", "/v1/chat/completions", follow_up)[1]["usage"]["prompt_tokens_details"]
        assert second["reuse_end"] == "prefix_end" and second["reuse_end_tokens"] > 0
        status = engine.json("GET", "/status")[1]
        cache = status["cache"]
        assert cache["reuse_ends"]["nothing_matched"] == 1 and cache["reuse_ends"]["prefix_end"] == 1
        assert 0 < cache["token_hit_rate"] < 1 and cache["prompt_tokens"] > 0
        assert set(status["disk"]["written_by"]) == {"states", "kv_demotions", "kv_copies", "kv_window_parts"}
        assert status["requests"]["timed_out"] == 0
        assert status["admission"]["stalled_wait_ms"] == 0.0


def test_a_stop_signal_lets_running_requests_finish(tmp_path):
    engine = FakeSplash(
        tmp_path, model=DENSE, args=["--no-webui", "--shutdown-timeout", "5"], env={"FAKE_SPLASH_TOKS": "40"}
    )
    with engine:
        results: dict[str, object] = {}

        def slow() -> None:
            request = urllib.request.Request(
                engine.base_url + "/v1/chat/completions",
                data=json.dumps(chat_body(max_tokens=20)).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                results["status"] = response.status
                results["finish"] = json.loads(response.read())["choices"][0]["finish_reason"]

        thread = threading.Thread(target=slow)
        thread.start()
        time.sleep(0.2)
        engine.signal_group(signal.SIGINT)
        engine.wait_for_line(r"Stopping · running requests get up to 5 s to finish")
        thread.join(timeout=20)
        assert results["status"] == 200 and results["finish"] in ("stop", "length")
        assert engine.process is not None and engine.process.wait(timeout=10) == 0
        engine.wait_for_line(r"Stopping · releasing engine resources")


def test_a_shutdown_timeout_of_0_stops_at_once(tmp_path):
    with FakeSplash(tmp_path, model=DENSE, args=["--no-webui", "--shutdown-timeout", "0"]) as engine:
        engine.signal_group(signal.SIGINT)
        assert engine.process is not None and engine.process.wait(timeout=10) == 0
        assert not any("running requests get up to" in line for line in engine.stdout + engine.stderr)
