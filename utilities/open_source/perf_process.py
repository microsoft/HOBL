# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

'''
perf_process.py - Measure per-trace response times using a run's trace manifest.

Takes a single HOBL run directory.  Everything needed lives inside it:
  perf_trace.json           The trace manifest, written by core/app_scenario.py: one entry per traced action.
                            Each entry carries the clip name, the resolved capture settings (including whether it
                            recorded "video") and its "trace_process" measure.
  perfcap_clips/<clip>.json Written by InputInject for each clip, named by the entry's "clip" field:
                              info          The capture's metadata, such as whether it has a video and the window end
                              inputEvents   The injected input events
                              regionEvents  One per frame that touched the trace region at or after the first
                                            injected input, with its exact present time
                            Clips traced with video also have perfcap_clips/<clip>.mp4, which is only for viewing.

Each clip file is copied into its entry and the entry's "trace_process" measure is applied to its events.  The
result is added to the entry as "result", perf_trace.json is rewritten with each event on one line, and the clip
files it now holds are removed.  A run is left with two text files, plus the videos:
  perf_trace.json           Everything about each traced action: its settings, result, clip info and events.
  perf_process_results.csv  One "pretty_label,time_ms" line per traced action, with no header row.
Running this again measures from perf_trace.json, which then already holds the clip data.  core/app_scenario.py
only writes perf_trace.json once an action has been traced, so a run without one (a scenario without traced
actions) has nothing to measure: nothing is written and the exit code is 0.

Measures ("trace_process"; the older "traceProcess" key is read if it is missing):
  pixel_change : time of the first change in the region.
  settle       : time of the last change in the region.  The region then has to stay unchanged until the
                 end of the capture window for a quiet period of min(500 ms, 25% of the window after the
                 last input), otherwise the status is "not_settled".

Times are present/display timestamps in ms from the first injected input (time zero), taken straight from the
clip's region events.  A change is a region event with "changed": true: at least one pixel in the region changed.
There are no thresholds.

Statuses: ok, not_settled, not_detected (no change at all), missing_clip, or "error: <message>".

A traced action returns as soon as its input is sent; its capture window keeps recording in the background while
the following actions run, until trace_len after the last input.  Changes those actions cause in the region count
like any other change.  Only one trace records at a time, so the next traced action (or StopCapture) ends a window
early, and such a clip gets a note.

Usage:
  python utilities/open_source/perf_process.py <run_dir> [--out <folder>]
'''

import argparse
import csv
import json
import logging
import os
import sys


# Measure used when an entry doesn't specify one (mirrors app_scenario's default).
DEFAULT_MEASURE = "settle"
MEASURES = ("pixel_change", "settle")

# "settle" requires the region to stay unchanged after the last change for
# min(SETTLE_QUIET_MAX_MS, SETTLE_QUIET_FRACTION x the window after the last input).
SETTLE_QUIET_MAX_MS = 500.0
SETTLE_QUIET_FRACTION = 0.25

# The trace manifest that core/app_scenario.py writes into the run directory.  The clips' data and results are
# added to it.
TRACE_FILENAME = "perf_trace.json"
# One "pretty_label,time_ms" line per traced action, with no header row.
RESULTS_FILENAME = "perf_process_results.csv"
# Clips are copied back from the DUT into this subfolder of the run directory.
CLIPS_SUBDIR = "perfcap_clips"
# What each clip's JSON file, written by InputInject, adds to its entry.
CLIP_KEYS = ("info", "inputEvents", "regionEvents")
# Entry fields that list events.  perf_trace.json has each event on one line.
EVENT_KEYS = ("inputEvents", "regionEvents")

# Prefix used for the "pretty_label" field in the output. Used for csv label.
PRETTY_LABEL_PREFIX = "PerfCap"


def load_manifest(run_dir):
    '''
    Load the trace manifest (the list of entries in perf_trace.json) from the run directory, or return None if the
    run has none: core/app_scenario.py only writes it once an action has been traced.
    '''
    manifest_path = os.path.join(run_dir, TRACE_FILENAME)
    if not os.path.isfile(manifest_path):
        return None
    with open(manifest_path, 'r') as file:
        return json.load(file)


def resolve_clips_dir(run_dir):
    '''
    Locate the folder that holds the clip files.  Clips are copied back from the DUT
    into "<run_dir>/perfcap_clips", but fall back to the run directory itself if that
    subfolder is absent.
    '''
    clips_dir = os.path.join(run_dir, CLIPS_SUBDIR)
    if os.path.isdir(clips_dir):
        return clips_dir
    # Also the case when a run is measured again: perfcap_clips is removed once it's empty.
    logging.info("No '%s' subfolder under %s; looking for clip files in the run directory.",
                 CLIPS_SUBDIR, run_dir)
    return run_dir


