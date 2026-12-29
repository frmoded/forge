"""2026-12-29-1320a (goal e, stage e6): score_to_stream plays a score that was written in the score editor.

A score is the editor's own data: {kind: "score", key, tempo_bpm, time: {n, d}, notes, chords, drums}, lengths as parts of a whole
note. score_notes_1320a.json holds scores with what the editor's Play sounds for each: the plugin's tests check it against the page."""
import copy
import json
from pathlib import Path

import pytest

from forge.core.executor import exec_python
from forge.music import lib
from tests.music.test_chord_lane_to_stream_1272 import exported, tempos
from tests.music.test_midi_of_mixed_parts_1253 import sounding

DRUM_KEYS = {"kick": 35, "snare": 38, "hihat": 42}


def score(notes, chords=None, drums=None, key="C major", tempo=100, time=(4, 4)):
  def row(name, text):
    what, length = text.split(":")
    out = {"rest": True, "length": length.rstrip("~")} if what == "r" else {name: what.split("+") if name == "hits" or "+" in what else what, "length": length.rstrip("~")}
    return {**out, "tie": True} if length.endswith("~") else out
  data = {"kind": "score", "key": key, "tempo_bpm": tempo, "time": {"n": time[0], "d": time[1]}, "notes": [row("pitch", t) for t in notes.split()]}
  if chords is not None:
    data["chords"] = [{"rest": True, "beats": b} if c == "r" else {"chord": c, "beats": b} for c, b in chords]
  if drums is not None:
    data["drums"] = [row("hits", t) for t in drums.split()]
  return data


def played(data):
  """What the engine's own MIDI plays, in quarter notes from the start of the score: melody and chords [(start, end, key)], drums [(start, key)]."""
  s = lib.score_to_stream(data)
  events = sounding(exported(s))
  shift = min(float(n.getOffsetInHierarchy(s)) for n in s.flatten().notes)          # `sounding` counts from the first sound
  notes = sorted((a + shift, b + shift, k) for a, b, c, k in events if c != 10)
  return notes, sorted((a + shift, k) for a, _, c, k in events if c == 10)


def test_notes_rests_and_dots():
  notes, drums = played(score("C4:1/4 r:1/8 F#4:3/8 Bb4:1/4"))
  assert notes == [(0, 1, 60), (1.5, 3, 66), (3, 4, 70)] and drums == []


def test_a_tied_note_sounds_once_also_over_a_bar_line():
  notes, _ = played(score("C4:3/4 D4:1/4~ D4:1/4 E4:3/4"))
  assert notes == [(0, 3, 60), (3, 5, 62), (5, 8, 64)]


def test_a_note_longer_than_the_bar_is_cut_and_tied():
  s = lib.score_to_stream(score("r:1/2 G4:1/1 r:1/2"))
  bars = [[(type(n).__name__, float(n.quarterLength), n.tie.type if n.tie else None) for n in m.notesAndRests] for m in s.parts[0].getElementsByClass("Measure")]
  assert bars == [[("Rest", 2, None), ("Note", 2, "start")], [("Note", 2, "stop"), ("Rest", 2, None)]]


def test_the_same_note_twice_without_a_tie_sounds_twice():
  assert played(score("C4:1/4 C4:1/4 r:1/2"))[0] == [(0, 1, 60), (1, 2, 60)]


def test_two_pitches_at_once_tied_together():
  notes, _ = played(score("C4+E4:1/2~ C4+E4:1/4 C4+F4:1/4"))
  assert notes == [(0, 3, 60), (0, 3, 64), (3, 4, 60), (3, 4, 65)]


def test_the_chords_sound_an_octave_under_their_name():
  notes, _ = played(score("r:1/1 r:1/1", chords=[("r", 2), ("Gb", 4), ("Bdim", 2)]))
  assert notes == [(2, 6, 54), (2, 6, 58), (2, 6, 61), (6, 8, 59), (6, 8, 62), (6, 8, 65)]


def test_the_drums():
  _, drums = played(score("r:1/1", drums="kick+hihat:1/8 hihat:1/8 snare+hihat:1/4 r:1/4 kick:1/4"))
  assert drums == [(0, 35), (0, 42), (0.5, 42), (1, 38), (1, 42), (3, 35)]


def test_the_time_the_key_and_the_tempo():
  s = lib.score_to_stream(score("Bb4:3/8 r:3/8", key="G minor", tempo=84, time=(6, 8)))
  first = s.parts[0].getElementsByClass("Measure")[0]
  assert first.timeSignature.ratioString == "6/8" and first.keySignature.sharps == -2 and tempos(s) == [84]


def test_the_last_bar_is_filled_and_every_staff_has_the_same_bars():
  s = lib.score_to_stream(score("C4:1/4 D4:1/1", chords=[("C", 4)], drums="kick:1/4"))
  lengths = [[float(m.duration.quarterLength) for m in p.getElementsByClass("Measure")] for p in s.parts]
  assert len(lengths) == 3 and all(x == [4, 4] for x in lengths)


def test_the_data_is_not_changed_and_a_note_can_call_it():
  data = score("C4:1/4 D4:1/4", chords=[("C", 4)], drums="kick:1/4")
  before = copy.deepcopy(data)
  lib.score_to_stream(data)
  assert data == before
  out = exec_python(f"def compute(context):\n  return score_to_stream(data={data!r})\n", {}, None)
  assert out is not None


@pytest.mark.parametrize("change,message", [
  ({"kind": "chord_lane"}, "kind 'score'"),
  ({"notes": []}, "notes must be a non-empty list"),
  ({"notes": [{"pitch": "H4", "length": "1/4"}]}, "note 1: pitch 'H4'"),
  ({"notes": [{"pitch": "C4", "length": "1/5"}]}, "note 1: length '1/5'"),
  ({"notes": [{"pitch": "C4", "length": "1/4", "tie": True}, {"pitch": "D4", "length": "1/4"}]}, "note 1 is tied"),
  ({"time": {"n": 5, "d": 7}}, "time"),
  ({"key": "H major"}, "key"),
  ({"tempo_bpm": 0}, "tempo_bpm"),
  ({"chords": [{"chord": "C7", "beats": 4}]}, "chord 1 is 'C7'"),
  ({"chords": [{"chord": "C", "beats": 0}]}, "chord 1 needs beats"),
  ({"drums": [{"hits": ["gong"], "length": "1/4"}]}, "drums 1"),
  ({"drums": [{"hits": ["kick"], "length": "2/1"}]}, "drums go on after the last bar"),
])
def test_a_wrong_score_says_what_is_wrong(change, message):
  with pytest.raises(ValueError) as e:
    lib.score_to_stream({**score("C4:1/4"), **change})
  assert message in str(e.value) and str(e.value).startswith("score_to_stream: ")


CASES = json.loads((Path(__file__).parent / "score_notes_1320a.json").read_text()) if (Path(__file__).parent / "score_notes_1320a.json").exists() else []


def test_the_shared_cases_are_there():
  assert len(CASES) >= 8


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_engine_plays_what_the_editor_played(case):
  """at and len in 32nds of a whole note, as the page counts."""
  notes, drums = played(case["score"])
  assert notes == sorted((at / 8, (at + length) / 8, k) for at, length, k in case["melody"] + case["chords"])
  assert drums == sorted((at / 8, DRUM_KEYS[h]) for at, h in case["drums"])
