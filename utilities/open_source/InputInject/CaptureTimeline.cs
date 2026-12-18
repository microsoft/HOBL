// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

namespace InputInject
{
    /// <summary>
    /// Shared bookkeeping for one trace capture, used by both the Windows and macOS interop layers.
    /// </summary>
    /// <remarks>
    /// All tick values are in the platform capture clock, which is the same clock the compositor uses
    /// for frame present times: QPC (<see cref="System.Diagnostics.Stopwatch"/>) on Windows, and
    /// nanoseconds of CLOCK_UPTIME_RAW (mach time) on macOS. <see cref="TicksPerSecond"/> converts them.
    ///
    /// Time zero is the first injected input. The baseline is the region as it was at time zero. Frames that
    /// touch the region at or after time zero are recorded in order in <see cref="Events"/>.
    ///
    /// Pixel memory depends on <see cref="Mode"/>: video keeps the reference image, the baseline image and the
    /// changed areas (<see cref="Deltas"/>); events keeps only the reference image.
    /// </remarks>
    public sealed class CaptureTimeline
    {
        public const long Unset = long.MinValue;
        private const int MaxInputEvents = 8192;

        /// <summary>Most event slots a trace gets. Events beyond them are dropped and reported as an overflow.</summary>
        public const int MaxEventSlots = 1_000_000;

        private long _origin = Unset;
        private long _lastInput = Unset;
        private int _eventCount;
        private readonly string[] _eventNames = new string[MaxInputEvents];
        private readonly long[] _eventTicks = new long[MaxInputEvents];
        private long _stopTicks = long.MaxValue;
        private readonly ManualResetEventSlim _stopRequested = new(false);

        public CaptureTimeline(TraceMode mode, int width, int height, int maxEvents, long ticksPerSecond, long startTicks, int captureFps, bool prestarted, string platform, string captureApi)
        {
            if (width <= 0)
                throw new ArgumentOutOfRangeException(nameof(width));
            if (height <= 0)
                throw new ArgumentOutOfRangeException(nameof(height));
            if (maxEvents < 1)
                throw new ArgumentOutOfRangeException(nameof(maxEvents));
            if (ticksPerSecond <= 0)
                throw new ArgumentOutOfRangeException(nameof(ticksPerSecond));

            Mode = mode;
            Width = width;
            Height = height;
            PixelsPerFrame = checked(width * height);
            MaxEvents = maxEvents;
            TicksPerSecond = ticksPerSecond;
            StartTicks = startTicks;
            CaptureFps = captureFps;
            Prestarted = prestarted;
            Platform = platform;
            CaptureApi = captureApi;

            // Allocate up front, before the input, so nothing is allocated while frames are arriving. The change
            // buffer is the exception: it allocates chunks as changes need room.
            Events = new RegionEvent[maxEvents];
            Reference = new int[PixelsPerFrame];
            if (mode == TraceMode.Video)
            {
                Baseline = new int[PixelsPerFrame];
                Deltas = new DeltaStore(PixelsPerFrame, maxEvents);
            }
        }

        public TraceMode Mode { get; }
        public int Width { get; }
        public int Height { get; }
        public int PixelsPerFrame { get; }
        public int MaxEvents { get; }
        public long TicksPerSecond { get; }
        public long StartTicks { get; }
        public int CaptureFps { get; }
        public bool Prestarted { get; }
        public string Platform { get; }
        public string CaptureApi { get; }

        // Events at or after time zero, in present order.
        public RegionEvent[] Events { get; }
        // The region's current image.
        public int[] Reference { get; }
        // The region's image at time zero (video mode).
        public int[]? Baseline { get; }
        // The changed areas of each changed event (video mode).
        public DeltaStore? Deltas { get; }

        // Filled in when recording completes.
        public bool HasBaseline { get; private set; }
        // When the baseline's content appeared, in capture clock ticks.
        public long BaselineTicks { get; private set; }
        public int EventCount { get; private set; }
        public bool Overflow { get; private set; }
        public int MergedPresents { get; private set; }
        public int AuditFrames { get; private set; }
        public long AuditMismatchPixels { get; private set; }

        // Set by the platform layer.
        public long PrivateBytesAtEnd { get; set; }
        public bool? DesktopImageInSystemMemory { get; set; }

        /// <summary>Bytes of pixel buffers currently allocated for the trace.</summary>
        public long PixelBufferBytes => ((long)Reference.Length + (Baseline?.Length ?? 0)) * sizeof(int) + (Deltas?.AllocatedBytes ?? 0);

