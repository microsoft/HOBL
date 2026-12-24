// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

#include "hsc_region.h"

#include <math.h>
#include <string.h>

// The managed mirrors in MacScreenCapture.cs rely on these layouts.
_Static_assert(sizeof(hsc_event) == 72, "hsc_event layout changed; update HscEvent in MacScreenCapture.cs");
_Static_assert(sizeof(hsc_delta) == 32, "hsc_delta layout changed; update HscDelta in MacScreenCapture.cs");
_Static_assert(sizeof(hsc_buffers) == 72, "hsc_buffers layout changed; update HscBuffers in MacScreenCapture.cs");
_Static_assert(sizeof(hsc_result) == 48, "hsc_result layout changed; update HscResult in MacScreenCapture.cs");

#define HSC_OPAQUE 0xFF000000u

static int hsc_at_or_after_origin(int64_t present_ns, int64_t origin_ns)
{
	return origin_ns != 0 && present_ns >= origin_ns;
}

static int hsc_rect_empty(hsc_rect rect)
{
	return rect.w <= 0 || rect.h <= 0;
}

hsc_rect hsc_rect_union(hsc_rect a, hsc_rect b)
{
	if (hsc_rect_empty(b))
	{
		return a;
	}
	if (hsc_rect_empty(a))
	{
		return b;
	}

	hsc_rect result;
	result.x = a.x < b.x ? a.x : b.x;
	result.y = a.y < b.y ? a.y : b.y;
	int32_t right = (a.x + a.w) > (b.x + b.w) ? (a.x + a.w) : (b.x + b.w);
	int32_t bottom = (a.y + a.h) > (b.y + b.h) ? (a.y + a.h) : (b.y + b.h);
	result.w = right - result.x;
	result.h = bottom - result.y;
	return result;
}

int hsc_rect_clip(double left, double top, double right, double bottom, int32_t width, int32_t height, hsc_rect *out)
{
	double clippedLeft = floor(left);
	double clippedTop = floor(top);
	double clippedRight = ceil(right);
	double clippedBottom = ceil(bottom);
	if (clippedLeft < 0)
	{
		clippedLeft = 0;
	}
	if (clippedTop < 0)
	{
		clippedTop = 0;
	}
	if (clippedRight > width)
	{
		clippedRight = width;
	}
	if (clippedBottom > height)
	{
		clippedBottom = height;
	}
	if (!(clippedRight > clippedLeft) || !(clippedBottom > clippedTop))
	{
		return 0;
	}

	out->x = (int32_t)clippedLeft;
	out->y = (int32_t)clippedTop;
	out->w = (int32_t)(clippedRight - clippedLeft);
	out->h = (int32_t)(clippedBottom - clippedTop);
	return 1;
}

int hsc_buffers_valid(const hsc_buffers *buffers)
{
	if (buffers == NULL || buffers->width <= 0 || buffers->height <= 0 || buffers->events == NULL || buffers->events_capacity < 1)
	{
		return 0;
	}

	switch (buffers->mode)
	{
		case HSC_MODE_VIDEO:
			return buffers->reference != NULL && buffers->baseline != NULL && buffers->changes != NULL
				&& buffers->changes_capacity > 0 && buffers->deltas != NULL && buffers->deltas_capacity > 0;
		case HSC_MODE_EVENTS:
			return buffers->reference != NULL;
		default:
			return 0;
	}
}

void hsc_recorder_init(hsc_recorder *recorder, const hsc_buffers *buffers)
{
	memset(recorder, 0, sizeof(*recorder));
	recorder->buffers = *buffers;
	recorder->whole.w = buffers->width;
	recorder->whole.h = buffers->height;
}

int hsc_recorder_needs_whole_region(const hsc_recorder *recorder)
{
	return !recorder->has_baseline;
}

int hsc_recorder_should_audit(hsc_recorder *recorder, int64_t present_ns, int64_t origin_ns)
{
	if (!recorder->has_baseline || recorder->overflow || !hsc_at_or_after_origin(present_ns, origin_ns))
	{
		return 0;
	}
	return (recorder->audit_candidates++ % HSC_AUDIT_INTERVAL) == 0;
}

