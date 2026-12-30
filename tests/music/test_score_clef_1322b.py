"""2026-12-29-1322b: a score whose clef changes at a bar (the score editor's "Copy as score"): the staff gets the new clef in that bar, and the notes sound as before."""
import copy

import pytest
from music21 import clef

from forge.music.lib import score_to_stream

QUARTERS = [{"pitch": "C4", "length": "1/4"}] * 12


def score(**more):
  return {"kind": "score", "key": "C major", "tempo_bpm": 100, "time": {"n": 4, "d": 4}, "notes": copy.deepcopy(QUARTERS), **more}


def clefs(part):
  return [(m.number, c.classes[0]) for m in part.getElementsByClass("Measure") for c in m.getElementsByClass(clef.Clef)]


def sounds(built):
  return sorted((float(n.getOffsetInHierarchy(built)), p.midi, float(n.quarterLength)) for n in built.recurse().notes for p in n.pitches)


def test_the_first_staff_changes_its_clef_at_the_bar_and_nothing_sounds_different():
  data = score(changes=[{"bar": 2, "clef": "bass"}, {"bar": 3, "clef": "alto", "key": "D major"}])
  before = copy.deepcopy(data)
  built = score_to_stream(data)
  assert clefs(built.parts[0]) == [(1, "TrebleClef"), (2, "BassClef"), (3, "AltoClef")]
  assert sounds(built) == sounds(score_to_stream(score()))
  assert data == before


def test_a_list_names_the_staves_and_none_leaves_one_as_it_is():
  low = [{"pitch": "C3", "length": "1/1", "staff": 2}] * 3
  built = score_to_stream(score(clef=["treble", "bass"], notes=QUARTERS + low, changes=[{"bar": 2, "clef": [None, "treble"]}, {"bar": 3, "clef": ["bass"]}]))
  assert clefs(built.parts[0]) == [(1, "TrebleClef"), (3, "BassClef")]
  assert clefs(built.parts[1]) == [(1, "BassClef"), (2, "TrebleClef")]


def test_a_change_after_the_last_bar_is_not_there():
  assert clefs(score_to_stream(score(changes=[{"bar": 9, "clef": "bass"}])).parts[0]) == [(1, "TrebleClef")]


@pytest.mark.parametrize("wrong", ["violin", [], [None], ["bass", "violin"], 3])
def test_a_clef_that_is_none_is_said(wrong):
  with pytest.raises(ValueError, match="change 1: clef must be treble"):
    score_to_stream(score(changes=[{"bar": 2, "clef": wrong}]))


def test_a_clef_for_a_staff_that_is_not_there_and_an_empty_change_are_said():
  with pytest.raises(ValueError, match="a staff that is not there: the score has 1"):
    score_to_stream(score(changes=[{"bar": 2, "clef": [None, "bass"]}]))
  with pytest.raises(ValueError, match="a key, a time or a clef"):
    score_to_stream(score(changes=[{"bar": 2}]))
