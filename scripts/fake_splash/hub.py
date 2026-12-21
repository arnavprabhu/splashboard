"""A deterministic local stand-in for the Hugging Face HTTP API.

Two clients speak to it, and both are real code paths:

  * the manager's own `HfClient` (`splash_gui/models/hf.py`), pointed at it
    with the `hf.endpoint` setting — search, `repo_info`, the model card;
  * the engine-side `install/hub.py` used by the compatibility helper
    `splash_gui/helpers/inspect_model.py`, pointed at it with `HF_ENDPOINT`.

Every fixture repository's file set comes from the fake installer's own
`models.target_repo` / `models.draft_repo`, so what the Hub advertises is
exactly what `install/models.py prepare` downloads and what `install/upstream.py`
screens. Nothing here reaches the network.

Large-file downloads take the real Hub's shape: `HEAD …/resolve/REV/FILE` for
an LFS file answers `302` with `X-Repo-Commit`, `X-Linked-Etag` (the sha256),
`X-Linked-Size`, `X-Xet-Hash` and a `Location` on a second server, the fake CDN
(`cdn_url`, another port, so a different host for the token rule). The CDN serves
`/xet-bridge/REPO/XETHASH?Expires=…&Signature=…` with `Range: bytes=N-` → `206` and
`Content-Range`, ignores `If-Range` (as the real xet-bridge does), answers `403`
without a signature, and streams at `cdn_bps` (env `FAKE_HUB_CDN_BPS`, default
unthrottled). Every request to either server is recorded in `requests`.

Usage from a test:

    with FakeHub() as hub:
        state.settings.set_global({"hf": {"endpoint": hub.url}})
        ...
    # or, for the engine-side helper:
    env["HF_ENDPOINT"] = hub.url
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).parent / "pkg"))

from install import models, signatures

# Fixture repositories. The name decides the fake architecture
# (`models.family_of`), so each one exercises a different compatibility outcome.
MLX_35B = "mlx-community/Qwen3.6-35B-A3B-4bit"
MLX_27B = "mlx-community/Qwen3.8-27B-4bit"
GGUF_35B = "unsloth/Qwen3.6-35B-A3B-GGUF"
GGUF_27B = "prism-ml/Ternary-Bonsai-2-27B-gguf"
# A GGUF repository that publishes no vision projector, so the "Compatible —
# text only" path and the language-only guard can both be exercised.
GGUF_NO_VISION = "unsloth/Qwen3.6-35B-A3B-GGUF-textonly"
MLX_8BIT = "mlx-community/Qwen3.6-35B-A3B-8bit"
# A quantization Splash has no kernels for (affine 7-bit), refused by its model-check.
MLX_7BIT = "mlx-community/Qwen3.6-35B-A3B-7bit"
# A Splash package, which Splash refuses with the MLX model to serve instead.
LEGACY = "incoai/Qwen3.6-35B-A3B-Splash"
# The two repositories the acceptance checklist searches for.
ACCEPT_8BIT = "mlx-community/Qwen3.8-27B-8bit"
ACCEPT_GGUF = "unsloth/Qwen3.8-27B-GGUF"
# NVFP4 safetensors checkpoints Splash loads: NVIDIA's Model Optimizer one
# (in the curated catalog) and unsloth's compressed-tensors one. The real Hub tags
# them `modelopt` and `compressed-tensors`, not `mlx`.
MODELOPT_27B = "nvidia/Qwen3.8-27B-NVFP4"
COMPRESSED_35B = "unsloth/Qwen3.6-35B-A3B-NVFP4"
CHECKPOINT_TAGS = {MODELOPT_27B: "modelopt", COMPRESSED_35B: "compressed-tensors"}
# Qwen3.8-Flash-Next, every GGUF of it split into a folder per variant:
# ISTA-DASLab's (Q2_0/ and IQ2_XS/, two parts each) and unsloth's, which also keeps
# an MTP head at its root that Splash takes for :Q8_0 before the Q8_0/ folder. An
# MLX conversion of it, which loads from 1.7.1.
FLASH_NEXT_GGUF = "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF"
FLASH_NEXT_UNSLOTH = "unsloth/Qwen3.8-Flash-Next-GGUF"
FLASH_NEXT_MLX = "rapid-mlx/Qwen3.8-Flash-Next-4bit"
# Splash 1.4.1's new models. Flint has no vision tower, so its repository holds no
# projector; RecursiveSI's own release is plain BF16 safetensors, which Splash
# refuses, and from 1.7.1 a quantized MLX conversion of it loads. Ornith-1.5-122B
# (the Qwen3.5-122B-A10B family) loads from a GGUF, its UD-Q4_K_XL split into a
# folder as on the Hub, or from its MLX conversion.
# ISTA-DASLab's Coder release of Flash-Next keeps 256 of its 512 experts.
FLINT_GGUF = "unsloth/flint-GGUF"
FLINT_SAFETENSORS = "RecursiveSI/flint"
ORNITH_GGUF = "unsloth/Ornith-1.5-122B-GGUF"
ORNITH_MLX = "ornith-ai/Ornith-1.5-122B-MLX-4bit"
FLASH_NEXT_CODER = "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-Coder-GGUF"
MUSE_GGUF = "meta-models/Muse-Glimmer-1.5-30B-GGUF"
# The variant the fake installer publishes for each GGUF repository it serves.
INSTALLED_VARIANT = {
    FLASH_NEXT_GGUF: "Q2_0",
    FLASH_NEXT_UNSLOTH: "UD-Q2_K_XL",
    FLINT_GGUF: "UD-Q4_K_XL",
    ORNITH_GGUF: "UD-Q4_K_XL",
    FLASH_NEXT_CODER: "IQ1_M",
    # 1.9.0: its publisher's GGUF of Muse-Glimmer-1.5-30B, the variant Splash suggests.
    MUSE_GGUF: "INT4-Q4_K",
}

_ROUTE_LOCK = threading.Lock()

CARD = "# Fixture model\n\nA local stand-in, served by scripts/fake_splash/hub.py.\n"


def repository(repo_id: str, revision: str | None = None) -> tuple[models.RemoteRepo, dict, dict]:
    """(repo, files by name, config.json) for a fixture repository.

    The synthetic config carries the family's real architecture rather than the
    fake tensor bytes, because that is what the engine's model-check screens and
    what `install/upstream.py` reads before any weights exist.
    """
    family = models.family_of(repo_id)
    if not family:
        raise ValueError("unknown fixture repository")
    gguf = "GGUF" in repo_id or repo_id.endswith("-gguf")
    model = f"{repo_id}:{INSTALLED_VARIANT.get(repo_id, 'UD-Q4_K_M')}" if gguf else repo_id
    selection = models.Selection.of(
        models.paths.MODELS,
        model,
        revision=revision,
        language_only="textonly" in repo_id,
    )
    with contextlib.redirect_stdout(io.StringIO()):
        if "DFlash2" in repo_id:
            repo = models.draft_repo(selection, family)
        else:
            repo, _, _, _ = models.target_repo(selection, family)
    if repo_id == ACCEPT_GGUF:
        repo.files += more_variants(repo)
    elif repo_id in (FLASH_NEXT_GGUF, FLASH_NEXT_UNSLOTH):
        repo.files += more_folders(repo, repo_id)
    elif repo_id == ORNITH_GGUF:
        repo.files += ornith_roots(repo)
    files = {f.name: f for f in repo.files}
    config: dict[str, Any] = {
        "text_config": signatures.text_config(family),
        "quantization": {"bits": 4, "group_size": 64, "mode": "affine"},
    }
    if family.name in signatures.FLAT:
        # Flint's config.json holds its text model's keys at the top level.
        config = {**signatures.text_config(family), "quantization": config["quantization"]}
    if bits := re.search(r"(\d)bit", repo_id):
        # 8-bit loads; 7-bit is one Splash's model-check refuses.
        config["quantization"]["bits"] = int(bits.group(1))
    if repo_id == FLINT_SAFETENSORS:
        # RecursiveSI's release is BF16 safetensors, no quantization, which Splash
        # loads as 16-bit weights from 1.9.0 (refused before).
        del config["quantization"]
    if repo_id == MODELOPT_27B:
        del config["quantization"]
        config["quantization_config"] = {
            "quant_method": "modelopt",
            "quant_algo": "MIXED_PRECISION",
            "quantized_layers": {
                "model.language_model.layers.0.linear_attn.in_proj_qkv": {"quant_algo": "FP8"},
                "model.language_model.layers.0.mlp.down_proj": {"quant_algo": "NVFP4", "group_size": 16},
            },
        }
    elif repo_id == COMPRESSED_35B:
        del config["quantization"]
        config["quantization_config"] = {
            "quant_method": "compressed-tensors",
            "format": "nvfp4-pack-quantized",
            "config_groups": {
                "group_0": {
                    "targets": ["Linear"],
                    "weights": {"type": "float", "num_bits": 4, "strategy": "tensor_group", "group_size": 16},
                }
            },
        }
    return repo, files, config


# The real unsloth/Qwen3.8-27B-GGUF lists 25 root GGUFs (2026-10-07). Its fixture
# lists some of them, sized in proportion to UD-Q4_K_M (the installer's own file),
# so the recommended pick, the refusal of the whole-BF16 model (UD-Q8_K_XL loads
# since Splash 1.3.2; the imatrix file is no variant from 1.7.6) and the order the compatibility check reports
# them in can be tested. Only UD-Q4_K_M downloads.
MORE_VARIANTS = {
    "UD-IQ2_XXS": 7_266_070_528,
    "UD-Q2_K_XL": 9_828_981_664,
    "Q4_0": 16_056_478_688,
    "UD-Q4_K_XL": 17_559_178_144,
    "Q8_0": 29_047_086_048,
    "UD-Q8_K_XL": 31_457_991_680,
    "BF16": 53_800_000_000,
}
Q4_K_M_BYTES = 16_464_440_224


def more_variants(repo: models.RemoteRepo) -> list[models.RemoteFile]:
    base = next(f for f in repo.files if f.name.endswith("-UD-Q4_K_M.gguf"))
    stem = base.name.removesuffix("-UD-Q4_K_M.gguf")
    files = [
        models.RemoteFile(
            f"{stem}-{name}.gguf",
            max(1, base.size * size // Q4_K_M_BYTES),
            True,
            base.header,
            base.seed + name.encode(),
        )
        for name, size in MORE_VARIANTS.items()
    ]
    files.append(models.RemoteFile("imatrix_unsloth.gguf", 4096, True, b"GGUF", b"imatrix"))
    return files


def more_folders(repo: models.RemoteRepo, repo_id: str) -> list[models.RemoteFile]:
    """The Flash-Next repositories' other variant folders, sized like the installer's
    own parts (IQ2_XS a little larger than Q2_0, as on the Hub), and unsloth's root
    MTP head. Only the installer's variant downloads."""
    base = [f for f in repo.files if "/" in f.name]
    stem = re.sub(r"-gguf$", "", repo_id.split("/", 1)[1], flags=re.I)

    def folder(variant: str, parts: int, scale: int) -> list[models.RemoteFile]:
        return [
            models.RemoteFile(
                f"{variant}/{stem}-{variant}-{k:05d}-of-{parts:05d}.gguf",
                base[0].size * scale // 100,
                True,
                base[0].header,
                base[0].seed + f"{variant}/{k}".encode(),
            )
            for k in range(1, parts + 1)
        ]

    if repo_id == FLASH_NEXT_GGUF:
        return folder("IQ2_XS", 2, 103)
    head = models.RemoteFile(f"mtp-{stem}-Q8_0.gguf", 4096, True, base[0].header, b"mtp")
    return [*folder("Q8_0", 3, 120), head]


