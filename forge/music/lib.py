"""Composition helpers for snippets.

These functions are pre-injected into the snippet namespace by the executor
(see _FORGE_MUSIC_LIB_NAMES in forge.core.executor). They wrap common
music21 patterns — bar building, voice combination, sequencing, scales,
and repetition — so snippet authors can express compositions in a few
lines without re-deriving the boilerplate each time.

All composition operations return Score (uniform return type hides the
Part/Score asymmetry of music21). `bar` returns Measure because it's a
building block, not a finished artifact.
"""
from __future__ import annotations

import bisect
import copy
import functools
import json
import math
import os
import re
from collections.abc import Sequence
from typing import Optional, Union

# v0.2.171 — split the multi-name music21 import so a single missing
# submodule (e.g. partial pyodide wheel) doesn't kill the whole forge.music.lib
# import. Each line is independent; if `tempo` (added in v0.2.166) isn't
# available, the others still load and the chips that don't need tempo still
# work.
#
# CW-forge-music-lib-defer-music21-imports (drain 2026-07-23-1000) —
# guarded to match the surrounding tempo/chord/harmony/duration/roman/
# scale pattern. In pyodide the music21 wheel mounts LATE (after
# executor-load AND sometimes after first `_domain_globals_for('music')`
# lazy retry), so this batch that was previously "considered core /
# guaranteed" also demonstrably fails at module load. Fallback binds
# each name to None; annotations are lazy strings under `from __future__
# import annotations` so signatures still parse; StreamLike guard below
# handles the one module-level runtime use of these names.
try:
  from music21 import clef, instrument, key, meter, note, pitch, stream
except ImportError:
  clef = instrument = key = meter = note = pitch = stream = None
try:
  from music21 import tempo
except ImportError:
  tempo = None

# v0.7.0 — additional music21 submodules used by the promoted
# forge-music library notes (form/chord, harmony for chord symbols,
# duration for explicit Duration objects, roman for Roman-numeral
# resolution). Each import is independent so a partial wheel doesn't
# kill the rest of lib.
try:
  from music21 import chord
except ImportError:
  chord = None
# CW 1210 — build_chord's interval-stacking (transpose by a stacked
# interval per chord degree) needs music21.interval directly; nothing
# in this file imported it before now.
try:
  from music21 import interval
except ImportError:
  interval = None
# CW 1655 — render_graded_scale's TextExpression verdict overlay needs
# music21.expressions directly; nothing in this file imported it before.
try:
  from music21 import expressions
except ImportError:
  expressions = None
try:
  from music21 import harmony
except ImportError:
  harmony = None
try:
  from music21 import duration
except ImportError:
  duration = None
try:
  from music21 import roman
except ImportError:
  roman = None
try:
  from music21 import scale
except ImportError:
  scale = None
# CW-forge-music-lib-hygiene-l531-consolidation-plus-friendly-error
# (drain 2026-07-23-1310) — consolidated from mid-file (was near
# _VELOCITY_PROFILES ~L531) into the top-of-file batch alongside
# sibling guards for consistency.
try:
  from music21 import dynamics
except ImportError:
  dynamics = None

# Standard-library random — needed by guitar_solo_chorus / vocal_phrase_*
# library notes (v0.7.0 promotion). Imported under a private alias so
# the public lib namespace doesn't shadow callers' own `random`.
import random as _random


# CW-forge-music-lib-hygiene-l531-consolidation-plus-friendly-error
# (drain 2026-07-23-1310) — friendly runtime error for the transient
# wheel-mount race window.
#
# Post-drain-2026-07-23-1000, `forge.music.lib` is importable even
# without music21 mounted in pyodide — the sentinel names (note,
# stream, pitch, ...) are set to None at import time and rebound to
# real modules when the executor's lazy-retry re-executes the module
# top-level once the wheel finishes mounting.
#
# If a snippet calls a chip function DURING the wheel-mount race
# window (very small, but observable on cold-start), the chip body
# dereferences `note.Note(...)` or `stream.Score(...)` on the None
# sentinels, producing a raw NameError / AttributeError that surfaces
# to the user as noise. This helper is called at the top of chip
# functions; if music21 is not yet available, it raises a RuntimeError
# with an actionable message. Surfaced to the Forge panel via
# the executor's standard error propagation per Diagnostics-in-primary-
# surface HARD RULE (no console.warn, no Notice toast — the message
# IS the load-bearing signal).
# CW-forge-music-lib-add-rhythmic-line-tier-1 (drain 2026-08-05-0730).
# Shorthand duration names, in quarter-note units. A dict rather than a
# parser so adding a name is a one-line edit and every accepted spelling
# is visible in one place. Rest spellings are the note spelling plus
# "r" — the suffix is generated below rather than listed, so a new
# duration cannot ship with its rest form accidentally missing.
_RHYTHM_SHORTHAND: dict[str, float] = {
  "w": 4.0,    # whole
  "h": 2.0,    # half
  "q": 1.0,    # quarter
  "e": 0.5,    # eighth
  "s": 0.25,   # sixteenth
  "dq": 1.5,   # dotted quarter
  "de": 0.75,  # dotted eighth
}


def _edition_lacks_music21():
  """True when the runtime says it belongs to an edition that never ships music21 (the Lean edition).

  The plugin sets FORGE_EDITION ("lean" | "music") in the Pyodide runtime (the bootstrap block in
  forge-client-obsidian/src/pyodide-host.ts, next to the library-order interpolation). Anything else, including
  unset (a headless engine, a test), means "unknown": music21 being absent there is a load-timing or install
  problem, not an edition fact, so the caller keeps the existing "wait" message. Read at CALL time, so it also
  survives the executor's lazy re-import of this module."""
  return os.environ.get("FORGE_EDITION") == "lean"


def _require_music21():
  """Raise a friendly RuntimeError if music21 sentinels are None.

  Checked pair: `note` and `stream` (the two most-used submodules).
  If wheel-mount is in progress, either all seven are None or all
  seven are real; a partial state persisting past this check is not
  observed in pyodide and defending against it costs readability.

  Two different absences, two different messages (drain 2026-10-05-2330): on the Lean edition music21 will NEVER
  load, so "wait a few seconds and retry" is a dead end and the message says the edition does not include music
  and names the Music edition; anywhere else absence means the wheel is still loading and the existing "wait"
  message stands. music21 present is never an error, whatever the edition flag says.
  """
  if note is None or stream is None:
    if _edition_lacks_music21():
      raise RuntimeError(
        "Music features are not included in the Lean edition of Forge Actions. "
        "Install the Music edition to run music notes."
      )
    raise RuntimeError(
      "music21 is not yet mounted in this pyodide runtime. "
      "This usually resolves within a few seconds of plugin startup — "
      "please wait for the music21 wheel to finish loading and retry."
    )

# CW-forge-music-lib-defer-music21-imports (drain 2026-07-23-1000) —
# StreamLike is the ONLY module-level runtime use of the music21 names
# guarded above (annotation heads at L67, L104, etc are lazy strings
# under `from __future__ import annotations` so they don't count). With
# `stream = None` on the ImportError fallback, evaluating
# `Union[stream.Score, ...]` here fails with `AttributeError: 'NoneType'`.
# Fallback to `object` for the None case; annotations remain string
# form + resolve lazily once music21 is available.
if stream is not None:
  StreamLike = Union[stream.Score, stream.Part, stream.Measure, stream.Stream]
else:
  StreamLike = object


def bar(
  *items: note.GeneralNote,
  time_signature: meter.TimeSignature | None = None,
  number: int | None = None,
) -> stream.Measure:
  """Build a Measure from notes/rests, padding with a trailing Rest if the
  items are shorter than the bar length. Defaults to 4/4.

  Common item fills (quarterLength durations):
    Quarter notes: 4 items of duration=1.0 in 4/4 (4 quarters)
    8th notes:     8 items of duration=0.5
    16th notes:    16 items of duration=0.25
    Mixed dotted:  duration=0.375 (dotted 8th) + duration=0.125 (16th),
                   repeated fills a beat
  """
  _require_music21()
  ts = time_signature if time_signature is not None else meter.TimeSignature('4/4')
  bar_ql = ts.barDuration.quarterLength

  total_ql = sum(item.duration.quarterLength for item in items)
  if total_ql > bar_ql:
    raise ValueError(
      f"bar(): items total {total_ql} quarterLength but bar is {bar_ql}. "
      f"Trim items or remove some to fit."
    )

  m = stream.Measure()
  if number is not None:
    m.number = number
  m.append(ts)
  for item in items:
    m.append(copy.deepcopy(item))

  remaining = bar_ql - total_ql
  if remaining > 0:
    m.append(note.Rest(quarterLength=remaining))
  return m


def voices(
  *streams: StreamLike,
  instruments: list[str] | None = None,
) -> stream.Score:
  """Combine streams as simultaneous Parts in a single Score. Each input
  contributes one or more Parts: a multi-Part Score unpacks into all its
  Parts, anything else contributes one Part. If `instruments` is given, it
  must align with `streams` by index — each name is assigned (via
  instrument.fromString) to every Part contributed by that input."""
  _require_music21()
  if instruments is not None and len(instruments) != len(streams):
    raise ValueError(
      f"instruments length ({len(instruments)}) must match streams length "
      f"({len(streams)})"
    )

  score = stream.Score()
  for idx, s in enumerate(streams):
    parts = _extract_parts(s)
    inst_name = instruments[idx] if instruments is not None else None
    for part in parts:
      if inst_name is not None:
        part.insert(0, instrument.fromString(inst_name))
      score.insert(0, part)
  return score


def _instrument_key(part: stream.Part) -> str:
  """Return a string key identifying the part's instrument for grouping
  in sequence(). Parts with no instrument share an empty-string key.

  For percussion instruments that carry a `percMapPitch` (used to
  encode articulation on a shared class — e.g., `HiHatCymbal` with
  pmp 42 for closed vs pmp 46 for open, or `TomTom` with pmp 41 for
  low vs pmp 47 for mid), the pitch is included in the key so
  same-class-different-articulation instruments don't collide
  during grouping. Forge-music v0.3.9 — fixes the silent open→closed
  hi-hat merge in sequence() that motivated the percussion_lab
  canonical 7-part workaround.

  Non-percussion instruments (Vocalist, ElectricGuitar, etc.) carry
  no percMapPitch attribute and produce the bare class-name key
  unchanged."""
  inst = next((el for el in part.elements
               if isinstance(el, instrument.Instrument)), None)
  if inst is None:
    return ''
  base = type(inst).__name__
  pmp = getattr(inst, 'percMapPitch', None)
  if pmp is not None:
    return f"{base}:{pmp}"
  return base


def _name_time_once(part):
  """2026-12-31-1344: a stave names its time in its first bar and again only where it really changes: a sign that says what the one before it says goes (in place)."""
  before = None
  for holder in list(part.getElementsByClass(stream.Measure)) or [part]:
    for sign in list(holder.getElementsByClass(meter.TimeSignature)):
      says = (sign.ratioString, sign.symbol, str(sign.displaySequence), str(sign.beamSequence))          # 4/4 and C, 8/8 and 3+3+2/8 are not the same sign
      if says == before:
        holder.remove(sign)
      before = says


def sequence(*streams: StreamLike) -> stream.Score:
  """Concatenate streams in time and return a Score.

  For each voice position across the inputs, parts are grouped by
  instrument identity. Each unique instrument at a position becomes its
  own continuous output stave; inputs whose part at that position has a
  different instrument (or no part at all) are filled with rest measures
  matching the input's bar count and time signature.

  Measures are renumbered sequentially in each output stave. A stave names its
  time signature once, and again only where it changes.

  Concretely: a song that sequences vocal choruses [harm-Piano, vocal-
  Vocalist] with an instrumental chorus [harm-Piano, solo-ElectricGuitar]
  produces three continuous staves — one each for Piano, Vocalist, and
  ElectricGuitar — with rests where each is inactive. Sections with the
  SAME instrument at a position merge into one stave; sections with
  DIFFERENT instruments at the same position split into separate staves.

  An input without measures (chord_stream) lasts as many bars as its notes
  need: the next input starts on the bar line after it, and a stave that would
  mix its loose notes with measures gets them in measures (2026-12-24-1265)."""
  _require_music21()
  if not streams:
    return stream.Score()

  per_input_parts = [_extract_parts(s) for s in streams]
  n_voices = max(len(parts) for parts in per_input_parts)

  # Per-input padding metadata: bar count, bar_ql, plus the actual
  # TimeSignature and Key objects from the input. The latter two are needed
  # so that when an output stave starts with padded rest measures (e.g., the
  # ElectricGuitar stave when only the third of four sections plays guitar),
  # the leading measure still declares a time signature. Without one,
  # MusicXML emits a part whose first measure has no <time>, and Verovio
  # falls back to 4/4 — the rests look wrong and bars 1..N appear empty
  # even when later measures (with their own <time>) carry actual notes.
  per_input_padding = []
  for parts in per_input_parts:
    n_bars = 0
    bar_ql = 4.0
    ts_obj = None
    ks_obj = None
    for part in parts:
      measures = list(part.getElementsByClass(stream.Measure))
      if measures:
        n_bars = len(measures)
        first_ts = next(
          (el for m in measures for el in m
           if isinstance(el, meter.TimeSignature)),
          None,
        )
        first_ks = next(
          (el for m in measures for el in m
           if isinstance(el, key.Key)),
          None,
        )
        if first_ts is not None:
          bar_ql = first_ts.barDuration.quarterLength
          ts_obj = first_ts
        if first_ks is not None:
          ks_obj = first_ks
        break
    per_input_padding.append((n_bars, bar_ql, ts_obj, ks_obj))

  # 2026-12-24-1265: an input without measures used to count as no bars at all,
  # so what came after it started with it. Count its bars: in its own meter, else
  # the first one that another input names, else 4/4. Full bars, because the drawn
  # score fills a short last bar with rests: what is heard must start there too.
  known_ts = next((ts for _, _, ts, _ in per_input_padding if ts is not None), None)
  for i, (parts, (n_bars, _, _, ks_obj)) in enumerate(zip(per_input_parts, per_input_padding)):
    if n_bars:
      continue
    own = next((el for part in parts for el in part.getElementsByClass(meter.TimeSignature)), None)
    ts_obj = own or known_ts or meter.TimeSignature('4/4')
    bar_ql = ts_obj.barDuration.quarterLength
    n_bars = math.ceil(max((part.highestTime for part in parts), default=0) / bar_ql)
    per_input_padding[i] = (n_bars, bar_ql, ts_obj, ks_obj)

  score = stream.Score()
  for voice_idx in range(n_voices):
    # Group inputs' parts at this voice position by instrument identity.
    # Each unique instrument becomes its own output stave.
    groups: dict = {}
    order: list = []
    for input_idx, parts in enumerate(per_input_parts):
      if voice_idx >= len(parts):
        continue
      src_part = parts[voice_idx]
      # Local var named `inst_key` (not `key`) so the music21 `key` module
      # import remains visible — the padding branch below references key.Key.
      inst_key = _instrument_key(src_part)
      if inst_key not in groups:
        groups[inst_key] = []
        order.append(inst_key)
      groups[inst_key].append((input_idx, src_part))

    for inst_key in order:
      combined = stream.Part()
      members = groups[inst_key]
      members_by_input = {input_idx: part for input_idx, part in members}

      # Carry the instrument from the first member so the stave is labeled
      # even where inputs that don't have this instrument get padded.
      ref_part = members[0][1]
      ref_inst = next((el for el in ref_part.elements
                       if isinstance(el, instrument.Instrument)), None)
      if ref_inst is not None:
        combined.append(copy.deepcopy(ref_inst))

      # Loose notes stay loose in a stave of loose notes only (as before); beside
      # measures, a section's or a rest's, they go into measures.
      stave_has_measures = any(
        members_by_input[i].getElementsByClass(stream.Measure) if i in members_by_input else per_input_padding[i][0]
        for i in range(len(per_input_parts))
      )

      next_measure_number = 1
      for input_idx, parts in enumerate(per_input_parts):
        if input_idx in members_by_input:
          src_part = members_by_input[input_idx]
          measures = list(src_part.getElementsByClass(stream.Measure))
          if not measures and stave_has_measures:
            n_bars, bar_ql, ts_obj, _ = per_input_padding[input_idx]
            measures = _in_bars(src_part, ts_obj or meter.TimeSignature('4/4'), n_bars * bar_ql)
          if measures:
            for m in measures:
              m_copy = copy.deepcopy(m)
              m_copy.number = next_measure_number
              combined.append(m_copy)
              next_measure_number += 1
          else:
            for el in src_part.elements:
              if not isinstance(el, instrument.Instrument):
                combined.append(copy.deepcopy(el))
        else:
          # Either this input lacks voice_idx entirely, or its part at
          # voice_idx has a different instrument. Pad with rest measures.
          n_bars, bar_ql, ts_obj, ks_obj = per_input_padding[input_idx]
          for j in range(n_bars):
            m = stream.Measure(number=next_measure_number)
            # Carry the input's TimeSignature (and Key) onto the very first
            # measure of the combined stave when that measure is a padded
            # rest. Without this, a stave that starts with padding has no
            # leading time-signature declaration and renders with the wrong
            # bar length under Verovio.
            is_first_in_stave = (
              j == 0 and not list(combined.getElementsByClass(stream.Measure))
            )
            # 2026-12-24-1265: a rest in another meter than the stave has so far names it too.
            last_ts = next(iter(reversed(combined.recurse().getElementsByClass(meter.TimeSignature))), None)
            if last_ts is not None and ts_obj is not None and last_ts.ratioString != ts_obj.ratioString:
              m.insert(0, copy.deepcopy(ts_obj))
            if is_first_in_stave:
              if ts_obj is not None:
                m.insert(0, copy.deepcopy(ts_obj))
              if ks_obj is not None:
                m.insert(0, copy.deepcopy(ks_obj))
            m.append(note.Rest(quarterLength=bar_ql))
            combined.append(m)
            next_measure_number += 1

      _name_time_once(combined)
      score.insert(0, combined)
  return score


def voices_canonical(kp, sp=None, chp=None, ohp=None, ltp=None, mtp=None, crp=None):
  """v0.3.11 — Stack 7 percussion parts in canonical order for
  percussion_lab sections.

  Every percussion_lab section returns a Score with 7 voice positions
  (kick, snare, closed_hihat, open_hihat, low_tom, mid_tom, crash)
  regardless of which instruments actually play. Sections that don't
  play a given instrument pass None for that parameter; the helper
  builds an all-rest part at that voice position, using the bar count
  and time signature of the kick part (always required).

  The canonical layout is the contract `sequence()` requires:
  `sequence()` groups input parts by voice_idx FIRST, then by
  instrument identity within each position. Same-instrument staves
  across sections only merge correctly if every section emits that
  instrument at the same voice_idx. Without this canonical layout,
  closed_hihat at voice_idx 1 in companions and voice_idx 2 in
  gathering would render as two separate staves with 56 measures
  of combined-and-padded content instead of the intended single
  32-measure stave (this failure mode empirically verified during
  the 2026-06-06-2020-percussion-lab-seven-parts-cleanup drain;
  see that prompt's feedback file for the investigation).

  Args:
    kp: kick part (REQUIRED — bar count + time signature read here).
    sp, chp, ohp, ltp, mtp, crp: optional snare, closed_hihat,
      open_hihat, low_tom, mid_tom, crash parts. None means "this
      instrument is silent in this section" — the helper generates
      an all-rest stream.Part for that voice position matching kp's
      bar count and time signature, with the correct music21
      instrument attached (so _instrument_key groups it correctly).

  Returns:
    music21.stream.Score with 7 stacked Parts in canonical
    (kick, snare, closed_hihat, open_hihat, low_tom, mid_tom, crash)
    order. Inactive parts have rest-bars with correct instrument
    metadata.
  """
  _require_music21()
  if kp is None:
    raise ValueError(
      "voices_canonical: kp (kick part) is required — every "
      "percussion_lab section has a kick, and bar count + time "
      "signature are read from it.")

  # Derive bar count and time signature from the kick.
  kick_measures = list(kp.getElementsByClass(stream.Measure))
  n_bars = len(kick_measures)
  ts_obj = None
  if kick_measures:
    ts_obj = next(
      (el for el in kick_measures[0]
       if isinstance(el, meter.TimeSignature)),
      None,
    )
  if ts_obj is None:
    ts_obj = meter.TimeSignature('4/4')
  bar_ql = ts_obj.barDuration.quarterLength

  def _make_rest_part(inst_factory):
    """Build an all-rest Part with the same bar count + time signature
    as kp, with the canonical instrument from inst_factory."""
    part = stream.Part()
    part.append(inst_factory())
    for bar_idx in range(n_bars):
      m = stream.Measure(number=bar_idx + 1)
      if bar_idx == 0:
        m.append(copy.deepcopy(ts_obj))
      m.append(note.Rest(quarterLength=bar_ql))
      part.append(m)
    return part

  # Slot-fill: pass-through provided parts, generate all-rest for None.
  # Order matches the canonical (kick, snare, closed_hh, open_hh,
  # low_tom, mid_tom, crash) layout.
  sp_filled = sp if sp is not None else _make_rest_part(snare)
  chp_filled = chp if chp is not None else _make_rest_part(closed_hihat)
  ohp_filled = ohp if ohp is not None else _make_rest_part(open_hihat)
  ltp_filled = ltp if ltp is not None else _make_rest_part(low_tom)
  mtp_filled = mtp if mtp is not None else _make_rest_part(mid_tom)
  crp_filled = crp if crp is not None else _make_rest_part(crash_cymbal)

  return voices(
    kp, sp_filled, chp_filled, ohp_filled, ltp_filled, mtp_filled,
    crp_filled,
  )


def repeat(s: StreamLike, n: int) -> stream.Score:
  """Concatenate `s` with itself `n` times. Returns a Score for type
  uniformity (equivalent to sequence(s, s, ..., s))."""
  _require_music21()
  if n < 0:
    raise ValueError(f"n must be non-negative, got {n}")
  return sequence(*[copy.deepcopy(s) for _ in range(n)])


_PENTATONIC_INTERVALS = {
  'minor': (0, 3, 5, 7, 10),
  'major': (0, 2, 4, 7, 9),
}


def _pentatonic_pitches(
  key_or_tonic: Union[key.Key, str],
  intervals: tuple,
  octave_range: tuple[int, int],
) -> list[pitch.Pitch]:
  """Shared core for {minor,major}_pentatonic — given a tonic and the
  semitone intervals to apply, return ordered pitches across the
  requested octaves. Not exported; not pre-injected into snippets."""
  if isinstance(key_or_tonic, key.Key):
    tonic_name = key_or_tonic.tonic.name
  else:
    tonic_name = str(key_or_tonic)

  start_oct, end_oct = octave_range
  if start_oct > end_oct:
    raise ValueError(
      f"octave_range start ({start_oct}) must be <= end ({end_oct})")

  pitches: list[pitch.Pitch] = []
  for octv in range(start_oct, end_oct + 1):
    base = pitch.Pitch(f"{tonic_name}{octv}")
    for semitones in intervals:
      pitches.append(base.transpose(semitones))
  pitches.sort(key=lambda p: p.midi)
  return pitches


def minor_pentatonic(
  key_or_tonic: Union[key.Key, str],
  octave_range: tuple[int, int] = (4, 5),
  include_blue: bool = False,
) -> list[pitch.Pitch]:
  """Return minor-pentatonic scale pitches across the given octave range.

  For blues vocal/instrumental lines: use this even when the source key
  is in major mode. The minor-pentatonic-over-major-progression pattern
  is the blues convention; the function name documents the deliberate
  choice so no "mode='minor'" kwarg or defensive English is needed.

  `include_blue=True` adds the b5 (the blue note)."""
  _require_music21()
  intervals = list(_PENTATONIC_INTERVALS['minor'])
  if include_blue:
    intervals.append(6)
    intervals.sort()
  return _pentatonic_pitches(key_or_tonic, tuple(intervals), octave_range)


def major_pentatonic(
  key_or_tonic: Union[key.Key, str],
  octave_range: tuple[int, int] = (4, 5),
) -> list[pitch.Pitch]:
  """Return major-pentatonic scale pitches across the given octave range.

  Use for content that wants to track the underlying mode (most folk,
  pop, hymnody). For blues, prefer `minor_pentatonic(...)` regardless of
  the source key's mode. No `include_blue` kwarg — the blue note is a
  minor-pentatonic ornament, not a major-pentatonic one."""
  _require_music21()
  return _pentatonic_pitches(
    key_or_tonic, _PENTATONIC_INTERVALS['major'], octave_range,
  )


def major_scale(tonic: Union[key.Key, str]) -> list[str]:
  """Return the 7 pitch-class names of the diatonic major scale for
  `tonic`, tonic-first ascending.

  Contract:
    - Returns `list[str]` of pitch-class names — no octave designations
      (e.g. `["C", "D", "E", "F", "G", "A", "B"]` for tonic="C").
    - Accidentals follow music21's `.name` convention verbatim: flats
      as `-` (e.g. `"B-"` for B-flat), sharps as `#` (e.g. `"F#"` for
      F-sharp). This matches `music21.scale.MajorScale(tonic).getPitches
      (...)` byte-for-byte, so composers can round-trip strings through
      music21 without normalizing.
    - `tonic` accepts anything `music21.scale.MajorScale(tonic)` accepts:
      bare pitch names (`"C"`, `"F#"`, `"B-"`) or a `music21.key.Key`
      object.

  Correctness reference: `music21.scale.MajorScale`. This function is a
  thin adapter — it does NOT hand-roll interval math. If music21's
  MajorScale changes convention, this function follows it.

  Companion to `major_pentatonic` / `minor_pentatonic` — those return
  `list[pitch.Pitch]` (pitches with octaves) because they're consumed
  by melodic line builders; `major_scale` returns pitch-class names
  because its common use is naming, mode inspection, and text-level
  composition helpers.
  """
  _require_music21()
  if scale is None:
    # Matches the pattern of the other music21-optional lib entries:
    # a missing submodule shouldn't blow up import.
    raise RuntimeError(
      "music21.scale is unavailable in this environment; "
      "major_scale requires the full music21 install."
    )
  if isinstance(tonic, key.Key):
    tonic_name = tonic.tonic.name
  else:
    tonic_name = str(tonic)
  ms = scale.MajorScale(tonic_name)
  # getPitches returns 8 pitches (tonic..tonic+octave inclusive); drop
  # the octave-up tonic at position 8 to get 7 pitch classes.
  pitches = ms.getPitches(f"{tonic_name}4", f"{tonic_name}5")
  return [p.name for p in pitches[:-1]]


def diatonic_scale(
  tonic: str,
  mode: str = "major",
  octave_range: list[int] | None = None,
) -> list[str]:
  """Return the diatonic scale for `tonic` in `mode` as ascending pitch
  names with octave designations.

  CW-forge-music-lib-add-diatonic-scale-chip (drain 2026-07-24-1345).

  Contract:
    - Returns `list[str]` of `nameWithOctave` strings — e.g.
      `["C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5"]` for
      `diatonic_scale("C", "major")`.
    - `octave_range=[low, high]` inclusive: e.g. `[4, 5]` spans one
      octave (tonic4 ascending through tonic5); `[3, 5]` spans two
      octaves. Defaults to `[4, 5]`.
    - `mode` accepts `"major"` (default) or `"minor"` (natural minor).
    - `tonic` is a pitch-class string: `"C"`, `"F#"`, `"B-"` (music21
      flat convention). Bare `"Bb"` is also accepted by music21.
    - Accidentals in the return value follow music21's convention
      verbatim: flats as `-` (e.g. `"B-4"`), sharps as `#`.

  Companion to `major_scale` (which returns 7 pitch-class names, no
  octaves) and `major_pentatonic` / `minor_pentatonic` (which return
  5-note `pitch.Pitch` lists). Use `diatonic_scale` when you want
  7-note diatonic coverage with octave-anchored pitch names — the
  common building block for scale runs, arpeggio starting points,
  and melodic-line sketches.

  Musical correctness reference: `music21.scale.MajorScale` /
  `music21.scale.MinorScale`. Thin adapter — no hand-rolled interval
  math; follows whatever music21 says the scale is.
  """
  _require_music21()
  if scale is None:
    raise RuntimeError(
      "music21.scale is unavailable in this environment; "
      "diatonic_scale requires the full music21 install."
    )
  if octave_range is None:
    octave_range = [4, 5]
  if len(octave_range) != 2:
    raise ValueError(
      f"octave_range must be a 2-element [low, high] list; "
      f"got {octave_range!r}"
    )
  start_oct, end_oct = octave_range[0], octave_range[1]
  if start_oct > end_oct:
    raise ValueError(
      f"octave_range start ({start_oct}) must be <= end ({end_oct})"
    )
  if mode == "major":
    s = scale.MajorScale(tonic)
  elif mode == "minor":
    s = scale.MinorScale(tonic)
  else:
    raise ValueError(
      f"mode must be 'major' or 'minor'; got {mode!r}"
    )
  pitches = s.getPitches(f"{tonic}{start_oct}", f"{tonic}{end_oct}")
  return [p.nameWithOctave for p in pitches]


# CW 1210 — shared chord-building library notes. Extracted from `{{ }}`
# value slots inline inside vault Recipes: a slot is resolved ONCE at
# transpile time by an LLM matching English prose, not a Python
# evaluator, so pasting a literal comprehension there was a structural
# landmine (any future Description-driven regenerate, or `/resolve-slot`
# re-resolution, is free to produce something else entirely). Recipe
# grammar has no raw-expression-call form (constitution B7.1) — the
# only grammar-legal way to run real music21 logic from a Recipe is
# `Call [[note]]` to a wrapper like these.
_SEVENTH_CHORD_INTERVALS: dict[str, list[str]] = {
  "maj7": ["P1", "M3", "P5", "M7"],
  "dom7": ["P1", "M3", "P5", "m7"],
  "min7": ["P1", "m3", "P5", "m7"],
  "half_dim7": ["P1", "m3", "d5", "m7"],
  "dim7": ["P1", "m3", "d5", "d7"],
  "dom9": ["P1", "M3", "P5", "m7", "M9"],
  "dom11": ["P1", "M3", "P5", "m7", "M9", "P11"],
  "dom13": ["P1", "M3", "P5", "m7", "M9", "P11", "M13"],
}

# CW 1245 — build_triad_chord's quality vocabulary, sibling to
# _SEVENTH_CHORD_INTERVALS above. Copied verbatim from build_triad.md's
# own pre-fix Recipe.
_TRIAD_INTERVALS: dict[str, list[str]] = {
  "major": ["P1", "M3", "P5"],
  "minor": ["P1", "m3", "P5"],
  "diminished": ["P1", "m3", "d5"],
  "augmented": ["P1", "M3", "A5"],
}


def _stack_intervals(tonic: str, intervals: list[str]) -> list[str]:
  """Transpose `tonic` by each named interval in `intervals`, in order.

  Shared core of `build_chord` and `build_triad_chord` — CW 1245
  factored this out rather than duplicating the
  `Pitch(...).transpose(Interval(...))` loop a second time. Both
  callers own their own quality-to-intervals table; only the stacking
  mechanics live here.
  """
  root = pitch.Pitch(tonic)
  return [root.transpose(interval.Interval(iv)).nameWithOctave
          for iv in intervals]


def build_chord(tonic: str, quality: str) -> list[str]:
  """Build a chord on `tonic` by stacking the intervals for `quality`.

  Contract:
    - Returns `list[str]` of `nameWithOctave` pitch names — e.g.
      `["C4", "E4", "G4", "B-4"]` for `build_chord("C4", "dom7")`.
    - `quality` is one of: `maj7`, `dom7`, `min7`, `half_dim7`, `dim7`
      (seventh chords), or `dom9`, `dom11`, `dom13` (extended dominant
      chords that keep stacking thirds past the seventh). Unknown
      `quality` raises `KeyError` (music21's own lookup-miss shape;
      not re-wrapped, since the caller's own quality string is already
      in the message).
    - Accidentals follow music21's `.nameWithOctave` convention verbatim:
      flats as `-` (e.g. `"B-4"`), sharps as `#`.
    - `tonic` accepts anything `music21.pitch.Pitch(tonic)` accepts —
      a pitch name with octave, e.g. `"C4"`, `"F#3"`, `"B-4"`.

  Musical correctness reference: `music21.interval.Interval` /
  `music21.pitch.Pitch.transpose`. Thin adapter — no hand-rolled
  interval arithmetic; follows whatever music21 says each named
  interval transposes to. Companion to `build_triad_chord` — both
  share `_stack_intervals`; this one owns the seventh/extended-
  dominant vocabulary.
  """
  _require_music21()
  if interval is None:
    raise RuntimeError(
      "music21.interval is unavailable in this environment; "
      "build_chord requires the full music21 install."
    )
  return _stack_intervals(tonic, _SEVENTH_CHORD_INTERVALS[quality])


