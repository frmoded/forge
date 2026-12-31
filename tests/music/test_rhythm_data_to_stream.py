"""Beat-as-data Phase 1 (drain 2026-10-03-0930): rhythm_data_to_stream converts the
rhythm_box widget's exported JSON into a Score with one percussion Part per channel."""
import pytest
from music21 import note, tempo, meter

from forge.music import lib

from ._helpers import every_bar_signed


def _data(**over):
  d = {
    "time_signature": "4/4", "steps": 16, "group_size": 4,
    "swing_pct": 0, "tempo_bpm": 120,
    "channels": {"kick": [False] * 16},
  }
  d.update(over)
  return d


def _hits(part):
  f = part.flatten()
  return [(float(n.offset), float(n.quarterLength)) for n in f.notes]


def _rests(part):
  f = part.flatten()
  return [(float(r.offset), float(r.quarterLength)) for r in f.getElementsByClass(note.Rest)]


def _four_on_floor():
  return [i % 4 == 0 for i in range(16)]


def test_single_channel_hit_placement_is_exact():
  score = lib.rhythm_data_to_stream(_data(channels={"kick": _four_on_floor()}))
  assert len(score.parts) == 1
  # Four hits on the beats: onsets 0,1,2,3 (unchanged). Updated 2026-10-05 (drain 2026-10-05-2100 §1(e)): hits are now WRITTEN as long as the gap to the next hit in the channel
  # (notation only). The onsets asserted here are the ones this test always pinned; only the written lengths changed.
  # Each is written a quarter long (the gap to the next hit; the last one runs to the bar line) — it used to be a 16th + rests.
  assert _hits(score.parts[0]) == [(0.0, 1.0), (1.0, 1.0), (2.0, 1.0), (3.0, 1.0)]


def test_runs_of_false_steps_coalesce_into_one_rest():
  """A run of rest steps is ONE Rest, not one per step. Updated 2026-10-05 (drain 2026-10-05-2100 §1(e)): a hit's written
  length now covers the rests after it, so the only rests left are LEADING ones. The coalescing is therefore pinned on a leading
  run: four rest steps before the first hit = one 1.0 rest, not four 0.25 rests."""
  late = [i in (4, 8, 12) for i in range(16)]
  score = lib.rhythm_data_to_stream(_data(channels={"kick": late}))
  assert _rests(score.parts[0]) == [(0.0, 1.0)]
  assert _hits(score.parts[0]) == [(1.0, 1.0), (2.0, 1.0), (3.0, 1.0)]
  # and a channel whose hits already cover the bar has no rests at all
  assert _rests(lib.rhythm_data_to_stream(_data(channels={"kick": _four_on_floor()})).parts[0]) == []


def test_multi_channel_each_channel_is_its_own_part_with_its_instrument():
  d = _data(channels={
    "kick": _four_on_floor(),
    "snare": [i in (4, 12) for i in range(16)],
    "hihat": [True] * 16,
  })
  score = lib.rhythm_data_to_stream(d)
  assert len(score.parts) == 3
  names = [p.getInstrument().instrumentName for p in score.parts]
  assert names == ["Kick", "Snare", "Closed Hi-Hat"]
  assert [len(_hits(p)) for p in score.parts] == [4, 2, 16]
  assert _hits(score.parts[1]) == [(1.0, 2.0), (3.0, 1.0)]          # onsets 1.0 and 3.0 as before; written 2.0 (gap) and 1.0 (to the bar line)


def test_all_false_channel_is_one_bar_of_rest_and_no_notes():
  score = lib.rhythm_data_to_stream(_data(channels={"snare": [False] * 16}))
  part = score.parts[0]
  assert _hits(part) == []
  assert _rests(part) == [(0.0, 4.0)]


def test_waltz_three_four_uses_twelve_steps_and_a_three_beat_bar():
  d = _data(time_signature="3/4", steps=12, channels={"kick": [i in (0, 4, 8) for i in range(12)]})
  part = lib.rhythm_data_to_stream(d).parts[0]
  assert _hits(part) == [(0.0, 1.0), (1.0, 1.0), (2.0, 1.0)]        # onsets as before; a quarter each (was a 16th + rests)
  assert _rests(part) == []
  assert part.getElementsByClass("Measure")[0].duration.quarterLength == 3.0   # bar is 3.0 long, not 4.0


