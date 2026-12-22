// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

#if WINDOWS
using System;
using System.Windows.Forms;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Net.Sockets;
using System.Net;
using System.Runtime.InteropServices;
using System.Threading;
using System.Xml.Linq;
using Newtonsoft.Json;
using System.Text;
using System.Numerics;
using Microsoft.Win32;
using System.Runtime;


namespace InputInject
{

    public enum SystemMetric
    {
        VirtualScreenWidth = 78, // CXVIRTUALSCREEN 0x0000004E 
        VirtualScreenHeight = 79, // CYVIRTUALSCREEN 0x0000004F 
    }

    public class Interop
    {
        public const int KEYEVENTF_KEYDOWN = 0x0000; // New definition
        public const int KEYEVENTF_EXTENDEDKEY = 0x0001; // Key down flag
        public const int KEYEVENTF_KEYUP = 0x0002; // Key up flag
        public const int VK_SHIFT = 0x10; // Shift key code
        public const int VK_CONTROL = 0x11; // Control key code
        public const int VK_ALT = 0x12; // Alt key code
        public const int VK_LWIN = 0x5b; // Left Win key code
        public const int MAPVK_VK_TO_VSC = 0x00; // Map virtual key to scan code

        public int NumScreens { get; private set; }
        
        public int[][] Bits { get; private set; }
        protected GCHandle[] BitsHandle { get; private set; }

        //public int[] VidBits { get; private set; }
        //protected GCHandle VidBitsHandle { get; private set; }
        public List<PerfClip> PerfClips { get; private set; } = new();
        private WinTrace? _activeTrace;     // Started before its action; takes the action's input stamps
        private WinTrace? _finishingTrace;  // Recording the rest of its window after its action returned
        private readonly int[] _refreshRate;
        private DesktopDuplicationCapturer[]? _desktopDuplications;

        public int[] ScreenWidth { get; private set; }
        public int[] ScreenHeight { get; private set; }
        public int[] ScreenX { get; private set; }
        public int[] ScreenY { get; private set; }
        public double[] ScalingFactor { get; private set; }

        QOIEncoder Encoder { get; set; }
        Application _app;

        public Interop(Application app)
        {
            // Setup for screen shots. Need to call before referencing
            // any function/variable that relies on DPI awareness
            SetProcessDpiAwareness(2);

            _app = app;
            NumScreens = Screen.AllScreens.Length;

            _desktopDuplications = new DesktopDuplicationCapturer[NumScreens];
            for (uint i = 0; i < (uint)NumScreens; i++)
            {
                _desktopDuplications[i] = new DesktopDuplicationCapturer(i);
            }

            Bits = new int[NumScreens][];
            BitsHandle = new GCHandle[NumScreens];

            
            //VidBits = new int[(100 * 100) * 122500]; // 100px by 100px with max of 122500 frames (30min @ 60fps);
            //VidBitsHandle = new GCHandle();
            //VidBitsHandle = GCHandle.Alloc(VidBits, GCHandleType.Pinned);

            ScreenWidth = new int[NumScreens];
            ScreenHeight = new int[NumScreens];
            ScreenX = new int[NumScreens];
            ScreenY = new int[NumScreens];
            ScalingFactor = new double[NumScreens];
            _refreshRate = new int[NumScreens];
            int ScreenIndex = 0;

            // This method of getting screen resolution only works with a single monitor setup
            foreach (Screen screen in Screen.AllScreens)
            {
                const int ENUM_CURRENT_SETTINGS = -1;
                DEVMODE devMode = default;
                devMode.dmSize = (short)Marshal.SizeOf(devMode);
                EnumDisplaySettings(screen.DeviceName, ENUM_CURRENT_SETTINGS, ref devMode);
                ScreenWidth[ScreenIndex] = devMode.dmPelsWidth;
                ScreenHeight[ScreenIndex] = devMode.dmPelsHeight;
                ScreenX[ScreenIndex] = devMode.dmPositionX;
                ScreenY[ScreenIndex] = devMode.dmPositionY;
                _refreshRate[ScreenIndex] = devMode.dmDisplayFrequency;

                ScalingFactor[ScreenIndex] = GetScalingFactor(screen);

                Console.WriteLine($"Device: {screen.DeviceName}");
                Console.WriteLine($"Real Resolution: {devMode.dmPelsWidth}x{devMode.dmPelsHeight}");
                Console.WriteLine($"Refresh Rate: {devMode.dmDisplayFrequency} Hz");
                Console.WriteLine($"Real X: {devMode.dmPositionX}, Real Y: {devMode.dmPositionY}");
                Console.WriteLine($"Virtual Resolution: {screen.Bounds.Width}x{screen.Bounds.Height}");
                Console.WriteLine($"Virtual X: {screen.Bounds.X}, Virtual Y: {screen.Bounds.Y}");
                Console.WriteLine($"Scaling Factor for {screen.DeviceName}: {ScalingFactor[ScreenIndex]}");
                Console.WriteLine();

                Bits[ScreenIndex] = new int[ScreenWidth[ScreenIndex] * ScreenHeight[ScreenIndex] * 4]; // 4 bytes per pixel (ARGB)
                BitsHandle[ScreenIndex] = GCHandle.Alloc(Bits[ScreenIndex], GCHandleType.Pinned);

                ScreenIndex++;
            }

            // // This method of getting screen resolution works with multiple monitors and virtual screen
            // ScreenWidth = GetSystemMetrics(SystemMetric.VirtualScreenWidth);
            // ScreenHeight = GetSystemMetrics(SystemMetric.VirtualScreenHeight);

            // Alternative way to get screen resolution, but was being erroneously scaled by Windows DPI settings on some systems
            // using (var graphics = Graphics.FromHwnd(IntPtr.Zero))
            // {
            //     ScreenWidth = (int)graphics.VisibleClipBounds.Width;
            //     ScreenHeight = (int)graphics.VisibleClipBounds.Height;
            // }

            // Console.WriteLine($"Screen resolution: {ScreenWidth} x {ScreenHeight}");
            // // Bits = new Int32[ScreenWidth * ScreenHeight];
            // Bits = new int[ScreenWidth * ScreenHeight * 4]; // Big enough to handle virtual resolution
            // BitsHandle = GCHandle.Alloc(Bits, GCHandleType.Pinned);
            Encoder = new QOIEncoder();
        }