def build_triad_chord(tonic: str, quality: str) -> list[str]:
  """Build a triad on `tonic` by stacking the intervals for `quality`.

  Named `build_triad_chord`, not `build_triad` — the vault note that
  calls this (`build_triad.md`) has that exact basename, and a Recipe
  calling `[[build_triad]]` from a note ALSO named `build_triad` would
  resolve to itself and recurse forever rather than reaching this
  function (`tests/core/test_library_shadow_guard.py` catches this
  shape; the same trap already cost two prior notes,
  `create_water_particles.md` / `create_ink_particles.md`). The note
  keeps its own name — it's the real pedagogical exercise page, not a
  redundant wrapper — so the chip took the different name instead.

  Contract:
    - Returns `list[str]` of `nameWithOctave` pitch names — e.g.
      `["C4", "E4", "G4"]` for `build_triad_chord("C4", "major")`.
    - `quality` is one of: `major`, `minor`, `diminished`, `augmented`.
      Unknown `quality` raises `KeyError` (music21's own lookup-miss
      shape; not re-wrapped, since the caller's own quality string is
      already in the message).
    - Accidentals follow music21's `.nameWithOctave` convention verbatim:
      flats as `-` (e.g. `"E-4"`), sharps as `#`.
    - `tonic` accepts anything `music21.pitch.Pitch(tonic)` accepts —
      a pitch name with octave, e.g. `"C4"`, `"F#3"`, `"B-4"`.

  Musical correctness reference: `music21.interval.Interval` /
  `music21.pitch.Pitch.transpose`. Thin adapter — no hand-rolled
  interval arithmetic. Companion to `build_chord` — both share
  `_stack_intervals`; this one owns the triad-quality vocabulary.
  """
  _require_music21()
  if interval is None:
    raise RuntimeError(
      "music21.interval is unavailable in this environment; "
      "build_triad_chord requires the full music21 install."
    )
  return _stack_intervals(tonic, _TRIAD_INTERVALS[quality])


# CW 1655 — extracted from a `{{ }}` value slot inline inside
# construct_c_major_piano.md's Recipe (a full lambda combining grading
# and rendering). Split into two chips matching the drain 1245 shape
# (pure computation + call-site composition): grade_scale_attempt has
# no music21 dependency at all (plain string/list comparison), so it
# does NOT call _require_music21() — render_graded_scale does the
# music21-dependent part. Verdict wording, the octave-insensitivity
# rule (rstrip trailing digits before comparing), and the three-case
# structure (exact / wrong-count / wrong-position) are extracted
# VERBATIM from the original slot, including its zip()-truncation
# quirk (positions past the shorter of guess/correct never appear in
# the wrong-position list, only in the count message) — not
# redesigned.
def grade_scale_attempt(guess: list[str], correct: list[str]) -> str:
  """Grade a scale-building attempt against the correct answer,
  octave-insensitively, and return a verdict string.

  Contract:
    - Returns one of three shapes:
      - `"Correct! You built the full C major scale, tonic to tonic."`
        when `guess` and `correct` are the same length and every
        pitch matches (pitch-class only — octave is ignored).
      - `"You entered N note(s); the scale needs M. Not yet - wrong "`
        `"at position(s): [...]"` when the lengths differ.
      - `"Not yet - wrong at position(s): [...]"` when the lengths
        match but one or more positions don't.
    - Comparison strips trailing digits from each pitch name before
      comparing (`"C5"` and `"C4"` are the same pitch class) — a
      right pitch-class at ANY octave counts as correct.
    - The wrong-position list is built from `zip(guess, correct)`,
      which stops at the shorter sequence — positions beyond the
      shorter list's length are never flagged individually, only
      reflected in the "You entered N note(s)" count. This is the
      original slot's behavior, preserved exactly, not a bug fixed
      here.
    - Positions are 1-indexed (matching how a learner counts their
      own keys pressed).

  No music21 dependency — this is plain string/list comparison, no
  `_require_music21()` guard needed.
  """
  if len(guess) == len(correct) and all(
    g.rstrip("0123456789") == e.rstrip("0123456789")
    for g, e in zip(guess, correct)
  ):
    return "Correct! You built the full C major scale, tonic to tonic."
  count_prefix = (
    f"You entered {len(guess)} note(s); the scale needs {len(correct)}. "
    if len(guess) != len(correct) else ""
  )
  wrong_positions = [
    i + 1 for i, (g, e) in enumerate(zip(guess, correct))
    if g.rstrip("0123456789") != e.rstrip("0123456789")
  ]
  return f"{count_prefix}Not yet - wrong at position(s): {wrong_positions}"


def render_graded_scale(guess: list[str], verdict: str) -> "stream.Part":
  """Build a `Part` of quarter-note `Note` objects from `guess`, with
  `verdict` inserted as a `TextExpression` at offset 0 so it renders
  above the staff, before the first note.

  Contract:
    - `guess` is a list of pitch names (e.g. `["C4", "D4", ...]`) —
      each becomes one quarter-note `Note`, in order.
    - `verdict` is inserted as `music21.expressions.TextExpression`
      at offset 0 — it coincides with the first note's start time
      rather than shifting the notes, matching the original slot's
      `notes.insert(0, TextExpression(verdict))` call exactly.
    - Returns the `Part` (verdict + notes), not a `Score` — matching
      the original slot's return shape (a bare `Part`, not wrapped).

  Companion to `grade_scale_attempt` — call that first to compute
  `verdict`, then pass its result here.
  """
  _require_music21()
  if expressions is None:
    raise RuntimeError(
      "music21.expressions is unavailable in this environment; "
      "render_graded_scale requires the full music21 install."
    )
  notes = stream.Part([note.Note(n, quarterLength=1.0) for n in guess])
  notes.insert(0, expressions.TextExpression(verdict))
  return notes


# CW-forge-music-lib-add-scale-construction-exercise-plus-first-fixtures
# (drain 2026-08-05-1730) — first cohort exercise-grading primitive.
#
# The sharps-only pitch-class vocabulary the piano input widget emits
# (input-widget-piano.ts PC_NAMES). Spellings in this set are always
# accepted when the key is right: the widget physically cannot emit
# flats, so a correct F major attempt arrives as A#3 where the
# canonical spelling is Bb3. Spellings OUTSIDE this vocabulary (Gb4,
# E#4 — only possible via typed input) are flagged as
# right-key-wrong-spelling.
_WIDGET_PC_NAMES = frozenset(
  ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
)

_TONIC_RE = re.compile(r"^([A-Ga-g](?:#|b|-)?)(\d+)?$")


def _display_pitch(name: str) -> str:
  """music21 `B-3` → cohort-facing `Bb3`."""
  return name.replace("-", "b")


def _coerce_student_pitches(student_pitches) -> list[str]:
  """Widget output arrives as a JSON list string; direct Recipe calls
  may pass a real list or a comma-separated string. Accept all three."""
  if isinstance(student_pitches, (list, tuple)):
    return [str(p).strip() for p in student_pitches if str(p).strip()]
  if isinstance(student_pitches, str):
    raw = student_pitches.strip()
    if not raw:
      return []
    try:
      parsed = json.loads(raw)
    except ValueError:
      parsed = raw.split(",")
    if not isinstance(parsed, list):
      parsed = [parsed]
    return [str(p).strip() for p in parsed if str(p).strip()]
  raise ValueError(
    "student_pitches must be a list of pitch names or a JSON/"
    f"comma-separated string; got {type(student_pitches).__name__}"
  )


def _mcq_wrong(played: str, expected: str, diagnosis: str) -> str:
  """The exact ✗ frame mcq-widget-core.ts's WRONG_RE requires. Any
  drift from `✗ Not quite. You picked '<X>'; the correct answer is
  '<Y>'.` and the Forge panel renders plain text, not a card."""
  return (
    f"✗ Not quite. You picked '{played}'; the correct answer is "
    f"'{expected}'. {diagnosis} See [[diatonic_scale]]."
  )


def scale_construction_exercise(
  tonic: str,
  mode: str,
  student_pitches: Union[list[str], str],
  widget_type: str = "piano",
  audio_path: Optional[str] = None,
  tempo: int = 100,
) -> str:
  """Grade a scale-construction attempt and return MCQ-shaped feedback.

  Audio opt-in (drain 2026-08-06-1600, landing the drain-1730 [R1]
  amendment): when 'audio_path' is set and the attempt is non-empty,
  the wikilink '[[<audio_path>]]' is appended to the feedback so the
  student can hear their attempt. The engine does NOT render the
  audio — it still exports no music21-to-MP3 path (the render pipeline
  lives on forge-transpile; see forge_render_music) — so the CALLER
  owns materializing a file at 'audio_path' before or after this call
  (the wizard's forge_render_music flow is the working path today).
  'tempo' (bpm) travels with the same contract: it names the pace the
  caller should render the attempt at; the grading itself ignores it.
  A non-int-able 'tempo' raises ValueError, same posture as the other
  params. KNOWN CAVEAT: the plugin's MCQ card regex for the correct
  branch is end-anchored, so a correct-plus-audio feedback renders as
  plain text (link still clickable) until the plugin relaxes
  CORRECT_RE — flagged as a follow-up in the 1600 drain FEEDBACK.
  """
  feedback = _scale_construction_feedback(
    tonic, mode, student_pitches, widget_type,
  )
  try:
    tempo = int(tempo)
  except (TypeError, ValueError):
    raise ValueError(f"tempo must be an integer bpm; got {tempo!r}")
  if audio_path is not None and str(audio_path).strip():
    # Inputs are known-valid here (grading already coerced them); an
    # empty attempt has nothing to hear, so it gets no link.
    if _coerce_student_pitches(student_pitches):
      feedback = f"{feedback}\n\n[[{str(audio_path).strip()}]]"
  return feedback


def _scale_construction_feedback(
  tonic: str,
  mode: str,
  student_pitches: Union[list[str], str],
  widget_type: str = "piano",
) -> str:
  """Grade a scale-construction attempt and return MCQ-shaped feedback.

  Contract:
    - `tonic` is a pitch class with optional octave — `"C"`, `"G3"`,
      `"Bb3"`, `"F#4"`. A bare pitch class defaults to octave 4. The
      octave matters: grading is octave-sensitive, so exercise notes
      should name it in their Description ("C4 to B4").
    - `mode` accepts `"major"` or `"minor"` (natural), per
      `diatonic_scale`, which computes the canonical answer.
    - `student_pitches` is the attempt: a list of pitch names with
      octaves, or the piano widget's serialized form (a JSON list
      string). NOTE: the piano widget serializes its selection in
      ascending pitch order regardless of click order, so from the
      widget the wrong-order branch cannot fire; it exists for typed
      or programmatic input.
    - `widget_type` is reserved for widget-specific feedback wording;
      Tier-1 wording is widget-agnostic.

  Output is one of two shapes the plugin's MCQ display widget parses
  into a card (mcq-widget-core.ts):
    - `✓ Correct — <tonic> <mode> scale.` (single line, nothing after)
    - `✗ Not quite. You picked '<played>'; the correct answer is
      '<expected>'. <diagnosis> See [[diatonic_scale]].`
  where <diagnosis> distinguishes wrong pitches (missing/extra), right
  pitches in the wrong order, an incomplete attempt (`N of 7 notes`),
  and right-key-wrong-spelling.

  Enharmonic policy (see _WIDGET_PC_NAMES): a spelling the piano
  widget can emit is accepted whenever the key is right (A#3 for Bb3
  in F major grades ✓); spellings outside the widget vocabulary that
  differ from the canonical answer (Gb4 for F#4 in G major) are
  right-key-wrong-spelling.

  Raises ValueError on an unrecognizable tonic, mode, or student
  pitch name. Audio embedding lives in the public wrapper
  (scale_construction_exercise's audio_path param); this helper is the
  pure grading step.
  """
  _require_music21()

  m = _TONIC_RE.match(str(tonic).strip())
  if not m:
    raise ValueError(
      "tonic must be a pitch class with optional octave "
      f"(e.g. 'C', 'G3', 'Bb3'); got {tonic!r}"
    )
  pc = m.group(1)
  pc = pc[0].upper() + pc[1:]
  octave = int(m.group(2)) if m.group(2) else 4

  # diatonic_scale validates mode and returns tonic→tonic inclusive
  # (8 names); the exercise asks tonic→seventh, so drop the upper
  # octave tonic.
  canonical = diatonic_scale(pc, mode, octave_range=[octave, octave + 1])[:-1]
  canon_pitches = [pitch.Pitch(n) for n in canonical]
  canon_midis = [p.midi for p in canon_pitches]
  total = len(canonical)

  student_names = _coerce_student_pitches(student_pitches)
  student = []
  for i, name in enumerate(student_names, 1):
    try:
      p = pitch.Pitch(name)
    except Exception:
      raise ValueError(
        f"student_pitches[{i}] is not a pitch name "
        f"(like 'C4' or 'A#3'): {name!r}"
      )
    if p.octave is None:
      raise ValueError(
        f"student_pitches[{i}] needs an octave (like 'C4'); got {name!r}"
      )
    student.append(p)
  student_midis = [p.midi for p in student]
  n = len(student)

  played = ", ".join(_display_pitch(p.nameWithOctave) for p in student)
  expected = ", ".join(_display_pitch(name) for name in canonical)
  headline = f"{_display_pitch(pitch.Pitch(pc).name)} {mode}"

  def _unmatched(pool_midis, candidates, names):
    """Names from `candidates` whose midi finds no partner left in
    `pool_midis` (multiset-aware)."""
    remaining = list(pool_midis)
    out = []
    for p, name in zip(candidates, names):
      if p.midi in remaining:
        remaining.remove(p.midi)
      else:
        out.append(_display_pitch(name))
    return out

  if n < total:
    missing = _unmatched(student_midis, canon_pitches, canonical)
    return _mcq_wrong(
      played, expected,
      f"Incomplete — {n} of {total} notes. Missing: {', '.join(missing)}.",
    )

  student_disp_names = [p.nameWithOctave for p in student]
  if n > total:
    extra = _unmatched(canon_midis, student, student_disp_names)
    return _mcq_wrong(
      played, expected,
      f"A {mode} scale has {total} notes; you selected {n}. "
      f"Extra: {', '.join(extra)}.",
    )

  if student_midis == canon_midis:
    for sp, cname in zip(student, canonical):
      if sp.nameWithOctave == cname or sp.name in _WIDGET_PC_NAMES:
        continue
      return _mcq_wrong(
        played, expected,
        f"Right key, wrong spelling — in {headline}, that note is "
        f"written {_display_pitch(cname)}, "
        f"not {_display_pitch(sp.nameWithOctave)}.",
      )
    return f"✓ Correct — {headline} scale."

  if sorted(student_midis) == sorted(canon_midis):
    return _mcq_wrong(
      played, expected,
      "Right pitches, wrong order — play them ascending from the tonic.",
    )

  missing = _unmatched(student_midis, canon_pitches, canonical)
  extra = _unmatched(canon_midis, student, student_disp_names)
  parts = []
  if missing:
    parts.append(f"Missing: {', '.join(missing)}.")
  if extra:
    parts.append(f"Extra: {', '.join(extra)}.")
  return _mcq_wrong(played, expected, " ".join(parts))


def _in_bars(part, meter_obj, length_ql):
  """2026-12-24-1265: a loose part (no measures, e.g. chord_stream) as a list of
  full measures, `length_ql` quarter notes in all; a note over a bar line is tied.
  sequence() needs it when such a part shares a stave with measures: music21 draws
  only the measures. `part` is sequence()'s own copy and is changed."""
  part.removeByClass(instrument.Instrument)
  gap = length_ql - part.highestTime
  if gap > 0:
    part.append(note.Rest(quarterLength=gap))
  barred = part.makeMeasures(meterStream=copy.deepcopy(meter_obj), finalBarline=None)
  barred.makeTies(inPlace=True)
  return list(barred.getElementsByClass(stream.Measure))


def chord_stream(chords, tempo=120, durations=None):
  """A sequence of chords rendered as a stream, one after another.

  CW-forge-music-lib-add-chord-stream-tier-1 (drain 2026-08-05-1800).
  Third Tier-1 composition primitive after `rhythmic_line` and
  `melodic_line` — the harmonic sibling: where melodic_line places one
  pitch per duration, chord_stream places one CHORD per duration.

  Parameters
  ----------
  chords : sequence
    Each element is one chord, in any of three shapes:
    - a list of pitch names or MIDI numbers, e.g. ["C4", "E4", "G4"]
      or [60, 64, 67] — the common fixture/widget form;
    - a chord-symbol string, e.g. "Cmaj7" or "G7" (parsed via
      music21.harmony.ChordSymbol);
    - a pre-constructed music21.chord.Chord (copied, not mutated).
    Shapes can be mixed within one call.
  tempo : int
    Beats per minute (default 120). MetronomeMark inserted at offset 0,
    same contract as rhythmic_line / melodic_line.
  durations : sequence of float, optional
    Per-chord length in quarter notes; must match `chords` in length.
    None (default) gives every chord 4.0 quarter notes — one whole
    note each. Timing is sequential: each chord starts where the
    prior one ended.

  Returns
  -------
  music21.stream.Stream

  Examples
  --------
    `chord_stream([["C4","E4","G4"], ["F4","A4","C5"], ["G4","B4","D5"], ["C4","E4","G4"]])`
    `chord_stream(["Cmaj7", "Dm7", "G7", "Cmaj7"], durations=[2.0, 2.0, 2.0, 4.0])`

  Voice-leading, inversions beyond what the input spells, and
  non-uniform rhythm styling are Tier 2 — this renders exactly the
  chords it is given.
  """
  _require_music21()
  if chord is None or harmony is None:
    raise RuntimeError(
      "music21.chord/harmony are unavailable in this environment; "
      "chord_stream requires the full music21 install."
    )

  items = list(chords)
  if not items:
    raise ValueError(
      "chord_stream: chords is empty — pass at least one chord, "
      'e.g. [["C4", "E4", "G4"]] or ["Cmaj7"].'
    )
  if not isinstance(tempo, int) or isinstance(tempo, bool) or tempo <= 0:
    raise ValueError(
      f"chord_stream: tempo must be a positive integer (got {tempo!r})."
    )
  if durations is None:
    durs = [4.0] * len(items)
  else:
    durs = [float(d) for d in durations]
    if len(durs) != len(items):
      raise ValueError(
        f"chord_stream: durations has {len(durs)} elements but chords "
        f"has {len(items)}. They correspond one-to-one, so they must "
        "be the same length."
      )
    bad = [d for d in durs if d <= 0]
    if bad:
      raise ValueError(
        f"chord_stream: durations must all be positive quarter-note "
        f"lengths (got {bad[0]!r})."
      )

  from music21 import tempo as _tempo

  out = stream.Stream()
  out.insert(0, _tempo.MetronomeMark(number=tempo))

  for position, (spec, dur) in enumerate(zip(items, durs)):
    if isinstance(spec, chord.Chord):
      c = copy.deepcopy(spec)
    elif isinstance(spec, str):
      try:
        c = harmony.ChordSymbol(spec)
      except Exception as exc:
        raise ValueError(
          f"chords[{position}] is not a recognized chord symbol: "
          f"{spec!r} ({exc})"
        )
    elif isinstance(spec, (list, tuple)):
      try:
        c = chord.Chord(list(spec))
      except Exception as exc:
        raise ValueError(
          f"chords[{position}] contains an unrecognized pitch: "
          f"{spec!r} ({exc})"
        )
    else:
      raise ValueError(
        f"chords[{position}] must be a pitch list, a chord-symbol "
        f"string, or a music21 Chord; got {type(spec).__name__}."
      )
    if not c.pitches:
      raise ValueError(
        f"chords[{position}] produced no pitches: {spec!r}."
      )
    c.quarterLength = dur
    out.append(c)
  return out


# v0.3.6 — velocity helper for percussion + any rhythmic content. The
# 5 named profiles cover the common dynamic shapes; int and list[int]
# patterns cover the deterministic cases. Default music21 velocity is
# 90; uniform 90 sounds like a drum machine. with_velocity is the
# fastest path to avoiding that.
#
# v0.3.8 — added mark_dynamics=True opt-in: insert visible Italian
# dynamic marks (and hairpin spanners for crescendo/decrescendo) into
# the notes' parent stream so the dynamic arc shows in the printed
# score, not just MIDI playback. Default False for back-compat and
# for pieces (e.g. Reich-style phase music) where dynamics are
# intentionally absent.

import random as _stdlib_random
# CW-forge-music-lib-hygiene-l531-consolidation-plus-friendly-error
# (drain 2026-07-23-1310): the `from music21 import dynamics` guard
# that lived here since drain 2026-07-23-1000 is now consolidated
# into the top-of-file batch (L23-53). `dynamics` is imported as a
# module-level guarded name; no re-import is needed here.

_VELOCITY_PROFILES = {
  'human':       lambda i, n: 75 + _stdlib_random.randint(-8, 8),
  'ghost':       lambda i, n: 35 + _stdlib_random.randint(-5, 8),
  'accent':      lambda i, n: 110 + _stdlib_random.randint(-5, 10),
  'crescendo':   lambda i, n: int(40 + (90 - 40) * (i / max(n - 1, 1))),
  'decrescendo': lambda i, n: int(90 - (90 - 40) * (i / max(n - 1, 1))),
}

# Profile → nominal Italian dynamic mark (the visible representative,
# not per-note jitter). Used only when mark_dynamics=True.
_PROFILE_NOMINAL_MARK = {
  'human':  'mf',   # nominal center 75
  'ghost':  'pp',   # nominal center 35
  'accent': 'ff',   # nominal center 110
}

# Standard MIDI velocity → Italian dynamic abbreviation. Boundaries
# chosen to match typical music-engraving convention (mf is the
# neutral center around 73-85; band widths roughly equal in the
# working range).
_VELOCITY_TO_DYNAMIC = [
  # (max_velocity_inclusive, dynamic_string)
  (30,  'ppp'),
  (45,  'pp'),
  (60,  'p'),
  (72,  'mp'),
  (85,  'mf'),
  (100, 'f'),
  (115, 'ff'),
  (127, 'fff'),
]


def _velocity_to_dynamic_mark(velocity):
  """Map a MIDI velocity (1-127) to its Italian dynamic abbreviation."""
  for max_v, mark in _VELOCITY_TO_DYNAMIC:
    if velocity <= max_v:
      return mark
  return 'fff'  # safety; clamped values shouldn't reach here


def _insert_dynamic_at_note(target_note, mark):
  """Insert a music21.dynamics.Dynamic at target_note's offset in its
  parent stream (activeSite). Skip silently when activeSite is None."""
  site = target_note.activeSite
  if site is None:
    return
  d = dynamics.Dynamic(mark)
  site.insert(target_note.offset, d)


def with_velocity(notes, pattern, mark_dynamics=False):
  """Apply velocity values to a sequence of Note objects per a pattern.

  Mutates each note's `.volume.velocity` in place and returns the list
  for chaining. Rests in the sequence are skipped.

  Patterns:
    'human'       — small random variation around 75 (±8). Default for
                    realistic-feel drumming.
    'ghost'       — quiet (~35), for ghost notes between accents.
    'accent'      — loud (~110), for hits that punch.
    'crescendo'   — linear ramp from 40 to 90 across the sequence.
    'decrescendo' — linear ramp from 90 to 40.
    int (1-127)   — uniform value across all notes.
    list of ints  — cyclic pattern, e.g. [100, 60, 80, 60].

  mark_dynamics: When True, insert visible score dynamics in addition
                 to setting MIDI velocity (default False for back-compat
                 and respect for pieces where dynamics are intentionally
                 absent, e.g. Reich-style phase music).

                 - int and named-profile (human/ghost/accent) patterns
                   insert ONE Dynamic mark at the first non-rest note,
                   representing the section's overall level.
                 - 'crescendo' / 'decrescendo' insert a hairpin
                   (dynamics.Crescendo / dynamics.Diminuendo) spanner
                   plus bracketing Dynamics ('p'/'f' for crescendo;
                   'f'/'p' for decrescendo).
                 - list patterns SKIP dynamic insertion (per-note
                   alternation is too granular to mark cleanly; use
                   per-note articulation helpers for accents).

                 Insertion targets each note's `.activeSite` (the
                 enclosing Measure). Notes whose activeSite is None
                 are skipped silently — call with_velocity AFTER
                 adding notes to their measures for marks to land.

  Returns: notes (same list reference, mutated)."""
  _require_music21()
  if isinstance(pattern, bool):
    # Python booleans are ints; guard so True/False don't accidentally
    # become uniform velocity 1 / 0.
    raise ValueError(f"velocity pattern must be int (1-127), list, or named profile; got bool {pattern!r}")

  non_rest_notes = [n for n in notes if not isinstance(n, note.Rest)]

  if isinstance(pattern, int):
    clamped = max(1, min(127, pattern))
    for n in non_rest_notes:
      n.volume.velocity = clamped
    if mark_dynamics and non_rest_notes:
      _insert_dynamic_at_note(non_rest_notes[0], _velocity_to_dynamic_mark(clamped))
    return notes

  if isinstance(pattern, list):
    if not pattern:
      raise ValueError("velocity pattern list must be non-empty")
    for i, n in enumerate(non_rest_notes):
      n.volume.velocity = max(1, min(127, pattern[i % len(pattern)]))
    # List patterns deliberately SKIP dynamic insertion — per-note
    # alternation is too granular to mark cleanly without clutter.
    return notes

  if pattern not in _VELOCITY_PROFILES:
    raise ValueError(
      f"unknown velocity pattern {pattern!r}; expected one of "
      f"{list(_VELOCITY_PROFILES)} or int 1-127 or list[int]"
    )

  profile_fn = _VELOCITY_PROFILES[pattern]
  n_total = len(non_rest_notes)
  for i, n in enumerate(non_rest_notes):
    v = profile_fn(i, n_total)
    n.volume.velocity = max(1, min(127, v))

  if mark_dynamics and non_rest_notes:
    if pattern in ('crescendo', 'decrescendo'):
      # Bracketing Dynamics + a hairpin Spanner across first..last.
      if pattern == 'crescendo':
        _insert_dynamic_at_note(non_rest_notes[0], 'p')
        _insert_dynamic_at_note(non_rest_notes[-1], 'f')
        hairpin = dynamics.Crescendo()
      else:
        _insert_dynamic_at_note(non_rest_notes[0], 'f')
        _insert_dynamic_at_note(non_rest_notes[-1], 'p')
        hairpin = dynamics.Diminuendo()
      hairpin.addSpannedElements([non_rest_notes[0], non_rest_notes[-1]])
      # Spanner lives at the first note's stream; insert at first note's offset.
      first_site = non_rest_notes[0].activeSite
      if first_site is not None:
        first_site.insert(non_rest_notes[0].offset, hairpin)
    else:
      _insert_dynamic_at_note(non_rest_notes[0], _PROFILE_NOMINAL_MARK[pattern])

  return notes


# v0.3.6 Phase B/C — percussion instrument factories. music21 has
# ONE HiHatCymbal class; open vs closed vs pedal articulation is
# encoded as the GM percussion note number on channel 10 (the
# `percMapPitch` attribute), not as separate classes or midi-program
# changes. Same shape for cymbals + toms.
#
# v0.3.7 — fix MuseScore rendering for multi-part percussion scores.
# music21's MusicXML exporter enforces channel uniqueness per Score
# (see m21ToXml.py:2801-2810): the FIRST percussion instrument keeps
# midiChannel=9 (→ <midi-channel>10</midi-channel>), but subsequent
# parts with midiChannel=9 collide and get reassigned via
# autoAssignMidiChannel() to channels 1, 2, 3... — the melodic
# channels, which MuseScore renders as Piano-default 5-line treble
# staves instead of percussion staves. _force_perc_channel patches
# autoAssignMidiChannel on each instance to return 9 unconditionally,
# so every percussion part ends up on GM channel 10.
#
# percMapPitch values are unchanged from v0.3.6 — the MIDI export
# (which GarageBand reads) was already correct in v0.3.6; we only
# fix the MusicXML channel assignment for MuseScore visual rendering.

def _force_perc_channel(inst, name, abbrev):
  """Lock midiChannel=9 (GM channel 10) by overriding autoAssignMidiChannel
  on this instance, and override the displayed instrument name. Used by
  every percussion factory so MuseScore renders all percussion parts
  as percussion staves uniformly."""
  inst.midiChannel = 9
  inst.autoAssignMidiChannel = lambda usedChannels=None: 9
  inst.instrumentName = name
  inst.instrumentAbbreviation = abbrev
  return inst


def kick():
  """Kick drum (bass drum). GM note 36 (Bass Drum 1) on channel 10.
  music21's default instrumentName for BassDrum is 'Bass Drum'; the
  factory overrides to 'Kick' for kit-conventional labeling."""
  _require_music21()
  inst = instrument.BassDrum()
  # percMapPitch left at music21's default (35), which serializes to
  # <midi-unpitched>36</midi-unpitched> = GM Bass Drum 1.
  return _force_perc_channel(inst, 'Kick', 'K')


def closed_hihat():
  """Closed hi-hat (short "ts" sound). GM note 42 on channel 10."""
  _require_music21()
  inst = instrument.HiHatCymbal()
  inst.percMapPitch = 42
  return _force_perc_channel(inst, 'Closed Hi-Hat', 'CHH')


def open_hihat():
  """Open hi-hat (longer "tsh" sound). GM note 46 on channel 10."""
  _require_music21()
  inst = instrument.HiHatCymbal()
  inst.percMapPitch = 46
  return _force_perc_channel(inst, 'Open Hi-Hat', 'OHH')


def pedal_hihat():
  """Foot-pedal hi-hat (chick). GM note 44 on channel 10."""
  _require_music21()
  inst = instrument.HiHatCymbal()
  inst.percMapPitch = 44
  return _force_perc_channel(inst, 'Pedal Hi-Hat', 'PHH')


def low_tom():
  """Low (floor) tom. GM note 41 on channel 10. music21 has one
  TomTom class; the three tom variants in this lib differ only in
  percMapPitch (41 / 47 / 50)."""
  _require_music21()
  inst = instrument.TomTom()
  inst.percMapPitch = 41
  return _force_perc_channel(inst, 'Low Tom', 'LT')


def mid_tom():
  """Mid tom. GM note 47 on channel 10."""
  _require_music21()
  inst = instrument.TomTom()
  inst.percMapPitch = 47
  return _force_perc_channel(inst, 'Mid Tom', 'MT')


def high_tom():
  """High tom. GM note 50 on channel 10."""
  _require_music21()
  inst = instrument.TomTom()
  inst.percMapPitch = 50
  return _force_perc_channel(inst, 'High Tom', 'HT')


# Beat-as-data Phase 7 — world-rhythm percussion. music21 8.3 has a Cowbell class (percMapPitch 56) but no Claves and no
# Conga class, so claves and the two congas are generic UnpitchedPercussion instruments identified by percMapPitch, the same
# way the three hi-hats and three toms share one class. GM key numbers per the General MIDI Level 1 percussion key map:
# 56 Cowbell, 62 Mute Hi Conga, 64 Low Conga, 75 Claves (music21's own PercussionMapper confirms 56 / 62-64; it has no
# entry for 75).

def cowbell():
  """Bell / cowbell. GM note 56 (Cowbell) on channel 10. Part name 'Bell' (what a 12/8 bell pattern is called)."""
  _require_music21()
  inst = instrument.Cowbell()
  inst.percMapPitch = 56
  return _force_perc_channel(inst, 'Bell', 'BL')


def claves():
  """Claves. GM note 75 (Claves) on channel 10."""
  _require_music21()
  inst = instrument.UnpitchedPercussion()
  inst.percMapPitch = 75
  return _force_perc_channel(inst, 'Claves', 'CLV')


def conga_high():
  """High conga (muted stroke). GM note 62 (Mute Hi Conga) on channel 10."""
  _require_music21()
  inst = instrument.UnpitchedPercussion()
  inst.percMapPitch = 62
  return _force_perc_channel(inst, 'High Conga', 'HCG')