def test_every_part_carries_time_signature_and_tempo_on_measure_one():
  d = _data(tempo_bpm=96, channels={"kick": _four_on_floor(), "hihat": [True] * 16})
  for part in lib.rhythm_data_to_stream(d).parts:
    f = part.flatten()
    assert [m.number for m in f.getElementsByClass(tempo.MetronomeMark)] == [96]
    assert [t.ratioString for t in f.getElementsByClass(meter.TimeSignature)] == ["4/4"]


def test_hits_land_on_the_channel_ten_percussion_pitch_of_their_instrument():
  d = _data(channels={"kick": [True] + [False] * 15, "snare": [True] + [False] * 15,
                      "hihat": [True] + [False] * 15})
  midis = [p.flatten().notes[0].pitch.midi for p in lib.rhythm_data_to_stream(d).parts]
  assert midis == [35, 38, 42]   # BassDrum default percMapPitch, snare, closed hi-hat


def test_placement_matches_drum_chorus_own_bar_construction():
  """Anti-divergence guard (prompt §8: ONE hit/rest placement algorithm). In 12/8 (bar 6.0 ql,
  step 0.5 = an eighth) with kick on offsets 0 and 3.0, drum_chorus('standard') bar 1 kick and
  this converter's kick must produce identical (offset, length) hits and rests."""
  steps = 12
  kick_steps = [i in (0, 6) for i in range(steps)]
  mine = lib.rhythm_data_to_stream(
    _data(time_signature="12/8", steps=steps, group_size=3, channels={"kick": kick_steps})
  ).parts[0]
  theirs = lib.drum_chorus(profile="standard").parts[0]       # first Part is the kick
  assert theirs.getInstrument().instrumentName == "Kick"
  bar1 = theirs.getElementsByClass("Measure")[0]
  their_hits = [(float(n.offset), float(n.quarterLength)) for n in bar1.notes]
  their_rests = [(float(r.offset), float(r.quarterLength)) for r in bar1.getElementsByClass(note.Rest)]
  # Updated 2026-10-05 (drain 2026-10-05-2100 §1(e)): drum_chorus still writes one-step hits followed by rests, while the
  # converter now writes each hit as long as the gap to the next. What this guard exists to prove — ONE hit-placement
  # algorithm — is the ONSETS, so compare those; test_rhythm_notation.py pins that the converter delegates to play_at_offsets.
  assert [off for off, _ in _hits(mine)] == [off for off, _ in their_hits]
  assert _hits(mine) == [(0.0, 3.0), (3.0, 3.0)]
  assert their_rests and not _rests(mine)


def test_composes_with_voices_and_sequence_unchanged():
  a = lib.rhythm_data_to_stream(_data(channels={"kick": _four_on_floor(), "hihat": [True] * 16}))
  b = lib.rhythm_data_to_stream(_data(channels={"snare": [i in (4, 12) for i in range(16)]}))
  layered = lib.voices(a, b)
  assert len(layered.parts) == 3
  seq = lib.sequence(a, b)
  # Same-instrument parts merge across inputs; kick/hihat/snare each span 2 bars (one rest bar + one played).
  assert all(len(p.getElementsByClass("Measure")) == 2 for p in seq.parts)


def test_registered_as_a_music_domain_chip():
  from forge.core import executor
  assert callable(executor._domain_globals_for(["music"])["rhythm_data_to_stream"])


