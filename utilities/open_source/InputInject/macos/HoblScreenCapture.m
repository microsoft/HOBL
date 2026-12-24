// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

#import "HoblScreenCapture.h"

#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include <mach/mach_time.h>
#include <stdarg.h>
#include <string.h>
#include <time.h>

static const int64_t HSCContentTimeoutMs = 5000;
static const int64_t HSCStopTimeoutMs = 2000;

// Frames whose dirty rectangles are logged, to confirm the coordinate space ScreenCaptureKit reports them in.
static const int32_t HSCLoggedFrames = 5;

static __thread char g_lastError[1024];

static void HSCClearError(void)
{
	g_lastError[0] = '\0';
}

static int32_t HSCFail(int32_t code, NSString *format, ...) NS_FORMAT_FUNCTION(2, 3);
static int32_t HSCFail(int32_t code, NSString *format, ...)
{
	va_list args;
	va_start(args, format);
	NSString *message = [[NSString alloc] initWithFormat:format arguments:args];
	va_end(args);

	const char *utf8 = message.UTF8String;
	strlcpy(g_lastError, utf8 != NULL ? utf8 : "unknown error", sizeof(g_lastError));
	return code;
}

static uint64_t HSCMachToNs(uint64_t machTime)
{
	static mach_timebase_info_data_t timebase;
	static dispatch_once_t once;
	dispatch_once(&once, ^{
		mach_timebase_info(&timebase);
	});
	return (uint64_t)(((__uint128_t)machTime * timebase.numer) / timebase.denom);
}

static dispatch_time_t HSCTimeUntil(uint64_t deadlineNs)
{
	uint64_t now = hsc_now_ns();
	int64_t remaining = deadlineNs > now ? (int64_t)(deadlineNs - now) : 0;
	return dispatch_time(DISPATCH_TIME_NOW, remaining);
}

// Clips a frame's dirty rectangles to the region. They are taken to be in output pixels with a top-left origin, like
// the pixel buffer; the first frames are logged to confirm it. More than HSC_MAX_RECTS rectangles are replaced by
// their bounding box. Returns the number of rectangles, 0 if none touches the region, or -1 if none could be read.
static int32_t HSCCollectRects(NSArray *dirtyRects, int32_t width, int32_t height, hsc_rect *rects)
{
	int32_t count = 0;
	int32_t readable = 0;
	BOOL tooMany = NO;
	hsc_rect bounds = { 0, 0, 0, 0 };
	for (id item in dirtyRects)
	{
		CGRect rect;
		if (![item isKindOfClass:[NSDictionary class]] || !CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)item, &rect))
		{
			continue;
		}
		readable++;

		hsc_rect clipped;
		if (!hsc_rect_clip(CGRectGetMinX(rect), CGRectGetMinY(rect), CGRectGetMaxX(rect), CGRectGetMaxY(rect), width, height, &clipped))
		{
			continue;
		}
		bounds = hsc_rect_union(bounds, clipped);
		if (count < HSC_MAX_RECTS)
		{
			rects[count++] = clipped;
		}
		else
		{
			tooMany = YES;
		}
	}

	if (dirtyRects.count > 0 && readable == 0)
	{
		return -1;
	}
	if (tooMany)
	{
		rects[0] = bounds;
		count = 1;
	}
	return count;
}

@interface HSCSession : NSObject <SCStreamOutput, SCStreamDelegate>
- (instancetype)initWithFilter:(SCContentFilter *)filter
				 configuration:(SCStreamConfiguration *)configuration
					  outWidth:(int32_t)outWidth
					 outHeight:(int32_t)outHeight;
- (int32_t)beginWithBuffers:(const hsc_buffers *)buffers
				  timeoutMs:(int32_t)timeoutMs;
- (uint64_t)markInput;
- (int32_t)endWithTimeoutMs:(int64_t)timeoutMs result:(hsc_result *)result;
@end

