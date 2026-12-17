// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

#if MACOS
// using System.Drawing;
using System.Runtime.InteropServices;
using ObjCRuntime;
using System.Drawing;


namespace InputInject
{    
    [StructLayout(LayoutKind.Sequential)]
    public struct CGPOINT
    {
        public double x;
        public double y;
    }

    public class Interop
    {
        public const int VK_SHIFT = 0x38; // Shift key code
        public const int VK_CONTROL = 0x3B; // Control key code
        public const int VK_OPTION = 0x3A; // Option key code
        public const int VK_COMMAND = 0x37; // Command key code
        public const int VK_FUNCTION = 0x3F; // Function key code

        // public const int kCGEventFlagMaskShift = 0x00000001; // Shift key flag
        // public const int kCGEventFlagMaskControl = 0x00000002; // Control key flag
        // public const int kCGEventFlagMaskOption = 0x00000004; // Option key flag
        // public const int kCGEventFlagMaskCommand = 0x00000008; // Command key flag
        // public const int kCGEventFlagMaskSecondaryFn = 0x00000008; // Function key flag

        public const int kCGEventFlagMaskShift       = 0x00020000; // Shift key flag
        public const int kCGEventFlagMaskControl     = 0x00040000; // Control key flag
        public const int kCGEventFlagMaskAlternate   = 0x00080000; // Option key flag
        public const int kCGEventFlagMaskCommand     = 0x00100000; // Command key flag
        public const int kCGEventFlagMaskSecondaryFn = 0x00800000; // Function key flag

        private const int kCGEventLeftMouseDown = 1; // Define the constant for left mouse down event
        private const int kCGEventLeftMouseUp = 2; // Define the constant for left mouse up event
        private const int kCGEventRightMouseDown = 3; // Define the constant for right mouse down event
        private const int kCGEventRightMouseUp = 4; // Define the constant for right mouse up event
        private const int kCGEventMouseMoved = 5; // Define the constant for mouse moved event
        private const int kCGScrollEventUnitPixel = 0; // Define the constant for scroll event unit in pixels
        private const int kCGHIDEventTap = 0; // Define the constant for HID event tap

        public int[] Bits { get; private set; }
        protected GCHandle BitsHandle { get; private set; }
        public int ScreenWidth { get; private set; }
        public int ScreenHeight { get; private set; }
        public bool FirstTime { get; private set; }

        QOIEncoder Encoder { get; set; }
        CGPOINT point;
        public int VirtualScreenWidth { get; private set; }
        public int VirtualScreenHeight { get; private set; }
        Application _app;

        // Trace capture (see README.md). Clips stay in memory until WriteCapturesToDisk is called.
        private const int CaptureQueueDepth = 3;
        private const int CaptureStartTimeoutMs = 5000;
        private const int CaptureStopTimeoutMs = 2000;
        private const int MinCaptureFps = 120;

        public List<PerfClip> PerfClips { get; private set; } = new();
        private MacTrace? _activeTrace;     // Started before its action; takes the action's input stamps
        private MacTrace? _finishingTrace;  // Recording the rest of its window after its action returned

        public Interop(Application app)
        {
            // NSApplication.Init();
            _app = app;
            ScreenWidth = CGDisplayPixelsWide(CGMainDisplayID());
            ScreenHeight = CGDisplayPixelsHigh(CGMainDisplayID());
            var imagePtr = CGDisplayCreateImage(CGMainDisplayID());
            if (imagePtr == IntPtr.Zero)
            {
                throw new Exception("Failed to create CGImage.");
            }
            CGImage? image = Runtime.GetINativeObject<CGImage>(imagePtr, false); // Retain the CGImage reference
            if (image == null)
            {
                throw new Exception("Failed to retrieve CGImage from pointer.");
            }

            VirtualScreenWidth = (int)image.Width;
            VirtualScreenHeight = (int)image.Height;
            Console.WriteLine($"Screen resolution: {ScreenWidth} x {ScreenHeight}");
            Console.WriteLine($"Virtual Screen resolution: {VirtualScreenWidth} x {VirtualScreenHeight}");
            // Bits = new Int32[ScreenWidth * ScreenHeight];
            Bits = new int[VirtualScreenWidth * VirtualScreenHeight]; // Big enough to handle virtual resolution
            BitsHandle = GCHandle.Alloc(Bits, GCHandleType.Pinned);
            Encoder = app.Encoder;
            FirstTime = true;
        }

        public byte[] Screenshot(double xFrac, double yFrac, double wFrac, double hFrac, Int64 screenIndex = 0)
        {
            //Console.WriteLine("Screenshot start");
            int x = (int)(ScreenWidth * xFrac);
            int y = (int)(ScreenHeight * yFrac);
            int w = (int)(ScreenWidth * wFrac);
            int h = (int)(ScreenHeight * hFrac);
            // Size imageSize = new Size(w, h);

            // NSApplication.Init();  // This is only needed when saving as PNG.

            // Capture screenshot using CoreGraphics
            Console.WriteLine($"Capturing rect: {x}, {y}, {w}, {h}");
            var imagePtr = CGDisplayCreateImageForRect(CGMainDisplayID(), new CGRect(x, y, w, h));
            if (imagePtr == IntPtr.Zero)
            {
                throw new Exception("Failed to create CGImage.");
            }
            CGImage? image = Runtime.GetINativeObject<CGImage>(imagePtr, false); // Retain the CGImage reference
            if (image == null)
            {
                throw new Exception("Failed to retrieve CGImage from pointer.");
            }

            // Mac virtual resolution is generally 2x the screen resolution, so scaling down by half still
            // gives us plenty of resolution, simplifies coordinate matching, and is a lot faster to transfer.
            Console.WriteLine("Scaling");
            image = ScaleImageByHalf(image);
            
            // Save as PNG for debugging.
            // SaveScreenshot(image, "/Users/powertest/test.png");

            Console.WriteLine("Width: " + image.Width);
            Console.WriteLine("Height: " + image.Height);
            Console.WriteLine("Bits per component: " + image.BitsPerComponent);
            Console.WriteLine("Bytes per row: " + image.BytesPerRow);

            // Get the raw data from the CGImage
            Console.WriteLine("Geting");
            IntPtr data = CGDataProviderCopyData(CGImageGetDataProvider(image.Handle));
            try
            {
                Console.WriteLine("Copying");
                int length = CFDataGetLength(data);

                // // Allocate a managed integer array to hold the raw data
                // int[] rawData = new int[length / 4]; // Assuming 4 bytes per pixel (RGBA)

                // Copy the data into the managed array
                Marshal.Copy(CFDataGetBytePtr(data), Bits, 0, length/4);

                Console.WriteLine("Encoding");
                Encoder.Encode((int)(image.BytesPerRow / 4), (int)image.Height, Bits, false, false); // Compress BMP to QOI format

                // Write QOI file locally for debugging
                // File.WriteAllBytes("/Users/powertest/test.qoi", Encoder.GetEncoded()[..Encoder.GetEncodedSize()]);

                Console.WriteLine("Returning");
                return (Encoder.GetEncoded()[..Encoder.GetEncodedSize()]);
            }
            finally
            {
                // Release buffers after return
                CFRelease(imagePtr); // Release the CGImage reference
                CFRelease(data); // Release the CGImage reference
            }
        }

