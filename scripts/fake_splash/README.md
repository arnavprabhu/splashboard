# Fake Splash engine

A stdlib-only stand-in for Homebrew's `splash` 1.9.0 package. The
manager, the web app's Playwright tests and local development use it in place
of the real engine, so nothing needs a model, Metal or the network. It runs
under any Python 3.12+, including Splash's bundled interpreter.

Every engine fact it reproduces was checked against `./splash` at tag `1.9.0`.
Comments in `pkg/server/fake_engine.py` and `fake_server.py` give the source
file and line for each output string.

## Layout

```
pkg/                     laid out like $(brew --prefix)/opt/splash (bin/) and its libexec/
├── bin/splash           CLI shim → python/bin/python3 install/launcher.py
├── libexec -> .         so pkg/ also works as an opt/splash prefix
├── python/bin/python3   runs $FAKE_SPLASH_PYTHON, else the first Python ≥ 3.12 on PATH
├── engine/splash        answers `device-check` only (FAKE_SPLASH_DEVICE_CHECK=fail refuses the Mac)
├── release.json         {"version": "1.9.0", ...}
├── install/
│   ├── launcher.py      `splash --version | serve | claude|opencode|codex|hermes|pi [--port PORT] [-- ARGS]`
│   ├── models.py        fake installer, same CLI as the real install/models.py
│   ├── paths.py         DATA from SPLASH_GUI_FAKE_DATA (never ~/Library/Application Support/Splash)
│   ├── families.py      derived copy (names, draft repos, chat formats, sampling, vision and video, 1.9.0)
│   ├── clients.py       verbatim copy: the coding-client configurator `splash launch` uses (Hermes needs PyYAML in the interpreter to write its profile; `--print` does not)
│   ├── signatures.py    each family's config fields; stands in for the engine's model-check
│   └── upstream.py      inspect_target/check_model stand-in for the compatibility helper
└── server/
    ├── fake_server.py   HTTP routes, SSE, auth/Host checks, control endpoints, SIGINT
    ├── fake_engine.py   memory plan, startup lines, generation timing, counters, /status
    ├── fake_shapes.py   response builders copied from api_shapes.py
    ├── fake_text.py     deterministic tokenizer, ChatML template, reply text
    ├── crash_trace.py   `python -m server.crash_trace <trace>`: prints the trace's frames
    └── serve_options.py origins.py http_security.py errors.py images.py protocol.py
        request_fields.py unix_socket.py metrics.py latency.py json_codec.py lru.py
        diagnostics.py chat_format.py
                         verbatim copies (a test checks this)
harness.py               pytest helpers: FakeSplash, run_installer, fake_env, free_port
tests/                   the fake's own tests
```

## Quick start

```sh
export SPLASH_GUI_FAKE_DATA=/tmp/fake-splash HF_HUB_CACHE=/tmp/fake-splash/models
scripts/fake_splash/pkg/bin/splash --version          # Splash 1.9.0
scripts/fake_splash/pkg/bin/splash serve --model unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M --port 8001 --no-webui
curl -s localhost:8001/v1/chat/completions -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"hi"}],"stream":true}'
```