@pytest.mark.parametrize("bad, why", [
  (lambda d: d.pop("channels"), "missing field"),
  (lambda d: d.update(channels={"cowbell": [False] * 16}), "unknown channel"),
  (lambda d: d.update(channels={"kick": [False] * 15}), "wrong length"),
  (lambda d: d.update(group_size=5), "group_size not dividing steps"),
  (lambda d: d.update(steps=0), "non-positive steps"),
  (lambda d: d.update(swing_pct=101), "swing out of range"),
  (lambda d: d.update(channels={}), "empty channels"),
])
def test_invalid_data_raises_value_error_instead_of_guessing(bad, why):
  d = _data()
  bad(d)
  with pytest.raises(ValueError):
    lib.rhythm_data_to_stream(d)


def test_non_dict_input_raises():
  with pytest.raises(ValueError):
    lib.rhythm_data_to_stream("not a dict")


# ---------------------------------------------------------------------------------------------------
# Beat-as-data Phases 2+3 (drain 2026-10-04-2330): per-step velocity in the schema, and accent_mask.
# ---------------------------------------------------------------------------------------------------
import copy
import os
import tempfile

from music21 import converter


def _vels(part):
  """Per-hit velocities in the part, in time order (in-memory Note.volume.velocity)."""
  return [n.volume.velocity for n in part.flatten().notes]


def _midi_velocities_by_pitch(score):
  """Write the score to a real MIDI file and parse it back: {midi pitch: [velocity, ...] in time order}.
  The GM drum slot identifies the channel (kick 35 / snare 38 / closed hi-hat 42), so this reads what a
  MIDI player would actually play, not just the in-memory Note.volume."""
  fp = os.path.join(tempfile.mkdtemp(), "beat.mid")
  score.write("midi", fp=fp)
  out = {}
  for n in sorted(converter.parse(fp).flatten().notes, key=lambda n: float(n.offset)):
    # channel-10 hits parse back as Unpitched; the stored instrument's percMapPitch is the GM drum slot
    out.setdefault(n.storedInstrument.percMapPitch, []).append(n.volume.velocity)
  return out


def _rock():
  return {
    "time_signature": "4/4", "steps": 16, "group_size": 4, "swing_pct": 0, "tempo_bpm": 100,
    "channels": {
      "kick":  [i in (0, 8) for i in range(16)],
      "snare": [i in (4, 12) for i in range(16)],
      "hihat": [i % 2 == 0 for i in range(16)],
    },
  }


def _synco():
  return {
    "time_signature": "4/4", "steps": 16, "group_size": 4, "swing_pct": 0, "tempo_bpm": 100,
    "channels": {
      "kick":  [i in (0, 3, 10) for i in range(16)],
      "snare": [i in (7, 12) for i in range(16)],
      "hihat": [i in (2, 6, 10, 14) for i in range(16)],
    },
  }


# ---- schema: a step may be false/0 (rest), true (default velocity), or an int 1-127 -----------------

def test_int_step_values_become_hits_at_that_velocity_and_zero_or_false_are_rests():
  steps = [100, 0, False, 64, True, 0, 0, 0] + [False] * 8
  part = lib.rhythm_data_to_stream(_data(channels={"snare": steps})).parts[0]
  assert [off for off, _ in _hits(part)] == [0.0, 0.75, 1.0]        # steps 0, 3, 4; steps 1,2,5.. are rests
  assert _vels(part) == [100, 64, 90]                               # plain True in a mixed channel = 90


def test_plain_true_in_a_mixed_channel_uses_music21s_real_default_velocity_90_explicitly():
  # music21 leaves Note.volume.velocity None and its MIDI writer plays 90; the converter now sets 90
  # explicitly so a mixed channel is deterministic. Pin the number against the real MIDI writer.
  d = _data(channels={"kick": [True, True] + [False] * 14})
  plain = _midi_velocities_by_pitch(lib.rhythm_data_to_stream(d))[35]
  d["channels"]["kick"][1] = 120
  mixed = _midi_velocities_by_pitch(lib.rhythm_data_to_stream(d))[35]
  assert plain == [90, 90]
  assert mixed == [90, 120]


def test_all_boolean_data_is_unchanged_no_velocity_is_set():
  """Prompt §8: existing all-boolean data must behave identically — velocities are left untouched
  (None in memory, music21's default 90 on the wire), exactly as before this drain."""
  score = lib.rhythm_data_to_stream(_data(channels={"kick": _four_on_floor(), "hihat": [True] * 16}))
  for part in score.parts:
    assert set(_vels(part)) == {None}
  assert set(_midi_velocities_by_pitch(score)[42]) == {90}


