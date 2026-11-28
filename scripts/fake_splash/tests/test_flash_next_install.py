"""The install side of Qwen3.8-Flash-Next as Splash 1.4.0 has it: a third family that
loads from a GGUF only, split GGUFs installed from a folder named after their variant,
`select_gguf` answering with a list of files, and a family without a released draft."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from test_installer import install, repo_dir

from harness import PKG

sys.path.insert(0, str(PKG))

from install import families, hub, models, signatures, upstream

FLASH = "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF"
PARTS = [f"Q2_0/Qwen3.8-Flash-Next-GSQ-RCO-Q2_0-0000{k}-of-00002.gguf" for k in (1, 2)]


def test_a_split_variant_installs_its_parts_side_by_side(tmp_path):
    code, out, err = install(tmp_path, "--model", f"{FLASH}:Q2_0", "prepare")
    assert code == 0, err
    assert f"Selected 2 split files {PARTS[0]} ... from {FLASH}." in out
    assert (
        f"Installing {FLASH}:Q2_0 as Qwen3.8-Flash-Next (gguf); draft incoai/Qwen3.8-Flash-Next-DFlash2; "
        "vision enabled." in out
    )
    folder = repo_dir(tmp_path, FLASH)
    snapshot = folder / "snapshots" / (folder / "refs" / "main").read_text()
    assert all((snapshot / name).is_symlink() for name in PARTS)
    link = tmp_path / "links" / "ISTA-DASLab" / "Qwen3.8-Flash-Next-GSQ-RCO-GGUF:Q2_0"
    record = json.loads((link / "model.json").read_text())
    assert record["family"] == "Qwen3.8-Flash-Next" and record["target_format"] == "gguf"
    assert {name for name in record["files"] if name.startswith("target/")} == {
        "target/" + Path(name).name for name in PARTS
    }
    assert record["sources"]["draft"]["repo"] == "incoai/Qwen3.8-Flash-Next-DFlash2"


def test_flash_next_installs_from_an_mlx_checkpoint_too(tmp_path):
    """1.7.1 loads Flash-Next from an MLX checkpoint as well as a GGUF; before, the
    family refused every safetensors target."""
    code, _out, err = install(tmp_path, "--model", "rapid-mlx/Qwen3.8-Flash-Next-4bit", "prepare")
    assert code == 0, err
    record = json.loads((tmp_path / "links" / "rapid-mlx" / "Qwen3.8-Flash-Next-4bit" / "model.json").read_text())
    assert record["family"] == "Qwen3.8-Flash-Next" and record["target_format"] == "mlx-affine"
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"text_config": signatures.text_config(families.named("Qwen3.8-Flash-Next"))}))
    assert upstream.check_model("gguf", "none", config).name == "Qwen3.8-Flash-Next"
    assert upstream.check_model("mlx-affine", "none", config).name == "Qwen3.8-Flash-Next"


def test_select_gguf_answers_with_a_list_and_falls_back_to_a_variant_folder():
    files = ["mmproj-BF16.gguf", *PARTS, "IQ2_XS/M-IQ2_XS-00001-of-00002.gguf"]
    assert upstream.select_gguf(files, "Q2_0") == (PARTS, False)
    assert upstream.select_gguf(["M-Q4_K_M.gguf", "M-Q8_0.gguf"], "Q8_0") == (["M-Q8_0.gguf"], False)
    with pytest.raises(models.ModelError, match=r"the split GGUF in IQ2_XS/ is incomplete"):
        upstream.select_gguf(files, "IQ2_XS")
    with pytest.raises(
        models.ModelError,
        match=r"select a GGUF with OWNER/REPO:VARIANT \(GGUF targets: Q2_0 \(split, 2 parts\)\)",
    ):
        upstream.select_gguf(files, None)
    # 1.6.0: the folder named VARIANT comes before a root file whose name only ends
    # in -VARIANT, an MTP head too; without :VARIANT the root's only name is taken.
    head = "mtp-Qwen3.8-Flash-Next-Q8_0.gguf"
    q8 = [f"Q8_0/Qwen3.8-Flash-Next-Q8_0-0000{k}-of-00002.gguf" for k in (1, 2)]
    assert upstream.select_gguf([head, *q8], "Q8_0") == (q8, False)
    assert upstream.select_gguf([head, *q8], None) == ([head], False)
    # 1.6.0: a split GGUF's parts at a repository's root are one target, and a whole
    # file of the same name comes first.
    root = [f"M-Q4_K_M-0000{k}-of-00002.gguf" for k in (1, 2)]
    assert upstream.select_gguf(root, None) == (root, False)
    assert upstream.select_gguf([*root, "M-Q8_0.gguf"], "Q4_K_M") == (root, False)
    assert upstream.select_gguf([*root, "M-Q4_K_M.gguf"], "Q4_K_M") == (["M-Q4_K_M.gguf"], False)
    with pytest.raises(models.ModelError, match=r"the split GGUF M-Q4_K_M is incomplete"):
        upstream.select_gguf(root[:1], None)


def test_a_named_draft_replaces_the_family_s():
    # Every family has a released draft from 1.6.0 (families.py); --draft-model
    # still names another.
    family = families.named("Qwen3.8-Flash-Next")
    assert family.draft_repo == "incoai/Qwen3.8-Flash-Next-DFlash2"
    named = models.Selection.of(Path("/nowhere"), f"{FLASH}:Q2_0", draft_model="me/Draft")
    assert models.draft_repo(named, family).name == "me/Draft"


def test_the_draft_signature_and_local_files(tmp_path):
    flash = families.named("Qwen3.8-Flash-Next")
    assert signatures.draft_config(flash)["intermediate_size"] == 7680
    part = tmp_path / "part.gguf"
    part.write_bytes(b"GGUF")
    repo = hub.Repository.local_files("local", {"Q2_0/part.gguf": part})
    assert repo.revision is None and repo.files == {"Q2_0/part.gguf"}
    with repo.open("Q2_0/part.gguf") as stream:
        assert stream.read() == b"GGUF"
    assert repo.file("Q2_0/part.gguf") == part