        public byte[] Screenshot(double xFrac, double yFrac, double wFrac, double hFrac, Int64 screenIndex = 0)
        {
            if (screenIndex < 0 || screenIndex >= NumScreens)
            {
                throw new ArgumentOutOfRangeException(nameof(screenIndex), "Invalid screen index.");
            }

            if (Bits == null || Bits.Length <= screenIndex || Bits[screenIndex] == null)
            {
                throw new InvalidOperationException("Bits array is not initialized for the specified screen index.");
            }

                //Console.WriteLine("Screenshot start");
            int x = (int)((ScreenWidth[screenIndex] * xFrac) + ScreenX[screenIndex]);
            int y = (int)((ScreenHeight[screenIndex] * yFrac) + ScreenY[screenIndex]);
            int w = (int)(ScreenWidth[screenIndex] * wFrac);
            int h = (int)(ScreenHeight[screenIndex] * hFrac);
            Size imageSize = new Size(w, h);

            Console.WriteLine($"Screenshot Screen: {screenIndex}, sx, sy, sw, sh: {ScreenX[screenIndex]}, {ScreenY[screenIndex]}, {ScreenWidth[screenIndex]}, {ScreenHeight[screenIndex]}");
            Console.WriteLine($"Screenshot Screen: {screenIndex}, Region: {x}, {y}, {w}, {h}");

            #pragma warning disable CA1416
            int stride = w * 4; // Ensure stride matches the width and pixel format
            if (Bits[screenIndex].Length < stride * h)
            {
                throw new ArgumentException("Bits array size is insufficient for the specified dimensions.");
            }
            Bitmap Bitmap = new Bitmap(w, h, stride, PixelFormat.Format32bppPArgb, BitsHandle[screenIndex].AddrOfPinnedObject());
            Graphics g = Graphics.FromImage(Bitmap);
            g.CopyFromScreen(x, y, 0, 0, imageSize); // sourceX, sourceY, destX, destY, blockRegionSize
            Encoder.Encode(w, h, Bits[screenIndex], false, false); // Compress BMP to QOI format
            //Console.WriteLine("Screenshot end");
            return (Encoder.GetEncoded()[..Encoder.GetEncodedSize()]);
        }

        // Trace capture (see README.md). Clips stay in memory until WriteCapturesToDisk is called.
        private const uint CaptureWaitMs = 50;          // AcquireNextFrame timeout, so the capture thread notices a stop quickly
        private const int BaselineTimeoutMs = 1000;
        private const int DefaultRefreshRate = 120;     // Sizes buffers when the display doesn't report its refresh rate

        /// <summary>
        /// A running trace: its timeline, the duplication session, and the capture thread that blocks in
        /// AcquireNextFrame.
        /// </summary>
        private sealed class WinTrace
        {
            public required CaptureTimeline Timeline { get; init; }
            public required RegionRecorder Recorder { get; init; }
            public required DesktopDuplicationCapturer Capturer { get; init; }
            public required int X { get; init; }
            public required int Y { get; init; }
            public Thread? Thread { get; set; }
            public volatile bool StopRequested;
            public string? Error; // Set by the capture thread, read after it has been joined
            public Thread? Finisher { get; set; } // Waits for the end of the window, then keeps the clip
            public PerfClip? Clip; // Set by the finisher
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
            WinTrace trace = StartTrace(x, y, w, h, screenIndex, framerate, actionBudgetMs + time_ms, prestarted: true, mode);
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
            WinTrace trace = TakeActiveTrace(x, y, w, h, screenIndex, time_ms, framerate, video);
            StartFinisher(trace, outputDir, time_ms, framerate).Join();
            return trace.Clip?.UniqueFrames ?? 0;
        }

        // The pre-started trace, or a capture started now (time zero) if there is none.
        private WinTrace TakeActiveTrace(Int64 x, Int64 y, Int64 w, Int64 h, Int64 screenIndex, Int64 time_ms, Int64 framerate, bool video)
        {
            WinTrace? trace = Interlocked.Exchange(ref _activeTrace, null);
            if (trace == null)
            {
                TraceMode mode = video ? TraceMode.Video : TraceMode.Events;
                EndFinishingTrace();
                trace = StartTrace(x, y, w, h, screenIndex, framerate, time_ms, prestarted: false, mode);
                trace.Timeline.MarkInput("CaptureStart", Stopwatch.GetTimestamp());
            }
            return trace;
        }