`serve` accepts every real flag, validated by the copied `serve_options.py`
(the automatic SSD cache is the default and `--max-cache-disk 0` turns it off;
`--max-cache-disk-writes`, `--state-format`, `--thinking-token-budget` and
`--thinking-end-text` are honoured; from 1.4.0, `--max-context` up to 1M with
YaRN past 256K, fractional sizes such as `2.5G`, `--expert-memory`,
`--ple-memory`, `--sparse-kv-memory` and `--verify-rows`, each with the engine's
startup lines and refusals; from 1.4.1, Flint and Ornith-1.5-122B, Flint's
sliding-window `kv.window`, `reasoning_switch`, its 262,144-token bound and its
own choice to reason, and start failures that end with the engine's reason; from
1.5.0, full option names only, `--model-dir` and `--mmproj` checked as the launcher
checks them, timings and thinking tokens in Responses and Messages, `reasoning` in
/v1/models, the "text only" Ready line, `prepare --json-progress` and the removal
of abandoned `<blob>.*.incomplete` partials before a download; from 1.6.0,
`/status` schema 8 with the memory ledger, the elastic expert store and the
first-token breakdown, `/v1/chat/completions/count_tokens`, the limits on stop
sequences, split GGUFs at a repository's root and the folder-first `:VARIANT`
order, and the installer's error event, which the launcher relays once). It
reads `SPLASH_API_KEY`, binds `--host`/`--port`, runs the fake installer for the
selection (as the real launcher does), and then serves. Like the real server,
it does not listen until Ready.

Checks, from the repository root:

```sh
uv run --no-project --with pytest pytest scripts/fake_splash/tests
uv run --project manager ruff check scripts/fake_splash && uv run --project manager ruff format --check scripts/fake_splash
uv run --project manager mypy --config-file scripts/fake_splash/mypy.ini
```

`tests/test_status_contract.py` reads Status.cpp, MemoryPlan.cpp and
MemoryAudit.cpp in `./splash` and checks that the fake's `/status` has every key
path the engine writes. `--help` output is compared with the installed CLI when
one is present.

## From pytest

```python
import sys

sys.path.insert(0, "scripts/fake_splash")
from harness import FakeSplash, run_installer


def test_something(tmp_path):
    with FakeSplash(tmp_path, api_key="k", args=["--no-webui", "--max-cache-disk", "5G"]) as engine:
        engine.json("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]})
        engine.set_mode("engine_recovering")  # or set_mode(tokens_per_second=50)
        assert engine.last_requests()[-1]["body"]["messages"]
        engine.wait_for_line(r"Engine failed · ")
```

`FakeSplash(base)` roots everything at `base`: `HF_HUB_CACHE=base/models`,
`TMPDIR=base/cache/tmp` and `SPLASH_GUI_FAKE_DATA=base/fake-data`. By default it
uses fast timings (0.05 s weight load, 2000 tok/s); pass `fast=False` to get the
realistic defaults. `stop()` follows the manager's stop sequence (SIGINT to the
process group, 15 s, a second SIGINT, then SIGKILL).

## Control endpoints (no auth; not part of Splash)

| Endpoint | Purpose |
|---|---|
| `GET /_fake/state` | Mode, config, counters, argv, selected env (`TMPDIR`, `HF_HUB_CACHE`, `HF_HUB_OFFLINE`, …), whether `HF_TOKEN` and the API key are set |
| `GET /_fake/last_requests?n=` | The last 200 requests: method, path, headers, parsed JSON body, status |
| `DELETE /_fake/last_requests` | Clear the record |
| `POST /_fake/mode` | `{"mode": "…", "config": {field: value}}` |
| `POST /_fake/crash` | `{"code": 1}` exits with that status; `{"signal": "SIGKILL"}` kills the process with a signal |

Modes:

| Mode | Behaviour (engine source) |
|---|---|
| `normal` | Serve |
| `engine_recovering` | 503 `engine_recovering`, `/ready` 503, `transport.recovering`. Prints `Engine failed · …`; returning to `normal` prints `Engine restarted` and bumps `transport.restarts` (backend.py) |
| `engine_failed` | 500 `engine_failed` with Splash's crash-loop message, `transport.stopped` (backend.py) |
| `queue_full` | 503 `frontend_overloaded` with `Retry-After: 1` (529 for `/v1/systemone`), in the path's API format (errors.py dialects). `--queue-size` is also enforced for real, and a connection past `--queue-size` + 64 slots gets 1.3.0's canned 503 before its request is read (server/connections.py) |
| `capacity_exhausted` | 400 `capacity_exhausted` after admission; `metrics.capacity_failures` increments |
| `resource_timeout` | 503 `resource_timeout` (Engine.cpp, retryable) |
| `fail_midstream` | The stream fails halfway with 503 `runtime_unavailable`: an SSE error plus `[DONE]`, `response.failed`, or an Anthropic `error` event |
| `kv_write_budget` | 503 `kv_write_budget` with `Retry-After: 3600`: a long request's KV would go to the SSD cache, whose daily write budget is spent (Engine.cpp, 1.4.0). The server sends an error's own Retry-After, as server.py does |
| `kv_disk_quota` | 400 `kv_disk_quota`: the SSD cache cannot hold the request's KV now |
| `kv_unreadable` | 503 `kv_unreadable`: spilled KV could not be read back; a retry recomputes |
| `request_quarantined` | 400 `request_quarantined`: the request was running at two engine failures in a row (supervision.py, 1.6.0) |
| `bounded` | A reply ends at LENGTH short of `max_tokens`, at the engine's own bound; Messages reports `model_context_window_exceeded` |

