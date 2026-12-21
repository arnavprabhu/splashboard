"""Welcome-wizard presets."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from ..models import catalog as cat
from .model import PresetId, SettingsDocument

GIB = 1024**3


@dataclass(frozen=True)
class ModelPick:
    model: str
    note: str
    overrides: dict[str, Any] = field(default_factory=dict)  # per-model `serve` overrides


@dataclass(frozen=True)
class Recommendation:
    primary: ModelPick | None
    alternatives: tuple[ModelPick, ...]
    reason: str


@dataclass(frozen=True)
class Preset:
    id: PresetId
    label: str
    description: str
    settings: dict[str, Any]  # dotted global key -> value


PRESETS: dict[PresetId, Preset] = {
    "coding": Preset(
        "coding",
        "Coding agents",
        "Long context and a persistent SSD cache so agents reuse their prompts across restarts.",
        {
            "serve.max_context": "128K",
            "serve.max_cache_disk": "auto",
            "serve.persistent_cache": True,
            "serve.default_reasoning_effort": None,
            "routing.auto_load": True,
        },
    ),
    "chat": Preset(
        "chat",
        "Chat & general",
        "Automatic context, vision on, a session-only SSD cache.",
        {
            "serve.max_context": "auto",
            "serve.max_cache_disk": "auto",
            "serve.persistent_cache": False,
        },
    ),
    "speed": Preset(
        "speed",
        "Max speed",
        "The MoE model with INT8 KV and a session-only SSD cache.",
        {
            "serve.max_context": "auto",
            "serve.kv_format": "int8",
            "serve.decode_share": 0.5,
            "serve.max_cache_disk": "auto",
            "serve.persistent_cache": False,
        },
    ),
}

_MLX_27B = "mlx-community/Qwen3.8-27B-4bit"
_MLX_35B = "mlx-community/Qwen3.6-35B-A3B-4bit"
_GGUF_35B_Q4 = "unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M"
_GGUF_35B_Q2 = "unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q2_K_XL"
_GGUF_27B_IQ3 = "unsloth/Qwen3.8-27B-GGUF:UD-IQ3_XXS"
# Qwen4-35B-A3B (Splash 1.7.6), the model Splash's own app recommends from 24 GB Macs
# up (install/suggested-models.tsv, whose note this borrows); UD-Q4_K_M is a 37 GB
# download with its PLE table, vision projector and draft, and on 24 GB its experts
# and PLE table stream from the SSD.
_MLX_QWEN4 = "mlx-community/Qwen4-35B-A3B-4bit"
_GGUF_QWEN4_Q4 = "unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M"
_QWEN4_NOTE = "Newest, 1M-token context"
# Splash 1.9.0 suggests Ternary-Bonsai-2.5 in place of 2 (install/suggested-models.tsv).
_BONSAI = "prism-ml/Ternary-Bonsai-2.5-27B-GGUF:PQ2_0"
# Muse-Glimmer-1.5-30B (Splash 1.9.0), dense with images and video: its publisher's
# INT4 GGUF, which Splash suggests from 36 GB (a 23 GB download).
_GGUF_MUSE = "meta-models/Muse-Glimmer-1.5-30B-GGUF:INT4-Q4_K"
_MUSE_NOTE = "Dense, with images, video clips and a 1M-token context"
# Splash 1.9.0's suggestions for 16 GB Macs: 2-bit GGUFs, Qwen4 keeping its 1M-token
# window by streaming from the SSD.
_GGUF_QWEN4_Q2 = "unsloth/Qwen4-35B-A3B-GGUF:UD-Q2_K_XL"
_GGUF_INKLING_Q2 = "unsloth/Inkling-2-Mini-GGUF:UD-Q2_K_XL"
# Flint (Splash 1.4.1), offered beside the recommendations rather than in their place:
# faster than the 35B-A3B, between it and the 27B in intelligence, and more dependent
# on the task than either. Text only. UD-Q4_K_XL is 25 GB (Hub, 2026-10-26).
_FLINT = "unsloth/flint-GGUF:UD-Q4_K_XL"
_FLINT_NOTE = (
    "Also worth trying: Flint, faster than the 35B-A3B and between it and the 27B in "
    "intelligence, though how well it does depends a lot on your use. Text only"
)
FLINT_PICK = ModelPick(_FLINT, _FLINT_NOTE)


def recommend(preset: PresetId, memory_bytes: int) -> Recommendation:
    gb = memory_bytes / GIB
    if gb < 16:
        return Recommendation(None, (), "Splash's supported models need at least 16 GB.")
    if gb < 24:
        # Splash 1.9.0's 16 GB rows, alike for every preset.
        return Recommendation(
            ModelPick(_GGUF_QWEN4_Q2, _QWEN4_NOTE + ", streams from the SSD"),
            (
                ModelPick(_GGUF_35B_Q2, "Fast all-rounder"),
                ModelPick(_GGUF_INKLING_Q2, "Agentic all-rounder"),
            ),
            "16–23 GB",
        )
    if preset == "coding":
        if gb >= 48:
            return Recommendation(
                ModelPick(_MLX_27B, "Best quality"),
                (
                    ModelPick(_MLX_35B, "Faster alternative"),
                    ModelPick(_MLX_QWEN4, _QWEN4_NOTE),
                    FLINT_PICK,
                ),
                "≥ 48 GB",
            )
        if gb >= 36:
            return Recommendation(
                ModelPick(_GGUF_35B_Q4, "Fits with room for context"),
                (ModelPick(_GGUF_QWEN4_Q4, _QWEN4_NOTE), FLINT_PICK),
                "36–47 GB",
            )
        return Recommendation(
            ModelPick(
                _GGUF_27B_IQ3,
                "Language-only reaches about 80K context on 24 GB",
                {"language_only": True},
            ),
            (ModelPick(_GGUF_35B_Q2, "MoE, 256K context"),),
            "24–35 GB",
        )
    if preset == "chat":
        if gb >= 48:
            return Recommendation(
                ModelPick(_MLX_QWEN4, _QWEN4_NOTE),
                (
                    ModelPick(_MLX_35B, "Faster, with vision"),
                    ModelPick(_GGUF_MUSE, _MUSE_NOTE),
                    FLINT_PICK,
                ),
                "≥ 48 GB",
            )
        if gb >= 36:
            return Recommendation(
                ModelPick(_GGUF_QWEN4_Q4, _QWEN4_NOTE + ", fits with room for context"),
                (
                    ModelPick(_MLX_35B, "Faster, with vision"),
                    ModelPick(_GGUF_MUSE, _MUSE_NOTE),
                    FLINT_PICK,
                ),
                "36–47 GB",
            )
        return Recommendation(
            ModelPick(_GGUF_QWEN4_Q4, _QWEN4_NOTE + ", streams its experts and PLE table"),
            (ModelPick(_BONSAI, "Agentic, smallest download"),),
            "24–35 GB",
        )
    if gb >= 48:
        return Recommendation(
            ModelPick(_MLX_QWEN4, _QWEN4_NOTE),
            (ModelPick(_MLX_35B, "About 210 tok/s on an M5 Pro"), FLINT_PICK),
            "≥ 48 GB",
        )
    if gb >= 36:
        return Recommendation(
            ModelPick(_MLX_35B, "About 210 tok/s on an M5 Pro"),
            (ModelPick(_GGUF_QWEN4_Q4, _QWEN4_NOTE), FLINT_PICK),
            "36–47 GB",
        )
    return Recommendation(
        ModelPick(_GGUF_35B_Q2, "MoE at 2-bit"),
        (ModelPick(_GGUF_QWEN4_Q4, _QWEN4_NOTE + ", streams its experts and PLE table"),),
        "24–35 GB",
    )


# The context ladder for "128K (or the largest that fits)", in tokens.
CODING_CONTEXTS: tuple[tuple[str, int], ...] = (
    ("128K", 128 * 1024),
    ("64K", 64 * 1024),
    ("32K", 32 * 1024),
    ("16K", 16 * 1024),
    ("8K", 8 * 1024),
)

# Each coding pick's family (its KV geometry, `catalog.KV_GEOMETRY`) and target weights.
# MLX: Splash's own download size less the draft (splash/DEVELOPMENT.md "Model storage",
# up to about 21 GB and 24 GB). UD-Q4_K_M: the Hub's file size. The two smaller GGUF variants are
# estimates from their bits per weight.
_CODING_TARGETS: dict[str, tuple[str, int]] = {
    _MLX_27B: ("Qwen3.8-27B", int(20 * GIB)),
    _MLX_35B: ("Qwen3.6-35B-A3B", int(23 * GIB)),
    _GGUF_35B_Q4: ("Qwen3.6-35B-A3B", int(16.5 * GIB)),
    _GGUF_27B_IQ3: ("Qwen3.8-27B", 11 * GIB),
    _GGUF_35B_Q2: ("Qwen3.6-35B-A3B", 12 * GIB),
    _FLINT: ("Flint", int(23.3 * GIB)),
}


def coding_context(memory_bytes: int, pick: ModelPick) -> str:
    """The largest context step whose memory estimate (with the KV cache that
    context takes at the default INT8 format) is not "Won't fit" for `pick` on this Mac.
    None of them fitting gives the smallest step; a pick with no geometry keeps 128K."""
    spec = _CODING_TARGETS.get(pick.model)
    if spec is None:
        return CODING_CONTEXTS[0][0]
    family, target = spec
    vision = not pick.overrides.get("language_only", False)
    for label, tokens in CODING_CONTEXTS:
        need = cat.memory_need(target, vision=vision, kv=cat.kv_bytes(family, tokens))
        if cat.fit_for(need, memory_bytes) != "wont_fit":
            return label
    return CODING_CONTEXTS[-1][0]


def preset_settings(preset_id: PresetId, memory_bytes: int | None = None) -> dict[str, Any]:
    """The dotted global settings a preset applies. The coding preset's context is the
    largest step that fits this Mac (`coding_context`) when the memory is known."""
    settings = dict(PRESETS[preset_id].settings)
    if preset_id == "coding" and memory_bytes is not None:
        primary = recommend("coding", memory_bytes).primary
        # A 16 GB Mac's pick streams from the SSD, which no estimate here covers: its
        # context stays auto, for Splash to size.
        if primary is not None and primary.model in _CODING_TARGETS:
            settings["serve.max_context"] = coding_context(memory_bytes, primary)
        elif primary is not None:
            settings["serve.max_context"] = "auto"
    return settings


def apply_preset(
    doc: SettingsDocument,
    preset_id: PresetId,
    model: str | None = None,
    memory_bytes: int | None = None,
) -> dict[str, Any]:
    """The raw settings document with the preset's global values (and, when `model` is
    the recommended pick, its per-model overrides) applied. Validate before saving."""
    data = doc.to_json_dict()
    glob = data["global"]
    for key, value in preset_settings(preset_id, memory_bytes).items():
        section, name = key.split(".", 1)
        glob.setdefault(section, {})[name] = copy.deepcopy(value)
    glob["wizard"]["preset"] = preset_id
    if model is not None and memory_bytes is not None:
        rec = recommend(preset_id, memory_bytes)
        picks = ([rec.primary] if rec.primary else []) + list(rec.alternatives)
        for pick in picks:
            if pick.model == model and pick.overrides:
                entry = data["models"].setdefault(
                    model, {"serve": {}, "sampling_defaults": {}, "profiles": {}}
                )
                entry["serve"].update(pick.overrides)
    return data