@implementation HSCSession
{
	SCContentFilter *_filter;
	SCStreamConfiguration *_configuration;
	SCStream *_stream;
	dispatch_queue_t _sampleQueue;
	int32_t _outWidth;
	int32_t _outHeight;

	// Recording state. Only touched on _sampleQueue, either by the sample handler or via dispatch_sync.
	BOOL _recording;
	hsc_recorder _recorder;
	dispatch_semaphore_t _baselineSemaphore;
	int32_t _loggedFrames;
	int64_t _skippedFrames;

	// Time zero in ns, or 0 while unset. Read and written with __atomic builtins from any thread.
	uint64_t _originNs;

	// Set by the delegate if the stream stops on its own. Guarded by @synchronized (self).
	NSString *_streamError;
}

- (instancetype)initWithFilter:(SCContentFilter *)filter
				 configuration:(SCStreamConfiguration *)configuration
					  outWidth:(int32_t)outWidth
					 outHeight:(int32_t)outHeight
{
	self = [super init];
	if (self != nil)
	{
		_filter = filter;
		_configuration = configuration;
		_outWidth = outWidth;
		_outHeight = outHeight;

		// Timestamps come from the compositor, so handler latency doesn't affect timing. The queue
		// only needs to keep up with the copy, which is just the trace region.
		dispatch_queue_attr_t attributes = dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_USER_INITIATED, 0);
		_sampleQueue = dispatch_queue_create("com.microsoft.hobl.inputinject.capture", attributes);
	}
	return self;
}

- (int32_t)beginWithBuffers:(const hsc_buffers *)buffers
				  timeoutMs:(int32_t)timeoutMs
{
	if (_stream != nil)
	{
		return HSCFail(HSC_E_STATE, @"The capture session has already been started.");
	}

	if (!hsc_buffers_valid(buffers) || buffers->width != _outWidth || buffers->height != _outHeight)
	{
		return HSCFail(HSC_E_INVALID_ARG, @"Invalid capture buffers for mode %d, %d x %d (expected %d x %d).",
					   buffers != NULL ? buffers->mode : -1, buffers != NULL ? buffers->width : 0,
					   buffers != NULL ? buffers->height : 0, _outWidth, _outHeight);
	}

	uint64_t deadlineNs = hsc_now_ns() + (uint64_t)MAX(timeoutMs, 0) * NSEC_PER_MSEC;
	dispatch_semaphore_t baseline = dispatch_semaphore_create(0);
	hsc_buffers recordInto = *buffers;

	__atomic_store_n(&_originNs, 0, __ATOMIC_SEQ_CST);
	@synchronized (self)
	{
		_streamError = nil;
	}
	dispatch_sync(_sampleQueue, ^{
		hsc_recorder_init(&self->_recorder, &recordInto);
		self->_baselineSemaphore = baseline;
		self->_loggedFrames = 0;
		self->_skippedFrames = 0;
		self->_recording = YES;
	});

	SCStream *stream = [[SCStream alloc] initWithFilter:_filter configuration:_configuration delegate:self];
	NSError *addError = nil;
	if (![stream addStreamOutput:self type:SCStreamOutputTypeScreen sampleHandlerQueue:_sampleQueue error:&addError])
	{
		[self detachWithResult:NULL skippedFrames:NULL];
		return HSCFail(HSC_E_STREAM, @"Failed to add the stream output: %@", addError.localizedDescription);
	}

	__block NSError *startError = nil;
	dispatch_semaphore_t started = dispatch_semaphore_create(0);
	[stream startCaptureWithCompletionHandler:^(NSError *error) {
		startError = error;
		dispatch_semaphore_signal(started);
	}];

	if (dispatch_semaphore_wait(started, HSCTimeUntil(deadlineNs)) != 0)
	{
		_stream = stream;
		[self stopStreamWithTimeoutMs:HSCStopTimeoutMs];
		[self detachWithResult:NULL skippedFrames:NULL];
		return HSCFail(HSC_E_TIMEOUT, @"Timed out after %d ms waiting for the capture stream to start.", timeoutMs);
	}

	if (startError != nil)
	{
		[stream removeStreamOutput:self type:SCStreamOutputTypeScreen error:nil];
		[self detachWithResult:NULL skippedFrames:NULL];
		int32_t code = startError.code == SCStreamErrorUserDeclined ? HSC_E_NO_ACCESS : HSC_E_STREAM;
		return HSCFail(code, @"Failed to start the capture stream: %@ (%ld)", startError.localizedDescription, (long)startError.code);
	}

	_stream = stream;

	// ScreenCaptureKit delivers the current screen content as the first complete frame.
	if (dispatch_semaphore_wait(baseline, HSCTimeUntil(deadlineNs)) != 0)
	{
		[self stopStreamWithTimeoutMs:HSCStopTimeoutMs];
		[self detachWithResult:NULL skippedFrames:NULL];
		return HSCFail(HSC_E_TIMEOUT, @"Timed out after %d ms waiting for the first frame.", timeoutMs);
	}

	return HSC_OK;
}