        /// <summary>
        /// A running trace: its timeline, the native capture session, and the buffers the native sample handler
        /// writes into (see macos/hsc_region.h). The change buffer and its records are allocated outside the GC heap,
        /// so macOS only backs the pages that are written. They are copied into the timeline when recording ends.
        /// </summary>
        private sealed unsafe class MacTrace : IDisposable
        {
            private GCHandle _referenceHandle;
            private GCHandle _baselineHandle;
            private GCHandle _eventsHandle;
            private int* _changes;
            private HscDelta* _deltas;
            private readonly long _changesCapacity;
            private readonly int _deltasCapacity;

            public MacTrace(CaptureTimeline timeline, MacCaptureSessionHandle session)
            {
                Timeline = timeline;
                Session = session;
                NativeEvents = new HscEvent[timeline.MaxEvents];
                try
                {
                    _eventsHandle = GCHandle.Alloc(NativeEvents, GCHandleType.Pinned);
                    _referenceHandle = GCHandle.Alloc(timeline.Reference, GCHandleType.Pinned);
                    if (timeline.Baseline != null)
                    {
                        _baselineHandle = GCHandle.Alloc(timeline.Baseline, GCHandleType.Pinned);
                    }
                    if (timeline.Deltas != null)
                    {
                        _changesCapacity = timeline.Deltas.CapPixels;
                        _deltasCapacity = (int)Math.Min((long)timeline.MaxEvents * MacScreenCapture.DeltasPerEvent, int.MaxValue);
                        _changes = (int*)NativeMemory.Alloc((nuint)_changesCapacity, sizeof(int));
                        _deltas = (HscDelta*)NativeMemory.Alloc((nuint)_deltasCapacity, (nuint)sizeof(HscDelta));
                    }
                }
                catch
                {
                    FreeBuffers();
                    throw;
                }
            }

            public CaptureTimeline Timeline { get; }
            public MacCaptureSessionHandle Session { get; }
            public HscEvent[] NativeEvents { get; }
            public Thread? Finisher { get; set; } // Waits for the end of the window, then keeps the clip
            public PerfClip? Clip; // Set by the finisher

            public HscBuffers Buffers => new HscBuffers
            {
                Mode = MacScreenCapture.ToNativeMode(Timeline.Mode),
                Width = Timeline.Width,
                Height = Timeline.Height,
                Reference = _referenceHandle.AddrOfPinnedObject(),
                Baseline = _baselineHandle.IsAllocated ? _baselineHandle.AddrOfPinnedObject() : IntPtr.Zero,
                Changes = (IntPtr)_changes,
                ChangesCapacity = _changesCapacity,
                Deltas = (IntPtr)_deltas,
                DeltasCapacity = _deltasCapacity,
                EventsCapacity = NativeEvents.Length,
                Events = _eventsHandle.AddrOfPinnedObject()
            };

            /// <summary>Copies what the sample handler recorded into the timeline. Call once hsc_end has returned.</summary>
            public void Import(in HscResult result)
            {
                MacScreenCapture.ImportRecording(Timeline, result, NativeEvents, _deltas, _changes);
            }

            public void Dispose()
            {
                // Destroying the session stops the stream and detaches the buffers, so they must be
                // released before they are unpinned and freed.
                Session.Dispose();
                FreeBuffers();
            }

            private void FreeBuffers()
            {
                if (_referenceHandle.IsAllocated)
                {
                    _referenceHandle.Free();
                }
                if (_baselineHandle.IsAllocated)
                {
                    _baselineHandle.Free();
                }
                if (_eventsHandle.IsAllocated)
                {
                    _eventsHandle.Free();
                }
                NativeMemory.Free(_changes);
                _changes = null;
                NativeMemory.Free(_deltas);
                _deltas = null;
            }
        }

        /// <summary>
        /// Starts a trace before the action is injected and blocks until the baseline frame has arrived. A trace that is
        /// still recording ends first. FinishContinuousCapture or ContinuousScreenshot finishes the new one. Throws if
        /// the capture can't be started.
        /// </summary>
        public void BeginContinuousCapture(Int64 x, Int64 y, Int64 w, Int64 h, Int64 screenIndex, Int64 framerate, Int64 actionBudgetMs, Int64 time_ms, bool video = false)
        {
            TraceMode mode = video ? TraceMode.Video : TraceMode.Events;
            AbortContinuousCapture();
            EndFinishingTrace();
            MacTrace trace = StartTrace(x, y, w, h, screenIndex, framerate, actionBudgetMs + time_ms, prestarted: true, mode);
            Volatile.Write(ref _activeTrace, trace);
        }

        /// <summary>
        /// Lets the pre-started trace record the rest of its window in the background and returns at once, so a traced
        /// action takes as long as an untraced one. The window ends time_ms after the action's last input, even while
        /// later actions run, or earlier when the next trace starts or StopCapture is called. The clip is then kept for
        /// WriteCapturesToDisk. Without a pre-started trace (the pre-start failed), the capture starts now and now is
        /// time zero.
        /// </summary>
        public void FinishContinuousCapture(Int64 x, Int64 y, Int64 w, Int64 h, string outputDir, Int64 screenIndex, Int64 time_ms, Int64 framerate, bool video)
        {
            StartFinisher(TakeActiveTrace(x, y, w, h, screenIndex, time_ms, framerate, video), outputDir, time_ms, framerate);
        }

        /// <summary>
        /// Records until time_ms after the pre-started trace's last input (or until StopCapture), then keeps the clip
        /// for WriteCapturesToDisk. Without a pre-started trace (direct RPC call), the capture starts now, with a video if
        /// video is true, and now is time zero. Returns the number of unique frames including the baseline: 1 + the changed
        /// events.
        /// </summary>
        public int ContinuousScreenshot(Int64 x, Int64 y, Int64 w, Int64 h, string outputDir, Int64 screenIndex = 0, Int64 time_ms = 10000, Int64 framerate = 60, bool video = false)
        {
            MacTrace trace = TakeActiveTrace(x, y, w, h, screenIndex, time_ms, framerate, video);
            StartFinisher(trace, outputDir, time_ms, framerate).Join();
            return trace.Clip?.UniqueFrames ?? 0;
        }