def test_velocity_one_and_one_twenty_seven_are_the_inclusive_bounds():
  part = lib.rhythm_data_to_stream(_data(channels={"kick": [1, 127] + [0] * 14})).parts[0]
  assert _vels(part) == [1, 127]


@pytest.mark.parametrize("bad", ["x", "true", 1.5, 90.0, -1, 128, 1000, None, [1], {"v": 1}])
def test_invalid_step_values_raise_naming_channel_and_step_index(bad):
  steps = [False] * 16
  steps[5] = bad
  with pytest.raises(ValueError) as e:
    lib.rhythm_data_to_stream(_data(channels={"snare": steps}))
  msg = str(e.value)
  assert msg.startswith("rhythm_data_to_stream:")
  assert "'snare'" in msg and "step 5" in msg


def test_velocities_reach_the_written_midi_file_per_hit_in_step_order():
  d = _data(channels={"hihat": [120, 0, 60, 0, 90, 0, 30, 0] + [0] * 8, "kick": [True] + [False] * 15})
  by_pitch = _midi_velocities_by_pitch(lib.rhythm_data_to_stream(d))
  assert by_pitch[42] == [120, 60, 90, 30]
  assert by_pitch[35] == [90]


def test_velocity_is_per_channel_one_channels_ints_do_not_leak_into_another():
  d = _data(channels={"kick": [100] + [False] * 15, "snare": [True] + [False] * 15})
  score = lib.rhythm_data_to_stream(d)
  assert _vels(score.parts[0]) == [100]
  assert _vels(score.parts[1]) == [None]


# ---- accent_mask -------------------------------------------------------------------------------------

def test_accent_mask_hand_worked_straight_rock_by_syncopated():
  out = lib.accent_mask(_rock(), _synco())
  ch = out["channels"]
  hit_vel = lambda name: [v for v in ch[name] if v]
  assert hit_vel("kick") == [112, 72]
  assert hit_vel("snare") == [72, 112]
  assert hit_vel("hihat") == [112, 112, 72, 112, 72, 112, 112, 112]


def test_accent_mask_keeps_rests_exactly_where_base_has_them():
  out = lib.accent_mask(_rock(), _synco())
  for name, base_steps in _rock()["channels"].items():
    assert [bool(v) for v in out["channels"][name]] == [bool(v) for v in base_steps]
    assert all(v is False or v == 0 for v, b in zip(out["channels"][name], base_steps) if not b)


def test_accent_mask_keeps_base_metadata_and_channel_names():
  base = _rock()
  base.update(swing_pct=25, tempo_bpm=87)
  mask = _synco()
  mask.update(swing_pct=60, tempo_bpm=200)
  out = lib.accent_mask(base, mask)
  assert (out["time_signature"], out["steps"], out["group_size"]) == ("4/4", 16, 4)
  assert out["swing_pct"] == 25 and out["tempo_bpm"] == 87          # base wins (first input wins)
  assert list(out["channels"]) == ["kick", "snare", "hihat"]


def test_accent_mask_mask_hit_is_the_union_across_all_mask_channels():
  base = {**_rock(), "channels": {"hihat": [True] * 16}}
  mask = {**_synco(), "channels": {"kick": [i == 1 for i in range(16)], "snare": [i == 2 for i in range(16)]}}
  out = lib.accent_mask(base, mask)
  accented = [i for i, v in enumerate(out["channels"]["hihat"]) if v == 112]
  assert accented == [1, 2]                                         # a union, not an intersection


def test_accent_mask_mask_channel_restricts_the_mask_to_that_one_channel():
  base = {**_rock(), "channels": {"hihat": [True] * 16}}
  out = lib.accent_mask(base, _synco(), mask_channel="kick")
  assert [i for i, v in enumerate(out["channels"]["hihat"]) if v == 112] == [0, 3, 10]
  out = lib.accent_mask(base, _synco(), mask_channel="snare")
  assert [i for i, v in enumerate(out["channels"]["hihat"]) if v == 112] == [7, 12]