        // Hands the trace to a background thread that waits for the end of its window while later actions run. From now
        // on the trace takes no input stamps.
        private Thread StartFinisher(WinTrace trace, string outputDir, Int64 time_ms, Int64 framerate)
        {
            CaptureTimeline timeline = trace.Timeline;
            long endTicks = (timeline.HasOrigin ? timeline.LastInputTicks : Stopwatch.GetTimestamp()) + timeline.MsToTicks(time_ms);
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
        private void RunFinisher(WinTrace trace, string outputDir, long endTicks, int framerate)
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
            WinTrace? trace = Volatile.Read(ref _finishingTrace);
            if (trace != null)
            {
                trace.Timeline.RequestStop(Stopwatch.GetTimestamp());
                trace.Finisher?.Join();
            }
        }

        // Waits for the end of the trace's window, stops the capture and keeps the clip.
        private PerfClip FinishTrace(WinTrace trace, string outputDir, long endTicks, int framerate)
        {
            CaptureTimeline timeline = trace.Timeline;
            long windowEnd;
            try
            {
                windowEnd = timeline.WaitForWindowEnd(endTicks, Stopwatch.GetTimestamp);
            }
            finally
            {
                StopTrace(trace);
            }

            if (windowEnd < endTicks)
            {
                Console.WriteLine($"Trace {outputDir} ended {timeline.TicksToMs(endTicks - windowEnd):F0} ms early, when the next trace started or the capture was stopped or cleared.");
            }

            trace.Recorder.Complete();
            if (trace.Error != null)
            {
                Console.WriteLine($" ERROR - Trace {outputDir}: {trace.Error}");
            }

            PerfClip clip = timeline.BuildClip(outputDir, framerate, windowEnd);
            lock (PerfClips)
            {
                PerfClips.Add(clip);
            }

            Console.WriteLine($"Trace {outputDir} ({clip.Mode.ToName()}): {clip.Events.Length} events, {clip.ChangedEvents} changed, {clip.NumFrames} video frames, prestarted={clip.Prestarted}, merged presents {clip.MergedPresents}, baseline age {clip.BaselineAgeMs:F1} ms, audit {clip.AuditFrames} frames / {clip.AuditMismatchPixels} mismatched pixels, private bytes {clip.PrivateBytesAtEnd / (1024.0 * 1024.0):F1} MB.");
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

        /// <summary>
        /// Stops a pre-started trace without keeping a clip, for example because the action failed.
        /// </summary>
        public void AbortContinuousCapture()
        {
            WinTrace? trace = Interlocked.Exchange(ref _activeTrace, null);
            if (trace != null)
            {
                StopTrace(trace);
            }
        }

        /// <summary>
        /// Stamps an injected input event while a traced action runs. Call immediately before the event is
        /// posted. The first stamp becomes time zero. Input sent after the action has returned isn't stamped and doesn't
        /// end the trace's window, so the window can span the actions that follow.
        /// </summary>
        private void MarkInput(string name)
        {
            Volatile.Read(ref _activeTrace)?.Timeline.MarkInput(name, Stopwatch.GetTimestamp());
        }

        /// <summary>
        /// How long MouseWheel takes to post its events, so a trace can cover them. On Windows it is a single event.
        /// </summary>
        public Int64 EstimateScrollMs(Int64 amount)
        {
            return 0;
        }

        private WinTrace StartTrace(Int64 x, Int64 y, Int64 w, Int64 h, Int64 screenIndex, Int64 framerate, Int64 durationMs, bool prestarted, TraceMode mode)
        {
            if (_desktopDuplications is null)
                throw new InvalidOperationException("Desktop duplication is not initialized.");

            if (screenIndex < 0 || screenIndex >= _desktopDuplications.Length)
                throw new ArgumentOutOfRangeException(nameof(screenIndex));

            (int width, int height) = CaptureTimeline.NormalizeRegion(w, h);

            // DXGI delivers every desktop present, so size the event slots for the panel refresh rate.
            int refreshRate = _refreshRate[screenIndex] > 1 ? _refreshRate[screenIndex] : DefaultRefreshRate;
            int captureFps = Math.Max(refreshRate, (int)Math.Clamp(framerate, 1, 1000));
            int maxEvents = CaptureTimeline.ComputeMaxEvents(durationMs, captureFps);

            CaptureTimeline timeline = new CaptureTimeline(mode, width, height, maxEvents, Stopwatch.Frequency, Stopwatch.GetTimestamp(),
                captureFps, prestarted, "Windows", "DXGI Desktop Duplication");
            RegionRecorder recorder = new RegionRecorder(timeline);
            DesktopDuplicationCapturer capturer = _desktopDuplications[screenIndex];

            Stopwatch startup = Stopwatch.StartNew();
            capturer.StartDuplication();
            timeline.DesktopImageInSystemMemory = capturer.DesktopImageInSystemMemory;
            try
            {
                // Wait for the first desktop image after DuplicateOutput: the baseline. Copy the whole region once,
                // straight into the reference image.
                while (!recorder.HasBaseline && startup.ElapsedMilliseconds < BaselineTimeoutMs)
                {
                    DuplicationResult result = capturer.TryCaptureBgra32((int)x, (int)y, width, height, timeline.Reference, CaptureWaitMs, out long presentQpc);
                    if (result == DuplicationResult.NewFrame)
                    {
                        recorder.SetBaseline(presentQpc);
                    }

                    if (result == DuplicationResult.AccessLost)
                    {
                        throw new InvalidOperationException("Desktop duplication access was lost while waiting for the baseline frame.");
                    }
                }

                if (!recorder.HasBaseline)
                {
                    Console.WriteLine($" ERROR - No baseline frame within {BaselineTimeoutMs} ms; the first frame delivered will be used as the baseline.");
                }

                WinTrace trace = new WinTrace
                {
                    Timeline = timeline,
                    Recorder = recorder,
                    Capturer = capturer,
                    X = (int)x,
                    Y = (int)y
                };
                trace.Thread = new Thread(() => CaptureLoop(trace))
                {
                    IsBackground = true,
                    Priority = ThreadPriority.AboveNormal, // Acquire promptly so presents aren't merged into later frames
                    Name = "InputInject trace capture"
                };
                trace.Thread.Start();

                Console.WriteLine($"Trace capture started in {startup.ElapsedMilliseconds} ms: {width}x{height} at {x},{y}, mode {mode.ToName()}, up to {captureFps} fps, {maxEvents} event slots, {timeline.PixelBufferBytes / (1024.0 * 1024.0):F1} MB of pixel buffers.");
                return trace;
            }
            catch
            {
                capturer.StopDuplication();
                throw;
            }
        }

        // Capture thread: blocks in AcquireNextFrame and applies every desktop present that touches the region until
        // stopped. Each frame's readback is delayed by one frame so the desktop image is released as soon as its copy
        // is queued: copy the rectangles into a staging slot, Flush, ReleaseFrame, then Map, apply and Unmap the
        // previous frame's slot. Pending work is also finished when nothing new arrives, and before stopping.
        private static unsafe void CaptureLoop(WinTrace trace)
        {
            CaptureTimeline timeline = trace.Timeline;
            RegionRecorder recorder = trace.Recorder;
            DesktopDuplicationCapturer capturer = trace.Capturer;
            int width = timeline.Width;
            int height = timeline.Height;
            bool restarted = false;

            // The frame whose copy is queued but not read yet.
            RegionRect[][] slotRects = new RegionRect[DesktopDuplicationCapturer.StagingSlots][];
            for (int i = 0; i < slotRects.Length; i++)
            {
                slotRects[i] = new RegionRect[16];
            }
            bool hasPending = false;
            int pendingSlot = 0;
            int pendingRectCount = 0;
            bool pendingAudit = false;
            bool pendingMetadataMissing = false;
            AcquiredFrame pendingFrame = default;
            long pendingQueueTicks = 0;
            int nextSlot = 0;

            void ProcessPending()
            {
                if (!hasPending)
                {
                    return;
                }
                hasPending = false;

                long start = Stopwatch.GetTimestamp();
                int eventIndex;
                Vortice.Direct3D11.MappedSubresource mapped = capturer.MapStaging(pendingSlot);
                try
                {
                    eventIndex = recorder.Apply((byte*)mapped.DataPointer, (int)mapped.RowPitch, slotRects[pendingSlot].AsSpan(0, pendingRectCount), pendingAudit,
                        pendingFrame.PresentQpc, pendingFrame.AccumulatedFrames, pendingFrame.RectsCoalesced, pendingMetadataMissing);
                }
                finally
                {
                    capturer.UnmapStaging(pendingSlot);
                }

                if (eventIndex >= 0)
                {
                    recorder.SetProcessTime(eventIndex, pendingQueueTicks + Stopwatch.GetTimestamp() - start);
                }
            }

            try
            {
                while (!trace.StopRequested)
                {
                    DuplicationResult result = capturer.AcquireFrame(trace.X, trace.Y, width, height, CaptureWaitMs, out AcquiredFrame frame);
                    if (result != DuplicationResult.NewFrame)
                    {
                        ProcessPending();

                        if (result == DuplicationResult.AccessLost)
                        {
                            if (restarted)
                            {
                                trace.Error = "Desktop duplication access was lost again; the trace ended early.";
                                return;
                            }

                            // Display mode change, secure desktop, etc. Recreate the duplication once.
                            restarted = true;
                            capturer.StopDuplication();
                            capturer.StartDuplication();
                            recorder.MarkRestarted();
                        }
                        continue;
                    }

                    // Without a baseline, or after a restart, the whole region is compared.
                    bool wholeRegion = recorder.NeedsWholeRegion;
                    ReadOnlySpan<RegionRect> rects = wholeRegion ? recorder.WholeRegion : capturer.Rects;
                    bool metadataMissing = !wholeRegion && frame.MetadataMissing;
                    if (rects.IsEmpty)
                    {
                        // The desktop changed somewhere else.
                        capturer.ReleaseFrame();
                        ProcessPending();
                        continue;
                    }

                    bool audit = recorder.ShouldAudit(frame.PresentQpc);
                    int slot = nextSlot;
                    nextSlot = (nextSlot + 1) % DesktopDuplicationCapturer.StagingSlots;
                    if (slotRects[slot].Length < rects.Length)
                    {
                        slotRects[slot] = new RegionRect[Math.Max(rects.Length, slotRects[slot].Length * 2)];
                    }
                    rects.CopyTo(slotRects[slot]);

                    try
                    {
                        capturer.CopyToStaging(slot, trace.X, trace.Y, width, height, rects, wholeRegion: wholeRegion || audit);
                        capturer.Flush();
                    }
                    finally
                    {
                        capturer.ReleaseFrame();
                    }
                    long queueTicks = Stopwatch.GetTimestamp() - frame.AcquiredQpc;

                    // The previous frame's copy has had a whole frame to complete.
                    ProcessPending();

                    hasPending = true;
                    pendingSlot = slot;
                    pendingRectCount = rects.Length;
                    pendingAudit = audit;
                    pendingMetadataMissing = metadataMissing;
                    pendingFrame = frame;
                    pendingQueueTicks = queueTicks;
                }

                ProcessPending();
            }
            catch (Exception ex)
            {
                trace.Error = ex.Message;
            }
        }

        private static void StopTrace(WinTrace trace)
        {
            trace.StopRequested = true;
            trace.Thread?.Join(); // Returns within one CaptureWaitMs

            using (Process process = Process.GetCurrentProcess())
            {
                trace.Timeline.PrivateBytesAtEnd = process.PrivateMemorySize64;
            }

            // Release the duplication session immediately so DWM can resume
            // power-efficient Direct Flip / MPO composition.
            trace.Capturer.StopDuplication();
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
        /// ffmpeg is expected at hobl_bin\ffmpeg.exe on the same drive as this assembly.
        /// </summary>
        private static string FindFfmpeg()
        {
            string assemblyPath = System.Reflection.Assembly.GetExecutingAssembly().Location;
            string drive = Path.GetPathRoot(assemblyPath) ?? "C:\\";
            string ffmpegPath = Path.Combine(drive, "hobl_bin", "ffmpeg.exe");

            if (!File.Exists(ffmpegPath))
            {
                throw new FileNotFoundException($" ERROR - FFmpeg not found at expected path: {ffmpegPath}");
            }
            return ffmpegPath;
        }

        /// <summary>
        /// Ends the trace that is recording now. Its clip is still kept.
        /// </summary>
        public void StopCapture()
        {
            long now = Stopwatch.GetTimestamp();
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

            // Reset staging textures in desktop duplication capturers
            if (_desktopDuplications != null)
            {
                foreach (var capturer in _desktopDuplications)
                {
                    capturer?.ResetStagingTexture();
                }
            }

            // Force full GC with LOH compaction
            GCSettings.LargeObjectHeapCompactionMode = GCLargeObjectHeapCompactionMode.CompactOnce;
            GC.Collect(GC.MaxGeneration, GCCollectionMode.Aggressive, blocking: true, compacting: true);
            GC.WaitForPendingFinalizers();
            GC.Collect(); // Collect objects freed by finalizers
            
            // Return memory to OS
            //SetProcessWorkingSetSize(Process.GetCurrentProcess().Handle, -1, -1);
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool SetProcessWorkingSetSize(IntPtr hProcess, nint dwMinimumWorkingSetSize, nint dwMaximumWorkingSetSize);

        public Int64 GetScreenWidth()
        {
            // Only supporting single screen for now
            return (ScreenWidth[0]);
        }

        public Int64 GetScreenHeight()
        {
            // Only supporting single screen for now
            return (ScreenHeight[0]);
        }

        public string GetScreenInfo()
        {
            // // Return width, height, scaling factor
            // object dpiValue = Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\ThemeManager", "LastLoadedDPI", "96") ?? "96";
            // int DPI = int.TryParse(dpiValue.ToString(), out int parsedDPI) ? parsedDPI : 96;
            // float scale = (float)DPI / 96.0f;
            // string return_string = String.Format("{0},{1},{2:F3}", ScreenWidth, ScreenHeight, scale);
            // return (return_string);
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < NumScreens; i++)
            {
                // sb.AppendFormat("Screen {0}: {1}x{2}, Scaling Factor: {3:F3}\n", i, ScreenWidth[i], ScreenHeight[i], ScalingFactor[i]);
                // Using this format to maintain cmpatibility with previous single screen implementation
                sb.AppendFormat("{0},{1},{2};", ScreenWidth[i], ScreenHeight[i], ScalingFactor[i]);
            }
            return sb.ToString();
        }

        public void MoveTo(Int64 x, Int64 y, Int64 screenIndex = 0, bool moveCursor = false)
        {
            if (moveCursor)
            {
                MoveCursorToTargetAsync(x, y, screenIndex).GetAwaiter().GetResult();
            }
            else 
            {
                // SetPhysicalCursorPos((int)(ScreenX[screenIndex] + x),  (int)(ScreenY[screenIndex] + y));
                // Move the mouse using SendInput()
                INPUT[] data = new INPUT[1];
                data[0] = new INPUT();
                data[0].type = 0; // mouse input

                MouseInput ms = new MouseInput();
                ms.dwFlags = 0x8000 | 0x0001 | 0x4000; // MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE | MOUSEEVENTF_VIRTUALDESK

                // Normalize coordinates to 0..65535
                int virtualScreenWidth = GetSystemMetrics(SystemMetric.VirtualScreenWidth);
                int virtualScreenHeight = GetSystemMetrics(SystemMetric.VirtualScreenHeight);

                ms.dx = (int)Math.Round((65535.0 * (ScreenX[screenIndex] + x - SystemInformation.VirtualScreen.Left)) / virtualScreenWidth);
                ms.dy = (int)Math.Round((65535.0 * (ScreenY[screenIndex] + y - SystemInformation.VirtualScreen.Top)) / virtualScreenHeight);

                data[0].ms = ms;

                MarkInput("MoveTo");
                SendInput(1, data, Marshal.SizeOf(typeof(INPUT)));
            }
        }


        private async Task MoveCursorToTargetAsync(Int64 x, Int64 y, Int64 screenIndex = 0)
        {
            INPUT[] data = new INPUT[1];
            data[0] = new INPUT();
            data[0].type = 0; // mouse input

            MouseInput ms = new MouseInput();
            ms.dwFlags = 0x8000 | 0x0001 | 0x4000; // MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE | MOUSEEVENTF_VIRTUALDESK

            // Normalize coordinates to 0..65535
            int virtualScreenWidth = GetSystemMetrics(SystemMetric.VirtualScreenWidth);
            int virtualScreenHeight = GetSystemMetrics(SystemMetric.VirtualScreenHeight);

            Point start = Cursor.Position;
            Point target = new Point((int)(ScreenX[screenIndex] + x), (int)(ScreenY[screenIndex] + y));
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

                    ms.dx = (int)Math.Round((65535.0 * (ScreenX[screenIndex] + path[index].X - SystemInformation.VirtualScreen.Left)) / virtualScreenWidth);
                    ms.dy = (int)Math.Round((65535.0 * (ScreenY[screenIndex] + path[index].Y - SystemInformation.VirtualScreen.Top)) / virtualScreenHeight);
                    data[0].ms = ms;
                    MarkInput("MoveTo");
                    SendInput(1, data, Marshal.SizeOf(typeof(INPUT)));
                }
            });
        }


