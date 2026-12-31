"""2026-12-31-1344: repeat(), sequence() and sequence_list() write the time signature once on each staff, and again only where it really changes; everything else of the Score is as before. (1334 did rhythm_bars_to_stream.)"""
import pytest

from forge.music import lib

pytest.importorskip("music21")
from music21 import clef, meter, note, stream, tempo  # noqa: E402

from .test_time_sign_once_1334 import beat, melody, signs  # noqa: E402

JOIN = {"repeat": lambda make, n: lib.repeat(make(), n), "sequence": lambda make, n: lib.sequence(*[make() for _ in range(n)]), "sequence_list": lambda make, n: lib.sequence_list(sections=[make() for _ in range(n)])}
INPUT = {
  "a beat of 1 bar": (lambda: lib.rhythm_data_to_stream(beat()), 1, 3), "a beat of 4 bars": (lambda: lib.rhythm_bars_to_stream([beat()] * 4), 4, 3),
  "a melody of 1 bar": (lambda: lib.rhythm_bars_to_stream([melody()]), 1, 1), "a melody of 4 bars": (lambda: lib.rhythm_bars_to_stream([melody()] * 4), 4, 1),
  "a melody over a beat": (lambda: lib.voices(lib.rhythm_bars_to_stream([beat()] * 2), lib.rhythm_bars_to_stream([melody()] * 2)), 2, 4),
}


def rest_of(score):
  """For each staff and each bar, everything but the time signs: what it is, where it stands, and what a listener hears of it."""
  def say(e):
    return (type(e).__name__, float(e.offset), float(e.quarterLength), getattr(e, "number", None), [p.nameWithOctave for p in getattr(e, "pitches", ())], [type(a).__name__ for a in getattr(e, "articulations", ())], getattr(getattr(e, "volume", None), "velocity", None))
  return [[[say(e) for e in m.elements if not isinstance(e, meter.TimeSignature)] for m in p.getElementsByClass(stream.Measure)] for p in score.parts]


@pytest.mark.parametrize("join", JOIN)
@pytest.mark.parametrize("what", INPUT)
@pytest.mark.parametrize("n", [1, 2, 5])
def test_the_time_stands_once_on_each_staff_and_the_rest_is_the_input_n_times(join, what, n):
  make, bars, staves = INPUT[what]
  score, one = JOIN[join](make, n), rest_of(make())
  assert signs(score) == [[(1, "4/4")]] * staves
  assert [[m.number for m in p.getElementsByClass(stream.Measure)] for p in score.parts] == [list(range(1, bars * n + 1))] * staves
  assert rest_of(score) == [part * n for part in one]          # notes, rests, accents, a clef and a tempo mark in every repetition, as before


@pytest.mark.parametrize("join", ["sequence", "sequence_list"])
def test_a_real_change_is_written_where_it_happens(join):
  four, three = lib.rhythm_data_to_stream(beat()), lib.rhythm_data_to_stream(beat("3/4", 12))
  parts = [four, four, three, three, four]
  score = lib.sequence(*parts) if join == "sequence" else lib.sequence_list(sections=parts)
  assert signs(score) == [[(1, "4/4"), (3, "3/4"), (5, "4/4")]] * 3
  assert signs(lib.repeat(lib.sequence(four, three), 2)) == [[(1, "4/4"), (2, "3/4"), (3, "4/4"), (4, "3/4")]] * 3


def test_a_staff_that_is_silent_for_a_while_names_it_once_and_its_changes():
  tune, drums, waltz = lib.rhythm_bars_to_stream([melody()] * 2), lib.rhythm_bars_to_stream([beat()] * 2), lib.rhythm_bars_to_stream([beat("3/4", 12)] * 2)
  assert signs(lib.sequence(tune, drums, tune)) == [[(1, "4/4")]] * 4
  assert all(staff == [(1, "4/4"), (3, "3/4"), (5, "4/4")] for staff in signs(lib.sequence(tune, waltz, tune)))


def bar_in(sign):
  part = stream.Part()
  part.append(stream.Measure([sign, note.Note("C4", quarterLength=sign.barDuration.quarterLength)], number=1))
  return part


def test_another_way_of_writing_or_counting_the_same_length_is_a_change():
  common, eights, grouped = meter.TimeSignature("4/4"), meter.TimeSignature("8/8"), meter.TimeSignature("3+3+2/8")
  common.symbol = "common"
  for a, b in ((meter.TimeSignature("4/4"), common), (eights, grouped)):
    score = lib.sequence(bar_in(a), bar_in(a), bar_in(b), bar_in(b))
    assert [m.number for m in score.parts[0].getElementsByClass(stream.Measure) if m.getElementsByClass(meter.TimeSignature)] == [1, 3]


def test_the_inputs_keep_their_sign():
  one = lib.rhythm_data_to_stream(beat())
  lib.sequence(one, one, one)
  lib.repeat(one, 3)
  assert signs(one) == [[(1, "4/4")]] * 3


def test_loose_chords_stay_as_they_are():
  chords = lib.chord_stream([["C4", "E4", "G4"], ["F4", "A4", "C5"]], durations=[2.0, 2.0])
  joined = lib.repeat(chords, 3)
  assert len(joined.recurse().getElementsByClass("Chord")) == 6
  assert len(joined.recurse().getElementsByClass(meter.TimeSignature)) <= 1
  assert len(joined.recurse().getElementsByClass(tempo.MetronomeMark)) == 3 * len(chords.recurse().getElementsByClass(tempo.MetronomeMark))
  mixed = lib.sequence(chords, lib.rhythm_bars_to_stream([melody()] * 2), chords)
  assert all(len(staff) == 1 for staff in signs(mixed)) and len(mixed.recurse().getElementsByClass(clef.Clef)) >= 1