def conga_low():
  """Low conga. GM note 64 (Low Conga) on channel 10."""
  _require_music21()
  inst = instrument.UnpitchedPercussion()
  inst.percMapPitch = 64
  return _force_perc_channel(inst, 'Low Conga', 'LCG')


def crash_cymbal():
  """Crash cymbal 1. GM note 49 on channel 10."""
  _require_music21()
  inst = instrument.CrashCymbals()
  inst.percMapPitch = 49
  return _force_perc_channel(inst, 'Crash Cymbal', 'CR')


def ride_cymbal():
  """Ride cymbal 1. GM note 51 on channel 10."""
  _require_music21()
  inst = instrument.RideCymbals()
  inst.percMapPitch = 51
  return _force_perc_channel(inst, 'Ride Cymbal', 'RD')


# v2-spike Phase 1 — high-level chip primitives for E-- recipes (per
# v2-spec §16). play_at_beats lets a cohort author write `Call
# [[play_at_beats]] with instrument=kick(), beats=[1, 3]` and get back
# a music21 Part whose MIDI export lands at the correct channel-10
# drum slot (kick=35, snare=38, etc.) without relying on the
# serialization.py percMapPitch normalization downstream.

def play_at_beats(instrument, beats):
  """Build a music21 Part with one quarter-note hit per beat position.
  `beats` is 1-INDEXED (beat 1 = first beat of the bar = offset 0.0;
  there is no beat 0). For 0-indexed positions, multi-bar patterns,
  or non-quarter-note durations, use [[play_at_offsets]] instead.

  Args:
    instrument: a music21 Instrument (typically from one of the percussion
      factories above — kick(), snare(), closed_hihat(), etc.). When
      the instrument has a `percMapPitch` attribute, every note's
      pitch.midi is set to that value so streamToMidiFile emits the
      correct drum slot on channel 10 (per the v0.2.159 lesson: music21
      uses each NOTE's spelled pitch, not the Part instrument's
      percMapPitch). For non-percussion instruments without percMapPitch,
      notes default to C4 (spec doesn't pin this; cohort can override
      via more specialized chips in V2.1).
    beats: a list of beat positions, 1-indexed (beat 1 = first beat of
      the bar = offset 0.0). Floats are supported for sub-beat
      positions ([1, 1.5, 2, 2.5] is straight eighths). An empty list
      returns a Part with just the instrument attached.

      For explicit subdivision control (16th notes, dotted patterns,
      triplets, multi-bar patterns), use [[play_at_offsets]] with 0-
      indexed offsets and a matching `duration`. Example: 16th-note
      hihat groove is `Call [[play_at_offsets]] with instrument=
      [[closed_hihat]], offsets=[0, 0.25, 0.5, 0.75, 1, 1.25, 1.5,
      1.75, 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5, 3.75], duration=0.25`.
      This chip's `beats` convention is quarter-note grid only.

  Returns:
    music21.stream.Part with the instrument inserted at offset 0 and
    one quarterLength=1 Note per beat position. Note pitch normalized
    for percussion as described above.

  Raises:
    ValueError: if any beat is < 1 (1-indexed convention). The error
      message points cohort at [[play_at_offsets]] which IS 0-indexed.
      Pre-v0.2.200 the catalog's first-paragraph introspection didn't
      surface the 1-indexed convention, and the LLM happily generated
      `beats=[0]` (programmer-natural 0-index). That produced
      offset=-1, music21 raised a cryptic StreamException about a note
      with start -1.0 not fitting any measure, and cohort hit a
      traceback they couldn't act on.
  """
  _require_music21()
  for beat in beats:
    if float(beat) < 1:
      raise ValueError(
        f"play_at_beats: beats are 1-indexed (beat 1 = first beat of "
        f"the bar = offset 0.0); got beat={beat!r} which is < 1. "
        f"Either use beats=[1, ...] for the first beat, or switch to "
        f"`Call [[play_at_offsets]] with instrument=..., offsets=[0, ...]` "
        f"for 0-indexed offsets (offset 0 = first beat)."
      )
  part = stream.Part()
  part.insert(0, instrument)
  pmp = getattr(instrument, 'percMapPitch', None)
  for beat in beats:
    offset = float(beat) - 1.0
    n = note.Note('C4', quarterLength=1.0)
    if pmp is not None:
      try:
        n.pitch.midi = pmp
      except Exception:
        pass
    part.insert(offset, n)
  return part


def show_score(score):
  """Side-effect chip — surfaces a Score for the plugin to render in
  the Forge panel. For the spike this is a passthrough: the plugin's
  auto-render fallback (v2-spec §15.4) catches Score returns and
  renders them, so explicit `[[show_score]]` is for V2.1's multi-
  destination orchestration. Returns the input unchanged so cohort
  recipes can write `Let s = build_score. [[show_score]] s. Return s.`
  without losing the value."""
  _require_music21()
  return score


def sequence_list(sections):
  """v2 — composition chip. E-- has no `*args` syntax, so `sequence(*xs)`
  isn't callable directly from E--. `[[sequence_list]] with sections=[s1, s2, ...]`
  unpacks the list and forwards to the V1 `sequence` builder. Returns the
  concatenated Score with sequentially-renumbered measures + same-instrument
  staves merged across sections (per sequence's existing contract)."""
  _require_music21()
  return sequence(*sections)


def voices_list(sections):
  """v2 — composition chip. Parallel to `sequence_list` for `voices(*streams)`.
  E-- has no `*args` syntax, so `voices(*xs)` isn't callable directly from E--.
  `[[voices_list]] with sections=[s1, s2, ...]` unpacks the list and forwards
  to the V1 `voices` builder. Returns a Score with the input streams overlaid
  in parallel (each stream gets its own staff, durations preserved)."""
  _require_music21()
  return voices(*sections)


def bar_list(items, time_signature=None, number=None):
  """v2 — composition chip. Parallel to `sequence_list`/`voices_list` for
  `bar(*items, time_signature=None, number=None)`. V2 Recipe is kwarg-only;
  variadic-positional `*items` isn't directly expressible. Pass the items
  as a list:
      Call [[bar_list]] with items=[n1, n2, n3], time_signature=ts.
  Equivalent to `bar(n1, n2, n3, time_signature=ts)`.

  See [[bar]] for common item-fill examples across subdivisions
  (quarters, 8ths, 16ths, dotted patterns)."""
  _require_music21()
  return bar(*items, time_signature=time_signature, number=number)


def play_at_offsets(
    instrument,
    offsets,
    duration=0.25,
    bars=4,
    time_signature='4/4',
    tempo_bpm=96,
    velocity=None,
    mark_dynamics=False,
):
  """v2 — composite percussion-part chip for the percussion_lab section
  shape. Builds a music21 Part with `bars` Measure objects, each
  carrying hits at the given offsets (in quarterLengths within the
  bar, 0-indexed: beat 1 = offset 0.0). Measure 1 carries the
  TimeSignature + MetronomeMark; subsequent bars inherit.

  Args:
    instrument: percussion factory output (kick(), snare(), etc.) —
      Part-level instrument for channel-10 routing.
    offsets: either
      (a) flat list [0, 2] — same pattern every bar, OR
      (b) list of lists [[0, 2], [0, 1, 2]] — per-bar variation,
          cycled when `bars` exceeds `len(offsets)`.
    duration: per-hit quarterLength (default 0.25 = 16th note), OR a list/tuple with ONE quarterLength per hit
      — parallel to the ascending offsets of a bar and reused for every bar — so a hit can be written as long
      as the gap to the next one (Beatbox Phase 4: rhythm_data_to_stream passes each hit its gap). The cursor
      algorithm is unchanged; a list whose length differs from a bar's hit count raises ValueError.
    bars: total bars in this Part.

  Common subdivisions in 4/4 (offsets + matching duration):
    Quarter notes:      offsets=[0, 1, 2, 3],                   duration=1.0
    8th notes:          offsets=[0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5], duration=0.5
    16th notes:         offsets=[0, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75,
                                 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5, 3.75],
                         duration=0.25
    Dotted 8ths:        offsets=[0, 0.75, 1.5, 2.25, 3],         duration=0.375
    8th-note triplets   offsets=[0, 0.667, 1.333, 2, 2.667, 3.333],
      (approx over bar): duration=0.667
    Downbeats-only:     offsets=[0, 2],                           duration=1.0
    Backbeats-only:     offsets=[1, 3],                           duration=1.0

    time_signature: e.g. '4/4'. Inserted on measure 1.
    tempo_bpm: MetronomeMark BPM on measure 1.
    velocity: int (1-127) for fixed velocity, OR string profile name
      ('human', 'crescendo', 'decrescendo', etc.) — wraps with_velocity.
      None = leave velocities at music21 defaults.
    mark_dynamics: when True and velocity is set, insert a visible
      dynamic mark on the first note (per v0.3.8 with_velocity contract).

  Returns:
    music21.stream.Part with the instrument + bars measures of hits.
    Notes' pitch.midi normalized to instrument.percMapPitch so MIDI
    export lands on the correct channel-10 drum slot (per v0.2.159).
  """
  _require_music21()
  # Normalize offsets to a per-bar list (list of lists).
  if not offsets:
    bar_patterns = [[]] * bars
  else:
    is_nested = isinstance(offsets[0], (list, tuple))
    if is_nested:
      # Cycle the pattern if bars > len(offsets); truncate if bars < len.
      bar_patterns = [
        list(offsets[i % len(offsets)]) for i in range(bars)
      ]
    else:
      bar_patterns = [list(offsets)] * bars

  ts_obj = meter.TimeSignature(time_signature)
  mm_obj = tempo.MetronomeMark(number=tempo_bpm)
  bar_ql = ts_obj.barDuration.quarterLength
  pmp = getattr(instrument, 'percMapPitch', None)

  part = stream.Part()
  part.append(instrument)
  built_notes = []
  for bar_idx in range(bars):
    m = stream.Measure(number=bar_idx + 1)
    if bar_idx == 0:
      m.append(copy.deepcopy(ts_obj))
      m.append(copy.deepcopy(mm_obj))
    cursor = 0.0
    sorted_offs = sorted(bar_patterns[bar_idx])
    if isinstance(duration, (list, tuple)):
      if len(duration) != len(sorted_offs):
        raise ValueError(
          f"play_at_offsets: duration list has {len(duration)} entries but bar {bar_idx + 1} has "
          f"{len(sorted_offs)} hit(s); give one duration per hit"
        )
      hit_durations = list(duration)
    else:
      hit_durations = [duration] * len(sorted_offs)
    for off, hit_duration in zip(sorted_offs, hit_durations):
      if off > cursor:
        m.append(note.Rest(quarterLength=off - cursor))
        cursor = off
      n = note.Note('C4', quarterLength=hit_duration)
      if pmp is not None:
        try:
          n.pitch.midi = pmp
        except Exception:
          pass
      m.append(n)
      built_notes.append(n)
      cursor += hit_duration
    if bar_ql - cursor > 1e-9:       # tolerance: per-hit durations are floats and may sum to bar_ql - 1 ulp
      m.append(note.Rest(quarterLength=bar_ql - cursor))
    part.append(m)

  # Velocity post-processing.
  if velocity is not None and built_notes:
    with_velocity(built_notes, velocity, mark_dynamics=mark_dynamics)

  return part


def snare():
  """Snare drum. GM note 38 (Acoustic Snare) on channel 10. music21's
  default instrumentName for SnareDrum is 'Snare Drum'; factory keeps
  that but forces channel 10 for multi-part percussion scores."""
  _require_music21()
  inst = instrument.SnareDrum()
  # percMapPitch left at music21's default (38).
  return _force_perc_channel(inst, 'Snare', 'S')


def _coerce_to_part(s: StreamLike) -> stream.Part:
  """Convert a single-voice StreamLike input to a Part (deepcopied so callers
  can reuse the input). Multi-Part Scores are handled upstream by
  _extract_parts and never reach here."""
  if isinstance(s, stream.Score):
    parts = list(s.getElementsByClass(stream.Part))
    if len(parts) == 1:
      return copy.deepcopy(parts[0])
    part = stream.Part()
    for el in s.elements:
      part.append(copy.deepcopy(el))
    return part
  if isinstance(s, stream.Part):
    return copy.deepcopy(s)
  if isinstance(s, stream.Measure):
    part = stream.Part()
    part.append(copy.deepcopy(s))
    return part
  part = stream.Part()
  for el in s.elements:
    part.append(copy.deepcopy(el))
  return part


def _extract_parts(s: StreamLike) -> list[stream.Part]:
  """Return the constituent Parts of a stream. A Score yields its Parts;
  anything else is treated as a single Part (coerced)."""
  if isinstance(s, stream.Score):
    parts = list(s.getElementsByClass(stream.Part))
    if parts:
      return [copy.deepcopy(p) for p in parts]
  return [_coerce_to_part(s)]


# v0.3.x — kit-notation rendering. Folds multiple percussion Parts into a
# single staff with two voices (stems-up for hands, stems-down for kick),
# per the v0.2.143 cohort feature. Independent of MIDI export: the
# canonical multi-Part Score remains the source of truth for playback;
# `to_kit_notation` produces a *visual* alternative that renders compact
# (single 5-line staff with kit conventions) for drummer-readable
# notation.
#
# Per the v0.2.143 prompt §3.2 + Hal Leonard Drum Method reference, the
# pitch + notehead mapping is:
#
#   Instrument     music21 pitch  Voice  Notehead   Staff position
#   Kick           B1             2 (↓)  normal     space below staff
#   Snare          E2             1 (↑)  normal     middle line
#   Closed hi-hat  G2             1 (↑)  x          above staff
#   Open hi-hat    G2             1 (↑)  circle-x   above staff
#   Pedal hi-hat   D2             2 (↓)  x          space below middle
#   Low tom        F2             1 (↑)  normal     2nd line up
#   Mid tom        A2             1 (↑)  normal     3rd space up
#   High tom       C3             1 (↑)  normal     above staff
#   Crash          A2             1 (↑)  x          above staff
#   Ride           F3             1 (↑)  x          above staff

# Pitch + notehead + voice spec keyed by music21 Instrument class name.
# Looked up via type(inst).__name__ on each Note's getInstrument() return.
# The mapping uses percMapPitch where it disambiguates within a single
# music21 class (HiHatCymbal: closed/open/pedal share class but differ
# on percMapPitch 42/46/44; same for cymbals if needed).
_KIT_VOICE_HANDS = 1
_KIT_VOICE_FEET = 2

# Map (m21_class_name, percMapPitch_or_None) → (display_position, voice, notehead).
#
# v0.2.145 — values are DISPLAY POSITIONS for note.Unpitched (not real
# pitches). Pre-v0.2.145 used note.Note with literal pitches (B1, E2,
# G2 etc.) which Verovio rendered at their absolute pitch positions
# below the staff. Driver's spike on 2026-06-26 confirmed:
#   ✗ Kit notes positioned by literal pitch, not kit-convention staff
#     position.
#   ✗ Voice stem directions overridden by Verovio's auto-stemming for
#     low-pitched notes.
#
# Migrating to note.Unpitched with displayName='G5'-style display
# positions makes Verovio honor the position via <display-step> +
# <display-octave> tags per MusicXML standard. Positions below follow
# the Hal Leonard Drum Method / MuseScore-Finale default convention
# for a 5-line staff with percussion clef (treble-clef-conceptual).
_KIT_NOTATION_MAP = {
  # Kick — voice 2 stems down. Just below the staff.
  ('BassDrum', None): ('F4', _KIT_VOICE_FEET, 'normal'),
  # Snare — voice 1, middle (3rd space).
  ('SnareDrum', None): ('C5', _KIT_VOICE_HANDS, 'normal'),
  # Hi-hats — closed/open/pedal share HiHatCymbal class, differ on
  # percMapPitch (42 / 46 / 44 per the lib.py factories). Closed +
  # open above staff (first leger line up); pedal below staff.
  ('HiHatCymbal', 42): ('G5', _KIT_VOICE_HANDS, 'x'),         # closed
  ('HiHatCymbal', 46): ('G5', _KIT_VOICE_HANDS, 'circle-x'),  # open
  ('HiHatCymbal', 44): ('D4', _KIT_VOICE_FEET, 'x'),          # pedal
  # Catch-all hi-hat (unknown percMapPitch) → treat as closed.
  ('HiHatCymbal', None): ('G5', _KIT_VOICE_HANDS, 'x'),
  # Toms — low (3rd space from bottom), mid (4th line), high (top
  # space). Variants differ only on percMapPitch (41/47/50).
  ('TomTom', 41): ('A4', _KIT_VOICE_HANDS, 'normal'),  # low
  ('TomTom', 47): ('D5', _KIT_VOICE_HANDS, 'normal'),  # mid
  ('TomTom', 50): ('E5', _KIT_VOICE_HANDS, 'normal'),  # high
  ('TomTom', None): ('D5', _KIT_VOICE_HANDS, 'normal'),  # fallback (mid)
  # Cymbals — crash + ride get X-noteheads above staff. Crash sits
  # higher than hi-hat per kit convention. Ride on top line.
  ('CrashCymbals', None): ('A5', _KIT_VOICE_HANDS, 'x'),
  ('RideCymbals', None): ('F5', _KIT_VOICE_HANDS, 'x'),
  # Beat-as-data Phase 7 — world-rhythm percussion in the single-staff kit view. Without entries these fell through to the
  # snare's staff position and read as snare hits. Bell above the cymbals, claves above the bell (both x-heads); congas
  # sit low in the staff (high conga above low), plain heads.
  ('Cowbell', None): ('B5', _KIT_VOICE_HANDS, 'x'),
  ('UnpitchedPercussion', 75): ('D6', _KIT_VOICE_HANDS, 'x'),       # claves
  ('UnpitchedPercussion', 62): ('B4', _KIT_VOICE_HANDS, 'normal'),  # high conga
  ('UnpitchedPercussion', 64): ('G4', _KIT_VOICE_HANDS, 'normal'),  # low conga
}


def _kit_lookup(inst):
  """Return (display_position, voice, notehead) for a percussion
  instrument, or None if the instrument isn't a recognized percussion
  class. Falls back through (class_name, percMapPitch) → (class_name,
  None) so an unrecognized percMapPitch within a known class still
  gets a sane default.

  v0.2.145 — first value is now a DISPLAY POSITION (e.g. 'C5' = snare
  middle line) for note.Unpitched.displayName, not a literal pitch.
  """
  if inst is None:
    return None
  cls = type(inst).__name__
  pmp = getattr(inst, 'percMapPitch', None)
  if (cls, pmp) in _KIT_NOTATION_MAP:
    return _KIT_NOTATION_MAP[(cls, pmp)]
  if (cls, None) in _KIT_NOTATION_MAP:
    return _KIT_NOTATION_MAP[(cls, None)]
  return None


def has_percussion(score: stream.Score) -> bool:
  """v0.3.x — true iff the score contains at least one Part whose
  Instrument is an UnpitchedPercussion subclass (or one of the
  recognized percussion classes from lib.py's factories).

  Used by the plugin to decide whether to show the kit-notation toggle
  button in the Forge panel. Piano-only / melodic-only scores
  return False; the toggle stays hidden.
  """
  if not isinstance(score, stream.Score):
    return False
  for part in score.getElementsByClass(stream.Part):
    inst = part.getInstrument(returnDefault=False)
    if inst is None:
      continue
    if _kit_lookup(inst) is not None:
      return True
    # Also recognize generic UnpitchedPercussion subclasses we didn't
    # explicitly enumerate (defensive forward-compat).
    if isinstance(inst, instrument.UnpitchedPercussion):
      return True
  return False


def _kit_place_voice_events(voice, events):
  """Place the notes of ONE kit voice (hands or feet) so the voice is time-faithful when serialized.

  `events` is [(offset, Unpitched)] in source order: every percussion channel folded into this voice, each note as long as that CHANNEL rings (until the channel's next hit).
  Notes of different channels therefore overlap, and music21's MusicXML exporter lays a Voice's notes END TO END: it writes <chord/> only for a Chord and never a <backup> inside
  a voice, so overlapped time is ADDED instead of shared (drain 2026-10-21-1930: bar_004's hands voice was 23 steps long in a 12-step bar). The in-memory offsets were right; the
  serialization was not. So a voice must be monophonic when it is built:
    * notes that start together become ONE PercussionChord (shared stem, <chord/> in the XML), as drum notation writes simultaneous hits; every member keeps its own id,
      notehead, stored instrument and editorial reference;
    * a note (or chord) lasts no longer than the time to the NEXT onset in this voice.
  A voice with no overlap and no simultaneous onsets is placed exactly as before (each note at its offset, its own length): nothing that was correct changes."""
  from music21 import percussion as _percussion
  groups: dict = {}
  for off, n in events:
    groups.setdefault(off, []).append(n)
  onsets = sorted(groups)
  for i, off in enumerate(onsets):
    members = groups[off]
    room = (onsets[i + 1] - off) if i + 1 < len(onsets) else None
    lengths = [m.quarterLength if room is None else min(m.quarterLength, room) for m in members]
    if len(members) == 1:
      if lengths[0] != members[0].quarterLength:
        members[0].quarterLength = lengths[0]
      voice.insert(off, members[0])
      continue
    ql = max(lengths)
    for m in members:
      m.quarterLength = ql
    chord_ = _percussion.PercussionChord(members)
    chord_.quarterLength = ql
    voice.insert(off, chord_)


def to_kit_notation(score: stream.Score) -> stream.Score:
  """v0.3.x — fold percussion Parts of a Score into a single staff with
  two voices (stems-up for hands, stems-down for kick), preserving
  music21 note IDs and per-note Instrument identity.

  Non-percussion Parts pass through unchanged. Returns a NEW Score; does
  not mutate the input.

  Per v0.2.143 cohort feature. The kit Part is a *visual* fold; the
  per-note Instrument references on the merged notes preserve channel-10
  routing so MIDI export from the kit Score is equivalent to MIDI export
  from the original canonical Score.

  Algorithm:
  1. Walk score.parts. Split into percussion vs non-percussion lists.
  2. If no percussion: return a deep-copy of the input Score (no work).
  3. Build a kit Part with PercussionClef + two Voices. Map each
     percussion-Part note via _KIT_NOTATION_MAP → kit pitch + voice +
     notehead.
  4. Preserve note.id (drives the plugin's click-to-play SVG → note
     map) and the original Instrument reference (via note.editorial so
     MIDI export still walks per-instrument).
  5. Stems: voice 1 = up, voice 2 = down. Noteheads applied per the
     mapping table.
  6. Assemble output Score: [non-percussion parts in original order +
     kit Part at the position of the first original percussion Part].
  """
  if not isinstance(score, stream.Score):
    return score

  output = stream.Score()
  # Copy score-level metadata so engraving (title, composer) survives.
  if score.metadata is not None:
    output.metadata = copy.deepcopy(score.metadata)

  parts = list(score.getElementsByClass(stream.Part))
  if not parts:
    return output

  percussion_parts: list[stream.Part] = []
  non_percussion_parts: list[stream.Part] = []
  first_perc_index: int | None = None
  for i, part in enumerate(parts):
    inst = part.getInstrument(returnDefault=False)
    is_perc = (
      inst is not None
      and (_kit_lookup(inst) is not None
           or isinstance(inst, instrument.UnpitchedPercussion))
    )
    if is_perc:
      percussion_parts.append(part)
      if first_perc_index is None:
        first_perc_index = i
    else:
      non_percussion_parts.append(part)

  if not percussion_parts:
    # Percussion-less score: deep-copy parts through; non-mutating.
    for p in parts:
      output.insert(0, copy.deepcopy(p))
    return output

  # Build the kit Part.
  kit_part = stream.Part()
  # Use UnpitchedPercussion as a generic Part-level instrument; per-note
  # Instrument references are preserved via note.editorial so MIDI walks
  # see the actual kick/snare/etc.
  kit_inst = instrument.UnpitchedPercussion()
  _force_perc_channel(kit_inst, 'Kit', 'Kit')
  kit_part.insert(0, kit_inst)
  # Percussion clef so Verovio renders the 5-line staff with the
  # percussion convention (no pitch, just staff positions).
  kit_part.insert(0, clef.PercussionClef())

  # v0.2.153 — measure-preserving build. Pre-v0.2.153 the kit fold
  # inserted notes into flat Voices on the kit Part, losing the
  # canonical Score's Measure structure + TimeSignature. music21
  # serialized that flat stream to MusicXML without bar boundaries,
  # leaving Verovio to guess barlines from its own heuristics — which
  # split each canonical bar into multiple kit bars AND dropped some
  # notes from MIDI playback (driver smoke against v0.2.152 saw kit
  # bar 1 = "drum, silent drum" where multi-staff bar 1 = "drum,
  # silence, drum, silence"). Walking measure-by-measure and rebuilding
  # voices INSIDE each measure preserves the source's bar layout and
  # restores 1:1 MIDI playback.
  template_part = percussion_parts[0]
  template_measures = list(template_part.getElementsByClass(stream.Measure))

  if not template_measures:
    # Fallback: hand-built test snippets that lack Measure structure.
    # The flat-fold path at the bottom of this function (gated on this
    # `template_measures` check) runs in that case.
    pass
  else:
    from music21 import tempo as _tempo
    for tmpl in template_measures:
      kit_measure = stream.Measure(number=tmpl.number)
      # Carry over TimeSignature so Verovio + MusicXML know the bar
      # length. Without this, music21 emits unmeasured content and
      # downstream renderers guess bar boundaries.
      if tmpl.timeSignature is not None:
        kit_measure.timeSignature = copy.deepcopy(tmpl.timeSignature)
      # Same for KeySignature (no-op for unpitched percussion but
      # cheap insurance for mixed pieces).
      if tmpl.keySignature is not None:
        kit_measure.keySignature = copy.deepcopy(tmpl.keySignature)
      # v0.2.160 — also carry over any MetronomeMark (tempo) attached
      # to this source measure. Without this, kit_xml defaults to
      # Verovio's ~120 BPM while multi-staff plays at the source's
      # actual tempo (e.g., murmuration's 96 BPM). The mismatch makes
      # the kit-mode highlight-tracking scale drift bar-by-bar — by
      # bar 5 the highlight lags / leads the audio by enough that the
      # driver perceives notes as "missing" in kit even though the
      # shared multi-staff MIDI is playing them correctly.
      for mm in tmpl.getElementsByClass(_tempo.MetronomeMark):
        kit_measure.insert(mm.offset, copy.deepcopy(mm))
      v_hands = stream.Voice()
      v_hands.id = '1'
      v_feet = stream.Voice()
      v_feet.id = '2'
      hands_events: list = []
      feet_events: list = []
      for src_part in percussion_parts:
        src_inst = src_part.getInstrument(returnDefault=False)
        spec = _kit_lookup(src_inst)
        if spec is None:
          spec = ('C5', _KIT_VOICE_HANDS, 'normal')
        disp, voice_id, notehead = spec
        # Locate this part's measure with the matching number. Some
        # source parts may not have a measure at every number (e.g.,
        # silence-only measures sometimes omitted); skip gracefully.
        src_measure = src_part.measure(tmpl.number)
        if src_measure is None:
          continue
        for src_note in src_measure.recurse().notes:
          new_note = note.Unpitched(displayName=disp)
          new_note.quarterLength = src_note.quarterLength
          if src_note.id is not None:
            new_note.id = src_note.id
          new_note.storedInstrument = src_inst
          if 'misc' not in new_note.editorial:
            new_note.editorial.misc = {}
          new_note.editorial.misc['forge_source_instrument'] = src_inst
          if voice_id == _KIT_VOICE_HANDS:
            new_note.stemDirection = 'up'
          else:
            new_note.stemDirection = 'down'
          if notehead != 'normal':
            new_note.notehead = notehead
          if src_note.volume is not None:
            new_note.volume = copy.deepcopy(src_note.volume)
          offset_in_measure = src_note.getOffsetInHierarchy(src_measure)
          if voice_id == _KIT_VOICE_HANDS:
            hands_events.append((offset_in_measure, new_note))
          else:
            feet_events.append((offset_in_measure, new_note))
      _kit_place_voice_events(v_hands, hands_events)
      _kit_place_voice_events(v_feet, feet_events)
      kit_measure.insert(0, v_hands)
      kit_measure.insert(0, v_feet)
      kit_part.append(kit_measure)

  # v0.2.153 — flat-fold fallback path. Runs ONLY when the source
  # percussion Parts lack Measure structure (typically hand-built test
  # snippets). The measure-preserving path above is the normal route
  # for cohort pieces. Same per-note logic as the measure-preserving
  # path; just walks notes flat instead of grouping by measure.
  if not template_measures:
    voice_hands = stream.Voice()
    voice_hands.id = '1'
    voice_feet = stream.Voice()
    voice_feet.id = '2'
    flat_hands_events: list = []
    flat_feet_events: list = []
    for src_part in percussion_parts:
      src_inst = src_part.getInstrument(returnDefault=False)
      src_spec = _kit_lookup(src_inst)
      if src_spec is None:
        src_spec = ('C5', _KIT_VOICE_HANDS, 'normal')
      display_pos, voice_id, notehead_type = src_spec
      for src_note in src_part.recurse().notes:
        new_note = note.Unpitched(displayName=display_pos)
        new_note.quarterLength = src_note.quarterLength
        if src_note.id is not None:
          new_note.id = src_note.id
        new_note.storedInstrument = src_inst
        if 'misc' not in new_note.editorial:
          new_note.editorial.misc = {}
        new_note.editorial.misc['forge_source_instrument'] = src_inst
        if voice_id == _KIT_VOICE_HANDS:
          new_note.stemDirection = 'up'
        else:
          new_note.stemDirection = 'down'
        if notehead_type != 'normal':
          new_note.notehead = notehead_type
        if src_note.volume is not None:
          new_note.volume = copy.deepcopy(src_note.volume)
        offset = src_note.getOffsetInHierarchy(src_part)
        if voice_id == _KIT_VOICE_HANDS:
          flat_hands_events.append((offset, new_note))
        else:
          flat_feet_events.append((offset, new_note))
    _kit_place_voice_events(voice_hands, flat_hands_events)
    _kit_place_voice_events(voice_feet, flat_feet_events)
    kit_part.insert(0, voice_hands)
    kit_part.insert(0, voice_feet)

  # Assemble output Score: non-percussion parts in original order +
  # kit Part inserted at the first percussion Part's original index. All at offset 0:
  # `append` put each Part after the last one's end, and a Part without measures then
  # drew that many empty bars (2026-12-24-1265).
  insert_idx = first_perc_index if first_perc_index is not None else len(non_percussion_parts)
  for i, p in enumerate(non_percussion_parts):
    if i == insert_idx:
      output.insert(0, kit_part)
    output.insert(0, copy.deepcopy(p))
  if insert_idx >= len(non_percussion_parts):
    output.insert(0, kit_part)

  return output


# ---------------------------------------------------------------------------
# v0.7.0 — forge-music library notes promoted from engineer-mode vault notes
# (per drain 2026-07-01-1800). The 8 functions below were vault `.md` files
# with `edit_mode: python` + stub Recipe; they are now first-class library
# notes callable from V2 Recipes via `Call [[name]] with k=v.` (the wikilink
# resolves to a LibraryNoteView in the plugin).
#
# Each retains the music21 semantics it had as an engineer-mode note.
# Cohort callers (song.md, chorus.md, solo_chorus.md, loom.md) now invoke
# these directly from their Python facets rather than via
# context.compute("name", ...).
# ---------------------------------------------------------------------------


DEFAULT_BLUES_PROGRESSION = ["I", "I", "I", "I", "IV", "IV", "I", "I", "V", "IV", "I", "V"]
"""Standard 12-bar blues chord progression as roman numerals.
Embedded default for `form()` so the function is self-contained — the
prior vault stub fetched this from `twelve_bar_blues_progression` data
note; cohort can still override via the `progression` kwarg if a
different shape is needed."""