        public void MoveBy(Int64 x, Int64 y, bool moveCursor = false)
        {
            if (moveCursor)
            {
                // x and y are relative to the current cursor position.
                // Calculate the absolute target position and move the cursor there.
                Int64 ax = Cursor.Position.X + x;
                Int64 ay = Cursor.Position.Y + y;
                MoveCursorToTargetAsync(ax, ay, 0).GetAwaiter().GetResult();
            }
            else 
            {
                INPUT[] data = new INPUT[1];
                data[0] = new INPUT();
                data[0].type = 0; // mouse input

                MouseInput ms = new MouseInput();
                // For relative mouse movement (MOUSEEVENTF_MOVE without MOUSEEVENTF_ABSOLUTE), 
                // the coordinates should NOT be normalized to 0..65535. They are interpreted as relative pixel deltas.
                ms.dwFlags = 0x0001; // MOUSEEVENTF_MOVE (relative move)

                ms.dx = (int)x;
                ms.dy = (int)y;

                data[0].ms = ms;

                MarkInput("MoveBy");
                SendInput(1, data, Marshal.SizeOf(typeof(INPUT)));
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
                MouseWheel((int)(delay * (-1)));
            }
            else if (direction == "up")
            {
                MouseWheel((int)delay);
            }
        }

        public void Type(string s, Int64 delay)
        {
            bool control = false;
            bool alt = false;
            bool shift = false;
            bool win = false;
            long half_delay = (long)(delay / 2);
            long accum_delay = 0;
            DateTime startTime = DateTime.Now;

            foreach (char c in s)
            {
                uint vKey = (uint)VkKeyScanA(c);
                if (scanCodeMap.ContainsKey(c))
                {
                    vKey = (uint)scanCodeMap[c];
                }

                bool capital = (vKey & 0x100) != 0;
                vKey = (uint)(vKey & 0xff);
                if (c == '\ue009')
                {
                    if (control == false) {
                        KeyDown(VK_CONTROL);
                        control = true;
                    }
                    else
                    {
                        KeyUp(VK_CONTROL);
                        control = false;
                    }
                    accum_delay += half_delay;
                    sleepTo(startTime, accum_delay);
                    continue;
                }
                if (c == '\ue00a')
                {
                    if (alt == false)
                    {
                        KeyDown(VK_ALT);
                        alt = true;
                    }
                    else
                    {
                        KeyUp(VK_ALT);
                        alt = false;
                    }
                    accum_delay += half_delay;
                    sleepTo(startTime, accum_delay);
                    continue;
                }
                if (c == '\ue008')
                {
                    if (shift == false)
                    {
                        KeyDown(VK_SHIFT);
                        shift = true;
                    }
                    else
                    {
                        KeyUp(VK_SHIFT);
                        shift = false;
                    }
                    accum_delay += half_delay;
                    sleepTo(startTime, accum_delay);
                    continue;
                }
                if (c == '\ue03d')
                {
                    if (win == false)
                    {
                        KeyDown(VK_LWIN);
                        win = true;
                    }
                    else
                    {
                        KeyUp(VK_LWIN);
                        win = false;
                    }
                    accum_delay += half_delay;
                    sleepTo(startTime, accum_delay);
                    continue;
                }
                if (capital)
                {
                    KeyDown(VK_SHIFT);
                }
                KeyDown(vKey);
                accum_delay += half_delay;
                sleepTo(startTime, accum_delay);  // Spend half the specified delay holding the key down
                KeyUp(vKey);
                if (capital)
                {
                    KeyUp(VK_SHIFT);
                }
                accum_delay += half_delay;
                sleepTo(startTime, accum_delay);  // Spend the other half of the specified delay in-between stroke
            }
            if (shift)
            {
                KeyUp(VK_SHIFT);
                accum_delay += half_delay;
                sleepTo(startTime, accum_delay);
                shift = false;
            }
            if (alt)
            {
                KeyUp(VK_ALT);
                accum_delay += half_delay;
                sleepTo(startTime, accum_delay);
                alt = false;
            }
            if (control)
            {
                KeyUp(VK_CONTROL);
                accum_delay += half_delay;
                sleepTo(startTime, accum_delay);
                control = false;
            }
            if (win)
            {
                KeyUp(VK_LWIN);
                accum_delay += half_delay;
                sleepTo(startTime, accum_delay);
                win = false;
            }
        }

