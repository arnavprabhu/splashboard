"""Splash 1.7.6 in the manager: the Qwen4-35B-A3B family, its draft (incoai's from 1.8.0), its KV
and streaming geometry, the catalog rows, and the family list the engine mirrors.
"""

from __future__ import annotations

import re
from pathlib import Path

from splash_gui import schemas
from splash_gui.models import catalog as cat
from splash_gui.settings import presets

GIB = 1024**3
ROOT = Path(__file__).resolve().parents[2]
QWEN4 = "unsloth/Qwen4-35B-A3B-GGUF"
MLX_QWEN4 = "mlx-community/Qwen4-35B-A3B-4bit"
QWEN4_Q4 = f"{QWEN4}:UD-Q4_K_M"


def test_the_family_is_known_and_guessed_before_the_35b() -> None:
    """Qwen4-35B-A3B has Qwen3.6-35B-A3B's sizes; a name guess must not fold them."""
    assert "Qwen4-35B-A3B" in schemas.FAMILIES
    assert cat.family_guess(QWEN4) == "Qwen4-35B-A3B"
    assert cat.family_guess(MLX_QWEN4) == "Qwen4-35B-A3B"
    assert cat.family_guess("unsloth/Qwen3.6-35B-A3B-GGUF") == "Qwen3.6-35B-A3B"


def test_its_draft_and_kv_are_the_engines() -> None:
    assert cat.DRAFT_REPOS["Qwen4-35B-A3B"] == "incoai/Qwen4-35B-A3B-DFlash2"
    assert cat.FAMILY_DRAFT_BYTES["Qwen4-35B-A3B"] == 790_326_328
    assert cat.KV_GEOMETRY["Qwen4-35B-A3B"] == (10, 2, 256)
    assert cat.KV_INDEX_BYTES_PER_LAYER_TOKEN["Qwen4-35B-A3B"] == 64
    # 1M tokens: 10 full-attention layers of 2 KV heads of 256 (INT8 plus a scale a
    # token and head), plus the QSA indexer's 64 bytes a token a layer.
    layer_token = 2 * 2 * (256 + 4) + 64
    assert cat.kv_bytes("Qwen4-35B-A3B", 1_048_576) == 10 * layer_token * 1_048_576


def test_it_streams_its_experts_and_ple_table_on_a_24gb_mac() -> None:
    """UD-Q4_K_M is 33,555 MiB with a 10,986 MiB PLE table (Splash 1.7.6 validate.md)."""
    target = 33_555 * 1024**2
    assert cat.fit_of(target, 24 * GIB, vision=True, family="Qwen4-35B-A3B") == "streams"
    assert cat.fit_of(target, 48 * GIB, vision=True, family="Qwen4-35B-A3B") == "fits"
    streamed = cat.streamed_need("Qwen4-35B-A3B", target, vision=True)
    assert streamed is not None and streamed < 12 * GIB


def test_the_catalog_lists_it_first() -> None:
    """Splash 1.7.6's app puts it first in its models list."""
    assert [row[:2] for row in cat.SEED[:2]] == [
        ("Qwen4-35B-A3B", QWEN4),
        ("Qwen4-35B-A3B", MLX_QWEN4),
    ]
    assert cat.FAMILY_LABELS["Qwen4-35B-A3B"] == "Qwen4-35B-A3B MoE"


def test_the_preset_picks_ud_q4_k_m_on_a_24gb_mac() -> None:
    """Without the preset's pick the variant table takes the smallest that streams."""
    sizes = {
        "UD-IQ1_S": 21_272_334_624,
        "UD-Q4_K_M": 35_184_587_040,
        "UD-Q5_K_M": 42_378_567_072,
    }
    variants = [cat.Variant(name, size, []) for name, size in sizes.items()]
    assert (
        cat.default_variant(
            QWEN4, variants, 24 * GIB, vision=True, preset_model=QWEN4_Q4, family="Qwen4-35B-A3B"
        )
        == "UD-Q4_K_M"
    )


def test_the_wizard_recommends_it_from_24gb_up() -> None:
    assert presets.recommend("chat", 24 * GIB).primary.model == QWEN4_Q4  # type: ignore[union-attr]
    assert presets.recommend("chat", 48 * GIB).primary.model == MLX_QWEN4  # type: ignore[union-attr]


def test_our_family_list_is_the_engine_mirror() -> None:
    """`scripts/fake_splash` mirrors `install/families.py`; a release's new family must
    reach `schemas.FAMILIES`, or the catalog cannot name it."""
    text = (ROOT / "scripts/fake_splash/pkg/install/families.py").read_text()
    mirrored = set(re.findall(r'ModelFamily\(\s*"([^"]+)"', text))
    assert mirrored == set(schemas.FAMILIES)
