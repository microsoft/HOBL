// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

namespace InputInject
{
    /// <summary>
    /// An input event injected while a trace was recording, relative to the trace's time zero.
    /// </summary>
    public sealed class PerfInputEvent
    {
        public required string Name { get; init; }
        public required double TimestampMs { get; init; }
    }

    /// <summary>
    /// A recorded trace clip: the region events relative to the injected input and, in video mode, what is needed to
    /// rebuild a constant-frame-rate video.
    /// </summary>
    public sealed class PerfClip
    {
        public required TraceMode Mode { get; init; }
        public required int Width { get; init; }
        public required int Height { get; init; }
        public required int Framerate { get; init; }
        // The clip name (its traceId), used as the name of its files: <OutputDir>.json and, in video mode, <OutputDir>.mp4.
        public required string OutputDir { get; init; }

        // Frames that touched the region at or after time zero, and their present/display times relative to time zero.
        public RegionEvent[] Events { get; init; } = Array.Empty<RegionEvent>();
        public double[] EventTimestampsMs { get; init; } = Array.Empty<double>();
        // End of the capture window, relative to time zero.
        public double WindowEndMs { get; init; }

        // Video (video mode only). Frame 0 is the baseline and frame i is Events[VideoEvents[i - 1]], rebuilt by
        // replaying Deltas over Baseline. NumFrames is 0 in the other modes.
        public int NumFrames { get; init; }
        public int[] RepeatFrame { get; init; } = Array.Empty<int>();
        public int[] VideoEvents { get; init; } = Array.Empty<int>();
        public int[]? Baseline { get; init; }
        public DeltaStore? Deltas { get; init; }

        public PerfInputEvent[] InputEvents { get; init; } = Array.Empty<PerfInputEvent>();

        public string Platform { get; init; } = string.Empty;
        public string CaptureApi { get; init; } = string.Empty;
        public bool Prestarted { get; init; }
        public int CaptureFps { get; init; }
        // The event slots filled up and later events were dropped.
        public bool Overflow { get; init; }
        public int MergedPresents { get; init; }
        public double BaselineAgeMs { get; init; }
        public int ChangedEvents { get; init; }
        public int AuditFrames { get; init; }
        public long AuditMismatchPixels { get; init; }
        // The change buffer ran out of room before the end of the window, so the video stops at the last event stored
        // whole. Events are still complete.
        public bool VideoOverflow { get; init; }
        public long DeltaBytes { get; init; }
        public long PrivateBytesAtEnd { get; init; }
        // Windows only.
        public bool? DesktopImageInSystemMemory { get; init; }
        // Unique frames including the baseline: 1 + the changed events, or 0 if no frame arrived.
        public int UniqueFrames { get; init; }
    }
}
