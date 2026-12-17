// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

#if MACOS
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace InputInject
{
    /// <summary>
    /// A capture session in libHoblScreenCapture.dylib. Releasing it stops the stream and frees the session.
    /// </summary>
    internal sealed class MacCaptureSessionHandle : SafeHandleZeroOrMinusOneIsInvalid
    {
        public MacCaptureSessionHandle() : base(ownsHandle: true)
        {
        }

        protected override bool ReleaseHandle()
        {
            MacScreenCapture.hsc_destroy(handle);
            return true;
        }
    }

    /// <summary>
    /// What the native recorder writes into (hsc_buffers in macos/hsc_region.h). Keep the layouts in sync.
    /// </summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct HscBuffers
    {
        public int Mode;
        public int Width;
        public int Height;
        public int Reserved;
        public IntPtr Reference;
        public IntPtr Baseline;
        public IntPtr Changes;
        public long ChangesCapacity;
        public IntPtr Deltas;
        public int DeltasCapacity;
        public int EventsCapacity;
        public IntPtr Events;
    }

    /// <summary>A frame that touched the region at or after time zero (hsc_event).</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct HscEvent
    {
        public long PresentNs;
        public int Changed;
        public int ChangedPixels;
        public int ChangedX;
        public int ChangedY;
        public int ChangedW;
        public int ChangedH;
        public int DirtyRects;
        public int DirtyX;
        public int DirtyY;
        public int DirtyW;
        public int DirtyH;
        public int MetadataMissing;
        public int InVideo;
        public int ProcessUs;
        public int Reserved;
    }

    /// <summary>An area in the change buffer: W * H pixels packed from Offset (hsc_delta).</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct HscDelta
    {
        public int EventIndex;
        public int X;
        public int Y;
        public int W;
        public int H;
        public int Reserved;
        public long Offset;
    }

    /// <summary>What the native recorder recorded (hsc_result).</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct HscResult
    {
        public int HasBaseline;
        public int EventCount;
        public long BaselineNs;
        public int Overflow;
        public int VideoOverflow;
        public long ChangesUsed;
        public int DeltaCount;
        public int AuditFrames;
        public long AuditMismatchPixels;
    }

    /// <summary>
    /// P/Invoke wrapper for libHoblScreenCapture.dylib (macos/HoblScreenCapture.m), which captures the trace
    /// region with ScreenCaptureKit. All per-frame work happens in native code (macos/hsc_region.c): the managed side
    /// only passes buffers in and reads them once recording has ended.
    /// </summary>
    internal static class MacScreenCapture
    {
        private const string LibraryName = "libHoblScreenCapture";
        private const string LibraryFileName = "libHoblScreenCapture.dylib";

        // Result codes. Keep in sync with HoblScreenCapture.h.
        public const int Ok = 0;
        public const int InvalidArgument = -1;
        public const int UnsupportedOs = -2;
        public const int NoAccess = -3;
        public const int NoDisplay = -4;
        public const int Timeout = -5;
        public const int StreamError = -6;
        public const int InvalidState = -7;

        // The capture clock is CLOCK_UPTIME_RAW in nanoseconds.
        public const long TicksPerSecond = 1_000_000_000;

        // Trace modes and struct ids. Keep in sync with hsc_region.h and HoblScreenCapture.h.
        public const int ModeVideo = 0;
        public const int ModeEvents = 1;
        private const int StructBuffers = 0;
        private const int StructEvent = 1;
        private const int StructDelta = 2;
        private const int StructResult = 3;

        // Change-buffer records allowed per event slot. An event with more changed areas than fit ends the video.
        public const int DeltasPerEvent = 8;

        static MacScreenCapture()
        {
            // The library ships next to InputInject.dll, but the hosting process (SimpleRemote) has a
            // different base directory, so load it from the assembly's folder.
            NativeLibrary.SetDllImportResolver(typeof(MacScreenCapture).Assembly, ResolveLibrary);
        }

        private static IntPtr ResolveLibrary(string libraryName, Assembly assembly, DllImportSearchPath? searchPath)
        {
            if (libraryName != LibraryName)
            {
                return IntPtr.Zero;
            }

            string? directory = Path.GetDirectoryName(assembly.Location);
            if (!string.IsNullOrEmpty(directory))
            {
                string candidate = Path.Combine(directory, LibraryFileName);
                if (File.Exists(candidate))
                {
                    return NativeLibrary.Load(candidate);
                }
            }

            // Fall back to the default probing rules.
            return IntPtr.Zero;
        }

        [DllImport(LibraryName)]
        internal static extern int hsc_preflight_access();

        [DllImport(LibraryName)]
        internal static extern ulong hsc_now_ns();

        [DllImport(LibraryName)]
        internal static extern int hsc_create(uint displayId, double x, double y, double w, double h, int outWidth, int outHeight, int maxFps, int queueDepth, out MacCaptureSessionHandle session);

        [DllImport(LibraryName)]
        internal static extern int hsc_begin(MacCaptureSessionHandle session, ref HscBuffers buffers, int timeoutMs);

        [DllImport(LibraryName)]
        internal static extern ulong hsc_mark_input(MacCaptureSessionHandle session);

        [DllImport(LibraryName)]
        internal static extern int hsc_end(MacCaptureSessionHandle session, int timeoutMs, out HscResult result);

        [DllImport(LibraryName)]
        internal static extern void hsc_destroy(IntPtr session);

        [DllImport(LibraryName)]
        private static extern int hsc_struct_size(int which);

        [DllImport(LibraryName)]
        private static extern int hsc_last_error(IntPtr session, [Out] byte[] buffer, int bufferLength);

        /// <summary>
        /// The calling thread's last error message from the native library, or an empty string.
        /// </summary>
        internal static string LastError()
        {
            byte[] buffer = new byte[1024];
            int length = hsc_last_error(IntPtr.Zero, buffer, buffer.Length);
            if (length <= 0)
            {
                return string.Empty;
            }

            int terminator = Array.IndexOf(buffer, (byte)0);
            return Encoding.UTF8.GetString(buffer, 0, terminator >= 0 ? terminator : buffer.Length);
        }

        /// <summary>
        /// Throws if <paramref name="result"/> is a native error code, including the native error message.
        /// </summary>
        internal static void Check(int result, string operation)
        {
            if (result >= Ok)
            {
                return;
            }

            string detail = LastError();
            throw new InvalidOperationException($"{operation} failed ({Describe(result)}): {(detail.Length > 0 ? detail : "no details")}");
        }

        private static string Describe(int result) => result switch
        {
            InvalidArgument => "invalid argument",
            UnsupportedOs => "unsupported macOS version",
            NoAccess => "Screen Recording permission denied",
            NoDisplay => "display not found",
            Timeout => "timed out",
            StreamError => "stream error",
            InvalidState => "invalid state",
            _ => $"error {result}"
        };

        public static int ToNativeMode(TraceMode mode) => mode switch
        {
            TraceMode.Video => ModeVideo,
            TraceMode.Events => ModeEvents,
            _ => throw new ArgumentOutOfRangeException(nameof(mode)),
        };

        /// <summary>
        /// Throws if the managed struct mirrors don't match the library's layouts, so a mismatched dylib fails clearly
        /// instead of corrupting memory.
        /// </summary>
        internal static void CheckStructLayouts()
        {
            CheckSize(StructBuffers, Unsafe.SizeOf<HscBuffers>(), nameof(HscBuffers));
            CheckSize(StructEvent, Unsafe.SizeOf<HscEvent>(), nameof(HscEvent));
            CheckSize(StructDelta, Unsafe.SizeOf<HscDelta>(), nameof(HscDelta));
            CheckSize(StructResult, Unsafe.SizeOf<HscResult>(), nameof(HscResult));
        }

        private static void CheckSize(int which, int managedSize, string name)
        {
            int nativeSize = hsc_struct_size(which);
            if (nativeSize != managedSize)
            {
                throw new InvalidOperationException($"{LibraryFileName} doesn't match this InputInject build: {name} is {nativeSize} bytes in the library and {managedSize} bytes here.");
            }
        }

        /// <summary>
        /// Copies what the native recorder wrote into the timeline once recording has ended: the events and, in video
        /// mode, the stored areas, which move into the timeline's change buffer.
        /// </summary>
        internal static unsafe void ImportRecording(CaptureTimeline timeline, in HscResult result, ReadOnlySpan<HscEvent> events, HscDelta* deltas, int* changes)
        {
            int eventCount = Math.Clamp(result.EventCount, 0, Math.Min(timeline.MaxEvents, events.Length));
            for (int i = 0; i < eventCount; i++)
            {
                HscEvent e = events[i];
                timeline.Events[i] = new RegionEvent
                {
                    PresentTicks = e.PresentNs,
                    Changed = e.Changed != 0,
                    ChangedPixels = e.ChangedPixels,
                    ChangedBounds = new RegionRect(e.ChangedX, e.ChangedY, e.ChangedW, e.ChangedH),
                    DirtyRects = e.DirtyRects,
                    DirtyBounds = new RegionRect(e.DirtyX, e.DirtyY, e.DirtyW, e.DirtyH),
                    AccumulatedFrames = 1, // ScreenCaptureKit doesn't report merged presents
                    MetadataMissing = e.MetadataMissing != 0,
                    ProcessUs = e.ProcessUs,
                    InVideo = e.InVideo != 0
                };
            }

            DeltaStore? store = timeline.Deltas;
            if (store != null)
            {
                // Each event's areas are consecutive records whose pixels are packed back to back.
                List<RegionRect> areas = new List<RegionRect>();
                int deltaCount = deltas == null || changes == null ? 0 : Math.Max(0, result.DeltaCount);
                int next = 0;
                while (next < deltaCount)
                {
                    int eventIndex = deltas[next].EventIndex;
                    long offset = deltas[next].Offset;
                    long pixels = 0;
                    areas.Clear();
                    for (; next < deltaCount && deltas[next].EventIndex == eventIndex; next++)
                    {
                        HscDelta delta = deltas[next];
                        areas.Add(new RegionRect(delta.X, delta.Y, delta.W, delta.H));
                        pixels += (long)delta.W * delta.H;
                    }

                    bool stored = eventIndex >= 0 && eventIndex < eventCount && pixels <= int.MaxValue
                        && store.TryAddPacked(eventIndex, CollectionsMarshal.AsSpan(areas), new ReadOnlySpan<int>(changes + offset, (int)pixels));
                    if (!stored)
                    {
                        // The video ends at the last event stored whole.
                        for (int i = Math.Max(0, eventIndex); i < eventCount; i++)
                        {
                            timeline.Events[i].InVideo = false;
                        }
                        store.MarkOverflow();
                        break;
                    }
                }

                if (result.VideoOverflow != 0)
                {
                    store.MarkOverflow();
                }
            }

            timeline.SetRecorded(result.HasBaseline != 0, result.BaselineNs, eventCount, result.Overflow != 0, mergedPresents: 0,
                result.AuditFrames, result.AuditMismatchPixels);
        }
    }
}
#endif
