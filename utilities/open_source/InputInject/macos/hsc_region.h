// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

// The per-frame trace algorithm for macOS, used by the ScreenCaptureKit sample handler in HoblScreenCapture.m. It
// mirrors RegionRecorder in RegionRecorder.cs, which the Windows capture loop uses (see README.md):
//   - The reference is the region's current image. A frame is compared with it exactly, as (pixel | 0xFF000000), over
//     the frame's dirty rectangles only, and the new pixels are written into it.
//   - The first frame becomes the baseline and is compared over the whole region.
//   - Frames displayed before time zero only update the baseline: in video mode its image, and its time whenever a
//     pixel changed. Identical content keeps the time the baseline first appeared.
//   - Frames displayed at or after time zero are recorded as events, including frames whose pixels didn't change. In
//     video mode, the changed area of each rectangle is stored in the change buffer: all of an event's areas or none.
//     Once an event doesn't fit, nothing more is stored and the video ends there.
//   - The first frame at or after time zero, and every HSC_AUDIT_INTERVAL-th after it, is audited: the whole region is
//     compared, pixels that changed outside the dirty rectangles are counted, and the reference is brought back in sync.
//
// Plain C with no Apple dependencies, so it can be compiled and checked on any platform.

#ifndef HSC_REGION_H
#define HSC_REGION_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Trace modes. Keep in sync with MacScreenCapture.cs.
#define HSC_MODE_VIDEO       0
#define HSC_MODE_EVENTS      1

#define HSC_AUDIT_INTERVAL   60

// Most rectangles applied for one frame. A caller with more passes their bounding box instead.
#define HSC_MAX_RECTS        64

// A rectangle in region coordinates: pixels from the region's top-left corner.
typedef struct hsc_rect
{
	int32_t x;
	int32_t y;
	int32_t w;
	int32_t h;
} hsc_rect;

// A frame that touched the region at or after time zero: one of the clip's region events.
// Keep in sync with HscEvent in MacScreenCapture.cs.
typedef struct hsc_event
{
	int64_t present_ns;        // Display time, in the capture clock
	int32_t changed;           // A pixel changed
	int32_t changed_pixels;
	int32_t changed_x;
	int32_t changed_y;
	int32_t changed_w;
	int32_t changed_h;
	int32_t dirty_rects;
	int32_t dirty_x;
	int32_t dirty_y;
	int32_t dirty_w;
	int32_t dirty_h;
	int32_t metadata_missing;  // The dirty rectangles weren't reported, so the whole region was used
	int32_t in_video;          // The event's areas are in the change buffer
	int32_t process_us;        // Time the sample handler spent on the frame
	int32_t reserved;
} hsc_event;

// An area in the change buffer: the new pixels of a rectangle that changed in an event, w * h pixels packed row by
// row from offset. Keep in sync with HscDelta in MacScreenCapture.cs.
typedef struct hsc_delta
{
	int32_t event_index;
	int32_t x;
	int32_t y;
	int32_t w;
	int32_t h;
	int32_t reserved;
	int64_t offset;            // In pixels
} hsc_delta;

// The caller's buffers. They must stay valid until recording ends. Keep in sync with HscBuffers in MacScreenCapture.cs.
typedef struct hsc_buffers
{
	int32_t mode;
	int32_t width;             // Region size in pixels
	int32_t height;
	int32_t reserved;
	int32_t *reference;        // width * height pixels
	int32_t *baseline;         // width * height pixels (video mode)
	int32_t *changes;          // The change buffer (video mode)
	int64_t changes_capacity;  // In pixels
	hsc_delta *deltas;         // One record per stored area (video mode)
	int32_t deltas_capacity;
	int32_t events_capacity;
	hsc_event *events;
} hsc_buffers;

// What was recorded. Keep in sync with HscResult in MacScreenCapture.cs.
typedef struct hsc_result
{
	int32_t has_baseline;
	int32_t event_count;
	int64_t baseline_ns;           // When the baseline's content appeared
	int32_t overflow;              // The event slots ran out and later events were dropped
	int32_t video_overflow;        // The change buffer or its records ran out and the video ends early
	int64_t changes_used;          // Pixels stored in the change buffer
	int32_t delta_count;
	int32_t audit_frames;
	int64_t audit_mismatch_pixels;
} hsc_result;

typedef struct hsc_recorder
{
	hsc_buffers buffers;
	hsc_rect whole;
	int32_t has_baseline;
	int64_t baseline_ns;
	int32_t event_count;
	int32_t overflow;
	int32_t video_stopped;
	int32_t video_overflow;
	int64_t changes_used;
	int32_t delta_count;
	int32_t audit_candidates;
	int32_t audit_frames;
	int64_t audit_mismatch_pixels;
	hsc_rect areas[HSC_MAX_RECTS + 1];
} hsc_recorder;

// Checks that the buffers suit the mode. Returns 1 if they do.
int hsc_buffers_valid(const hsc_buffers *buffers);

void hsc_recorder_init(hsc_recorder *recorder, const hsc_buffers *buffers);

// The next frame has to be applied with the whole region: there's no baseline yet.
int hsc_recorder_needs_whole_region(const hsc_recorder *recorder);

// Whether a frame displayed at present_ns is due for an audit. Call it exactly once per frame, in display order,
// before applying the frame. origin_ns is time zero, or 0 while it is unset.
int hsc_recorder_should_audit(hsc_recorder *recorder, int64_t present_ns, int64_t origin_ns);

// Applies one frame that touched the region and returns the index of the event recorded for it, or -1.
//   source, pitch     The region's BGRA rows. Only the pixels in rects are read, or
//                     all of them for an audit or while there is no baseline.
//   rects             The frame's dirty rectangles, clipped to the region. At most HSC_MAX_RECTS.
int32_t hsc_recorder_apply(hsc_recorder *recorder, const uint8_t *source, size_t pitch,
						   const hsc_rect *rects, int32_t rect_count, int audit,
						   int64_t present_ns, int64_t origin_ns, int metadata_missing);

void hsc_recorder_set_process_us(hsc_recorder *recorder, int32_t event_index, int32_t process_us);

void hsc_recorder_get_result(const hsc_recorder *recorder, hsc_result *result);

// Clips a rectangle given by its edges to (0, 0, width, height), covering every pixel it touches. Returns 0 if the
// result is empty.
int hsc_rect_clip(double left, double top, double right, double bottom, int32_t width, int32_t height, hsc_rect *out);

// The bounding box of two rectangles. Empty rectangles are ignored.
hsc_rect hsc_rect_union(hsc_rect a, hsc_rect b);

#ifdef __cplusplus
}
#endif

#endif // HSC_REGION_H