def test_accent_mask_unknown_mask_channel_raises():
  with pytest.raises(ValueError, match="accent_mask.*'cowbell'"):
    lib.accent_mask(_rock(), _synco(), mask_channel="cowbell")


def test_accent_mask_custom_accent_and_normal_values():
  out = lib.accent_mask(_rock(), _synco(), accent=127, normal=20)
  assert [v for v in out["channels"]["kick"] if v] == [127, 20]


def test_accent_mask_rests_stay_silent_even_where_the_mask_hits():
  base = {**_rock(), "channels": {"kick": [i == 8 for i in range(16)]}}
  mask = {**_synco(), "channels": {"kick": [True] * 16}}           # mask hits everywhere
  out = lib.accent_mask(base, mask)
  assert [v for v in out["channels"]["kick"] if v] == [112]
  assert sum(1 for v in out["channels"]["kick"] if v) == 1


def test_accent_mask_an_int_velocity_in_base_is_just_a_hit_and_is_overwritten():
  base = {**_rock(), "channels": {"kick": [33 if i in (0, 8) else 0 for i in range(16)]}}
  out = lib.accent_mask(base, _synco())
  assert [v for v in out["channels"]["kick"] if v] == [112, 72]


def test_accent_mask_never_mutates_its_inputs():
  base, mask = _rock(), _synco()
  base_before, mask_before = copy.deepcopy(base), copy.deepcopy(mask)
  out = lib.accent_mask(base, mask)
  assert base == base_before and mask == mask_before
  out["channels"]["kick"][0] = 1
  out["channels"]["kick"].append("x")
  assert base == base_before                                       # result shares no list with base


@pytest.mark.parametrize("field, value", [("steps", 12), ("time_signature", "3/4"), ("group_size", 2)])
def test_accent_mask_grid_mismatch_raises_naming_the_field(field, value):
  mask = _synco()
  if field == "steps":
    mask["channels"] = {k: v[:12] for k, v in mask["channels"].items()}
  mask[field] = value
  with pytest.raises(ValueError, match=rf"accent_mask.*{field}"):
    lib.accent_mask(_rock(), mask)


@pytest.mark.parametrize("kw", [{"accent": 0}, {"accent": 128}, {"accent": 1.5}, {"accent": True},
                                {"accent": "loud"}, {"normal": 0}, {"normal": 200}, {"normal": None}])
def test_accent_mask_validates_accent_and_normal_as_ints_1_to_127(kw):
  with pytest.raises(ValueError, match=r"accent_mask"):
    lib.accent_mask(_rock(), _synco(), **kw)


def test_accent_mask_rejects_non_dict_inputs_and_bad_steps_with_the_function_name():
  with pytest.raises(ValueError, match="accent_mask"):
    lib.accent_mask("nope", _synco())
  with pytest.raises(ValueError, match="accent_mask"):
    lib.accent_mask(_rock(), None)
  bad = _rock()
  bad["channels"]["kick"][3] = "x"
  with pytest.raises(ValueError, match=r"accent_mask.*'kick'.*step 3"):
    lib.accent_mask(bad, _synco())


def test_accent_mask_output_feeds_rhythm_data_to_stream_and_the_midi_carries_the_accents():
  score = lib.rhythm_data_to_stream(lib.accent_mask(_rock(), _synco()))
  by_pitch = _midi_velocities_by_pitch(score)
  assert by_pitch[35] == [112, 72]
  assert by_pitch[38] == [72, 112]
  assert by_pitch[42] == [112, 112, 72, 112, 72, 112, 112, 112]


def test_accent_mask_is_registered_as_a_music_domain_chip_in_both_executor_lists():
  from forge.core import executor
  assert callable(executor._domain_globals_for(["music"])["accent_mask"])
  # (not `is lib.accent_mask`: other suites reload the lib module, so identity is order-dependent)
  assert executor._FORGE_MUSIC_LIB_NAMES["accent_mask"].__name__ == "accent_mask"
  assert "accent_mask" in executor._MUSIC_LAZY_CHIP_NAMES