        public void KeyDown(uint vkey)
        {
            uint scanCode = MapVirtualKey(vkey, MAPVK_VK_TO_VSC);
            // Console.WriteLine($"KeyDown: {vkey} ScanCode: {scanCode}");
            uint flags = KEYEVENTF_KEYDOWN | 0x8;
            if (IsExtended(vkey))
            {
                // Console.WriteLine($"Extended");
                flags |= KEYEVENTF_EXTENDEDKEY;
            }
            MarkInput("KeyDown");
            keybd_event((byte)vkey, (byte)scanCode, flags, 0);
        }
        public void KeyUp(uint vkey)
        {
            uint scanCode = MapVirtualKey(vkey, MAPVK_VK_TO_VSC);
            uint flags = KEYEVENTF_KEYUP | 0x8;
            if (IsExtended(vkey))
            {
                flags |= KEYEVENTF_EXTENDEDKEY;
            }
            MarkInput("KeyUp");
            keybd_event((byte)vkey, (byte)scanCode, flags, 0);
        }

        public bool IsExtended(uint vkey)
        {
            // Extended keys are those with scan codes above 0x7f
            // and some specific keys like the left Windows key (0x5b)
            if ((vkey > 0x20 && vkey < 0x30) || vkey == 0x5b)
            {
                return true;
            }
            return false;
        }

