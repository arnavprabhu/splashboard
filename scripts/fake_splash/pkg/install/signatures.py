"""The architecture each family's configs state, for the fake's stand-in for the
engine's `model-check` (splash/runtime/main.mm checkModel, ModelDescriptor.mm).

Splash 1.3.0 moved the architecture match from Python (1.2.x `families.family_for`)
into the engine binary, and `install/families.py` now names only each family and
its draft repository. The fake has no engine binary, so the fields it builds
synthetic configs from, and checks them against, live here.
"""

from __future__ import annotations

from . import families, models

# The text_config fields that identify each family's target, as an MLX config
# states them (the 1.2.0 families.py signatures; Qwen3.8-Flash-Next's from
# runtime/model/Qwen4Exp.hpp, its config derived from a GGUF header;
# Qwen3.5-122B-A10B's from Qwen3_6Moe.hpp kQwen3_5_122BLayout and Flint's from
# Flint.hpp, 1.4.1). Flint's config is flat: these keys sit at its top level.
TEXT: dict[str, tuple[tuple[str, object], ...]] = {
    "Qwen3.8-27B": (
        ("model_type", "qwen3_5_text"),
        ("max_position_embeddings", 262144),
        ("hidden_size", 5120),
        ("num_hidden_layers", 64),
        ("vocab_size", 248320),
        ("num_attention_heads", 24),
        ("num_key_value_heads", 4),
        ("head_dim", 256),
    ),
    "Qwen3.6-35B-A3B": (
        ("model_type", "qwen3_5_moe_text"),
        ("max_position_embeddings", 262144),
        ("hidden_size", 2048),
        ("num_hidden_layers", 40),
        ("vocab_size", 248320),
        ("num_attention_heads", 16),
        ("num_key_value_heads", 2),
        ("head_dim", 256),
        ("num_experts", 256),
        ("num_experts_per_tok", 8),
    ),
    "Qwen3.5-122B-A10B": (
        ("model_type", "qwen3_5_moe_text"),
        ("max_position_embeddings", 262144),
        ("hidden_size", 3072),
        ("num_hidden_layers", 48),
        ("vocab_size", 248320),
        ("num_attention_heads", 32),
        ("num_key_value_heads", 2),
        ("head_dim", 256),
        ("num_experts", 256),
        ("num_experts_per_tok", 8),
    ),
    "Qwen3.8-Flash-Next": (
        ("model_type", "qwen4_exp_text"),
        ("max_position_embeddings", 262144),
        ("hidden_size", 2560),
        ("num_hidden_layers", 48),
        ("vocab_size", 248320),
        ("num_attention_heads", 24),
        ("num_key_value_heads", 2),
        ("head_dim", 256),
        ("num_experts", 512),
        ("num_experts_per_tok", 10),
    ),
    # Qwen4-35B-A3B (1.7.6): the Qwen4 architecture at the 35B-A3B's sizes, its
    # native window the runtime's (Qwen4Exp.hpp kQwen4_35BLayout).
    "Qwen4-35B-A3B": (
        ("model_type", "qwen4_moe_text"),
        ("max_position_embeddings", 1048576),
        ("hidden_size", 2048),
        ("num_hidden_layers", 40),
        ("vocab_size", 248320),
        ("num_attention_heads", 16),
        ("num_key_value_heads", 2),
        ("head_dim", 256),
        ("num_experts", 256),
        ("num_experts_per_tok", 8),
    ),
    "Flint": (
        ("model_type", "flint"),
        ("max_position_embeddings", 262144),
        ("hidden_size", 2048),
        ("num_hidden_layers", 49),
        ("vocab_size", 150144),
        ("num_attention_heads", 32),
        ("num_key_value_heads", 4),
        ("head_dim", 128),
        ("num_experts", 256),
        ("num_experts_per_tok", 6),
    ),
    # inkling2_loop_text (Inkling2Loop.hpp, 1.7.2): 24 weight layers, 12 of them
    # applied three times (48), 24 Q heads of 8 KV heads at 128, 128 experts of 8 a
    # token, and a window of 1,048,576 tokens.
    "Inkling-2-Mini": (
        ("model_type", "inkling2_loop_text"),
        ("max_position_embeddings", 1048576),
        ("hidden_size", 2304),
        ("num_hidden_layers", 24),
        ("vocab_size", 201024),
        ("num_attention_heads", 24),
        ("num_key_value_heads", 8),
        ("head_dim", 128),
        ("num_experts", 128),
        ("num_experts_per_tok", 8),
    ),
}
# The families whose config is flat, the text model's keys at its top level
# (Flint.hpp `flatConfig`).
FLAT = frozenset({"Flint"})

