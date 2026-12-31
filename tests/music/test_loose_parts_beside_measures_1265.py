"""2026-12-24-1265: a part without measures (chord_stream) beside, before or after a part with measures.

One: sequence() counted such an input as no bars, so the drum after four beats of chords started with them; and the chords, loose in a stave
that then got a rest bar, were not drawn at all. Two: the kit view put its parts one after another (`append`), which drew empty bars at the end.
Starts and ends are read from the exported MIDI, bars from the drawn XML."""
import music21
import pytest

from forge.core.serialization import serialize_result
from forge.music import lib
from tests.music.test_midi_of_mixed_parts_1253 import chords, drums, sounding


def kick(bars=1):
  return drums(bars=bars)[0]


def waltz_kick():
  return lib.play_at_offsets(instrument=lib.kick(), offsets=[[0]], duration=1, bars=1, time_signature="3/4", tempo_bpm=100)


def starts(payload):
  """(chord starts, drum starts) in quarter notes from the first sound."""
  got = sounding(payload)
  return sorted({a for a, _, c, _ in got if c != 10}), sorted({a for a, _, c, _ in got if c == 10})


def staves(xml):
  """For each stave, for each bar, how long it is in quarter notes (the first voice)."""
  out = []
  for part in music21.converter.parseData(xml, format="musicxml").parts:
    out.append([float(m.highestTime) for m in part.getElementsByClass(music21.stream.Measure)])
  return out


def drawn_chords(xml):
  """[(bar, pitches, tie)] of the chords on the first stave."""
  part = music21.converter.parseData(xml, format="musicxml").parts[0]
  return [(c.measureNumber, [p.midi for p in c.pitches], c.tie.type if c.tie else None) for c in part.recurse().getElementsByClass(music21.chord.Chord)]


@pytest.mark.parametrize("sections, chord_starts, drum_starts, bars", [
  (lambda: [chords([4]), kick()], [0], [4, 6], [4, 4]),
  (lambda: [chords([4, 4]), kick(2)], [0, 4], [8, 10, 12, 14], [4, 4, 4, 4]),
  (lambda: [chords([3]), kick()], [0], [4, 6], [4, 4]),
  (lambda: [chords([2, 4]), kick()], [0, 2], [8, 10], [4, 4, 4]),
  (lambda: [kick(), chords([4])], [4], [0, 2], [4, 4]),
  (lambda: [kick(), chords([4]), kick()], [4], [0, 2, 8, 10], [4, 4, 4]),
  (lambda: [chords([4]), kick(), chords([4])], [0, 8], [4, 6], [4, 4, 4]),
  (lambda: [chords([3]), kick(), chords([4])], [0, 8], [4, 6], [4, 4, 4]),
  (lambda: [chords([3, 3]), waltz_kick()], [0, 3], [6], [3, 3, 3]),
], ids=["one chord", "two chords, two bars", "three beats: the next bar line", "over a bar line", "drum first", "drum both sides", "chords both sides", "three beats, a drum, chords", "a waltz"])
def test_a_section_starts_on_the_bar_line_after_the_one_before_it(sections, chord_starts, drum_starts, bars):
  payload = serialize_result(lib.sequence_list(sections()))
  assert starts(payload) == (chord_starts, drum_starts)
  assert staves(payload["multi_staff_content"]) == [bars, bars]
  assert [len(s) for s in staves(payload["kit_content"])] == [len(bars), len(bars)]


def test_the_chords_before_a_drum_are_drawn_and_one_over_a_bar_line_is_tied_and_sounds_once():
  payload = serialize_result(lib.sequence_list([chords([2, 4]), kick()]))
  for xml in (payload["multi_staff_content"], payload["kit_content"]):
    assert drawn_chords(xml) == [(1, [60, 64, 67], None), (1, [65, 69, 72], "start"), (2, [65, 69, 72], "stop")]
  assert [x for x in sounding(payload) if x[2] != 10] == [(0, 2, 1, 60), (0, 2, 1, 64), (0, 2, 1, 67), (2, 6, 1, 65), (2, 6, 1, 69), (2, 6, 1, 72)]


def test_the_bars_are_numbered_through_and_each_stave_names_its_meter_first():
  score = lib.sequence_list([chords([4, 4]), kick()])
  for part in score.parts:
    bars = list(part.getElementsByClass(music21.stream.Measure))
    assert [b.number for b in bars] == [1, 2, 3]
    assert bars[0].timeSignature.ratioString == "4/4"
    assert not any(b.rightBarline for b in bars[:2])


def test_the_meter_is_the_loose_parts_own_before_a_neighbours():
  own = music21.stream.Part()
  own.append([music21.meter.TimeSignature("2/4"), *[music21.note.Note("C4", quarterLength=1) for _ in range(4)]])
  assert staves(serialize_result(lib.sequence_list([own, kick()]))["multi_staff_content"]) == [[2, 2, 4], [2, 2, 4]]