## Environment variables

Engine (`serve`). Each `FakeConfig` field can also be changed live through `/_fake/mode`.

| Variable | Default | Meaning |
|---|---|---|
| `SPLASH_GUI_FAKE_DATA` | `$TMPDIR/splash-gui-fake-data` | Stands in for `~/Library/Application Support/Splash` (selection links, runtime locks, default persistent-cache dir) |
| `FAKE_SPLASH_TOKS` | 200 | Decode tokens/s |
| `FAKE_SPLASH_PREFILL_TPS` | 4000 | Prefill tokens/s |
| `FAKE_SPLASH_LOAD_SECONDS` | 0.2 | Time before `Weights loaded in N s.` |
| `FAKE_SPLASH_START_DELAY` | 0 | Extra warmup before Ready (slow start) |
| `FAKE_SPLASH_LISTEN_EARLY` | 0 | Listen before Ready so `/ready` answers 503 (the real server refuses connections instead) |
| `FAKE_SPLASH_MODE` | normal | Initial mode |
| `FAKE_SPLASH_MEMORY_PRESSURE` | normal | `normal`, `warning` or `critical` (critical makes `/ready` 503) |
| `FAKE_SPLASH_THERMAL_STATE` | nominal | `/status.thermal_state`: `nominal`, `fair`, `serious` or `critical` (readiness ignores it, as since 1.3.1) |
| `FAKE_SPLASH_FAIL_STARTUP` | — | `budget` (memory budget refusal with the breakdown), `context` (`--max-context` beyond the plan), `crash`, `configuration` (an `--expert-memory` below its smallest store, refused before the weights load, as `[resource_assembly/configuration]`) or `unprepared` (`Error · … names no model Splash prepared`, the server failing to hold the model's assembly). All exit 1 |
| `FAKE_SPLASH_EXPERT_STORE_SHRUNK` | 0 | `1`: the elastic expert store gave chunks back (`streamed_experts.chunks` below `cap_chunks`, 1.6.0); also the `expert_store_shrunk` config field |
| `FAKE_SPLASH_MEMORY_CLAIMS` | 0 | Requests waiting for memory on the ledger (`memory_governor.claims.waiting`, 1.6.0); also `memory_claims_waiting` |
| `FAKE_SPLASH_LOAD_AGAIN` | 0 | `1` prints `Weights loaded again in N s.`, as a start whose streamed stores change after the first plan does |
| `FAKE_SPLASH_KV_SPILL_TOKENS` | from the plan | A Qwen3.8-Flash-Next target's requests longer than this keep their KV on the SSD cache (`kv_spill`, `active_requests[].kv_mode`) |
| `FAKE_SPLASH_PHYSICAL_MEMORY` | 64G | Drives the memory plan. `--max-memory 8G` produces a real budget refusal |
| `FAKE_SPLASH_AUTO_CONTEXT` | from the plan | Caps the automatic context |
| `FAKE_SPLASH_HOST_AVAILABLE` | 40G | `/status.memory_governor` host memory |
| `FAKE_SPLASH_VOLUME_AVAILABLE` / `FAKE_SPLASH_VOLUME_SIZE` | 200G / 994G | The SSD cache's volume (DiskSpace.cpp): the automatic tier's limit is at most a quarter of the free space above the floor it keeps (10 GiB, or 5% of a small volume), a size's all of it, and the automatic tier turns off (`SSD cache off: … is too little …`) where that holds less than two states and 1 GiB. A Qwen3.8-Flash-Next target's context also follows it |
| `FAKE_SPLASH_WRITES_GATED` | no | `/status.disk.writes_gated`: `no`, `budget` or `closed` (a used-up `--max-cache-disk-writes` budget reports `budget` on its own) |
| `FAKE_SPLASH_TEMPLATE` | patched | Chat template outcome: `native`, `patched` or `unsupported` (unsupported rejects later system messages) |
| `FAKE_SPLASH_TEXT` / `FAKE_SPLASH_REPLY_TOKENS` | — | Fixed reply text, or an exact number of reply tokens |
| `FAKE_SPLASH_REASONING` | auto | `auto` (reasoning unless effort is `none`), `always` or `never` |
| `FAKE_SPLASH_KEEPALIVE_SECONDS` | 2.0 | SSE keepalive interval (`SSE_KEEPALIVE_SECONDS`) |
| `FAKE_SPLASH_FLUSH_SECONDS` | 0.5 | Persistent-cache flush time on a clean stop |
| `FAKE_SPLASH_IDLE_RELEASE_SECONDS` / `FAKE_SPLASH_RESTORE_SECONDS` | 600 / 0.3 | Idle weight release and restore; `--idle-release DURATION\|off` overrides the first, and `/status` `weights` reports both |
| `FAKE_SPLASH_CRASH_CODE` | 1 | Default exit status for `/_fake/crash` |
| `FAKE_SPLASH_SKIP_INSTALL` | — | `1` skips the installer step of `serve` |
| `FAKE_SPLASH_DEVICE_CHECK` | — | `fail` makes the launcher's device check refuse the Mac before any download (exit 1, the engine's message) |

