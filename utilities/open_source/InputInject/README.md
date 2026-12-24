# InputInject

InputInject injects mouse, keyboard, and scroll input on HOBL DUTs and captures the screen. HOBL loads it as a SimpleRemote plugin (`core/call_rpc.py`, `plugin_load` / `plugin_call`), so one `Application` instance lives for the whole scenario.

## Trace capture (`ContinuousScreenshot`)

`Tap`, `Scroll`, and `Type` accept `traceId`, `traceX/Y/W/H`, `traceMs`, `traceFramerate`, and `traceVideo`. When `traceId` is set, InputInject records the trace region around the action so the response to the input can be measured. The call still returns as soon as its input is sent, so tracing doesn't change the timing of later actions: the trace records the rest of its window in the background while they run. Clips are kept in memory until `WriteCapturesToDisk(directory)` is called. `StopCapture` ends the trace that is recording and keeps its clip. `ClearCaptures` ends it and discards every clip.

SimpleRemote calls plugin methods with positional arguments and no defaults, so callers pass every parameter. `traceVideo` is the last parameter of `Tap`, `Scroll`, `Type`, and `ContinuousScreenshot`.

### Events and video (`traceVideo`)

Every trace records the region's events. With `traceVideo` true, it also keeps the changed areas and writes a video of the region:

| `traceVideo` | What counts as a change | Pixels read | Pixel memory per trace | Outputs |
|---|---|---|---|---|
| `false` (default) | At least one pixel in the region changed | The parts of the dirty rectangles inside the region | Reference image (one region) | Clip JSON file |
| `true` | At least one pixel in the region changed | The parts of the dirty rectangles inside the region | Reference and baseline images (one region each), plus the changed areas, with no memory limit | Clip JSON file and video |

