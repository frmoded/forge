"""2026-12-30-1334: a beat of several bars writes its time signature once, at the start of each staff, not in every bar; everything else of the Score is as before."""
import pytest

from forge.music import lib

pytest.importorskip("music21")
from music21 import meter, stream, tempo  # noqa: E402


def beat(ts="4/4", steps=16, bpm=100, **channels):
  return {"time_signature": ts, "steps": steps, "group_size": 4, "tempo_bpm": bpm, "channels": channels or {"kick": [i % 8 == 0 for i in range(steps)], "snare": [i % 8 == 4 for i in range(steps)], "hihat": [i % 2 == 0 for i in range(steps)]}}


def melody(bpm=100, instrument="piano"):
  return {"time_signature": "4/4", "steps": 4, "group_size": 1, "tempo_bpm": bpm, "instrument": instrument, "notes": [{"pitch": "C4", "step": 1, "length": 2}, {"pitch": "E4", "step": 3, "length": 1}]}


def signs(score):
  """For each staff, [bar number, time signature] of every one that is written."""
  return [[(m.number, t.ratioString) for m in part.getElementsByClass(stream.Measure) for t in m.getElementsByClass(meter.TimeSignature)] for part in score.parts]


@pytest.mark.parametrize("ts, steps", [("4/4", 16), ("3/4", 12), ("12/8", 12), ("6/8", 12)])
@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_a_beat_of_n_bars_has_one_time_sign_on_each_staff(ts, steps, n):
  score = lib.rhythm_bars_to_stream([beat(ts, steps) for _ in range(n)])
  assert signs(score) == [[(1, ts)]] * 3
  assert [len(p.getElementsByClass(stream.Measure)) for p in score.parts] == [n] * 3


def test_a_staff_that_only_some_bars_play_has_one_too():
  on = [i == 0 for i in range(16)]
  assert signs(lib.rhythm_bars_to_stream([beat(kick=on), beat(kick=on, snare=on), beat(snare=on)])) == [[(1, "4/4")]] * 2


def test_a_melody_of_several_bars_and_a_melody_with_a_beat():
  tune, drums = lib.rhythm_bars_to_stream([melody()] * 4), lib.rhythm_bars_to_stream([beat()] * 4)
  assert signs(tune) == [[(1, "4/4")]]
  assert signs(lib.voices(drums, tune)) == [[(1, "4/4")]] * 4


def test_the_tempo_marks_stay_where_they_were():
  score = lib.rhythm_bars_to_stream([beat(bpm=100), beat(bpm=90), beat(bpm=80)])
  assert [[t.number for t in p.recurse().getElementsByClass(tempo.MetronomeMark)] for p in score.parts] == [[100, 90, 80]] * 3


def test_a_real_change_of_time_is_still_written():
  """Two beats in two times, joined: each names its own time where it begins."""
  score = lib.sequence(lib.rhythm_bars_to_stream([beat()] * 2), lib.rhythm_bars_to_stream([beat("3/4", 12)] * 2), lib.rhythm_bars_to_stream([beat()] * 2))
  assert signs(score) == [[(1, "4/4"), (3, "3/4"), (5, "4/4")]] * 3
