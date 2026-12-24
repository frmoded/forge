"""2026-12-24 (drain 1260): the vault notes the music tests read are fixtures of this repo, used through a temporary copy.

The engine writes a `.forge` folder into the vault it reads, so a test that ran on the fixtures themselves would dirty the repo."""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

from tests.music import _helpers

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "vault_notes"


def _notes(root):
  return {str(p.relative_to(root)): p.read_bytes() for v in ("music-theory", "music-core") for p in sorted(Path(root, v).rglob("*")) if p.is_file() and ".forge" not in p.parts}


def test_the_fixtures_are_exactly_the_40_files_named_in_the_notice():
  listed = dict(reversed(line.split("  ", 1)) for line in (FIXTURES / "SHA256SUMS").read_text().splitlines())
  assert len(listed) == 40          # 2026-12-24-1266: 35, and the five Phase 7 rhythms of test_rhythm_world_vocabulary.py
  assert {k: hashlib.sha256(v).hexdigest() for k, v in _notes(FIXTURES).items()} == listed
  assert [line.split("  <- ")[0] for line in (FIXTURES / "NOTICE").read_text().splitlines() if "  <- " in line] == sorted(listed)


def test_no_music_test_reads_a_checkout_in_the_home_folder():
  """2026-12-24-1266: the last 13 did. The generator of the frozen tempo digests may (nobody runs it in a test run)."""
  here = Path(__file__).resolve()
  reads = {str(p.relative_to(here.parent)) for p in here.parent.rglob("*.py") if p != here and "expanduser(" in p.read_text(encoding="utf-8")}
  assert reads == {"m5_corpus.py"}


def test_the_tests_read_a_temporary_copy_with_the_same_bytes():
  root = Path(_helpers.fixture_vaults())
  assert REPO not in root.resolve().parents
  assert root == Path(_helpers.fixture_vaults()), "one copy for the whole run"
  assert _notes(root) == _notes(FIXTURES)


def _resolved(env):
  code = "from tests.music import _helpers as h; print(h._find_vault()); print(h.music_theory_note('forge.toml')); print(h.music_core_note('forge.toml'))"
  clean = {k: v for k, v in os.environ.items() if not (k.startswith("FORGE_MUSIC") and k.endswith("_VAULT_PATH"))}
  return subprocess.run([sys.executable, "-c", code], cwd=REPO, env={**clean, **env}, capture_output=True, text=True, check=True).stdout.split("\n")[:3]


def test_without_an_override_every_lookup_lands_in_the_copy():
  for found in _resolved({}):
    assert "forge-vault-notes-" in found, found


def test_an_override_wins_and_a_vault_without_the_note_falls_back_to_the_copy(tmp_path):
  (tmp_path / "forge.toml").write_text('name = "mine"\n')
  vault, theory, core = _resolved({"FORGE_MUSIC_THEORY_VAULT_PATH": str(tmp_path), "FORGE_MUSIC_CORE_VAULT_PATH": str(tmp_path), "FORGE_MUSIC_VAULT_PATH": str(tmp_path)})
  assert theory == core == str(tmp_path / "forge.toml")
  assert "forge-vault-notes-" in vault, "this folder has no blues progression, so it is not taken for the vault"


def test_the_copy_is_removed_when_the_run_ends():
  assert not Path(_resolved({})[0]).exists()
