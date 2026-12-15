"""Splash 1.7.4 to 1.8.0 in the manager: the support range, Qwen4-35B-A3B, the new
engine options and their settings (v5), NVFP4 KV for Qwen4 alone, each model's own
activations, the stop grace, the reuse end of a request, prompts that do not fit, and
the sliding window's new status.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import FastAPI

from splash_gui.engine import discovery
from splash_gui.engine.startup import classify_error
from splash_gui.engine.supervisor import Supervisor, _Run
from splash_gui.metrics.live import MetricsHub
from splash_gui.models import catalog as cat
from splash_gui.proxy.shapes import UsageCapture
from splash_gui.settings import parsers as p
from splash_gui.settings.metadata import FIELDS_BY_KEY
from splash_gui.settings.model import SETTINGS_VERSION
from splash_gui.settings.store import migrate
from splash_gui.settings.validation import validate_document

from .test_flags import MLX, launch
from .test_metrics_live import status as base_status
from .test_proxy import h_ready  # noqa: F401  (fixture)

QWEN4 = "unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M"
QWEN4_MLX = "mlx-community/Qwen4-35B-A3B-4bit"
FLINT = "unsloth/flint-GGUF:UD-Q4_K_XL"


def test_the_supported_range_is_1_8() -> None:
    assert discovery.SUPPORTED_RANGE == ">=1.8.0 <1.9.0"
    assert discovery.support_for((1, 8, 0)) == "supported"
    assert discovery.support_for((1, 8, 9)) == "supported"
    assert discovery.support_for((1, 7, 3)) == "too_old"
    assert discovery.support_for((1, 9, 0)) == "untested"


# --- Qwen4-35B-A3B -----------------------------------------------------------------


def test_qwen4_is_a_family_with_a_million_token_window() -> None:
    assert cat.family_guess(QWEN4) == "Qwen4-35B-A3B"
    assert cat.family_guess(QWEN4_MLX) == "Qwen4-35B-A3B"
    assert cat.FAMILY_MAX_CONTEXT["Qwen4-35B-A3B"] == 1_048_576
    # The other Qwen families stretch to 1,010,000 with YaRN; Flint stays at its window.
    assert cat.FAMILY_MAX_CONTEXT["Qwen3.8-27B"] == 1_010_000
    assert cat.FAMILY_MAX_CONTEXT["Flint"] == 262_144
    assert cat.DRAFT_REPOS["Qwen4-35B-A3B"] == "incoai/Qwen4-35B-A3B-DFlash2"
    assert cat.KV_GEOMETRY["Qwen4-35B-A3B"] == (10, 2, 256)
    assert cat.PLE_BYTES["Qwen4-35B-A3B"] == 11_520_258_240
    seeded = {repo for family, repo, *_ in cat.SEED if family == "Qwen4-35B-A3B"}
    assert {"unsloth/Qwen4-35B-A3B-GGUF", QWEN4_MLX} <= seeded
    assert any(repo == "prism-ml/Ternary-Bonsai-2.5-27B-GGUF" for _, repo, *_ in cat.SEED)


def test_nvfp4_kv_takes_about_half_of_int8_s() -> None:
    int8 = cat.kv_bytes("Qwen4-35B-A3B", 1_048_576)
    nvfp4 = cat.kv_bytes("Qwen4-35B-A3B", 1_048_576, nvfp4=True)
    # 144 of 260 bytes a head and token, plus the indexer's keys either way.
    assert 0.55 < nvfp4 / int8 < 0.62


def test_a_root_split_gguf_takes_the_shared_ngram_table() -> None:
    """ISTA-DASLab keeps a Qwen4 repository's PLE n-gram table once in ngram/, each
    root split GGUF's last part; -ngram-Q8_0 takes the smaller table."""
    files: dict[str, int | None] = {
        "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf": 10,
        "ngram/Qwen4-35B-A3B-ngram-BF16.gguf": 40,
        "ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf": 20,
        "imatrix.gguf": 1,
    }
    variants = {
        v.name: v for v in cat.gguf_variants("ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF", files)
    }
    assert set(variants) == {"IQ3_XXS", "IQ3_XXS-ngram-Q8_0"}
    assert variants["IQ3_XXS"].size == 50 and variants["IQ3_XXS"].unloadable is None
    assert variants["IQ3_XXS-ngram-Q8_0"].size == 30


def test_dot_named_and_folder_whole_files_are_variants() -> None:
    assert (
        cat.variant_name("mradermacher/Qwen4-35B-A3B-GGUF", "Qwen4-35B-A3B.Q4_K_M.gguf") == "Q4_K_M"
    )
    files: dict[str, int | None] = {"Q4_K_M/Qwen4-35B-A3B.Q4_K_M.gguf": 10}
    [variant] = cat.gguf_variants("DevQuasar/Qwen4-35B-A3B-GGUF", files)
    assert variant.name == "Q4_K_M" and variant.unloadable is None


# --- the new options -------------------------------------------------------------------


