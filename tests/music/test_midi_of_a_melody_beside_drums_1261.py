"""2026-12-24-1261: a melody or chord part that names no instrument, beside drums, plays as a piano on the exported MIDI.

music21 gives a part its MIDI channel by its program. A drum has none, and a part without an instrument has none, so both got the drums' channel 10,
where the keys of the tune sound as bongos and whistles. Only the MIDI copy gets the piano: the score and the drawn XML stay as they were."""
import base64

import music21
import pytest

from forge.core.serialization import serialize_result
from forge.music import lib
from tests.music.test_midi_of_mixed_parts_1253 import chords, drums, sounding

TUNE = ["C4", "E4", "G4", "C5"]
TUNE_KEYS = [60, 64, 67, 72]


def tune(measures=True, instrument=None):
  """One bar of quarter notes, in a part that names no instrument unless one is given."""
  part = music21.stream.Part()
  if instrument is not None:
    part.insert(0, instrument)
  notes = [music21.note.Note(p, quarterLength=1) for p in TUNE]
  if measures:
    bar = music21.stream.Measure(number=1)
    bar.append([music21.meter.TimeSignature("4/4"), *notes])
    part.append(bar)
  else:
    part.append(notes)
  return part


def together(*parts):
  score = music21.stream.Score()
  for p in parts:
    score.insert(0, p)
  return score


def program_changes(payload):
  """[(channel, program)] in the order the exported MIDI has them."""
  mf = music21.midi.MidiFile()
  mf.readstr(base64.b64decode(payload["multi_staff_midi_base64"]))
  return [(e.channel, e.data) for t in mf.tracks for e in t.events if e.type == music21.midi.ChannelVoiceMessages.PROGRAM_CHANGE]


def programs(payload):
  return dict(program_changes(payload))


@pytest.mark.parametrize("order", [lambda t, d: [t, *d], lambda t, d: [*d, t]], ids=["tune first", "tune last"])
def test_a_tune_in_measures_without_an_instrument_is_a_piano_beside_the_drums(order):
  payload = serialize_result(together(*order(tune(), drums(bars=1))))
  got = sounding(payload)
  assert [(c, p) for _, _, c, p in got if c != 10] == [(1, k) for k in TUNE_KEYS]
  assert {p for _, _, c, p in got if c == 10} == {35, 38, 42}
  assert programs(payload)[1] == 0


def test_chords_first_and_then_a_drum_keep_the_chords_off_the_drum_channel():
  got = sounding(serialize_result(lib.sequence_list([chords([4]), drums(bars=1)[0]])))
  assert sorted((c, p) for _, _, c, p in got) == [(1, 60), (1, 64), (1, 67), (10, 35), (10, 35)]


def test_a_part_that_names_its_instrument_keeps_it_beside_one_that_does_not():
  payload = serialize_result(together(tune(instrument=music21.instrument.Flute()), tune(), *drums(bars=1)))
  assert sorted(programs(payload).items()) == [(1, 73), (2, 0), (10, 0)]
  assert [(c, p) for _, _, c, p in sorted(sounding(payload), key=lambda x: (x[2], x[0])) if c != 10] == [(c, k) for c in (1, 2) for k in TUNE_KEYS]


def test_a_part_that_names_its_instrument_inside_its_first_bar_gets_no_piano():
  flute = tune()
  flute.getElementsByClass(music21.stream.Measure)[0].insert(0, music21.instrument.Flute())
  payload = serialize_result(together(flute, *drums(bars=1)))
  assert {program for channel, program in program_changes(payload) if channel == 1} == {73}


def test_unpitched_notes_without_an_instrument_stay_on_the_drum_channel():
  hits = music21.stream.Part()
  bar = music21.stream.Measure(number=1)
  bar.append([music21.meter.TimeSignature("4/4"), *[music21.note.Unpitched(quarterLength=1) for _ in range(4)]])
  hits.append(bar)
  assert {c for _, _, c, _ in sounding(serialize_result(together(hits, *drums(bars=1))))} == {10}


def test_the_drawn_xml_and_the_score_say_nothing_of_the_piano():
  score = together(tune(), *drums(bars=1))
  payload = serialize_result(score)
  assert "Piano" not in payload["multi_staff_content"] and "Piano" not in payload["kit_content"]
  assert score.parts[0].getInstrument(returnDefault=False) is None


def test_a_score_in_which_no_part_has_measures_is_right_too():
  kick = music21.stream.Part()
  kick.insert(0, lib.kick())
  kick.append([music21.note.Note("C4", quarterLength=2) for _ in range(2)])
  got = sounding(serialize_result(together(tune(measures=False), kick)))
  assert [(c, p) for _, _, c, p in got if c != 10] == [(1, k) for k in TUNE_KEYS]
  assert [p for _, _, c, p in got if c == 10] == [35, 35]