        // The pre-started trace, or a capture started now (time zero) if there is none.
        private MacTrace TakeActiveTrace(Int64 x, Int64 y, Int64 w, Int64 h, Int64 screenIndex, Int64 time_ms, Int64 framerate, bool video)
        {
            MacTrace? trace = Interlocked.Exchange(ref _activeTrace, null);
            if (trace == null)
            {
                TraceMode mode = video ? TraceMode.Video : TraceMode.Events;
                EndFinishingTrace();
                trace = StartTrace(x, y, w, h, screenIndex, framerate, time_ms, prestarted: false, mode);
                trace.Timeline.MarkInput("CaptureStart", (long)MacScreenCapture.hsc_mark_input(trace.Session));
            }
            return trace;
        }

        // Hands the trace to a background thread that waits for the end of its window while later actions run. From now
        // on the trace takes no input stamps.
        private Thread StartFinisher(MacTrace trace, string outputDir, Int64 time_ms, Int64 framerate)
        {
            CaptureTimeline timeline = trace.Timeline;
            long endTicks = (timeline.HasOrigin ? timeline.LastInputTicks : (long)MacScreenCapture.hsc_now_ns()) + timeline.MsToTicks(time_ms);
            trace.Finisher = new Thread(() => RunFinisher(trace, outputDir, endTicks, (int)framerate))
            {
                IsBackground = true,
                Name = "InputInject trace finish"
            };
            Volatile.Write(ref _finishingTrace, trace); // Before Start, so the finisher's own clear can't be overwritten
            trace.Finisher.Start();
            return trace.Finisher;
        }

        // An exception on the finisher thread would end the host process, so it is logged instead.
        private void RunFinisher(MacTrace trace, string outputDir, long endTicks, int framerate)
        {
            try
            {
                trace.Clip = FinishTrace(trace, outputDir, endTicks, framerate);
            }
            catch (Exception ex)
            {
                Console.WriteLine($" ERROR - Trace {outputDir} could not be finished: {ex.Message}");
            }
            finally
            {
                Interlocked.CompareExchange(ref _finishingTrace, null, trace);
            }
        }

        /// <summary>
        /// Ends a trace that is still recording after its action, now, and waits until its clip is kept.
        /// </summary>
        private void EndFinishingTrace()
        {
            MacTrace? trace = Volatile.Read(ref _finishingTrace);
            if (trace != null)
            {
                trace.Timeline.RequestStop((long)MacScreenCapture.hsc_now_ns());
                trace.Finisher?.Join();
            }
        }

        // Waits for the end of the trace's window, stops the capture and keeps the clip.
        private PerfClip FinishTrace(MacTrace trace, string outputDir, long endTicks, int framerate)
        {
            using (trace)
            {
                CaptureTimeline timeline = trace.Timeline;
                long windowEnd = timeline.WaitForWindowEnd(endTicks, () => (long)MacScreenCapture.hsc_now_ns());
                if (windowEnd < endTicks)
                {
                    Console.WriteLine($"Trace {outputDir} ended {timeline.TicksToMs(endTicks - windowEnd):F0} ms early, when the next trace started or the capture was stopped or cleared.");
                }

                int count = MacScreenCapture.hsc_end(trace.Session, CaptureStopTimeoutMs, out HscResult result);
                MacScreenCapture.Check(count, "Stopping the capture stream");
                string streamError = MacScreenCapture.LastError();
                if (streamError.Length > 0)
                {
                    Console.WriteLine($" ERROR - Trace {outputDir}: {streamError}");
                }

                using (System.Diagnostics.Process process = System.Diagnostics.Process.GetCurrentProcess())
                {
                    timeline.PrivateBytesAtEnd = process.PrivateMemorySize64;
                }
                trace.Import(result);
                PerfClip clip = timeline.BuildClip(outputDir, framerate, windowEnd);
                lock (PerfClips)
                {
                    PerfClips.Add(clip);
                }

                Console.WriteLine($"Trace {outputDir} ({clip.Mode.ToName()}): {clip.Events.Length} events, {clip.ChangedEvents} changed, {clip.NumFrames} video frames, prestarted={clip.Prestarted}, baseline age {clip.BaselineAgeMs:F1} ms, audit {clip.AuditFrames} frames / {clip.AuditMismatchPixels} mismatched pixels, private bytes {clip.PrivateBytesAtEnd / (1024.0 * 1024.0):F1} MB.");
                if (clip.Overflow)
                {
                    Console.WriteLine($" ERROR - Trace {outputDir} ran out of event slots; later events were dropped.");
                }
                if (clip.VideoOverflow)
                {
                    Console.WriteLine($"Trace {outputDir}: the change buffer ran out of room, so the video stops after {clip.NumFrames} frames. Events were still recorded.");
                }
                if (clip.AuditMismatchPixels > 0)
                {
                    Console.WriteLine($" ERROR - Trace {outputDir}: the audit found {clip.AuditMismatchPixels} changed pixels outside the dirty rectangles.");
                }
                return clip;
            }
        }

        /// <summary>
        /// Stops a pre-started trace without keeping a clip, for example because the action failed.
        /// </summary>
        public void AbortContinuousCapture()
        {
            MacTrace? trace = Interlocked.Exchange(ref _activeTrace, null);
            trace?.Dispose();
        }

        /// <summary>
        /// Stamps an injected input event while a traced action runs. Call immediately before the event is
        /// posted. The first stamp becomes time zero. Input sent after the action has returned isn't stamped and doesn't
        /// end the trace's window, so the window can span the actions that follow.
        /// </summary>
        private void MarkInput(string name)
        {
            MacTrace? trace = Volatile.Read(ref _activeTrace);
            if (trace == null)
            {
                return;
            }

            try
            {
                trace.Timeline.MarkInput(name, (long)MacScreenCapture.hsc_mark_input(trace.Session));
            }
            catch (ObjectDisposedException)
            {
                // The trace was aborted on another thread, so there's nothing left to stamp.
            }
        }

