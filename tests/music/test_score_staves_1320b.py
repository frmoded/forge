"""2026-12-29-1320b (goal e, stage e4): score_to_stream plays more than one staff and a second voice.

A note of a score may say its staff (1 to 4) and its voice (1 or 2); clef names one clef a staff. score_notes_1320b.json holds scores
with what the editor's Play sounds for each: the plugin's tests check it against the page."""
import json
from pathlib import Path

import pytest

from forge.music import lib
from tests.music.test_score_to_stream_1320a import DRUM_KEYS, played, score


def staves(first, second="", low="", low_second="", clef=("treble", "bass"), **more):
  data = score(first, **more)
  for text, extra in ((second, {"voice": 2}), (low, {"staff": 2}), (low_second, {"staff": 2, "voice": 2})):
    data["notes"] += [{**n, **extra} for n in score(text)["notes"]] if text else []
  return {**data, "clef": list(clef)} if clef else data


def bars(part):
  return list(part.getElementsByClass("Measure"))


def test_a_grand_staff_two_staves_with_their_clefs_in_a_brace():
  s = lib.score_to_stream(staves("C5:1/2 D5:1/2", low="C3:1/1"))
  assert [bars(p)[0].clef.sign + str(bars(p)[0].clef.line) for p in s.parts] == ["G2", "F4"]
  groups = list(s.getElementsByClass("StaffGroup"))
  assert len(groups) == 1 and groups[0].symbol == "brace" and list(groups[0].getSpannedElements()) == list(s.parts)
  assert played(staves("C5:1/2 D5:1/2", low="C3:1/1"))[0] == [(0, 2, 72), (0, 4, 48), (2, 4, 74)]


def test_the_lower_staff_has_a_bass_clef_when_none_is_said():
  s = lib.score_to_stream(staves("C5:1/1", low="C3:1/1", clef=None))
  assert [bars(p)[0].clef.sign for p in s.parts] == ["G", "F"]


@pytest.mark.parametrize("name,sign,line", [("bass", "F", 4), ("alto", "C", 3), ("tenor", "C", 4), ("treble", "G", 2)])
def test_one_staff_with_another_clef(name, sign, line):
  s = lib.score_to_stream({**score("C4:1/1"), "clef": name})
  assert len(s.parts) == 1 and (bars(s.parts[0])[0].clef.sign, bars(s.parts[0])[0].clef.line) == (sign, line) and not s.getElementsByClass("StaffGroup")


def test_a_second_voice_is_on_the_same_staff_only_in_the_bars_where_it_has_a_note():
  data = staves("C5:1/1 D5:1/1 E5:1/1", second="r:1/1 r:1/4 G4:1/4", clef=None)
  s = lib.score_to_stream(data)
  assert len(s.parts) == 1 and [len(m.voices) for m in bars(s.parts[0])] == [0, 2, 0]
  assert [[float(v.duration.quarterLength) for v in m.voices] for m in bars(s.parts[0])][1] == [4, 4]
  assert played(data)[0] == [(0, 4, 72), (4, 8, 74), (5, 6, 67), (8, 12, 76)]


def test_the_bars_are_those_of_the_longest_line_and_a_tie_goes_to_the_next_note_of_its_own_voice():
  data = staves("C5:1/4", low="C3:3/4~ C3:1/2")
  data["notes"].insert(2, {"pitch": "E5", "length": "1/4"})          # between the two tied ones, on the other staff
  s = lib.score_to_stream(data)
  assert [[float(m.duration.quarterLength) for m in bars(p)] for p in s.parts] == [[4, 4], [4, 4]]
  assert played(data)[0] == [(0, 1, 72), (0, 5, 48), (1, 2, 76)]


@pytest.mark.parametrize("change,message", [
  ({"clef": "soprano"}, "clef must be treble, bass, alto or tenor"),
  ({"clef": ["bass"] * 5}, "clef must be"),
  ({"clef": 7}, "clef must be"),
  ({"notes": [{"pitch": "C4", "length": "1/4", "staff": 5}]}, "note 1: staff must be 1 to 4"),
  ({"notes": [{"pitch": "C4", "length": "1/4", "voice": 3}]}, "note 1: staff must be 1 to 4 and voice 1 or 2"),
  ({"notes": [{"pitch": "C4", "length": "1/4", "tie": True}, {"pitch": "C4", "length": "1/4", "voice": 2}]}, "note 1 is tied"),
])
def test_a_wrong_score_says_what_is_wrong(change, message):
  with pytest.raises(ValueError) as e:
    lib.score_to_stream({**score("C4:1/4"), **change})
  assert message in str(e.value) and str(e.value).startswith("score_to_stream: ")


CASES = json.loads((Path(__file__).parent / "score_notes_1320b.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_engine_plays_what_the_editor_played(case):
  """at and len in 32nds of a whole note, as the page counts."""
  notes, drums = played(case["score"])
  assert notes == sorted((at / 8, (at + length) / 8, k) for at, length, k in case["melody"] + case["chords"])
  assert drums == sorted((at / 8, DRUM_KEYS[h]) for at, h in case["drums"])
