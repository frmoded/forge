"""2026-12-24-1272: chord_lane_to_stream plays a chord lane on a piano over one drum bar, at the lane's tempo.

A lane is {kind: "chord_lane", key, tempo_bpm, chords: [{chord, beats}]}. The drum bar runs straight on across the chords,
from the start to the bar line after the last chord, and the whole is played n times."""
import base64
import copy
import json

import music21
import pytest

from forge.core.executor import exec_python
from forge.core.serialization import serialize_result
from forge.music import lib
from tests.music.test_midi_of_mixed_parts_1253 import sounding


def lane(tempo, *chords, key="C"):
  return {"kind": "chord_lane", "key": key, "tempo_bpm": tempo, "chords": [{"chord": c, "beats": b} for c, b in chords]}


FOUR = lane(100, ("C", 4), ("F", 4), ("G", 4), ("C", 4))
UNEVEN = lane(90, ("Gb", 1), ("Ebm", 4), ("Cb", 2), ("Db", 1), ("Gb", 4), ("Abm", 4), ("Db", 1), ("Gb", 2), key="Gb")
ONE = lane(76, ("F#m", 4), key="A")
FOUR_KEYS = [(60, 64, 67), (65, 69, 72), (67, 71, 74), (60, 64, 67)]
UNEVEN_KEYS = [(66, 70, 73), (63, 66, 70), (59, 63, 66), (61, 65, 68), (66, 70, 73), (68, 71, 75), (61, 65, 68), (66, 70, 73)]
LANES = [(FOUR, 4, FOUR_KEYS), (UNEVEN, 5, UNEVEN_KEYS), (ONE, 1, [(66, 69, 73)])]
IDS = ["C F G C", "uneven in G flat", "one chord"]

BAR = {"time_signature": "4/4", "steps": 16, "group_size": 4, "swing_pct": 0, "tempo_bpm": 133, "channels": {
  "kick": [i in (0, 8) for i in range(16)], "snare": [i in (4, 12) for i in range(16)], "hihat": [i % 2 == 0 for i in range(16)]}}


def played(score):
  """The score through the engine's own export: chords as [(start, length, keys)], drum hits as [(start, key)], all in quarter notes from the start."""
  events = sounding(exported(score))
  first = min(e[0] for e in events)
  chords = {}
  for start, end, channel, key in events:
    if channel != 10:
      chords.setdefault((start - first, end - start), []).append(key)
  return ([(s, d, tuple(sorted(k))) for (s, d), k in sorted(chords.items())],
          sorted((s - first, k) for s, _, c, k in events if c == 10))


def exported(score):
  """The payload with a MIDI copy: a score of one staff has none of its own, so it gets the one the app would write from it."""
  payload = serialize_result(score)
  if "multi_staff_midi_base64" not in payload:
    payload["multi_staff_midi_base64"] = base64.b64encode(music21.midi.translate.music21ObjectToMidiFile(score).writestr()).decode()
  return payload


def tempos(score):
  mf = music21.midi.MidiFile()
  mf.readstr(base64.b64decode(exported(score)["multi_staff_midi_base64"]))
  return [round(60e6 / int.from_bytes(e.data, "big")) for t in mf.tracks for e in t.events if e.type == music21.midi.MetaEvents.SET_TEMPO]


def wanted(data, keys, shift=0.0):
  out, at = [], shift
  for item, k in zip(data["chords"], keys):
    out.append((at, float(item["beats"]), k))
    at += item["beats"]
  return out


@pytest.mark.parametrize("data,bars,keys", LANES, ids=IDS)
def test_the_chords_play_on_a_piano_and_the_bar_runs_under_all_of_them(data, bars, keys):
  score = lib.chord_lane_to_stream(data, BAR, 1)
  assert isinstance(score, music21.stream.Score)
  chords, hits = played(score)
  assert chords == wanted(data, keys)
  assert {k for _, k in hits} == {35, 38, 42}
  assert [s for s, k in hits if k == 35] == [2.0 * i for i in range(2 * bars)]
  assert [s for s, k in hits if k == 38] == [2.0 * i + 1 for i in range(2 * bars)]
  assert [s for s, k in hits if k == 42] == [i / 2 for i in range(8 * bars)]
  assert isinstance(score.parts[0].getInstrument(), music21.instrument.Piano)


@pytest.mark.parametrize("data,bars,keys", LANES, ids=IDS)
def test_one_tempo_runs_and_it_is_the_lanes(data, bars, keys):
  score = lib.chord_lane_to_stream(data, BAR, 2)
  assert tempos(score) == [data["tempo_bpm"]]
  assert [m.number for m in score.recurse().getElementsByClass(music21.tempo.MetronomeMark)] == [data["tempo_bpm"]]


@pytest.mark.parametrize("data,bars,keys", LANES, ids=IDS)
def test_every_part_has_the_same_bars(data, bars, keys):
  for n in (1, 3):
    score = lib.chord_lane_to_stream(data, BAR, n)
    assert len(score.parts) == 4
    assert [len(p.recurse().getElementsByClass(music21.meter.TimeSignature)) for p in score.parts] == [1, 1, 1, 1]
    for part in score.parts:
      measures = list(part.getElementsByClass(music21.stream.Measure))
      assert [m.number for m in measures] == list(range(1, bars * n + 1))
      assert [float(m.duration.quarterLength) for m in measures] == [4.0] * (bars * n)