        /// <summary>
        /// How long MouseWheel(amount) takes to post all of its scroll steps, so a trace can cover them.
        /// </summary>
        public Int64 EstimateScrollMs(Int64 amount)
        {
            double speed = (int)amount / 20; // Same integer division as MouseWheel
            int steps = 0;
            while (Math.Abs(speed) > 1.0)
            {
                speed *= 0.95;
                steps++;
            }
            return (Int64)Math.Ceiling(steps * 16.666666667);
        }

        private MacTrace StartTrace(Int64 x, Int64 y, Int64 w, Int64 h, Int64 screenIndex, Int64 framerate, Int64 durationMs, bool prestarted, TraceMode mode)
        {
            if (screenIndex != 0)
            {
                throw new ArgumentOutOfRangeException(nameof(screenIndex), "Traces are only supported on the main display on macOS.");
            }

            if (MacScreenCapture.hsc_preflight_access() == 0)
            {
                throw new InvalidOperationException("Screen Recording permission has not been granted to the process hosting InputInject. Grant it in System Settings > Privacy & Security > Screen Recording.");
            }

            MacScreenCapture.CheckStructLayouts();

            (int width, int height) = CaptureTimeline.NormalizeRegion(w, h);
            uint displayId = CGMainDisplayID();
            int captureFps = GetCaptureFps(displayId, framerate);
            int maxEvents = CaptureTimeline.ComputeMaxEvents(durationMs, captureFps);

            CaptureTimeline timeline = new CaptureTimeline(mode, width, height, maxEvents, MacScreenCapture.TicksPerSecond, (long)MacScreenCapture.hsc_now_ns(),
                captureFps, prestarted, "macOS", "ScreenCaptureKit SCStream");

            // The region is in points (the same space as MoveTo/Tap) and is captured at 1 pixel per point.
            int result = MacScreenCapture.hsc_create(displayId, x, y, width, height, width, height, captureFps, CaptureQueueDepth, out MacCaptureSessionHandle session);
            MacTrace trace;
            try
            {
                MacScreenCapture.Check(result, "Creating the capture session");
                trace = new MacTrace(timeline, session);
            }
            catch
            {
                session.Dispose();
                throw;
            }

            try
            {
                System.Diagnostics.Stopwatch startup = System.Diagnostics.Stopwatch.StartNew();
                HscBuffers buffers = trace.Buffers;
                result = MacScreenCapture.hsc_begin(session, ref buffers, CaptureStartTimeoutMs);
                MacScreenCapture.Check(result, "Starting the capture stream");
                Console.WriteLine($"Trace capture started in {startup.ElapsedMilliseconds} ms: {width}x{height} at {x},{y}, mode {mode.ToName()}, up to {captureFps} fps, {maxEvents} event slots, {timeline.PixelBufferBytes / (1024.0 * 1024.0):F1} MB of pixel buffers.");
                return trace;
            }
            catch
            {
                trace.Dispose();
                throw;
            }
        }

        // Delivery is never throttled below the panel refresh, so the display sets the latency resolution.
        private static int GetCaptureFps(uint displayId, Int64 framerate)
        {
            int refreshRate = 0;
            IntPtr mode = CGDisplayCopyDisplayMode(displayId);
            if (mode != IntPtr.Zero)
            {
                refreshRate = (int)Math.Round(CGDisplayModeGetRefreshRate(mode));
                CGDisplayModeRelease(mode);
            }
            return Math.Max(MinCaptureFps, Math.Max(refreshRate, (int)Math.Clamp(framerate, 1, 1000)));
        }

        public void WriteCapturesToDisk(string directory)
        {
            // A trace that is still recording finishes its window first.
            Volatile.Read(ref _finishingTrace)?.Finisher?.Join();

            List<PerfClip> clips;
            lock (PerfClips)
            {
                clips = new List<PerfClip>(PerfClips);
                PerfClips.Clear();
            }
            if (clips.Count == 0)
            {
                Console.WriteLine("No captures to write.");
                return;
            }

            // ffmpeg is only looked up if a video has to be encoded.
            PerfClipWriter.WriteClips(clips, directory, FindFfmpeg);

            ClearCaptures(); // Clear any remaining captures and release memory
        }

        /// <summary>
        /// Ends the trace that is recording now. Its clip is still kept.
        /// </summary>
        public void StopCapture()
        {
            long now = (long)MacScreenCapture.hsc_now_ns();
            Volatile.Read(ref _activeTrace)?.Timeline.RequestStop(now);
            Volatile.Read(ref _finishingTrace)?.Timeline.RequestStop(now);
        }

        public void ClearCaptures()
        {
            AbortContinuousCapture();
            EndFinishingTrace();
            lock (PerfClips)
            {
                PerfClips.Clear();
            }
            Encoder = new QOIEncoder(); // Release the large internal buffer by creating a fresh encoder

            // Force full GC with LOH compaction
            System.Runtime.GCSettings.LargeObjectHeapCompactionMode = System.Runtime.GCLargeObjectHeapCompactionMode.CompactOnce;
            GC.Collect(GC.MaxGeneration, GCCollectionMode.Aggressive, blocking: true, compacting: true);
            GC.WaitForPendingFinalizers();
            GC.Collect(); // Collect objects freed by finalizers
        }

        /// <summary>
        /// Finds ffmpeg in the hobl_bin folder above this assembly, then on PATH.
        /// </summary>
        private static string FindFfmpeg()
        {
            string location = typeof(Interop).Assembly.Location;
            string assemblyDir = string.IsNullOrEmpty(location) ? AppContext.BaseDirectory : (Path.GetDirectoryName(location) ?? AppContext.BaseDirectory);
            assemblyDir = Path.TrimEndingDirectorySeparator(assemblyDir);

            string? hoblBin = null;
            for (DirectoryInfo? dir = new DirectoryInfo(assemblyDir); dir != null; dir = dir.Parent)
            {
                if (string.Equals(dir.Name, "hobl_bin", StringComparison.OrdinalIgnoreCase))
                {
                    hoblBin = dir.FullName;
                    break;
                }
            }

            if (hoblBin != null)
            {
                string candidate = Path.Combine(hoblBin, "ffmpeg");
                if (File.Exists(candidate))
                {
                    Console.WriteLine($"Using ffmpeg from hobl_bin: {candidate}");
                    return candidate;
                }
            }

            string[] pathEntries = (Environment.GetEnvironmentVariable("PATH") ?? string.Empty).Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries);
            foreach (string entry in pathEntries)
            {
                string candidate = Path.Combine(entry, "ffmpeg");
                if (File.Exists(candidate))
                {
                    Console.WriteLine($"Using ffmpeg from PATH: {candidate}");
                    return candidate;
                }
            }

