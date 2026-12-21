"""Settings defaults and validation."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from splash_gui.events.alerts import NOTIFICATION_SETTING
from splash_gui.settings.metadata import FIELDS, FIELDS_BY_KEY, SECTION_IDS
from splash_gui.settings.model import CLAUDE_DESKTOP_SLOTS, SettingsDocument
from splash_gui.settings.validation import ValidationContext, validate_document

MLX = "mlx-community/Qwen3.8-27B-4bit"
LEGACY = "incoai/Qwen3.8-27B-Splash"


def doc_with(path: str, value: Any, model: str | None = None) -> dict[str, Any]:
    data = SettingsDocument().to_json_dict()
    if model is None:
        node = data["global"]
    else:
        node = data["models"].setdefault(
            model, {"serve": {}, "sampling_defaults": {}, "profiles": {}}
        )
    parts = path.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value
    return data


def errors(raw: Any, context: ValidationContext | None = None) -> list[tuple[str, str]]:
    result = validate_document(raw, context)
    return [(i.key, i.message) for i in result.errors]


def test_defaults_match_spec() -> None:
    g = SettingsDocument().global_
    assert g.server.host == "127.0.0.1" and g.server.port == 8000
    assert g.server.allowed_hosts == [] and g.server.allowed_origins == []
    assert g.security.api_key_required is False and g.security.admin_requires_key is True
    assert g.engine.path is None and g.engine.internal_port == "auto"
    assert g.engine.extra_flags == []
    # The defaults are Splash's own.
    s = g.serve
    assert (s.max_memory, s.max_context, s.kv_format) == ("auto", "auto", "int8")
    assert (s.max_cache_disk, s.persistent_cache) == ("auto", False)
    assert (s.decode_share, s.max_request_size, s.max_image_pixels) == (0.5, "128M", 4194304)
    assert s.gpu_share == 100
    assert (s.request_timeout, s.queue_size, s.default_reasoning_effort) == (None, None, None)
    assert (s.decode_gap, s.ple_file_cache, s.strict_thinking) == (500, "auto", "off")
    assert (s.state_format, s.max_cache_disk_writes) == ("fp32", "0")
    assert (s.thinking_token_budget, s.thinking_end_text) == (None, None)
    assert (s.expert_memory, s.ple_memory, s.sparse_kv_memory) == ("auto", "auto", "auto")
    assert s.verify_rows == "auto"
    assert g.hf.offline is False and g.hf.endpoint is None
    r = g.routing
    assert (r.auto_load, r.switch_when_busy, r.default_model) == (True, "reject", None)
    assert (r.unknown_model_fallback, r.load_timeout) == (False, 120)
    lc = g.lifecycle
    assert (lc.launch_at_login, lc.stop_on_quit, lc.auto_restart) == (True, True, True)
    assert (lc.idle_unload, lc.idle_unload_minutes) == (False, 30)
    assert not any(g.menubar.model_dump().values())
    assert all(g.notifications.model_dump().values())
    assert g.advanced.crash_trace is False and g.ui.theme == "light"
    assert g.integrations.claude_desktop.port == 18435
    assert list(g.integrations.claude_desktop.slots) == list(CLAUDE_DESKTOP_SLOTS)
    assert g.downloads.parallel == 1


def test_spec_example_document_is_valid() -> None:
    """An example settings file (with an old `serve.offline`) loads after normalization."""
    from splash_gui.settings.store import normalize

    example = {
        "version": 1,
        "global": {
            "server": {
                "host": "127.0.0.1",
                "port": 8000,
                "allowed_hosts": [],
                "allowed_origins": [],
            },
            "security": {"api_key_required": False, "admin_requires_key": False},
            "engine": {"path": None, "internal_port": "auto", "extra_flags": []},
            "serve": {
                "max_memory": "auto",
                "max_context": "auto",
                "kv_format": "int8",
                "max_cache_disk": "32G",
                "persistent_cache": True,
                "decode_share": 0.5,
                "max_request_size": "128M",
                "max_image_pixels": 4194304,
                "request_timeout": None,
                "queue_size": 32,
                "offline": False,
                "default_reasoning_effort": None,
            },
            "storage": {"models_dir": "~/.splash/models", "cache_dir": "~/.splash/cache"},
            "hf": {"endpoint": None},
            "routing": {
                "auto_load": True,
                "switch_when_busy": "reject",
                "default_model": None,
                "unknown_model_fallback": False,
                "load_timeout": 120,
            },
            "lifecycle": {
                "launch_at_login": True,
                "stop_on_quit": True,
                "auto_restart": True,
                "idle_unload": False,
                "idle_unload_minutes": 30,
            },
            "menubar": {
                "show_tokps": False,
                "show_memory": False,
                "show_gpu": False,
                "show_switcher": False,
            },
            "notifications": {
                "download_done": True,
                "engine_failed": True,
                "memory_critical": True,
                "update_available": True,
                "disk_cache_errors": True,
            },
            "advanced": {"crash_trace": False},
            "ui": {"theme": "light"},
            "wizard": {"completed": True, "preset": "coding"},
        },
        "models": {
            MLX: {
                "serve": {
                    "max_context": "128K",
                    "served_model_names": ["qwen27"],
                    "announce_served_name": False,
                },
                "sampling_defaults": {"temperature": 0.6, "top_p": 0.95},
                "profiles": {
                    "no-think": {"reasoning_effort": "none"},
                    "deterministic": {"temperature": 0, "seed": 0},
                },
            }
        },
    }
    result = validate_document(normalize(copy.deepcopy(example)))
    assert result.ok, result.errors
    assert result.document is not None
    assert result.document.global_.hf.offline is False


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("serve.max_context", "1025K", "must be 'auto' or a token count up to 1048576"),
        ("serve.max_context", "0", "must be 'auto' or a token count up to 1048576"),
        ("serve.max_memory", "lots", "must be 'auto' or a positive byte count such as 32G"),
        ("serve.expert_memory", "0", "use auto, off, or a size such as 16G"),
        ("serve.ple_memory", "lots", "use auto, off, or a size such as 2G"),
        ("serve.sparse_kv_memory", "off", "use auto, or a size such as 1200M"),
        ("serve.verify_rows", "some", "Input should be 'auto' or 'all'"),
        ("serve.max_cache_disk", "lots", "use auto, 0 to disable, or a size such as 16G"),
        ("serve.max_request_size", "0", "must be a positive byte count such as 128M"),
        ("serve.decode_share", -0.5, "must be a nonnegative number such as 0.5"),
        ("serve.gpu_share", 49, "must be a whole percent from 50 to 100"),
        ("serve.gpu_share", 101, "must be a whole percent from 50 to 100"),
        ("serve.queue_size", 0, "must be 'auto' or a positive number of requests such as 32"),
        ("serve.idle_release", "0", "must be off or a positive duration such as 30m, 2h or 600"),
        ("serve.disable_ane", "maybe", "valid boolean"),
        ("serve.request_timeout", 0, "must be a positive duration such as 30m, 2h or 3600"),
        ("serve.max_image_pixels", 4194305, "must be between 65536 and 4194304 pixels"),
        ("server.allowed_origins", ["tauri://*"], "tauri://* is not an origin"),
        ("server.port", 70000, "port must be between 1 and 65535"),
        ("lifecycle.idle_unload_minutes", 4, "Input should be greater than or equal to 5"),
        ("lifecycle.idle_unload_minutes", 241, "Input should be less than or equal to 240"),
        ("downloads.parallel", 4, "Input should be less than or equal to 3"),
        ("routing.default_model", "qwen", "full Hugging Face repository ID"),
        ("hf.endpoint", "ftp://mirror", "must be an http(s) URL"),
        ("engine.extra_flags", [{"flag": "-x"}], "must be a long option"),
        ("wizard.step", 6, "Input should be 1, 2, 3, 4 or 5"),
        ("wizard.pending_port", 0, "Input should be greater than or equal to 1"),
        ("wizard.pending_port", 70000, "Input should be less than or equal to 65535"),
        ("wizard.use_case", "fast", "Input should be 'coding', 'chat' or 'speed'"),
        ("wizard.model", "qwen", "full Hugging Face repository ID"),
    ],
)
def test_field_errors(path: str, value: Any, message: str) -> None:
    found = errors(doc_with(path, value))
    assert any(message in m for _, m in found), found


def test_gpu_share_and_lora_are_checked_per_model_too() -> None:
    """A per-model override goes through the same parser as the global value:
    gpu_share outside 50 to 100 is refused under models[...].serve as it is
    under global.serve."""
    share = errors(doc_with("serve.gpu_share", 49, model=MLX))
    assert any("must be a whole percent from 50 to 100" in m for _, m in share), share
    ok = errors(doc_with("serve.gpu_share", 75, model=MLX))
    assert ok == []


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("serve.max_context", "100K"),
        ("serve.max_context", 131072),
        ("serve.max_memory", "28G"),
        ("serve.max_cache_disk", "5G"),
        ("serve.max_cache_disk", "auto"),
        ("serve.max_cache_disk", "0"),
        ("serve.decode_share", 0),
        ("serve.gpu_share", 50),
        ("serve.gpu_share", 100),
        ("serve.request_timeout", 3600),
        ("serve.kv_format", "bf16"),
        ("serve.state_format", "bf16"),
        ("serve.max_cache_disk_writes", "200G"),
        ("serve.max_cache_disk_writes", 0),
        ("serve.thinking_token_budget", 0),
        ("serve.thinking_token_budget", 12000),
        ("serve.thinking_end_text", "\n\nAnswer now.\n</think>"),
        ("serve.thinking_end_text", ""),
        ("serve.max_context", "1M"),
        ("serve.max_context", "1010000"),
        ("serve.max_memory", "27.5G"),
        ("serve.expert_memory", "16G"),
        ("serve.expert_memory", "off"),
        ("serve.ple_memory", "OFF"),
        ("serve.ple_memory", "2.5G"),
        ("serve.sparse_kv_memory", "1200M"),
        ("serve.verify_rows", "all"),
        ("server.allowed_origins", ["*", "tauri://localhost"]),
        ("server.allowed_hosts", ["mymac.local"]),
        ("server.host", "0.0.0.0"),  # noqa: S104 (valid once a key exists, see below)
        ("wizard.step", 3),
        ("wizard.pending_port", 18435),
        ("wizard.use_case", "chat"),
        ("wizard.model", MLX),
    ],
)
def test_field_accepts(path: str, value: Any) -> None:
    raw = doc_with(path, value)
    if path == "server.host":
        raw["global"]["security"]["api_key_required"] = True
        raw["global"]["security"]["admin_requires_key"] = True
    assert errors(raw) == []


def test_numbers_are_stored_as_text_for_sizes() -> None:
    result = validate_document(doc_with("serve.max_context", 131072))
    assert result.document is not None
    assert result.document.global_.serve.max_context == "131072"


def test_persistent_cache_requires_disk_tier() -> None:
    raw = doc_with("serve.persistent_cache", True)
    # Auto, the default, is an SSD cache.
    assert errors(raw) == []
    raw["global"]["serve"]["max_cache_disk"] = "0"
    assert (
        "serve.persistent_cache",
        "--persistent-cache needs the SSD cache --max-cache-disk 0 turns off",
    ) in errors(raw)
    raw["global"]["serve"]["max_cache_disk"] = "32G"
    assert errors(raw) == []


def test_write_budget_requires_disk_tier() -> None:
    raw = doc_with("serve.max_cache_disk_writes", "200G")
    assert errors(raw) == []
    raw["global"]["serve"]["max_cache_disk"] = "0"
    assert (
        "serve.max_cache_disk_writes",
        "--max-cache-disk-writes needs the SSD cache --max-cache-disk 0 turns off",
    ) in errors(raw)
    raw["global"]["serve"]["max_cache_disk_writes"] = "0"
    assert errors(raw) == []


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("serve.state_format", "fp16", "Input should be 'fp32' or 'bf16'"),
        ("serve.max_cache_disk_writes", "auto", "use 0 for no limit, or a size such as 200G"),
        ("serve.thinking_token_budget", -1, "must be a nonnegative integer"),
        ("serve.thinking_token_budget", True, "must be a nonnegative integer"),
        ("serve.thinking_token_budget", "100", "must be a nonnegative integer"),
        (
            "serve.thinking_end_text",
            "Answer now.",
            "--thinking-end-text must end with </think> and hold no other special token",
        ),
    ],
)
def test_new_serve_fields_refuse(path: str, value: Any, message: str) -> None:
    assert any(message in m for _, m in errors(doc_with(path, value))), errors(
        doc_with(path, value)
    )


def test_thinking_budget_null_in_a_model_means_no_cap() -> None:
    """Like default_reasoning_effort, an explicit null is an override (Splash's
    default, no cap), not "inherit"."""
    from splash_gui.settings.effective import effective_serve

    raw = doc_with("serve.thinking_token_budget", 8000)
    raw["models"][MLX] = {
        "serve": {"thinking_token_budget": None, "thinking_end_text": None},
        "sampling_defaults": {},
        "profiles": {},
    }
    result = validate_document(raw)
    assert result.ok and result.document is not None
    assert effective_serve(result.document, MLX).thinking_token_budget is None
    assert (
        effective_serve(result.document, "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M").thinking_token_budget
        == 8000
    )


def test_bf16_states_warn() -> None:
    result = validate_document(doc_with("serve.state_format", "bf16"))
    assert result.ok
    assert [w.code for w in result.warnings if w.key == "serve.state_format"] == ["tradeoff"]
    model = validate_document(doc_with("serve.state_format", "bf16", model=MLX))
    assert any(w.model == MLX and w.key == "serve.state_format" for w in model.warnings)


def test_a_context_past_the_native_window_warns_of_yarn() -> None:
    """Past 256K Splash turns on YaRN, which changes every answer; the setting saves
    with a warning, globally and on a model."""
    for value in ("256K", "262144", "auto"):
        assert not validate_document(doc_with("serve.max_context", value)).warnings
    result = validate_document(doc_with("serve.max_context", "1M"))
    assert result.ok
    (warning,) = result.warnings
    assert (warning.key, warning.code) == ("serve.max_context", "yarn")
    assert "YaRN" in warning.message and "Qwen3.8-Flash-Next" in warning.message
    model = validate_document(doc_with("serve.max_context", "512K", model=MLX))
    assert [(w.model, w.key, w.code) for w in model.warnings] == [
        (MLX, "serve.max_context", "yarn")
    ]


def test_sparse_kv_memory_without_the_ssd_cache_warns() -> None:
    """Splash ignores --sparse-kv-memory with the SSD cache off: no KV spills."""
    raw = doc_with("serve.sparse_kv_memory", "1200M")
    assert validate_document(raw).warnings == []
    raw["global"]["serve"]["max_cache_disk"] = "0"
    result = validate_document(raw)
    assert result.ok
    assert [(w.key, w.code) for w in result.warnings] == [("serve.sparse_kv_memory", "ignored")]
    per_model = doc_with("serve.sparse_kv_memory", "2G", model=MLX)
    per_model["global"]["serve"]["max_cache_disk"] = "0"
    assert [(w.model, w.code) for w in validate_document(per_model).warnings] == [(MLX, "ignored")]


def test_the_new_engine_options_cannot_be_extra_flags() -> None:
    for flag in ("--expert-memory", "--ple-memory", "--sparse-kv-memory", "--verify-rows"):
        assert errors(doc_with("engine.extra_flags", [{"flag": flag, "value": "auto"}])) == [
            ("engine.extra_flags.0.flag", f"{flag} is set through its own setting")
        ]
    assert errors(doc_with("engine.extra_flags", [{"flag": "--verify", "value": "all"}])) == [
        (
            "engine.extra_flags.0.flag",
            "--verify abbreviates --verify-rows: Splash takes full option names only, "
            "and --verify-rows is set through its own setting",
        )
    ]


def test_new_engine_options_are_global_and_per_model() -> None:
    from splash_gui.settings.effective import effective_serve

    raw = doc_with("serve.expert_memory", "16G")
    raw["global"]["serve"]["verify_rows"] = "all"
    raw["models"][MLX] = {
        "serve": {"expert_memory": "off", "ple_memory": "2G", "sparse_kv_memory": "1G"},
        "sampling_defaults": {},
        "profiles": {},
    }
    result = validate_document(raw)
    assert result.ok and result.document is not None
    serve = effective_serve(result.document, MLX)
    assert (serve.expert_memory, serve.ple_memory, serve.sparse_kv_memory) == ("off", "2G", "1G")
    assert serve.verify_rows == "all"
    other = effective_serve(result.document, "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M")
    assert (other.expert_memory, other.ple_memory, other.verify_rows) == ("16G", "auto", "all")
    for key in ("serve.expert_memory", "serve.ple_memory", "serve.sparse_kv_memory"):
        assert FIELDS_BY_KEY[key].scope == "GM" and FIELDS_BY_KEY[key].advanced
    assert FIELDS_BY_KEY["serve.verify_rows"].choices == ("auto", "all")
    assert FIELDS_BY_KEY["serve.max_context"].max == 1048576


def test_auto_disk_tier_does_not_warn() -> None:
    result = validate_document(doc_with("serve.max_cache_disk", "auto"))
    assert result.ok and result.warnings == []


def test_small_disk_tier_warns() -> None:
    result = validate_document(doc_with("serve.max_cache_disk", "100M"))
    assert result.ok
    assert any(w.key == "serve.max_cache_disk" for w in result.warnings)


def test_lan_bind_requires_key() -> None:
    raw = doc_with("server.host", "0.0.0.0")  # noqa: S104
    raw["global"]["security"]["admin_requires_key"] = True
    assert any(code == "security.api_key_required" for code, _ in errors(raw))
    raw["global"]["security"]["api_key_required"] = True
    assert errors(raw, ValidationContext(api_key_present=False)) == [
        ("security.api_key_required", "Generate an API key before binding to the local network"),
        ("security.admin_requires_key", "Generate an API key before protecting the admin"),
    ]
    assert errors(raw, ValidationContext(api_key_present=True)) == []


def test_lan_bind_requires_admin_sign_in() -> None:
    """A LAN bind with admin sign-in off is refused (never switched on silently)."""
    for host in ("0.0.0.0", "192.168.1.20"):  # noqa: S104
        raw = doc_with("server.host", host)
        raw["global"]["security"]["api_key_required"] = True
        raw["global"]["security"]["admin_requires_key"] = False
        result = validate_document(raw, ValidationContext(api_key_present=True))
        assert [(i.key, i.code) for i in result.errors] == [
            ("security.admin_requires_key", "lan_requires_admin_key")
        ], host
        raw["global"]["security"]["admin_requires_key"] = True
        assert errors(raw, ValidationContext(api_key_present=True)) == []
    loopback = doc_with("server.host", "127.0.0.1")
    assert errors(loopback) == [], "loopback needs neither"


def test_admin_protection_requires_key() -> None:
    raw = doc_with("security.admin_requires_key", True)
    assert errors(raw, ValidationContext(api_key_present=False))
    assert errors(raw, ValidationContext(api_key_present=True)) == []


def test_wildcard_origin_without_key_warns() -> None:
    result = validate_document(doc_with("server.allowed_origins", ["*"]))
    assert result.ok and result.warnings[0].code == "open_origin"


def test_port_conflicts() -> None:
    assert errors(doc_with("engine.internal_port", 8000))
    assert errors(doc_with("integrations.claude_desktop.port", 8000))


def test_extra_flags_cannot_repeat_managed_flags() -> None:
    raw = doc_with("engine.extra_flags", [{"flag": "--max-context", "value": "1K"}])
    assert errors(raw) == [
        ("engine.extra_flags.0.flag", "--max-context is set through its own setting")
    ]
    assert errors(doc_with("engine.extra_flags", [{"flag": "--future-thing", "value": "1"}])) == []


@pytest.mark.parametrize(
    ("flag", "managed"),
    [
        ("--hos", "--host"),
        ("--api-k", "--api-key"),
        ("--cache-d", "--cache-dir"),
        ("--h", "--help"),
    ],
)
def test_extra_flags_cannot_abbreviate_managed_flags(flag: str, managed: str) -> None:
    # Splash's argparse keeps allow_abbrev=True: `--hos 0.0.0.0` would rebind the engine.
    raw = doc_with("engine.extra_flags", [{"flag": flag, "value": "0.0.0.0"}])  # noqa: S104
    assert errors(raw) == [
        (
            "engine.extra_flags.0.flag",
            f"{flag} abbreviates {managed}: Splash takes full option names only, "
            f"and {managed} is set through its own setting",
        )
    ]


def test_announce_requires_alias() -> None:
    raw = doc_with("serve", {"announce_served_name": True}, model=MLX)
    assert errors(raw) == [
        ("serve.announce_served_name", "--announce-served-name needs --served-model-name")
    ]
    raw["models"][MLX]["serve"]["served_model_names"] = ["qwen27"]
    assert errors(raw) == []


@pytest.mark.parametrize("alias", ["", "a b", "a%b", "x/..", "tab\tx"])
def test_alias_rules(alias: str) -> None:
    raw = doc_with("serve", {"served_model_names": [alias]}, model=MLX)
    assert any("model alias must be" in m for _, m in errors(raw))


def test_a_splash_package_entry_warns_but_saves() -> None:
    """Splash 1.3.1 no longer loads Splash packages. An entry an earlier version saved
    warns with the MLX model to serve instead, and never blocks saving the settings."""
    raw = doc_with("serve", {"revision": "main"}, model=LEGACY)
    result = validate_document(raw)
    assert result.ok and errors(raw) == []
    warning = next(w for w in result.warnings if w.code == "package")
    assert "mlx-community/Qwen3.8-27B-4bit" in warning.message


def test_invalid_model_key() -> None:
    raw = SettingsDocument().to_json_dict()
    raw["models"]["not-a-repo"] = {}
    assert any("full Hugging Face repository ID" in m for _, m in errors(raw))


def test_unknown_keys_are_rejected() -> None:
    raw = doc_with("serve.max_contxt", "1K")
    assert any(code.endswith("max_contxt") for code, _ in errors(raw))


@pytest.mark.parametrize(
    ("overlay", "message"),
    [
        ({"temperature": 2.5}, "temperature must be a number in [0, 2]"),
        ({"top_p": 0}, "top_p must be a number in (0, 1]"),
        ({"top_k": -2}, "top_k must be 0 or -1"),
        ({"min_p": 1.5}, "min_p must be a number in [0, 1]"),
        ({"presence_penalty": 3}, "presence_penalty must be a number in [-2, 2]"),
        ({"frequency_penalty": -3}, "frequency_penalty must be a number in [-2, 2]"),
        # Splash refuses booleans and strings where pydantic would coerce them.
        ({"temperature": True}, "temperature must be a number in [0, 2]"),
        ({"top_p": "0.9"}, "top_p must be a number in (0, 1]"),
        ({"top_k": True}, "top_k must be 0 or -1"),
        ({"top_k": "20"}, "top_k must be 0 or -1"),
        ({"top_k": 20.0}, "top_k must be 0 or -1"),
        ({"seed": False}, "seed must be a 64-bit integer"),
        ({"ignore_eos": 1}, "ignore_eos must be a boolean"),
        ({"temperature": float("inf")}, "temperature must be a number in [0, 2]"),
        ({"repetition_penalty": 0}, "repetition_penalty must be a positive number"),
        ({"seed": -(2**63) - 1}, "seed must be a 64-bit integer"),
        ({"seed": 2**64}, "seed must be a 64-bit integer"),
        (
            {"thinking_token_budget": -2},
            "thinking_token_budget must be a non-negative integer or -1 for no cap",
        ),
        (
            {"thinking_token_budget": True},
            "thinking_token_budget must be a non-negative integer or -1 for no cap",
        ),
        (
            {"thinking": {"type": "enabled"}},
            "thinking.budget_tokens must be an integer of at least 1024",
        ),
        (
            {"thinking": {"type": "enabled", "budget_tokens": 512}},
            "thinking.budget_tokens must be an integer of at least 1024",
        ),
        (
            {"thinking": {"type": "enabled", "budget_tokens": "2048"}},
            "thinking.budget_tokens must be an integer of at least 1024",
        ),
        ({"stop": ["a", "b", "c", "d", "e"]}, "stop must be a string or up to four strings"),
        ({"priority": "urgent"}, "Input should be 'foreground', 'normal' or 'background'"),
        ({"reasoning_effort": "huge"}, "Input should be"),
        ({"timeout": 0}, "timeout must be positive"),
        (
            {"thinking": {"type": "disabled", "display": "omitted"}},
            "thinking.display requires enabled or adaptive thinking",
        ),
    ],
)
def test_profile_ranges(overlay: dict[str, Any], message: str) -> None:
    raw = doc_with("profiles", {"custom": overlay}, model=MLX)
    assert any(message in m for _, m in errors(raw)), errors(raw)


def test_profile_errors_point_at_the_field() -> None:
    raw = doc_with("profiles", {"custom": {"top_k": True}}, model=MLX)
    assert ("models", MLX, "profiles", "custom", "top_k") in [
        tuple(i.path) for i in validate_document(raw).errors
    ]


def test_profile_ranges_accept_splash_edges() -> None:
    overlay = {"temperature": 0, "top_p": 1, "top_k": -1, "min_p": 0, "seed": 2**64 - 1}
    assert errors(doc_with("profiles", {"edge": overlay}, model=MLX)) == []
    # -1 asks for a random seed and a budget of -1 sets no cap, as in Splash 1.3.2.
    low = {"seed": -(2**63), "thinking_token_budget": -1}
    assert errors(doc_with("profiles", {"low": low}, model=MLX)) == []
    for budget in (0, 4096):
        assert (
            errors(doc_with("sampling_defaults", {"thinking_token_budget": budget}, model=MLX))
            == []
        )
    for thinking in (
        {"type": "enabled", "budget_tokens": 1024},
        {"type": "adaptive"},
        {"type": "disabled"},
    ):
        assert errors(doc_with("profiles", {"t": {"thinking": thinking}}, model=MLX)) == []


def test_profile_names_and_default_profile() -> None:
    assert errors(doc_with("profiles", {"Bad Name": {}}, model=MLX))
    assert errors(doc_with("profiles", {"default": None}, model=MLX))
    assert errors(doc_with("profiles", {"no-think": None}, model=MLX)) == []


def test_builtin_profiles_validate() -> None:
    from splash_gui.settings.effective import BUILTIN_PROFILES

    raw = doc_with("profiles", dict(BUILTIN_PROFILES), model=MLX)
    assert errors(raw) == []


def test_metadata_covers_every_settings_field() -> None:
    """Every leaf of the global section has metadata, and every key resolves."""
    data = SettingsDocument().to_json_dict()["global"]
    leaves: set[str] = set()
    for section, values in data.items():
        for name, value in values.items():
            if section == "integrations":
                leaves.update(f"integrations.{name}.{k}" for k in value)
            else:
                leaves.add(f"{section}.{name}")
    model_only = {f.key for f in FIELDS if f.scope == "M"}
    keychain = {f.key for f in FIELDS if f.storage == "keychain"}
    assert leaves == set(FIELDS_BY_KEY) - model_only - keychain
    assert all(f.section in SECTION_IDS for f in FIELDS)


def test_every_notification_toggle_explains_itself() -> None:
    """Each toggle has a one-line explanation, and every alert it silences exists."""
    toggles = {f.key: f for f in FIELDS if f.section == "notifications"}
    assert set(toggles) == {
        "notifications.download_done",
        "notifications.engine_failed",
        "notifications.memory_critical",
        "notifications.update_available",
        "notifications.disk_cache_errors",
    }
    for key, field in toggles.items():
        assert field.help and "\n" not in field.help and field.help.endswith("."), key
        assert field.flag is None and field.env is None, key  # manager-only, no Splash flag
    silenced = {f"notifications.{name}" for name in set(NOTIFICATION_SETTING.values())}
    assert silenced == set(toggles)


def test_every_appendix_a_flag_has_metadata() -> None:
    flags = {f.flag for f in FIELDS if f.flag}
    for flag in (
        "--revision",
        "--draft-model",
        "--draft-revision",
        "--language-only",
        "--offline",
        "--host",
        "--port",
        "--served-model-name",
        "--announce-served-name",
        "--default-reasoning-effort",
        "--kv-format",
        "--weights",
        "--max-memory",
        "--max-cache-disk",
        "--cache-history-spacing",
        "--persistent-cache",
        "--cache-dir",
        "--max-context",
        "--decode-share",
        "--allowed-host",
        "--allowed-origin",
        "--max-request-size",
        "--max-image-pixels",
        "--request-timeout",
        "--shutdown-timeout",
        "--queue-size",
        "--api-key",
        "--expert-memory",
        "--ple-memory",
        "--sparse-kv-memory",
        "--verify-rows",
    ):
        assert flag in flags, flag
    envs = {f.env for f in FIELDS if f.env}
    assert {"HF_TOKEN", "HF_HUB_CACHE", "HF_ENDPOINT", "SPLASH_CRASH_TRACE"} <= envs
    restart = {f.key for f in FIELDS if f.flag and f.key.startswith("serve.")}
    assert all(FIELDS_BY_KEY[k].applies == "restart" for k in restart)


def test_wizard_progress_defaults_to_nothing_pending() -> None:
    """Old settings.json files have no progress fields: they read as not started."""
    result = validate_document(SettingsDocument().to_json_dict())
    assert result.ok and result.document is not None
    wizard = result.document.global_.wizard
    assert (wizard.step, wizard.pending_port, wizard.use_case, wizard.model) == (
        None,
        None,
        None,
        None,
    )
