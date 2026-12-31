"""Non-fixture helpers for the forge-music sanity tests.

Mirrors `tests/moda/_helpers.py`'s shape: conftest.py is fixture-only;
plain functions live here so test modules can import by name.

`_find_vault()` locates the music vault the tests run: a temporary copy
of the notes in fixtures/vault_notes, unless an override names another.
"""
import atexit
import functools
import os
import shutil
import tempfile
from pathlib import Path


# 2026-12-24 (drain 1260): the 40 vault notes these tests read are fixtures of this repo (fixtures/vault_notes, with their NOTICE), because the vault deleted
# most of them. The tests need no other repo for them. Fallback, not needed for a normal run: FORGE_MUSIC_VAULT_PATH and FORGE_MUSIC_THEORY_VAULT_PATH (a
# music-theory folder) and FORGE_MUSIC_CORE_VAULT_PATH (a music-core folder) make the tests read another checkout instead.
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "vault_notes"


@functools.lru_cache(maxsize=None)
def fixture_vaults():
    """The folder that holds a temporary copy of the fixture vaults (`music-theory` and `music-core`, side by side): one copy for the run, removed at its end.
    A copy, because the engine writes a `.forge` folder into the vault it reads."""
    root = tempfile.mkdtemp(prefix="forge-vault-notes-")
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    for name in ("music-theory", "music-core"):
        shutil.copytree(_FIXTURES / name, Path(root, name), ignore=shutil.ignore_patterns(".forge"))
    return root


def _roots(vault, *variables):
    """Where a vault is looked for: the overrides that are set, then the fixture copy."""
    return [os.environ[v] for v in variables if os.environ.get(v)] + [os.path.join(fixture_vaults(), vault)]


def _find_vault():
    # Probe a stable canonical note that has survived every rename +
    # promotion so far:
    # - v0.3.3: form.md moved into blues/.
    # - v0.7.0: form.md promoted to forge.music.lib.form (deleted).
    # - v0.8.0: blues/ → slow_burn/.
    # The 12-bar blues progression data note has moved along with the
    # directory renames but has never been promoted to a lib function
    # (data notes stay in the vault by design).
    #
    # Drain 2026-07-02-1930 migrated test_blues_form + test_loom to
    # call forge.music.lib functions directly, so those tests no
    # longer need this helper. It stays for any future test that
    # legitimately needs vault-level integration (registry resolution,
    # snapshot capture, edge cases).
    for c in _roots("music-theory", "FORGE_MUSIC_VAULT_PATH"):
        if Path(c, "slow_burn", "twelve_bar_blues_progression.md").is_file():
            return c
    return None


def _note_in(vault, variable, rel):
    for root in _roots(vault, variable):
        if Path(root, rel).is_file():
            return str(Path(root, rel))
    return None


def music_theory_note(rel):
    """Path of a music-theory note (the override $FORGE_MUSIC_THEORY_VAULT_PATH, then the fixture copy), or None when neither has it."""
    return _note_in("music-theory", "FORGE_MUSIC_THEORY_VAULT_PATH", rel)


def music_core_note(rel):
    """Path of a music-core note, where the percussion_lab sections live (the override $FORGE_MUSIC_CORE_VAULT_PATH, then the fixture copy), or None when neither has it."""
    return _note_in("music-core", "FORGE_MUSIC_CORE_VAULT_PATH", rel)


def every_bar_signed(score):
  """2026-12-30-1334: a beat of several bars names its time once, in the first bar of each staff; until then it stood in every bar (1344: the same for sequence(), repeat() and sequence_list()). This puts it back into the other bars
  (in place; the score is returned), so digests frozen before 1334 still prove, byte for byte, that nothing but those signs changed."""
  from music21 import meter, stream
  for part in score.parts:
    measures = list(part.getElementsByClass(stream.Measure))
    first = measures[0].getElementsByClass(meter.TimeSignature)[0]
    for measure in measures[1:]:
      assert not measure.getElementsByClass(meter.TimeSignature), "a later bar names the time again"
      measure.insert(0, meter.TimeSignature(first.ratioString))
  return score