        public long Origin => Interlocked.Read(ref _origin);
        public bool HasOrigin => Origin != Unset;
        public long LastInputTicks => Interlocked.Read(ref _lastInput);

        /// <summary>
        /// Records an injected input event. The first one becomes time zero.
        /// Call immediately before the event is posted. Lock-free and safe from any thread.
        /// </summary>
        public void MarkInput(string name, long ticks)
        {
            Interlocked.CompareExchange(ref _origin, ticks, Unset);
            Interlocked.Exchange(ref _lastInput, ticks);

            int index = Interlocked.Increment(ref _eventCount) - 1;
            if (index < MaxInputEvents)
            {
                _eventNames[index] = name;
                _eventTicks[index] = ticks;
            }
        }

        public long MsToTicks(long ms) => checked(ms * TicksPerSecond / 1000);

        public double TicksToMs(long ticks) => ticks * 1000.0 / TicksPerSecond;

        /// <summary>
        /// Ends the capture window early, at <paramref name="ticks"/>: when the next trace starts, or StopCapture or
        /// ClearCaptures is called. The earliest request wins. Safe from any thread.
        /// </summary>
        public void RequestStop(long ticks)
        {
            long current = Interlocked.Read(ref _stopTicks);
            while (ticks < current)
            {
                long seen = Interlocked.CompareExchange(ref _stopTicks, ticks, current);
                if (seen == current)
                {
                    break;
                }
                current = seen;
            }
            _stopRequested.Set();
        }

        /// <summary>
        /// Blocks until the capture window ends: at <paramref name="endTicks"/>, or earlier at a
        /// <see cref="RequestStop"/>. Returns when the window ended, in capture-clock ticks.
        /// </summary>
        /// <param name="now">Reads the capture clock.</param>
        public long WaitForWindowEnd(long endTicks, Func<long> now)
        {
            while (!_stopRequested.IsSet)
            {
                long remainingTicks = endTicks - now();
                if (remainingTicks <= 0)
                {
                    break;
                }
                _stopRequested.Wait(TimeSpan.FromSeconds((double)remainingTicks / TicksPerSecond));
            }
            return Math.Min(endTicks, Interlocked.Read(ref _stopTicks));
        }

        public void SetRecorded(bool hasBaseline, long baselineTicks, int eventCount, bool overflow, int mergedPresents, int auditFrames, long auditMismatchPixels)
        {
            if (eventCount < 0 || eventCount > MaxEvents)
                throw new ArgumentOutOfRangeException(nameof(eventCount));

            HasBaseline = hasBaseline;
            BaselineTicks = baselineTicks;
            EventCount = eventCount;
            Overflow = overflow;
            MergedPresents = mergedPresents;
            AuditFrames = auditFrames;
            AuditMismatchPixels = auditMismatchPixels;
        }