def test_a_stave_that_rests_through_a_change_of_meter_names_the_new_one():
  score = lib.sequence_list([waltz_kick(), chords([3]), kick(2), waltz_kick()])
  assert [[b.timeSignature.ratioString if b.timeSignature else None for b in p.getElementsByClass(music21.stream.Measure)] for p in score.parts] == [["3/4", None, "4/4", None, "3/4"]] * 2          # 2026-12-31-1344 (deliberate): the second stave named 3/4 again in bar 2
  assert staves(serialize_result(score)["multi_staff_content"]) == [[3, 3, 4, 4, 3], [3, 3, 4, 4, 3]]


def test_two_loose_parts_with_different_instruments_follow_each_other_too():
  def line(instrument):
    part = music21.stream.Part()
    part.insert(0, instrument)
    part.append([music21.note.Note("C4", quarterLength=2) for _ in range(2)])
    return part
  flute, violin = lib.sequence_list([line(music21.instrument.Flute()), line(music21.instrument.Violin())]).parts
  assert [float(n.getOffsetInHierarchy(flute)) for n in flute.recurse().notes] == [0, 2]
  assert [float(n.getOffsetInHierarchy(violin)) for n in violin.recurse().notes] == [4, 6]
  assert [len(p.recurse().getElementsByClass(music21.instrument.Instrument)) for p in (flute, violin)] == [1, 1]


def test_a_loose_part_and_a_measured_one_in_the_same_stave_are_both_drawn():
  bar = music21.stream.Measure(number=1)
  bar.append([music21.meter.TimeSignature("4/4"), *[music21.note.Note("C4", quarterLength=1) for _ in range(4)]])
  tune = music21.stream.Part()
  tune.append(bar)
  only = lib.sequence_list([chords([4]), tune]).parts
  assert len(only) == 1
  assert [b.number for b in only[0].getElementsByClass(music21.stream.Measure)] == [1, 2]
  assert [float(n.getOffsetInHierarchy(only[0])) for n in only[0].recurse().notes] == [0, 4, 5, 6, 7]


def test_a_gap_in_a_loose_part_is_a_rest():
  tune = music21.stream.Part()
  tune.insert(0, music21.note.Note("C4", quarterLength=1))
  tune.insert(3, music21.note.Note("E4", quarterLength=1))
  payload = serialize_result(lib.sequence_list([tune, kick()]))
  assert starts(payload) == ([0, 3], [4, 6])
  assert staves(payload["multi_staff_content"]) == [[4, 4], [4, 4]]


def test_loose_parts_in_a_stave_of_their_own_stay_as_they_were_and_nothing_given_is_changed():
  one, two = chords([4]), chords([4, 4])
  before = [len(one.elements), len(two.elements)]
  only = lib.sequence_list([one, two]).parts[0]
  assert not only.getElementsByClass(music21.stream.Measure)
  assert [float(c.offset) for c in only.getElementsByClass(music21.chord.Chord)] == [0, 4, 8]
  lib.sequence_list([one, kick(), two])
  assert [len(one.elements), len(two.elements)] == before
  assert not one.getElementsByClass(music21.stream.Measure)


@pytest.mark.parametrize("order", [lambda c, d: [c, *d], lambda c, d: [*d, c], lambda c, d: [d[0], c, *d[1:]], lambda c, d: [c, chords([4, 4]), *d]],
                         ids=["chords first", "chords last", "chords between the drums", "two chord parts"])
def test_the_kit_view_has_as_many_bars_as_the_note(order):
  score = lib.voices_list(order(chords([4, 4]), drums(bars=2)))
  payload = serialize_result(score)
  many = staves(payload["multi_staff_content"])
  assert {len(s) for s in many} == {2}
  kit = staves(payload["kit_content"])
  assert [len(s) for s in kit] == [2] * (len(many) - 2)
  folded = lib.to_kit_notation(score)
  assert [float(folded.elementOffset(p)) for p in folded.parts] == [0] * len(kit)


def test_the_kit_view_of_a_score_without_drums_keeps_its_parts_side_by_side():
  score = lib.voices_list([chords([4, 4]), chords([4, 4])])
  folded = lib.to_kit_notation(score)
  assert [float(folded.elementOffset(p)) for p in folded.parts] == [0, 0]


def test_the_kit_stave_stands_where_the_first_drum_stood():
  parts = lib.to_kit_notation(lib.voices_list([chords([4]), *drums(bars=1), chords([4])])).parts
  assert [isinstance(p.getInstrument(returnDefault=False), music21.instrument.UnpitchedPercussion) for p in parts] == [False, True, False]
