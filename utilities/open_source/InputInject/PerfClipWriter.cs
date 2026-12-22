// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace InputInject
{
    /// <summary>
    /// Writes recorded clips to disk. Shared by the Windows and macOS interop layers so the output is
    /// identical on both platforms. Each clip is written to one JSON file named after the clip (its traceId), holding:
    ///   info          Clip metadata
    ///   inputEvents   Every injected input event, relative to the first injected input
    ///   regionEvents  One per frame that touched the region at or after the first injected input
    /// In video mode the clip also gets a video with the same name and the .mp4 extension: lossless H.264 on the constant
    /// framerate grid. Its frames are the baseline and then each region event with changed true, in order (numFrames in
    /// info).
    /// </summary>
    public static class PerfClipWriter
    {
        /// <param name="findFfmpeg">Returns the ffmpeg path, or throws if ffmpeg is missing. Only called if a video
        /// has to be encoded.</param>
        /// <exception cref="FileNotFoundException">ffmpeg was needed but not found. Every clip's JSON file was still
        /// written.</exception>
        public static void WriteClips(List<PerfClip> clips, string directory, Func<string> findFfmpeg)
        {
            if (!Directory.Exists(directory))
            {
                Directory.CreateDirectory(directory);
            }

            string? ffmpegPath = null;
            Exception? ffmpegError = null;
            int videosSkipped = 0;

            // Process clips one at a time and release memory as we go
            while (clips.Count > 0)
            {
                PerfClip clip = clips[0];
                clips.RemoveAt(0);

                string clipPath = Path.Combine(directory, clip.OutputDir);
                WriteClip(clip, clipPath + ".json");

                if (clip.Mode != TraceMode.Video)
                {
                    continue;
                }

                if (clip.NumFrames == 0)
                {
                    Console.WriteLine($" ERROR - No frames were captured for {clip.OutputDir}; skipping video encode.");
                    continue;
                }

                if (ffmpegPath == null && ffmpegError == null)
                {
                    try
                    {
                        ffmpegPath = findFfmpeg();
                    }
                    catch (Exception ex)
                    {
                        ffmpegError = ex;
                    }
                }

                if (ffmpegPath == null)
                {
                    videosSkipped++;
                    Console.WriteLine($" ERROR - {clip.OutputDir}.mp4 was not written: {Reason(ffmpegError)}");
                    continue;
                }

                EncodeVideo(clip, clipPath + ".mp4", ffmpegPath);

                // Clip goes out of scope here, allowing its baseline and change buffer to be collected
            }

            if (ffmpegError != null)
            {
                throw new FileNotFoundException($" ERROR - {Reason(ffmpegError)} The video was not written for {videosSkipped} clip(s); their JSON files were.", ffmpegError);
            }
        }

        // An exception's message without the " ERROR - " prefix, so it can be embedded in another error message.
        private static string Reason(Exception? ex)
        {
            string message = ex?.Message.Trim() ?? string.Empty;
            return message.StartsWith("ERROR - ", StringComparison.Ordinal) ? message.Substring("ERROR - ".Length) : message;
        }

        /// <summary>
        /// Rebuilds the video frames in order into a single buffer: the baseline, then each video event's stored
        /// changes applied on top. The buffer is reused, so each frame is only valid until the next one is requested.
        /// </summary>
        internal static IEnumerable<int[]> RebuildFrames(PerfClip clip)
        {
            if (clip.NumFrames == 0 || clip.Baseline == null || clip.Deltas == null)
            {
                yield break;
            }

            DeltaStore deltas = clip.Deltas;
            int[] frame = (int[])clip.Baseline.Clone();
            yield return frame;

            int next = 0;
            for (int i = 1; i < clip.NumFrames; i++)
            {
                // Records are in event order, so apply everything up to and including this frame's event.
                int eventIndex = clip.VideoEvents[i - 1];
                while (next < deltas.RecordCount && deltas.GetRecord(next).EventIndex <= eventIndex)
                {
                    deltas.ApplyTo(next, frame, clip.Width);
                    next++;
                }
                yield return frame;
            }
        }

        /// <summary>
        /// Writes the clip as indented JSON, with each event on one line so a clip's events can be read top to bottom.
        /// </summary>
        private static void WriteClip(PerfClip clip, string path)
        {
            using StreamWriter file = File.CreateText(path);
            using JsonTextWriter writer = new JsonTextWriter(file) { Formatting = Formatting.Indented };
            writer.WriteStartObject();
            writer.WritePropertyName("clip");
            writer.WriteValue(clip.OutputDir);
            writer.WritePropertyName("info");
            ClipInfo(clip).WriteTo(writer);

            writer.WritePropertyName("inputEvents");
            writer.WriteStartArray();
            for (int i = 0; i < clip.InputEvents.Length; i++)
            {
                PerfInputEvent inputEvent = clip.InputEvents[i];
                WriteEvent(writer, new JObject
                {
                    ["index"] = i,
                    ["event"] = inputEvent.Name,
                    ["timestampMs"] = Math.Round(inputEvent.TimestampMs, 3)
                });
            }
            writer.WriteEndArray();

            writer.WritePropertyName("regionEvents");
            writer.WriteStartArray();
            for (int i = 0; i < clip.Events.Length; i++)
            {
                RegionEvent e = clip.Events[i];
                RegionRect changed = e.ChangedBounds;
                RegionRect dirty = e.DirtyBounds;
                WriteEvent(writer, new JObject
                {
                    ["index"] = i,
                    ["timestampMs"] = Math.Round(clip.EventTimestampsMs[i], 3),
                    ["changed"] = e.Changed,
                    ["changedPixels"] = e.ChangedPixels,
                    ["changedX"] = changed.X,
                    ["changedY"] = changed.Y,
                    ["changedW"] = changed.Width,
                    ["changedH"] = changed.Height,
                    ["dirtyRects"] = e.DirtyRects,
                    ["dirtyX"] = dirty.X,
                    ["dirtyY"] = dirty.Y,
                    ["dirtyW"] = dirty.Width,
                    ["dirtyH"] = dirty.Height,
                    ["accumulatedFrames"] = e.AccumulatedFrames,
                    ["rectsCoalesced"] = e.RectsCoalesced,
                    ["metadataMissing"] = e.MetadataMissing,
                    ["restarted"] = e.Restarted,
                    ["processUs"] = e.ProcessUs
                });
            }
            writer.WriteEndArray();
            writer.WriteEndObject();
        }

        // Writes the event on its own line, compact.
        private static void WriteEvent(JsonTextWriter writer, JObject e) => writer.WriteRawValue(e.ToString(Formatting.None));

        private static JObject ClipInfo(PerfClip clip)
        {
            JObject info = new JObject
            {
                ["platform"] = clip.Platform,
                ["captureApi"] = clip.CaptureApi,
                ["video"] = clip.Mode == TraceMode.Video,
                ["prestarted"] = clip.Prestarted,
                ["framerate"] = clip.Framerate,
                ["captureFps"] = clip.CaptureFps,
                ["width"] = clip.Width,
                ["height"] = clip.Height,
                ["numFrames"] = clip.NumFrames,
                ["overflow"] = clip.Overflow,
                ["mergedPresents"] = clip.MergedPresents,
                ["baselineAgeMs"] = Math.Round(clip.BaselineAgeMs, 3),
                ["windowEndMs"] = Math.Round(clip.WindowEndMs, 3),
                ["events"] = clip.Events.Length,
                ["changedEvents"] = clip.ChangedEvents,
                ["auditFrames"] = clip.AuditFrames,
                ["auditMismatchPixels"] = clip.AuditMismatchPixels,
                ["videoOverflow"] = clip.VideoOverflow,
                ["deltaBytes"] = clip.DeltaBytes,
                ["privateBytesAtEnd"] = clip.PrivateBytesAtEnd
            };
            if (clip.DesktopImageInSystemMemory.HasValue)
            {
                info["desktopImageInSystemMemory"] = clip.DesktopImageInSystemMemory.Value;
            }
            return info;
        }

        private static void EncodeVideo(PerfClip clip, string videoPath, string ffmpegPath)
        {
            // Start FFmpeg process - pipe raw BGRA frames, output lossless H.264
            // -crf 0 enables lossless mode, -preset ultrafast for speed (lossless ignores quality tradeoffs)
            var ffmpegArgs = $"-y -f rawvideo -pixel_format bgra -video_size {clip.Width}x{clip.Height} -framerate {clip.Framerate} -i - -c:v libx264 -crf 0 -preset ultrafast -pix_fmt yuv444p \"{videoPath}\"";

            var psi = new ProcessStartInfo
            {
                FileName = ffmpegPath,
                Arguments = ffmpegArgs,
                UseShellExecute = false,
                RedirectStandardInput = true,
                RedirectStandardError = true,
                CreateNoWindow = true
            };

            using var ffmpeg = Process.Start(psi);
            if (ffmpeg == null)
            {
                throw new InvalidOperationException($" ERROR - Failed to start FFmpeg process at: {ffmpegPath}");
            }

            // Read stderr asynchronously to prevent blocking
            StringBuilder ffmpegOutput = new StringBuilder();
            ffmpeg.ErrorDataReceived += (sender, e) =>
            {
                if (!string.IsNullOrEmpty(e.Data))
                {
                    ffmpegOutput.AppendLine(e.Data);
                }
            };
            ffmpeg.BeginErrorReadLine();

            using (var stdin = ffmpeg.StandardInput.BaseStream)
            {
                int frameIndex = 0;
                foreach (int[] frame in RebuildFrames(clip))
                {
                    // Raw BGRA, 4 bytes per pixel
                    ReadOnlySpan<byte> frameBytes = MemoryMarshal.AsBytes(frame.AsSpan());

                    // Write the frame once, plus once for every grid slot it was held on screen
                    for (int j = 0; j <= clip.RepeatFrame[frameIndex]; j++)
                    {
                        stdin.Write(frameBytes);
                    }
                    frameIndex++;
                }
            }

            ffmpeg.WaitForExit();

            if (ffmpeg.ExitCode != 0)
            {
                Console.WriteLine($" ERROR - FFmpeg exited with code {ffmpeg.ExitCode}");
                Console.WriteLine(ffmpegOutput.ToString());
            }
            else
            {
                Console.WriteLine($"Lossless H.264 video saved to: {videoPath}");
            }
        }
    }
}