        void sleepTo(DateTime startTime, long targetDelay)
        {
            DateTime now = DateTime.Now;
            TimeSpan span = now.Subtract(startTime);
            long delayTilNow = (long)(span.TotalSeconds * 1000);
            long delay = targetDelay - delayTilNow;
            if (delay > 0)
            {
                Thread.Sleep((int)delay);
            }
        }

        public void WindowMove(Int64 delay, Int64 screenIndex = 0)
        {
            IntPtr hwnd = GetForegroundWindow();

            if (hwnd == IntPtr.Zero)
                return;

            var i = 0;
            while (i++ < 4)
            {
                Screen screen = Screen.FromHandle(hwnd);

                if (Array.IndexOf(Screen.AllScreens, screen) == screenIndex)
                    break;

                // Win+Shift+Right
                Type("\ue03d\ue008\ue014", delay);
            }
        }

        public void WindowMaximize()
        {
            IntPtr hwnd = GetForegroundWindow();

            if (hwnd == IntPtr.Zero)
                return;
            
            const int SW_SHOWMAXIMIZED = 3;
            
            ShowWindow(hwnd, SW_SHOWMAXIMIZED);
        }


        // Legacy screenshot method
        Bitmap? takingScreenshot()
        {
            // //Create a new bitmap.
            // var bmpScreenshot = new Bitmap(ScreenWidth, ScreenHeight);

            // // Create a graphics object from the bitmap.
            // var g = Graphics.FromImage(bmpScreenshot);
            // Size ImageSize = new Size(ScreenWidth, ScreenHeight);

            // // Take the screenshot from the upper left corner to the right bottom corner.
            // g.CopyFromScreen(0,
            //                  0,
            //                  0,
            //                  0,
            //                  ImageSize);

            // return bmpScreenshot;
            return  null; // Placeholder return, as this method is not used in the current implementation
        }