def test_the_new_defaults_pass_no_flag(paths) -> None:
    spec = launch(paths)
    for flag in (
        "--weights",
        "--ple-file-cache",
        "--cache-history-spacing",
        "--strict-thinking",
        "--shutdown-timeout",
        "--activations",
        "--loop-adapter",
        "--draft-revision",
        "--gpu-share",
        "--lora",
    ):
        assert flag not in spec.argv, flag


@pytest.mark.parametrize(
    "glob, flag, value",
    [
        ({"weights": "auto"}, "--weights", "auto"),
        ({"ple_file_cache": True}, "--ple-file-cache", "on"),
        ({"cache_history_spacing": "16K"}, "--cache-history-spacing", "16K"),
        ({"shutdown_timeout": "10s"}, "--shutdown-timeout", "10s"),
        ({"activations": "auto"}, "--activations", "auto"),
        ({"activations": "bf16"}, "--activations", "bf16"),
        ({"gpu_share": 75}, "--gpu-share", "75"),
    ],
)
def test_a_global_setting_becomes_its_flag(
    paths, glob: dict[str, Any], flag: str, value: str
) -> None:
    spec = launch(paths, glob={"serve": glob})
    assert spec.argv[spec.argv.index(flag) + 1] == value


def test_strict_thinking_is_a_switch(paths) -> None:
    spec = launch(paths, glob={"serve": {"strict_thinking": True}})
    assert "--strict-thinking" in spec.argv


def test_per_model_options_reach_the_engine(paths) -> None:
    spec = launch(
        paths,
        model_serve={
            "draft_revision": "v2",
            "loop_adapter": "sliderforthewin/Looped-Qwen4-35B-A3B:mlx/default_t2",
            "kv_format": "nvfp4",
        },
        model=QWEN4,
    )
    argv = list(spec.argv)
    assert argv[argv.index("--draft-revision") + 1] == "v2"
    assert (
        argv[argv.index("--loop-adapter") + 1]
        == "sliderforthewin/Looped-Qwen4-35B-A3B:mlx/default_t2"
    )
    assert argv[argv.index("--kv-format") + 1] == "nvfp4"


def test_lora_reaches_the_engine_as_an_absolute_path(paths, tmp_path) -> None:
    """--lora (1.8.1) goes on argv as _local_path spells it: absolute, its parent
    resolved, the folder's own name kept."""
    adapter = tmp_path / "my-adapter"
    adapter.mkdir()
    spec = launch(paths, model_serve={"lora": str(adapter)})
    argv = list(spec.argv)
    assert argv[argv.index("--lora") + 1] == str(adapter.parent.resolve() / adapter.name)


def test_nvfp4_is_a_model_setting_only() -> None:
    result = validate_document(
        {"version": SETTINGS_VERSION, "global": {"serve": {"kv_format": "nvfp4"}}}
    )
    assert not result.ok
    other = validate_document(
        {"version": SETTINGS_VERSION, "models": {MLX: {"serve": {"kv_format": "nvfp4"}}}}
    )
    assert ("serve.kv_format", "family_kv_format") in [(i.key, i.code) for i in other.errors]
    own = validate_document(
        {"version": SETTINGS_VERSION, "models": {QWEN4: {"serve": {"kv_format": "nvfp4"}}}}
    )
    assert own.ok, own.errors


def test_history_spacing_needs_the_ssd_cache() -> None:
    result = validate_document(
        {
            "version": SETTINGS_VERSION,
            "global": {"serve": {"max_cache_disk": "0", "cache_history_spacing": "16K"}},
        }
    )
    assert [i.key for i in result.errors] == ["serve.cache_history_spacing"]
    default = validate_document(
        {"version": SETTINGS_VERSION, "global": {"serve": {"max_cache_disk": "0"}}}
    )
    assert default.ok


def test_options_a_family_ignores_warn() -> None:
    result = validate_document(
        {
            "version": SETTINGS_VERSION,
            "models": {
                FLINT: {"serve": {"strict_thinking": True}},
                MLX: {"serve": {"loop_adapter": "owner/Looped-Adapter:mlx/default_t2"}},
            },
        }
    )
    warned = {(i.key, i.code) for i in result.warnings}
    assert ("serve.strict_thinking", "ignored") in warned
    assert ("serve.loop_adapter", "ignored") in warned


def test_the_limits_are_the_engines() -> None:
    assert p.MAX_SERVED_CONTEXT_TOKENS == 1_048_576
    assert p.parse_max_context("1024K") == 1_048_576
    assert p.parse_cache_history_spacing("8K") == 8192
    with pytest.raises(ValueError):
        p.parse_cache_history_spacing("2K")
    assert p.parse_shutdown_timeout("off") == 0.0 and p.parse_shutdown_timeout("15") == 15.0
    with pytest.raises(ValueError):
        p.parse_shutdown_timeout("16")
    assert p.named_effort("off") == "none"
    assert FIELDS_BY_KEY["serve.max_context"].max == 1_048_576
    assert FIELDS_BY_KEY["serve.kv_format"].choices == ("int8", "bf16", "nvfp4")
    assert FIELDS_BY_KEY["serve.activations"].choices == ("default", "auto", "bf16")