- (uint64_t)markInput
{
	uint64_t now = hsc_now_ns();
	uint64_t expected = 0;
	__atomic_compare_exchange_n(&_originNs, &expected, now, false, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
	return now;
}

- (int32_t)endWithTimeoutMs:(int64_t)timeoutMs result:(hsc_result *)result
{
	[self stopStreamWithTimeoutMs:MAX(timeoutMs, 0)];

	hsc_result recorded;
	int64_t skippedFrames = 0;
	[self detachWithResult:&recorded skippedFrames:&skippedFrames];
	if (result != NULL)
	{
		*result = recorded;
	}

	NSString *streamError = nil;
	@synchronized (self)
	{
		streamError = _streamError;
	}
	if (streamError != nil)
	{
		HSCFail(HSC_E_STREAM, @"The capture stream stopped early: %@", streamError);
	}
	else if (skippedFrames > 0)
	{
		HSCFail(HSC_E_STREAM, @"%lld frames were skipped because their pixel buffer couldn't be read (unexpected size or format, or locking failed).", skippedFrames);
	}

	return recorded.event_count;
}

- (void)stopStreamWithTimeoutMs:(int64_t)timeoutMs
{
	SCStream *stream = _stream;
	_stream = nil;
	if (stream == nil)
	{
		return;
	}

	dispatch_semaphore_t stopped = dispatch_semaphore_create(0);
	[stream stopCaptureWithCompletionHandler:^(NSError *error) {
		if (error != nil)
		{
			NSLog(@"HoblScreenCapture: stopCapture reported: %@", error.localizedDescription);
		}
		dispatch_semaphore_signal(stopped);
	}];

	if (dispatch_semaphore_wait(stopped, dispatch_time(DISPATCH_TIME_NOW, timeoutMs * (int64_t)NSEC_PER_MSEC)) != 0)
	{
		NSLog(@"HoblScreenCapture: timed out after %lld ms waiting for the capture stream to stop.", timeoutMs);
	}

	[stream removeStreamOutput:self type:SCStreamOutputTypeScreen error:nil];
}

// Detaches the caller's buffers and returns what was recorded. Runs on the sample queue, so once it
// returns the sample handler is not running and will never touch the buffers again. Either pointer may be NULL.
- (void)detachWithResult:(hsc_result *)result skippedFrames:(int64_t *)skippedFrames
{
	__block hsc_result recorded;
	__block int64_t skipped = 0;
	dispatch_sync(_sampleQueue, ^{
		hsc_recorder_get_result(&self->_recorder, &recorded);
		skipped = self->_skippedFrames;
		self->_recording = NO;
		memset(&self->_recorder, 0, sizeof(self->_recorder));
		self->_baselineSemaphore = nil;
	});

	if (result != NULL)
	{
		*result = recorded;
	}
	if (skippedFrames != NULL)
	{
		*skippedFrames = skipped;
	}
}

// Logs the first frames' dirty rectangles with the output and pixel buffer sizes, to confirm which coordinate space
// ScreenCaptureKit reports them in when the capture is cropped with sourceRect.
- (void)logDirtyRects:(NSArray *)dirtyRects pixelBuffer:(CVPixelBufferRef)pixelBuffer
{
	if (_loggedFrames >= HSCLoggedFrames)
	{
		return;
	}
	_loggedFrames++;

	CGRect source = _configuration.sourceRect;
	NSLog(@"HoblScreenCapture: frame %d dirty rects %@ (output %d x %d, pixel buffer %zu x %zu, sourceRect %.1f,%.1f %.1f x %.1f)",
		  _loggedFrames, dirtyRects, _outWidth, _outHeight, CVPixelBufferGetWidth(pixelBuffer), CVPixelBufferGetHeight(pixelBuffer),
		  source.origin.x, source.origin.y, source.size.width, source.size.height);
}

- (void)stream:(SCStream *)stream didOutputSampleBuffer:(CMSampleBufferRef)sampleBuffer ofType:(SCStreamOutputType)type
{
	@autoreleasepool
	{
		if (type != SCStreamOutputTypeScreen || !_recording || !CMSampleBufferIsValid(sampleBuffer))
		{
			return;
		}
		uint64_t handlerStartNs = hsc_now_ns();

		CFArrayRef attachmentsArray = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, false);
		if (attachmentsArray == NULL || CFArrayGetCount(attachmentsArray) < 1)
		{
			return;
		}
		NSDictionary *attachments = (__bridge NSDictionary *)CFArrayGetValueAtIndex(attachmentsArray, 0);

		// Only complete frames carry new pixels. Idle frames mean nothing changed.
		NSNumber *status = attachments[SCStreamFrameInfoStatus];
		if (status == nil || status.integerValue != SCFrameStatusComplete)
		{
			return;
		}

		uint64_t displayNs;
		NSNumber *displayTime = attachments[SCStreamFrameInfoDisplayTime];
		if (displayTime != nil)
		{
			displayNs = HSCMachToNs(displayTime.unsignedLongLongValue);
		}
		else
		{
			CMTime presentationTime = CMSampleBufferGetPresentationTimeStamp(sampleBuffer);
			displayNs = CMTIME_IS_NUMERIC(presentationTime) ? HSCMachToNs(CMClockConvertHostTimeToSystemUnits(presentationTime)) : hsc_now_ns();
		}

		CVImageBufferRef imageBuffer = CMSampleBufferGetImageBuffer(sampleBuffer);
		if (imageBuffer == NULL || CFGetTypeID(imageBuffer) != CVPixelBufferGetTypeID())
		{
			return;
		}
		CVPixelBufferRef pixelBuffer = (CVPixelBufferRef)imageBuffer;

		// The rectangles to apply: the whole region for the baseline, otherwise the frame's dirty rectangles clipped
		// to the region. If they aren't reported, the whole region is used and the event is marked.
		NSArray *dirtyRects = attachments[SCStreamFrameInfoDirtyRects];
		[self logDirtyRects:dirtyRects pixelBuffer:pixelBuffer];
		hsc_rect rects[HSC_MAX_RECTS];
		int32_t rectCount = 0;
		int metadataMissing = 0;
		if (!hsc_recorder_needs_whole_region(&_recorder))
		{
			rectCount = [dirtyRects isKindOfClass:[NSArray class]] ? HSCCollectRects(dirtyRects, _outWidth, _outHeight, rects) : -1;
			if (rectCount == 0)
			{
				return; // The region didn't change
			}
			metadataMissing = rectCount < 0;
		}
		if (rectCount <= 0)
		{
			rects[0] = _recorder.whole;
			rectCount = 1;
		}

		// Anything displayed before time zero only updates the baseline. The comparison uses the display time, not
		// the arrival time, so a late-delivered pre-input frame can't leak in.
		int64_t origin = (int64_t)__atomic_load_n(&_originNs, __ATOMIC_ACQUIRE);
		int32_t hadBaseline = _recorder.has_baseline;
		if (CVPixelBufferGetPixelFormatType(pixelBuffer) != kCVPixelFormatType_32BGRA
			|| CVPixelBufferGetWidth(pixelBuffer) < (size_t)_outWidth || CVPixelBufferGetHeight(pixelBuffer) < (size_t)_outHeight
			|| CVPixelBufferLockBaseAddress(pixelBuffer, kCVPixelBufferLock_ReadOnly) != kCVReturnSuccess)
		{
			_skippedFrames++;
			return;
		}

		const uint8_t *base = (const uint8_t *)CVPixelBufferGetBaseAddress(pixelBuffer);
		if (base == NULL)
		{
			CVPixelBufferUnlockBaseAddress(pixelBuffer, kCVPixelBufferLock_ReadOnly);
			_skippedFrames++;
			return;
		}

		int audit = hsc_recorder_should_audit(&_recorder, (int64_t)displayNs, origin);
		int32_t eventIndex = hsc_recorder_apply(&_recorder, base, CVPixelBufferGetBytesPerRow(pixelBuffer), rects, rectCount, audit,
												(int64_t)displayNs, origin, metadataMissing);
		CVPixelBufferUnlockBaseAddress(pixelBuffer, kCVPixelBufferLock_ReadOnly);

		if (eventIndex >= 0)
		{
			uint64_t elapsedUs = (hsc_now_ns() - handlerStartNs) / NSEC_PER_USEC;
			hsc_recorder_set_process_us(&_recorder, eventIndex, (int32_t)MIN(elapsedUs, (uint64_t)INT32_MAX));
		}

		if (!hadBaseline && _recorder.has_baseline && _baselineSemaphore != nil)
		{
			dispatch_semaphore_signal(_baselineSemaphore);
		}
	}
}

- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error
{
	NSString *message = [NSString stringWithFormat:@"%@ (%ld)", error.localizedDescription, (long)error.code];
	NSLog(@"HoblScreenCapture: the capture stream stopped: %@", message);
	@synchronized (self)
	{
		_streamError = message;
	}
}

@end

static HSCSession *HSCFromHandle(hsc_session *session)
{
	return (__bridge HSCSession *)(void *)session;
}

int32_t hsc_preflight_access(void)
{
	return CGPreflightScreenCaptureAccess() ? 1 : 0;
}

uint64_t hsc_now_ns(void)
{
	return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}

int32_t hsc_create(uint32_t displayId, double x, double y, double w, double h,
				   int32_t outWidth, int32_t outHeight, int32_t maxFps, int32_t queueDepth,
				   hsc_session **outSession)
{
	@autoreleasepool
	{
		HSCClearError();
		if (outSession == NULL)
		{
			return HSCFail(HSC_E_INVALID_ARG, @"outSession is NULL.");
		}
		*outSession = NULL;

		if (w <= 0 || h <= 0 || outWidth <= 0 || outHeight <= 0 || maxFps <= 0)
		{
			return HSCFail(HSC_E_INVALID_ARG, @"Invalid capture region %.1f x %.1f -> %d x %d at %d fps.", w, h, outWidth, outHeight, maxFps);
		}

		if (NSClassFromString(@"SCStream") == nil)
		{
			return HSCFail(HSC_E_UNSUPPORTED_OS, @"ScreenCaptureKit is not available. macOS 12.3 or later is required.");
		}

		__block SCShareableContent *content = nil;
		__block NSError *contentError = nil;
		dispatch_semaphore_t listed = dispatch_semaphore_create(0);
		[SCShareableContent getShareableContentExcludingDesktopWindows:NO
												   onScreenWindowsOnly:YES
													 completionHandler:^(SCShareableContent *shareableContent, NSError *error) {
			content = shareableContent;
			contentError = error;
			dispatch_semaphore_signal(listed);
		}];

		if (dispatch_semaphore_wait(listed, dispatch_time(DISPATCH_TIME_NOW, HSCContentTimeoutMs * (int64_t)NSEC_PER_MSEC)) != 0)
		{
			return HSCFail(HSC_E_TIMEOUT, @"Timed out after %lld ms listing shareable content.", HSCContentTimeoutMs);
		}

		if (content == nil)
		{
			int32_t code = (contentError != nil && contentError.code == SCStreamErrorUserDeclined) ? HSC_E_NO_ACCESS : HSC_E_STREAM;
			return HSCFail(code, @"Failed to list shareable content: %@",
						   contentError != nil ? contentError.localizedDescription : @"no content was returned");
		}

		SCDisplay *display = nil;
		for (SCDisplay *candidate in content.displays)
		{
			if (candidate.displayID == displayId)
			{
				display = candidate;
				break;
			}
		}
		if (display == nil)
		{
			return HSCFail(HSC_E_NO_DISPLAY, @"Display %u is not available for capture.", displayId);
		}

		SCContentFilter *filter = [[SCContentFilter alloc] initWithDisplay:display excludingWindows:@[]];

		SCStreamConfiguration *configuration = [[SCStreamConfiguration alloc] init];
		configuration.sourceRect = CGRectMake(x, y, w, h);      // GPU crop to the trace region (points)
		configuration.width = (size_t)outWidth;                 // small output surfaces
		configuration.height = (size_t)outHeight;
		configuration.scalesToFit = YES;
		configuration.pixelFormat = kCVPixelFormatType_32BGRA;  // same byte layout as DXGI
		configuration.showsCursor = NO;                         // DXGI frames exclude the cursor too
		configuration.queueDepth = MIN(MAX(queueDepth, 3), 8);
		configuration.minimumFrameInterval = CMTimeMake(1, maxFps);
		if (@available(macOS 14.0, *))
		{
			configuration.captureResolution = SCCaptureResolutionNominal; // 1 pixel per point
		}

		HSCSession *session = [[HSCSession alloc] initWithFilter:filter configuration:configuration outWidth:outWidth outHeight:outHeight];
		*outSession = (hsc_session *)(__bridge_retained void *)session;
		return HSC_OK;
	}
}