# The fields every DFlash2 draft states alike.
_DFLASH2 = (
    ("architectures", ["DFlash2DraftModel"]),
    ("sliding_window", 2048),
    ("is_causal", False),
    ("attention_bias", False),
    ("tie_word_embeddings", False),
    ("rms_norm_eps", 1e-6),
    ("hidden_act", "silu"),
)

DRAFT: dict[str, tuple[tuple[str, object], ...]] = {
    "Qwen3.8-27B": (
        *_DFLASH2,
        ("num_hidden_layers", 5),
        ("hidden_size", 5120),
        ("vocab_size", 248320),
        ("intermediate_size", 17408),
    ),
    "Qwen3.6-35B-A3B": (
        *_DFLASH2,
        ("num_hidden_layers", 6),
        ("hidden_size", 2048),
        ("vocab_size", 248320),
        ("intermediate_size", 6144),
    ),
    # incoai/Qwen3.8-Flash-Next-DFlash2's config.json (Hub, 2026-10-20).
    "Qwen3.8-Flash-Next": (
        *_DFLASH2,
        ("num_hidden_layers", 5),
        ("hidden_size", 2560),
        ("vocab_size", 248320),
        ("intermediate_size", 7680),
    ),
    # RadixArk/Qwen4-35B-A3B-Dflash2: 16 query heads over 2 KV heads of 128, causal
    # within its block (Splash 1.7.6 notes); the fake states its target's widths.
    "Qwen4-35B-A3B": (
        *_DFLASH2,
        ("num_hidden_layers", 6),
        ("hidden_size", 2048),
        ("vocab_size", 248320),
        ("intermediate_size", 6144),
    ),
    # incoai/Ornith-1.5-122B-DFlash2's and incoai/Flint-DFlash2's config.json
    # (Hub, 2026-10-26).
    "Qwen3.5-122B-A10B": (
        *_DFLASH2,
        ("num_hidden_layers", 6),
        ("hidden_size", 3072),
        ("vocab_size", 248320),
        ("intermediate_size", 9216),
    ),
    "Flint": (
        *_DFLASH2,
        ("num_hidden_layers", 5),
        ("hidden_size", 2048),
        ("vocab_size", 150144),
        ("intermediate_size", 6144),
    ),
    # incoai/Inkling-2-Mini-DFlash2, whose hidden size is its target's.
    "Inkling-2-Mini": (
        *_DFLASH2,
        ("num_hidden_layers", 5),
        ("hidden_size", 2304),
        ("vocab_size", 201024),
        ("intermediate_size", 6144),
    ),
}


def text_config(family: families.ModelFamily) -> dict:
    return dict(TEXT[family.name])


def draft_config(family: families.ModelFamily) -> dict:
    return dict(DRAFT[family.name])


def check(config: object) -> families.ModelFamily:
    """The family config describes, or the engine's refusal
    (ModelDescriptor.mm unsupportedModel: "no supported model has this architecture
    (...); supported: " and every family)."""
    supported = ", ".join(f.name for f in families.FAMILIES)
    text = config.get("text_config") if isinstance(config, dict) else None
    if isinstance(config, dict) and config.get("model_type") in {TEXT[name][0][1] for name in FLAT}:
        # A flat config's text model is the config itself (Flint.hpp flatConfig).
        text = config
    if not isinstance(text, dict):
        raise models.ModelError(
            f"no supported model has this architecture (its config has no text_config); supported: {supported}"
        )
    for family in families.FAMILIES:
        if all(text.get(key) == value for key, value in TEXT[family.name]):
            return family
    keys = sorted({key for fields in TEXT.values() for key, _ in fields})
    found = ", ".join(f"{key}={text.get(key)}" for key in keys if key in text)
    raise models.ModelError(f"no supported model has this architecture ({found}); supported: {supported}")