        /// <summary>
        /// Builds the clip once recording has completed. Event and frame times are measured from time zero. In
        /// video mode the video frames are the baseline followed by each changed event stored in the change buffer,
        /// and each is placed on the constant <paramref name="framerate"/> grid by monotonic slot assignment, so no
        /// video frame is ever dropped from the video.
        /// </summary>
        public PerfClip BuildClip(string outputDir, int framerate, long endTicks)
        {
            int fps = Math.Max(1, framerate);
            long origin = Origin;
            if (origin == Unset)
            {
                origin = StartTicks;
            }

            // Events presented after the window (while capture was being stopped) aren't part of the clip.
            // If any were recorded, every event inside the window was kept, so an overflow lost nothing.
            int regionEventCount = EventCount;
            bool overflow = Overflow;
            while (regionEventCount > 0 && Events[regionEventCount - 1].PresentTicks > endTicks)
            {
                regionEventCount--;
                overflow = false;
            }

            RegionEvent[] events = new RegionEvent[regionEventCount];
            Array.Copy(Events, events, regionEventCount);
            double[] eventTimestampsMs = new double[regionEventCount];
            List<int> videoEvents = new List<int>();
            int changedEvents = 0;
            bool videoIncomplete = false;
            for (int i = 0; i < regionEventCount; i++)
            {
                eventTimestampsMs[i] = TicksToMs(events[i].PresentTicks - origin);
                if (events[i].Changed)
                {
                    changedEvents++;
                    videoIncomplete |= !events[i].InVideo;
                }
                if (events[i].InVideo)
                {
                    videoEvents.Add(i);
                }
            }

            // As with the event slots, the change buffer only overflowed for this clip if it lost a change inside the window.
            bool videoOverflow = (Deltas?.Overflow ?? false) && videoIncomplete;

            // Video frame 0 is the baseline; frame i is the i-th event stored in the video.
            int frameCount = (Mode == TraceMode.Video && HasBaseline) ? 1 + videoEvents.Count : 0;
            long[] frameTicks = new long[frameCount];
            if (frameCount > 0)
            {
                frameTicks[0] = BaselineTicks;
                for (int i = 1; i < frameCount; i++)
                {
                    frameTicks[i] = events[videoEvents[i - 1]].PresentTicks;
                }
            }

            int[] repeatFrame = new int[frameCount];

            if (frameCount > 0)
            {
                // Frame 0 (the baseline) is pinned at time zero, slot 0.
                long[] slots = new long[frameCount];
                for (int i = 1; i < frameCount; i++)
                {
                    double t = Math.Max(0.0, TicksToMs(frameTicks[i] - origin));
                    long slot = (long)Math.Round(t * fps / 1000.0, MidpointRounding.AwayFromZero);
                    slots[i] = Math.Max(slot, slots[i - 1] + 1);
                }

                double durationMs = Math.Max(0.0, TicksToMs(endTicks - origin));
                long endSlot = (long)Math.Round(durationMs * fps / 1000.0, MidpointRounding.AwayFromZero);
                endSlot = Math.Max(endSlot, slots[frameCount - 1] + 1);

                for (int i = 0; i < frameCount; i++)
                {
                    long nextSlot = (i + 1 < frameCount) ? slots[i + 1] : endSlot;
                    repeatFrame[i] = (int)Math.Min(int.MaxValue, nextSlot - slots[i] - 1);
                }
            }

            double baselineAgeMs = HasBaseline ? Math.Max(0.0, TicksToMs(origin - BaselineTicks)) : 0;

            int eventCount = Math.Min(Volatile.Read(ref _eventCount), MaxInputEvents);
            PerfInputEvent[] inputEvents = new PerfInputEvent[eventCount];
            for (int i = 0; i < eventCount; i++)
            {
                inputEvents[i] = new PerfInputEvent
                {
                    Name = _eventNames[i] ?? string.Empty,
                    TimestampMs = TicksToMs(_eventTicks[i] - origin)
                };
            }

            // Release unused change-buffer space to minimize the memory held until the clip is written.
            Deltas?.TrimExcess();

            return new PerfClip
            {
                Mode = Mode,
                Width = Width,
                Height = Height,
                Framerate = fps,
                OutputDir = outputDir,
                Events = events,
                EventTimestampsMs = eventTimestampsMs,
                WindowEndMs = TicksToMs(endTicks - origin),
                NumFrames = frameCount,
                RepeatFrame = repeatFrame,
                VideoEvents = videoEvents.ToArray(),
                Baseline = frameCount > 0 ? Baseline : null,
                Deltas = frameCount > 0 ? Deltas : null,
                InputEvents = inputEvents,
                Platform = Platform,
                CaptureApi = CaptureApi,
                Prestarted = Prestarted,
                CaptureFps = CaptureFps,
                Overflow = overflow,
                MergedPresents = MergedPresents,
                BaselineAgeMs = baselineAgeMs,
                ChangedEvents = changedEvents,
                AuditFrames = AuditFrames,
                AuditMismatchPixels = AuditMismatchPixels,
                VideoOverflow = videoOverflow,
                DeltaBytes = Deltas?.StoredBytes ?? 0,
                PrivateBytesAtEnd = PrivateBytesAtEnd,
                DesktopImageInSystemMemory = DesktopImageInSystemMemory,
                UniqueFrames = HasBaseline ? 1 + changedEvents : 0
            };
        }

        /// <summary>
        /// Rounds the capture region down to even dimensions to simplify encoding.
        /// </summary>
        public static (int Width, int Height) NormalizeRegion(long w, long h)
        {
            long width = w - (w % 2);
            long height = h - (h % 2);
            if (width <= 0 || height <= 0 || width > int.MaxValue || height > int.MaxValue)
            {
                throw new ArgumentOutOfRangeException(nameof(w), $"Capture region must be at least 2x2. Requested: {w}x{h}");
            }
            return ((int)width, (int)height);
        }

        /// <summary>
        /// Number of event slots needed to cover <paramref name="durationMs"/> at the maximum delivery rate,
        /// with 10% headroom for present jitter, plus a few spare slots. At most <see cref="MaxEventSlots"/>.
        /// </summary>
        public static int ComputeMaxEvents(long durationMs, int captureFps)
        {
            long maxEvents = (Math.Max(0L, durationMs) * Math.Max(1, captureFps) * 11 + 9999) / 10000 + 4;
            return (int)Math.Min(maxEvents, MaxEventSlots);
        }
    }
}