@pytest.mark.parametrize("data,bars,keys", LANES, ids=IDS)
def test_n_plays_the_whole_again_from_the_next_bar_line(data, bars, keys):
  once, thrice = (played(lib.chord_lane_to_stream(data, BAR, n)) for n in (1, 3))
  assert thrice[0] == [(s + 4.0 * bars * i, d, k) for i in range(3) for s, d, k in once[0]]
  assert thrice[1] == sorted((s + 4.0 * bars * i, k) for i in range(3) for s, k in once[1])


def test_without_drums_the_chords_play_alone():
  score = lib.chord_lane_to_stream(UNEVEN)
  assert len(score.parts) == 1
  assert played(score) == (wanted(UNEVEN, UNEVEN_KEYS), [])
  assert tempos(score) == [90]


def test_a_bar_in_three_four_gives_the_chords_its_bars():
  waltz = {**BAR, "time_signature": "3/4", "steps": 12, "channels": {"kick": [i == 0 for i in range(12)]}}
  score = lib.chord_lane_to_stream(FOUR, waltz)
  assert {t.ratioString for t in score.recurse().getElementsByClass(music21.meter.TimeSignature)} == {"3/4"}
  chords, hits = played(score)
  assert chords == wanted(FOUR, FOUR_KEYS)
  assert hits == [(3.0 * i, 35) for i in range(6)]


@pytest.mark.parametrize("name,keys,spelled", [
  ("G♭", (66, 70, 73), ["G-4", "B-4", "D-5"]), ("B°", (71, 74, 77), ["B4", "D5", "F5"]), ("Bdim", (71, 74, 77), ["B4", "D5", "F5"]),
  ("C+", (60, 64, 68), ["C4", "E4", "G#4"]), ("Caug", (60, 64, 68), ["C4", "E4", "G#4"]), ("F♯m", (66, 69, 73), ["F#4", "A4", "C#5"]),
  ("B#", (72, 76, 79), ["B#4", "D##5", "F##5"]), ("Abm", (68, 71, 75), ["A-4", "C-5", "E-5"]), ("Bbb", (69, 73, 76), ["B--4", "D-5", "F-5"]),
])
def test_a_chord_name_is_spelled_in_thirds(name, keys, spelled):
  chord = lib.chord_lane_to_stream(lane(100, (name, 4))).recurse().getElementsByClass(music21.chord.Chord).first()
  assert tuple(p.midi for p in chord.pitches) == keys
  assert [p.nameWithOctave for p in chord.pitches] == spelled


def test_the_lane_and_the_bar_are_not_changed():
  data, bar = copy.deepcopy(UNEVEN), copy.deepcopy(BAR)
  lib.chord_lane_to_stream(data, bar, 2)
  assert (data, bar) == (UNEVEN, BAR)


def test_a_recipe_reaches_the_verb():
  code = f"def compute(context):\n  return chord_lane_to_stream(data={UNEVEN!r}, drums={BAR!r}, n=2)\n"
  _, score = exec_python(code, {}, None, args=())
  payload = serialize_result(score)
  assert payload["type"] == serialize_result(lib.rhythm_data_to_stream(BAR))["type"]
  assert played(score) == played(lib.chord_lane_to_stream(UNEVEN, BAR, 2))
  json.dumps(payload)


@pytest.mark.parametrize("data,drums,n,says", [
  ("C F G C", BAR, 1, "data must be a chord lane"),
  ({"kind": "phrase", "tempo_bpm": 90, "chords": []}, BAR, 1, "kind"),
  ({"tempo_bpm": 90}, BAR, 1, "chords"),
  ({"tempo_bpm": 90, "chords": []}, BAR, 1, "chords"),
  ({"chords": [{"chord": "C", "beats": 4}]}, BAR, 1, "tempo_bpm"),
  (lane(0, ("C", 4)), BAR, 1, "tempo_bpm"),
  (lane(True, ("C", 4)), BAR, 1, "tempo_bpm"),
  (lane(100, ("C", 4), ("H", 4)), BAR, 1, "chord 2"),
  (lane(100, ("C7", 4)), BAR, 1, "'C7'"),
  (lane(100, ("C", 4), ("F", 0)), BAR, 1, "chord 2"),
  (lane(100, ("C", "4")), BAR, 1, "beats"),
  (lane(100, ("C", float("inf"))), BAR, 1, "beats"),
  ({"tempo_bpm": 90, "chords": ["C"]}, BAR, 1, "chord 1"),
  (FOUR, "backbeat", 1, "drums"),
  (FOUR, {**BAR, "time_signature": None}, 1, "time_signature"),
  (FOUR, {"instrument": "Flute", "notes": []}, 1, "drums"),
  (FOUR, BAR, 0, "n must be"),
  (FOUR, BAR, 1.5, "n must be"),
  (FOUR, BAR, True, "n must be"),
])
def test_what_it_cannot_play_is_said_in_plain_words(data, drums, n, says):
  with pytest.raises(ValueError, match="chord_lane_to_stream") as e:
    lib.chord_lane_to_stream(data, drums, n)
  assert says in str(e.value)