def form(*, key_name="E", mode_name="major", tempo_bpm=70,
         ts_str="12/8", progression=None):
  """The harmonic skeleton of a standard 12-bar blues form.

  Twelve bars in 12/8, slow (around 70 BPM, eighth-note triplet feel).
  Roman-numeral progression resolves to concrete chords via
  music21.roman in the given key. Returns a Score with chord symbols
  and full triads, no melodic content — the tonal frame everything
  else hangs from. Use Piano for this.

  Defaults to E major + the standard 12-bar progression
  (DEFAULT_BLUES_PROGRESSION). Pass `progression=[...]` to override.
  """
  _require_music21()
  import copy as _copy
  prog = list(progression) if progression is not None else list(DEFAULT_BLUES_PROGRESSION)
  k = key.Key(key_name, mode_name)
  ts = meter.TimeSignature(ts_str)
  bar_ql = ts.barDuration.quarterLength
  mm = tempo.MetronomeMark(number=tempo_bpm, referent=duration.Duration(type="quarter", dots=1))

  part = stream.Part()
  part.append(instrument.Piano())

  for i, numeral in enumerate(prog):
    m = stream.Measure(number=i + 1)
    if i == 0:
      m.append(_copy.deepcopy(k))
      m.append(_copy.deepcopy(ts))
      m.append(_copy.deepcopy(mm))
    rn = roman.RomanNumeral(numeral, k)
    root_name = rn.root().name
    quality_map = {
      "major": "", "minor": "m",
      "diminished": "dim", "augmented": "aug",
      "dominant-seventh": "7", "major-seventh": "maj7",
      "minor-seventh": "m7",
    }
    suffix = quality_map.get(rn.quality, "")
    cs_figure = root_name + suffix
    cs = harmony.ChordSymbol(cs_figure)
    m.insert(0, cs)
    c = chord.Chord(list(rn.pitches), quarterLength=bar_ql)
    m.insert(0, c)
    part.append(m)

  score = stream.Score()
  score.append(part)
  return score


def walking_bass_line(harmony, *, style="swing", feel="medium",
                     instrument_name="double_bass"):
  """Walking bass line over a harmonic form.

  Drain 2026-07-10-1400 phase 1. Deterministic scaffold per pinned
  design decisions (D-note-3-A through D-note-3-D):

  - **Beat 1**: chord root.
  - **Beat 2**: chord third (chord tone).
  - **Beat 3**: chord fifth.
  - **Beat 4**: chromatic approach to next measure's root (or chord
    third if this is the last measure).

  Register: bass clef, octave 2-3 (E2-C4 typical playable range).
  Instrument: `music21.instrument.Contrabass` for `"double_bass"`,
  `music21.instrument.ElectricBass` for `"electric_bass"`.

  In 4/4: 4 quarter notes per bar (quarterLength=1.0). In 12/8: 4
  dotted-quarter notes per bar (quarterLength=1.5) — the compound
  meter carries the swing feel implicitly. `style="swing"` /
  `"straight"` and `feel="medium"` are accepted for API stability
  but don't currently alter the quarter/dotted-quarter walk; they're
  provided so callers can specify their intent and future revisions
  can layer articulation/velocity without a signature break.

  Ghost notes + chromatic embellishment beyond the beat-4 approach
  are intentionally OUT of scope per D-note-3-D — LLM can add via a
  future `embellish={{ ... }}` slot.

  Args:
    harmony: a `stream.Score` or `stream.Part` produced by `form(...)`
      or an equivalent chip. Each measure must contain a
      `chord.Chord` at offset 0 whose pitches expose `.root()`.
    style: `"swing"` (default) or `"straight"`.
    feel: `"medium"` (default). Reserved for future use.
    instrument_name: `"double_bass"` (default) or `"electric_bass"`.

  Returns:
    A `stream.Part` with one Measure per input measure, each holding
    4 notes on the beats. The Part's first element is the specified
    bass instrument.
  """
  _require_music21()
  if chord is None:
    raise ImportError("music21.chord is required for walking_bass_line")

  if instrument_name == "double_bass":
    inst = instrument.Contrabass()
  elif instrument_name == "electric_bass":
    inst = instrument.ElectricBass()
  else:
    raise ValueError(
      f"walking_bass_line: instrument_name must be 'double_bass' or "
      f"'electric_bass'; got {instrument_name!r}"
    )
  if style not in ("swing", "straight"):
    raise ValueError(
      f"walking_bass_line: style must be 'swing' or 'straight'; "
      f"got {style!r}"
    )

  # Reach the Part carrying the measures. `form()` returns a Score
  # wrapping one Part; also accept a Part directly.
  if isinstance(harmony, stream.Score):
    parts = list(harmony.getElementsByClass(stream.Part))
    if not parts:
      raise ValueError("walking_bass_line: harmony Score has no Part")
    source_part = parts[0]
  elif isinstance(harmony, stream.Part):
    source_part = harmony
  else:
    raise TypeError(
      f"walking_bass_line: harmony must be a Score or Part; "
      f"got {type(harmony).__name__}"
    )

  measures = list(source_part.getElementsByClass(stream.Measure))
  if not measures:
    raise ValueError("walking_bass_line: harmony has no Measures")

  # Time signature: from the first measure that carries one, else 4/4.
  ts = None
  for m in measures:
    found_ts = m.getElementsByClass(meter.TimeSignature)
    if found_ts:
      ts = found_ts[0]
      break
  if ts is None:
    ts = meter.TimeSignature("4/4")
  bar_ql = ts.barDuration.quarterLength

  # 4 notes per bar: quarterLength = bar_ql / 4.
  # In 4/4: 1.0 (quarter). In 12/8: 1.5 (dotted quarter).
  note_ql = bar_ql / 4.0

  def _get_chord(m):
    """Return the first chord.Chord in the measure, or None."""
    chords = m.getElementsByClass(chord.Chord)
    return chords[0] if chords else None

  def _in_bass_register(p):
    """Transpose `p` into octave 2-3 for bass register. Preserves
    pitch class; sets octave to 2 for tonic-range notes."""
    q = pitch.Pitch(p.name)
    q.octave = 2
    return q

  def _chromatic_approach(target_root):
    """A pitch one semitone below `target_root`, in bass register."""
    q = pitch.Pitch(target_root.name)
    q.octave = 2
    q.midi = q.midi - 1
    return q

  out = stream.Part()
  out.append(inst)
  first_measure = True

  for i, m in enumerate(measures):
    ch = _get_chord(m)
    if ch is None:
      raise ValueError(
        f"walking_bass_line: measure {i + 1} has no chord.Chord "
        f"(need harmony from form() or similar)"
      )
    chord_pitches = list(ch.pitches)
    # Root, third, fifth — assume triadic; take first three pitches
    # from the chord in root position.
    root_p = ch.root() if hasattr(ch, "root") and ch.root() is not None \
        else chord_pitches[0]
    third_p = chord_pitches[1] if len(chord_pitches) >= 2 else root_p
    fifth_p = chord_pitches[2] if len(chord_pitches) >= 3 else root_p

    # Beat 4 approach: chromatic to NEXT measure's root, or the chord
    # third of THIS measure if this is the last bar (no next root).
    if i < len(measures) - 1:
      next_ch = _get_chord(measures[i + 1])
      next_root_p = next_ch.root() if next_ch is not None \
          and hasattr(next_ch, "root") and next_ch.root() is not None \
          else chord_pitches[0]
      approach_p = _chromatic_approach(next_root_p)
    else:
      approach_p = _in_bass_register(third_p)

    n1 = note.Note(_in_bass_register(root_p).nameWithOctave,
                   quarterLength=note_ql)
    n2 = note.Note(_in_bass_register(third_p).nameWithOctave,
                   quarterLength=note_ql)
    n3 = note.Note(_in_bass_register(fifth_p).nameWithOctave,
                   quarterLength=note_ql)
    n4 = note.Note(approach_p.nameWithOctave, quarterLength=note_ql)

    out_m = stream.Measure(number=i + 1)
    if first_measure:
      # Attach metadata to the FIRST measure only — see the Music21
      # idioms rules at the top of this file.
      out_m.append(copy.deepcopy(ts))
      first_measure = False
    out_m.append(n1)
    out_m.append(n2)
    out_m.append(n3)
    out_m.append(n4)
    out.append(out_m)

  return out


# Optional music21 submodules used by piano_voicing / violin_bowing /
# vocal_line. Each import is independent so a partial wheel that's
# missing (e.g.) `articulations` doesn't kill the whole lib.
try:
  from music21 import articulations as _articulations
except ImportError:
  _articulations = None
try:
  from music21 import spanner as _spanner
except ImportError:
  _spanner = None
try:
  from music21 import dynamics as _dynamics_mod
except ImportError:
  _dynamics_mod = None


# Register bounds for piano_voicing / vocal_line, keyed by name. Each
# entry is (low_midi, high_midi) inclusive. The MIDI-integer form makes
# the "pitch in range" check cheap and unambiguous. C2=36, C3=48, C4=60,
# C5=72, C6=84; F2=41, F4=65; G3=55, G5=79; E6=88; A5=81.
_PIANO_REGISTER_BOUNDS = {
  "low":  (36, 60),  # C2-C4
  "mid":  (48, 72),  # C3-C5
  "high": (60, 84),  # C4-C6
}

_VIOLIN_REGISTER_BOUNDS = {
  "d4_a5": (62, 81),  # D4-A5 (comfort range)
  "g3_e6": (55, 88),  # G3-E6 (full violin range)
}

_VOCAL_REGISTER_BOUNDS = {
  "soprano":  (60, 84),  # C4-C6
  "alto":     (55, 79),  # G3-G5
  "tenor":    (48, 72),  # C3-C5
  "baritone": (41, 65),  # F2-F4
}


def _fit_pitch_into_register(p, midi_low, midi_high):
  """Return a deepcopy of `p` transposed by octaves so its MIDI value
  lies within [midi_low, midi_high] (inclusive). Preserves pitch class.
  If the register is narrower than one octave and the pitch class
  doesn't fit, returns the closest boundary transposition (may fall
  slightly outside — narrower-than-octave registers are not expected
  in this lib).

  Bare pitches with no octave (e.g., `pitch.Pitch('E')`) are anchored
  to octave 4 before fitting so `.octave` arithmetic is well-defined
  and `.nameWithOctave` includes the octave suffix."""
  # Normalize: ensure the pitch has an explicit octave.
  q = pitch.Pitch(p.name)
  q.octave = p.octave if p.octave is not None else 4
  # Move up while below low bound.
  while q.midi < midi_low:
    q.octave += 1
  # Move down while above high bound.
  while q.midi > midi_high:
    q.octave -= 1
  return q


def piano_voicing(harmony, *, style="rootless", register="mid",
                  rhythm="charleston"):
  """Piano accompaniment part over a harmonic form.

  Drain 2026-07-10-1340 phase 2 (D-note-1). Deterministic per the
  pinned design decisions:

  - **style**: `"rootless"` (default, 4 pitches — 3-5-7-9 extensions
    where available; falls back to 3-5-7 built from the chord root
    when the input is a plain triad), `"stride"` (5 pitches — root +
    fifth in the left hand octave-below plus root/3/5 in the right
    hand), `"block"` (4 pitches — four-way close: root, 3rd, 5th,
    b7). The 7th/9th used for rootless/block are computed from the
    chord root (major 3rd, perfect 5th, minor 7th (blues idiom),
    9th) rather than read from the input chord, which is typically a
    plain triad from `form()`.
  - **register**: `"low"` (C2-C4), `"mid"` (default, C3-C5), or
    `"high"` (C4-C6). Every pitch in every voicing is transposed by
    octaves to fit within the register.
  - **rhythm**: `"charleston"` (default) — chord on beat 1
    (dotted-quarter) + chord on beat 3 (dotted-quarter). In 4/4
    (bar_ql=4): 1.5 + 0.5 + 2.0 (dotted-quarter, eighth, half — the
    classic charleston figure). In 12/8 (bar_ql=6): 1.5 + rest 1.5 +
    1.5 + rest 1.5 (two dotted-quarter hits on beats 1 and 3).
    `"straight_quarters"` — 4 chord hits per bar at bar_ql/4.
    `"eighth_comping"` — 8 hits (or 12 in 12/8) at bar_ql/8 (or
    bar_ql/12).

  Instrument: `music21.instrument.Piano`.

  Args:
    harmony: a `stream.Score` or `stream.Part` produced by `form(...)`
      or an equivalent chip. Each measure must contain a
      `chord.Chord` at offset 0.
    style: `"rootless"` | `"stride"` | `"block"`. Default `"rootless"`.
    register: `"low"` | `"mid"` | `"high"`. Default `"mid"`.
    rhythm: `"charleston"` | `"straight_quarters"` | `"eighth_comping"`.
      Default `"charleston"`.

  Returns:
    A `stream.Part` with one Measure per input measure, each holding
    one or more `chord.Chord` voicings on the pattern's rhythm.
    First element is a `Piano` instrument.
  """
  _require_music21()
  if chord is None:
    raise ImportError("music21.chord is required for piano_voicing")

  if style not in ("rootless", "stride", "block"):
    raise ValueError(
      f"piano_voicing: style must be one of "
      f"'rootless', 'stride', 'block'; got {style!r}"
    )
  if register not in _PIANO_REGISTER_BOUNDS:
    raise ValueError(
      f"piano_voicing: register must be one of "
      f"'low', 'mid', 'high'; got {register!r}"
    )
  if rhythm not in ("charleston", "straight_quarters", "eighth_comping"):
    raise ValueError(
      f"piano_voicing: rhythm must be one of "
      f"'charleston', 'straight_quarters', 'eighth_comping'; "
      f"got {rhythm!r}"
    )

  # Reach the Part carrying the measures.
  if isinstance(harmony, stream.Score):
    parts = list(harmony.getElementsByClass(stream.Part))
    if not parts:
      raise ValueError("piano_voicing: harmony Score has no Part")
    source_part = parts[0]
  elif isinstance(harmony, stream.Part):
    source_part = harmony
  else:
    raise TypeError(
      f"piano_voicing: harmony must be a Score or Part; "
      f"got {type(harmony).__name__}"
    )

  measures = list(source_part.getElementsByClass(stream.Measure))
  if not measures:
    raise ValueError("piano_voicing: harmony has no Measures")

  # Time signature: from the first measure that carries one, else 4/4.
  ts = None
  for m in measures:
    found_ts = m.getElementsByClass(meter.TimeSignature)
    if found_ts:
      ts = found_ts[0]
      break
  if ts is None:
    ts = meter.TimeSignature("4/4")
  bar_ql = ts.barDuration.quarterLength

  reg_low, reg_high = _PIANO_REGISTER_BOUNDS[register]

  def _get_chord(m):
    """Return the first non-ChordSymbol chord.Chord in the measure,
    falling back to the first chord (which may be a ChordSymbol from
    harmony.ChordSymbol, a chord.Chord subclass)."""
    chords = list(m.getElementsByClass(chord.Chord))
    if not chords:
      return None
    if harmony is not None:
      for c in chords:
        try:
          from music21 import harmony as _harm
          if not isinstance(c, _harm.ChordSymbol):
            return c
        except ImportError:
          pass
    return chords[0]

  def _voicing_pitches(source_chord):
    """Build the list of pitches for one voicing based on style.

    Rootless (4): 3rd, 5th, b7, 9 built from root + semitones.
    Stride (5):   root_below, 5th_below, root, 3rd, 5th.
    Block (4):    root, 3rd, 5th, b7.
    """
    root_p = source_chord.root()
    root_name = root_p.name
    r = pitch.Pitch(root_name)
    r.octave = 4  # anchor before register-fitting

    def _p_from(semitones_above_root):
      q = pitch.Pitch(root_name)
      q.octave = 4
      q.midi = q.midi + semitones_above_root
      return q

    if style == "rootless":
      # 3rd (M3=+4), 5th (P5=+7), b7 (+10), 9 (+14).
      raw = [_p_from(4), _p_from(7), _p_from(10), _p_from(14)]
    elif style == "block":
      # root, 3rd, 5th, b7 — closed 7-chord voicing.
      raw = [_p_from(0), _p_from(4), _p_from(7), _p_from(10)]
    else:  # stride
      # LH root octave-below + LH 5th octave-below + RH triad.
      raw = [_p_from(-12), _p_from(-5), _p_from(0), _p_from(4), _p_from(7)]

    return [_fit_pitch_into_register(p, reg_low, reg_high) for p in raw]

  def _rhythm_slots():
    """Return a list of (offset, quarterLength) slots for one bar.

    charleston in 12/8: two dotted-quarter hits at 0.0 and 3.0.
    charleston in 4/4: dotted-quarter, eighth, half (offsets 0, 1.5, 2).
    straight_quarters: 4 hits, each bar_ql/4.
    eighth_comping in 12/8: 12 hits at ql=0.5.
    eighth_comping in 4/4: 8 hits at ql=0.5.
    """
    if rhythm == "charleston":
      if abs(bar_ql - 6.0) < 1e-6:
        return [(0.0, 1.5), (3.0, 1.5)]
      # 4/4 (or any non-12/8): dotted-quarter + eighth + half.
      return [(0.0, 1.5), (1.5, 0.5), (2.0, bar_ql - 2.0)]
    if rhythm == "straight_quarters":
      hit_ql = bar_ql / 4.0
      return [(i * hit_ql, hit_ql) for i in range(4)]
    # eighth_comping
    if abs(bar_ql - 6.0) < 1e-6:
      hit_ql = bar_ql / 12.0
      return [(i * hit_ql, hit_ql) for i in range(12)]
    hit_ql = bar_ql / 8.0
    return [(i * hit_ql, hit_ql) for i in range(8)]

  slots = _rhythm_slots()

  out = stream.Part()
  out.append(instrument.Piano())
  first_measure = True

  for i, m in enumerate(measures):
    ch = _get_chord(m)
    if ch is None:
      raise ValueError(
        f"piano_voicing: measure {i + 1} has no chord.Chord "
        f"(need harmony from form() or similar)"
      )
    voicing = _voicing_pitches(ch)

    out_m = stream.Measure(number=i + 1)
    if first_measure:
      out_m.append(copy.deepcopy(ts))
      first_measure = False

    cursor = 0.0
    for off, ql in slots:
      if off > cursor:
        out_m.insert(cursor, note.Rest(quarterLength=off - cursor))
        cursor = off
      c = chord.Chord([p.nameWithOctave for p in voicing],
                      quarterLength=ql)
      out_m.insert(off, c)
      cursor = off + ql
    if cursor < bar_ql - 1e-6:
      out_m.insert(cursor, note.Rest(quarterLength=bar_ql - cursor))
    out.append(out_m)

  return out


def violin_bowing(harmony, *, style="legato", dynamic="mf",
                  register="d4_a5", melody=""):
  """Violin melodic line over a harmonic form, with bowing conventions.

  Drain 2026-07-10-1340 phase 3 (D-note-2). Deterministic scaffold:

  - **style**: `"legato"` (default — wraps each measure's notes in a
    `music21.spanner.Slur` for slurred phrasing; music21 has no
    `articulations.Slur`, so we use the Spanner form as
    documented). `"detache"` (no articulations added — the default
    note-by-note bowing). `"marcato"`
    (`music21.articulations.Accent` on every note). `"portato"`
    (`music21.articulations.Staccato` + `music21.articulations.Tenuto`
    on every note).
  - **dynamic**: one of `pp, p, mp, mf, f, ff`. Emitted as a
    `music21.dynamics.Dynamic` inserted at offset 0 of measure 1.
  - **register**: `"d4_a5"` (default — D4 to A5, playable comfort
    range) or `"g3_e6"` (G3 to E6, full violin range). Every pitch
    is octave-fit into this range.
  - **melody**: if `""`, deterministic chord-tone walker (see below).
    If non-empty, treated as a whitespace-separated list of pitch
    names (e.g., `"E5 G5 A5 B5"`) applied verbatim across the whole
    part — one note per token per bar, cycled if bars > tokens.
    Tokens are validated via `pitch.Pitch(token)`.

  Deterministic walker (when `melody == ""`): for each bar, emit four
  notes at ql = bar_ql / 4 — chord tone 1 (root), chord tone 2
  (third), chord tone 3 (fifth), then the NEXT bar's chord root as an
  approach note. Final bar's fourth note repeats its own root.

  Instrument: `music21.instrument.Violin`.

  Args:
    harmony: `stream.Score` or `stream.Part` from `form(...)`.
    style: `"legato"` | `"detache"` | `"marcato"` | `"portato"`.
    dynamic: `pp` | `p` | `mp` | `mf` | `f` | `ff`.
    register: `"d4_a5"` | `"g3_e6"`.
    melody: literal whitespace-separated pitch list, or `""` for
      the deterministic walker.

  Returns:
    A `stream.Part` with one Measure per input measure.
  """
  _require_music21()
  if chord is None:
    raise ImportError("music21.chord is required for violin_bowing")

  if style not in ("legato", "detache", "marcato", "portato"):
    raise ValueError(
      f"violin_bowing: style must be one of "
      f"'legato', 'detache', 'marcato', 'portato'; got {style!r}"
    )
  if dynamic not in ("pp", "p", "mp", "mf", "f", "ff"):
    raise ValueError(
      f"violin_bowing: dynamic must be one of "
      f"'pp', 'p', 'mp', 'mf', 'f', 'ff'; got {dynamic!r}"
    )
  if register not in _VIOLIN_REGISTER_BOUNDS:
    raise ValueError(
      f"violin_bowing: register must be one of "
      f"'d4_a5', 'g3_e6'; got {register!r}"
    )

  # Reach the Part carrying the measures.
  if isinstance(harmony, stream.Score):
    parts = list(harmony.getElementsByClass(stream.Part))
    if not parts:
      raise ValueError("violin_bowing: harmony Score has no Part")
    source_part = parts[0]
  elif isinstance(harmony, stream.Part):
    source_part = harmony
  else:
    raise TypeError(
      f"violin_bowing: harmony must be a Score or Part; "
      f"got {type(harmony).__name__}"
    )

  measures = list(source_part.getElementsByClass(stream.Measure))
  if not measures:
    raise ValueError("violin_bowing: harmony has no Measures")

  ts = None
  for m in measures:
    found_ts = m.getElementsByClass(meter.TimeSignature)
    if found_ts:
      ts = found_ts[0]
      break
  if ts is None:
    ts = meter.TimeSignature("4/4")
  bar_ql = ts.barDuration.quarterLength
  note_ql = bar_ql / 4.0

  reg_low, reg_high = _VIOLIN_REGISTER_BOUNDS[register]

  # Parse literal melody tokens if provided.
  literal_pitches = None
  if melody:
    tokens = melody.split()
    literal_pitches = []
    for tok in tokens:
      try:
        literal_pitches.append(pitch.Pitch(tok))
      except Exception as exc:
        raise ValueError(
          f"violin_bowing: melody token {tok!r} is not a valid pitch: {exc}"
        )
    if not literal_pitches:
      raise ValueError("violin_bowing: melody string is empty")

  def _get_chord(m):
    chords = list(m.getElementsByClass(chord.Chord))
    if not chords:
      return None
    try:
      from music21 import harmony as _harm
      for c in chords:
        if not isinstance(c, _harm.ChordSymbol):
          return c
    except ImportError:
      pass
    return chords[0]

  # Precompute per-measure chord tones for the walker.
  chord_infos = []
  for i, m in enumerate(measures):
    ch = _get_chord(m)
    if ch is None:
      raise ValueError(
        f"violin_bowing: measure {i + 1} has no chord.Chord"
      )
    chord_infos.append(ch)

  out = stream.Part()
  out.append(instrument.Violin())

  # Attach dynamic to the very first measure (offset 0).
  first_measure = True
  # Track literal-melody cursor across bars.
  literal_cursor = 0

  for i, m in enumerate(measures):
    ch = chord_infos[i]
    chord_pitches = list(ch.pitches)
    root_p = ch.root() if hasattr(ch, "root") and ch.root() is not None \
        else chord_pitches[0]
    third_p = chord_pitches[1] if len(chord_pitches) >= 2 else root_p
    fifth_p = chord_pitches[2] if len(chord_pitches) >= 3 else root_p

    if literal_pitches is not None:
      # Four pitches per bar cycled from the literal list.
      raw = []
      for _ in range(4):
        raw.append(literal_pitches[literal_cursor % len(literal_pitches)])
        literal_cursor += 1
      bar_pitches = [_fit_pitch_into_register(p, reg_low, reg_high)
                     for p in raw]
    else:
      # Deterministic walker: root, third, fifth, next-root approach.
      if i < len(measures) - 1:
        next_root = chord_infos[i + 1].root()
      else:
        next_root = root_p
      raw = [root_p, third_p, fifth_p, next_root]
      bar_pitches = [_fit_pitch_into_register(p, reg_low, reg_high)
                     for p in raw]

    notes_in_bar = []
    for p in bar_pitches:
      n = note.Note(p.nameWithOctave, quarterLength=note_ql)
      notes_in_bar.append(n)

    # Apply per-note articulations based on style.
    if _articulations is not None:
      if style == "marcato":
        for n in notes_in_bar:
          n.articulations.append(_articulations.Accent())
      elif style == "portato":
        for n in notes_in_bar:
          n.articulations.append(_articulations.Staccato())
          n.articulations.append(_articulations.Tenuto())
      # legato & detache do NOT add per-note articulations.

    out_m = stream.Measure(number=i + 1)
    if first_measure:
      out_m.append(copy.deepcopy(ts))
      if _dynamics_mod is not None:
        out_m.insert(0, _dynamics_mod.Dynamic(dynamic))
      first_measure = False
    for n in notes_in_bar:
      out_m.append(n)

    # Legato: wrap the bar's notes in a Slur spanner (inserted on the
    # measure so the spanner references the notes at that scope).
    if style == "legato" and _spanner is not None and notes_in_bar:
      slur = _spanner.Slur(notes_in_bar)
      out_m.insert(0, slur)

    out.append(out_m)

  return out


def vocal_line(harmony, *, voice_type="alto", lyrics="", form="AAB",
               style="blues"):
  """Vocal melody with lyrics over a 12-bar harmonic form.

  Drain 2026-07-10-1340 phase 4 (D-note-4). Deterministic per pinned
  design decisions:

  - **voice_type**: `"soprano"` (C4-C6), `"alto"` (default, G3-G5),
    `"tenor"` (C3-C5), or `"baritone"` (F2-F4). Each pitch is
    octave-fit to the voice's register bounds.

    Instrument: attempt `music21.instrument.<VoiceType>` (Soprano /
    Alto / Tenor / Baritone all exist in current music21). If the
    class is not present, fall back to `music21.instrument.Vocalist`.
  - **lyrics**: `""` (default) → no Lyric annotations (blank vocals /
    hum). Non-empty → split on whitespace; one word per note. If
    there are fewer words than notes, remaining notes get no lyric;
    if more, extra words are dropped (spread evenly by index).
    Slot resolution is a transpiler-layer concern; the chip only
    handles literal strings.
  - **form**: `"AAB"` only (v1). Raises ValueError for others. Splits
    the 12 measures into 4 + 4 + 4. Phrase A: chord-tone walker
    (root, third, fifth, next-root approach). Phrase A': same shape
    with the last note swapped for a small variation. Phrase B:
    resolve to tonic — the very final note is placed at the key's
    tonic (in the voice's register).
  - **style**: `"blues"` only (v1); accepted for API stability but
    doesn't currently alter behaviour.

  Args:
    harmony: `stream.Score` or `stream.Part` from `form(...)` — must
      have exactly 12 measures.
    voice_type: `"soprano"` | `"alto"` | `"tenor"` | `"baritone"`.
    lyrics: literal whitespace-separated words, or `""` for blanks.
    form: `"AAB"` only.
    style: `"blues"` only.

  Returns:
    A `stream.Part` with 12 Measures, four notes each.
  """
  _require_music21()
  if chord is None:
    raise ImportError("music21.chord is required for vocal_line")

  if voice_type not in _VOCAL_REGISTER_BOUNDS:
    raise ValueError(
      f"vocal_line: voice_type must be one of "
      f"'soprano', 'alto', 'tenor', 'baritone'; got {voice_type!r}"
    )
  if form != "AAB":
    raise ValueError(
      f"vocal_line: form must be 'AAB' (v1); got {form!r}"
    )
  if style != "blues":
    raise ValueError(
      f"vocal_line: style must be 'blues' (v1); got {style!r}"
    )

  # Reach the Part carrying the measures.
  if isinstance(harmony, stream.Score):
    parts = list(harmony.getElementsByClass(stream.Part))
    if not parts:
      raise ValueError("vocal_line: harmony Score has no Part")
    source_part = parts[0]
  elif isinstance(harmony, stream.Part):
    source_part = harmony
  else:
    raise TypeError(
      f"vocal_line: harmony must be a Score or Part; "
      f"got {type(harmony).__name__}"
    )

  measures = list(source_part.getElementsByClass(stream.Measure))
  if len(measures) != 12:
    raise ValueError(
      f"vocal_line: form='AAB' requires 12 measures; "
      f"got {len(measures)}"
    )

  # Time signature.
  ts = None
  found_key = None
  for m in measures:
    found_ts = m.getElementsByClass(meter.TimeSignature)
    if found_ts and ts is None:
      ts = found_ts[0]
    found_keys = m.getElementsByClass(key.Key)
    if found_keys and found_key is None:
      found_key = found_keys[0]
    if ts is not None and found_key is not None:
      break
  if ts is None:
    ts = meter.TimeSignature("4/4")
  bar_ql = ts.barDuration.quarterLength
  note_ql = bar_ql / 4.0

  reg_low, reg_high = _VOCAL_REGISTER_BOUNDS[voice_type]

  # Instrument: try voice-specific class, fall back to Vocalist.
  voice_class_name = voice_type.capitalize()
  voice_cls = getattr(instrument, voice_class_name, None)
  if voice_cls is None:
    voice_cls = getattr(instrument, "Vocalist", None)
  if voice_cls is None:
    # Last-ditch fallback (music21 must have something).
    voice_cls = instrument.Instrument
  inst_obj = voice_cls()

  def _get_chord(m):
    chords = list(m.getElementsByClass(chord.Chord))
    if not chords:
      return None
    try:
      from music21 import harmony as _harm
      for c in chords:
        if not isinstance(c, _harm.ChordSymbol):
          return c
    except ImportError:
      pass
    return chords[0]

  chord_infos = []
  for i, m in enumerate(measures):
    ch = _get_chord(m)
    if ch is None:
      raise ValueError(
        f"vocal_line: measure {i + 1} has no chord.Chord"
      )
    chord_infos.append(ch)

  # Tonic pitch class (fall back to first chord's root name).
  if found_key is not None:
    tonic_name = found_key.tonic.name
  else:
    tonic_name = chord_infos[0].root().name

  def _walker_pitches_for_bar(i, variation_last=False):
    """Return four raw Pitches for bar i: root, 3rd, 5th, next-root
    (or, when variation_last, tonic instead of next-root)."""
    ch = chord_infos[i]
    chord_pitches = list(ch.pitches)
    root_p = ch.root() if hasattr(ch, "root") and ch.root() is not None \
        else chord_pitches[0]
    third_p = chord_pitches[1] if len(chord_pitches) >= 2 else root_p
    fifth_p = chord_pitches[2] if len(chord_pitches) >= 3 else root_p
    if variation_last:
      approach_p = pitch.Pitch(tonic_name)
    elif i < len(measures) - 1:
      approach_p = chord_infos[i + 1].root()
    else:
      approach_p = root_p
    return [root_p, third_p, fifth_p, approach_p]

  # Build 48 raw pitches (12 bars × 4 notes each) by phrase.
  #
  # AAB melodic form (per drain §D-note-4-C, "strict AAB as default"):
  # - Phrase A: chord-tone walker over bars 0-3.
  # - Phrase A': literal repeat of phrase A's pitch sequence for
  #   bars 4-7, with only the final note of the phrase swapped to a
  #   variation (tonic) so A' is distinguishable from A. This means
  #   the melody sits ATOP the underlying chord changes rather than
  #   walking them — the blues AA' convention repeats the vocal line
  #   over I / IV chord swaps rather than re-deriving the melody per
  #   bar. Downstream lyrics parallel the call-and-response.
  # - Phrase B: walker over bars 8-11, with the final note forced to
  #   the key tonic for cadential resolution.
  phrase_a = []
  for i in range(0, 4):
    phrase_a.extend(_walker_pitches_for_bar(i))
  # Phrase A' is a literal repeat with the last note swapped to tonic.
  phrase_a_prime = list(phrase_a)
  phrase_a_prime[-1] = pitch.Pitch(tonic_name)
  phrase_b = []
  for i in range(8, 12):
    phrase_b.extend(_walker_pitches_for_bar(i))
  # Force final note of phrase B to tonic (cadence).
  phrase_b[-1] = pitch.Pitch(tonic_name)
  all_pitches = phrase_a + phrase_a_prime + phrase_b

  # Fit each raw pitch into the voice's register.
  fit_pitches = [
    _fit_pitch_into_register(p, reg_low, reg_high) for p in all_pitches
  ]

  # Parse lyrics.
  words = lyrics.split() if lyrics else []

  # Build notes.
  out = stream.Part()
  out.append(inst_obj)
  first_measure = True

  for i, m in enumerate(measures):
    out_m = stream.Measure(number=i + 1)
    if first_measure:
      out_m.append(copy.deepcopy(ts))
      first_measure = False
    for j in range(4):
      p = fit_pitches[i * 4 + j]
      n = note.Note(p.nameWithOctave, quarterLength=note_ql)
      out_m.append(n)
    out.append(out_m)

  # Attach lyrics: iterate output notes and assign words.
  if words:
    out_notes = list(out.recurse().notes)
    n_notes = len(out_notes)
    n_words = len(words)
    if n_words == n_notes:
      for n, w in zip(out_notes, words):
        n.addLyric(w)
    elif n_words < n_notes:
      # Spread words evenly by index (words earlier in the phrase get
      # note 0, then step through in order).
      for k, w in enumerate(words):
        n_idx = int(k * n_notes / n_words)
        out_notes[n_idx].addLyric(w)
    else:
      # More words than notes — one word per note, drop extras.
      for n, w in zip(out_notes, words[:n_notes]):
        n.addLyric(w)

  return out


