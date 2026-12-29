"""2026-12-29-1320d (goal e, stage e7): score_to_stream reads another key or time from a bar on, dynamics, hairpins and slurs.

score_notes_1320d.json holds scores with what the editor's Play sounds for each, and how loud: the plugin's tests check it against the page."""
import copy
import json
from pathlib import Path

import pytest

from forge.music import lib
from tests.music.test_chord_lane_to_stream_1272 import exported
from tests.music.test_score_to_stream_1320a import DRUM_KEYS, played, score

import base64

music21 = pytest.importorskip("music21")


def marked(notes, marks, **more):
  """marks: {index: {"dyn": "p", ...}}"""
  data = score(notes, **{k: v for k, v in more.items() if k in ("chords", "drums", "key", "tempo", "time")})
  for i, extra in marks.items():
    data["notes"][i].update(extra)
  return {**data, **{k: v for k, v in more.items() if k in ("changes", "clef")}}


def loudness(data):
  """[(start in quarter notes, channel is drums, key, velocity)] of the MIDI bytes."""
  mf = music21.midi.MidiFile()
  mf.readstr(base64.b64decode(exported(lib.score_to_stream(data))["multi_staff_midi_base64"]))
  out = []
  for track in mf.tracks:
    now = 0
    for e in track.events:
      if e.isDeltaTime():
        now += e.time
      elif e.isNoteOn() and e.velocity:
        out.append((now / mf.ticksPerQuarterNote, e.channel == 10, e.pitch, e.velocity))
  start = min(x[0] for x in out)
  return sorted((a - start, d, k, v) for a, d, k, v in out)


def measures(part):
  return list(part.getElementsByClass("Measure"))


def test_another_time_from_a_bar_on():
  s = lib.score_to_stream(marked("C5:1/4 " * 10, {}, changes=[{"bar": 2, "time": {"n": 3, "d": 4}}]))
  bars = measures(s.parts[0])
  assert [m.duration.quarterLength for m in bars] == [4, 3, 3] and [m.timeSignature.ratioString if m.timeSignature else None for m in bars] == ["4/4", "3/4", None]
  assert played(marked("C5:1/4 " * 10, {}, changes=[{"bar": 2, "time": {"n": 3, "d": 4}}]))[0] == [(i, i + 1, 72) for i in range(10)]


def test_a_note_over_the_new_bar_lines_is_one_sound_and_the_last_bar_is_full():
  data = marked("C5:3/4 D5:1/1 E5:1/8", {}, changes=[{"bar": 2, "time": {"n": 3, "d": 8}}], drums="kick:1/4 snare:1/4")
  assert played(data)[0] == [(0, 3, 72), (3, 7, 74), (7, 7.5, 76)]
  assert [[m.duration.quarterLength for m in measures(p)] for p in lib.score_to_stream(data).parts] == [[4, 1.5, 1.5, 1.5]] * 3


def test_another_key_from_a_bar_on_the_notes_stay():
  data = marked("F5:1/1 F5:1/1 F#5:1/1", {}, changes=[{"bar": 2, "key": "D major"}, {"bar": 3, "key": "A minor"}])
  assert [m.keySignature.sharps if m.keySignature else None for m in measures(lib.score_to_stream(data).parts[0])] == [0, 2, 0]
  assert [k for _, _, k in played(data)[0]] == [77, 77, 78]


def test_a_change_after_the_last_bar_is_not_there():
  assert len(measures(lib.score_to_stream(marked("C5:1/1", {}, changes=[{"bar": 5, "key": "D major"}])).parts[0])) == 1


def test_dynamics_are_drawn_and_heard_until_the_next_one():
  data = marked("C5:1/4 D5:1/4 E5:1/4 F5:1/4", {0: {"dyn": "pp"}, 2: {"dyn": "ff"}})
  assert [d.value for d in lib.score_to_stream(data).parts[0].recurse().getElementsByClass("Dynamic")] == ["pp", "ff"]
  assert [v for *_, v in loudness(data)] == [42, 42, 122, 122]


def test_a_score_without_marks_is_as_loud_as_before():
  data = marked("C5:1/4 D5:1/4", {}, chords=[("C", 2)])
  assert sorted({v for *_, v in loudness(data)}) == [56, 90]