// Compares one rectangle of the source with the reference, writes the pixels that differ into the reference (and into
// also, if not NULL), and returns how many differed and their bounding box.
static int64_t hsc_compare_update(hsc_recorder *recorder, const uint8_t *source, size_t pitch, hsc_rect rect,
								  int32_t *also, hsc_rect *box)
{
	size_t width = (size_t)recorder->buffers.width;
	int64_t count = 0;
	int32_t minX = INT32_MAX;
	int32_t minY = -1;
	int32_t maxX = -1;
	int32_t maxY = -1;

	for (int32_t row = rect.y; row < rect.y + rect.h; row++)
	{
		const uint32_t *src = (const uint32_t *)(source + (size_t)row * pitch) + rect.x;
		uint32_t *reference = (uint32_t *)recorder->buffers.reference + (size_t)row * width + (size_t)rect.x;
		uint32_t *alsoRow = also != NULL ? (uint32_t *)also + (size_t)row * width + (size_t)rect.x : NULL;
		int32_t first = -1;
		int32_t last = -1;

		for (int32_t column = 0; column < rect.w; column++)
		{
			// Skip runs of four unchanged pixels quickly.
			if (column + 4 <= rect.w
				&& (((src[column] | HSC_OPAQUE) ^ reference[column]) | ((src[column + 1] | HSC_OPAQUE) ^ reference[column + 1])
					| ((src[column + 2] | HSC_OPAQUE) ^ reference[column + 2]) | ((src[column + 3] | HSC_OPAQUE) ^ reference[column + 3])) == 0)
			{
				column += 3;
				continue;
			}

			uint32_t value = src[column] | HSC_OPAQUE;
			if (value != reference[column])
			{
				reference[column] = value;
				if (alsoRow != NULL)
				{
					alsoRow[column] = value;
				}
				if (first < 0)
				{
					first = column;
				}
				last = column;
				count++;
			}
		}

		if (first >= 0)
		{
			if (rect.x + first < minX)
			{
				minX = rect.x + first;
			}
			if (rect.x + last > maxX)
			{
				maxX = rect.x + last;
			}
			if (minY < 0)
			{
				minY = row;
			}
			maxY = row;
		}
	}

	if (count > 0)
	{
		box->x = minX;
		box->y = minY;
		box->w = maxX - minX + 1;
		box->h = maxY - minY + 1;
	}
	else
	{
		memset(box, 0, sizeof(*box));
	}
	return count;
}

// Stores all of an event's changed areas in the change buffer, copied from the reference, or none of them.
static int hsc_store_areas(hsc_recorder *recorder, int32_t eventIndex, int32_t areaCount)
{
	hsc_buffers *buffers = &recorder->buffers;
	int64_t pixels = 0;
	for (int32_t i = 0; i < areaCount; i++)
	{
		pixels += (int64_t)recorder->areas[i].w * recorder->areas[i].h;
	}
	if (pixels > buffers->changes_capacity - recorder->changes_used || areaCount > buffers->deltas_capacity - recorder->delta_count)
	{
		return 0;
	}

	size_t width = (size_t)buffers->width;
	for (int32_t i = 0; i < areaCount; i++)
	{
		hsc_rect area = recorder->areas[i];
		hsc_delta *delta = &buffers->deltas[recorder->delta_count++];
		delta->event_index = eventIndex;
		delta->x = area.x;
		delta->y = area.y;
		delta->w = area.w;
		delta->h = area.h;
		delta->reserved = 0;
		delta->offset = recorder->changes_used;

		int32_t *destination = buffers->changes + recorder->changes_used;
		for (int32_t row = 0; row < area.h; row++)
		{
			memcpy(destination + (size_t)row * (size_t)area.w,
				   buffers->reference + (size_t)(area.y + row) * width + (size_t)area.x,
				   (size_t)area.w * sizeof(int32_t));
		}
		recorder->changes_used += (int64_t)area.w * area.h;
	}
	return 1;
}