def drum_chorus(*, profile="standard"):
  """One 12-bar drum chorus parameterized by a profile name (`'sparse'`,
  `'standard'`, or `'driving'`). Used by `slow_burn.md` to give the
  4-chorus arc audible variety: sparse intro → standard mid → driving
  solo → standard return. 12 bars in 12/8."""
  _require_music21()
  import copy as _copy
  ts = meter.TimeSignature("12/8")
  bar_ql = ts.barDuration.quarterLength
  eighth = 0.5
  BEAT_1, BEAT_2, BEAT_3, BEAT_4 = 0.0, 1.5, 3.0, 4.5

  def _drum_bar(hit_specs, bar_idx, attach_metadata):
    m = stream.Measure(number=bar_idx + 1)
    if attach_metadata:
      m.append(ts)
    notes_added = []
    cursor = 0.0
    for off, dur in sorted(hit_specs):
      gap = off - cursor
      if gap > 0:
        m.append(note.Rest(quarterLength=gap))
        cursor += gap
      n = note.Note("C4", quarterLength=dur)
      m.append(n)
      notes_added.append(n)
      cursor += dur
    remaining = bar_ql - cursor
    if remaining > 0:
      m.append(note.Rest(quarterLength=remaining))
    return m, notes_added

  def build_part(inst_factory, per_bar_specs):
    part = stream.Part()
    part.append(inst_factory())
    all_notes = []
    for bar_idx in range(12):
      m, notes_in_bar = _drum_bar(
        per_bar_specs[bar_idx], bar_idx,
        attach_metadata=(bar_idx == 0),
      )
      part.append(m)
      all_notes.extend(notes_in_bar)
    return part, all_notes

  if profile == "sparse":
    kick_specs   = [[(BEAT_1, 0.5), (BEAT_3, 0.5)]] * 12
    snare_normal = [[(BEAT_2, 0.5), (BEAT_4, 0.5)]] * 12
    snare_ghost  = [[(BEAT_3 + eighth, eighth)]] * 12
    hh_specs     = [[(BEAT_1, 0.5), (BEAT_3, 0.5)]] * 12
    kick_part,  kick_notes  = build_part(kick,         kick_specs)
    snare_part, snare_notes = build_part(snare,        snare_normal)
    ghost_part, ghost_notes = build_part(snare,        snare_ghost)
    hh_part,    hh_notes    = build_part(closed_hihat, hh_specs)
    anchor_first = kick_notes[:1]
    with_velocity(anchor_first, 65, mark_dynamics=True)
    with_velocity(kick_notes[1:],  65)
    with_velocity(snare_notes,     65)
    with_velocity(hh_notes,        65)
    with_velocity(ghost_notes,     "ghost")
    parts = [kick_part, snare_part, ghost_part, hh_part]
  elif profile == "driving":
    kick_specs        = [[(BEAT_1, 0.5), (BEAT_2, 0.5),
                          (BEAT_3, 0.5), (BEAT_4, 0.5)]] * 12
    snare_backbeat    = [[(BEAT_2, 0.5), (BEAT_4, 0.5)]] * 12
    ride_specs        = [[(BEAT_1, 0.5), (BEAT_2, 0.5),
                          (BEAT_3, 0.5), (BEAT_4, 0.5)]] * 12
    crash_specs       = [[(BEAT_1, 0.5)]] + [[]] * 11
    kick_part,  kick_notes  = build_part(kick,         kick_specs)
    snare_part, snare_notes = build_part(snare,        snare_backbeat)
    ride_part,  ride_notes  = build_part(ride_cymbal,  ride_specs)
    crash_part, crash_notes = build_part(crash_cymbal, crash_specs)
    anchor_first = kick_notes[:1]
    with_velocity(anchor_first, "human", mark_dynamics=True)
    with_velocity(kick_notes[1:], "human")
    with_velocity(snare_notes,    "accent")
    with_velocity(ride_notes,     "human")
    with_velocity(crash_notes,    100)
    parts = [kick_part, snare_part, ride_part, crash_part]
  else:  # 'standard'
    kick_specs    = [[(BEAT_1, 0.5), (BEAT_3, 0.5)]] * 12
    snare_normal  = [[(BEAT_2, 0.5), (BEAT_4, 0.5)]] * 12
    snare_ghost   = [[(BEAT_4 + eighth, eighth)]] * 12
    hh_specs      = [[(BEAT_1, 0.5), (BEAT_2, 0.5),
                      (BEAT_3, 0.5), (BEAT_4, 0.5)]] * 12
    kick_part,  kick_notes  = build_part(kick,         kick_specs)
    snare_part, snare_notes = build_part(snare,        snare_normal)
    ghost_part, ghost_notes = build_part(snare,        snare_ghost)
    hh_part,    hh_notes    = build_part(closed_hihat, hh_specs)
    anchor_first = kick_notes[:1]
    with_velocity(anchor_first, "human", mark_dynamics=True)
    with_velocity(kick_notes[1:], "human")
    with_velocity(snare_notes,    "human")
    with_velocity(hh_notes,       "human")
    with_velocity(ghost_notes,    "ghost")
    parts = [kick_part, snare_part, ghost_part, hh_part]

  return voices(*parts)


# Beat-as-data Phase 1 — channel name -> percussion-instrument factory. These are the three
# channels the rhythm_box widget exports (its CHANNELS list), mapped to the SAME factories
# drum_chorus's build_part calls use, so a rhythm-data kick/snare/hihat lands on the same
# channel-10 GM slots (36 / 38 / 42) as the rest of the engine's drums.
_RHYTHM_CHANNEL_INSTRUMENTS = {
  "kick": kick,
  "snare": snare,
  "hihat": closed_hihat,
  # Beat-as-data Phase 7: world-rhythm percussion (GM keys 56 / 75 / 62 / 64).
  "bell": cowbell,
  "claves": claves,
  "conga_high": conga_high,
  "conga_low": conga_low,
}

# music21 leaves Note.volume.velocity unset and its MIDI writer plays 90 (verified against music21 8.3 by a
# MIDI write/parse round trip). Used explicitly for a plain `true` step in a channel that also has int steps.
_RHYTHM_DEFAULT_VELOCITY = 90
# Beatbox Phase 3b: a hit whose explicit int velocity is >= this gets a visible Accent mark in the score, so a loud
# hit can be SEEN, not only heard. Deliberately above the default velocity (90): a plain `true` is never accented.
_RHYTHM_ACCENT_THRESHOLD = 100
_RHYTHM_REST = object()   # sentinel: "this step is a rest" (None is taken: it means "plain hit, no velocity")


def _rhythm_step_velocity(value, fn_name, channel_name, index):
  """Classify one rhythm-data step. Returns _RHYTHM_REST for false/0, None for a plain `true` (default
  velocity), or the int velocity 1-127. Anything else raises ValueError naming the function, channel and
  step index. bool is checked before int because Python's True/False are ints."""
  if value is True:
    return None
  if value is False:
    return _RHYTHM_REST
  if isinstance(value, int):
    if value == 0:
      return _RHYTHM_REST
    if 1 <= value <= 127:
      return value
  raise ValueError(
    f"{fn_name}: channel {channel_name!r} step {index}: invalid step value {value!r} "
    f"(expected false/0, true, or an int velocity 1-127)"
  )


def rhythm_data_to_stream(data):
  """Convert a rhythm-box pattern (the JSON a rhythm-data note holds, as exported by the
  rhythm_box widget's "Export JSON" button) into a Score with one percussion Part per channel.

  `data` is a dict:
    time_signature  e.g. "4/4" or "3/4"
    steps           grid length for one bar (16 for 4/4 sixteenths, 12 for 3/4)
    group_size      steps per beat (4); `steps` must be a whole number of groups
    swing_pct       0-100 (see NOTE below)
    tempo_bpm       quarter-note BPM
    channels        {"kick"|"snare"|"hihat": [step] * steps}

  Each `step` is one of (Beat-as-data Phase 3 — additive; all-boolean data behaves exactly as before):
    false or 0      a rest
    true            a hit at the engine's default velocity (music21 leaves the note's velocity unset and
                    its MIDI writer plays 90; in a channel that ALSO has int steps, a plain true is set to
                    90 explicitly so the mixed case is deterministic)
    int 1-127       a hit at that MIDI velocity
  Anything else (a string, a float, a negative, an int above 127, null, a list...) raises ValueError
  naming the channel and step index — never silently coerced. Velocities are applied per channel, to
  that channel's hits in ascending step order, through play_at_offsets' existing `velocity=[...]` path
  (with_velocity's cyclic-list pattern) — there is no second velocity mechanism.

  Accents (Beatbox Phase 3b): a hit with an explicit int velocity >= _RHYTHM_ACCENT_THRESHOLD (100) also carries a
  music21 Accent articulation, so loud hits show as `>` marks in the rendered score. The mark is notation only —
  its volumeShift is zeroed so the MIDI velocity stays exactly as authored. All-boolean data and plain `true`
  steps get no mark.

  One bar per channel. A hit step becomes a note one step long (bar length / steps); each run
  of rest steps becomes ONE Rest of the matching total length (not one Rest per step). Placement
  is play_at_offsets' own cursor/gap algorithm — the same hit-then-rest construction drum_chorus's
  _drum_bar uses — fed with hit offsets, so there is one placement algorithm for engine drums, not
  two. Each Part carries its instrument plus, on measure 1, the TimeSignature and a
  MetronomeMark(tempo_bpm); music21's MIDI/MusicXML writers honor both.

  NOTE on swing: music21 streams have no swing attribute and nothing downstream of this
  converter interprets one, so `swing_pct` is validated (0-100) and otherwise NOT rendered —
  the stream's hits sit on the straight grid. (The widget applies swing only at playback time.)

  Result composes with sequence()/voices() unchanged. A channel name outside kick/snare/hihat
  raises ValueError rather than being silently dropped."""
  _require_music21()
  if not isinstance(data, dict):
    raise ValueError(f"rhythm_data_to_stream: data must be a dict, got {type(data).__name__}")
  if "notes" in data:                       # 2026-11-23-1030: a MELODY bar (notes with pitch and length): one pitched Part; the rhythm bar below is untouched
    if "channels" in data:
      raise ValueError("rhythm_data_to_stream: the data has both channels and notes; a bar is a rhythm bar (channels) or a melody bar (notes), not both")
    return melody_data_to_stream(data)
  for key_name in ("time_signature", "steps", "group_size", "tempo_bpm", "channels"):
    if key_name not in data:
      raise ValueError(f"rhythm_data_to_stream: missing required field {key_name!r}")
  steps = data["steps"]
  group_size = data["group_size"]
  if isinstance(steps, bool) or not isinstance(steps, int) or steps <= 0:
    raise ValueError(f"rhythm_data_to_stream: steps must be a positive int, got {steps!r}")
  if isinstance(group_size, bool) or not isinstance(group_size, int) or group_size <= 0 or steps % group_size:
    raise ValueError(
      f"rhythm_data_to_stream: group_size must be a positive int dividing steps "
      f"(steps={steps!r}, group_size={group_size!r})"
    )
  swing = data.get("swing_pct", 0)
  if isinstance(swing, bool) or not isinstance(swing, (int, float)) or not 0 <= swing <= 100:
    raise ValueError(f"rhythm_data_to_stream: swing_pct must be a number 0-100, got {swing!r}")
  channels = data["channels"]
  if not isinstance(channels, dict) or not channels:
    raise ValueError("rhythm_data_to_stream: channels must be a non-empty dict")
  unknown = sorted(c for c in channels if c not in _RHYTHM_CHANNEL_INSTRUMENTS)
  if unknown:
    raise ValueError(
      f"rhythm_data_to_stream: unknown channel(s) {unknown}; "
      f"supported: {sorted(_RHYTHM_CHANNEL_INSTRUMENTS)}"
    )

  bar_ql = meter.TimeSignature(data["time_signature"]).barDuration.quarterLength
  step_ql = bar_ql / steps
  parts = []
  # Drain 2026-10-19-0900 §3 — PARTS FOLLOW THE CANONICAL CHANNEL ORDER (the order of _RHYTHM_CHANNEL_INSTRUMENTS: kick, snare, hihat, bell,
  # claves, conga_high, conga_low), NOT the JSON key order. The key order of a note's `channels` is the Rhythm Box's ring order, a display
  # choice the student changes with "Move ring"; `sequence()` merges staves by voice POSITION first, so two notes whose keys disagreed
  # would split into padded, misaligned staves (the failure canonical_voice_order documents for percussion_lab). The Score never follows
  # ring order.
  for channel_name in (c for c in _RHYTHM_CHANNEL_INSTRUMENTS if c in channels):
    hits = channels[channel_name]
    if not isinstance(hits, (list, tuple)) or len(hits) != steps:
      raise ValueError(
        f"rhythm_data_to_stream: channel {channel_name!r} must be a list of {steps} steps "
        f"(each false/0, true, or an int velocity 1-127)"
      )
    steps_parsed = [
      _rhythm_step_velocity(v, "rhythm_data_to_stream", channel_name, i) for i, v in enumerate(hits)
    ]
    hit_steps = [i for i, v in enumerate(steps_parsed) if v is not _RHYTHM_REST]
    offsets = [i * step_ql for i in hit_steps]
    # Notation: each hit is WRITTEN as long as the gap to the next hit in this channel (the last hit runs to
    # the end of the bar), so a hi-hat on every other sixteenth reads as eighths and not as sixteenth + rest.
    # Note-on offsets, velocities and accents are unchanged. A leading rest before the first hit stays.
    hit_durations = [
      (nxt - cur) * step_ql for cur, nxt in zip(hit_steps, hit_steps[1:] + [steps])
    ] if hit_steps else step_ql
    hit_velocities = [v for v in steps_parsed if v is not _RHYTHM_REST]
    # Only a channel that actually carries an int velocity gets a velocity list; an all-boolean channel
    # is built exactly as before (velocity=None leaves every note's velocity untouched).
    velocity = None
    if any(v is not None for v in hit_velocities):
      velocity = [_RHYTHM_DEFAULT_VELOCITY if v is None else v for v in hit_velocities]
    part = play_at_offsets(
      _RHYTHM_CHANNEL_INSTRUMENTS[channel_name](),
      offsets,
      duration=hit_durations,
      bars=1,
      time_signature=data["time_signature"],
      tempo_bpm=data["tempo_bpm"],
      velocity=velocity,
    )
    if velocity is not None:
      # Accent marks: only on hits that carry an EXPLICIT int velocity >= the threshold (a plain `true` is
      # None here and is never marked). play_at_offsets built the hits in ascending step order, so the
      # k-th note is the k-th entry of hit_velocities.
      for hit_note, authored in zip(part.flatten().notes, hit_velocities):
        if authored is not None and authored >= _RHYTHM_ACCENT_THRESHOLD:
          mark = _articulations.Accent()
          # music21's MIDI writer ADDS an articulation's volumeShift (Accent: +0.1) to the note velocity
          # (112 -> 125, 100 -> 113). The mark must be notation only, so the authored velocity is left exact.
          mark.volumeShift = 0.0
          hit_note.articulations.append(mark)
    parts.append(part)
  return voices(*parts)


# 2026-11-23-1030 (pitch in bars, Stage 1a) - a MELODY bar: {time_signature, steps, group_size, tempo_bpm, instrument, notes: [{step (from 1), pitch, length (in steps)}]}.
# The instrument is a General MIDI program, by NAME, from this small table (name -> music21 class, 0-based program; MusicXML writes program + 1, so the cello is `<midi-program>43`). The mandolin is
# steel guitar (25): General MIDI has no mandolin, and music21's own Mandolin sets no program and inherits the strings' 48 (a mandolin would sound as a string ensemble). The guitar is the nylon one (24).
_MELODY_INSTRUMENTS = {"piano": ("Piano", 0), "guitar": ("AcousticGuitar", 24), "mandolin": ("Mandolin", 25), "violin": ("Violin", 40), "cello": ("Violoncello", 42)}
# A pitch is a letter, an optional accidental and an octave: `C4` is middle C, `F#3` a sharp, `Bb4` a flat; `B-4` (music21's own flat) is read too. Double accidentals are not names here.
_MELODY_PITCH = re.compile(r"^([A-Ga-g])([#b-]?)([0-9])$")


def _melody_pitch(value, where):
  """A pitch name as a person writes it (`Bb4`, `F#3`) or as music21 does (`B-4`) -> a music21 Pitch. Anything else is refused naming the note."""
  m = _MELODY_PITCH.match(value) if isinstance(value, str) else None
  if m is None:
    raise ValueError(f"melody_data_to_stream: {where}: pitch {value!r} is not a note name with an octave (a letter A-G, an optional # or b, and an octave 0-9: C4, F#3, Bb4)")
  p = pitch.Pitch(f"{m.group(1).upper()}{'-' if m.group(2) in ('b', '-') else m.group(2)}{m.group(3)}")
  if not 0 <= p.midi <= 127:
    raise ValueError(f"melody_data_to_stream: {where}: pitch {value!r} is outside the 128 MIDI notes")
  return p


def melody_data_to_stream(data):
  """Convert a MELODY bar (the JSON a melody-bar note holds) into a Score with ONE pitched Part (one staff, one voice). Called by `rhythm_data_to_stream` when the data has `notes`.

  `data` is a dict: time_signature ("4/4"), steps (the grid of one bar: 16 sixteenths in 4/4), group_size (steps per beat; must divide steps), tempo_bpm (quarter-note BPM),
  instrument (piano, guitar, mandolin, violin or cello: its General MIDI program is set on the Part, so MusicXML carries `<midi-program>`), and
  notes: a list of {"step": 1.. (counts from 1), "pitch": "G3", "length": steps}. A note starts on its step and lasts `length` steps exactly; it must END INSIDE THE BAR (no tie across the
  barline yet). One voice: two notes may not start on one step, and a note may not start while another still sounds. The notes may come in any order; each gap is ONE Rest of the matching
  length. The clef is the one that fits the notes (treble or bass); the Part carries the TimeSignature and a MetronomeMark(tempo_bpm) on measure 1."""
  _require_music21()
  fn = "melody_data_to_stream"
  if not isinstance(data, dict):
    raise ValueError(f"{fn}: data must be a dict, got {type(data).__name__}")
  for key_name in ("time_signature", "steps", "group_size", "tempo_bpm", "instrument", "notes"):
    if key_name not in data:
      raise ValueError(f"{fn}: missing required field {key_name!r}")
  steps, group_size, tempo_bpm = data["steps"], data["group_size"], data["tempo_bpm"]
  if isinstance(steps, bool) or not isinstance(steps, int) or steps <= 0:
    raise ValueError(f"{fn}: steps must be a positive int, got {steps!r}")
  if isinstance(group_size, bool) or not isinstance(group_size, int) or group_size <= 0 or steps % group_size:
    raise ValueError(f"{fn}: group_size must be a positive int dividing steps (steps={steps!r}, group_size={group_size!r})")
  if isinstance(tempo_bpm, bool) or not isinstance(tempo_bpm, (int, float)) or tempo_bpm <= 0:
    raise ValueError(f"{fn}: tempo_bpm must be a positive number, got {tempo_bpm!r}")
  name = data["instrument"].lower() if isinstance(data["instrument"], str) else None
  if name not in _MELODY_INSTRUMENTS:
    known = list(_MELODY_INSTRUMENTS)
    raise ValueError(f"{fn}: unknown instrument {data['instrument']!r}; the instruments are {', '.join(known[:-1])} and {known[-1]}")
  rows = data["notes"]
  if not isinstance(rows, (list, tuple)):
    raise ValueError(f"{fn}: notes must be a list, got {type(rows).__name__}")
  parsed = []
  for i, row in enumerate(rows, start=1):
    where = f"note {i}"
    if not isinstance(row, dict):
      raise ValueError(f"{fn}: {where} must be a dict with step, pitch and length, got {type(row).__name__}")
    for key_name in ("step", "pitch", "length"):
      if key_name not in row:
        raise ValueError(f"{fn}: {where}: missing required field {key_name!r}")
    extra = sorted(set(row) - {"step", "pitch", "length"})
    if extra:
      raise ValueError(f"{fn}: {where}: unexpected field {extra[0]!r} (a note is step, pitch and length; one voice has no velocity yet)")
    step, length = row["step"], row["length"]
    if isinstance(step, bool) or not isinstance(step, int) or not 1 <= step <= steps:
      raise ValueError(f"{fn}: {where}: step must be a whole number from 1 to {steps}, got {step!r}")
    if isinstance(length, bool) or not isinstance(length, int) or length < 1:
      raise ValueError(f"{fn}: {where}: length must be a whole number of steps, 1 or more, got {length!r}")
    if step + length - 1 > steps:
      raise ValueError(f"{fn}: {where}: a note must end inside the bar: {row['pitch']} on step {step} for {length} step{'' if length == 1 else 's'} would end after step {steps} (a tie across the barline is not possible yet)")
    parsed.append((step, length, _melody_pitch(row["pitch"], where), row["pitch"]))
  parsed.sort(key=lambda t: t[0])
  for (s1, l1, _, p1), (s2, _, _, p2) in zip(parsed, parsed[1:]):
    if s2 < s1 + l1:
      raise ValueError(
        f"{fn}: one voice plays one note at a time: {p2} on step {s2} starts while {p1} (step {s1} for {l1} step{'' if l1 == 1 else 's'}) still sounds"
      )
  bar_ql = meter.TimeSignature(data["time_signature"]).barDuration.quarterLength
  step_ql = bar_ql / steps
  inst_class, program = _MELODY_INSTRUMENTS[name]
  inst = getattr(instrument, inst_class)()
  inst.midiProgram = program
  measure = stream.Measure(number=1)
  measure.append(meter.TimeSignature(data["time_signature"]))
  measure.append(tempo.MetronomeMark(number=tempo_bpm))
  cursor = 0
  for step, length, p, _ in parsed:
    if step - 1 > cursor:
      measure.insert(cursor * step_ql, note.Rest(quarterLength=(step - 1 - cursor) * step_ql))
    measure.insert((step - 1) * step_ql, note.Note(p, quarterLength=length * step_ql))
    cursor = step - 1 + length
  if cursor < steps:
    measure.insert(cursor * step_ql, note.Rest(quarterLength=(steps - cursor) * step_ql))
  measure.insert(0, clef.bestClef(measure.flatten()) if parsed else clef.TrebleClef())
  part = stream.Part()
  part.insert(0, inst)
  part.append(measure)
  return voices(part)


_MELODY_ON_BEATS = "That works on beats, not on notes"


def _melody_bars_to_stream(bars):
  """2026-11-24-1031: a LIST of melody bars (each one `melody_data_to_stream`'s data) as ONE Score with ONE pitched Part: the bars one after the other, measures numbered from 1. The Part carries the
  instrument once, ONE clef for the whole run (the one that fits all its notes, never a change in the middle), the time signature once, and a MetronomeMark where the tempo changes (bar 1 and every bar
  whose tempo differs from the bar before). Every bar is validated as `melody_data_to_stream` does (a failure names the bar); the bars must agree on the grid (checked by the caller) and on the instrument."""
  measures = []
  first = None
  for i, bar in enumerate(bars):
    try:
      one = melody_data_to_stream(bar)
    except ValueError as e:
      raise ValueError(f"rhythm_bars_to_stream: bar {i}: {e}") from None
    if first is None:
      first = one.parts[0]
    elif bar["instrument"].lower() != bars[0]["instrument"].lower():
      raise ValueError(f"rhythm_bars_to_stream: a melody phrase plays one instrument: bar {i} is for the {bar['instrument'].lower()} and bar 0 is for the {bars[0]['instrument'].lower()}; give every bar the same instrument")
    m = copy.deepcopy(one.parts[0].getElementsByClass(stream.Measure)[0])
    m.removeByClass(clef.Clef)
    if i > 0:
      m.removeByClass(meter.TimeSignature)
      if bar["tempo_bpm"] == bars[i - 1]["tempo_bpm"]:
        m.removeByClass(tempo.MetronomeMark)
    m.number = i + 1
    measures.append(m)
  part = stream.Part()
  part.insert(0, first.getInstrument())
  for m in measures:
    part.append(m)
  part.getElementsByClass(stream.Measure)[0].insert(0, clef.bestClef(part.flatten()) if len(part.flatten().notes) else clef.TrebleClef())
  return voices(part)


def _accent_mask_check_int(name, value):
  if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 127:
    raise ValueError(f"accent_mask: {name} must be an int velocity 1-127, got {value!r}")


_LANE_THIRDS = {"": (4, 7), "m": (3, 7), "dim": (3, 6), "aug": (4, 8)}


def _lane_chord_pitches(name):
  """The three pitches of a chord name of a lane (Gb, F#m, Bdim or B°, Caug or C+), the root in octave 4, spelled in thirds; None when it is not such a name."""
  if not isinstance(name, str):
    return None
  plain = name.replace("♯", "#").replace("♭", "b").replace("°", "dim").replace("+", "aug")
  found = re.fullmatch(r"([A-G])(##|bb|#|b|)(m|dim|aug|)", plain)
  if found is None:
    return None
  letters, naturals = "CDEFGAB", (0, 2, 4, 5, 7, 9, 11)
  first = letters.index(found[1])
  root = naturals[first] + found[2].count("#") - found[2].count("b")
  out = []
  for i, up in enumerate((0, *_LANE_THIRDS[found[3]])):
    octave, letter = divmod(first + 2 * i, 7)
    sign = root + up - naturals[letter] - 12 * octave
    out.append(letters[letter] + ("#" * sign if sign > 0 else "-" * -sign) + str(4 + octave))
  return out


def chord_lane_to_stream(data, drums=None, n=1):
  """2026-12-24-1272: a chord lane on a piano, over one drum bar, as one Score at the lane's tempo.

  `data` is the JSON a chord lane holds:
    tempo_bpm   quarter-note BPM, a positive whole number
    chords      [{"chord": "F#m", "beats": 4}, ...]: a triad name (Gb, F#m, Bdim or B°, Caug or C+) and its length in quarter notes
    kind, key   "chord_lane", and the key the lane was written in; the key is not used, the names say it all
  `drums` is one rhythm bar (the JSON of a rhythm-data note), or None for the chords alone.
  `n` plays the whole n times.

  The bar runs straight on across the chords: it does not start again at each chord. It ends at the bar line after the
  last chord, where the next of the n times starts; until then the piano rests. The bar's own tempo is not used, and its
  time signature gives the chords their bars (4/4 without drums). A chord over a bar line is tied.

  Result composes with sequence()/voices(). `data` and `drums` are not changed."""
  _require_music21()
  fn = "chord_lane_to_stream"
  if not isinstance(data, dict):
    raise ValueError(f"{fn}: data must be a chord lane (a dict), got {type(data).__name__}")
  if data.get("kind", "chord_lane") != "chord_lane":
    raise ValueError(f"{fn}: data must have kind 'chord_lane', got {data['kind']!r}")
  items = data.get("chords")
  if not isinstance(items, (list, tuple)) or not items:
    raise ValueError(f"{fn}: chords must be a non-empty list of {{chord, beats}}, got {items!r}")
  bpm = data.get("tempo_bpm")
  if isinstance(bpm, bool) or not isinstance(bpm, int) or bpm <= 0:
    raise ValueError(f"{fn}: tempo_bpm must be a positive whole number, got {bpm!r}")
  if isinstance(n, bool) or not isinstance(n, int) or n < 1:
    raise ValueError(f"{fn}: n must be a whole number from 1, got {n!r}")
  chords, lengths = [], []
  for i, item in enumerate(items, 1):
    if not isinstance(item, dict):
      raise ValueError(f"{fn}: chord {i} must be a {{chord, beats}} dict, got {item!r}")
    pitches, beats = _lane_chord_pitches(item.get("chord")), item.get("beats")
    if pitches is None:
      raise ValueError(f"{fn}: chord {i} is {item.get('chord')!r}; a lane plays triads, written like C, F#m, Bdim, Caug")
    if isinstance(beats, bool) or not isinstance(beats, (int, float)) or not 0 < beats < float("inf"):
      raise ValueError(f"{fn}: chord {i} needs beats, a number above 0, got {beats!r}")
    chords.append(pitches)
    lengths.append(beats)
  bar = None
  meter_name = "4/4"
  if drums is not None:
    if not isinstance(drums, dict) or "channels" not in drums:
      raise ValueError(f"{fn}: drums must be one rhythm bar (a dict with channels), got {drums!r}")
    meter_name = drums.get("time_signature")
    if not isinstance(meter_name, str):
      raise ValueError(f"{fn}: drums needs a time_signature like '4/4', got {meter_name!r}")
    try:
      bar = rhythm_data_to_stream({**drums, "tempo_bpm": bpm})
    except ValueError as e:
      raise ValueError(f"{fn}: drums: {e}") from None
  meter_obj = meter.TimeSignature(meter_name)
  bar_ql = meter_obj.barDuration.quarterLength
  bars = math.ceil(sum(lengths) / bar_ql)

  piano = stream.Part()
  piano.append([instrument.Piano(), tempo.MetronomeMark(number=bpm), meter_obj])
  for lap in range(n):
    line = chord_stream(chords=chords, tempo=bpm, durations=lengths)
    line.removeByClass(tempo.MetronomeMark)
    for measure in _in_bars(line, meter_obj, bars * bar_ql):
      measure.removeByClass([meter.TimeSignature, clef.Clef] if lap else meter.TimeSignature)          # music21 writes a clef each time; the staff has one
      piano.append(measure)
  measures = list(piano.getElementsByClass(stream.Measure))
  for number, measure in enumerate(measures, 1):
    measure.number = number
  for mark in (meter_obj, *piano.getElementsByClass(tempo.MetronomeMark)):
    piano.remove(mark)
    measures[0].insert(0, mark)
  if bar is None:
    return voices(piano)
  under = repeat(bar, bars * n)
  for part in under.parts:                          # one tempo mark (the piano's), and one time signature a staff
    for i, measure in enumerate(part.getElementsByClass(stream.Measure)):
      measure.removeByClass(tempo.MetronomeMark if i == 0 else [tempo.MetronomeMark, meter.TimeSignature])
  return voices(piano, under)


_SCORE_KEY = re.compile(r"([A-G])([#b♯♭]?)(m| major| minor|)")
_SCORE_PITCH = re.compile(r"([A-G])(##|bb|#|b|)([1-7])")
_SCORE_CLEFS = {"treble": clef.TrebleClef, "bass": clef.BassClef, "alto": clef.AltoClef, "tenor": clef.TenorClef} if clef is not None else {}
_SCORE_HITS = {"kick": kick, "snare": snare, "hihat": closed_hihat}
_SCORE_DYNAMICS = ("pp", "p", "mp", "mf", "f", "ff")          # each 16 of MIDI velocity louder than the one before, mf is 90, as in the score editor


def _score_length(value, where):
  """A length of a score, a part of a whole note ("3/8"), in quarter notes. The shortest is a 64th and every length is a whole number of them, as in the score editor."""
  m = re.fullmatch(r"([0-9]+)/([0-9]+)", value) if isinstance(value, str) else None
  if m is None or int(m[2]) == 0 or int(m[1]) == 0 or 64 * int(m[1]) % int(m[2]):
    raise ValueError(f"score_to_stream: {where}: length {value!r} is not a part of a whole note, such as 1/4 or 3/8")
  return 4 * int(m[1]) / int(m[2])


def _score_list(value, name):
  if not isinstance(value, (list, tuple)) or not value or not all(isinstance(e, dict) for e in value):
    raise ValueError(f"score_to_stream: {name} must be a non-empty list of entries, got {value!r}")
  return value


