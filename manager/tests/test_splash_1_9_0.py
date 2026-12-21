"""Splash 1.8.1 to 1.9.0 in the manager: the support range, Muse-Glimmer-1.5-30B, the
decode gap, the queue that follows the lanes, up to 64 lanes, the PLE file cache and
Finish thinking as three-way choices, and their settings (v6).
"""

from __future__ import annotations

import pytest

from splash_gui.engine import discovery
from splash_gui.engine.startup import classify_error
from splash_gui.models import catalog as cat
from splash_gui.models import compat
from splash_gui.settings import parsers as p
from splash_gui.settings.model import SETTINGS_VERSION, SettingsDocument
from splash_gui.settings.store import migrate
from splash_gui.settings.validation import validate_document

from .test_flags import launch

MUSE = "meta-models/Muse-Glimmer-1.5-30B-GGUF:INT4-Q4_K"
MUSE_MLX = "mlx-community/Muse-Glimmer-1.5-30B-MLX-4bit"


def test_the_supported_range_is_1_9() -> None:
    assert discovery.SUPPORTED_RANGE == ">=1.9.0 <1.10.0"
    assert discovery.support_for((1, 9, 0)) == "supported"
    assert discovery.support_for((1, 9, 4)) == "supported"
    assert discovery.support_for((1, 8, 2)) == "too_old"
    assert discovery.support_for((1, 10, 0)) == "untested"


# --- Muse-Glimmer-1.5-30B ----------------------------------------------------------


def test_muse_glimmer_is_a_dense_family_with_a_million_token_window() -> None:
    assert cat.family_guess(MUSE) == cat.family_guess(MUSE_MLX) == "Muse-Glimmer-1.5-30B"
    assert "Muse-Glimmer-1.5-30B" in cat.DENSE_FAMILIES
    assert cat.FAMILY_MAX_CONTEXT["Muse-Glimmer-1.5-30B"] == 1_048_576
    assert cat.DRAFT_REPOS["Muse-Glimmer-1.5-30B"] == "meta-models/Muse-Glimmer-1.5-30B-assistant"
    assert "Muse-Glimmer-1.5-30B" in p.BF16_ACTIVATION_FAMILIES


def test_muse_glimmer_s_kv_is_its_full_layers_and_its_window() -> None:
    # 6,864 bytes a token in INT8 and 13,312 in BF16 over its 13 full layers, plus its
    # 39 sliding layers' floor, about 85 MB a request (Splash's server guide).
    window = cat.kv_bytes("Muse-Glimmer-1.5-30B", 1)
    assert window - 6_864 == 39 * 528
    long = cat.kv_bytes("Muse-Glimmer-1.5-30B", 100_000)
    assert long == 6_864 * 100_000 + 39 * 528 * 4_128
    assert 84_000_000 < 39 * 528 * 4_128 < 86_000_000
    assert cat.kv_bytes("Muse-Glimmer-1.5-30B", 100_000, bf16=True) - 13_312 * 100_000 > 0


def test_a_dflash_gguf_is_no_variant_and_an_untyped_projector_is_found() -> None:
    assert cat.is_companion("dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf")
    assert not cat.is_companion("Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf")
    files: dict[str, int | None] = {
        "Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf": 15_686_273_440,
        "mmproj-Muse-Glimmer-1.5-30B-INT4.gguf": 1_664_293_760,
        "dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf": 1_883_980_192,
    }
    assert cat.projector(files, "Muse-Glimmer-1.5-30B") == "mmproj-Muse-Glimmer-1.5-30B-INT4.gguf"
    # Other families keep their typed names.
    assert cat.projector(files, "Qwen3.8-27B") is None


def test_finish_thinking_warns_for_muse_glimmer() -> None:
    raw = SettingsDocument().to_json_dict()
    serve = {"strict_thinking": "on"}
    raw["models"][MUSE] = {"serve": serve, "sampling_defaults": {}, "profiles": {}}
    result = validate_document(raw)
    assert result.ok
    warned = {(".".join(map(str, i.path[-2:])), i.code) for i in result.warnings}
    assert ("serve.strict_thinking", "ignored") in warned