            string searched = hoblBin ?? $"no hobl_bin folder above {assemblyDir}";
            throw new FileNotFoundException($" ERROR - ffmpeg not found in hobl_bin ({searched}) or on PATH.");
        }


        public Int64 GetScreenWidth()
        {
            return (ScreenWidth);
        }

        public Int64 GetScreenHeight()
        {
            return (ScreenHeight);
        }

        public string GetScreenInfo()
        {
            // Return width, height, scaling factor
            string return_string = String.Format("{0},{1},{2:F3};", ScreenWidth, ScreenHeight, 1.0);
            return (return_string);
        }

        public void MoveTo(Int64 x, Int64 y, Int64 screenIndex = 0, bool moveCursor = false)
        {
            if (moveCursor)
            {
                MoveCursorToTargetAsync(x, y, screenIndex).GetAwaiter().GetResult();
            }
            else 
            {
                point.x = x;
                point.y = y;
                var mouseEvent = CGEventCreateMouseEvent(0, kCGEventMouseMoved, point, 0);
                MarkInput("MoveTo");
                CGEventPost(0, mouseEvent);
                CFRelease(mouseEvent);
            }
        }


        private async Task MoveCursorToTargetAsync(Int64 x, Int64 y, Int64 screenIndex = 0)
        {
            IntPtr eventPtr = CGEventCreate(IntPtr.Zero);
            CGPOINT startCG = CGEventGetLocation(eventPtr);
            CGPOINT pathCG = new CGPOINT();
            Point start = new Point((int)startCG.x, (int)startCG.y);
            Point target = new Point((int)x, (int)y);
            int deltaX = target.X - start.X;
            int deltaY = target.Y - start.Y;
            double distance = Math.Sqrt((deltaX * deltaX) + (deltaY * deltaY));
            int pointCount = Math.Clamp((int)(distance / 6) + 2, 10, 250);
            Point[] path = MousePathGenerator.Generate(start, target, pointCount);

            await Task.Run(() =>
            {
                using HighResolutionPeriodicTimer timer = new(TimeSpan.FromMilliseconds(8));

                for (int index = 1; index < path.Length; index++)
                {
                    if (index > 1)
                    {
                        timer.WaitForNextTick();
                    }

                    pathCG.x = path[index].X;
                    pathCG.y = path[index].Y;
                    var mouseEvent = CGEventCreateMouseEvent(0, kCGEventMouseMoved, pathCG, 0);
                    MarkInput("MoveTo");
                    CGEventPost(0, mouseEvent);
                    CFRelease(mouseEvent);
                }
            });
            CFRelease(eventPtr);
        }


        public void MoveBy(Int64 x, Int64 y, bool moveCursor = false)
        {
            if (moveCursor)
            {
                // x and y are relative to the current cursor position.
                // Calculate the absolute target position and move the cursor there.
                IntPtr eventPtr = CGEventCreate(IntPtr.Zero);
                CGPOINT locStruct = CGEventGetLocation(eventPtr);
                Int64 ax = (int)(locStruct.x + x);
                Int64 ay = (int)(locStruct.y + y);
                MoveCursorToTargetAsync(ax, ay, 0).GetAwaiter().GetResult();
                CFRelease(eventPtr);
            }
            else 
            {
                IntPtr eventPtr = CGEventCreate(IntPtr.Zero);
                CGPOINT locStruct = CGEventGetLocation(eventPtr);
                point.x = (int)(locStruct.x + x);
                point.y = (int)(locStruct.y + y);
                var mouseEvent = CGEventCreateMouseEvent(0, kCGEventMouseMoved, point, 0);
                MarkInput("MoveBy");
                CGEventPost(0, mouseEvent);
                CFRelease(eventPtr);
                CFRelease(mouseEvent);
            }
        }

        public void Tap(Int64 x, Int64 y, Int64 delay, bool primary, Int64 screenIndex = 0, bool moveCursor = false)
        {
            MoveTo(x, y, screenIndex, moveCursor);
            TouchDown(primary);
            Thread.Sleep((int)delay);
            TouchUp(primary);
        }

        public void TapDown(Int64 x, Int64 y, bool primary, Int64 screenIndex = 0, bool moveCursor = false)
        {
            MoveTo(x, y, screenIndex, moveCursor);
            TouchDown(primary);
        }

        public void TapUp(Int64 x, Int64 y, bool primary, Int64 screenIndex = 0, bool moveCursor = false)
        {
            MoveTo(x, y, screenIndex, moveCursor);
            TouchUp(primary);
        }

        public void Scroll(Int64 x, Int64 y, Int64 delay, string direction, Int64 screenIndex = 0, bool moveCursor = false)
        {
            MoveTo(x, y, screenIndex, moveCursor);
            if (direction == "down")
            {
                // MouseWheel(0);
                MouseWheel((int)(delay * (-1)));
            }
            else if (direction == "up")
            {
                // MouseWheel(0);
                MouseWheel((int)delay);
            }
        }