def get_measure(entry):
    '''
    The entry's measure, from "trace_process" (what core/app_scenario.py writes), falling back to the
    older "traceProcess" key.
    '''
    measure = entry.get("trace_process") or entry.get("traceProcess")
    if isinstance(measure, dict):
        measure = measure.get("measure")
    if not measure:
        return DEFAULT_MEASURE
    return str(measure).strip().lower()


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def add_clip_data(entry, clips_dir):
    '''
    Copy the entry's clip file, <clip>.json written by InputInject, into the entry.  Returns the file's path, or None
    if there is no clip file, in which case the entry keeps any clip data it already holds from an earlier run.
    '''
    clip_name = entry.get("clip", "")
    clip_path = os.path.join(clips_dir, clip_name + ".json")
    if not clip_name or not os.path.isfile(clip_path):
        return None
    with open(clip_path, 'r') as file:
        clip = json.load(file)
    for key in CLIP_KEYS:
        entry[key] = clip.get(key)
    return clip_path


def load_changes(entry):
    '''
    The entry's changes, from its region events in time order.  Each change is a dict with "index", "time_ms" and
    "changed_pixels".  Returns None if the entry has no clip data.
    '''
    region_events = entry.get("regionEvents")
    if region_events is None:
        return None

    changes = []
    for event in region_events:
        if event.get("changed"):
            changes.append({
                "index": event.get("index"),
                "time_ms": to_float(event.get("timestampMs")),
                "changed_pixels": event.get("changedPixels"),
            })
    return changes


def last_input_ms(entry):
    '''Time of the last injected input, or None if there is none.'''
    times = [t for t in (to_float(event.get("timestampMs")) for event in entry.get("inputEvents") or []) if t is not None]
    return max(times) if times else None


def new_result(entry, measure):
    '''A result for a manifest entry, with every field present.'''
    return {
        "pretty_label": f"{PRETTY_LABEL_PREFIX} {entry.get('label', '')} {entry.get('instance', '')} (ms)",
        "measure": measure,
        "status": "ok",
        "time_ms": None,
        "changes": None,
        "first_change_ms": None,
        "last_change_ms": None,
        "event_index": None,
        "changed_pixels": None,
        "quiet_period_ms": None,
        "notes": [],
    }


def process_entry(entry):
    '''
    Apply a manifest entry's measure to its clip's events.  Returns a result dict.  time_ms is the
    measured time, or None unless the status is "ok".  changed_pixels belongs to the measured change:
    the first one for pixel_change, the last one for settle.
    '''
    measure = get_measure(entry)
    result = new_result(entry, measure)
    if measure not in MEASURES:
        raise ValueError(f"Unknown trace_process measure: {measure!r}. Use one of: {', '.join(MEASURES)}")

    changes = load_changes(entry)
    if changes is None:
        result["status"] = "missing_clip"
        result["notes"].append(f"The clip file {entry.get('clip', '')}.json was not found.")
        return result

    info = entry.get("info") or {}
    window_end_ms = to_float(info.get("windowEndMs"))
    last_input = last_input_ms(entry)

    # Only one trace records at a time, so the next traced action (or StopCapture) ends a window early.
    capture = entry.get("capture")
    trace_len_s = to_float(capture.get("len")) if isinstance(capture, dict) else None
    if window_end_ms is not None and trace_len_s:
        early_ms = (last_input or 0.0) + trace_len_s * 1000.0 - window_end_ms
        if early_ms >= 1.0:
            result["notes"].append(f"The capture window ended {early_ms:.0f} ms early, when the next traced action started "
                                   f"or the capture was stopped.")

    result["changes"] = len(changes)
    if not changes:
        result["status"] = "not_detected"
        return result

    first = changes[0]
    last = changes[-1]
    result["first_change_ms"] = first["time_ms"]
    result["last_change_ms"] = last["time_ms"]

    if measure == "pixel_change":
        result["event_index"] = first["index"]
        result["changed_pixels"] = first["changed_pixels"]
        result["time_ms"] = first["time_ms"]
        return result

    # settle: the last change, provided the region then stayed unchanged for the quiet period.
    result["event_index"] = last["index"]
    result["changed_pixels"] = last["changed_pixels"]
    if window_end_ms is None:
        result["notes"].append("windowEndMs is missing, so the quiet period after the last change was not checked.")
        result["time_ms"] = last["time_ms"]
        return result

    if last_input is None:
        result["notes"].append("The clip has no input events; the window after the last input is measured from time zero.")
        last_input = 0.0
    quiet_ms = min(SETTLE_QUIET_MAX_MS, SETTLE_QUIET_FRACTION * max(0.0, window_end_ms - last_input))
    result["quiet_period_ms"] = round(quiet_ms, 3)
    if window_end_ms - last["time_ms"] < quiet_ms:
        result["status"] = "not_settled"
        return result

    result["time_ms"] = last["time_ms"]
    return result