Installer (`install/models.py`, and the install step of `serve`):

| Variable | Default | Meaning |
|---|---|---|
| `HF_HUB_CACHE` | `$SPLASH_GUI_FAKE_DATA/hub` | Where `models--owner--repo/{blobs,snapshots,refs}` are written |
| `FAKE_SPLASH_DL_BPS` | 64M | Download rate in bytes/s (`.incomplete` blobs grow at this rate) |
| `FAKE_SPLASH_DL_HUB` | — | Unset: huggingface_hub 1.28 partials, as Splash 1.2.0 to 1.5.0 bundle (`blobs/<hash>.<uuid8>.incomplete`, a new file per run, deleted on a handled error, never resumed; from 1.5.0 the next download from the repository removes it). `legacy`: older hubs (`blobs/<hash>.incomplete`, appended to by the next run) |
| `FAKE_SPLASH_DL_SHARD_BYTES`, `_SHARDS`, `_DRAFT_BYTES`, `_VISION_BYTES` | 2M, 2, 1M, 512K | File sizes |
| `FAKE_SPLASH_DL_COMMIT_SALT` | — | Changes every resolved commit, so `prepare` reports "moved from … to …" (simulates updates). The first weight file changes too, so an update fetches one file; if that fails, the old commit is kept with `Warning: keeping the installed …` and `prepare` still exits 0 (upstream.py `_keeping_installation`) |
| `FAKE_SPLASH_DL_FAIL` | — | `gated` (401 unless `HF_TOKEN` is set), `network` (Hub unreachable), `network_mid`, `disk_full` (ENOSPC mid-download), `no_room` (refused before it starts for want of disk space, 1.6.0), `incompatible` |
| `FAKE_SPLASH_DL_FAIL_AFTER` | half of the first weight file | Bytes written before `network_mid` or `disk_full` |
| `FAKE_SPLASH_VERIFY_FAIL` | unset | Any value: `models.py verify` refuses the assembly (`source content hash mismatch`), so a download's auto-verify fails |
| `FAKE_SPLASH_INSPECT_SECONDS` | 0 | Time the compatibility helper spends on one GGUF variant's header (`install/upstream.py` `_gguf_target`): `0.3`, or `0.3,UD-Q4_K_M=1` to slow one variant down |

Fake Hub (`hub.py`, started by `launch.sh fake` and the `fake_hub` test fixtures):

