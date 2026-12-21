"""Splash 1.8.1 to 1.9.0 in the fake: Muse-Glimmer-1.5-30B, the GPU share at the
start and while serving, the decode gap, the queue that follows the lanes, up to
64 lanes, the new option values, and the fields /status gained.
"""

from __future__ import annotations

import importlib
import json
import sys

from test_startup_and_signals import run_cli

from harness import PKG, FakeSplash

sys.path.insert(0, str(PKG))

MUSE = "meta-models/Muse-Glimmer-1.5-30B-GGUF:INT4-Q4_K"
DENSE = "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M"


def test_release_is_1_9_0():
    assert json.loads((PKG / "release.json").read_text())["version"] == "1.9.0"


def test_muse_glimmer_is_a_family_with_its_publisher_s_draft():
    families = importlib.import_module("install.families")

    assert [f.name for f in families.FAMILIES][-1] == "Muse-Glimmer-1.5-30B"
    muse = families.named("Muse-Glimmer-1.5-30B")
    assert muse.draft_repo == "meta-models/Muse-Glimmer-1.5-30B-assistant"
    assert muse.vision is True and muse.video_format is not None
    assert (muse.sampling.temperature, muse.sampling.top_p, muse.sampling.top_k) == (1.0, 0.95, 64)


def test_muse_serves_its_whole_window_with_bf16_activations(tmp_path):
    with FakeSplash(tmp_path, model=MUSE, args=["--no-webui", "--max-context", "512K"]) as engine:
        status = engine.json("GET", "/status")[1]
        # Its window is 1,048,576 tokens, which its full layers serve without RoPE,
        # so no YaRN past 256K.
        assert status["memory_plan"]["budget"]["context_bounds"]["window"] == 1_048_576
        assert status["identity"]["cache"]["rope_scaling"] is None
        assert status["memory_plan"]["model"]["model_name"] == "Muse-Glimmer-1.5-30B"
        assert status["identity"]["cache"]["activations"] == "bf16"
        # Its sliding layers' floor, as Flint's.
        assert status["memory_plan"]["budget"]["kv_window"]["floor_pages"] > 0
        reasoning = engine.json("GET", "/v1/models")[1]["data"][0].get("reasoning")
        if reasoning is not None:
            assert reasoning["efforts"] == ["low", "medium", "high", "xhigh"]


def test_the_new_serve_options_parse_as_splash_does(tmp_path):
    for args, message in (
        (["--gpu-share", "49"], "must be a whole percent from 50 to 100"),
        (["--decode-gap", "0"], "must be whole milliseconds from 1 to 30000"),
        (["--max-concurrent-requests", "65"], "must be a number of requests from 1 to 64"),
        (["--queue-size", "lots"], "must be 'auto' or a positive number of requests such as 32"),
        (["--strict-thinking", "maybe"], "must be auto, on (or 1, true) or off (or 0, false)"),
        (["--ple-file-cache", "sometimes"], "--ple-file-cache"),
    ):
        result = run_cli(tmp_path, "serve", "--model", DENSE, *args)
        assert result.returncode == 2 and message in result.stderr, (args, result.stderr)


def test_status_reports_the_gpu_share_and_the_post_changes_it(tmp_path):
    with FakeSplash(tmp_path, model=DENSE, args=["--no-webui", "--gpu-share", "75", "--decode-gap", "250"]) as engine:
        status = engine.json("GET", "/status")[1]
        assert status["gpu_share"] == {"percent": 75, "paused_ms": 0.0}
        assert status["scheduler"]["decode_gap_target_ms"] == 250
        code, body = engine.json("POST", "/v1/gpu-share", {"percent": 50})
        assert code == 200 and body == {"gpu_share": {"percent": 50, "paused_ms": 0.0}}
        assert engine.json("GET", "/status")[1]["gpu_share"]["percent"] == 50
        code, body = engine.json("POST", "/v1/gpu-share", {"percent": 40})
        assert code == 400 and "percent must be a whole number from 50 to 100" in body["error"]["message"]
        code, body = engine.json("POST", "/v1/gpu-share", {"percent": 60, "extra": 1})
        assert code == 400 and body["error"]["message"] == "extra is not supported"


def test_the_queue_follows_the_lanes(tmp_path):
    with FakeSplash(tmp_path, model=DENSE, args=["--no-webui", "--max-concurrent-requests", "32"]) as engine:
        status = engine.json("GET", "/status")[1]
        # Auto admits twice the lanes, at least 32.
        assert status["transport"]["pending_limit"] == 64
        typical = status["memory_plan"]["budget"]["typical_requests"]
        assert [row["context_tokens"] for row in typical] == [4096, 16384, 32768]