def test_the_two_example_notes_sequence_and_accented_compose_as_documented():
  """What rhythm_sequence / rhythm_accented do, via the real functions: sequence = two bars (straight
  rock then syncopated) with same-instrument staves merged; accented = one bar, accents per the mask."""
  seq = lib.sequence_list(sections=[lib.rhythm_data_to_stream(_rock()), lib.rhythm_data_to_stream(_synco())])
  assert [p.getInstrument().instrumentName for p in seq.parts] == ["Kick", "Snare", "Closed Hi-Hat"]
  for part in seq.parts:
    assert len(part.getElementsByClass("Measure")) == 2
  kick = seq.parts[0].flatten().notes
  assert [float(n.offset) for n in kick] == [0.0, 2.0, 4.0, 4.75, 6.5]   # rock 0,8 -> 0,2 ; synco 0,3,10 -> 4,4.75,6.5


# ---------------------------------------------------------------------------------------------------
# Beatbox Phase 3b (drain 2026-10-05-1800): accented hits are VISIBLE in the score. A hit whose int velocity is
# >= _RHYTHM_ACCENT_THRESHOLD (100) carries a music21 Accent articulation; nothing else does.
# ---------------------------------------------------------------------------------------------------
import hashlib
import re

from music21 import articulations as m21_articulations


def _accent_flags(part):
  """One bool per hit, in time order: does the note carry an Accent articulation?"""
  return [any(isinstance(a, m21_articulations.Accent) for a in n.articulations) for n in part.flatten().notes]


def _accent_count(score):
  return [sum(_accent_flags(p)) for p in score.parts]


def _midi_bytes(score):
  fp = os.path.join(tempfile.mkdtemp(), "x.mid")
  score.write("midi", fp=fp)
  return open(fp, "rb").read()


def _musicxml_normalised(score):
  """MusicXML with the volatile fields (encoding date, ids) removed, so two writes of the same score compare equal."""
  fp = os.path.join(tempfile.mkdtemp(), "x.xml")
  score.write("musicxml", fp=fp)
  raw = open(fp, "rb").read()
  raw = re.sub(rb"<encoding-date>.*?</encoding-date>", b"", raw)
  return re.sub(rb' id="[^"]*"', b"", raw)


def test_accent_threshold_is_a_named_module_constant_next_to_the_default_velocity():
  assert lib._RHYTHM_ACCENT_THRESHOLD == 100
  assert lib._RHYTHM_DEFAULT_VELOCITY == 90          # the default stays below the threshold on purpose


def test_accent_boundary_99_is_not_accented_100_is():
  part = lib.rhythm_data_to_stream(_data(channels={"snare": [99, 100, 101, 127, 1, 72] + [0] * 10})).parts[0]
  assert _accent_flags(part) == [False, True, True, True, False, False]


def test_all_boolean_data_has_no_articulations_at_all():
  score = lib.rhythm_data_to_stream(_data(channels={"kick": _four_on_floor(), "hihat": [True] * 16}))
  for part in score.parts:
    assert all(not n.articulations for n in part.flatten().notes)


def test_plain_true_in_a_mixed_channel_is_never_accented_even_though_it_plays_at_90():
  part = lib.rhythm_data_to_stream(_data(channels={"hihat": [True, 127, True, 100, True] + [0] * 11})).parts[0]
  assert _vels(part) == [90, 127, 90, 100, 90]
  assert _accent_flags(part) == [False, True, False, True, False]


def test_accent_mask_rock_by_syncopated_puts_the_marks_on_the_loud_hits():
  score = lib.rhythm_data_to_stream(lib.accent_mask(_rock(), _synco()))
  kick, snare, hat = (p for p in score.parts)
  assert _accent_flags(kick) == [True, False]
  assert _accent_flags(snare) == [False, True]
  assert _accent_flags(hat) == [True, True, False, True, False, True, True, True]
  assert _accent_count(score) == [1, 1, 6]