| Variable | Default | Meaning |
|---|---|---|
| `FAKE_HUB_CDN_BPS` | unthrottled | Rate of its fake CDN, bytes/s (also `FakeHub.cdn_bps`). `HEAD …/resolve/…` of an LFS file answers `302` to the CDN with `X-Linked-Etag`, `X-Linked-Size`, `X-Repo-Commit` and `X-Xet-Hash`, as the real Hub does; the CDN serves `Range: bytes=N-` as `206`, ignores `If-Range` (like the real xet-bridge) and answers `403` without a signature. Every request is in `FakeHub.requests`. The manager's Range downloads use this; the fake installer reads no network at all |

To watch a load that (re)installs in the UI (`EngineView.install`),
make the files big and slow, then install a model and change its commit so the next
load fetches again, e.g. `FAKE_SPLASH_DL_SHARD_BYTES=2G FAKE_SPLASH_DL_BPS=50M make dev
FAKE=1 PORT=8124`, download a model, then restart with `FAKE_SPLASH_DL_COMMIT_SALT=1`
and load it: `serve` prints `Fetching 1 file(s), … GB, from REPO@REV; cached files are
reused.` and writes a growing `<hash>.<uuid8>.incomplete`.

Support comes from the repository name: `*35B-A3B*` is Qwen3.6-35B-A3B,
`*27B*` is Qwen3.8-27B, and anything else is refused as incompatible with
the engine model-check's wording. `prepare` starts each unfinished file again
in a new partial blob, as huggingface_hub 1.28 does (`FAKE_SPLASH_DL_HUB=legacy`
resumes `<hash>.incomplete` instead).
SIGINT exits 130. SIGTERM keeps its default action, as in the real installer,
which only unblocks the signal, so the process ends at once and the partial
blob stays.

## Known simplifications