def _score_meter(value):
  if not isinstance(value, dict) or not all(type(value.get(k)) is int for k in "nd") or not 1 <= value["n"] <= 32 or value["d"] not in (1, 2, 4, 8, 16):
    raise ValueError(f"score_to_stream: time must be like {{'n': 3, 'd': 4}}, got {value!r}")
  return meter.TimeSignature(f"{value['n']}/{value['d']}")


def _score_key(value):
  named = _SCORE_KEY.fullmatch(value.strip()) if isinstance(value, str) else None
  if named is None:
    raise ValueError(f"score_to_stream: key must be a letter A to G with an optional # or b, then major or minor, got {value!r}")
  return key.Key(named[1] + {"♯": "#", "♭": "-", "b": "-"}.get(named[2], named[2]), "minor" if named[3] in ("m", " minor") else "major")


def _score_bars(meter_obj, key_obj, changes, end):
  """The bars up to the one the time `end` (in quarter notes) is in: [(start, length, the time signature that begins there or None, the key signature or None)]."""
  out, at, now = [], 0.0, meter_obj
  while at < end:
    new_meter, new_key = changes.get(len(out) + 1, (None, None)) if out else (meter_obj, key_obj)
    now = new_meter or now
    out.append((at, now.barDuration.quarterLength, new_meter, new_key))
    at += out[-1][1]
  return out


def _score_marks(item, where, after=None, slurs=True):
  """The marks of an entry, checked: (dyn, hairpin, slur). after: the entry next to it on its line."""
  dyn, hairpin, slur = item.get("dyn"), item.get("hairpin"), item.get("slur")
  if dyn is not None and (item.get("rest") or dyn not in _SCORE_DYNAMICS):
    raise ValueError(f"score_to_stream: {where}: dyn must be {', '.join(_SCORE_DYNAMICS)}, on a note and not on a rest, got {dyn!r}")
  if hairpin is not None and hairpin not in ("<", ">"):
    raise ValueError(f"score_to_stream: {where}: hairpin must be '<' or '>', got {hairpin!r}")
  if slur and (not slurs or item.get("rest") or after is None or after.get("rest")):
    raise ValueError(f"score_to_stream: {where} has a slur, but no note comes right after it")
  return dyn, hairpin, bool(slur)


def _score_loudness(lines):
  """How loud a staff is: a function of the time, in dynamics from mf (pp -3 to ff 2). lines: its lines of music, each [(start, length, dyn, hairpin)].
  A mark holds until the next one. A hairpin goes to the first mark inside it or at its end that is further its way, else one dynamic further."""
  marks = []
  for line in lines:
    run = None
    for start, length, dyn, hairpin in line:
      if dyn:
        marks.append([start, 0, _SCORE_DYNAMICS.index(dyn) - 3, None])
      if hairpin and run and run[2] == hairpin:
        run[3] = start + length
      elif hairpin:
        run = [start, 1, hairpin, start + length]
        marks.append(run)
      else:
        run = None
  marks.sort(key=lambda m: m[:2])

  def level(t):
    now = 0.0
    for start, wide, what, stop in marks:
      if start > t:
        break
      if not wide:
        now = what
        continue
      way = 1 if what == "<" else -1
      aim = next(((m[0], m[2]) for m in marks if not m[1] and start < m[0] <= stop and (m[2] - now) * way > 0), (stop, max(-3, min(2, now + way))))
      now += (aim[1] - now) * min(1, (t - start) / (aim[0] - start))
    return now
  level.marked = bool(marks)
  return level


def _score_line(entries, measures, grid):
  """One line of music put into full measures (or voices). entries: [(start, length, make, tied)] in quarter notes, one after the other, make() a new note or chord, tied
  the set of pitches held into the next entry (None: a drum hit, never tied and cut at the bar line). grid: the bars (_score_bars). A note over a bar line is cut there and tied; what no entry fills is a rest."""
  from music21 import tie as _tie
  held, ends, starts = set(), [0.0] * len(measures), [b[0] for b in grid]

  def rest(i, upto):
    if upto > ends[i]:
      measures[i].insert(ends[i], note.Rest(quarterLength=upto - ends[i]))
      ends[i] = upto
  for start, length, make, tied in entries:
    at, left = start, length
    while left > 0:
      i = bisect.bisect_right(starts, at) - 1
      here = at - starts[i]
      piece = min(left, grid[i][1] - here)
      rest(i, here)
      sound = make()
      sound.quarterLength = piece
      if tied is not None:
        for one in (sound.notes if isinstance(sound, chord.Chord) else [sound]):
          midi = one.pitch.midi
          back, on = midi in held, left > piece or midi in tied
          if back or on:
            one.tie = _tie.Tie("continue" if back and on else "start" if on else "stop")
        held = {q.midi for q in sound.pitches if left > piece or q.midi in tied}
      measures[i].insert(here, sound)
      ends[i] = here + piece
      if tied is None:
        break
      at, left = at + piece, left - piece
  for i in range(len(measures)):
    rest(i, grid[i][1])


def _score_part(inst, entries, grid, pitched=True, bpm=None, clef_obj=None, second=(), turns=()):
  """One staff in full measures: a line of music (_score_line), and a second voice in the bars where it has a note. pitched: with the key signatures. turns: [(bar, the name of the clef that begins there)]."""
  measures = [stream.Measure(number=i + 1) for i in range(len(grid))]
  both = {i for start, length, _, _ in second for i, bar in enumerate(grid) if start < bar[0] + bar[1] and start + length > bar[0]}
  lines = [[stream.Voice(id=str(v)) if i in both else m for i, m in enumerate(measures)] for v in (1, 2)] if both else [measures]
  _score_line(entries, lines[0], grid)
  if both:
    _score_line(second, [v if i in both else stream.Voice() for i, v in enumerate(lines[1])], grid)
    for i in sorted(both):
      for line in lines:
        measures[i].insert(0, line[i])
  if clef_obj is not None:
    measures[0].insert(0, clef_obj)
  for bar, name in turns:
    if bar <= len(measures):
      measures[bar - 1].insert(0, _SCORE_CLEFS[name]())
  for measure, (_, _, new_meter, new_key) in zip(measures, grid):
    if new_key is not None and pitched:
      measure.insert(0, copy.deepcopy(new_key))
    if new_meter is not None:
      measure.insert(0, copy.deepcopy(new_meter))
  if bpm is not None:
    measures[0].insert(0, tempo.MetronomeMark(number=bpm))
  part = stream.Part()
  part.insert(0, inst)
  for measure in measures:
    part.append(measure)
  return part


def score_to_stream(data):
  """2026-12-29-1320a: a score written in the score editor ("Copy as score", a note in scores/), as one Score that plays what the editor plays.

  `data` is the JSON such a note holds:
    kind        "score"
    key         "G major", "Bb minor", "F#m": the key signature
    tempo_bpm   quarter-note BPM
    time        {"n": 3, "d": 4}
    notes       [{"pitch": "F#4", "length": "3/8", "tie": true}, {"pitch": ["C4", "E4"], "length": "1/4"}, {"rest": true, "length": "1/8"}]:
                one after the other; a length is a part of a whole note; tie: held into the next entry, which has the same pitch
                (of two or more pitches at once all must be held: where only some are, music21's MIDI strikes those again).
                "staff": 2 and "voice": 2 (2026-12-29-1320b; none said: 1): the notes of one voice of one staff stand one after the
                other from the start, whatever stands between them in the list. Four staves at the most, two voices on each
    clef        (optional) "treble" (none said), "bass", "alto" or "tenor", or a list of them, one a staff from the top
    changes     (optional, 2026-12-29-1320d) another key or time from a bar on: [{"bar": 3, "key": "D major", "time": {"n": 3, "d": 4}}], one of
                the two or both; bars count from 1, bar 2 at the least, in order. Also "clef" (2026-12-29-1322b): another clef from that bar
                on, the first staff's name or a list, one a staff from the top, None where nothing changes; it changes no sound
    dyn, hairpin, slur   (optional, 1320d) on an entry of notes, the first two on a drum entry too: "dyn": "pp" to "ff", how loud its staff is from there on;
                "hairpin": "<" or ">", on every entry under it; "slur": true, on every note but the last one under it
    chords      (optional) [{"chord": "Gb", "beats": 4}, {"rest": true, "beats": 2}]: triads over the notes, a beat is a quarter note
    drums       (optional) [{"hits": ["kick", "hihat"], "length": "1/8"}, {"rest": true, "length": "1/8"}]

  The staves: the notes on a piano (two staves of notes in a brace), the chords on a piano an octave under their name and softer (they follow the first staff's dynamics), then a staff for each drum that is
  used. Every staff has the same bars; the last one is filled with rests. Composes with sequence()/voices(). `data` is not changed."""
  _require_music21()
  fn = "score_to_stream"
  if not isinstance(data, dict):
    raise ValueError(f"{fn}: data must be a score (a dict), got {type(data).__name__}")
  if data.get("kind") != "score":
    raise ValueError(f"{fn}: data must have kind 'score', got {data.get('kind')!r}")
  bpm = data.get("tempo_bpm")
  if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not 0 < bpm < float("inf"):
    raise ValueError(f"{fn}: tempo_bpm must be a positive number, got {bpm!r}")
  meter_obj, key_obj = _score_meter(data.get("time")), _score_key(data.get("key"))
  changes, turns = {}, []          # turns: [(bar, its clefs, one a staff or None)]
  for i, item in enumerate(_score_list(data["changes"], "changes") if data.get("changes") else [], 1):
    if type(item.get("bar")) is not int or item["bar"] <= max(changes, default=1) or all(item.get(k) is None for k in ("key", "time", "clef")):
      raise ValueError(f"{fn}: change {i} must say its bar, 2 at the least and one after the other, and a key, a time or a clef, got {item!r}")
    changes[item["bar"]] = (None if item.get("time") is None else _score_meter(item["time"]), None if item.get("key") is None else _score_key(item["key"]))
    if item.get("clef") is not None:
      names = [item["clef"]] if isinstance(item["clef"], str) else item["clef"]
      if not isinstance(names, (list, tuple)) or not any(names) or any(n is not None and (not isinstance(n, str) or n not in _SCORE_CLEFS) for n in names):
        raise ValueError(f"{fn}: change {i}: clef must be treble, bass, alto or tenor, or a list of them, one a staff (None: as before), got {item['clef']!r}")
      turns.append((item["bar"], names))

  clefs = data.get("clef", [])
  clefs = [clefs] if isinstance(clefs, str) else clefs
  if not isinstance(clefs, (list, tuple)) or len(clefs) > 4 or any(not isinstance(c, str) or c not in _SCORE_CLEFS for c in clefs):
    raise ValueError(f"{fn}: clef must be treble, bass, alto or tenor, or a list of them, one for each of the four staves at the most, got {data.get('clef')!r}")
  rows = {(n + 1, 1): [] for n in range(max(1, len(clefs)))}
  for i, item in enumerate(_score_list(data.get("notes"), "notes"), 1):
    length = _score_length(item.get("length"), f"note {i}")
    where = (item.get("staff", 1), item.get("voice", 1))
    if type(where[0]) is not int or not 1 <= where[0] <= 4 or type(where[1]) is not int or not 1 <= where[1] <= 2:
      raise ValueError(f"{fn}: note {i}: staff must be 1 to 4 and voice 1 or 2, got {where[0]!r} and {where[1]!r}")
    pitches = []
    if not item.get("rest"):
      names = item.get("pitch")
      for name in names if isinstance(names, (list, tuple)) and names else [names]:
        m = _SCORE_PITCH.fullmatch(name) if isinstance(name, str) else None
        if m is None:
          raise ValueError(f"{fn}: note {i}: pitch {name!r} is not a letter A to G, an optional # or b, and an octave 1 to 7 (F#4, Bb3)")
        pitches.append(pitch.Pitch(m[1] + m[2].replace("b", "-") + m[3]))
    row = rows.setdefault(where, [])
    row.append((row[-1][0] + row[-1][1] if row else 0.0, length, pitches, bool(item.get("tie")) and bool(pitches), i, item))
  tunes, marks, bows = {}, {}, []          # bows: [(the staff, "slur", "<" or ">", the entries under it)]; an entry's notes, one for each piece of it, are in `made`
  made = {}
  for where, row in rows.items():
    tunes[where] = []
    marks[where] = [(start, length) + _score_marks(item, f"note {number}", row[i + 1][5] if i + 1 < len(row) else None) for i, (start, length, _, _, number, item) in enumerate(row)]
    for what, column in (("slur", 4), ("hairpin", 3)):
      run = []
      for i, mark in enumerate(marks[where] + [(None,) * 5]):
        if run and mark[column] != marks[where][run[0]][column]:
          bows.append((where[0], marks[where][run[0]][column], [row[k][4] for k in run + ([i] if what == "slur" else [])]))
          run = []
        if mark[column]:
          run.append(i)
    for i, (start, length, pitches, tied, number, _) in enumerate(row):
      after = {q.midi for q in row[i + 1][2]} if i + 1 < len(row) else set()
      on = {q.midi for q in pitches} & after if tied else set()
      if tied and not on:
        raise ValueError(f"{fn}: note {number} is tied, but the next one has none of its pitches")
      if pitches:
        def sound(p=pitches, number=number, staff=where[0], start=start):
          one = note.Note(copy.deepcopy(p[0])) if len(p) == 1 else chord.Chord(copy.deepcopy(p))
          loud(one, staff, start)
          made.setdefault(number, []).append(one)
          return one
        tunes[where].append((start, length, sound, on))
  levels = {staff: _score_loudness([[m[:4] for m in marks[w]] for w in marks if w[0] == staff]) for staff, _ in rows}

  def loud(one, staff, at, most=90):          # nothing is set where nothing is marked
    if levels[staff].marked:
      one.volume.velocity = round(most * (90 + 16 * levels[staff](at)) / 90)
      one.volume.velocityIsRelative = False          # music21 would count its own Dynamic in as well
    elif most != 90:
      one.volume.velocity = most
  grid = _score_bars(meter_obj, key_obj, changes, max(row[-1][0] + row[-1][1] for row in rows.values() if row))
  end = grid[-1][0] + grid[-1][1]

  under, at = [], 0.0
  if data.get("chords") is not None:
    for i, item in enumerate(_score_list(data["chords"], "chords"), 1):
      beats = item.get("beats")
      if isinstance(beats, bool) or not isinstance(beats, (int, float)) or not 0 < beats < float("inf"):
        raise ValueError(f"{fn}: chord {i} needs beats, a number above 0, got {beats!r}")
      if not item.get("rest"):
        names = _lane_chord_pitches(item.get("chord"))
        if names is None:
          raise ValueError(f"{fn}: chord {i} is {item.get('chord')!r}; a score plays triads, written like C, F#m, Bdim, Caug")
        if at >= end:
          raise ValueError(f"{fn}: chord {i} stands after the last bar")

        def triad(names=names, at=at):
          one = chord.Chord([pitch.Pitch(n).transpose(-12) for n in names])
          loud(one, 1, at, 56)
          return one
        under.append((at, min(beats, end - at), triad, set()))
      at += beats

  hits, at, strokes = [], 0.0, []
  if data.get("drums") is not None:
    for i, item in enumerate(_score_list(data["drums"], "drums"), 1):
      length = _score_length(item.get("length"), f"drums {i}")
      strokes.append((at, length) + _score_marks(item, f"drums {i}", slurs=False)[:2])
      if not item.get("rest"):
        names = item.get("hits")
        if not isinstance(names, (list, tuple)) or not names or any(n not in _SCORE_HITS for n in names) or len(set(names)) < len(names):
          raise ValueError(f"{fn}: drums {i}: hits must be kick, snare or hihat, each once, got {names!r}")
        hits.append((at, length, names))
      at += length
    if at > end:
      raise ValueError(f"{fn}: the drums go on after the last bar")
  levels["drums"] = _score_loudness([strokes])

  count = max(staff for staff, _ in rows)
  if any(len(names) > count for _, names in turns):
    raise ValueError(f"{fn}: a change has a clef for a staff that is not there: the score has {count}")
  clefs = [clefs[i] if i < len(clefs) else "bass" if i == 1 else "treble" for i in range(count)]
  parts = [_score_part(instrument.Piano(), tunes.get((i + 1, 1), []), grid, True, None if i else bpm, _SCORE_CLEFS[c](), tunes.get((i + 1, 2), []),
                       [(bar, names[i]) for bar, names in turns if i < len(names) and names[i]]) for i, c in enumerate(clefs)]
  for row in rows.values():
    for *_, number, item in row:
      if item.get("dyn"):
        first = made[number][0]
        first.activeSite.insert(first.offset, dynamics.Dynamic(item["dyn"]))
  for staff, what, numbers in bows:
    ends = [made[n] for n in numbers if n in made]          # a hairpin may begin or end over a rest
    if ends:
      span = {True: _spanner.Slur, "<": dynamics.Crescendo, ">": dynamics.Diminuendo}[what]
      parts[staff - 1].insert(0, span(ends[0][0], ends[-1][0 if what is True else -1]))
  if under:
    parts.append(_score_part(instrument.Piano(), under, grid))
  for name, make_drum in _SCORE_HITS.items():
    mine = [(start, length) for start, length, names in hits if name in names]
    if mine:
      inst = make_drum()

      def strike(start, midi=inst.percMapPitch):
        n = note.Note("C4")
        n.pitch.midi = midi
        loud(n, "drums", start)
        return n
      parts.append(_score_part(inst, [(start, length, functools.partial(strike, start), None) for start, length in mine], grid, False))
  made = voices(*parts)
  if count == 2:
    from music21 import layout as _layout
    made.insert(0, _layout.StaffGroup(list(made.parts)[:2], symbol="brace", barTogether=True))
  return made


def accent_mask(base, mask, mask_channel=None, accent=112, normal=72):
  """Modulate one rhythm with another: accent `base`'s hits wherever `mask` hits. Beat-as-data Phase 3 —
  the first modulation primitive. Rhythm-data in, rhythm-data out (feed the result to rhythm_data_to_stream).

  A step of the result is, per channel of `base`:
    base rest                         -> a rest (rests stay silent regardless of the mask)
    base hit, at a mask-hit step      -> `accent`
    base hit, at any other step       -> `normal`
  A step is a *mask hit* when ANY channel of `mask` hits there (the union across channels), or, when
  `mask_channel` is given, only when that one channel hits there (ValueError if `mask` has no such
  channel). A base step that already carries an int velocity is just "a hit" and is overwritten.

  `base` and `mask` must agree on time_signature, steps and group_size, else ValueError naming the
  mismatch — no resampling, no silent alignment. The result keeps base's time_signature, steps,
  group_size, swing_pct, tempo_bpm and channel names (base's tempo wins — first input wins); it is a new
  dict that shares nothing with either input, and neither input is mutated. `accent` and `normal` are
  ints 1-127. Steps use the same schema as rhythm_data_to_stream (false/0, true, int 1-127)."""
  for label, d in (("base", base), ("mask", mask)):
    if not isinstance(d, dict):
      raise ValueError(f"accent_mask: {label} must be a rhythm-data dict, got {type(d).__name__}")
    for key_name in ("time_signature", "steps", "group_size", "channels"):
      if key_name not in d:
        raise ValueError(f"accent_mask: {label} is missing required field {key_name!r}")
    if not isinstance(d["channels"], dict) or not d["channels"]:
      raise ValueError(f"accent_mask: {label} channels must be a non-empty dict")
  for key_name in ("time_signature", "steps", "group_size"):
    if base[key_name] != mask[key_name]:
      raise ValueError(
        f"accent_mask: base and mask disagree on {key_name} "
        f"(base={base[key_name]!r}, mask={mask[key_name]!r})"
      )
  _accent_mask_check_int("accent", accent)
  _accent_mask_check_int("normal", normal)
  steps = base["steps"]
  if mask_channel is not None and mask_channel not in mask["channels"]:
    raise ValueError(
      f"accent_mask: mask_channel {mask_channel!r} is not a channel of mask "
      f"(mask channels: {sorted(mask['channels'])})"
    )

  def _hit_flags(label, channels, only=None):
    out = {}
    for channel_name, channel_steps in channels.items():
      if only is not None and channel_name != only:
        continue
      if not isinstance(channel_steps, (list, tuple)) or len(channel_steps) != steps:
        raise ValueError(
          f"accent_mask: {label} channel {channel_name!r} must be a list of {steps} steps"
        )
      out[channel_name] = [
        _rhythm_step_velocity(v, "accent_mask", channel_name, i) is not _RHYTHM_REST
        for i, v in enumerate(channel_steps)
      ]
    return out

  mask_hits = [False] * steps
  for flags in _hit_flags("mask", mask["channels"], only=mask_channel).values():
    mask_hits = [a or b for a, b in zip(mask_hits, flags)]
  base_hits = _hit_flags("base", base["channels"])

  result = copy.deepcopy(base)
  result["channels"] = {
    channel_name: [
      (accent if mask_hits[i] else normal) if is_hit else False
      for i, is_hit in enumerate(flags)
    ]
    for channel_name, flags in base_hits.items()
  }
  return result


# Beat-as-data Phase 4 — growing a one-bar seed into a longer developed pattern. The three styles are small,
# deterministic and hand-checkable (drum_chorus's named profiles are the precedent). All need a 16-step grid.
_RHYTHM_EXTEND_STYLES = ("repeat_with_fills", "building", "ghost_notes")
_RHYTHM_FILL_VELOCITIES = (64, 80, 96, 112)     # snare steps 12-15 of a filled bar, a crescendo into the next bar
_RHYTHM_GHOST_VELOCITY = 36
_RHYTHM_BUILDING_LOUD, _RHYTHM_BUILDING_SOFT = 80, 56   # hi-hat velocities: on the beat / off it (both < accent threshold)


def _rhythm_building_hihat(bar_index):
  """Hi-hat for bar `bar_index` of the `building` style: quarters, then eighths, then sixteenths."""
  if bar_index == 0:
    hit_steps = range(0, 16, 4)
  elif bar_index == 1:
    hit_steps = range(0, 16, 2)
  else:
    hit_steps = range(16)
  return [
    (_RHYTHM_BUILDING_LOUD if i % 4 == 0 else _RHYTHM_BUILDING_SOFT) if i in hit_steps else False
    for i in range(16)
  ]


def extend_rhythm(data, bars=4, style="repeat_with_fills", tempo_change_pct=0):
  """Grow a one-bar rhythm-data seed into `bars` bars. Returns a LIST of rhythm-data dicts, one per bar (feed it
  to rhythm_bars_to_stream); pure — `data` is never mutated and no list is shared between the returned bars.

  `bars` is an int 1-64 (bool rejected). `style` is one of:
    repeat_with_fills  every bar is a copy of the seed; bar i also gets a FILL when (i + 1) % 4 == 0 (the end of every
                       4-bar phrase) or when it is the LAST bar and the bar before it was not filled (so a result
                       never ends in two fills back to back): steps 12-15 of kick and hihat are cleared and snare
                       steps 12-15 become [64, 80, 96, 112] (replacing whatever the snare had there). Filled bars:
                       1 -> [0], 4 -> [3], 5 -> [3], 6 -> [3, 5], 8 -> [3, 7], 9 -> [3, 7], 10 -> [3, 7, 9].
    building           kick and snare are the seed's in every bar; the hi-hat is REBUILT by density — bar 0
                       quarters (steps 0, 4, 8, 12), bar 1 eighths (even steps), bar >= 2 sixteenths — at
                       velocity 80 on steps divisible by 4, else 56. The seed's own hi-hat is ignored.
    ghost_notes        every bar starts as a copy of the seed; snare ghosts at velocity 36 are added on steps with
                       step % 4 == 3 in even bars and step % 4 == 1 in odd bars, never on a step where the SEED's
                       snare or kick already hits. Seed hits are left exactly as they were.
  All styles need a 16-step grid (steps == 16, group_size == 4 — 4/4 in sixteenths); any other grid raises
  ValueError rather than being resampled. A channel missing from the seed counts as all rest; a style that adds
  hits to a missing channel creates it, and every returned bar then carries the same channel set (so the bars
  line up when sequenced by position). Top-level fields (time_signature, steps, group_size, swing_pct,
  tempo_bpm) are the seed's — unless `tempo_change_pct` is given. The accent threshold is never reached by
  building's or ghost_notes' velocities; a fill's final 112 is an accent.

  `tempo_change_pct` (a number from -90 to +100, bool rejected; default 0 = exactly the result above) is a
  ritardando (negative) or accelerando (positive) over the bars: bar i gets
  tempo_bpm = round(T * (1 + (tempo_change_pct / 100) * i / (bars - 1))), T being the seed's tempo_bpm, rounded
  HALF UP to an int. The first bar keeps T, the last bar reaches T * (1 + tempo_change_pct / 100), and a single
  bar stays at T. The tempo changes in STEPS, one per bar (a tempo mark at each bar when the bars are joined by
  rhythm_bars_to_stream), not as a continuous ramp inside a bar. Example: seed 100 bpm, bars=8, tempo_change_pct=-20
  gives 100, 97, 94, 91, 89, 86, 83, 80. With a non-zero percentage the seed's tempo_bpm must be a number."""
  if isinstance(bars, bool) or not isinstance(bars, int) or not 1 <= bars <= 64:
    raise ValueError(f"extend_rhythm: bars must be an int from 1 to 64, got {bars!r}")
  if isinstance(tempo_change_pct, bool) or not isinstance(tempo_change_pct, (int, float)) or not -90 <= tempo_change_pct <= 100:
    raise ValueError(f"extend_rhythm: tempo_change_pct must be a number from -90 to 100, got {tempo_change_pct!r}")
  if isinstance(data, dict) and "notes" in data:     # 2026-11-24-1031: a MELODY bar is repeated as it is: nothing is added, the tempo is its own
    if style != "repeat" or tempo_change_pct != 0:
      raise ValueError(f"extend_rhythm: {_MELODY_ON_BEATS}: fills, building up, ghost notes and a change of tempo are for a rhythm bar; a melody bar is repeated as it is (style \"repeat\").")
    return [copy.deepcopy(data) for _ in range(bars)]
  if style == "repeat":
    raise ValueError("extend_rhythm: a plain repeat is for melody bars; a rhythm bar is extended with fills, building up or ghost notes")
  if style not in _RHYTHM_EXTEND_STYLES:
    raise ValueError(
      f"extend_rhythm: unknown style {style!r}; valid styles: {', '.join(_RHYTHM_EXTEND_STYLES)}"
    )
  if not isinstance(data, dict):
    raise ValueError(f"extend_rhythm: data must be a rhythm-data dict, got {type(data).__name__}")
  for key_name in ("time_signature", "steps", "group_size", "channels"):
    if key_name not in data:
      raise ValueError(f"extend_rhythm: missing required field {key_name!r}")
  if data["steps"] != 16 or data["group_size"] != 4 or isinstance(data["steps"], bool):
    raise ValueError(
      "extend_rhythm: every style needs a 16-step grid (steps == 16, group_size == 4, i.e. 4/4 in sixteenths); "
      f"got steps={data['steps']!r}, group_size={data['group_size']!r}"
    )
  channels = data["channels"]
  if not isinstance(channels, dict):
    raise ValueError("extend_rhythm: channels must be a dict")
  unknown = sorted(c for c in channels if c not in _RHYTHM_CHANNEL_INSTRUMENTS)
  if unknown:
    raise ValueError(
      f"extend_rhythm: unknown channel(s) {unknown}; supported: {sorted(_RHYTHM_CHANNEL_INSTRUMENTS)}"
    )
  seed_hits = {}
  for channel_name, steps_in in channels.items():
    if not isinstance(steps_in, (list, tuple)) or len(steps_in) != 16:
      raise ValueError(f"extend_rhythm: channel {channel_name!r} must be a list of 16 steps")
    seed_hits[channel_name] = [
      _rhythm_step_velocity(v, "extend_rhythm", channel_name, i) is not _RHYTHM_REST
      for i, v in enumerate(steps_in)
    ]

  built = []
  for i in range(bars):
    bar_channels = {name: list(steps_in) for name, steps_in in channels.items()}
    if style == "repeat_with_fills":
      # Fill at the end of each 4-bar phrase; and on a last bar that does NOT directly follow one (the bar before bar i,
      # i - 1, was filled by the phrase rule exactly when i % 4 == 0 — the last-bar rule only ever applies to the last bar).
      if (i + 1) % 4 == 0 or (i == bars - 1 and not (i > 0 and i % 4 == 0)):
        for name in ("kick", "hihat"):
          if name in bar_channels:
            bar_channels[name][12:16] = [False] * 4
        bar_channels.setdefault("snare", [False] * 16)
        bar_channels["snare"][12:16] = list(_RHYTHM_FILL_VELOCITIES)
    elif style == "building":
      bar_channels["hihat"] = _rhythm_building_hihat(i)
    else:  # ghost_notes
      snare_out = bar_channels.setdefault("snare", [False] * 16)
      ghost_residue = 3 if i % 2 == 0 else 1
      for step in range(16):
        if step % 4 != ghost_residue:
          continue
        if seed_hits.get("snare", [False] * 16)[step] or seed_hits.get("kick", [False] * 16)[step]:
          continue
        snare_out[step] = _RHYTHM_GHOST_VELOCITY
    built.append(bar_channels)

  # Every bar gets the same channel set, in the seed's order then the canonical order for created channels.
  order = list(channels)
  for name in _RHYTHM_CHANNEL_INSTRUMENTS:
    if name not in order and any(name in b for b in built):
      order.append(name)
  result = []
  for bar_channels in built:
    bar = {k: copy.deepcopy(v) for k, v in data.items() if k != "channels"}
    bar["channels"] = {name: bar_channels.get(name, [False] * 16) for name in order}
    result.append(bar)
  if tempo_change_pct != 0:
    seed_tempo = data.get("tempo_bpm")
    if isinstance(seed_tempo, bool) or not isinstance(seed_tempo, (int, float)) or not seed_tempo > 0:
      raise ValueError(f"extend_rhythm: tempo_change_pct needs the seed's tempo_bpm to be a positive number, got {seed_tempo!r}")
    for i, bar in enumerate(result):
      if bars > 1:
        bar["tempo_bpm"] = _rhythm_stepped_tempo(seed_tempo, tempo_change_pct, i, bars)
  return result


def _rhythm_stepped_tempo(seed_tempo, pct, bar_index, bars):
  """Bar `bar_index` of `bars` on a linear ramp from `seed_tempo` to seed_tempo * (1 + pct/100), as an int, rounded half up (never below 1)."""
  exact = seed_tempo * (1 + (pct / 100) * bar_index / (bars - 1))
  return max(1, int(math.floor(exact + 0.5)))


# Slack for comparing a mixed presence against a threshold: 1 - 0.9 is 0.09999999999999998 in floats, so a hit sitting
# exactly at its own slider weight must not be lost to representation error.
_RHYTHM_MIX_EPSILON = 1e-9


def _rhythm_mix_number(value, name, low, high):
  if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
    raise ValueError(f"mix_rhythm: {name} must be a number from {low} to {high}, got {value!r}")
  return value


def _rhythm_mix_fields(data, which, fn_name="mix_rhythm"):
  """Validate the top-level fields of one input bar of mix_rhythm."""
  if not isinstance(data, dict):
    raise ValueError(f"{fn_name}: {which} must be a rhythm-data dict, got {type(data).__name__}")
  if "notes" in data:                       # 2026-11-24-1031: Mix, Morph, Thin out and Double up work on hits, not on pitches
    raise ValueError(f"{fn_name}: {which} is a melody bar. {_MELODY_ON_BEATS}.")
  for key_name in ("time_signature", "steps", "group_size", "tempo_bpm", "channels"):
    if key_name not in data:
      raise ValueError(f"{fn_name}: {which} is missing required field {key_name!r}")
  tempo = data["tempo_bpm"]
  if isinstance(tempo, bool) or not isinstance(tempo, (int, float)) or not tempo > 0:
    raise ValueError(f"{fn_name}: {which} tempo_bpm must be a positive number, got {tempo!r}")
  swing = data.get("swing_pct", 0)
  if isinstance(swing, bool) or not isinstance(swing, (int, float)) or not 0 <= swing <= 100:
    raise ValueError(f"{fn_name}: {which} swing_pct must be a number 0-100, got {swing!r}")
  steps = data["steps"]
  if isinstance(steps, bool) or not isinstance(steps, int) or steps <= 0:
    raise ValueError(f"{fn_name}: {which} steps must be a positive int, got {steps!r}")
  if not isinstance(data["channels"], dict):
    raise ValueError(f"{fn_name}: {which} channels must be a dict")