# --- the new options ----------------------------------------------------------------


def test_defaults_pass_nothing(paths) -> None:
    spec = launch(paths)
    for flag in ("--decode-gap", "--queue-size", "--ple-file-cache", "--strict-thinking"):
        assert flag not in spec.argv, flag


@pytest.mark.parametrize(
    ("glob", "flag", "value"),
    [
        ({"decode_gap": 250}, "--decode-gap", "250"),
        ({"queue_size": 48}, "--queue-size", "48"),
        ({"ple_file_cache": "off"}, "--ple-file-cache", "off"),
        ({"ple_file_cache": "on"}, "--ple-file-cache", "on"),
        ({"strict_thinking": "auto"}, "--strict-thinking", "auto"),
        ({"max_concurrent_requests": 64}, "--max-concurrent-requests", "64"),
    ],
)
def test_a_setting_becomes_its_flag(paths, glob: dict[str, object], flag: str, value: str) -> None:
    spec = launch(paths, glob={"serve": glob})
    assert spec.argv[spec.argv.index(flag) + 1] == value


def test_the_limits_are_the_engine_s() -> None:
    with pytest.raises(ValueError, match="from 1 to 30000"):
        p.parse_decode_gap("0")
    with pytest.raises(ValueError, match="from 1 to 64"):
        p.parse_concurrent_requests("65")
    assert p.parse_queue_size("auto") is None
    # Auto admits twice the lanes, at least 32; a size below the lanes is raised.
    assert [p.queue_size(None, n) for n in (4, 16, 17, 64)] == [32, 32, 34, 128]
    assert p.queue_size(8, 16) == 16


# --- settings v6 --------------------------------------------------------------------


def test_v6_makes_the_switches_choices_and_the_queue_auto() -> None:
    data, _ = migrate(
        {
            "version": 5,
            "global": {
                "serve": {"ple_file_cache": False, "strict_thinking": True, "queue_size": 32},
                "engine": {"extra_flags": [{"flag": "--decode-gap", "value": "250"}]},
            },
            "models": {MUSE: {"serve": {"ple_file_cache": True, "strict_thinking": False}}},
        }
    )
    assert data["version"] == SETTINGS_VERSION == 6
    serve = data["global"]["serve"]
    assert (serve["ple_file_cache"], serve["strict_thinking"]) == ("auto", "on")
    assert "queue_size" not in serve and serve["decode_gap"] == 250
    assert data["global"]["engine"]["extra_flags"] == []
    model = data["models"][MUSE]["serve"]
    assert (model["ple_file_cache"], model["strict_thinking"]) == ("on", "off")


def test_v6_keeps_a_queue_size_that_was_chosen() -> None:
    data, _ = migrate({"version": 5, "global": {"serve": {"queue_size": 8}}})
    assert data["global"]["serve"]["queue_size"] == 8


F32_REFUSAL = (
    "GGUF tensors this build cannot load: output.weight (F32); projections, experts and "
    "heads load quantized or as BF16 or F16, not F32: take the repository's BF16 variant"
)


def test_whole_16_bit_ggufs_load_and_only_f32_is_refused_by_name() -> None:
    assert cat.unloadable_reason("BF16") is None and cat.unloadable_reason("F16") is None
    assert cat.unloadable_reason("F32") == cat.WHOLE_UNQUANTIZED
    assert "not F32" in cat.WHOLE_UNQUANTIZED


def test_the_engine_s_f32_refusal_gets_the_plain_line_and_another_variant() -> None:
    assert compat.explain_refusal(F32_REFUSAL) == (cat.WHOLE_UNQUANTIZED, F32_REFUSAL)
    error = classify_error(F32_REFUSAL)
    assert error is not None and error.kind == "incompatible"
    assert error.message == cat.WHOLE_UNQUANTIZED
    assert "smaller_variant" in {s.action for s in error.suggestions}
    # A refusal of another tensor type is still an incompatible model.
    other = classify_error("GGUF tensors this build cannot load: blk.0.attn_q.weight (Q1_9)")
    assert other is not None and other.kind == "incompatible"