- The tokenizer is one token per whitespace-led word piece, and the chat template is a fixed ChatML rendering. Token counts are plausible, not Qwen's.
- Images and PDFs are accepted and counted as placeholders. Nothing is decoded.
- Tool calls happen when `tool_choice` forces them, or when the last user message names the tool. Arguments fill the required parameters.
- Structured output (`response_format`) returns a JSON object built from the schema's required properties. There is no grammar engine.
- `/status` values are invented but internally consistent. Every field name comes from Status.cpp, backend.py, frontend.py and server.py.
- The Neural Engine FFN split (1.3.0) uses the share, least chunk (524 rows) and memory (219 MiB) the real engine set up for the 27B on an M5 Pro: a 27B target reports `ane_ffn.state` `split` and counts a split command per prefill chunk of 524 rows or more; the 35B MoE and `--disable-ane` report `off` with the engine's reasons. It never calibrates, stops or reruns.
- The agent subcommands (`splash claude`, and the rest) read `/v1/models` and print the banner, then a JSON line describing what they would run. They exec nothing.
- Splash packages (`incoai/*-Splash`) are refused by name, with Splash's message (1.3.1 on) naming the MLX model to serve instead; the real installer reads the package's `manifest.json`.
- A GGUF is refused as unquantized by its name (`-BF16`, `-F16` or `-F32`), as 1.3.2's header check would; UD-Q8_K_XL loads. Safetensors checkpoints follow 1.3.2's quantization rules (MLX affine, mxfp4 and nvfp4; Model Optimizer and compressed-tensors NVFP4 or FP8) without checking which modules each covers.
- Per-request log lines (`Started ·`, `Done ·`, `Cancelled ·`, `Error · code`) come from the copied `diagnostics.print_request` and cover generation requests; judgments and System One requests log none. Each request's speculative decoding is invented (about 2.4 tokens a cycle) and reported in its `timings`, `metrics.speculation` and `/status.metrics`.
- `POST /v1/memory/release` releases the weights while no request is in service or restoring (200), and answers 409 `engine_busy` otherwise; the next request restores them, with `/status.weights.restoring` true meanwhile.
- The streamed stores (1.4.0) use invented sizes: a 35B-A3B's routed experts are 17,920 MiB over 40 layers (448 MiB the smallest store), Flash-Next's 30,000 MiB over 48, and its PLE table 28.8 GB (64 MiB the smallest row cache). Auto streams Flash-Next's table and experts and loads a 35B-A3B's whole; a size streams them. The startup lines, refusals and `--verify-rows` line follow RuntimeResources.mm, with the model's family as its name.
- Flint and Ornith-1.5-122B (1.4.1) use invented weights and states (Flint 23,300 MiB with a 770 MiB draft, Ornith 74,000 MiB with 1,780 MiB) and their real KV geometry. Flint's `kv.window` reports its window's pages, the blocks cached states pin and the window units blocks hold (1.8.0's shape); it decides itself whether to reason (a last user message of four words or more), follows a thinking budget from 1.8.0, and refuses a `--max-context` past 262,144 as the engine's argument check does.
- `cache_salt` keys the fake's prefix cache, so a salted request shares cached prompts only with requests of the same salt. Deduplicated KV tokens are always 0.
- Inkling-2-Mini (1.7.3) has invented weights and states (25,000 MiB with a 990 MiB draft) and its real KV geometry: 48 applications of 8 KV heads over 128, 40 of them sliding over 1,023 tokens, served up to 1,010,000 tokens. Like Flint it decides itself when to reason; from 1.8.0 a thinking budget caps it. Its state is 1,916,928 bytes, and its vision input is counted as a placeholder.
- Reused cached state (1.7.3) reports `prefix_tokens`, `state_source` (`memory` or `disk`) and `lost_state`, and the SSD cache reports its split reads and its hourly and daily write totals; `disk.off_reason` is worded for a volume with too little room. `--recalibrate-ane` accepts a dense model only and changes nothing.
- Qwen4-35B-A3B (1.8.0) has invented weights (21,000 MiB with a 760 MiB draft) and its real KV geometry (10 full-attention layers of 2 KV heads over 256). It is served as Flash-Next is (block-sparse KV that can spill to the SSD cache, streamed experts, an 11.5 GB PLE table), up to its native 1,048,576 tokens without YaRN; the other Qwen families stop at 1,010,000. `--kv-format nvfp4` loads only for it, and any other family's start is refused with the engine's words. Its default activations are BF16, as Inkling's are; `identity.cache.activations` reports what runs.
- 1.8.0's other options parse and reach `/status` where they show: `--weights`, `--ple-file-cache`, `--cache-history-spacing`, `--strict-thinking` and `--loop-adapter` change nothing else, and `--draft-revision` is accepted but the fake Hub keeps one revision of each draft. `--shutdown-timeout` drains as the real server does: the first SIGINT prints `Stopping · running requests get up to N s to finish…`, answers new and waiting requests with 503 `server_shutdown`, and lets running ones finish; `0` stops at once.
- Usage reports `reuse_end` and `reuse_end_tokens` (`nothing_matched` or `prefix_end`), and `/status` the new cache, disk, admission, budget and request counters with plausible values; `kv.window` has 1.8.0's shape, without `--kv-window-trim`'s Full and Slim pages. The fake upstream skips MTP heads and importance matrices (1.7.6) but still selects GGUFs as 1.6.0 did otherwise.
- Muse-Glimmer-1.5-30B (1.9.0) has invented weights (18,000 MiB with a 900 MiB draft) and its real KV geometry: 52 layers of 2 KV heads over 128, 39 of them sliding over 2,048 tokens, served up to its native 1,048,576 tokens without YaRN. It is dense (the Neural Engine split applies), its activations default to BF16, its lane state is 47 MiB, and `/v1/models` lists low, medium, high and xhigh efforts. `families.py` is a derived copy for it: the real one imports the video module and the GGUF projector constants, which the fake leaves out.
- 1.8.1 to 1.9.0's options parse as Splash's do: `--gpu-share` (and `POST /v1/gpu-share`, which changes it while serving and shows in `/status` `gpu_share`), `--decode-gap` (`scheduler.decode_gap_target_ms`), up to 64 `--max-concurrent-requests`, an auto `--queue-size` (twice the lanes, at least 32) and three-way `--ple-file-cache` and `--strict-thinking`. `/status` has 1.9.0's new fields (`gpu_share`, `memory_plan.budget.typical_requests`, `context_bounds.asked`, `images.pixels_requested`, `warmup.prepared_steps`, `step_residual_ms`, `scheduler.prefill_unit_causes`, the streamed table's stages and file cache) with plausible values.
