"""Per-field metadata for the settings form.

Keys are dotted paths inside `global` (and inside `models[ID]` for scope M):
`serve.max_context`, `server.port`. Secrets kept in the Keychain appear with
`storage="keychain"`; they are not part of settings.json.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ..secrets import SecretName
from . import parsers as p

Applies = Literal["immediate", "restart", "next_load"]
Scope = Literal["G", "M", "GM"]
Control = Literal[
    "toggle",
    "number",
    "text",
    "select",
    "size",
    "tags",
    "path",
    "url",
    "secret",
    "model",
    "duration",
    "context",
    "flags",
    "json",
]


@dataclass(frozen=True)
class Section:
    id: str
    label: str


SECTIONS: tuple[Section, ...] = (
    Section("server_network", "Server & network"),
    Section("security", "Security"),
    Section("models_storage", "Models & storage"),
    Section("memory_context", "Memory & context"),
    Section("cache", "Cache"),
    Section("performance", "Performance"),
    Section("requests_limits", "Requests & limits"),
    Section("reasoning_sampling", "Reasoning & sampling"),
    Section("routing", "Routing"),
    Section("hugging_face", "Hugging Face"),
    Section("chat_mcp", "Chat & MCP"),
    Section("lifecycle", "Lifecycle"),
    Section("menu_bar", "Menu bar"),
    Section("notifications", "Notifications"),
    Section("data_privacy", "Data & privacy"),
    Section("advanced", "Advanced"),
    Section("about", "About"),
)
SECTION_IDS = frozenset(s.id for s in SECTIONS) | {"integrations", "hidden"}


@dataclass(frozen=True)
class FieldMeta:
    key: str
    label: str
    help: str
    section: str
    control: Control
    applies: Applies = "immediate"
    scope: Scope = "G"
    flag: str | None = None
    env: str | None = None
    advanced: bool = False
    choices: tuple[str, ...] = ()
    min: float | None = None
    max: float | None = None
    unit: str | None = None
    storage: Literal["settings", "keychain"] = "settings"
    # The engine option whose help text and default the schema attaches.
    engine_option: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _serve(
    key: str,
    label: str,
    help: str,
    section: str,
    control: Control,
    flag: str,
    *,
    scope: Scope = "G",
    advanced: bool = False,
    **kw: object,
) -> FieldMeta:
    return FieldMeta(
        key=key,
        label=label,
        help=help,
        section=section,
        control=control,
        flag=flag,
        applies="restart",
        scope=scope,
        advanced=advanced,
        engine_option=flag,
        **kw,  # type: ignore[arg-type]
    )


_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")

FIELDS: tuple[FieldMeta, ...] = (
    # Server & network — the manager's public bind, not the engine's.
    FieldMeta(
        "server.host",
        "Listen on",
        "This Mac only (127.0.0.1), the local network "
        "(0.0.0.0) or a specific IP. A LAN bind requires an API key.",
        "server_network",
        "select",
        flag="--host",
        engine_option="--host",
        choices=("127.0.0.1", "0.0.0.0"),  # noqa: S104
    ),
    FieldMeta(
        "server.port",
        "Port",
        "The public port for the API and this admin. Clients "
        "and Splash's launchers follow it through SPLASH_PORT.",
        "server_network",
        "number",
        flag="--port",
        min=1,
        max=65535,
    ),
    FieldMeta(
        "server.allowed_hosts",
        "Allowed hosts",
        "Extra Host names to accept, such as mymac.local. Enforced by Splashboard.",
        "server_network",
        "tags",
        flag="--allowed-host",
        engine_option="--allowed-host",
    ),
    FieldMeta(
        "server.allowed_origins",
        "Allowed origins",
        "Browser or webview origins that may call the API, such as tauri://localhost; '*' for any.",
        "server_network",
        "tags",
        flag="--allowed-origin",
        engine_option="--allowed-origin",
        warnings=("'*' without an API key lets any web page call the API.",),
    ),
    # Security
    FieldMeta(
        "security.api_key_required",
        "Require API key",
        "Require the key on /v1, /status and /metrics. Forced on for a LAN bind.",
        "security",
        "toggle",
    ),
    FieldMeta(
        "security.api_key",
        "API key",
        f"Generate, reveal, copy or rotate. Stored in the macOS Keychain ({SecretName.API_KEY}).",
        "security",
        "secret",
        flag="--api-key",
        env="SPLASH_API_KEY",
        storage="keychain",
        engine_option="--api-key",
    ),
    FieldMeta(
        "security.admin_requires_key",
        "Protect the admin",
        "Require the API key to open /admin and /api/admin (12-hour session cookie). On by "
        "default. Turned off, this Mac can still read the admin without signing in, but "
        "every change and every secret still needs a session or the CLI token. On a "
        "local-network bind the cookie travels over plain HTTP; use a TLS reverse proxy.",
        "security",
        "toggle",
    ),
    # Engine (Advanced)
    FieldMeta(
        "engine.path",
        "Engine path",
        "Override the Splash CLI that is found automatically.",
        "advanced",
        "path",
        applies="restart",
        advanced=True,
    ),
    FieldMeta(
        "engine.internal_port",
        "Engine internal port",
        "Loopback port the engine listens on; auto picks a free port in 18000–18999.",
        "advanced",
        "number",
        applies="restart",
        advanced=True,
        min=1,
        max=65535,
    ),
    FieldMeta(
        "engine.extra_flags",
        "Other engine options",
        "Options this version of Splashboard doesn't know yet, passed to splash serve as written.",
        "advanced",
        "flags",
        applies="restart",
        advanced=True,
    ),
    # Models (scope M)
    _serve(
        "serve.revision",
        "Revision",
        "Branch, tag or commit; a 40-hex commit never moves (pin).",
        "models_storage",
        "text",
        "--revision",
        scope="M",
    ),
    _serve(
        "serve.draft_model",
        "Draft model",
        "Override the speculative draft (advanced).",
        "models_storage",
        "text",
        "--draft-model",
        scope="M",
        advanced=True,
    ),
    _serve(
        "serve.draft_revision",
        "Draft revision",
        "Pin the speculative draft to a branch, tag or commit, as Revision pins the model. "
        "Empty = the draft's newest commit when it is first installed.",
        "models_storage",
        "text",
        "--draft-revision",
        scope="M",
        advanced=True,
    ),
    _serve(
        "serve.served_model_names",
        "Aliases",
        "Extra API model names (aliases).",
        "models_storage",
        "tags",
        "--served-model-name",
        scope="M",
    ),
    _serve(
        "serve.announce_served_name",
        "Announce alias",
        "Report the first alias in responses (for clients that check the name).",
        "models_storage",
        "toggle",
        "--announce-served-name",
        scope="M",
    ),
    # Storage
    FieldMeta(
        "storage.models_dir",
        "Models directory",
        "Where model weights live (HF_HUB_CACHE). Changing it offers to move the files.",
        "models_storage",
        "path",
        applies="restart",
        env="HF_HUB_CACHE",
    ),
    FieldMeta(
        "storage.cache_dir",
        "Cache directory",
        "Persistent KV cache (--cache-dir) and the session SSD tier (TMPDIR=<dir>/tmp). "
        "A Qwen3.8-Flash-Next model keeps long requests' KV here too, so its context "
        "follows this disk's free space.",
        "models_storage",
        "path",
        applies="restart",
        flag="--cache-dir",
        env="TMPDIR",
        engine_option="--cache-dir",
    ),
    FieldMeta(
        "downloads.parallel",
        "Parallel downloads",
        "How many downloads run at once.",
        "models_storage",
        "number",
        min=1,
        max=3,
    ),
    FieldMeta(
        "downloads.full_verify",
        "Full verify",
        "Hash every file after a download (models.py verify --full). Slower.",
        "models_storage",
        "toggle",
    ),
    # Memory & context
    _serve(
        "serve.language_only",
        "Language only",
        "Skip vision — saves ~0.9 GB and more context; images/PDFs rejected.",
        "memory_context",
        "toggle",
        "--language-only",
        scope="M",
    ),
    _serve(
        "serve.kv_format",
        "KV format",
        "INT8, or BF16 (≈2× KV memory; closer to llama.cpp; can be slower at long context). "
        "4-bit (NVFP4) is for Qwen4-35B-A3B alone, which was trained with it: about 0.58× "
        "INT8's memory, so about 70% more context in the same memory; set it in that "
        "model's settings.",
        "memory_context",
        "select",
        "--kv-format",
        scope="GM",
        choices=("int8", "bf16", "nvfp4"),
        warnings=("bf16: ≈2× KV memory, can be slower at long context.",),
    ),
    _serve(
        "serve.state_format",
        "State format",
        "FP32, or BF16: half the memory for each recurrent state, so memory and the SSD "
        "cache hold about twice as many cached conversations; results differ in the last "
        "bits.",
        "memory_context",
        "select",
        "--state-format",
        scope="GM",
        advanced=True,
        choices=("fp32", "bf16"),
        warnings=("bf16: results differ from fp32 in the last bits.",),
    ),
    _serve(
        "serve.max_memory",
        "Memory ceiling",
        "Ceiling on Metal allocations (not total process memory). Auto or a size such as 28G.",
        "memory_context",
        "size",
        "--max-memory",
    ),
    _serve(
        "serve.max_context",
        "Context limit",
        "Context limit; Auto = the largest that fits, up to the model's native window "
        "(256K; 1,048,576 for Qwen4-35B-A3B). Up to 1,048,576 (K = 1024, M = a million); "
        "past 256K the other families turn on YaRN, which changes answers at every length "
        "and gives the persistent cache a separate namespace, up to 1,010,000.",
        "memory_context",
        "context",
        "--max-context",
        scope="GM",
        min=4096,
        max=p.MAX_SERVED_CONTEXT_TOKENS,
        unit="tokens",
        warnings=("Past 256K: YaRN changes answers at every length.",),
    ),
    _serve(
        "serve.expert_memory",
        "Expert memory",
        "RAM for a MoE model's routed experts; the rest are read from the SSD when a token "
        "routes them, which is slower. Auto loads them all where memory holds them, and "
        "otherwise grows their store as memory allows and gives memory back while requests "
        "or other apps need it. A size such as 16G fixes the store at that size; off always "
        "loads every expert. Ignored by a dense model.",
        "memory_context",
        "size",
        "--expert-memory",
        scope="GM",
        advanced=True,
    ),
    _serve(
        "serve.ple_memory",
        "PLE table memory",
        "RAM row cache for the PLE table of Qwen3.8-Flash-Next or Qwen4-35B-A3B, such as "
        "2G; the rest of the table (28.8 GB for Flash-Next's IQ4_NL GGUF, 11.5 GB for "
        "Qwen4's) stays on the SSD. Auto streams it only where memory can't hold it; off "
        "always loads the whole table. Other models ignore it.",
        "memory_context",
        "size",
        "--ple-memory",
        scope="GM",
        advanced=True,
    ),
    _serve(
        "serve.ple_file_cache",
        "PLE file cache",
        "Read a streamed PLE table's rows (Qwen3.8-Flash-Next, Qwen4-35B-A3B) through the "
        "macOS file cache, so a row read before is a copy instead of SSD reads. On while "
        "memory pressure is normal; Auto (the default) only for an MLX checkpoint on a Mac "
        "of 48 GB or more; Off reads every row uncached. The pages sit outside the memory "
        "ceiling and macOS drops them under memory pressure. Models without a PLE table "
        "ignore it.",
        "memory_context",
        "select",
        "--ple-file-cache",
        scope="GM",
        advanced=True,
        choices=p.PLE_FILE_CACHE,
    ),
    _serve(
        "serve.weights",
        "Weights",
        "Original loads every weight as the model's files store it. Auto loads BF16 and F16 "
        "projections, experts and the output head as Q8_0, about half their memory and of "
        "the bytes a token reads, as Splash 1.7.3 did. Each choice keeps its own persistent "
        "cache.",
        "memory_context",
        "select",
        "--weights",
        scope="GM",
        choices=p.WEIGHTS,
    ),
    _serve(
        "serve.idle_release",
        "Release weights when idle",
        # The two idle timers, told apart wherever metadata is shown.
        "After this long without a request, Splash frees the model's weights but keeps "
        "its process running; the next request restores them. 10 minutes by default. "
        "Seconds or 90s, 30m, 2h; off keeps them (Release memory on the Status page still "
        "frees them). Lifecycle → Idle unload is the other "
        "timer: it stops the process.",
        "memory_context",
        "text",
        "--idle-release",
    ),
    # Cache
    _serve(
        "serve.max_cache_disk",
        "SSD cache",
        "SSD cache for KV pages and states. Auto takes a quarter of the disk's free space "
        "beyond the 10 GiB it keeps free, up to 32 GiB; a size such as 16G is kept as given "
        "while the disk keeps that floor; 0 turns it off.",
        "cache",
        "size",
        "--max-cache-disk",
        warnings=(
            "Below about one state (64 MiB for 35B, 153 MiB for 27B) Splash leaves the cache off.",
        ),
    ),
    _serve(
        "serve.max_cache_disk_writes",
        "Daily write budget",
        "The most the SSD cache writes a day, such as 200G, to spare the drive; while it "
        "is spent, states a later request could reuse are dropped instead of written. "
        "0 = no limit; a budget needs the SSD cache on.",
        "cache",
        "size",
        "--max-cache-disk-writes",
        advanced=True,
    ),
    _serve(
        "serve.cache_history_spacing",
        "Earlier turns",
        "How far apart the SSD cache keeps points of a conversation's earlier turns once "
        "they leave memory, from 4K tokens (8K by default). Regenerating or editing an "
        "earlier turn recomputes from the nearest point, so a smaller spacing recomputes "
        "less and writes more to the SSD. Needs the SSD cache on.",
        "cache",
        "text",
        "--cache-history-spacing",
        advanced=True,
        unit="tokens",
    ),
    _serve(
        "serve.sparse_kv_memory",
        "Sparse KV memory",
        "RAM for the KV blocks a block-sparse model (Qwen3.8-Flash-Next, Qwen4-35B-A3B) "
        "reads back for requests whose KV is on the SSD, such as 1200M. Auto grows it into "
        "the memory the history staging sets aside, from its floor; it needs the SSD cache "
        "on.",
        "cache",
        "size",
        "--sparse-kv-memory",
        scope="GM",
        advanced=True,
    ),
    _serve(
        "serve.persistent_cache",
        "Persistent cache",
        "Keep the SSD cache across restarts, upgrades and crashes (needs the SSD cache on, not 0).",
        "cache",
        "toggle",
        "--persistent-cache",
    ),
    _serve(
        "serve.cached_states",
        "Cached state format",
        "INT8 stores each cached recurrent state as 8-bit codes, about a quarter of an "
        "fp32 state, and a restored state can differ at near ties. Exact keeps the "
        "running state's format, so a restore is exact.",
        "memory_context",
        "select",
        "--cached-states",
        scope="GM",
        choices=("int8", "exact"),
    ),
    _serve(
        "serve.activations",
        "Activations",
        "Model default takes each model's own: BF16 for Inkling 2 and Qwen4-35B-A3B, Auto "
        "for the others. Auto rounds activations to 8 bits where M5 and later multiply "
        "them twice as fast (about a quarter less time to a first token on long prompts) "
        "and leaves the rest BF16. BF16 keeps every activation BF16, for evaluations and "
        "parity; answers can differ.",
        "performance",
        "select",
        "--activations",
        scope="GM",
        choices=p.ACTIVATION_SETTINGS,
    ),
    _serve(
        "serve.max_concurrent_requests",
        "Requests at once",
        "How many requests the engine decodes together, 1 to 64 (Splash's default is 4). "
        "More lets more clients answer together, a little slower each, and takes memory "
        "for their states: where it leaves less context than four would, the engine's "
        "start logs both, and the Status page reports the context of four.",
        "requests_limits",
        "number",
        "--max-concurrent-requests",
        min=1,
        max=p.MAX_CONCURRENT_REQUESTS,
    ),
    _serve(
        "serve.chat_template_file",
        "Chat template file",
        "Render every request with this Jinja chat template instead of the model's own. "
        "Read once at startup. Empty = the model's.",
        "reasoning_sampling",
        "path",
        "--chat-template-file",
        scope="GM",
        advanced=True,
    ),
    # Performance
    _serve(
        "serve.decode_share",
        "Decode share",
        "Decode time owed per unit of prefill while "
        "others generate. Higher = smoother output for others during long prompts; "
        "0 = alternate.",
        "performance",
        "number",
        "--decode-share",
        scope="GM",
        min=0,
    ),
    _serve(
        "serve.decode_gap",
        "Decode gap",
        "The longest, in milliseconds, a prompt's prefill runs at a stretch while other "
        "requests generate, 1 to 30000 (500 by default). Lower keeps their output "
        "smoother and slows the prompt; higher does the opposite.",
        "performance",
        "number",
        "--decode-gap",
        min=1,
        max=p.MAX_DECODE_GAP_MS,
        unit="ms",
    ),
    _serve(
        "serve.gpu_share",
        "GPU share",
        "The share of time the engine keeps the GPU at work, 50 to 100. Below 100 "
        "each command owes a pause, so the GPU draws less power and the fans may "
        "slow down while answers come that much slower. 100 = no pauses.",
        "performance",
        "number",
        "--gpu-share",
        scope="GM",
        min=50,
        max=100,
        advanced=True,
    ),
    _serve(
        "serve.disable_ane",
        "GPU-only prefill",
        "Prefill on the GPU alone. By default a dense model's (27B) long prompts also use "
        "the Neural Engine when that is faster; MoE models always prefill on the GPU.",
        "performance",
        "toggle",
        "--disable-ane",
        scope="GM",
    ),
    _serve(
        "serve.verify_rows",
        "Draft verification",
        "Rows of each draft block decoding verifies. Auto lets a learned budget choose a MoE "
        "model's rows: faster, but its greedy and seeded outputs can differ from run to run. "
        "All verifies every row, so they repeat as a dense model's do.",
        "performance",
        "select",
        "--verify-rows",
        scope="GM",
        choices=("auto", "all"),
    ),
    _serve(
        "serve.allow_idle_sleep",
        "Let the Mac sleep during requests",
        "By default Splash keeps the Mac awake until running requests finish (the display "
        "may still sleep).",
        "performance",
        "toggle",
        "--allow-idle-sleep",
    ),
    # Requests & limits
    _serve(
        "serve.max_request_size",
        "Max request size",
        "Max HTTP body; shared input budget = max(512M, 2×).",
        "requests_limits",
        "size",
        "--max-request-size",
    ),
    _serve(
        "serve.max_image_pixels",
        "Max image pixels",
        "Max resized pixels per image (vision scratch ≈600 MiB at default).",
        "requests_limits",
        "number",
        "--max-image-pixels",
        scope="GM",
        min=65536,
        max=4194304,
        unit="pixels",
    ),
    _serve(
        "serve.request_timeout",
        "Request timeout",
        "Hard limit from arrival; requests may only shorten it. Off = none.",
        "requests_limits",
        "duration",
        "--request-timeout",
        unit="s",
    ),
    _serve(
        "serve.shutdown_timeout",
        "Stop grace",
        "When the engine stops (a model switch, a restart, quitting), requests already "
        "running get this long to finish while new ones are refused. Seconds or 10s, at "
        "most 15; 0 or off ends them at once. 5 by default.",
        "requests_limits",
        "text",
        "--shutdown-timeout",
        unit="s",
    ),
    _serve(
        "serve.queue_size",
        "Queue size",
        "Requests admitted at once (running + waiting); more get 503. Empty = auto, twice "
        "Requests at once and at least 32. A size below Requests at once is raised to it.",
        "requests_limits",
        "number",
        "--queue-size",
        min=1,
    ),
    # Reasoning & sampling
    _serve(
        "serve.reasoning_effort",
        "Server-wide reasoning effort",
        "Sets every Chat, Responses and Messages request's effort, whatever the request "
        "asks; none turns thinking off. It leaves no room for a model's Default reasoning "
        "effort, so the two cannot be set together.",
        "reasoning_sampling",
        "select",
        "--reasoning-effort",
        choices=_EFFORTS,
        env="SPLASH_REASONING_EFFORT",
    ),
    _serve(
        "serve.default_reasoning_effort",
        "Default reasoning effort",
        "Chat/Responses effort when a request doesn't say. Model default sends nothing.",
        "reasoning_sampling",
        "select",
        "--default-reasoning-effort",
        scope="GM",
        choices=_EFFORTS,
        env="SPLASH_DEFAULT_REASONING_EFFORT",
    ),
    _serve(
        "serve.thinking_token_budget",
        "Thinking budget",
        "The most tokens a request thinks for when it doesn't set its own budget; then "
        "its thinking closes and it answers. Inkling 2 and Flint follow it too from Splash "
        "1.8.0. Empty = no cap.",
        "reasoning_sampling",
        "number",
        "--thinking-token-budget",
        scope="GM",
        min=0,
        unit="tokens",
        env="SPLASH_THINKING_TOKEN_BUDGET",
    ),
    _serve(
        "serve.thinking_end_text",
        "Thinking end text",
        "What ends thinking where a budget runs out, such as a sentence that turns to the "
        "answer; it must end with </think>, and Splash refuses more than 64 tokens when "
        "the model loads. Empty = the close the model's chat template writes after its "
        "reasoning, so the next turn reuses more of the cache.",
        "reasoning_sampling",
        "text",
        "--thinking-end-text",
        scope="GM",
        advanced=True,
        env="SPLASH_THINKING_END_TEXT",
    ),
    _serve(
        "serve.strict_thinking",
        "Finish thinking",
        "Never end a reply inside its thinking: some reasoning models end a turn before "
        "they close it, which leaves an answer of reasoning alone. Auto holds only "
        "requests that offer tools, as an agent's turns do; On holds every request. "
        "Applies to models whose prompt opens the reasoning (the Qwen families). Off by "
        "default.",
        "reasoning_sampling",
        "select",
        "--strict-thinking",
        choices=p.STRICT_THINKING,
        scope="GM",
        env="SPLASH_STRICT_THINKING",
    ),
    _serve(
        "serve.loop_adapter",
        "Loop adapter",
        "Run a looped Qwen4-35B-A3B: an adapter folder (loop_adapter_mlx.json and its "
        ".safetensors) that runs the model's middle layers two or three times a token, "
        "local or from the Hub as OWNER/REPO:FOLDER, such as "
        "sliderforthewin/Looped-Qwen4-35B-A3B:mlx/default_t2. Empty = none.",
        "performance",
        "text",
        "--loop-adapter",
        scope="M",
        advanced=True,
    ),
    _serve(
        "serve.lora",
        "LoRA adapter",
        "A local PEFT LoRA adapter's directory (adapter_config.json and its "
        "adapter_model.safetensors) applied to this model at runtime without "
        "changing its weights. Empty = none.",
        "performance",
        "path",
        "--lora",
        scope="M",
        advanced=True,
    ),
    # Routing
    FieldMeta(
        "routing.auto_load",
        "Auto-load on request",
        "A request for an installed model "
        "that isn't loaded switches to it when the engine is idle.",
        "routing",
        "toggle",
    ),
    FieldMeta(
        "routing.switch_when_busy",
        "When busy",
        "Reject (503 + Retry-After) or wait until in-flight requests finish.",
        "routing",
        "select",
        choices=("reject", "wait"),
    ),
    FieldMeta(
        "routing.default_model",
        "Default model",
        "Loaded when a request names no "
        "model or an unknown one (with fallback on), and by splash launch.",
        "routing",
        "model",
    ),
    FieldMeta(
        "routing.unknown_model_fallback",
        "Unknown model fallback",
        "Serve unknown model names with the default model.",
        "routing",
        "toggle",
    ),
    FieldMeta(
        "routing.load_timeout",
        "Load timeout",
        "How long a request waits for a model switch.",
        "routing",
        "number",
        min=1,
        unit="s",
    ),
    # Hugging Face
    FieldMeta(
        "hf.token_override",
        "Hugging Face token",
        f"Overrides the hf auth login token. Stored in the Keychain ({SecretName.HF_TOKEN}).",
        "hugging_face",
        "secret",
        applies="next_load",
        env="HF_TOKEN",
        storage="keychain",
    ),
    FieldMeta(
        "hf.offline",
        "Offline",
        "Start installed models without contacting Hugging Face.",
        "hugging_face",
        "toggle",
        applies="restart",
        flag="--offline",
        env="HF_HUB_OFFLINE",
        engine_option="--offline",
    ),
    FieldMeta(
        "hf.endpoint",
        "Hub endpoint",
        "A Hugging Face mirror URL.",
        "hugging_face",
        "url",
        applies="restart",
        env="HF_ENDPOINT",
        advanced=True,
    ),
    # Chat & MCP
    FieldMeta(
        "chat.mcp_servers",
        "MCP servers",
        "stdio commands or streamable HTTP URLs, in mcp.json format.",
        "chat_mcp",
        "json",
    ),
    # Lifecycle
    FieldMeta(
        "lifecycle.launch_at_login",
        "Launch at login",
        "Start Splashboard when you log in.",
        "lifecycle",
        "toggle",
    ),
    FieldMeta(
        "lifecycle.stop_on_quit",
        "Stop server when quitting",
        "Quitting the app stops the manager and engine and restores desktop integrations.",
        "lifecycle",
        "toggle",
    ),
    FieldMeta(
        "lifecycle.auto_restart",
        "Auto-restart on crash",
        "Restart after 1 s, 5 s, 30 s; give up after 3 crashes in 5 minutes.",
        "lifecycle",
        "toggle",
    ),
    FieldMeta(
        "lifecycle.idle_unload",
        "Idle unload",
        "Splashboard stops the engine process after Idle minutes with no API requests, "
        "freeing all its memory; a later request loads the model again when auto-load "
        "is on. Memory & context → Release weights when idle is the other timer: Splash "
        "frees only the weights and keeps the process.",
        "lifecycle",
        "toggle",
    ),
    FieldMeta(
        "lifecycle.idle_unload_minutes",
        "Idle minutes",
        "Minutes without requests before Splashboard stops the engine process.",
        "lifecycle",
        "number",
        min=5,
        max=240,
        unit="min",
    ),
    # Menu bar
    FieldMeta(
        "menubar.show_tokps",
        "Show tok/s",
        "Live tokens per second while generating.",
        "menu_bar",
        "toggle",
    ),
    FieldMeta(
        "menubar.show_memory",
        "Show memory",
        "MEM mini-gauge (engine Metal current/limit).",
        "menu_bar",
        "toggle",
    ),
    FieldMeta("menubar.show_gpu", "Show GPU", "GPU utilization mini-gauge.", "menu_bar", "toggle"),
    FieldMeta(
        "menubar.show_switcher", "Quick switcher", "Load Model submenu.", "menu_bar", "toggle"
    ),
    # Notifications
    # Each toggle silences the alerts in alerts.py NOTIFICATION_SETTING for its key.
    FieldMeta(
        "notifications.download_done",
        "Download finished",
        "Notify when a model download finishes or fails.",
        "notifications",
        "toggle",
    ),
    FieldMeta(
        "notifications.engine_failed",
        "Engine failed",
        "Notify when the engine stops after repeated failures or crashes.",
        "notifications",
        "toggle",
    ),
    FieldMeta(
        "notifications.memory_critical",
        "Critical memory pressure",
        "Notify when system memory pressure is critical and long requests may be suspended.",
        "notifications",
        "toggle",
    ),
    FieldMeta(
        "notifications.update_available",
        "Update available",
        "Notify when a Splash or Splashboard update is available.",
        "notifications",
        "toggle",
    ),
    FieldMeta(
        "notifications.disk_cache_errors",
        "Disk cache errors",
        "Notify when SSD cache writes fail or stop, or the persistent cache can't keep a "
        "restore point.",
        "notifications",
        "toggle",
    ),
    # Advanced
    FieldMeta(
        "advanced.crash_trace",
        "Crash traces",
        "Record engine crash traces. They can contain private conversation data.",
        "advanced",
        "toggle",
        applies="restart",
        env="SPLASH_CRASH_TRACE",
        advanced=True,
        warnings=("Traces can contain private conversation data.",),
    ),
    # Integrations page
    FieldMeta(
        "integrations.claude_desktop.port",
        "Claude Desktop gateway port",
        "Loopback port for the Claude Desktop gateway while connected.",
        "integrations",
        "number",
        min=1024,
        max=65535,
    ),
    FieldMeta(
        "integrations.claude_desktop.slots",
        "Claude model slots",
        "Which Splash model or profile each Claude model slot uses; empty = the active model.",
        "integrations",
        "json",
    ),
    FieldMeta(
        "integrations.codex_app.make_default",
        "Make Splash the default in Codex app",
        "Also set Codex app's default model to the Splash model.",
        "integrations",
        "toggle",
    ),
    # Not shown on the Settings page
    FieldMeta(
        "ui.theme",
        "Theme",
        "Light, dark or follow the system.",
        "hidden",
        "select",
        choices=("light", "dark", "system"),
    ),
    FieldMeta("wizard.completed", "Wizard completed", "", "hidden", "toggle"),
    FieldMeta("wizard.step", "Wizard step", "", "hidden", "number"),
    FieldMeta("wizard.pending_port", "Wizard pending port", "", "hidden", "number"),
    FieldMeta(
        "wizard.use_case",
        "Wizard use case",
        "",
        "hidden",
        "select",
        choices=("coding", "chat", "speed"),
    ),
    FieldMeta("wizard.model", "Wizard model", "", "hidden", "text"),
    FieldMeta(
        "wizard.preset",
        "Wizard preset",
        "",
        "hidden",
        "select",
        choices=("coding", "chat", "speed"),
    ),
)

FIELDS_BY_KEY: dict[str, FieldMeta] = {f.key: f for f in FIELDS}
MODEL_SCOPED_KEYS: tuple[str, ...] = tuple(f.key for f in FIELDS if f.scope in ("M", "GM"))
GLOBAL_KEYS: tuple[str, ...] = tuple(
    f.key for f in FIELDS if f.scope in ("G", "GM") and f.storage == "settings"
)