int32_t hsc_begin(hsc_session *session, const hsc_buffers *buffers, int32_t timeoutMs)
{
	@autoreleasepool
	{
		HSCClearError();
		if (session == NULL)
		{
			return HSCFail(HSC_E_INVALID_ARG, @"session is NULL.");
		}
		return [HSCFromHandle(session) beginWithBuffers:buffers timeoutMs:timeoutMs];
	}
}

uint64_t hsc_mark_input(hsc_session *session)
{
	if (session == NULL)
	{
		return hsc_now_ns();
	}
	return [HSCFromHandle(session) markInput];
}

int32_t hsc_end(hsc_session *session, int32_t timeoutMs, hsc_result *result)
{
	@autoreleasepool
	{
		HSCClearError();
		if (result != NULL)
		{
			memset(result, 0, sizeof(*result));
		}
		if (session == NULL)
		{
			return HSCFail(HSC_E_INVALID_ARG, @"session is NULL.");
		}
		return [HSCFromHandle(session) endWithTimeoutMs:timeoutMs result:result];
	}
}

void hsc_destroy(hsc_session *session)
{
	if (session == NULL)
	{
		return;
	}

	@autoreleasepool
	{
		HSCSession *instance = (__bridge_transfer HSCSession *)(void *)session;
		[instance endWithTimeoutMs:HSCStopTimeoutMs result:NULL];
		instance = nil;
	}
}

int32_t hsc_struct_size(int32_t which)
{
	switch (which)
	{
		case 0:
			return (int32_t)sizeof(hsc_buffers);
		case 1:
			return (int32_t)sizeof(hsc_event);
		case 2:
			return (int32_t)sizeof(hsc_delta);
		case 3:
			return (int32_t)sizeof(hsc_result);
		default:
			return -1;
	}
}

int32_t hsc_last_error(hsc_session *session, char *buffer, int32_t bufferLength)
{
	(void)session;
	size_t length = strlen(g_lastError);
	if (buffer != NULL && bufferLength > 0)
	{
		strlcpy(buffer, g_lastError, (size_t)bufferLength);
	}
	return (int32_t)length;
}