def test_accents_are_exactly_the_hits_with_velocity_at_or_above_the_threshold():
  score = lib.rhythm_data_to_stream(lib.accent_mask(_rock(), _synco()))
  for part in score.parts:
    assert _accent_flags(part) == [v >= lib._RHYTHM_ACCENT_THRESHOLD for v in _vels(part)]


def test_the_accent_mark_does_not_change_midi_velocity_or_timing():
  """music21's Accent carries a volumeShift (0.1) that its MIDI writer adds to the velocity: a bare Accent turns
  112 into 125 and 100 into 113. The mark must be notation only, so the converter zeroes the shift. Pin the
  written MIDI: every velocity exactly as authored, and identical bytes to the same data built WITHOUT marks."""
  d = _data(channels={"hihat": [127, 0, 112, 0, 100, 0, 99, 0, 72, 0, 90] + [0] * 5})
  score = lib.rhythm_data_to_stream(d)
  assert _accent_count(score) == [3]                                   # 127, 112, 100
  assert _midi_velocities_by_pitch(score)[42] == [127, 112, 100, 99, 72, 90]
  for p in score.parts:
    for n in p.flatten().notes:
      for a in n.articulations:
        assert a.volumeShift == 0
  unmarked = lib.rhythm_data_to_stream(d)
  for p in unmarked.parts:
    for n in p.flatten().notes:
      n.articulations = []
  assert _midi_bytes(score) == _midi_bytes(unmarked)


def test_the_accent_marks_reach_the_musicxml_the_score_is_drawn_from():
  xml = _musicxml_normalised(lib.rhythm_data_to_stream(lib.accent_mask(_rock(), _synco())))
  assert xml.count(b"<accent") == 8                                      # 1 + 1 + 6


def test_accent_marks_survive_sequence_list_and_voices_list():
  accented = lib.rhythm_data_to_stream(lib.accent_mask(_rock(), _synco()))
  plain = lib.rhythm_data_to_stream(_rock())
  seq = lib.sequence_list(sections=[accented, plain])
  assert [p.getInstrument().instrumentName for p in seq.parts] == ["Kick", "Snare", "Closed Hi-Hat"]
  assert _accent_count(seq) == [1, 1, 6]                                 # merged staves: marks from bar 1 only
  lay = lib.voices_list(sections=[accented, plain])
  assert _accent_count(lay) == [1, 1, 6, 0, 0, 0]                        # the plain rock layer stays unmarked


def test_all_boolean_output_bytes_are_pinned_after_the_deliberate_notation_change():
  """RE-PINNED 2026-10-05 (drain 2026-10-05-2100 §1(e)). The Iteration-56 golden (MIDI bytes + normalised MusicXML of the
  all-boolean rock / syncopated / multiplex / sequence pipelines) was byte-identical across the accent-mark change. This
  drain changes the WRITTEN durations on purpose (a hit is as long as the gap to the next hit), which legitimately moves the
  MIDI note-off times and rewrites the MusicXML note/rest elements, so those bytes changed. What must NOT have changed is
  proven separately and exactly in test_rhythm_notation.py: the parsed note-on events (offset, drum slot, velocity) and the
  accent marks equal the goldens captured from the pre-change code. These hashes pin the new bytes against further drift."""
  rock_s, synco_s = lib.rhythm_data_to_stream(_rock()), lib.rhythm_data_to_stream(_synco())
  h = lambda b: hashlib.sha256(b).hexdigest()[:16]
  assert h(_midi_bytes(rock_s)) == "e15076f494c7d596"
  assert h(_musicxml_normalised(rock_s)) == "dfa9e0b13e132246"
  assert h(_midi_bytes(synco_s)) == "d20266a6995e7ee5"
  assert h(_musicxml_normalised(synco_s)) == "afb9f67344417347"
  multiplex = lib.voices_list(sections=[rock_s, synco_s])
  assert h(_midi_bytes(multiplex)) == "4bf2f5745c32e107"
  assert h(_musicxml_normalised(multiplex)) == "e64f5f48e8f75f87"
  seq = every_bar_signed(lib.sequence_list(sections=[lib.rhythm_data_to_stream(_rock()), lib.rhythm_data_to_stream(_synco())]))     # 1344: the repeated time sign put back
  assert h(_midi_bytes(seq)) == "87331f81457a26d2"
  assert h(_musicxml_normalised(seq)) == "2ceca07ee9b21869"
  assert h(_midi_bytes(lib.rhythm_data_to_stream(lib.accent_mask(_rock(), _synco())))) == "db87212aeafe0b30"