        public void TouchDown(bool primary = true)
        {
            INPUT[] data = new INPUT[1];
            data[0] = new INPUT();
            data[0].type = 0; //mouse type;

            MouseInput ms = new MouseInput();
            if (primary == true)
            {
                ms.dwFlags = 0x0002; // left down
            }
            else
            {
                ms.dwFlags = 0x0008; // right down
            }
            data[0].ms = ms;

            MarkInput("TouchDown");
            SendInput(1, data, Marshal.SizeOf(typeof(INPUT)));
        }

        public void TouchUp(bool primary = true)
        {
            INPUT[] data = new INPUT[1];
            data[0] = new INPUT();
            data[0].type = 0; //mouse type;

            MouseInput ms = new MouseInput();
            if (primary == true)
            {
                ms.dwFlags = 0x0004; // left up
            }
            else
            {
                ms.dwFlags = 0x0010; // right up
            }
            data[0].ms = ms;

            MarkInput("TouchUp");
            SendInput(1, data, Marshal.SizeOf(typeof(INPUT)));
        }

        public void MouseWheel(int delay)
        {
            INPUT[] data = new INPUT[1];
            data[0] = new INPUT();
            data[0].type = 0; //mouse type;
            MouseInput ms = new MouseInput();
            ms.dwFlags = 0x0800; // wheel move

            ms.mouseData = (uint)delay; // direction and amount of movement
            data[0].ms = ms;

            MarkInput("MouseWheel");
            SendInput(1, data, Marshal.SizeOf(typeof(INPUT)));
        }

