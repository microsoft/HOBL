// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

// Low-power region capture for InputInject on macOS, built on ScreenCaptureKit (SCStream).
// A flat C API so InputInject can call it with P/Invoke (see MacScreenCapture.cs).
//
// Clock: every timestamp is in nanoseconds of CLOCK_UPTIME_RAW, which is mach_absolute_time()
// converted to nanoseconds. Frame times come from SCStreamFrameInfoDisplayTime, converted to the same
// clock, so frame times and input stamps can be compared directly.
//
// Recording: the sample handler applies the per-frame algorithm in hsc_region.c (mirroring RegionRecorder in
// RegionRecorder.cs) to each complete frame, using the frame's SCStreamFrameInfoDirtyRects:
//   - The first call to hsc_mark_input() after hsc_begin() sets time zero.
//   - The first frame is the baseline. Frames displayed before time zero only update it.
//   - Frames displayed at or after time zero whose dirty rectangles touch the region are recorded as events.
//   - The rule uses each frame's display time, not when the frame was delivered.
//
// hsc_create, hsc_begin, hsc_end and hsc_destroy block while ScreenCaptureKit completes work on its own
// queues. Do not call them on the main thread.

#ifndef HOBL_SCREEN_CAPTURE_H
#define HOBL_SCREEN_CAPTURE_H

#include <stdint.h>

#include "hsc_region.h"

#ifdef __cplusplus
extern "C" {
#endif

#define HSC_EXPORT __attribute__((visibility("default")))

// Result codes. Keep in sync with MacScreenCapture.cs.
#define HSC_OK                  0
#define HSC_E_INVALID_ARG      -1
#define HSC_E_UNSUPPORTED_OS   -2
#define HSC_E_NO_ACCESS        -3
#define HSC_E_NO_DISPLAY       -4
#define HSC_E_TIMEOUT          -5
#define HSC_E_STREAM           -6
#define HSC_E_STATE            -7

typedef struct hsc_session hsc_session;

// Returns 1 if the calling process has Screen Recording permission, 0 otherwise. Never prompts.
HSC_EXPORT int32_t hsc_preflight_access(void);

// Current time in the capture clock (CLOCK_UPTIME_RAW, ns).
HSC_EXPORT uint64_t hsc_now_ns(void);

// Prepares a capture session for a region of one display. Does not start capturing.
//   x, y, w, h             Source region in points, relative to the display's top-left corner.
//   outWidth, outHeight    Output frame size in pixels.
//   maxFps                 Highest delivery rate (sets minimumFrameInterval).
//   queueDepth             SCStream surface queue depth, clamped to 3..8.
HSC_EXPORT int32_t hsc_create(uint32_t displayId, double x, double y, double w, double h,
							  int32_t outWidth, int32_t outHeight, int32_t maxFps, int32_t queueDepth,
							  hsc_session** outSession);

// Starts the stream and blocks until the first frame (the baseline) has been applied, or until timeoutMs elapses.
// buffers says what to record and where (see hsc_region.h); its width and height must match the output size. The
// buffers must stay valid until hsc_end() returns.
HSC_EXPORT int32_t hsc_begin(hsc_session* session, const hsc_buffers* buffers, int32_t timeoutMs);

// Returns the current capture-clock time. The first call after hsc_begin() also sets time zero.
// Call immediately before posting each injected input event. session may be NULL.
HSC_EXPORT uint64_t hsc_mark_input(hsc_session* session);

// Stops the stream. Once this returns, nothing more is written to the buffers passed to hsc_begin().
// Returns the number of events recorded or a negative result code, and fills *result. If the stream
// stopped on its own while recording, the results are still returned and hsc_last_error() explains why.
HSC_EXPORT int32_t hsc_end(hsc_session* session, int32_t timeoutMs, hsc_result* result);

// sizeof the structs in hsc_region.h, so the managed side can check its copies: 0 hsc_buffers,
// 1 hsc_event, 2 hsc_delta, 3 hsc_result. Returns -1 for anything else.
HSC_EXPORT int32_t hsc_struct_size(int32_t which);

// Stops the stream if it is still running and frees the session. session may be NULL.
HSC_EXPORT void hsc_destroy(hsc_session* session);

// Copies the calling thread's last error message into buffer (NUL-terminated, may be truncated) and
// returns the full message length. hsc_create, hsc_begin and hsc_end clear it on entry.
// session is reserved and may be NULL.
HSC_EXPORT int32_t hsc_last_error(hsc_session* session, char* buffer, int32_t bufferLength);

#ifdef __cplusplus
}
#endif

#endif // HOBL_SCREEN_CAPTURE_H