def format_traces(manifest):
    '''
    perf_trace.json's text: indented JSON with each entry's settings and result first, then its clip data, and each
    event on one line so a clip's events can be read top to bottom.
    '''
    def format_entry(entry):
        keys = [key for key in entry if key not in CLIP_KEYS] + [key for key in CLIP_KEYS if key in entry]
        fields = []
        for key in keys:
            value = entry[key]
            if key in EVENT_KEYS and value:
                events = ",\n".join("      " + json.dumps(event) for event in value)
                fields.append(f"    {json.dumps(key)}: [\n{events}\n    ]")
            else:
                fields.append(f"    {json.dumps(key)}: " + json.dumps(value, indent=2).replace("\n", "\n    "))
        return "  {\n" + ",\n".join(fields) + "\n  }"

    return "[\n" + ",\n".join(format_entry(entry) for entry in manifest) + "\n]\n"


def write_outputs(manifest, out_dir):
    '''Write perf_trace.json, whose entries now hold their clip data and result, and the results CSV.'''
    os.makedirs(out_dir, exist_ok=True)
    trace_path = os.path.join(out_dir, TRACE_FILENAME)
    csv_path = os.path.join(out_dir, RESULTS_FILENAME)

    # Written to a temporary file first, so perf_trace.json is never left half written.
    temp_path = trace_path + ".tmp"
    with open(temp_path, "w") as f:
        f.write(format_traces(manifest))
    os.replace(temp_path, trace_path)

    fieldnames = ["pretty_label", "time_ms"]
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        # writer.writeheader()
        for entry in manifest:
            writer.writerow(entry["result"])

    return trace_path, csv_path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Measure per-trace response times using a run's trace manifest.")
    parser.add_argument("run_dir", help="HOBL run directory containing perf_trace.json and the recorded clips.")
    parser.add_argument("--out", default=None,
                        help="Write perf_trace.json and the results CSV to this folder instead, and leave the run "
                             "directory unchanged.")
    args = parser.parse_args(argv)

    # stdout only: HOBL's host call logs every stderr line as an error.
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(levelname)s: %(message)s")

    if not os.path.isdir(args.run_dir):
        parser.error(f"run_dir does not exist: {args.run_dir}")

    manifest = load_manifest(args.run_dir)
    if manifest is None:
        # The perf_screen_capture tool runs this for every scenario in a study, including ones without traced actions.
        clips_dir = os.path.join(args.run_dir, CLIPS_SUBDIR)
        clip_files = [name for name in os.listdir(clips_dir)
                      if name.endswith(".json")] if os.path.isdir(clips_dir) else []
        if clip_files:
            logging.warning("%s holds %d clip file(s), but there is no %s saying how to measure them, so none were measured.",
                            clips_dir, len(clip_files), TRACE_FILENAME)
        else:
            logging.info("No %s in %s: no action was traced in this run, so there is nothing to measure.",
                         TRACE_FILENAME, args.run_dir)
        return 0

    logging.info("Loaded %d manifest entr(y/ies) from %s",
                 len(manifest), os.path.join(args.run_dir, TRACE_FILENAME))

    clips_dir = resolve_clips_dir(args.run_dir)

    merged_clip_files = set()
    for entry in manifest:
        clip_name = entry.get("clip", "")
        try:
            clip_file = add_clip_data(entry, clips_dir)
            if clip_file:
                merged_clip_files.add(clip_file)
            result = process_entry(entry)
        except Exception as exp:
            logging.error(" ERROR - Failed to process clip '%s': %s", clip_name, exp)
            result = new_result(entry, get_measure(entry))
            result["status"] = f"error: {exp}"
        entry["result"] = result
        video = (entry.get("info") or entry.get("capture") or {}).get("video")
        logging.info("%s [%s#%s] %s -> time_ms=%s changes=%s video=%s (%s)",
                     clip_name, entry.get("action_id", ""), entry.get("instance", ""), result["measure"],
                     result["time_ms"], result["changes"], video, result["status"])
        for note in result["notes"]:
            logging.info("  %s", note)

    if not manifest:
        logging.warning("No clips referenced by the manifest were processed.")

    out_dir = args.out or args.run_dir
    trace_path, csv_path = write_outputs(manifest, out_dir)
    logging.info("Wrote %d result(s) to:\n  %s\n  %s", len(manifest), trace_path, csv_path)

    # perf_trace.json now holds the merged clip files, so they're removed. With --out the run directory is left as it was.
    if args.out is None:
        for clip_file in merged_clip_files:
            os.remove(clip_file)
        if clips_dir != args.run_dir and not os.listdir(clips_dir):
            os.rmdir(clips_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