        public void EventTag(string tag)
        {
            EtwLogger.Etw.Task(tag);
        }   

        [DllImport("user32.dll")]
        public static extern int GetSystemMetrics(SystemMetric metric);

        [DllImport("user32.dll")]
        static extern IntPtr GetForegroundWindow();

        [DllImport("user32.dll")]
        static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        public static Size GetVirtualDisplaySize()
        {
            var width = GetSystemMetrics(SystemMetric.VirtualScreenWidth);
            var height = GetSystemMetrics(SystemMetric.VirtualScreenHeight);

            return new Size(width, height);
        }

        [DllImport("shcore.dll")]
        static extern uint SetProcessDpiAwareness(int value);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        static extern bool SetPhysicalCursorPos(int x, int y);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        static extern bool GetPhysicalCursorPos(ref Point lpPoint);

        [DllImport("user32.dll")]
        static extern bool EnumDisplaySettings(string deviceName, int modeNum, ref DEVMODE devMode);

        [DllImport("user32.dll")]
        internal static extern uint SendInput(uint nInputs,
            [MarshalAs(UnmanagedType.LPArray), In] INPUT[] pInputs, int cbSize);

        [DllImport("user32.dll")]
        static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, int dwExtraInfo);

        [DllImport("user32.dll")]
        static extern short VkKeyScanA(char c);

        [DllImport("user32.dll")]
        static extern uint MapVirtualKey(uint uCode, uint uMapType);

        // https://learn.microsoft.com/en-us/windows/win32/inputdev/virtual-key-codes
        public static Dictionary<char, char> scanCodeMap = new Dictionary<char, char>() {
            {'\ue003', (char)0x08}, // BACKSPACE
            {'\ue004', (char)0x09}, // TAB
            {'\ue007', (char)0x0d}, // ENTER
            {'\ue00c', (char)0x1b}, // ESC
            {'\ue00d', (char)0x20}, // SPACE
            {'\ue00e', (char)0x21}, // PGUP
            {'\ue00f', (char)0x22}, // PGDN
            {'\ue010', (char)0x23}, // END
            {'\ue011', (char)0x24}, // HOME
            {'\ue012', (char)0x25}, // LEFT
            {'\ue013', (char)0x26}, // UP
            {'\ue014', (char)0x27}, // RIGHT
            {'\ue015', (char)0x28}, // DOWN
            {'\ue017', (char)0x2e}, // DELETE
            {'\ue031', (char)0x70}, // F1
            {'\ue032', (char)0x71}, // F2
            {'\ue033', (char)0x72}, // F3
            {'\ue034', (char)0x73}, // F4
            {'\ue035', (char)0x74}, // F5
            {'\ue036', (char)0x75}, // F6
            {'\ue037', (char)0x76}, // F7
            {'\ue038', (char)0x77}, // F8
            {'\ue039', (char)0x78}, // F9
            {'\ue03a', (char)0x79} // F10
        };

        [DllImport("User32.dll")]
        private static extern IntPtr MonitorFromPoint([In] System.Drawing.Point pt, [In] uint dwFlags);

        [DllImport("Shcore.dll")]
        private static extern IntPtr GetDpiForMonitor([In] IntPtr hmonitor, [In] DpiType dpiType, [Out] out uint dpiX, [Out] out uint dpiY);

        public enum DpiType
        {
            Effective = 0,
            Angular = 1,
            Raw = 2,
        }

        public static double GetScalingFactor(Screen screen)
        {
            var pnt = new System.Drawing.Point(screen.Bounds.Left + 1, screen.Bounds.Top + 1);
            var mon = MonitorFromPoint(pnt, 2);
            GetDpiForMonitor(mon, DpiType.Effective, out uint dpiX, out uint dpiY);
            return (double)dpiX / 96.0;
        }

    }

    [StructLayout(LayoutKind.Sequential)]
    public struct CGPOINT
    {
        public double x;
        public double y;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct DEVMODE
    {
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 0x20)]
        public string dmDeviceName;
        public short dmSpecVersion;
        public short dmDriverVersion;
        public short dmSize;
        public short dmDriverExtra;
        public int dmFields;
        public int dmPositionX;
        public int dmPositionY;
        public int dmDisplayOrientation;
        public int dmDisplayFixedOutput;
        public short dmColor;
        public short dmDuplex;
        public short dmYResolution;
        public short dmTTOption;
        public short dmCollate;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 0x20)]
        public string dmFormName;
        public short dmLogPixels;
        public int dmBitsPerPel;
        public int dmPelsWidth;
        public int dmPelsHeight;
        public int dmDisplayFlags;
        public int dmDisplayFrequency;
        public int dmICMMethod;
        public int dmICMIntent;
        public int dmMediaType;
        public int dmDitherType;
        public int dmReserved1;
        public int dmReserved2;
        public int dmPanningWidth;
        public int dmPanningHeight;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct INPUT
    {
        public int type;
        public MouseInput ms;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct KINPUT
    {
        public int type;
        public KeyboardInput ki;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct POINT
    {
        public long x;
        public long y;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct MouseInput
    {
        public int dx;
        public int dy;
        public uint mouseData;
        public uint dwFlags;
        public uint time;
        public IntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct KeyboardInput
    {
        public int wVk;
        public int wScan;
        public uint dwFlags;
        public uint time;
        public IntPtr dwExtraInfo;
    }

}
#endif