        public void Type(string s, Int64 delay)
        {
            bool control = false;
            bool option = false;
            bool shift = false;
            bool command = false;
            bool function = false;
            long half_delay = (long)(delay / 2);
            long accum_delay = 0;
            int flags = 0;
            DateTime startTime = DateTime.Now;

            foreach (char c in s)
            {
                //Get scan code for character


                ushort vKey = 0;
                try
                {
                    vKey = MacOSKeyCodeMap[c];
                }
                catch (KeyNotFoundException)
                {
                    throw new Exception("Unsupported character: " + c);
                }
                // Console.WriteLine("vKey: {0:X}", (int)vKey);

                bool shifted = ShiftedMap.ContainsKey(c) && ShiftedMap[c];
                vKey = (ushort)(vKey & 0xff);
                if (c == '\ue009') // Control key
                {
                    if (control == false)
                    {
                        flags |= kCGEventFlagMaskControl;
                        KeyDown(VK_CONTROL);
                        control = true;
                    }
                    else
                    {
                        flags &= ~kCGEventFlagMaskControl;
                        KeyUp(VK_CONTROL, flags);
                        control = false;
                    }
                    accum_delay += half_delay;
                    _app.sleepTo(startTime, accum_delay);
                    continue;
                }
                if (c == '\ue00a') // Option key
                {
                    if (option == false)
                    {
                        flags |= kCGEventFlagMaskAlternate;
                        KeyDown(VK_OPTION);
                        option = true;
                    }
                    else
                    {
                        flags &= ~kCGEventFlagMaskAlternate;
                        KeyUp(VK_OPTION, flags);
                        option = false;
                    }
                    accum_delay += half_delay;
                    _app.sleepTo(startTime, accum_delay);
                    continue;
                }
                if (c == '\ue008') // Shift key
                {
                    if (shift == false)
                    {
                        flags |= kCGEventFlagMaskShift;
                        KeyDown(VK_SHIFT);
                        shift = true;
                    }
                    else
                    {
                        flags &= ~kCGEventFlagMaskShift;
                        KeyUp(VK_SHIFT, flags);
                        shift = false;
                    }
                    accum_delay += half_delay;
                    _app.sleepTo(startTime, accum_delay);
                    continue;
                }
                if (c == '\ue03d') // Command key
                {
                    if (command == false)
                    {
                        flags |= kCGEventFlagMaskCommand;
                        KeyDown(VK_COMMAND, flags);
                        command = true;
                    }
                    else
                    {
                        flags &= ~kCGEventFlagMaskCommand;
                        KeyUp(VK_COMMAND, flags);
                        command = false;
                    }
                    accum_delay += half_delay;
                    _app.sleepTo(startTime, accum_delay);
                    continue;
                }
                if (c == '\ue03e') // Function key
                {
                    if (function == false)
                    {
                        flags |= kCGEventFlagMaskSecondaryFn;
                        KeyDown(VK_FUNCTION, flags);
                        function = true;
                    }
                    else
                    {
                        flags &= ~kCGEventFlagMaskSecondaryFn;
                        KeyUp(VK_FUNCTION, flags);
                        function = false;
                    }
                    accum_delay += half_delay;
                    _app.sleepTo(startTime, accum_delay);
                    continue;
                }
                if (shifted)
                {
                    Console.WriteLine("shifted");
                    flags |= kCGEventFlagMaskShift;
                    KeyDown(VK_SHIFT, flags);
                    accum_delay += 25; // Delay needs to be added between Shift and character, or it the Shift doesn't take effect.
                    _app.sleepTo(startTime, accum_delay);
                }
                KeyDown(vKey, flags);
                accum_delay += half_delay;
                _app.sleepTo(startTime, accum_delay);  // Spend half the specified delay holding the key down
                KeyUp(vKey, flags);
                if (shifted)
                {
                    flags &= ~kCGEventFlagMaskShift;
                    KeyUp(VK_SHIFT, flags);
                }
                accum_delay += half_delay;
                _app.sleepTo(startTime, accum_delay);  // Spend the other half of the specified delay in-between stroke
            }
            if (shift)
            {
                flags &= ~kCGEventFlagMaskShift;
                KeyUp(VK_SHIFT, flags);
                accum_delay += half_delay;
                _app.sleepTo(startTime, accum_delay);
                shift = false;
            }
            if (option)
            {
                flags &= ~kCGEventFlagMaskAlternate;
                KeyUp(VK_OPTION, flags);
                accum_delay += half_delay;
                _app.sleepTo(startTime, accum_delay);
                option = false;
            }
            if (control)
            {
                flags &= ~kCGEventFlagMaskControl;
                KeyUp(VK_CONTROL, flags);
                accum_delay += half_delay;
                _app.sleepTo(startTime, accum_delay);
                control = false;
            }
            if (command)
            {
                flags &= ~kCGEventFlagMaskCommand;
                KeyUp(VK_COMMAND, flags);
                accum_delay += half_delay;
                _app.sleepTo(startTime, accum_delay);
                command = false;
            }
            if (function)
            {
                flags &= ~kCGEventFlagMaskSecondaryFn;
                KeyUp(VK_FUNCTION, flags);
                accum_delay += half_delay;
                _app.sleepTo(startTime, accum_delay);
                function = false;
            }
        }

        public void KeyDown(ushort vKey, int flags = 0)
        {
            MarkInput("KeyDown");
            CGPostKeyboardEvent(0, vKey, true); // Post the key down event
            return;
            // New way, but doesn't work consistently:
            IntPtr keyEvent = CGEventCreateKeyboardEvent(IntPtr.Zero, vKey, true);
            if (keyEvent == IntPtr.Zero)
            {
                throw new Exception("Failed to create keyboard event.");
            }
            try
            {
                // Console.WriteLine("Key: {0:X}, Flags: {1:X}", vKey, flags);
                // Set the flags for the event
                CGEventSetFlags(keyEvent, flags | CGEventGetFlags(keyEvent));
                // Post the event
                CGEventPost(kCGHIDEventTap, keyEvent);
            }
            finally
            {
                // Release the event
                CFRelease(keyEvent);
            }
        }       

        public void KeyUp(ushort vKey, int flags = 0)
        {
            MarkInput("KeyUp");
            CGPostKeyboardEvent(0, vKey, false); // Post the key down event
            return;
            // New way, but doesn't work consistently:
            IntPtr keyEvent = CGEventCreateKeyboardEvent(IntPtr.Zero, vKey, false);
            if (keyEvent == IntPtr.Zero)
            {
                throw new Exception("Failed to create keyboard event.");
            }
            try
            {
                // Set the flags for the event
                CGEventSetFlags(keyEvent, flags | CGEventGetFlags(keyEvent));
                // Post the event
                CGEventPost(kCGHIDEventTap, keyEvent);
            }
            finally
            {
                // Release the event
                CFRelease(keyEvent);
            }
        }       

        public void TouchDown(bool primary = true)
        {
            if (primary)
            {
                var mouseEvent = CGEventCreateMouseEvent(0, kCGEventLeftMouseDown, point, 0);
                MarkInput("TouchDown");
                CGEventPost(kCGHIDEventTap, mouseEvent);
                CFRelease(mouseEvent);
            }
            else
            {
                Console.WriteLine("Right mouse down");
                var mouseEvent = CGEventCreateMouseEvent(0, kCGEventRightMouseDown, point, 1);
                MarkInput("TouchDown");
                CGEventPost(kCGHIDEventTap, mouseEvent);
                CFRelease(mouseEvent);
            }
        }

        public void TouchUp(bool primary = true)
        {
            if (primary)
            {
                var mouseEvent = CGEventCreateMouseEvent(0, kCGEventLeftMouseUp, point, 0);
                MarkInput("TouchUp");
                CGEventPost(kCGHIDEventTap, mouseEvent);
                CFRelease(mouseEvent);
            }
            else
            {
                var mouseEvent = CGEventCreateMouseEvent(0, kCGEventRightMouseUp, point, 1);
                MarkInput("TouchUp");
                CGEventPost(kCGHIDEventTap, mouseEvent);
                CFRelease(mouseEvent);
            }
        }