def _rhythm_mix_channels(data, which, fn_name="mix_rhythm"):
  """Parse the channels of one input bar of mix_rhythm; returns {channel: [step velocity or _RHYTHM_REST or None]} (None = plain true)."""
  channels = data["channels"]
  unknown = sorted(c for c in channels if c not in _RHYTHM_CHANNEL_INSTRUMENTS)
  if unknown:
    raise ValueError(
      f"{fn_name}: {which} has unknown channel(s) {unknown}; supported: {sorted(_RHYTHM_CHANNEL_INSTRUMENTS)}"
    )
  parsed = {}
  for channel_name, steps_in in channels.items():
    if not isinstance(steps_in, (list, tuple)) or len(steps_in) != data["steps"]:
      raise ValueError(f"{fn_name}: {which} channel {channel_name!r} must be a list of {data['steps']} steps")
    parsed[channel_name] = [_rhythm_step_velocity(v, fn_name, channel_name, i) for i, v in enumerate(steps_in)]
  return parsed


def mix_rhythm(a, b, weight=0.5, threshold=0.5, ghost=False):
  """One rhythm-data bar that is a weighted mix of two bars (score-first M7 Phase A). Pure — `a` and `b` are never
  mutated and the result shares no list with them; no randomness.

  `a` and `b` are rhythm-data dicts that agree on time_signature, steps and group_size (any step count, not only 16;
  the first disagreement, in that order, raises ValueError naming mix_rhythm, the field and both values).
  `weight` (a number 0-1, bool rejected) is the weight of `a`: 1 is all `a`, 0 is all `b`. `threshold` is a number
  0-1; `ghost` is a bool.

  Channels are the union, in first-seen order (a's, then b's new ones); a channel one bar lacks counts as all rest.
  Per step and channel, presence is 1 for a hit (true or an int velocity) and 0 for a rest, and
  v = weight * presence_a + (1 - weight) * presence_b. A hit is PLACED when v >= threshold (compared with a 1e-9
  slack so a hit sitting exactly at its own slider weight is never lost to float error) and v > 0 — a step that
  neither bar hits is never a hit, even at threshold 0. TIES: at weight 0.5 and threshold 0.5, a hit in only ONE
  bar has v = 0.5 and IS placed (the result is the union of the hits); raise the threshold above 0.5 for the
  intersection. A hit only `a` has is placed when weight >= threshold; one only `b` has when 1 - weight >= threshold.

  A placed hit's velocity is the mean of the velocities of the bars that HAVE a hit there and carry a positive
  weight, weighted by `weight` and `1 - weight` renormalised over those bars; a plain `true` counts as 90. The mean
  is rounded HALF UP to an int 1-127. The hit stays a plain `true` only if every contributing hit was a plain `true`.
  With ghost=True, a step that fails the threshold but has v >= threshold / 2 and v > 0 becomes a ghost hit at
  velocity 36 (the same velocity extend_rhythm's ghost_notes uses). So weight 1 gives `a` exactly (hits and
  velocities, a plain true staying plain) and weight 0 gives `b`, at any threshold up to 1.

  tempo_bpm and swing_pct are weight * a + (1 - weight) * b, rounded half up to an int (a tempo never below 1; a
  missing swing_pct counts as 0). The other top-level fields are `a`'s. The result is one rhythm-data dict; feed
  it to rhythm_bars_to_stream (alone or in a list) like any one-bar pattern."""
  weight = _rhythm_mix_number(weight, "weight", 0, 1)
  threshold = _rhythm_mix_number(threshold, "threshold", 0, 1)
  if not isinstance(ghost, bool):
    raise ValueError(f"mix_rhythm: ghost must be a bool, got {ghost!r}")
  _rhythm_mix_fields(a, "a")
  _rhythm_mix_fields(b, "b")
  for key_name in ("time_signature", "steps", "group_size"):
    if a[key_name] != b[key_name]:
      raise ValueError(
        f"mix_rhythm: a and b must agree on {key_name}, but a has {a[key_name]!r} and b has {b[key_name]!r}"
      )
  channels_a = _rhythm_mix_channels(a, "a")
  channels_b = _rhythm_mix_channels(b, "b")
  steps = a["steps"]
  order = list(channels_a) + [name for name in channels_b if name not in channels_a]
  rest_row = [_RHYTHM_REST] * steps
  mixed = {}
  for name in order:
    row_a = channels_a.get(name, rest_row)
    row_b = channels_b.get(name, rest_row)
    out_row = []
    for i in range(steps):
      hit_a = row_a[i] is not _RHYTHM_REST
      hit_b = row_b[i] is not _RHYTHM_REST
      v = (weight if hit_a else 0) + ((1 - weight) if hit_b else 0)
      if v > 0 and v >= threshold - _RHYTHM_MIX_EPSILON:
        contributors = [(w, row[i]) for w, row, hit in ((weight, row_a, hit_a), (1 - weight, row_b, hit_b)) if hit and w > 0]
        if all(velocity is None for _, velocity in contributors):
          out_row.append(True)
        else:
          total = sum(w for w, _ in contributors)
          mean = sum(w * (_RHYTHM_DEFAULT_VELOCITY if velocity is None else velocity) for w, velocity in contributors) / total
          out_row.append(min(127, max(1, int(math.floor(mean + 0.5)))))
      elif ghost and v > 0 and v >= threshold / 2 - _RHYTHM_MIX_EPSILON:
        out_row.append(_RHYTHM_GHOST_VELOCITY)
      else:
        out_row.append(False)
    mixed[name] = out_row
  result = {k: copy.deepcopy(val) for k, val in a.items() if k != "channels"}
  mix_of = lambda x, y: max(1, int(math.floor(weight * x + (1 - weight) * y + 0.5)))
  result["tempo_bpm"] = mix_of(a["tempo_bpm"], b["tempo_bpm"])
  result["swing_pct"] = int(math.floor(weight * a.get("swing_pct", 0) + (1 - weight) * b.get("swing_pct", 0) + 0.5))
  result["channels"] = mixed
  return result


_RHYTHM_MORPH_ORDERS = ("musical", "seeded", "by_channel")


def _rhythm_morph_int(value, name, low):
  if isinstance(value, bool) or not isinstance(value, int) or value < low:
    raise ValueError(f"morph_rhythm: {name} must be an int of at least {low}, got {value!r}")
  return value


def _rhythm_morph_strength(step, group_size):
  """How strong a metric position a step is on the bar's group grid: 3 at step 0, 2 at the other group starts, 1 at the midpoint of a group
  (when the group has one), 0 everywhere else."""
  if step == 0:
    return 3
  if step % group_size == 0:
    return 2
  if group_size % 2 == 0 and step % group_size == group_size // 2:
    return 1
  return 0


def _rhythm_morph_shuffle(items, seed):
  """A deterministic Fisher-Yates shuffle driven by a pure 32-bit integer hash (no `random`: the same order in CPython and in Pyodide)."""
  items = list(items)
  state = (seed * 2654435761 + 12345) & 0xFFFFFFFF
  for i in range(len(items) - 1, 0, -1):
    state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
    j = (state >> 8) % (i + 1)
    items[i], items[j] = items[j], items[i]
  return items


def _rhythm_morph_prepare(a, b, order, seed):
  """Validate the two bars and work out the ordered single-hit edits. Returns (a, b, channel names, a's rows, b's rows, edits) where a row is
  a list of _RHYTHM_REST / None (plain hit) / int velocity and an edit is {kind, channel, step}."""
  if order not in _RHYTHM_MORPH_ORDERS:
    raise ValueError(f"morph_rhythm: order must be one of {list(_RHYTHM_MORPH_ORDERS)}, got {order!r}")
  _rhythm_morph_int(seed, "seed", 0)
  _rhythm_mix_fields(a, "a", "morph_rhythm")
  _rhythm_mix_fields(b, "b", "morph_rhythm")
  for key_name in ("time_signature", "steps", "group_size"):
    if a[key_name] != b[key_name]:
      raise ValueError(
        f"morph_rhythm: a and b must agree on {key_name}, but a has {a[key_name]!r} and b has {b[key_name]!r}"
      )
  group_size = a["group_size"]
  if isinstance(group_size, bool) or not isinstance(group_size, int) or group_size <= 0:
    raise ValueError(f"morph_rhythm: group_size must be a positive int, got {group_size!r}")
  channels_a = _rhythm_mix_channels(a, "a", "morph_rhythm")
  channels_b = _rhythm_mix_channels(b, "b", "morph_rhythm")
  steps = a["steps"]
  names = list(channels_a) + [name for name in channels_b if name not in channels_a]
  rest_row = [_RHYTHM_REST] * steps
  rows_a = {name: channels_a.get(name, rest_row) for name in names}
  rows_b = {name: channels_b.get(name, rest_row) for name in names}
  removes, adds = [], []
  for channel_index, name in enumerate(names):
    for i in range(steps):
      hit_a = rows_a[name][i] is not _RHYTHM_REST
      hit_b = rows_b[name][i] is not _RHYTHM_REST
      if hit_a and not hit_b:
        removes.append((_rhythm_morph_strength(i, group_size), channel_index, i, "remove"))
      elif hit_b and not hit_a:
        adds.append((_rhythm_morph_strength(i, group_size), channel_index, i, "add"))
  if order == "musical":
    removes.sort()
    adds.sort()
    # interleave in proportion: after t edits, round-half-up(t * removes / d) of them are removals (so the hit count moves about linearly)
    d = len(removes) + len(adds)
    ordered, taken_r, taken_a = [], 0, 0
    for t in range(1, d + 1):
      want_r = (2 * t * len(removes) + d) // (2 * d)
      if want_r > taken_r:
        ordered.append(removes[taken_r])
        taken_r += 1
      else:
        ordered.append(adds[taken_a])
        taken_a += 1
  else:
    ordered = sorted(removes + adds, key=lambda e: (e[1], e[2]))
    if order == "seeded":
      ordered = _rhythm_morph_shuffle(ordered, seed)
  edits = [{"kind": kind, "channel": names[channel_index], "step": step} for _, channel_index, step, kind in ordered]
  return a, b, names, rows_a, rows_b, edits


def _rhythm_morph_state(names, rows_a, rows_b, edits, k):
  """The channels of state k: bar a with the first k edits applied (an added hit takes b's velocity, a plain true staying plain)."""
  state = {name: [False if v is _RHYTHM_REST else (True if v is None else v) for v in rows_a[name]] for name in names}
  for edit in edits[:k]:
    if edit["kind"] == "remove":
      state[edit["channel"]][edit["step"]] = False
    else:
      v = rows_b[edit["channel"]][edit["step"]]
      state[edit["channel"]][edit["step"]] = True if v is None else v
  return state


def morph_rhythm_info(a, b, order="musical", seed=0):
  """The single-hit edits that turn bar `a` into bar `b` in the order `morph_rhythm` applies them (score-first M7c). Returns
  {"d": number of edits, "edits": [{"kind": "add" | "remove", "channel": name, "step": index}, ...]}. Pure; `a` and `b` are never mutated.
  Same checks as morph_rhythm (errors name morph_rhythm)."""
  _, _, _, _, _, edits = _rhythm_morph_prepare(a, b, order, seed)
  return {"d": len(edits), "edits": edits}


