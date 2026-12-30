"""2026-12-30-1329b: a chord lane played n times has one clef on its piano staff, at the start, not one each time it comes round."""
import music21
import pytest

from forge.core.serialization import serialize_result
from forge.music import lib
from tests.music.test_chord_lane_to_stream_1272 import BAR, IDS, LANES, played

SIGNS = (music21.clef.Clef, music21.key.KeySignature, music21.meter.TimeSignature, music21.tempo.MetronomeMark)


def signs(part, kind):
  return [m.number for m in part.getElementsByClass(music21.stream.Measure) for _ in m.getElementsByClass(kind)]


@pytest.mark.parametrize("drums", [BAR, None], ids=["drums", "no drums"])
@pytest.mark.parametrize("data,bars,keys", LANES, ids=IDS)
def test_one_clef_at_the_start_however_often_the_lane_comes_round(data, bars, keys, drums):
  score = lib.chord_lane_to_stream(data, drums, 4)
  assert signs(score.parts[0], music21.clef.Clef) == [1]
  assert [signs(p, music21.meter.TimeSignature) for p in score.parts] == [[1]] * len(score.parts)
  assert all(signs(p, k) in ([], [1]) for p in score.parts for k in SIGNS)


@pytest.mark.parametrize("data,bars,keys", LANES, ids=IDS)
def test_the_musicxml_says_the_clef_once(data, bars, keys):
  payload = serialize_result(lib.chord_lane_to_stream(data, BAR, 4))
  first = payload["content"].split("<part ")[1]
  assert first.count("<clef") == 1
  assert first.index("<clef") < first.index("<note")


@pytest.mark.parametrize("data,bars,keys", LANES, ids=IDS)
def test_the_clef_is_the_one_a_single_time_has_and_the_music_is_the_same(data, bars, keys):
  once, often = (lib.chord_lane_to_stream(data, BAR, n) for n in (1, 4))
  assert [type(c) for c in often.parts[0].recurse().getElementsByClass(music21.clef.Clef)] == [type(c) for c in once.parts[0].recurse().getElementsByClass(music21.clef.Clef)]
  a, b = played(once), played(often)
  assert b[0] == [(s + 4.0 * bars * i, d, k) for i in range(4) for s, d, k in a[0]]


def test_a_clef_that_really_changes_stays():
  score = {"kind": "score", "key": "C major", "tempo_bpm": 90, "time": {"n": 4, "d": 4}, "notes": [{"pitch": "C3", "length": "1/1"}] * 4, "changes": [{"bar": 3, "clef": "bass"}]}
  assert signs(lib.score_to_stream(score).parts[0], music21.clef.Clef) == [1, 3]