# ---- channel ORDER is a display choice, never a Score choice (drain 2026-10-19-0900 §3; driver decision on Iteration 81) ------------------------
# The Rhythm Box's "Move ring" rewrites the ORDER of a note's `channels` keys. The Score must not follow it: `sequence()` merges staves by
# voice POSITION first (see canonical_voice_order), so two rhythm notes whose keys disagree would split into padded, misaligned staves.
import itertools

_CANONICAL = ["Kick", "Snare", "Closed Hi-Hat"]


def _names(score):
  return [p.getInstrument().instrumentName for p in score.parts]


def _signature(score):
  return [(p.getInstrument().instrumentName, _hits(p), _rests(p)) for p in score.parts]


def _reordered(data, order):
  return {**data, "channels": {k: data["channels"][k] for k in order}}


def test_staff_order_is_canonical_for_every_permutation_of_the_keys():
  base = _rock()
  for order in itertools.permutations(["kick", "snare", "hihat"]):
    score = lib.rhythm_data_to_stream(_reordered(base, order))
    assert _names(score) == _CANONICAL, f"keys {order} gave {_names(score)}"


def test_the_whole_world_vocabulary_has_one_canonical_order_too():
  steps = [i % 4 == 0 for i in range(16)]
  every = {c: steps for c in ("conga_low", "claves", "hihat", "bell", "snare", "conga_high", "kick")}
  names = _names(lib.rhythm_data_to_stream(_data(channels=every)))
  assert names == list(dict.fromkeys(_names(lib.rhythm_data_to_stream(_data(channels=dict(reversed(list(every.items()))))))))
  assert names[:3] == _CANONICAL, names


def test_a_key_reorder_changes_nothing_else_about_the_score():
  base = _synco()
  reference = _signature(lib.rhythm_data_to_stream(base))
  for order in itertools.permutations(["kick", "snare", "hihat"]):
    assert _signature(lib.rhythm_data_to_stream(_reordered(base, order))) == reference, order


def test_sequence_of_a_reordered_note_and_an_unreordered_one_keeps_one_stave_per_instrument():
  """rhythm_sequence is straight_rock then syncopated; Move-ring on one of them must not split the staves."""
  plain = lib.sequence_list([lib.rhythm_data_to_stream(_rock()), lib.rhythm_data_to_stream(_synco())])
  moved = lib.sequence_list([
    lib.rhythm_data_to_stream(_rock()),
    lib.rhythm_data_to_stream(_reordered(_synco(), ["snare", "kick", "hihat"])),
  ])
  assert _names(plain) == _CANONICAL
  assert _names(moved) == _CANONICAL
  assert [len(p.getElementsByClass("Measure")) for p in moved.parts] == [2, 2, 2]
  assert _signature(moved) == _signature(plain)


def test_non_vacuity_the_premise_is_real_sequence_does_split_staves_when_positions_disagree():
  """If this ever stops splitting, the canonical-order guard above is no longer protecting anything."""
  a = lib.rhythm_data_to_stream(_rock())
  b_parts = list(reversed(lib.rhythm_data_to_stream(_synco()).parts))     # the same instruments, positions swapped by hand
  b = lib.voices(*b_parts)
  assert len(lib.sequence(a, b).parts) > 3


def test_unknown_channels_still_raise_whatever_the_order():
  with pytest.raises(ValueError):
    lib.rhythm_data_to_stream(_data(channels={"kick": [False] * 16, "cowbellz": [False] * 16}))