- Changes are exact: pixels are compared as `(pixel | 0xFF000000)`, because the desktop is BGRX. There are no thresholds and no scaling, so small animations such as spinners count.
- Dirty rectangles also report redraws that leave the pixels identical, such as a dirty rectangle where the cursor moved. Those frames are recorded as region events with `changed` false and don't count as changes. This is why every trace compares pixels: counting dirty rectangles alone reported changes too early and often never settled.
- Every trace writes one JSON file per clip, with its info, input events and region events, and with `traceVideo` also the video (see [Output files](#output-files)). `utilities/open_source/perf_process.py` reads only the JSON file.
- The video doesn't change what's measured. It's for debugging, at the cost of memory and ffmpeg. In HOBL, the `perf_screen_capture` tool's `video` parameter turns it on for every traced action in the run (for example `perf_screen_capture:video=1` on the command line). Register Perf Capture actions don't have a setting for it.

### Trace model (same on Windows and macOS)

1. **Pre-start.** Before the first input, the capture session is started and InputInject waits for its first desktop image: the **baseline**. Startup time is spent before the input, so it never counts toward latency. It is the only time a trace adds to the call: about 10–25 ms on Windows. The whole region is copied once into the reference image, and also into the baseline image for a video. On Windows, the pointer-only frame DXGI sends first is skipped, because its image isn't populated yet (it reads as black).
2. **Input stamps.** Every injected event is timestamped immediately before it is posted, using the same clock the compositor uses for frame timestamps.
3. **Time zero** is the first injected event of the action.
4. **Per frame.** The frame's dirty and move-destination rectangles are clipped to the region (R). Frames whose R is empty are ignored. If the rectangles aren't reported, R is the whole region and the event is marked `metadataMissing`.
   - Frames presented **before** time zero only update the baseline: its image when recording a video, and its time when a pixel changed. Identical content keeps the time the baseline first appeared.
   - Frames presented **at or after** time zero are recorded as events, including frames whose pixels didn't change. Only the pixels in R are compared with the reference (the region's current image) and written into it. For a video, the changed bounding box of each rectangle is stored in the change buffer: all of an event's areas, or none of them.
   - The rule uses each frame's present/display time, not when the frame was delivered.
5. **Audit.** Pixels outside the dirty rectangles are assumed unchanged. To check this, the first frame at or after time zero that touches the region, and every 60th such frame after it, compares the whole region. Pixels that changed outside R are counted in `auditMismatchPixels` (expected: 0) and counted as changes of that event.
6. **Window.** Capture ends `traceMs` after the **last** injected event, which is what `traceMs` has always meant. The call doesn't wait for it: it returns as soon as the action's input is sent, and the trace records the rest of its window in the background.
   - The window spans the actions that follow. Their input isn't stamped in the trace and doesn't end the window, and changes they cause in the region count.
   - Only one trace records at a time, so the next traced action ends a window that is still recording, and its clip is kept. That can add up to about 50 ms (one `AcquireNextFrame` timeout on Windows) before the next action's input. `StopCapture` also ends the window. `windowEndMs` in the clip's `info` is when the window ended, and `perf_process.py` notes clips that ended early.
   - `WriteCapturesToDisk` waits for a trace that is still recording.
   - When the window ends, the capture session is released immediately. Events presented after the window, while the session is stopping, are dropped.
7. **Video (`traceVideo`).** `WriteCapturesToDisk` rebuilds the frames: it starts from the baseline and applies each stored event's areas in order, holding a single frame. The video frames are the baseline followed by each changed event, placed on the `traceFramerate` grid by monotonic slot assignment, so no frame is dropped from the video.
8. **Fallback.** If the pre-start fails, the action still runs and the capture starts afterwards. The same happens when `ContinuousScreenshot` is called directly over RPC; that call blocks until its window ends. Either case is marked `prestarted: false` in the clip's `info`.

The baseline is fixed at 0 ms and every event is at or after the first input, so **latency can never be negative**. `ContinuousScreenshot` returns the number of unique frames including the baseline: 1 + the changed events.

Traces are taken on screen 0 on Windows and on the main display on macOS. On Windows, screen 0 is DXGI output 0 of the default adapter. On multi-monitor systems that is not necessarily `Screen.AllScreens[0]`, an existing limitation of the screen-index mapping. Single-display DUTs are unaffected.

### Memory

Nothing is allocated per frame. Before the input, a trace allocates its event slots (enough for the action plus `traceMs` at the panel refresh rate, with 10% headroom) and the pixel buffers it needs:
- Without video: the reference image.
- With video: the reference and baseline images. The change buffer has no memory until a change needs room. It then allocates chunks of `max(4 MB, one region)` on the capture thread, without zeroing them, because only the stored areas are ever read.

**There's no memory limit.** A video trace's change buffer grows with what changes in the region, and every clip keeps its changes until `WriteCapturesToDisk`. Long windows over large regions that change a lot can use a lot of memory.
- The only bound is every event slot changing the whole region, which a trace doesn't reach in practice.
- If an allocation fails, the video ends at the last event stored whole (`videoOverflow`), but events are still recorded.
- On macOS, the native recorder writes into a buffer reserved for that bound, where only the pages that are written use memory. The managed chunks are allocated when the recording is imported, after the window.

When a trace ends, its unused change-buffer space is released, and the clip keeps its baseline and changed areas until `WriteCapturesToDisk`. The previous full-frame model allocated `maxFrames × W × H × 4` bytes for every trace: about 1.2 GB for a 1000×450 region with a 5 s window at 120 Hz. `privateBytesAtEnd` in the clip's `info` is the process's private memory when the trace ended.

### Platform implementations

| | Windows | macOS |
|---|---|---|
| API | DXGI Desktop Duplication (`DesktopDuplicationCapturer.cs`) | ScreenCaptureKit `SCStream`, via `libHoblScreenCapture.dylib` (`macos/HoblScreenCapture.m` and `macos/hsc_region.c`, wrapped by `MacScreenCapture.cs`) |
| Region units | Physical pixels, relative to the output | Points (same space as `MoveTo`/`Tap`), captured at 1 pixel per point |
| Crop | Per-rectangle GPU copies, see Readback | GPU `sourceRect` + output `width`/`height` |
| Dirty rectangles | `GetFrameMoveRects` (destinations) and `GetFrameDirtyRects` | `SCStreamFrameInfoDirtyRects`, taken to be in output pixels (not yet verified on a Mac) |
| Readback | One `CopySubresourceRegion` per rectangle (the whole region for an audit) into one of two region-sized staging textures. The copy is queued, the frame is released, and the slot is read one frame later | The sample handler reads the rectangles straight from the pixel buffer |
| Per-frame algorithm | `RegionRecorder` (`RegionRecorder.cs`) on the capture thread | `hsc_region.c`, which mirrors `RegionRecorder`, on the sample queue; no managed code per frame |
| Delivery | Dedicated above-normal-priority thread blocks in `AcquireNextFrame`; no polling | Pushed on a native serial queue |
| Frame timestamp | `LastPresentTime` (QPC) | `SCStreamFrameInfoDisplayTime` (mach time, ns) |
| Input timestamp | `Stopwatch.GetTimestamp()` (QPC) | `hsc_mark_input` (`CLOCK_UPTIME_RAW`, ns) |
| Cursor | Not in the frame | Excluded (`showsCursor = NO`) |
| Rate cap | None; every desktop present is delivered | `minimumFrameInterval` at least the panel refresh (min. 120 fps) |
| Merged presents | `accumulatedFrames` of each frame | Not reported (always 1) |
| Pixel format | BGRA, alpha forced to 0xFF | BGRA, alpha forced to 0xFF |

Shared code:
- `RegionRecorder.cs` has `TraceMode` (events only, or events and video), the per-frame algorithm (`RegionRecorder`), and the change buffer (`DeltaStore`).
- `CaptureTimeline.cs` handles time zero, input events, buffer sizing, and `BuildClip` (event times and the video's slot/repeat math).
- `PerfClip.cs` holds a recorded clip.
- `PerfClipWriter.cs` writes the output files and rebuilds the video frames.

### Output files

`WriteCapturesToDisk(directory)` writes each clip to files named after its `traceId`:

| File | When | Contents |
|---|---|---|
| `<traceId>.json` | always | `clip` (the `traceId`), `info`, `inputEvents` and `regionEvents` (fields below). Indented, with each event on one line |
| `<traceId>.mp4` | `traceVideo` | Lossless H.264 (`libx264 -crf 0`, `yuv444p`) on a constant `traceFramerate` grid. Only for viewing. Its frames are the baseline and then each region event with `changed` true, in order, each held until the next one's grid slot; `numFrames` in `info` is how many |

In a HOBL run, the `perf_screen_capture` tool writes them to `perfcap_clips` in the run folder, and `perf_process.py` then moves each clip's JSON into `perf_trace.json` (see [Measuring latency](#measuring-latency)). A run is left with two text files, plus the videos:
- `perf_trace.json`: one entry per traced action. Each has the settings HOBL traced it with (`clip`, `label`, `action_id`, `instance`, `scenario_time_s`, `timestamp`, `capture`, `trace_process`), its `result`, and the clip's `info`, `inputEvents` and `regionEvents`.
- `perf_process_results.csv`: one `pretty_label,time_ms` line per traced action, with no header row.
- `perfcap_clips/<traceId>.mp4`: the videos, when the run recorded them (`perf_screen_capture:video=1`).

`inputEvents` fields, one per injected event:
- `index`
- `event`: `MoveTo`, `MoveBy`, `TouchDown`, `TouchUp`, `KeyDown`, `KeyUp`, `MouseWheel`, or `CaptureStart` in fallback mode. A `moveCursor` glide logs one `MoveTo` per step, and macOS logs one `MouseWheel` per scroll step.
- `timestampMs`: relative to the first input.

`regionEvents` fields, one per frame that touched the region at or after the first input:
- `index`
- `timestampMs`: present/display time relative to the first input.
- `changed`: true if a pixel changed, false if the region was redrawn without changing.
- `changedPixels`: the number of changed pixels.
- `changedX`, `changedY`, `changedW`, `changedH`: the bounding box of the changed pixels.
- `dirtyRects`, `dirtyX`, `dirtyY`, `dirtyW`, `dirtyH`: the number of rectangles that touched the region, and their bounding box.
- `accumulatedFrames`: presents folded into the frame because it was acquired late (DXGI; always 1 on macOS).
- `rectsCoalesced`: DXGI coalesced the rectangles, so they may include unmodified pixels.
- `metadataMissing`: the rectangles weren't reported, so the whole region was used.
- `restarted`: the first event after the capture session was recreated (Windows, after access was lost).
- `processUs`: capture-thread time spent on the frame, in microseconds.

Bounding boxes are in region coordinates.

`info` fields:
- `platform`, `captureApi`
- `video`: true if the trace also recorded a video.
- `prestarted`
- `framerate`: the video grid.
- `captureFps`: the maximum delivery rate.
- `width`, `height`
- `numFrames`: the number of frames in the video, not counting repeats (the baseline plus each change stored in the video). 0 without a video, where `deltaBytes` is also 0 and `videoOverflow` is false.
- `overflow`: true if events inside the window were dropped because the event slots filled up.
- `mergedPresents`: DXGI only; presents merged into a later frame because acquisition ran late.
- `baselineAgeMs`: time from the baseline's present to time zero. The session only sees presents made after it starts, so this is a lower bound on how long the baseline content had been on screen.
- `windowEndMs`: the end of the capture window, relative to the first input.
- `events`, `changedEvents`: the region events, and those with `changed` true.
- `auditFrames`, `auditMismatchPixels`
- `videoOverflow`: true if a change inside the window is missing from the video because the change buffer ran out of room (see [Memory](#memory)).
- `deltaBytes`: bytes stored in the change buffer.
- `privateBytesAtEnd`: `Process.PrivateMemorySize64` when the trace ended.
- `desktopImageInSystemMemory`: Windows only, from `IDXGIOutputDuplication::GetDesc`.

`WriteCapturesToDisk` only looks for ffmpeg when a video has to be encoded, so traces without video don't need it. If ffmpeg is missing, every clip's JSON file is still written and the call then throws.

### Measuring latency

`utilities/open_source/perf_process.py`, which the `perf_screen_capture` tool runs on the run folder, measures each traced action with its `trace_process`:
- It copies each clip's JSON file into the action's entry in `perf_trace.json`, which `core/app_scenario.py` writes during the run, and then removes the clip's JSON file. Running it again measures from `perf_trace.json`. With `--out <folder>`, it writes both files there and leaves the run folder unchanged.
- `pixel_change`: the `timestampMs` of the first change.
- `settle`: the `timestampMs` of the last change. The region must then stay unchanged for min(500 ms, 25% of the window after the last input), otherwise the result is `not_settled`.
- Changes are the region events with `changed` true.
- The result is added to the entry as `result`: `pretty_label`, `measure`, `status` (`ok`, `not_settled`, `not_detected`, `missing_clip`, or `error: <message>`), `time_ms` (only when the status is `ok`, otherwise blank in the CSV), `changes`, `first_change_ms`, `last_change_ms`, the `event_index` and `changed_pixels` of the measured change, `quiet_period_ms`, and `notes`.
- A window that the next traced action ended early gets a note in the log and in its `result`. The `settle` quiet period then has to fit in the shorter window.
- To measure from a later event (for example `TouchUp` of a tap), subtract that input event's `timestampMs`.
- Don't use the video for latency: its frames are only accurate to one grid slot.
- **Resolution is bounded by the panel refresh**: 8.33 ms at 120 Hz, 16.7 ms at 60 Hz. Timestamps themselves are sub-microsecond.
  - Run 120 Hz panels at 120 Hz (ProMotion on macOS; the `display` tool with `refresh_rate=120` on Windows).
  - Use `traceFramerate=120` if the `.mp4` grid should match.
- With `accumulatedFrames > 1`, the frame's time is that of the last merged present, so a change can be reported late.
- Every exact change in the region counts, including ones the input didn't cause. `Tap` moves the real mouse and its first event (`MoveTo`) is time zero, so hover and pressed states on the target, and tooltips shown later, count as changes. Keep trace regions small, and keep focused text fields (caret blink) and looping animations out of them: a looping animation reports `not_settled`.
- Changes caused by the actions that run during a window count too. `settle` then reports the last of them, or `not_settled`. When an action that follows a traced action changes the region, give the traced action a `delay` that covers its `trace_len`, or shorten `trace_len`.

### Power notes

- A capture session only exists for the pre-start, the action, and the window (`traceMs`, or until the next traced action). Actions that run during a window run with the session open. While a DXGI duplication session is open, DWM cannot use Direct Flip/MPO. A ScreenCaptureKit stream likewise forces composition of the captured display.
- Only the parts of the dirty rectangles inside the region are copied to the CPU (the whole region for an audit).
- There is no polling. Frames arrive only when the screen changes, and timestamps come from the compositor, so handler latency does not affect timing. On Windows, presents elsewhere on the desktop still wake the capture thread, but their dirty rectangles are rejected before any GPU copy.

## macOS requirements

- **macOS 12.3 or later** (ScreenCaptureKit). On macOS 14 and later the source is rendered at 1 pixel per point (`captureResolution = nominal`).
- **Screen Recording permission** must be granted to the process hosting InputInject (the SimpleRemote host), the same permission `Screenshot()` already needs. InputInject only preflights and never prompts. If the permission is missing, the trace fails with an ` ERROR - ` message and the input still runs.
- macOS 15 and later may show periodic confirmation prompts for apps that capture the screen without the system picker. Check this on DUTs; lab MDM configuration may be needed.
- The menu-bar screen-recording indicator appears while a trace is running.
- **`libHoblScreenCapture.dylib` must sit next to `InputInject.dll`.** `build_mac.sh` builds it, ad-hoc signs it, and adds it to `InputInject_osx-arm64.zip`. If the host process enforces library validation (hardened runtime), an ad-hoc signed dylib is rejected.
- **The dylib and `InputInject.dll` must come from the same build.** Each trace checks that the dylib's struct layouts (`hsc_struct_size`) match the managed copies in `MacScreenCapture.cs`, and fails with an ` ERROR - ` message if they don't.
- **ffmpeg built with libx264** is looked up in the `hobl_bin` folder above the InputInject assembly, then on `PATH`, and only for traces with video. The path that is found is logged.

## Building

- Windows: `build_win.cmd` produces `Output\InputInject_win-x64.zip` and `Output\InputInject_win-arm64.zip`. ffmpeg is expected at `<drive>\hobl_bin\ffmpeg.exe`. A plain `dotnet build` doesn't define `WINDOWS`; use `dotnet build InputInject.csproj -c Release /p:OS=WINDOWS`.
- macOS: `build_mac.sh`, run on a Mac with the Xcode Command Line Tools and the .NET macOS workload. It builds `libHoblScreenCapture.dylib` from `macos/HoblScreenCapture.m` and `macos/hsc_region.c` with `clang`, then publishes `net8.0-macos`, and produces `Output/InputInject_osx-arm64.zip`.
- `macos/hsc_region.c` has no Apple dependencies, so it also compiles elsewhere (for example with MSVC) to check it against `RegionRecorder`.

## On-device validation checklist

The Windows path has been run on a 60 Hz development machine with a 1000×450 trace region containing a 400×200 rectangle that changes color on mouse-down:
- With and without video, the first change arrived 29–46 ms after `TouchDown` (two to three refresh periods on that machine). The full-frame build measured the same on the same target.
- `changedPixels` was 80,000 (the rectangle's area) with the rectangle's exact bounding box, and traces with and without video reported the same changes. A 32×32 dirty rectangle where the cursor moved was recorded with `changed` false.
- `auditMismatchPixels` was 0 in every trace, including 2 s animations with three audits each.
- Pixel buffers allocated before the input were 3.4 MB with video (the reference and baseline images) and 1.7 MB without. For the same single trace, the process's peak private memory was about 158 MB lower than with the full-frame build.
- Capture-thread time per event during an animation (p50/p95): 335/494 µs with video and 248/322 µs without. Reading each frame's staging texture one frame later cut it by about 25–35% compared with reading it right away, with no audit mismatches and no merged presents at 60 Hz.
- The video decodes to exactly the expected grid frames, and `perf_process.py` produces results with and without video.
- A traced `Tap` with a 1000 ms window returned in 126–142 ms, 16–24 ms (the pre-start) more than an untraced one, while the window kept recording in the background. Two untraced clicks during a 3 s window didn't end it: the window ran its full length, recorded both clicks' changes, and the clicks took as long as without a trace. The next traced action and `StopCapture` each ended a window at that moment, and `WriteCapturesToDisk` waited for a window that was still recording.
- A video trace of a click that started a 600 ms animation stored all 38 of its changes (12.2 MB).

Still to measure on ARM devices: `processUs` at p50 and p95, `auditMismatchPixels`, `privateBytesAtEnd`, and power for tracing off, tracing, and tracing with video.

The macOS capture path has not yet been run on a Mac. `hsc_region.c` and the managed import have been checked against `RegionRecorder` on Windows, but `HoblScreenCapture.m` has not been compiled. Verify the following before relying on its results:

1. `build_mac.sh` compiles and signs `libHoblScreenCapture.dylib`, and the zip contains it next to `InputInject.dll`.
2. The SimpleRemote host loads `libHoblScreenCapture.dylib` from the plugin folder, and ScreenCaptureKit's completion handlers run inside it: the trace starts instead of timing out.
3. **Dirty rectangle coordinates.** The first five frames of each trace are logged as `HoblScreenCapture: frame N dirty rects (...) (output W x H, pixel buffer W x H, sourceRect ...)`. Confirm that the rectangles are in output pixels relative to the region: they fit within the output size and cover what changed. If they are in display points or relative to the display, `HSCCollectRects` in `HoblScreenCapture.m` has to convert them. A non-zero `auditMismatchPixels` is the symptom.
4. A trace on a static screen produces no events, and `prestarted` is `true`.
5. A known-response target (a region that changes color on mouse-down or key-down) gives latencies of 0 or more that are stable across runs and comparable between Windows and macOS. A plausible latency (one or two refresh periods for an immediate change) also confirms that `SCStreamFrameInfoDisplayTime` and the input stamps share a clock. `changedPixels` matches the changed area and `auditMismatchPixels` is 0.
6. On a 120 Hz panel, consecutive changes during an animation are about 8.33 ms apart in the region events, and their number matches the visible changes (no drops at `queueDepth` 3).
7. `privateBytesAtEnd` stays far below the full-frame build. The change buffer is allocated with `NativeMemory`, so only the pages that are written should count.
8. Measure how long `BeginContinuousCapture` takes on macOS (it is logged). This is ScreenCaptureKit stream startup; it delays the action but is not part of the measurement.
9. Check whether macOS 15 or later shows recurring screen-capture prompts for the SimpleRemote host.
10. Compare power (`mac_powermetrics` on macOS, DAQ on Windows) for idle vs. a trace with and without video.
11. `WriteCapturesToDisk` produces each clip's JSON file and, with `traceVideo`, a playable `<traceId>.mp4`.
12. A traced `Tap` returns right after its input, and its window keeps recording through later untraced input. The next traced action ends it (logged as `Trace <id> ended N ms early`), and `windowEndMs` is when that action started.

## Known limitations

- The injected input itself can cause changes. `Tap` moves the real mouse, and its first event (`MoveTo`) is time zero, so hover and pressed states on the target, and tooltips 0.5–1 s later, are measured. Possible fixes are measuring from `TouchDown`/`TouchUp`, moving the cursor into place before the trace starts, or injecting real touch input.
- A trace records until `traceMs` after the last input, or until the next traced action, even when the result is already known.
- A window spans the actions that follow, so changes they cause in the region are counted (see Measuring latency). Only the next traced action ends a window early.
- The video's frames are placed on a fixed grid, so their timing in the video drifts when changes arrive faster than `traceFramerate`. Measurements don't use the video.