def test_a_hairpin_grows_to_the_mark_at_its_end_and_the_chord_names_follow():
  data = marked("C5:1/4 D5:1/4 E5:1/4 F5:1/4 G5:1/1", {0: {"dyn": "p", "hairpin": "<"}, 1: {"hairpin": "<"}, 2: {"hairpin": "<"}, 3: {"hairpin": "<"}, 4: {"dyn": "ff"}}, chords=[("C", 4), ("G", 4)])
  heard = loudness(data)
  assert [v for a, d, k, v in heard if k >= 72] == [58, 74, 90, 106, 122] and {v for a, d, k, v in heard if k < 72 and a == 0} == {36} and {v for a, d, k, v in heard if k < 72 and a == 4} == {76}
  spans = [x for x in lib.score_to_stream(data).recurse().getElementsByClass("Spanner") if "Crescendo" in x.classes]
  assert len(spans) == 1 and [n.pitch.midi for n in (spans[0].getFirst(), spans[0].getLast())] == [72, 77]


def test_a_slur_is_drawn_and_changes_no_sound():
  data = marked("C5:1/4 D5:1/4 E5:1/4 F5:1/4", {0: {"slur": True}, 1: {"slur": True}})
  slurs = list(lib.score_to_stream(data).recurse().getElementsByClass("Slur"))
  assert len(slurs) == 1 and [n.pitch.midi for n in (slurs[0].getFirst(), slurs[0].getLast())] == [72, 76]
  assert loudness(data) == loudness(marked("C5:1/4 D5:1/4 E5:1/4 F5:1/4", {}))


def test_the_marks_are_in_the_musicxml():
  xml = Path(lib.score_to_stream(marked("C5:1/4 D5:1/4 E5:1/4 F5:1/4", {0: {"dyn": "p", "slur": True, "hairpin": ">"}, 1: {"hairpin": ">"}}, changes=[])).write("musicxml")).read_text()
  assert "<p />" in xml or "<p/>" in xml
  assert 'type="diminuendo"' in xml and "<slur" in xml


@pytest.mark.parametrize("notes,marks,more,message", [
  ("C5:1/4", {0: {"dyn": "sfz"}}, {}, "note 1: dyn"),
  ("r:1/4 C5:1/4", {0: {"dyn": "p"}}, {}, "note 1: dyn"),
  ("C5:1/4", {0: {"hairpin": "="}}, {}, "note 1: hairpin"),
  ("C5:1/4", {0: {"slur": True}}, {}, "note 1 has a slur"),
  ("C5:1/4 r:1/4", {0: {"slur": True}}, {}, "note 1 has a slur"),
  ("C5:1/4", {}, {"changes": [{"bar": 1, "key": "D major"}]}, "change 1"),
  ("C5:1/4", {}, {"changes": [{"bar": 3, "key": "D major"}, {"bar": 2, "key": "C major"}]}, "change 2"),
  ("C5:1/4", {}, {"changes": [{"bar": 2}]}, "change 1"),
  ("C5:1/4", {}, {"changes": [{"bar": 2, "key": "H"}]}, "key must be"),
  ("C5:1/4", {}, {"changes": [{"bar": 2, "time": {"n": 0, "d": 4}}]}, "time must be"),
])
def test_what_is_wrong_is_said(notes, marks, more, message):
  with pytest.raises(ValueError) as e:
    lib.score_to_stream(marked(notes, marks, **more))
  assert message in str(e.value) and str(e.value).startswith("score_to_stream: ")


def test_the_data_is_not_changed():
  data = marked("C5:1/4 D5:1/4", {0: {"dyn": "p", "slur": True}}, changes=[{"bar": 2, "key": "D major"}])
  before = copy.deepcopy(data)
  lib.score_to_stream(data)
  assert data == before


CASES = json.loads((Path(__file__).parent / "score_notes_1320d.json").read_text()) if (Path(__file__).parent / "score_notes_1320d.json").exists() else []


def test_the_shared_cases_are_there():
  assert len(CASES) >= 8


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_engine_plays_what_the_editor_played_and_as_loud(case):
  """at and len in 32nds of a whole note, as the page counts; the last number is the MIDI velocity."""
  notes, drums = played(case["score"])
  assert notes == sorted((at / 8, (at + length) / 8, k) for at, length, k, _ in case["melody"] + case["chords"])
  assert drums == sorted((at / 8, DRUM_KEYS[h]) for at, h, _ in case["drums"])
  first = min([at for at, *_ in case["melody"] + case["chords"] + case["drums"]])
  want = sorted([((at - first) / 8, False, k, v) for at, _, k, v in case["melody"] + case["chords"]] + [((at - first) / 8, True, DRUM_KEYS[h], v) for at, h, v in case["drums"]])
  assert all(a[:3] == b[:3] and abs(a[3] - b[3]) <= 1 for a, b in zip(loudness(case["score"]), want, strict=True))