        public void MouseWheel(int amount)
        {
            double speed = amount / 20; // This allows an amount of 720 to approximate 1 screen, same as Windows.
            double accum_delay = 0;
            DateTime startTime = DateTime.Now;

            while(Math.Abs(speed) > 1.0)
            {
                speed *= 0.95;
                IntPtr scroll = CGEventCreateScrollWheelEvent(
                    IntPtr.Zero,
                    kCGScrollEventUnitPixel,
                    1,
                    (int)speed
                );
                MarkInput("MouseWheel");
                CGEventPost(kCGHIDEventTap, scroll);
                CFRelease(scroll);
                // Thread.Sleep(16);
                accum_delay += 16.666666667;
                _app.sleepTo(startTime, (long)accum_delay);
            }
        }

        public void WindowMove(Int64 delay, Int64 screenIndex = 0)
        {
            return; // not supported on MacOS
        }

        public void WindowMaximize()
        {
            return; // not supported on MacOS
        }

        public void EventTag(string tag)
        {
            return; // not supported on MacOS
        }

        public void SaveScreenshot(CGImage image, string filePath)
        {
            var folderPath = Path.GetDirectoryName(filePath);

            if (folderPath == null) return;
            
            // Ensure the directory exists
            Directory.CreateDirectory(folderPath);

            // Save the image as a PNG file
            using var stream = File.OpenWrite(filePath);
            var properties = new NSDictionary();
            var imageFormat = NSBitmapImageFileType.Png;

            // Create an NSBitmapImageRep from the CGImage
            using var bitmapRep = new NSBitmapImageRep(image);
            // Get the representation data
            var data = bitmapRep.RepresentationUsingTypeProperties(imageFormat, properties);

            // Save the data to the stream
            data.AsStream().CopyTo(stream);
        }

        public CGImage ScaleImageByHalf(CGImage sourceImage)
        {
            if (sourceImage == null)
                throw new ArgumentNullException(nameof(sourceImage));

            // Calculate new dimensions (half the original)
            nint originalWidth = sourceImage.Width;
            nint originalHeight = sourceImage.Height;
            nint scaledWidth = originalWidth / 2;
            nint scaledHeight = originalHeight / 2;

            // Use the original image’s bits per component and color space (or default to DeviceRGB)
            nint bitsPerComponent = sourceImage.BitsPerComponent;
            // CGColorSpace colorSpace = sourceImage.ColorSpace ?? CGColorSpace.CreateDeviceRGB();
            CGColorSpace colorSpace = CGColorSpace.CreateDeviceRGB();

            // This creates a 32-bit per pixel ARGB context with 8 bits per component.
            CGBitmapFlags bitmapInfo = CGBitmapFlags.ByteOrder32Little | (CGBitmapFlags)CGImageAlphaInfo.PremultipliedFirst;

            // Create a bitmap context for the scaled image.
            // Using IntPtr.Zero lets the system allocate the backing memory.
            using (var context = new CGBitmapContext(
                IntPtr.Zero,
                scaledWidth,
                scaledHeight,
                bitsPerComponent,
                0,                      // 0 means the system computes the bytes-per-row automatically
                colorSpace,
                bitmapInfo) // Use the same alpha info as the original image
            )
            {
                // Set a high interpolation quality for smooth scaling
                context.InterpolationQuality = CGInterpolationQuality.High;

                // Draw the source image into the context, stretching it into the new dimensions.
                context.DrawImage(new CGRect(0, 0, scaledWidth, scaledHeight), sourceImage);

                // Extract a new CGImage from the context
                var scaledImage = context.ToImage();
                if (scaledImage == null)
                {
                    throw new InvalidOperationException("Failed to create scaled image.");
                }
                return scaledImage;
            }
        }

        public static readonly Dictionary<char, ushort> MacOSKeyCodeMap = new Dictionary<char, ushort>
        {
            // Letters
            { 'a', 0x00 }, { 'b', 0x0B }, { 'c', 0x08 }, { 'd', 0x02 },
            { 'e', 0x0E }, { 'f', 0x03 }, { 'g', 0x05 }, { 'h', 0x04 },
            { 'i', 0x22 }, { 'j', 0x26 }, { 'k', 0x28 }, { 'l', 0x25 },
            { 'm', 0x2E }, { 'n', 0x2D }, { 'o', 0x1F }, { 'p', 0x23 },
            { 'q', 0x0C }, { 'r', 0x0F }, { 's', 0x01 }, { 't', 0x11 },
            { 'u', 0x20 }, { 'v', 0x09 }, { 'w', 0x0D }, { 'x', 0x07 },
            { 'y', 0x10 }, { 'z', 0x06 },

            // Capital Letters
            { 'A', 0x00 }, { 'B', 0x0B }, { 'C', 0x08 }, { 'D', 0x02 },
            { 'E', 0x0E }, { 'F', 0x03 }, { 'G', 0x05 }, { 'H', 0x04 },
            { 'I', 0x22 }, { 'J', 0x26 }, { 'K', 0x28 }, { 'L', 0x25 },
            { 'M', 0x2E }, { 'N', 0x2D }, { 'O', 0x1F }, { 'P', 0x23 },
            { 'Q', 0x0C }, { 'R', 0x0F }, { 'S', 0x01 }, { 'T', 0x11 },
            { 'U', 0x20 }, { 'V', 0x09 }, { 'W', 0x0D }, { 'X', 0x07 },
            { 'Y', 0x10 }, { 'Z', 0x06 },

            // Numbers
            { '0', 0x1D }, { '1', 0x12 }, { '2', 0x13 }, { '3', 0x14 },
            { '4', 0x15 }, { '5', 0x17 }, { '6', 0x16 }, { '7', 0x1A },
            { '8', 0x1C }, { '9', 0x19 },

            // Symbols above numbers
            { '!', 0x12 }, { '@', 0x13 }, { '#', 0x14 }, { '$', 0x15 },
            { '%', 0x17 }, { '^', 0x16 }, { '&', 0x1A }, { '*', 0x1C },
            { '(', 0x19 }, { ')', 0x1D },

            // Symbols
            { '-', 0x1B }, { '=', 0x18 }, { '[', 0x21 }, { ']', 0x1E },
            { '\\', 0x2A }, { ';', 0x29 }, { '\'', 0x27 }, { ',', 0x2B },
            { '.', 0x2F }, { '/', 0x2C },

            // Shifted Symbols
            { '_', 0x1B }, { '+', 0x18 }, { '{', 0x21 }, { '}', 0x1E },
            { '|', 0x2A }, { ':', 0x29 }, { '"', 0x27 }, { '<', 0x2B },
            { '>', 0x2F }, { '?', 0x2C },

            // Special Characters
            { '`', 0x32 }, { ' ', 0x31 }, // Space and Backtick

            // Function Keys
            { '\ue031', 0x7A }, // F1
            { '\ue032', 0x78 }, // F2
            { '\ue033', 0x63 }, // F3
            { '\ue034', 0x76 }, // F4
            { '\ue035', 0x60 }, // F5
            { '\ue036', 0x61 }, // F6
            { '\ue037', 0x62 }, // F7
            { '\ue038', 0x64 }, // F8
            { '\ue039', 0x65 }, // F9
            { '\ue03a', 0x6D }, // F10
            { '\ue03b', 0x67 }, // F11
            { '\ue03c', 0x6F }, // F12

            // Arrow Keys
            { '\ue012', 0x7B }, // Left
            { '\ue013', 0x7E }, // Up
            { '\ue014', 0x7C }, // Right
            { '\ue015', 0x7D }, // Down

            // Other Special Keys
            { '\b', 0x33 }, // Backspace
            { '\t', 0x30 }, // Tab
            { '\n', 0x24 }, // Return/Enter
            { '\ue003', 0x33 }, // Backspace (Delete on Mac)
            { '\ue004', 0x30 }, // Tab
            { '\ue007', 0x24 }, // Return/Enter
            { '\ue00c', 0x35 }, // Escape
            { '\ue00d', 0x31 }, // Space

            { '\ue008', 0x38 }, // Shift
            { '\ue009', 0x3B }, // Control
            { '\ue00a', 0x3A }, // Option
            { '\ue03d', 0x37 }, // Command  
            { '\ue03e', 0x3F }, // Fn key
 
            // // Function Keys
            // { '\uF704', 0x7A }, // F1
            // { '\uF705', 0x78 }, // F2
            // { '\uF706', 0x63 }, // F3
            // { '\uF707', 0x76 }, // F4
            // { '\uF708', 0x60 }, // F5
            // { '\uF709', 0x61 }, // F6
            // { '\uF70A', 0x62 }, // F7
            // { '\uF70B', 0x64 }, // F8
            // { '\uF70C', 0x65 }, // F9
            // { '\uF70D', 0x6D }, // F10
            // { '\uF70E', 0x67 }, // F11
            // { '\uF70F', 0x6F }, // F12

            // // Arrow Keys
            // { '\uF700', 0x7E }, // Up
            // { '\uF701', 0x7D }, // Down
            // { '\uF702', 0x7B }, // Left
            // { '\uF703', 0x7C }, // Right

            // // Other Special Keys
            // { '\t', 0x30 }, // Tab
            // { '\n', 0x24 }, // Return/Enter
            // { '\u001B', 0x35 } // Escape
        };

