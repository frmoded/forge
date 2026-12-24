"""2026-12-23-1253 (CCQA F1): a score that mixes a part WITHOUT measures (chord_stream) with drum parts that have them must still export its own MIDI.

music21 refuses to expand repeats when only some parts hold measures; the refusal was swallowed, the payload had no `multi_staff_midi_base64`, and the
plugin's fallback played the drums on the keys of their drawn positions (65, 72, 79) instead of 35, 38, 42.
"""
import base64
import copy

import music21
import pytest

from forge.core import serialization
from forge.core.serialization import serialize_result
from forge.music import lib


def drums(bars=2):
  return [
    lib.play_at_offsets(instrument=lib.kick(), offsets=[[0, 2]], duration=0.5, bars=bars, tempo_bpm=100),
    lib.play_at_offsets(instrument=lib.snare(), offsets=[[1, 3]], duration=0.5, bars=bars, tempo_bpm=100),
    lib.play_at_offsets(instrument=lib.closed_hihat(), offsets=[[0, 0.5]], duration=0.5, bars=bars, tempo_bpm=100),
  ]


def chords(durations):
  return lib.chord_stream(chords=[["C4", "E4", "G4"], ["F4", "A4", "C5"], ["B4", "D5", "F#5"]][:len(durations)], tempo=100, durations=durations)


def sounding(payload):
  """[(on, off, channel, key)] in quarter notes, read from the exported MIDI bytes."""
  mf = music21.midi.MidiFile()
  mf.readstr(base64.b64decode(payload["multi_staff_midi_base64"]))
  out = []
  for track in mf.tracks:
    now, on = 0, {}
    for e in track.events:
      if e.isDeltaTime():
        now += e.time
      elif e.isNoteOn():
        on[(e.channel, e.pitch)] = now
      elif e.isNoteOff():
        out.append((on.pop((e.channel, e.pitch)) / mf.ticksPerQuarterNote, now / mf.ticksPerQuarterNote, e.channel, e.pitch))
    assert not on, "a note that never ends"
  start = min(x[0] for x in out)
  return sorted((a - start, b - start, c, p) for a, b, c, p in out)


def test_chords_and_drums_play_the_drum_keys():
  got = sounding(serialize_result(lib.voices_list([chords([4, 4]), *drums()])))
  assert {p for _, _, c, p in got if c == 10} == {35, 38, 42}
  assert [(a, p) for a, _, c, p in got if c == 10 and p in (35, 38)] == [(0, 35), (1, 38), (2, 35), (3, 38), (4, 35), (5, 38), (6, 35), (7, 38)]


def test_the_chords_keep_their_starts_and_lengths_across_a_bar_line():
  got = sounding(serialize_result(lib.voices_list([chords([1, 4, 2]), *drums()])))
  assert [x for x in got if x[2] != 10] == [
    (0, 1, 1, 60), (0, 1, 1, 64), (0, 1, 1, 67), (1, 5, 1, 65), (1, 5, 1, 69), (1, 5, 1, 72), (5, 7, 1, 71), (5, 7, 1, 74), (5, 7, 1, 78)]


def test_the_score_itself_and_the_drawn_xml_are_not_touched():
  score = lib.voices_list([chords([1, 4, 2]), *drums()])
  shape = lambda s: [[type(e).__name__ for e in p] for p in s.parts]
  before = shape(score)
  serialize_result(score)
  assert shape(score) == before and "Measure" not in before[0]


@pytest.mark.parametrize("parts", [lambda: drums(), lambda: drums()[:1]], ids=["three drums", "one drum"])
def test_a_score_whose_parts_all_have_measures_is_handed_over_as_it_is(parts):
  score = lib.voices_list(parts())
  assert serialization._measured_for_midi(score) is score
  assert [len(p.getElementsByClass(music21.stream.Measure)) for p in score.parts] == [2] * len(score.parts)


def test_a_score_without_any_measure_is_handed_over_as_it_is():
  score = lib.voices_list([chords([4, 4])])
  before = copy.deepcopy(score)
  assert serialization._measured_for_midi(score) is score
  assert not score.recurse().getElementsByClass(music21.stream.Measure) and len(score.parts[0]) == len(before.parts[0])


def test_an_instrument_the_part_already_has_is_kept():
  flute = chords([4, 4])
  flute.insert(0, music21.instrument.Flute())
  mf = music21.midi.MidiFile()
  mf.readstr(base64.b64decode(serialize_result(lib.voices_list([flute, *drums()]))["multi_staff_midi_base64"]))
  programs = {e.data for t in mf.tracks for e in t.events if e.type == music21.midi.ChannelVoiceMessages.PROGRAM_CHANGE and e.channel != 10}
  assert programs == {music21.instrument.Flute().midiProgram}


def test_a_gap_in_the_part_without_measures_stays_a_gap():
  part = music21.stream.Part()
  part.insert(0, music21.note.Note("C5"))
  part.insert(3, music21.note.Note("D5"))
  got = sounding(serialize_result(lib.voices_list([part, *drums()])))
  assert [(a, b, p) for a, b, c, p in got if c != 10] == [(0, 1, 72), (3, 4, 74)]