int32_t hsc_recorder_apply(hsc_recorder *recorder, const uint8_t *source, size_t pitch,
						   const hsc_rect *rects, int32_t rect_count, int audit,
						   int64_t present_ns, int64_t origin_ns, int metadata_missing)
{
	if (rects == NULL || rect_count <= 0 || rect_count > HSC_MAX_RECTS)
	{
		return -1;
	}

	if (source == NULL)
	{
		return -1;
	}

	hsc_rect box;
	if (!recorder->has_baseline)
	{
		// The first frame becomes the baseline, compared over the whole region.
		hsc_compare_update(recorder, source, pitch, recorder->whole, recorder->buffers.baseline, &box);
		recorder->baseline_ns = present_ns;
		recorder->has_baseline = 1;
		return -1;
	}

	// Anything displayed before time zero only updates the baseline. The comparison uses the display time, not the
	// arrival time, so a late-delivered pre-input frame can't leak in.
	if (!hsc_at_or_after_origin(present_ns, origin_ns))
	{
		int changed = 0;
		for (int32_t i = 0; i < rect_count; i++)
		{
			if (hsc_compare_update(recorder, source, pitch, rects[i], recorder->buffers.baseline, &box) > 0)
			{
				changed = 1;
			}
		}

		// Identical content keeps the time the baseline first appeared.
		if (changed)
		{
			recorder->baseline_ns = present_ns;
		}
		return -1;
	}

	if (recorder->overflow)
	{
		return -1;
	}
	if (recorder->event_count >= recorder->buffers.events_capacity)
	{
		recorder->overflow = 1;
		recorder->video_stopped = 1;
		return -1;
	}

	hsc_event *event = &recorder->buffers.events[recorder->event_count];
	memset(event, 0, sizeof(*event));
	event->present_ns = present_ns;
	event->dirty_rects = rect_count;
	hsc_rect dirty = rects[0];
	for (int32_t i = 1; i < rect_count; i++)
	{
		dirty = hsc_rect_union(dirty, rects[i]);
	}
	event->dirty_x = dirty.x;
	event->dirty_y = dirty.y;
	event->dirty_w = dirty.w;
	event->dirty_h = dirty.h;
	event->metadata_missing = metadata_missing ? 1 : 0;

	int64_t changedPixels = 0;
	int32_t areaCount = 0;
	hsc_rect bounds = { 0, 0, 0, 0 };
	for (int32_t i = 0; i < rect_count; i++)
	{
		int64_t count = hsc_compare_update(recorder, source, pitch, rects[i], NULL, &box);
		if (count > 0)
		{
			changedPixels += count;
			bounds = hsc_rect_union(bounds, box);
			recorder->areas[areaCount++] = box;
		}
	}

	if (audit)
	{
		// The rectangles are in sync now, so anything that still differs is outside them. Bring the reference
		// back in sync and count it as a change.
		int64_t mismatch = hsc_compare_update(recorder, source, pitch, recorder->whole, NULL, &box);
		recorder->audit_frames++;
		recorder->audit_mismatch_pixels += mismatch;
		if (mismatch > 0)
		{
			changedPixels += mismatch;
			bounds = hsc_rect_union(bounds, box);
			recorder->areas[areaCount++] = box;
		}
	}

	event->changed = changedPixels > 0;
	event->changed_pixels = (int32_t)changedPixels;
	event->changed_x = bounds.x;
	event->changed_y = bounds.y;
	event->changed_w = bounds.w;
	event->changed_h = bounds.h;

	if (recorder->buffers.mode == HSC_MODE_VIDEO && event->changed && !recorder->video_stopped)
	{
		if (hsc_store_areas(recorder, recorder->event_count, areaCount))
		{
			event->in_video = 1;
		}
		else
		{
			recorder->video_stopped = 1;
			recorder->video_overflow = 1;
		}
	}

	return recorder->event_count++;
}

void hsc_recorder_set_process_us(hsc_recorder *recorder, int32_t event_index, int32_t process_us)
{
	if (event_index >= 0 && event_index < recorder->event_count)
	{
		recorder->buffers.events[event_index].process_us = process_us;
	}
}

void hsc_recorder_get_result(const hsc_recorder *recorder, hsc_result *result)
{
	memset(result, 0, sizeof(*result));
	result->has_baseline = recorder->has_baseline;
	result->event_count = recorder->event_count;
	result->baseline_ns = recorder->baseline_ns;
	result->overflow = recorder->overflow;
	result->video_overflow = recorder->video_overflow;
	result->changes_used = recorder->changes_used;
	result->delta_count = recorder->delta_count;
	result->audit_frames = recorder->audit_frames;
	result->audit_mismatch_pixels = recorder->audit_mismatch_pixels;
}