def ornith_roots(repo: models.RemoteRepo) -> list[models.RemoteFile]:
    """unsloth/Ornith-1.5-122B-GGUF keeps its smaller variants at the root and its
    larger ones split into folders (Hub, 2026-10-26); the fixture adds one root
    variant, UD-Q2_K_XL, a little over half the size of UD-Q4_K_XL."""
    base = next(f for f in repo.files if "/" in f.name)
    parts = sum(1 for f in repo.files if "/" in f.name)
    return [
        models.RemoteFile(
            "Ornith-1.5-122B-UD-Q2_K_XL.gguf", base.size * parts * 56 // 100, True, base.header, b"ornith-q2"
        )
    ]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:
        pass

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: object, status: int = 200) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json")

    def do_HEAD(self) -> None:
        path = unquote(urlsplit(self.path).path)
        hub: FakeHub = self.server.hub  # type: ignore[attr-defined]
        hub.record("hub", self)
        try:
            with _ROUTE_LOCK:
                if "/resolve/" not in path:
                    raise KeyError(path)
                name, revision, filename = self._resolve(path)
                self._head(hub, name, revision, filename)
        except (ValueError, KeyError):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def _head(self, hub: FakeHub, name: str, revision: str, filename: str) -> None:
        """huggingface_hub's `get_hf_file_metadata` reads these headers. An LFS file
        redirects to the CDN, as an Xet-backed file on the real Hub does."""
        repo, files, _ = repository(name, revision)
        remote = files.get(filename)
        if remote is None or not remote.lfs:
            body, _ = self._body(name, revision, filename)
            oid = hashlib.sha1(f"blob {len(body)}\0".encode() + body, usedforsecurity=False)
            self.send_response(200)
            self.send_header("ETag", f'"{oid.hexdigest()}"')
            self.send_header("X-Repo-Commit", repo.commit)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return
        sha = remote.blob
        xet = hashlib.sha256(b"xet:" + sha.encode()).hexdigest()
        hub.cdn_files[xet] = remote
        hub.cdn_commits[xet] = repo.commit
        expires = int(time.time()) + 3600
        signature = hashlib.sha256(f"{xet}{expires}".encode()).hexdigest()[:32]
        self.send_response(302)
        self.send_header(
            "Location",
            f"{hub.cdn_url}/xet-bridge/{name}/{xet}?Expires={expires}&Signature={signature}",
        )
        self.send_header("X-Repo-Commit", repo.commit)
        self.send_header("X-Linked-Etag", f'"{sha}"')
        self.send_header("X-Linked-Size", str(remote.size))
        self.send_header("X-Xet-Hash", xet)
        self.send_header("ETag", f'W/"{hashlib.sha1(sha.encode(), usedforsecurity=False).hexdigest()}"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path = unquote(urlsplit(self.path).path)
        self.server.hub.record("hub", self)  # type: ignore[attr-defined]
        try:
            # The fake installer's selection code swaps sys.stdout and shares
            # module state, so concurrent requests (the catalog fetches every
            # repository at once) are answered one at a time.
            with _ROUTE_LOCK:
                self._route(path)
        except (ValueError, KeyError):
            self._json({"error": "Repository Not Found"}, 404)

    def _route(self, path: str) -> None:
        if path == "/api/models":
            self._json([self._search_entry(name) for name in _catalog()])
        elif path.startswith("/api/models/") and "/tree/" in path:
            self._tree(path.removeprefix("/api/models/"))
        elif path.startswith("/api/models/"):
            self._repo_info(path.removeprefix("/api/models/"))
        elif "/resolve/" in path:
            name, revision, filename = self._resolve(path)
            self._file(name, revision, filename)
        elif "/raw/" in path:
            name, revision, _ = self._resolve(path.replace("/raw/", "/resolve/"))
            self._file(name, revision, "README.md")
        else:
            self._json({"error": "Not Found"}, 404)

    @staticmethod
    def _search_entry(repo_id: str) -> dict:
        kind = "gguf" if "GGUF" in repo_id or repo_id.endswith("-gguf") else "mlx"
        kinds = ["safetensors", CHECKPOINT_TAGS[repo_id]] if repo_id in CHECKPOINT_TAGS else [kind]
        return {
            "id": repo_id,
            "modelId": repo_id,
            "tags": [*kinds, "license:apache-2.0"],
            "downloads": 1000,
            "likes": 10,
            "lastModified": "2026-10-01T00:00:00.000Z",
        }

    def _tree(self, rest: str) -> None:
        """`GET /api/models/{repo}/tree/{revision}` (what `snapshot_download` lists)."""
        repo_id, _, revision = rest.partition("/tree/")
        repo, _, _ = repository(repo_id, revision or None)
        self._json(
            [
                {
                    "type": "file",
                    "path": remote.name,
                    "size": remote.size,
                    "oid": remote.blob,
                    **(
                        {
                            "lfs": {
                                "oid": remote.blob,
                                "size": remote.size,
                                "pointerSize": 134,
                            }
                        }
                        if remote.lfs
                        else {}
                    ),
                }
                for remote in repo.files
            ]
        )

    def _repo_info(self, rest: str) -> None:
        repo_id, _, revision = rest.partition("/revision/")
        if revision and len(revision) != 40:
            raise ValueError("revision is not a commit")
        repo, _, _ = repository(repo_id, revision or None)
        siblings = []
        for remote in repo.files:
            siblings.append(
                {
                    "rfilename": remote.name,
                    "size": remote.size,
                    "blobId": remote.blob,
                    "lfs": {"size": remote.size, "sha256": remote.blob} if remote.lfs else None,
                }
            )
        if models.SPLASH_PACKAGE.fullmatch(repo_id):
            siblings.append({"rfilename": "manifest.json", "size": 64, "lfs": None})
        self._json(
            {
                "id": repo_id,
                "modelId": repo_id,
                "sha": repo.commit,
                "tags": self._search_entry(repo_id)["tags"],
                "downloads": 1000,
                "likes": 10,
                "lastModified": "2026-10-01T00:00:00.000Z",
                "cardData": {"license": "apache-2.0"},
                "siblings": siblings,
            }
        )

    @staticmethod
    def _resolve(path: str) -> tuple[str, str, str]:
        name, rest = path.lstrip("/").split("/resolve/", 1)
        revision, filename = rest.split("/", 1)
        return name, revision, filename

    def _file(self, name: str, revision: str, filename: str) -> None:
        self._send(200, *self._body(name, revision, filename))

    @staticmethod
    def _body(name: str, revision: str, filename: str) -> tuple[bytes, str]:
        if models.SPLASH_PACKAGE.fullmatch(name):
            if filename != "manifest.json":
                raise KeyError(filename)
            return json.dumps(models.package_manifest(name)).encode(), "application/json"
        _, files, config = repository(name, revision)
        if filename == "config.json":
            return json.dumps(config).encode(), "application/json"
        if filename == "README.md":
            return CARD.encode(), "text/markdown; charset=utf-8"
        if filename in files:
            remote = files[filename]
            return remote.read(0, remote.size), "application/octet-stream"
        raise KeyError(filename)


_RANGE = re.compile(r"^bytes=(\d+)-(\d*)$")


class CdnHandler(BaseHTTPRequestHandler):
    """The fake CDN behind an LFS redirect (the real one is `us.aws.cdn.hf.co`'s
    xet-bridge): byte ranges, no auth, a signed query string."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:
        pass

    def _empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self) -> None:
        """What `huggingface_hub` asks before a xet-bridge GET (size and ETag, no body)."""
        hub: FakeHub = self.server.hub  # type: ignore[attr-defined]
        entry = hub.record("cdn", self)
        parts = urlsplit(self.path)
        remote = hub.cdn_files.get(parts.path.rsplit("/", 1)[-1])
        if "Signature" not in parse_qs(parts.query) or remote is None:
            entry["status"] = 403 if "Signature" not in parse_qs(parts.query) else 404
            self._empty(entry["status"])
            return
        entry["status"] = 200
        xet = parts.path.rsplit("/", 1)[-1]
        self.send_response(200)
        # huggingface_hub follows the Hub's redirect to here and reads the commit from
        # this response, as it does from the Hub's own (a fake CDN must answer the same).
        self.send_header("X-Repo-Commit", hub.cdn_commits.get(xet, ""))
        self.send_header("Content-Length", str(remote.size))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", f'"{xet}"')
        self.end_headers()

    def do_GET(self) -> None:
        hub: FakeHub = self.server.hub  # type: ignore[attr-defined]
        entry = hub.record("cdn", self)
        parts = urlsplit(self.path)
        if "Signature" not in parse_qs(parts.query):
            entry["status"] = 403
            self._empty(403)
            return
        remote = hub.cdn_files.get(parts.path.rsplit("/", 1)[-1])
        if remote is None:
            entry["status"] = 404
            self._empty(404)
            return
        start, end, status = 0, remote.size - 1, 200
        wanted = self.headers.get("Range")
        if wanted and not hub.ignore_range:
            match = _RANGE.match(wanted)
            if match is None or int(match.group(1)) >= remote.size:
                entry["status"] = 416
                self._empty(416)
                return
            start = int(match.group(1))
            end = min(end, int(match.group(2))) if match.group(2) else end
            if hub.max_range_bytes:
                # A server that caps each answer (parallel-stream tests): the rest is asked for again.
                end = min(end, start + hub.max_range_bytes - 1)
            status = 206
        entry["status"] = status
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        # The xet-bridge's ETag is the Xet hash, not the sha256; If-Range is ignored.
        self.send_header("ETag", f'"{parts.path.rsplit("/", 1)[-1]}"')
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{remote.size}")
        self.end_headers()
        offset, began = start, time.monotonic()
        try:
            while offset <= end:
                chunk = remote.read(offset, min(64 << 10, end + 1 - offset))
                self.wfile.write(chunk)
                offset += len(chunk)
                rate = hub.cdn_bps
                if rate:
                    ahead = (offset - start) / rate - (time.monotonic() - began)
                    if ahead > 0:
                        time.sleep(ahead)
        except (BrokenPipeError, ConnectionResetError):
            return
        finally:
            entry["ended"] = time.monotonic()


def _catalog() -> list[str]:
    return [
        MLX_35B,
        MLX_27B,
        GGUF_35B,
        GGUF_27B,
        GGUF_NO_VISION,
        MLX_8BIT,
        MLX_7BIT,
        LEGACY,
        ACCEPT_8BIT,
        ACCEPT_GGUF,
        MODELOPT_27B,
        COMPRESSED_35B,
        FLASH_NEXT_GGUF,
        FLASH_NEXT_UNSLOTH,
        FLASH_NEXT_MLX,
        FLINT_GGUF,
        FLINT_SAFETENSORS,
        ORNITH_GGUF,
        ORNITH_MLX,
        FLASH_NEXT_CODER,
    ]


class FakeHub:
    """A running fake Hub and its CDN. Use as a context manager; `.url` is the
    endpoint, `.requests` every request either server received."""

    def __init__(self) -> None:
        self.cdn_files: dict[str, models.RemoteFile] = {}
        self.cdn_commits: dict[str, str] = {}  # xet hash -> commit it was linked at
        self.cdn_bps = int(os.environ.get("FAKE_HUB_CDN_BPS") or 0)
        # True: the CDN answers every Range request with 200 and the whole file (parallel-stream tests).
        self.ignore_range = False
        # Non-zero: each Range answer carries at most this many bytes (parallel-stream tests).
        self.max_range_bytes = 0
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._servers = [
            ThreadingHTTPServer(("127.0.0.1", 0), Handler),
            ThreadingHTTPServer(("127.0.0.1", 0), CdnHandler),
        ]
        self._threads = []
        for server in self._servers:
            server.hub = self  # type: ignore[attr-defined]
            server.daemon_threads = True
            self._threads.append(threading.Thread(target=server.serve_forever, daemon=True))

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._servers[0].server_address[1]}"

    @property
    def cdn_url(self) -> str:
        return f"http://127.0.0.1:{self._servers[1].server_address[1]}"

    def record(self, host: str, handler: BaseHTTPRequestHandler) -> dict[str, Any]:
        """Note a request; the CDN fills in `status` once it has answered."""
        parts = urlsplit(handler.path)
        entry: dict[str, Any] = {
            "host": host,
            "method": handler.command,
            "path": unquote(parts.path),
            "query": parts.query,
            "headers": {k.lower(): v for k, v in handler.headers.items()},
            "status": None,
            # When the request arrived and when its answer ended (CDN only: the tests
            # check that segments overlapped).
            "started": time.monotonic(),
            "ended": None,
        }
        with self._lock:
            self.requests.append(entry)
        return entry

    def requests_to(self, host: str) -> list[dict[str, Any]]:
        with self._lock:
            return [r for r in self.requests if r["host"] == host]

    def start(self) -> FakeHub:
        for thread in self._threads:
            thread.start()
        return self

    def stop(self) -> None:
        for server, thread in zip(self._servers, self._threads, strict=True):
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def __enter__(self) -> FakeHub:
        return self.start()

    def __exit__(self, *_: object) -> None:
        self.stop()


def serve() -> Iterator[str]:
    with FakeHub() as hub:
        yield hub.url


if __name__ == "__main__":
    with FakeHub() as running:
        print(running.url, flush=True)
        threading.Event().wait()