# --- settings v5 ------------------------------------------------------------------------


def test_v5_lets_each_model_take_its_own_activations() -> None:
    data, _ = migrate(
        {
            "version": 4,
            "global": {
                "serve": {"activations": "auto"},
                "engine": {
                    "extra_flags": [
                        {"flag": "--weights", "value": "auto"},
                        {"flag": "--strict-thinking", "value": None},
                        {"flag": "--some-new-flag", "value": "x"},
                    ]
                },
            },
            "models": {MLX: {"serve": {"activations": "auto"}}},
        }
    )
    # v6 adopted --gpu-share and --lora; the v5 activations move is unchanged.
    assert data["version"] == SETTINGS_VERSION == 6
    serve = data["global"]["serve"]
    assert serve["activations"] == "default"
    assert serve["weights"] == "auto" and serve["strict_thinking"] is True
    assert [f["flag"] for f in data["global"]["engine"]["extra_flags"]] == ["--some-new-flag"]
    # A model's own auto was chosen, so it stays.
    assert data["models"][MLX]["serve"]["activations"] == "auto"


# --- stopping ----------------------------------------------------------------------------


def test_the_stop_waits_for_the_engine_s_grace(paths) -> None:
    def grace(glob: dict[str, Any] | None) -> float:
        spec = launch(paths, glob={"serve": glob} if glob else None)
        process: Any = None
        run = _Run(
            process=process, model=MLX, port=1, key="", spec=spec, session_id=None, started_mono=0.0
        )
        return run.shutdown_grace_s

    assert grace(None) == 5.0
    assert grace({"shutdown_timeout": "12"}) == 12.0
    assert grace({"shutdown_timeout": "off"}) == 0.0
    assert Supervisor.max_drain_s == 15.0


def test_an_nvfp4_refusal_points_at_the_setting() -> None:
    error = classify_error(
        "error: runtime bootstrap failed [resource_assembly/configuration]: --kv-format nvfp4 is "
        "the KV format Qwen4-35B-A3B was trained with; Qwen3.8-27B takes int8 or bf16"
    )
    assert error is not None and error.code == "invalid_setting"
    assert error.message.startswith("Settings · KV precision (serve.kv_format)")
    assert error.suggestions[0].patch == {"serve.kv_format": "int8"}


# --- requests -----------------------------------------------------------------------------


def test_usage_says_why_reuse_ended() -> None:
    usage = UsageCapture("chat", "/v1/chat/completions", stream=False)
    usage.feed(
        json.dumps(
            {
                "usage": {
                    "prompt_tokens": 40,
                    "completion_tokens": 2,
                    "prompt_tokens_details": {
                        "cached_tokens": 32,
                        "reuse_end": "kv_without_state",
                        "reuse_end_tokens": 8,
                    },
                }
            }
        ).encode()
    )
    usage.finish()
    assert usage.reuse_end == "kv_without_state"


@pytest.mark.parametrize(
    "message, condition",
    [
        (
            "prompt does not fit in this server's memory: 90000 tokens > 60000 tokens it holds for "
            "this request now; shorten the conversation, or restart the server with a larger "
            "--max-memory if one was set below this Mac's memory",
            "capacity_exhausted",
        ),
        (
            "prompt does not fit in the SSD cache: 900000 tokens; shorten the conversation, or "
            "restart the server with a larger --max-cache-disk",
            "kv_disk_quota",
        ),
        (
            "prompt is too long: 900000 tokens do not fit in the SSD cache now; shorten the "
            "conversation, or restart the server with a larger --max-cache-disk",
            "kv_disk_quota",
        ),
    ],
)
def test_a_prompt_that_does_not_fit_raises_its_alert(h_ready, message: str, condition: str) -> None:  # noqa: F811
    h_ready.state.proxy._alerts(400, "context_length_exceeded", message)
    assert h_ready.state.alerts.active(condition)


def test_a_prompt_over_the_context_raises_no_alert(h_ready) -> None:  # noqa: F811
    alerts = h_ready.state.alerts
    h_ready.state.proxy._alerts(
        400,
        "context_length_exceeded",
        "prompt exceeds the context window: 300000 tokens > 262144 maximum input tokens",
    )
    assert not alerts.active("capacity_exhausted") and not alerts.active("kv_disk_quota")


def test_the_sliding_window_reports_its_units(app: FastAPI) -> None:
    hub = app.state.manager.metrics
    assert isinstance(hub, MetricsHub)
    status = base_status(
        kv__window={
            "window_pages": 16,
            "pinned_blocks": 2,
            "window_units": 5,
            "upgrades": 0,
            "refused_states": 0,
        }
    )
    kv = hub.derive(status, 100.0).kv
    assert (kv.window_pages, kv.window_pinned_blocks, kv.window_units) == (16, 2, 5)