        public static readonly Dictionary<char, bool> ShiftedMap = new Dictionary<char, bool>
        {
            // Capital Letters
            { 'A', true }, { 'B', true }, { 'C', true }, { 'D', true },
            { 'E', true }, { 'F', true }, { 'G', true }, { 'H', true },
            { 'I', true }, { 'J', true }, { 'K', true }, { 'L', true },
            { 'M', true }, { 'N', true }, { 'O', true }, { 'P', true },
            { 'Q', true }, { 'R', true }, { 'S', true }, { 'T', true },
            { 'U', true }, { 'V', true }, { 'W', true }, { 'X', true },
            { 'Y', true }, { 'Z', true },

            // Symbols above numbers
            { '!', true }, { '@', true }, { '#', true }, { '$', true },
            { '%', true }, { '^', true }, { '&', true }, { '*', true },
            { '(', true }, { ')', true },

            // Shifted Symbols
            { '_', true }, { '+', true }, { '{', true }, { '}', true },
            { '|', true }, { ':', true }, { '"', true }, { '<', true },
            { '>', true }, { '?', true }
        };

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern IntPtr CGDisplayCreateImageForRect(uint displayId, CGRect rect);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern void CGEventSetFlags(IntPtr eventRef, int flags);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern int CGEventGetFlags(IntPtr eventRef);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern void CGPostKeyboardEvent(IntPtr source, ushort virtualKey, bool keyDown);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern IntPtr CGEventCreateMouseEvent(int source, int mouseType, CGPOINT mouseCursorPosition, int mouseButton);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern CGPOINT CGEventGetLocation(IntPtr eventRef);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern IntPtr CGEventCreate(IntPtr source);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern void CGEventPost(int eventType, IntPtr eventRef);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern IntPtr CGDisplayCreateImage(uint displayId);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern uint CGMainDisplayID();
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGDisplayCopyDisplayMode(uint displayId);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern double CGDisplayModeGetRefreshRate(IntPtr mode);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern void CGDisplayModeRelease(IntPtr mode);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern int CGDisplayPixelsHigh(uint displayId);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        public static extern int CGDisplayPixelsWide(uint displayId);
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGImageGetWidth(IntPtr image);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGImageGetHeight(IntPtr image);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGImageGetBytesPerRow(IntPtr image);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGImageGetDataProvider(IntPtr image);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGDataProviderCopyData(IntPtr provider);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern void CFRelease(IntPtr cf);

        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGEventCreateScrollWheelEvent(IntPtr source, int units, int wheelCount, int wheel1);
        [DllImport("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")]
        private static extern int CFDataGetLength(IntPtr data);
        [DllImport("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")]
        private static extern IntPtr CFDataGetBytePtr(IntPtr data);

        [DllImport("/System/Library/Frameworks/Carbon.framework/Carbon")]
        private static extern IntPtr TISCopyCurrentKeyboardInputSource();

        [DllImport("/System/Library/Frameworks/Carbon.framework/Carbon")]
        private static extern IntPtr TISGetInputSourceProperty(IntPtr inputSource, IntPtr propertyKey);

        [DllImport("/System/Library/Frameworks/Carbon.framework/Carbon")]
        private static extern int UCKeyTranslate(
            IntPtr keyLayoutPtr,
            ushort virtualKeyCode,
            uint keyAction,
            uint modifierKeyState,
            uint keyboardType,
            uint keyTranslateOptions,
            ref uint deadKeyState,
            [Out] char[] unicodeString,
            uint unicodeStringLength,
            out uint actualStringLength);
        
        [DllImport("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")]
        private static extern IntPtr CGEventCreateKeyboardEvent(IntPtr source, ushort virtualKey, bool keyDown);
    }
}
#endif