def morph_rhythm(a, b, bars=2, order="musical", seed=0, position=None):
  """`bars` bars along an ordered path of single-hit edits from bar `a` to bar `b` (score-first M7c; design 4.7c). Pure and deterministic — `a` and
  `b` are never mutated, the bars share no list with them or each other, and no `random` is used.

  `a` and `b` are rhythm-data dicts that agree on time_signature, steps and group_size (any step count; the first disagreement, in that order, raises
  ValueError naming morph_rhythm). A CELL is (channel, step). A cell with a hit in a only is a REMOVE edit, a hit in b only is an ADD edit; a cell with
  a hit in both is no edit and keeps a's velocity. `d` is the number of edits. Channels are the union in first-seen order (a's, then b's new ones).

  `order` is the order of the d edits (always deterministic, P6): "musical" (default) sorts removals and additions each by metric weakness on the bar's
  group_size grid (step 0 strongest, then the other group starts, then a group's midpoint, then the rest; ties by channel order, then step), so strong
  beats change last, and interleaves them in proportion (after t edits, round-half-up(t * removals / d) are removals; at a tie a removal goes first);
  "seeded" is a deterministic shuffle of the by_channel order driven by `seed` (a non-negative int) through a pure integer hash; "by_channel" is channel
  order, then step.

  State k is bar `a` with the first k edits applied (an added hit takes b's velocity, a plain true staying plain; state 0 is a's hits, state d b's).
  With bars >= 2 (an int), the result is a LIST of `bars` bars and bar i is state round-half-up(i * d / (bars - 1)): bars = d + 1 is atomic (each bar
  one hit from the last); fewer bars skip states, more repeat them. With bars = 1, `position` (an int 0..d) is required and the result is that ONE bar
  (a dict). A position with bars >= 2 is refused. tempo_bpm and swing_pct slide linearly from a's to b's along the bars (i / (bars - 1); position / d
  for one bar; d = 0 keeps a's), rounded half up (a tempo never below 1; a missing swing_pct counts as 0). The other top-level fields are a's."""
  _rhythm_morph_int(bars, "bars", 1)
  _, _, names, rows_a, rows_b, edits = _rhythm_morph_prepare(a, b, order, seed)
  d = len(edits)
  if bars == 1:
    if position is None:
      raise ValueError(f"morph_rhythm: bars = 1 needs a position (an int from 0 to {d})")
    if isinstance(position, bool) or not isinstance(position, int) or not 0 <= position <= d:
      raise ValueError(f"morph_rhythm: position must be an int from 0 to {d}, got {position!r}")
    plan = [(position, position, d)]
  else:
    if position is not None:
      raise ValueError("morph_rhythm: position is only for bars = 1")
    plan = [((2 * i * d + (bars - 1)) // (2 * (bars - 1)), i, bars - 1) for i in range(bars)]
  out = []
  for k, num, den in plan:
    slide = lambda x, y: (x * (den - num) + y * num) / den if den else x
    bar = {key: copy.deepcopy(val) for key, val in a.items() if key != "channels"}
    bar["tempo_bpm"] = max(1, int(math.floor(slide(a["tempo_bpm"], b["tempo_bpm"]) + 0.5)))
    bar["swing_pct"] = int(math.floor(slide(a.get("swing_pct", 0), b.get("swing_pct", 0)) + 0.5))
    bar["channels"] = _rhythm_morph_state(names, rows_a, rows_b, edits, k)
    out.append(bar)
  return out[0] if bars == 1 else out


_THIN_OUT_KEEPS = ("downbeat", "seeded")


def _rhythm_region(bars, first, last, row, fn_name):
  """Validate the arguments every region transform shares (a non-empty list of rhythm-data bars, a 1-based inclusive range, an optional row) and return
  [(bar number, channel names to change, parsed channels)] for the bars in the range."""
  if not isinstance(bars, list) or not bars:
    raise ValueError(f"{fn_name}: bars must be a non-empty list of rhythm-data bars, got {bars!r}")
  count = len(bars)
  for index, bar in enumerate(bars):
    _rhythm_mix_fields(bar, f"bars[{index}]", fn_name)
  whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
  if not (whole(first) and whole(last) and 1 <= first <= last <= count):
    raise ValueError(f"{fn_name}: first and last must be whole bar numbers with 1 <= first <= last <= {count} (the list has {count} bars), got first={first!r}, last={last!r}")
  if row is not None and (not isinstance(row, str) or row == ""):
    raise ValueError(f"{fn_name}: row must be a channel name (a string) or None, got {row!r}")
  region = []
  for number in range(first, last + 1):
    bar = bars[number - 1]
    group_size = bar["group_size"]
    if isinstance(group_size, bool) or not isinstance(group_size, int) or group_size <= 0:
      raise ValueError(f"{fn_name}: bar {number} group_size must be a positive int, got {group_size!r}")
    parsed = _rhythm_mix_channels(bar, f"bar {number}", fn_name)
    if row is not None and row not in parsed:
      raise ValueError(f"{fn_name}: row {row!r} is not a channel of bar {number} (it has {list(parsed)})")
    region.append((number, [row] if row is not None else list(parsed), parsed))
  return region


def thin_out_bars(bars, first, last, row=None, keep="downbeat", amount=0.5, seed=0):
  """Make bars `first` to `last` (1-based, inclusive) of a list of rhythm-data bars sparser. In each bar of the range, for the channel `row` (or every channel when row is None),
  amount of the hits are removed (amount 0.5 removes half of them, rounded half up; 1 removes all, 0 none). keep="downbeat" keeps the hits on the strongest beats: step 0 first, then
  the other group starts, then the middle of a group, then the rest, and among equal ones the earlier step. keep="seeded" removes a deterministic shuffle of the hits, driven by
  `seed`. A hit that stays keeps its velocity and no hit is ever added. Returns a new list of bars; the bars outside the range come back unchanged, and the input is never
  modified. Refuses a range outside the list, a row a bar in the range does not have, an amount outside 0 to 1, or an unknown keep."""
  if keep not in _THIN_OUT_KEEPS:
    raise ValueError(f"thin_out_bars: keep must be one of {list(_THIN_OUT_KEEPS)}, got {keep!r}")
  if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 <= amount <= 1:
    raise ValueError(f"thin_out_bars: amount must be a number from 0 to 1, got {amount!r}")
  if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
    raise ValueError(f"thin_out_bars: seed must be an int of at least 0, got {seed!r}")
  region = _rhythm_region(bars, first, last, row, "thin_out_bars")
  out = copy.deepcopy(bars)
  millionths = int(round(amount * 1000000))
  for number, names, parsed in region:
    group_size = bars[number - 1]["group_size"]
    for channel_index, name in enumerate(names):
      hits = [step for step, v in enumerate(parsed[name]) if v is not _RHYTHM_REST]
      remove_count = (millionths * len(hits) + 500000) // 1000000
      if remove_count == 0:
        continue
      if keep == "downbeat":
        ranked = sorted(hits, key=lambda step: (-_rhythm_morph_strength(step, group_size), step))
        removed = ranked[len(ranked) - remove_count:]
      else:
        removed = _rhythm_morph_shuffle(hits, seed + 1000003 * number + 7919 * channel_index)[:remove_count]
      for step in removed:
        out[number - 1]["channels"][name][step] = False
  return out


def double_up_bars(bars, first, last, row=None, grid=16):
  """Make bars `first` to `last` (1-based, inclusive) of a list of rhythm-data bars busier. In each bar of the range, for the channel `row` (or every channel when row is None),
  every hit gets a second hit on the next step, with the same velocity, when that step is a rest and the bar has one. The new hits are not doubled again, and no hit is ever
  removed. `grid` is the number of steps the bars in the range must have (16 for the usual sixteenth-note bar). Returns a new list of bars; the bars outside the range come
  back unchanged, and the input is never modified. Refuses a range outside the list, a row a bar in the range does not have, or a bar whose step count is not `grid`."""
  if isinstance(grid, bool) or not isinstance(grid, int) or grid <= 0:
    raise ValueError(f"double_up_bars: grid must be a positive int, got {grid!r}")
  region = _rhythm_region(bars, first, last, row, "double_up_bars")
  for number, _names, _parsed in region:
    if bars[number - 1]["steps"] != grid:
      raise ValueError(f"double_up_bars: bar {number} has {bars[number - 1]['steps']} steps, but grid is {grid}")
  out = copy.deepcopy(bars)
  for number, names, parsed in region:
    for name in names:
      original = bars[number - 1]["channels"][name]
      for step, v in enumerate(parsed[name]):
        if v is not _RHYTHM_REST and step + 1 < len(original) and parsed[name][step + 1] is _RHYTHM_REST:
          out[number - 1]["channels"][name][step + 1] = original[step]
  return out


def rhythm_bars_to_stream(bars):
  """Turn a LIST of rhythm-data dicts (one per bar, e.g. extend_rhythm's result) into one Score: each bar goes
  through rhythm_data_to_stream and the bars are joined end to end with sequence_list — no second hit-placement or
  sequencing mechanism. A list of one bar is fine. The time signature stands once on each staff, in its first bar.

  Every bar must agree with bar 0 on time_signature, steps and group_size, else ValueError naming the first
  mismatch. tempo_bpm MAY differ from bar to bar (a ritardando, e.g. extend_rhythm's tempo_change_pct): each
  bar keeps its own MetronomeMark through the join, so the Score, its MusicXML and its MIDI carry a mark at bar 1
  and at every bar where the tempo changes; every bar's tempo_bpm must be a positive number. A channel that some bars lack is padded with an all-rest channel in the bars that lack
  it (the union of channels, in first-seen order) so the staves line up when sequenced by position. Every bar is
  validated exactly as rhythm_data_to_stream validates it; a failure names the bar index. The input is not
  mutated. Accent marks and velocities survive (they are made per bar by rhythm_data_to_stream)."""
  _require_music21()
  if not isinstance(bars, (list, tuple)) or not bars:
    raise ValueError(
      f"rhythm_bars_to_stream: bars must be a non-empty list of rhythm-data dicts, got {bars!r}"
    )
  for i, bar in enumerate(bars):
    if not isinstance(bar, dict):
      raise ValueError(f"rhythm_bars_to_stream: bar {i} must be a rhythm-data dict, got {type(bar).__name__}")
  first = bars[0]
  for i, bar in enumerate(bars[1:], start=1):
    for key_name in ("time_signature", "steps", "group_size"):
      if bar.get(key_name) != first.get(key_name):
        raise ValueError(
          f"rhythm_bars_to_stream: bar {i} disagrees with bar 0 on {key_name} "
          f"(bar 0={first.get(key_name)!r}, bar {i}={bar.get(key_name)!r})"
        )
  for i, bar in enumerate(bars):
    t = bar.get("tempo_bpm")
    if "tempo_bpm" in bar and (isinstance(t, bool) or not isinstance(t, (int, float)) or not t > 0):   # a MISSING tempo keeps rhythm_data_to_stream's own message
      raise ValueError(f"rhythm_bars_to_stream: bar {i}: tempo_bpm must be a positive number, got {t!r}")
  melody = ["notes" in bar for bar in bars]
  if any(melody):                                   # 2026-11-24-1031: a phrase is all melody bars or all rhythm bars; the melody bars are ONE Part
    for i, is_melody in enumerate(melody):
      if is_melody != melody[0]:
        raise ValueError(f"rhythm_bars_to_stream: a phrase is all rhythm bars or all melody bars: bar {i} is a {'melody' if is_melody else 'rhythm'} bar and bar 0 is a {'melody' if melody[0] else 'rhythm'} bar")
    return _melody_bars_to_stream(bars)
  order = []
  for bar in bars:
    if isinstance(bar.get("channels"), dict):
      order.extend(name for name in bar["channels"] if name not in order)
  streams = []
  for i, bar in enumerate(bars):
    padded = bar
    if isinstance(bar.get("channels"), dict) and isinstance(bar.get("steps"), int) and not isinstance(bar["steps"], bool):
      padded = dict(bar)
      padded["channels"] = {name: bar["channels"].get(name, [False] * bar["steps"]) for name in order}
    try:
      streams.append(rhythm_data_to_stream(padded))
    except ValueError as e:
      raise ValueError(f"rhythm_bars_to_stream: bar {i}: {e}") from None
  return sequence_list(sections=streams)


def _combine_tracks_prepare(tracks, fn):
  """Validate the tracks of combine_tracks / combine_tracks_lineage; returns (checked, plays, order, length). `checked` is one dict per track in the order given:
  kit, channels (a set), bars, phrase (a name or None), mute, solo, volume. `plays` is the list of those that sound, `order` the canonical channel order of the channels they use."""
  if not isinstance(tracks, (list, tuple)) or not tracks:
    raise ValueError(f"{fn}: tracks must be a non-empty list of {{kit, channels, bars}} dicts, got {tracks!r}")
  claims = {}
  checked = []
  for index, track in enumerate(tracks):
    if not isinstance(track, dict):
      raise ValueError(f"{fn}: tracks[{index}] must be a {{kit, channels, bars}} dict, got {type(track).__name__}")
    kit, channels, bars = track.get("kit"), track.get("channels"), track.get("bars")
    if not isinstance(kit, str) or kit == "":
      raise ValueError(f"{fn}: tracks[{index}] needs a kit name (a non-empty string), got {kit!r}")
    if not isinstance(channels, (list, tuple)) or not channels or not all(isinstance(c, str) for c in channels):
      raise ValueError(f"{fn}: kit {kit!r} needs a non-empty list of channel names, got {channels!r}")
    unknown = sorted(c for c in channels if c not in _RHYTHM_CHANNEL_INSTRUMENTS)
    if unknown:
      raise ValueError(f"{fn}: kit {kit!r} has unknown channel(s) {unknown}; supported: {sorted(_RHYTHM_CHANNEL_INSTRUMENTS)}")
    for channel in channels:
      if channel in claims:
        raise ValueError(f"{fn}: channel {channel!r} is claimed by kit {claims[channel]!r} and by kit {kit!r}; give each channel to one kit")
      claims[channel] = kit
    if not isinstance(bars, (list, tuple)) or not bars:
      raise ValueError(f"{fn}: kit {kit!r} needs a non-empty list of bars, got {bars!r}")
    phrase = track.get("phrase")
    if "phrase" in track and (not isinstance(phrase, str) or phrase == ""):
      raise ValueError(f"{fn}: kit {kit!r} phrase must be a non-empty name, got {phrase!r}")
    for flag in ("mute", "solo"):
      if flag in track and not isinstance(track[flag], bool):
        raise ValueError(f"{fn}: kit {kit!r} {flag} must be true or false, got {track[flag]!r}")
    volume = track.get("volume", 100)
    if isinstance(volume, bool) or not isinstance(volume, int) or not 0 <= volume <= 100:
      raise ValueError(f"{fn}: kit {kit!r} volume must be a whole number from 0 to 100, got {volume!r}")
    if any(isinstance(bar, dict) and "notes" in bar for bar in bars):       # 2026-11-24-1031: a kit plays beats; a melody needs a track of its own kind (an instrument), which does not exist yet
      raise ValueError(f"{fn}: kit {kit!r} was given a melody phrase: a kit plays beats, not notes (a melody track, an instrument instead of a kit, is not possible yet)")
    for number, bar in enumerate(bars, start=1):
      _rhythm_mix_fields(bar, f"kit {kit!r} bar {number}", fn)
      _rhythm_mix_channels(bar, f"kit {kit!r} bar {number}", fn)
    checked.append({"kit": kit, "channels": set(channels), "kit_channels": list(channels), "bars": bars, "phrase": phrase, "mute": track.get("mute", False), "solo": track.get("solo", False), "volume": volume})
  first = checked[0]
  for t in checked:
    for number, bar in enumerate(t["bars"], start=1):
      for key_name in ("time_signature", "steps", "group_size"):
        if bar[key_name] != first["bars"][0][key_name]:
          raise ValueError(f"{fn}: kit {t['kit']!r} bar {number} has {key_name} {bar[key_name]!r} but kit {first['kit']!r} bar 1 has {first['bars'][0][key_name]!r}; all bars must share the same meter and steps")
  reference = {}
  for t in checked:
    for number, bar in enumerate(t["bars"], start=1):
      value = bar.get("swing_pct", 0)
      if number in reference and reference[number][1] != value:
        raise ValueError(f"{fn}: kit {t['kit']!r} bar {number} has swing_pct {value!r} but kit {reference[number][0]!r} bar {number} has swing_pct {reference[number][1]!r}; tracks played together must share the same swing")
      reference.setdefault(number, (t["kit"], value))
  any_solo = any(t["solo"] for t in checked)
  def sounds(t):
    if t["volume"] == 0:
      return False
    if t["solo"]:
      return True
    return not any_solo and not t["mute"]
  plays = [t for t in checked if sounds(t)]
  if not plays:
    raise ValueError(f"{fn}: every track is muted, so nothing plays; unmute a kit")
  used = set()
  for t in plays:
    for bar in t["bars"]:
      used.update(c for c in bar["channels"] if c in t["channels"])
  if not used:
    # nothing of any sounding track's bars is on its kit: every result bar would have no channels and rhythm_bars_to_stream would refuse them in words about its own insides. A track that is silent while another plays is not an error.
    said = []
    for t in plays:
      wanted = [c for c in _RHYTHM_CHANNEL_INSTRUMENTS if any(c in bar["channels"] for bar in t["bars"])]
      whose = f"phrase '{t['phrase']}' uses" if t["phrase"] else "its bars use"
      said.append(f"kit '{t['kit']}' has none of the channels {whose} ({', '.join(wanted)}); the kit has {', '.join(t['kit_channels'])}.")
    raise ValueError(f"{fn}: " + " ".join(said))
  order = [c for c in _RHYTHM_CHANNEL_INSTRUMENTS if c in used]
  return checked, plays, order, max(len(t["bars"]) for t in checked)


def _scale_velocity(step, volume, fn, channel, index):
  """One step of a row at `volume` percent: a rest stays a rest, a hit's velocity (90 for a plain hit) is scaled, rounded half up, and kept within 1 to 127."""
  velocity = _rhythm_step_velocity(step, fn, channel, index)
  if velocity is _RHYTHM_REST:
    return step
  base = _RHYTHM_DEFAULT_VELOCITY if velocity is None else velocity
  return max(1, min(127, (2 * base * volume + 100) // 200))


def combine_tracks(tracks):
  """Play several phrases together, each on its own kit: merge their bars, channel by channel, into ONE list of rhythm-data bars.

  `tracks` is a non-empty list of dicts, one per track: {"kit": a name, "channels": the channel names the kit has, "bars": a phrase's list of rhythm-data bars}.
  A track may also say {"mute": true}, {"solo": true} or {"volume": 0 to 100} (a whole number, 100 when absent). A muted kit plays nothing; when any kit is solo only the
  solo kits play (a kit that is both muted and solo plays); volume scales the velocity of every hit, rounded half up and kept between 1 and 127 (a plain hit counts as 90),
  and volume 0 is a muted kit. Muting does not shorten the result or change its tempo. If nothing would play, that is refused in a sentence.
  A track plays only the channels its kit has (a channel of the phrase that the kit lacks is left out). Two kits may not have the same channel: that is
  refused, naming the channel and both kits, even when neither phrase hits it. The tracks may differ in length: the result is as long as the longest, and a
  shorter track rests (explicit rests) after its last bar. Every bar must have the same time_signature, steps and group_size, and the bars at the same
  position in different tracks must have the same swing_pct; anything else is refused in a sentence naming the field, the bar and the kits.
  The tempo is the FIRST track's, bar by bar: every other track's bar plays at the tempo the first track's bar at the same position has; a bar beyond the end of the
  first track keeps the tempo of the first track that has a bar there.

  Every bar of the result has the same channels, in the engine's channel order (kick, snare, hihat, bell, claves, conga_high, conga_low), whatever order the
  tracks came in. Unless volume is changed, no hit is added or lost and velocities are kept. The inputs are never changed and the result shares no list with them.
  Feed the result to rhythm_bars_to_stream to draw or play it."""
  fn = "combine_tracks"
  checked, plays, order, length = _combine_tracks_prepare(tracks, fn)
  steps = checked[0]["bars"][0]["steps"]
  owner = {channel: t for t in plays for channel in t["channels"]}
  out = []
  for position in range(length):
    base = next(t["bars"][position] for t in checked if position < len(t["bars"]))
    bar = {key_name: copy.deepcopy(value) for key_name, value in base.items() if key_name != "channels"}
    bar["channels"] = {}
    for channel in order:
      t = owner[channel]
      row = t["bars"][position]["channels"].get(channel) if position < len(t["bars"]) else None
      if row is None:
        bar["channels"][channel] = [False] * steps
      elif t["volume"] == 100:
        bar["channels"][channel] = list(row)
      else:
        bar["channels"][channel] = [_scale_velocity(v, t["volume"], fn, channel, i) for i, v in enumerate(row)]
    out.append(bar)
  return out


def combine_tracks_lineage(tracks):
  """Where each channel group of combine_tracks came from: one dict per bar of the result, {"bar": its number, "tempo_bpm": the tempo it plays at,
  "channels": {channel: {"kit": the kit, "phrase": the phrase name given on the track or None, "bar": the number of the phrase's bar it plays, or None where that
  phrase has ended and the kit rests}}, "retimed_from": {kit: the tempo its own bar had}} (only for kits whose bar was changed to the first track's tempo).
  The tracks are checked exactly as combine_tracks checks them; the bars of combine_tracks itself are not affected by a track's phrase name."""
  fn = "combine_tracks_lineage"
  checked, plays, order, length = _combine_tracks_prepare(tracks, fn)
  owner = {channel: t for t in plays for channel in t["channels"]}
  out = []
  for position in range(length):
    base = next(t["bars"][position] for t in checked if position < len(t["bars"]))
    tempo = base["tempo_bpm"]
    retimed = {t["kit"]: t["bars"][position]["tempo_bpm"] for t in checked if position < len(t["bars"]) and t["bars"][position]["tempo_bpm"] != tempo}
    channels = {channel: {"kit": owner[channel]["kit"], "phrase": owner[channel]["phrase"], "bar": position + 1 if position < len(owner[channel]["bars"]) else None} for channel in order}
    out.append({"bar": position + 1, "tempo_bpm": tempo, "channels": channels, "retimed_from": retimed})
  return out


def _compose_sections_prepare(sections, fn):
  """Validate the sections of compose_sections / compose_sections_lineage; returns one (number, source, bars, length) per section, in the order given (number from 1, length the
  number of bars the section fills: its own `length`, or all its bars when none is given)."""
  if not isinstance(sections, (list, tuple)) or not sections:
    raise ValueError(f"{fn}: sections must be a non-empty list of {{bars, length}} dicts, got {sections!r}")
  plan = []
  reference = None
  for number, section in enumerate(sections, start=1):
    if not isinstance(section, dict):
      raise ValueError(f"{fn}: section {number} must be a {{bars, length}} dict, got {type(section).__name__}")
    bars = section.get("bars")
    if not isinstance(bars, (list, tuple)) or not bars:
      raise ValueError(f"{fn}: section {number} needs a non-empty list of bars, got {bars!r}")
    length = section.get("length")
    if length is not None and (isinstance(length, bool) or not isinstance(length, int) or length < 1):
      raise ValueError(f"{fn}: section {number} length must be a whole number of bars, 1 or more, or absent for all its bars, got {length!r}")
    source = section.get("source")
    if "source" in section and (not isinstance(source, str) or source == ""):
      raise ValueError(f"{fn}: section {number} source must be a non-empty note name, got {source!r}")
    for position, bar in enumerate(bars, start=1):
      where = f"section {number} bar {position}"
      if isinstance(bar, dict) and "notes" in bar:       # 2026-11-24-1031: a section of MELODY bars is played too (a composition plays beats or notes, never both)
        for key_name in ("time_signature", "steps", "group_size", "tempo_bpm", "instrument"):
          if key_name not in bar:
            raise ValueError(f"{fn}: {where} is missing required field {key_name!r}")
      else:
        _rhythm_mix_fields(bar, where, fn)
        _rhythm_mix_channels(bar, where, fn)
      if reference is None:
        reference = bar
        continue
      if ("notes" in bar) != ("notes" in reference):
        raise ValueError(f"{fn}: a composition plays beats or notes, not both: {where} is a {'melody' if 'notes' in bar else 'rhythm'} bar and section 1 bar 1 is a {'melody' if 'notes' in reference else 'rhythm'} bar")
      for key_name in ("time_signature", "steps", "group_size"):
        if bar[key_name] != reference[key_name]:
          other = "section 1 bar 1" if number == 1 else "section 1"
          raise ValueError(f"{fn}: section {number} bar {position} has {key_name} {bar[key_name]!r} but {other} has {reference[key_name]!r}; all sections must share the same meter and steps")
    plan.append((number, source, bars, len(bars) if length is None else length))
  return plan


def compose_sections(sections):
  """Play sections one after another: the bars of a COMPOSITION (a piece made of sections), as ONE list of rhythm-data bars.

  `sections` is a non-empty list of dicts, one per section: {"bars": a non-empty list of rhythm-data bars (what a phrase or an arrangement made), "length": N bars or None/absent,
  "source": the name of the note the bars came from (optional, only for compose_sections_lineage)}. A section with `length` more than its bars is REPEATED (its bars again from the
  first) until it has `length` bars; one with `length` less is CUT to it; no `length` is all its bars, once. A section is never padded with rests and never stretched. The sections
  are then joined in order. Every bar keeps its OWN tempo: nothing is re-timed across sections (an arrangement re-times; a piece does not). Sections that disagree on time_signature,
  steps or group_size are refused in one sentence naming both sections, the field and both values.

  Pure: the inputs are never changed and the result shares no list with them; no randomness; no hit is added or lost and velocities are kept. Feed the result to rhythm_bars_to_stream
  to draw or play it."""
  out = []
  for _number, _source, bars, length in _compose_sections_prepare(sections, "compose_sections"):
    out.extend(copy.deepcopy(bars[index % len(bars)]) for index in range(length))
  return out


def compose_sections_lineage(sections):
  """Where each bar of compose_sections came from: one dict per bar of the result, {"section": its number from 1, "source": the section's note name or None, "bar": the number (from 1)
  of the section's own bar it plays, "tempo_bpm": the tempo it plays at}. The sections are checked exactly as compose_sections checks them."""
  out = []
  for number, source, bars, length in _compose_sections_prepare(sections, "compose_sections_lineage"):
    out.extend({"section": number, "source": source, "bar": index % len(bars) + 1, "tempo_bpm": bars[index % len(bars)]["tempo_bpm"]} for index in range(length))
  return out


def drums_shuffle():
  """A 12-bar shuffle drum pattern in 12/8 — kick on beats 1+3, snare
  on 2+4, hi-hat on every dotted-quarter beat. The rhythmic backbone
  of a slow blues. Returns a Score with three parts (kick, snare,
  hihat). 12 bars in 12/8."""
  _require_music21()
  ts = meter.TimeSignature("12/8")
  bar_ql = ts.barDuration.quarterLength
  KICK_BEATS  = [0, 6]
  SNARE_BEATS = [3, 9]
  HIHAT_BEATS = [0, 3, 6, 9]

  def make_drum_part(inst, hit_positions):
    part = stream.Part()
    part.append(inst)
    for bar_idx in range(12):
      m = stream.Measure(number=bar_idx + 1)
      if bar_idx == 0:
        m.append(ts)
      cursor = 0.0
      for pos in sorted(hit_positions):
        gap = pos * 0.5 - cursor
        if gap > 0:
          m.append(note.Rest(quarterLength=gap))
          cursor += gap
        hit = note.Note("C4")
        hit.duration = duration.Duration(0.5)
        m.append(hit)
        cursor += 0.5
      remaining = bar_ql - cursor
      if remaining > 0:
        m.append(note.Rest(quarterLength=remaining))
      part.append(m)
    return part

  k_part = make_drum_part(instrument.BassDrum(),    KICK_BEATS)
  s_part = make_drum_part(instrument.SnareDrum(),   SNARE_BEATS)
  h_part = make_drum_part(instrument.HiHatCymbal(), HIHAT_BEATS)
  return voices(k_part, s_part, h_part)


def guitar_solo_chorus():
  """A 12-bar instrumental solo chorus over the song's harmonic frame
  on electric guitar. Twelve bars in 12/8, sitting in the key from
  `form()`. Minor pentatonic with blue notes; chord-tone-aware bar
  pattern picker that breathes with the underlying progression
  (I/IV/V turnaround). Improvisational within each bar."""
  _require_music21()
  import copy as _copy
  src = form()

  found_key = next((el for el in src.flatten() if isinstance(el, key.Key)), None)
  found_ts = next((el for el in src.flatten() if isinstance(el, meter.TimeSignature)), None)
  found_mm = next((el for el in src.flatten() if isinstance(el, tempo.MetronomeMark)), None)

  tonic_name = found_key.tonic.name if found_key else "E"
  key_mode = found_key.mode if found_key else "minor"
  ts_str = found_ts.ratioString if found_ts else "12/8"
  bpm = found_mm.number if found_mm else 70

  ts = meter.TimeSignature(ts_str)
  bar_ql = ts.barDuration.quarterLength

  if found_ts and found_ts.beatDuration.quarterLength == 1.5:
    mm_referent = duration.Duration(type="quarter", dots=1)
  else:
    mm_referent = duration.Duration("quarter")

  ks = key.Key(tonic_name, key_mode)
  scale_low = minor_pentatonic(ks, octave_range=(4, 5), include_blue=True)
  scale_mid = minor_pentatonic(ks, octave_range=(4, 6), include_blue=True)
  scale_high = minor_pentatonic(ks, octave_range=(5, 6), include_blue=True)

  def chord_tones_for(root_name, quality, octave=4):
    if quality == "minor":
      intervals = [0, 3, 7]
    else:
      intervals = [0, 4, 7]
    root_p = pitch.Pitch(root_name + str(octave))
    return [pitch.Pitch(midi=root_p.midi + i) for i in intervals]

  tonic_root = ks.tonic.name
  iv_root = ks.pitchFromDegree(4).name
  v_root = ks.pitchFromDegree(5).name
  tonic_ct = chord_tones_for(tonic_root, "minor", 4)

  def pick_from(pitches):
    return _random.choice(pitches)

  def make_note(p, ql):
    n = note.Note()
    n.pitch = _copy.deepcopy(p) if hasattr(p, "name") else pitch.Pitch(p)
    n.quarterLength = ql
    return n

  def make_expressive_bar(bar_num, chord_tones, scale, number, density="high"):
    m = stream.Measure(number=number)
    if bar_num == 1:
      m.append(key.Key(tonic_name, key_mode))
      m.append(meter.TimeSignature(ts_str))
      m.append(tempo.MetronomeMark(number=bpm, referent=_copy.deepcopy(mm_referent)))
    dotted_q = 1.5
    if density == "high":
      pattern = [0.5] * 12
    elif density == "medium":
      pattern = [dotted_q, dotted_q, dotted_q, dotted_q]
    else:
      pattern = [2.0, dotted_q, dotted_q, 1.0]
    total = sum(pattern)
    if abs(total - bar_ql) > 0.001:
      pattern = [dotted_q, dotted_q, dotted_q, dotted_q]
    for i, ql in enumerate(pattern):
      if i == 0:
        p = pick_from(chord_tones)
      elif i == len(pattern) - 1:
        p = pick_from(chord_tones)
      else:
        r = _random.random()
        if r < 0.65:
          p = pick_from(scale)
        elif r < 0.85:
          p = pick_from(chord_tones)
        else:
          chromatic_candidates = []
          for ct in chord_tones:
            chromatic_candidates.append(pitch.Pitch(midi=ct.midi + 1))
            chromatic_candidates.append(pitch.Pitch(midi=ct.midi - 1))
          p = pick_from(chromatic_candidates) if chromatic_candidates else pick_from(scale)
      m.append(make_note(p, ql))
    return m

  measures = []
  bars_1_4_patterns = ["medium", "high", "high", "medium"]
  for b in range(4):
    sc = scale_mid if b < 2 else scale_high
    measures.append(make_expressive_bar(b + 1, tonic_ct, sc, b + 1, density=bars_1_4_patterns[b]))

  iv_ct_higher = chord_tones_for(iv_root, "minor", 5)
  iv_scale = minor_pentatonic(ks, octave_range=(5, 6), include_blue=True)
  for b in range(2):
    density = "high" if b == 0 else "medium"
    measures.append(make_expressive_bar(5 + b, iv_ct_higher, iv_scale, 5 + b, density=density))

  for b in range(2):
    density = "medium" if b == 0 else "high"
    measures.append(make_expressive_bar(7 + b, tonic_ct, scale_high, 7 + b, density=density))

  v_ct_mid = chord_tones_for(v_root, "minor", 4)
  measures.append(make_expressive_bar(9, v_ct_mid, scale_high, 9, density="high"))
  iv_ct_mid = chord_tones_for(iv_root, "minor", 4)
  measures.append(make_expressive_bar(10, iv_ct_mid, scale_mid, 10, density="high"))
  measures.append(make_expressive_bar(11, tonic_ct, scale_mid, 11, density="medium"))
  measures.append(make_expressive_bar(12, v_ct_mid, scale_low, 12, density="medium"))

  part = stream.Part()
  part.append(instrument.ElectricGuitar())
  for m in measures:
    part.append(m)
  score = stream.Score()
  score.append(part)
  return score


def vocal_phrase_a():
  """The first vocal phrase of a 12-bar blues lyric (the A line of
  AAB). Four bars in 12/8 in the key from `form()`. A weary
  descending line that leans on the flat-7 and settles on the tonic
  — the setup of the lyric, not the punchline. Sparse, with lots of
  rests, sighing through it."""
  _require_music21()
  src = form()
  found_key = next((el for el in src.flatten() if isinstance(el, key.Key)), None)
  found_ts = next((el for el in src.flatten() if isinstance(el, meter.TimeSignature)), None)
  found_mm = next((el for el in src.flatten() if isinstance(el, tempo.MetronomeMark)), None)
  tonic_name = found_key.tonic.name if found_key else "E"
  mode_str = found_key.mode if found_key else "minor"
  ts_str = found_ts.ratioString if found_ts else "12/8"
  bpm = found_mm.number if found_mm else 70

  k = found_key if found_key else key.Key(tonic_name, mode_str)
  tonic_p = pitch.Pitch(k.tonic.name + "4")
  fifth_p = pitch.Pitch(k.pitchFromDegree(5).name + "4")
  flat7_p = pitch.Pitch(k.pitchFromDegree(7).name + "4")
  third_p = pitch.Pitch(k.pitchFromDegree(3).name + "4")
  fourth_p = pitch.Pitch(k.pitchFromDegree(4).name + "4")
  flat7_name = flat7_p.nameWithOctave

  ks = key.Key(tonic_name, mode_str)
  ts1 = meter.TimeSignature(ts_str)
  mm = tempo.MetronomeMark(number=bpm, referent=duration.Duration(type="quarter", dots=1))

  m1 = bar(
    note.Rest(quarterLength=1.5),
    note.Note(fifth_p.nameWithOctave, quarterLength=1.5),
    note.Note(fourth_p.nameWithOctave, quarterLength=1.0),
    note.Note(third_p.nameWithOctave, quarterLength=0.5),
    note.Rest(quarterLength=1.5),
    time_signature=ts1, number=1,
  )
  m1.insert(0, mm)
  m1.insert(0, ks)

  m2 = bar(
    note.Rest(quarterLength=1.5),
    note.Note(third_p.nameWithOctave, quarterLength=1.0),
    note.Note(tonic_p.nameWithOctave, quarterLength=0.5),
    note.Note(pitch.Pitch(k.pitchFromDegree(3).name + "4").nameWithOctave, quarterLength=1.5),
    note.Rest(quarterLength=1.5),
    time_signature=ts1, number=2,
  )
  m3 = bar(
    note.Rest(quarterLength=1.5),
    note.Note(flat7_name, quarterLength=2.0),
    note.Note(fourth_p.nameWithOctave, quarterLength=1.0),
    note.Rest(quarterLength=1.5),
    time_signature=ts1, number=3,
  )
  m4 = bar(
    note.Rest(quarterLength=1.5),
    note.Note(third_p.nameWithOctave, quarterLength=1.0),
    note.Note(tonic_p.nameWithOctave, quarterLength=2.0),
    note.Rest(quarterLength=1.5),
    time_signature=ts1, number=4,
  )

  part = stream.Part()
  part.append(instrument.Vocalist())
  part.append(m1); part.append(m2); part.append(m3); part.append(m4)
  score = stream.Score()
  score.append(part)
  return score


def vocal_phrase_b():
  """The B line of the AAB blues lyric — the answer, the punchline,
  the resolution. Four bars in 12/8 in the key from `form()`. Starts
  higher than phrase A (around the octave above tonic), descends
  through pentatonic, touches the blue note, lands on tonic by the
  last bar. More notes, fewer rests than the A line."""
  _require_music21()
  import copy as _copy
  src = form()
  found_key = next((el for el in src.flatten() if isinstance(el, key.Key)), None)
  found_ts = next((el for el in src.flatten() if isinstance(el, meter.TimeSignature)), None)
  found_mm = next((el for el in src.flatten() if isinstance(el, tempo.MetronomeMark)), None)
  tonic_name = found_key.tonic.name if found_key else "E"
  mode_str = found_key.mode if found_key else "minor"
  ts_str = found_ts.ratioString if found_ts else "12/8"
  bpm = found_mm.number if found_mm else 70

  ts = meter.TimeSignature(ts_str)
  bar_ql = ts.barDuration.quarterLength
  ks = key.Key(tonic_name, mode_str)
  k_scale = minor_pentatonic(ks, octave_range=(4, 6), include_blue=True)
  tonic_midi_4 = pitch.Pitch(tonic_name + "4").midi
  tonic_midi_5 = pitch.Pitch(tonic_name + "5").midi

  def closest_scale_pitch(midi_target):
    return min(k_scale, key=lambda p: abs(p.midi - midi_target))

  entry = closest_scale_pitch(tonic_midi_5 + 3)
  b7 = closest_scale_pitch(tonic_midi_5 - 2)
  fifth = closest_scale_pitch(tonic_midi_5 - 5)
  b5_candidates = [p for p in k_scale if abs(p.midi - (tonic_midi_4 + 6)) <= 1]
  blue = b5_candidates[0] if b5_candidates else closest_scale_pitch(tonic_midi_4 + 6)
  fourth = closest_scale_pitch(tonic_midi_4 + 5)
  minor3 = closest_scale_pitch(tonic_midi_4 + 3)
  tonic4 = closest_scale_pitch(tonic_midi_4)

  def make_note(p, ql):
    n = note.Note()
    n.pitch = _copy.deepcopy(p)
    n.quarterLength = ql
    return n

  part = stream.Part()
  part.append(instrument.Vocalist())

  m1 = stream.Measure(number=1)
  m1.append(_copy.deepcopy(ks))
  m1.append(meter.TimeSignature(ts_str))
  m1.append(tempo.MetronomeMark(number=bpm, referent=duration.Duration(type="quarter", dots=1)))
  n1 = make_note(entry, 3.0)
  n2 = make_note(closest_scale_pitch(entry.midi - 2), 1.5)
  n3 = make_note(closest_scale_pitch(b7.midi), 1.5)
  m1.append(n1); m1.append(n2); m1.append(n3)
  rem1 = bar_ql - (n1.quarterLength + n2.quarterLength + n3.quarterLength)
  if rem1 > 0:
    m1.append(note.Rest(quarterLength=rem1))

  m2 = stream.Measure(number=2)
  m2.append(make_note(_copy.deepcopy(b7), 1.5))
  m2.append(make_note(fifth, 1.5))
  m2.append(make_note(closest_scale_pitch(fifth.midi - 1), 1.5))
  m2.append(make_note(fifth, 1.5))

  m3 = stream.Measure(number=3)
  m3.append(make_note(fourth, 1.5))
  m3.append(make_note(blue, 1.5))
  m3.append(make_note(minor3, 1.5))
  m3.append(make_note(tonic4, 1.5))

  m4 = stream.Measure(number=4)
  m4.append(make_note(tonic4, 3.0))
  m4.append(make_note(closest_scale_pitch(tonic_midi_4 - 1), 1.5))
  m4.append(make_note(tonic4, 1.5))

  part.append(m1); part.append(m2); part.append(m3); part.append(m4)
  score = stream.Score()
  score.append(part)
  return score


def phase_cell():
  """The Reich 'Clapping Music' 12-eighth rhythmic cell as a plain dict
  designed for consumption by `phase_shifter`. Carries: percussion
  instrument factory (closed hi-hat — the FACTORY ref, not an
  instance; the shifter calls it per voice), hit positions in eighth-
  units within the cell (Reich's `[0, 1, 2, 4, 5, 7, 9, 10]` — 8 hits
  across 12 positions), and the cell length in eighths (12)."""
  _require_music21()
  return {
    "instrument": closed_hihat,
    "hits_in_eighths": [0, 1, 2, 4, 5, 7, 9, 10],
    "length_eighths": 12,
  }


def phase_shifter(*, cell, num_voices=4, bars_per_section=4,
                  total_sections=8, shift_per_section_eighths=1,
                  ts_str="12/8", bpm=96, velocity_profile="human"):
  """A parameterized phase-canon engine. Takes a rhythmic cell (from
  `phase_cell()` or any compatible dict) plus shape parameters and
  returns a Score with N stacked Parts playing the cell repeatedly,
  each voice K (1-indexed) accumulating an integer eighth-note phase
  shift per section. For defaults (4 voices, 1-eighth shift per
  section, 12-eighth cell), voice 4 realigns with voice 1 at section
  4; voice 3 realigns at section 6. Default shape: 12/8 at 96 BPM,
  8 sections × 4 bars/section = 32 bars; eighth-note hits."""
  _require_music21()
  ts = meter.TimeSignature(ts_str)
  mm = tempo.MetronomeMark(number=bpm)
  eighth_ql = 0.5
  cell_length = cell["length_eighths"]
  hits = list(cell["hits_in_eighths"])
  inst_factory = cell["instrument"]

  def build_bar(rotated_hits, measure_number, first_in_part):
    m = stream.Measure(number=measure_number)
    if first_in_part:
      m.append(ts)
      m.append(mm)
    rotated = sorted(rotated_hits)
    cursor_eighths = 0
    non_rest_notes = []
    for pos in rotated:
      gap = pos - cursor_eighths
      if gap > 0:
        m.append(note.Rest(quarterLength=gap * eighth_ql))
        cursor_eighths += gap
      n = note.Note("C4", quarterLength=eighth_ql)
      m.append(n)
      non_rest_notes.append(n)
      cursor_eighths += 1
    remaining_eighths = cell_length - cursor_eighths
    if remaining_eighths > 0:
      m.append(note.Rest(quarterLength=remaining_eighths * eighth_ql))
    return m, non_rest_notes

  score = stream.Score()
  for k in range(1, num_voices + 1):
    part = stream.Part()
    part.append(inst_factory())
    all_notes_in_part = []
    for s in range(total_sections):
      offset = ((k - 1) * shift_per_section_eighths * s) % cell_length
      rotated_hits = [(h + offset) % cell_length for h in hits]
      for bar_in_section in range(bars_per_section):
        measure_number = s * bars_per_section + bar_in_section + 1
        first_in_part = (measure_number == 1)
        m, notes_in_bar = build_bar(rotated_hits, measure_number, first_in_part)
        part.append(m)
        all_notes_in_part.extend(notes_in_bar)
    if all_notes_in_part:
      with_velocity(all_notes_in_part, velocity_profile)
    score.insert(0, part)
  return score


def melodic_line(pattern, pitches, tempo=120):
  """A sequence of notes with per-element durations AND pitches.

  CW-forge-music-lib-add-melodic-line-tier-1 (drain 2026-08-05-1100).
  `rhythmic_line` with one more dimension: the same duration language,
  plus a pitch for each element.

  Parameters
  ----------
  pattern : sequence of float or str
    Identical to `rhythmic_line` — quarter-note floats (negative for a
    rest) or shorthand ("q", "e", "s", "h", "w", "dq", "de", plus the
    "r"-suffixed rest forms). Shared parse, not a second copy, so the
    two functions cannot drift apart.
  pitches : sequence of str or int
    One pitch per pattern element: a music21 name ("C4", "D#5", "Bb3")
    or a MIDI number. Must be the SAME LENGTH as `pattern`.

    For a rest element the pitch is ignored, but a placeholder is still
    required. Positional correspondence is what makes the two lists
    readable side by side, and letting rests be omitted would mean the
    author counting elements to work out which pitch lands where.
  tempo : int
    Beats per minute (default 120).

  Returns
  -------
  music21.stream.Stream

  Examples
  --------
    `melodic_line([1.0, 1.0, 1.0, 1.0], ["C4", "D4", "E4", "F4"])`
    `melodic_line(["q", "e", "e", "h"], ["C4", "D4", "E4", "F4"])`
    `melodic_line(["q", "qr", "q"], ["C4", "C4", "G4"])`  rest in the middle
    `melodic_line(["q", "q"], [60, 64])`                  MIDI numbers
  """
  _require_music21()

  items = list(pattern)
  pitch_list = list(pitches)

  if not items:
    raise ValueError(
      "melodic_line: pattern is empty — pass at least one duration, "
      'e.g. ["q", "q", "h"] or [1.0, 1.0, 2.0].'
    )
  if not pitch_list:
    raise ValueError(
      "melodic_line: pitches is empty — pass one pitch per pattern "
      'element, e.g. ["C4", "D4", "E4"].'
    )
  if len(items) != len(pitch_list):
    raise ValueError(
      f"melodic_line: pattern has {len(items)} elements but pitches "
      f"has {len(pitch_list)}. They correspond one-to-one, so they "
      "must be the same length. Rests need a placeholder pitch — it is "
      "ignored, but it keeps the two lists readable side by side."
    )
  if not isinstance(tempo, int) or isinstance(tempo, bool) or tempo <= 0:
    raise ValueError(
      f"melodic_line: tempo must be a positive integer (got {tempo!r})."
    )

  from music21 import tempo as _tempo

  out = stream.Stream()
  out.insert(0, _tempo.MetronomeMark(number=tempo))

  for position, item in enumerate(items):
    length, is_rest = _parse_duration_element(item, position, "melodic_line")
    if is_rest:
      out.append(note.Rest(quarterLength=length))
      continue
    out.append(
      note.Note(
        _coerce_pitch(pitch_list[position], position), quarterLength=length
      )
    )

  return out


def _coerce_pitch(value, position):
  """One `pitches` element -> something `note.Note` accepts.

  music21 raises its own exceptions for a bad name, and they name the
  parser rather than the argument — `PitchException: Cannot make a step
  out of 'H'` gives an author no clue which of their eight pitches was
  wrong. This catches and re-raises with the position and the value.

  Validated eagerly, one element at a time, so the error arrives before
  a half-built stream does.
  """
  if isinstance(value, bool):
    # bool is an int subclass, so `True` would otherwise be MIDI 1.
    raise ValueError(
      f"melodic_line: pitches[{position}] is {value!r} — expected a "
      'note name like "C4" or a MIDI number.'
    )
  if isinstance(value, int):
    if not 0 <= value <= 127:
      raise ValueError(
        f"melodic_line: pitches[{position}] is MIDI {value}, outside "
        "0-127. Did you mean a note name, e.g. \"C4\"?"
      )
    return value
  if not isinstance(value, str) or not value.strip():
    raise ValueError(
      f"melodic_line: pitches[{position}] is {value!r} — expected a "
      'note name like "C4" or a MIDI number.'
    )

  name = value.strip()
  try:
    note.Note(name)
  except Exception as exc:
    raise ValueError(
      f"melodic_line: pitches[{position}] is {value!r}, which music21 "
      f"could not read as a pitch ({exc}). Use a letter A-G, an "
      'optional accidental (# or b, or "-" for flat), and an octave '
      'number — e.g. "C4", "D#5", "Bb3".'
    ) from exc
  return name


def _parse_duration_element(item, position, caller):
  """One `pattern` element -> `(quarter_length, is_rest)`.

  CW-forge-music-lib-add-melodic-line-tier-1 (drain 2026-08-05-1100).
  Extracted from `rhythmic_line` so `melodic_line` shares it rather than
  copying it. The drain said not to duplicate `_RHYTHM_SHORTHAND`; the
  dict was never the duplication risk — this parse is. Two copies would
  drift the moment a duration is added to one and not the other, and the
  divergence would be silent because both would still "work".

  `caller` only shapes the error text, so a message names the function
  the author actually called.
  """
  if isinstance(item, str):
    key = item.strip().lower()
    is_rest = key.endswith("r") and key[:-1] in _RHYTHM_SHORTHAND
    lookup = key[:-1] if is_rest else key
    if lookup not in _RHYTHM_SHORTHAND:
      known = " ".join(sorted(_RHYTHM_SHORTHAND))
      raise ValueError(
        f"{caller}: unknown duration {item!r} at position "
        f"{position}. Known: {known} (add 'r' for the rest form, "
        "e.g. 'qr'), or pass a number of quarter-notes."
      )
    length = _RHYTHM_SHORTHAND[lookup]
  elif isinstance(item, bool) or not isinstance(item, (int, float)):
    raise ValueError(
      f"{caller}: pattern[{position}] is {item!r} — expected a "
      "number of quarter-notes or a shorthand string."
    )
  else:
    is_rest = item < 0
    length = abs(float(item))

  if length == 0:
    raise ValueError(
      f"{caller}: pattern[{position}] has zero duration. A "
      "zero-length note is silently dropped by notation software, "
      "so it is rejected here instead."
    )
  return length, is_rest


def rhythmic_line(
  pattern: Sequence[float | str],
  pitch: str | int = "C4",
  tempo: int = 120,
):
  """Build a rhythmic line — one pitch, a sequence of durations.

  CW-forge-music-lib-add-rhythmic-line-tier-1 (drain 2026-08-05-0730).
  First Tier-1 composition primitive: rhythm without melody, so a
  cohort author can shape a groove before choosing any notes.

  Contract:
    - `pattern` elements are durations in quarter-notes. `1.0` is a
      quarter, `0.5` an eighth, `2.0` a half, `4.0` a whole.
    - A NEGATIVE float is a rest of that length: `-1.0` is a quarter
      rest. Sign carries rest-ness so a computed pattern can flip a
      note to a rest arithmetically, without switching to strings.
    - Shorthand strings: `w h q e s dq de` (see `_RHYTHM_SHORTHAND`),
      plus an `r` suffix for the rest form — `"qr"` is a quarter rest.
    - `pitch` is one pitch used for every note; music21 accepts both
      names (`"C4"`) and MIDI numbers (`60`).
    - `tempo` is BPM, inserted as a MetronomeMark at offset 0.

  Raises ValueError on an empty pattern, an unknown shorthand, a
  zero-length duration, a non-numeric non-string element, or a
  non-positive tempo. Silence is the wrong failure here: a typo'd
  duration that quietly became a default would change the music
  without saying so.

  Examples:
    `rhythmic_line([1.0, 1.0, 2.0])`      quarter, quarter, half
    `rhythmic_line(["q", "e", "e", "h"])` the same idea, shorthand
    `rhythmic_line(["q", "qr", "q"])`     with a quarter rest
    `rhythmic_line(["q"] * 4, pitch="D4")`
  """
  _require_music21()

  items = list(pattern)
  if not items:
    raise ValueError(
      "rhythmic_line: pattern is empty — pass at least one duration, "
      'e.g. ["q", "q", "h"] or [1.0, 1.0, 2.0].'
    )
  if not isinstance(tempo, int) or isinstance(tempo, bool) or tempo <= 0:
    raise ValueError(
      f"rhythmic_line: tempo must be a positive integer (got {tempo!r})."
    )

  from music21 import tempo as _tempo

  out = stream.Stream()
  out.insert(0, _tempo.MetronomeMark(number=tempo))

  for position, item in enumerate(items):
    length, is_rest = _parse_duration_element(item, position, "rhythmic_line")
    out.append(
      note.Rest(quarterLength=length) if is_rest
      else note.Note(pitch, quarterLength=length)
    )

  return out


def play_pitches(pitches, tempo=100):
  """Hear a list of pitches back as uniform quarter notes.

  CW-forge-music-lib-add-play-pitches-primitive (drain
  2026-08-05-2330). The widget arc's hear-it primitive: the piano /
  guitar_fretboard widgets produce a pitch-name list; the Recipe line
  'Return Call [[play_pitches]] with pitches=notes.' turns that list
  into a playable stream instead of an echoed list.

  Parameters
  ----------
  pitches : sequence of str, or str
    Pitch names ("C4", "E4", "G4"). Widgets serialize the selection
    as a JSON list string; direct Recipe calls may pass a real list
    or a comma-separated string. All three accepted (same coercion
    as scale_construction_exercise).
  tempo : int
    Beats per minute (default 100 — a moderate hear-your-selection
    pace, deliberately calmer than the composition primitives' 120).

  Returns
  -------
  music21.stream.Stream, or str
    The playable stream (uniform quarter notes, MetronomeMark at
    offset 0 — same contract as melodic_line, which this delegates
    to). An empty selection returns the string "(No notes to play)"
    instead of an empty stream.

  Examples
  --------
    `play_pitches(["C4", "E4", "G4"])`
    `play_pitches('["C4", "E4", "G4"]')`   widget-serialized form
    `play_pitches(["C4", "D4"], tempo=140)`
  """
  _require_music21()
  pitch_list = _coerce_student_pitches(pitches)
  if not pitch_list:
    return "(No notes to play)"
  return melodic_line(["q"] * len(pitch_list), pitch_list, tempo=tempo)
