// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

using System.Runtime.CompilerServices;
using System.Runtime.Intrinsics;

namespace InputInject
{
    /// <summary>
    /// What a trace records (see README.md).
    /// </summary>
    public enum TraceMode
    {
        /// <summary>Exact change detection, plus the changed areas needed to rebuild the clip's video.</summary>
        Video,
        /// <summary>Exact change detection, without video.</summary>
        Events,
    }

    public static class TraceModes
    {
        /// <summary>The mode's name, as used in the log.</summary>
        public static string ToName(this TraceMode mode) => mode switch
        {
            TraceMode.Video => "video",
            TraceMode.Events => "events",
            _ => throw new ArgumentOutOfRangeException(nameof(mode)),
        };
    }

    /// <summary>
    /// A rectangle in region coordinates: pixels from the trace region's top-left corner.
    /// </summary>
    public readonly struct RegionRect : IEquatable<RegionRect>
    {
        public RegionRect(int x, int y, int width, int height)
        {
            X = x;
            Y = y;
            Width = width;
            Height = height;
        }

        public int X { get; }
        public int Y { get; }
        public int Width { get; }
        public int Height { get; }
        public int Right => X + Width;
        public int Bottom => Y + Height;
        public bool IsEmpty => Width <= 0 || Height <= 0;
        public int Area => IsEmpty ? 0 : Width * Height;

        /// <summary>
        /// Clips a rectangle, given by its edges in capture-source coordinates, to the region at
        /// (<paramref name="regionX"/>, <paramref name="regionY"/>) and returns it relative to the region.
        /// Returns an empty rectangle if they don't overlap.
        /// </summary>
        public static RegionRect Clip(long left, long top, long right, long bottom, int regionX, int regionY, int regionWidth, int regionHeight)
        {
            long clippedLeft = Math.Max(left - regionX, 0);
            long clippedTop = Math.Max(top - regionY, 0);
            long clippedRight = Math.Min(right - regionX, regionWidth);
            long clippedBottom = Math.Min(bottom - regionY, regionHeight);
            if (clippedRight <= clippedLeft || clippedBottom <= clippedTop)
            {
                return default;
            }
            return new RegionRect((int)clippedLeft, (int)clippedTop, (int)(clippedRight - clippedLeft), (int)(clippedBottom - clippedTop));
        }

        public RegionRect Union(RegionRect other)
        {
            if (other.IsEmpty)
            {
                return this;
            }
            if (IsEmpty)
            {
                return other;
            }

            int x = Math.Min(X, other.X);
            int y = Math.Min(Y, other.Y);
            return new RegionRect(x, y, Math.Max(Right, other.Right) - x, Math.Max(Bottom, other.Bottom) - y);
        }

        public static RegionRect Bounds(ReadOnlySpan<RegionRect> rects)
        {
            RegionRect bounds = default;
            foreach (RegionRect rect in rects)
            {
                bounds = bounds.Union(rect);
            }
            return bounds;
        }

        public bool Equals(RegionRect other) => X == other.X && Y == other.Y && Width == other.Width && Height == other.Height;
        public override bool Equals(object? obj) => obj is RegionRect other && Equals(other);
        public override int GetHashCode() => HashCode.Combine(X, Y, Width, Height);
        public static bool operator ==(RegionRect left, RegionRect right) => left.Equals(right);
        public static bool operator !=(RegionRect left, RegionRect right) => !left.Equals(right);
        public override string ToString() => $"{X},{Y} {Width}x{Height}";
    }

    /// <summary>
    /// A frame that touched the trace region at or after time zero: one of the clip's regionEvents, with the
    /// present time in capture-clock ticks.
    /// </summary>
    public struct RegionEvent
    {
        /// <summary>When the compositor presented the frame, in capture-clock ticks.</summary>
        public long PresentTicks;
        /// <summary>At least one pixel changed.</summary>
        public bool Changed;
        /// <summary>Number of pixels that changed.</summary>
        public int ChangedPixels;
        /// <summary>Bounding box of the changed pixels.</summary>
        public RegionRect ChangedBounds;
        /// <summary>Number of dirty and move-destination rectangles that touched the region.</summary>
        public int DirtyRects;
        /// <summary>Bounding box of those rectangles.</summary>
        public RegionRect DirtyBounds;
        /// <summary>Desktop presents folded into this frame because it was acquired late (DXGI).</summary>
        public int AccumulatedFrames;
        /// <summary>DXGI coalesced the rectangles, so they may include unmodified pixels.</summary>
        public bool RectsCoalesced;
        /// <summary>The rectangles weren't reported, so the whole region was used.</summary>
        public bool MetadataMissing;
        /// <summary>First event after the capture session was recreated.</summary>
        public bool Restarted;
        /// <summary>Capture-thread time spent on the frame, in microseconds.</summary>
        public int ProcessUs;
        /// <summary>The event's changes are stored for the video (video mode).</summary>
        public bool InVideo;
    }

    /// <summary>
    /// An area stored in a <see cref="DeltaStore"/>: the new pixels of a rectangle that changed in one event.
    /// </summary>
    public readonly struct DeltaRecord
    {
        public DeltaRecord(int eventIndex, RegionRect area, int chunk, int offset)
        {
            EventIndex = eventIndex;
            Area = area;
            Chunk = chunk;
            Offset = offset;
        }

        public int EventIndex { get; }
        public RegionRect Area { get; }
        public int Chunk { get; }
        public int Offset { get; }
    }

    /// <summary>
    /// The change buffer for video mode. Holds only the changed areas of each event, in chunks allocated when a change
    /// needs room, so memory grows with what changed instead of with the length of the trace. There's no memory limit.
    /// An event's areas are stored together or not at all. Once an event doesn't fit, because an allocation failed or
    /// every event slot changed the whole region, nothing more is stored and <see cref="Overflow"/> is set, so the stored
    /// events always replay in order from the baseline. Not thread-safe.
    /// </summary>
    public sealed class DeltaStore
    {
        private const int MinChunkPixels = 1024 * 1024; // 4 MB

        private readonly List<int[]> _chunks = new();
        private int _lastChunkUsed;
        private long _allocatedPixels;
        private long _storedPixels;
        private DeltaRecord[] _records;
        private int _recordCount;

        /// <param name="pixelsPerFrame">Pixels in the trace region. No stored area is larger.</param>
        /// <param name="maxEvents">Event slots in the trace, which bounds how much can usefully be stored.</param>
        public DeltaStore(int pixelsPerFrame, int maxEvents)
        {
            if (pixelsPerFrame <= 0)
                throw new ArgumentOutOfRangeException(nameof(pixelsPerFrame));
            if (maxEvents < 1)
                throw new ArgumentOutOfRangeException(nameof(maxEvents));

            CapPixels = (long)maxEvents * pixelsPerFrame;
            ChunkPixels = (int)Math.Min(Math.Max(MinChunkPixels, pixelsPerFrame), CapPixels);
            _records = new DeltaRecord[Math.Clamp(maxEvents, 16, 4096)];
        }

        /// <summary>The most the trace could store: every event slot changing the whole region.</summary>
        public long CapPixels { get; }
        public int ChunkPixels { get; }
        public long CapBytes => CapPixels * sizeof(int);

        /// <summary>An event didn't fit under the cap. Nothing was stored from then on.</summary>
        public bool Overflow { get; private set; }

        /// <summary>
        /// Stops storing, for when the changes were recorded elsewhere (the macOS native recorder) and ran out of room.
        /// </summary>
        public void MarkOverflow()
        {
            Overflow = true;
        }

        /// <summary>Bytes of pixels stored.</summary>
        public long StoredBytes => _storedPixels * sizeof(int);

        /// <summary>Bytes of chunks currently allocated.</summary>
        public long AllocatedBytes => _allocatedPixels * sizeof(int);

        public int RecordCount => _recordCount;

        public ReadOnlySpan<DeltaRecord> Records => _records.AsSpan(0, _recordCount);

        public DeltaRecord GetRecord(int index)
        {
            if ((uint)index >= (uint)_recordCount)
                throw new ArgumentOutOfRangeException(nameof(index));
            return _records[index];
        }

        /// <summary>The stored pixels of a record: its area's rows, back to back.</summary>
        public ReadOnlySpan<int> GetPixels(in DeltaRecord record) => _chunks[record.Chunk].AsSpan(record.Offset, record.Area.Area);

        /// <summary>
        /// Writes a stored record's pixels into a region-sized image with the given row stride.
        /// </summary>
        public void ApplyTo(int recordIndex, Span<int> image, int imageStride)
        {
            DeltaRecord record = GetRecord(recordIndex);
            ReadOnlySpan<int> pixels = GetPixels(record);
            RegionRect area = record.Area;
            for (int row = 0; row < area.Height; row++)
            {
                pixels.Slice(row * area.Width, area.Width).CopyTo(image.Slice((area.Y + row) * imageStride + area.X, area.Width));
            }
        }

        /// <summary>
        /// Stores the given areas of a region-sized image, with a row stride of <paramref name="imageStride"/> pixels,
        /// for one event. Stores all of them or none.
        /// </summary>
        public bool TryAdd(int eventIndex, ReadOnlySpan<RegionRect> areas, ReadOnlySpan<int> image, int imageStride)
        {
            if (!TryReserve(eventIndex, areas, out int firstRecord))
            {
                return false;
            }

            for (int i = 0; i < areas.Length; i++)
            {
                DeltaRecord record = _records[firstRecord + i];
                RegionRect area = record.Area;
                Span<int> destination = _chunks[record.Chunk].AsSpan(record.Offset, area.Area);
                for (int row = 0; row < area.Height; row++)
                {
                    image.Slice((area.Y + row) * imageStride + area.X, area.Width).CopyTo(destination.Slice(row * area.Width, area.Width));
                }
            }
            return true;
        }

        /// <summary>
        /// Same as <see cref="TryAdd"/>, with each area's rows packed back to back in <paramref name="packedPixels"/>,
        /// in the order of <paramref name="areas"/>.
        /// </summary>
        public bool TryAddPacked(int eventIndex, ReadOnlySpan<RegionRect> areas, ReadOnlySpan<int> packedPixels)
        {
            long total = 0;
            foreach (RegionRect area in areas)
            {
                total += area.Area;
            }
            if (total > packedPixels.Length)
                throw new ArgumentException("Not enough pixels for the areas.", nameof(packedPixels));

            if (!TryReserve(eventIndex, areas, out int firstRecord))
            {
                return false;
            }

            int source = 0;
            for (int i = 0; i < areas.Length; i++)
            {
                DeltaRecord record = _records[firstRecord + i];
                int size = record.Area.Area;
                packedPixels.Slice(source, size).CopyTo(_chunks[record.Chunk].AsSpan(record.Offset, size));
                source += size;
            }
            return true;
        }

        /// <summary>
        /// Releases unused space once recording is done, so a clip holds only what it stored until it is written.
        /// </summary>
        public void TrimExcess()
        {
            int last = _chunks.Count - 1;
            if (last >= 0 && _lastChunkUsed < _chunks[last].Length)
            {
                int[] trimmed = GC.AllocateUninitializedArray<int>(_lastChunkUsed);
                Array.Copy(_chunks[last], trimmed, _lastChunkUsed);
                _allocatedPixels -= _chunks[last].Length - _lastChunkUsed;
                _chunks[last] = trimmed;
            }

            if (_recordCount < _records.Length)
            {
                Array.Resize(ref _records, _recordCount);
            }
        }

        // Places every area in the chunks, allocating new chunks under the cap, and adds their records. Either
        // everything is placed or nothing changes.
        private bool TryReserve(int eventIndex, ReadOnlySpan<RegionRect> areas, out int firstRecord)
        {
            firstRecord = _recordCount;
            if (Overflow)
            {
                return false;
            }

            // Plan the placement first, without changing anything. There are no chunks until the first change.
            int chunkLength = _chunks.Count > 0 ? _chunks[_chunks.Count - 1].Length : 0;
            int used = _lastChunkUsed;
            long allocated = _allocatedPixels;
            int newChunks = 0;
            foreach (RegionRect area in areas)
            {
                int size = area.Area;
                if (size == 0)
                    throw new ArgumentException("Areas must not be empty.", nameof(areas));

                if ((long)used + size > chunkLength)
                {
                    long nextLength = Math.Min(ChunkPixels, CapPixels - allocated);
                    if (nextLength < size)
                    {
                        Overflow = true;
                        return false;
                    }
                    chunkLength = (int)nextLength;
                    allocated += nextLength;
                    used = 0;
                    newChunks++;
                }
                used += size;
            }

            int[][] allocatedChunks = new int[newChunks][];
            try
            {
                long chunkAllocated = _allocatedPixels;
                for (int i = 0; i < newChunks; i++)
                {
                    int length = (int)Math.Min(ChunkPixels, CapPixels - chunkAllocated);
                    allocatedChunks[i] = GC.AllocateUninitializedArray<int>(length); // Not zeroed: only stored areas are read
                    chunkAllocated += length;
                }
            }
            catch (OutOfMemoryException)
            {
                Overflow = true;
                return false;
            }

            if (_recordCount + areas.Length > _records.Length)
            {
                Array.Resize(ref _records, Math.Max(_records.Length * 2, _recordCount + areas.Length));
            }

            foreach (int[] chunk in allocatedChunks)
            {
                _chunks.Add(chunk);
                _allocatedPixels += chunk.Length;
            }

            // Place the areas the same way the plan did. chunkIndex is -1 if this event starts the first chunk.
            int chunkIndex = _chunks.Count - 1 - newChunks;
            used = _lastChunkUsed;
            foreach (RegionRect area in areas)
            {
                int size = area.Area;
                if (chunkIndex < 0 || (long)used + size > _chunks[chunkIndex].Length)
                {
                    chunkIndex++;
                    used = 0;
                }
                _records[_recordCount++] = new DeltaRecord(eventIndex, area, chunkIndex, used);
                used += size;
                _storedPixels += size;
            }
            _lastChunkUsed = used;
            return true;
        }
    }

    /// <summary>
    /// Applies the per-frame algorithm (see README.md) for the managed capture loop on Windows, recording into a
    /// <see cref="CaptureTimeline"/>. macos/HoblScreenCapture.m implements the same algorithm natively.
    /// Not thread-safe: use from the single thread that delivers frames.
    /// </summary>
    /// <remarks>
    /// <list type="bullet">
    /// <item>The reference is the region's current image. Frames are compared with it exactly, as (pixel | 0xFF000000),
    /// over the frame's dirty rectangles only, and the new pixels are written into it.</item>
    /// <item>Frames presented before time zero only update the baseline: in video mode its image, and its time
    /// whenever something changed. Identical content keeps the time the baseline first appeared.</item>
    /// <item>Frames presented at or after time zero are recorded as events, including frames whose pixels didn't
    /// change. In video mode the changed area of each rectangle is stored in the <see cref="DeltaStore"/>.</item>
    /// <item>The first frame at or after time zero, and every <see cref="AuditInterval"/>th after it, is audited: the
    /// whole region is compared, to check that nothing changed outside the dirty rectangles.</item>
    /// </list>
    /// </remarks>
    public sealed class RegionRecorder
    {
        /// <summary>After the first frame at or after time zero, one frame in this many is audited.</summary>
        public const int AuditInterval = 60;

        private readonly CaptureTimeline _timeline;
        private readonly TraceMode _mode;
        private readonly int _width;
        private readonly int[] _reference;
        private readonly int[]? _baseline;
        private readonly DeltaStore? _deltas;
        private readonly RegionRect[] _wholeRegion;
        private RegionRect[] _areas = new RegionRect[16];

        private bool _hasBaseline;
        private long _baselineTicks;
        private int _eventCount;
        private bool _overflow;
        private int _mergedPresents;
        private int _auditCandidates;
        private int _auditFrames;
        private long _auditMismatchPixels;
        private bool _compareWholeNext;
        private bool _flagRestart;
        private bool _videoStopped;

        public RegionRecorder(CaptureTimeline timeline)
        {
            _timeline = timeline;
            _mode = timeline.Mode;
            _width = timeline.Width;
            _reference = timeline.Reference;
            _baseline = timeline.Baseline;
            _deltas = timeline.Deltas;
            _wholeRegion = new[] { new RegionRect(0, 0, timeline.Width, timeline.Height) };

            if (_mode == TraceMode.Video && (_baseline == null || _deltas == null))
                throw new ArgumentException("The timeline has no baseline image or change buffer.", nameof(timeline));
        }

        public TraceMode Mode => _mode;
        public bool HasBaseline => _hasBaseline;

        /// <summary>The whole region as a rectangle list.</summary>
        public ReadOnlySpan<RegionRect> WholeRegion => _wholeRegion;

        /// <summary>
        /// The next frame has to be applied with <see cref="WholeRegion"/>, whatever its rectangles: there's no
        /// baseline yet, or the capture session was recreated and continuity can't be assumed.
        /// </summary>
        public bool NeedsWholeRegion => !_hasBaseline || _compareWholeNext;

        /// <summary>
        /// Whether a frame presented at <paramref name="presentTicks"/> is due for an audit. If so, the caller copies
        /// the whole region and passes <c>audit: true</c> to <see cref="Apply"/>. Call it exactly once for each frame
        /// that will be applied without <see cref="NeedsWholeRegion"/>, in present order, before the frame is copied.
        /// Frames can be applied later, as long as they are applied in the same order.
        /// </summary>
        public bool ShouldAudit(long presentTicks)
        {
            if (!_hasBaseline || _compareWholeNext || _overflow || !IsAtOrAfterOrigin(presentTicks))
            {
                return false;
            }
            return _auditCandidates++ % AuditInterval == 0;
        }

        /// <summary>
        /// Records the baseline. The caller has already copied the whole region into
        /// <see cref="CaptureTimeline.Reference"/> with alpha forced to 0xFF.
        /// </summary>
        public void SetBaseline(long presentTicks)
        {
            if (_baseline != null)
            {
                Array.Copy(_reference, _baseline, _baseline.Length);
            }
            _baselineTicks = presentTicks;
            _hasBaseline = true;
        }

        /// <summary>
        /// The capture session was recreated: the next frame is compared over the whole region, and the next event is
        /// flagged as restarted.
        /// </summary>
        public void MarkRestarted()
        {
            _compareWholeNext = true;
            _flagRestart = true;
        }

        /// <summary>
        /// Applies one frame that touched the region.
        /// </summary>
        /// <param name="source">The region's pixels as BGRA or BGRX rows. Only the pixels in <paramref name="rects"/>
        /// are read, or all of them when <paramref name="audit"/> is set.</param>
        /// <param name="pitch">Bytes per row of <paramref name="source"/>.</param>
        /// <param name="rects">The frame's dirty and move-destination rectangles, clipped to the region and
        /// region-relative. <see cref="WholeRegion"/> when <see cref="NeedsWholeRegion"/> is set.</param>
        /// <param name="audit"><paramref name="source"/> holds the whole region, and pixels outside
        /// <paramref name="rects"/> are compared too.</param>
        /// <param name="presentTicks">When the compositor presented the frame, in capture-clock ticks.</param>
        /// <returns>The index of the event recorded for the frame, or -1 if none was.</returns>
        public unsafe int Apply(byte* source, int pitch, ReadOnlySpan<RegionRect> rects, bool audit, long presentTicks,
            int accumulatedFrames = 1, bool rectsCoalesced = false, bool metadataMissing = false)
        {
            if (rects.IsEmpty)
            {
                return -1;
            }

            if (source == null)
                throw new ArgumentNullException(nameof(source));

            if (NeedsWholeRegion && (rects.Length != 1 || rects[0] != _wholeRegion[0]))
                throw new ArgumentException("This frame has to be applied with the whole region.", nameof(rects));

            if (!_hasBaseline)
            {
                // The first frame delivered becomes the baseline, as the capture loop had none.
                CompareAndUpdate(source, pitch, _wholeRegion[0], null, out _);
                SetBaseline(presentTicks);
                _compareWholeNext = false;
                return -1;
            }
            _compareWholeNext = false;

            // Anything presented before time zero only updates the baseline. The comparison uses the present time, not
            // the arrival time, so a late-delivered pre-input frame can't leak in.
            if (!IsAtOrAfterOrigin(presentTicks))
            {
                bool changed = false;
                foreach (RegionRect rect in rects)
                {
                    changed |= CompareAndUpdate(source, pitch, rect, _baseline, out _) > 0;
                }

                // Identical content keeps the time the baseline first appeared.
                if (changed)
                {
                    _baselineTicks = presentTicks;
                }
                return -1;
            }

            if (_overflow)
            {
                return -1;
            }
            if (_eventCount >= _timeline.MaxEvents)
            {
                _overflow = true;
                _videoStopped = true;
                return -1;
            }

            if (accumulatedFrames > 1)
            {
                _mergedPresents += accumulatedFrames - 1;
            }

            RegionEvent recorded = new RegionEvent
            {
                PresentTicks = presentTicks,
                DirtyRects = rects.Length,
                DirtyBounds = RegionRect.Bounds(rects),
                AccumulatedFrames = accumulatedFrames,
                RectsCoalesced = rectsCoalesced,
                MetadataMissing = metadataMissing,
                Restarted = _flagRestart,
            };
            _flagRestart = false;

            int changedPixels = 0;
            int areaCount = 0;
            RegionRect changedBounds = default;
            foreach (RegionRect rect in rects)
            {
                int count = CompareAndUpdate(source, pitch, rect, null, out RegionRect box);
                if (count > 0)
                {
                    changedPixels += count;
                    changedBounds = changedBounds.Union(box);
                    AddArea(ref areaCount, box);
                }
            }

            if (audit)
            {
                // R is in sync now, so anything that still differs is outside the dirty rectangles. Bring the
                // reference back in sync and count it as a change.
                int mismatch = CompareAndUpdate(source, pitch, _wholeRegion[0], null, out RegionRect box);
                _auditFrames++;
                _auditMismatchPixels += mismatch;
                if (mismatch > 0)
                {
                    changedPixels += mismatch;
                    changedBounds = changedBounds.Union(box);
                    AddArea(ref areaCount, box);
                }
            }

            recorded.Changed = changedPixels > 0;
            recorded.ChangedPixels = changedPixels;
            recorded.ChangedBounds = changedBounds;

            if (_deltas != null && recorded.Changed && !_videoStopped)
            {
                recorded.InVideo = _deltas.TryAdd(_eventCount, _areas.AsSpan(0, areaCount), _reference, _width);
                _videoStopped = !recorded.InVideo;
            }

            _timeline.Events[_eventCount] = recorded;
            return _eventCount++;
        }

        /// <summary>
        /// Stores how long the capture thread spent on an event, in capture-clock ticks.
        /// </summary>
        public void SetProcessTime(int eventIndex, long elapsedTicks)
        {
            if (eventIndex < 0 || eventIndex >= _eventCount)
                throw new ArgumentOutOfRangeException(nameof(eventIndex));

            long us = Math.Max(0, elapsedTicks) * 1_000_000 / _timeline.TicksPerSecond;
            _timeline.Events[eventIndex].ProcessUs = (int)Math.Min(int.MaxValue, us);
        }

        public void Complete()
        {
            _timeline.SetRecorded(_hasBaseline, _baselineTicks, _eventCount, _overflow, _mergedPresents, _auditFrames, _auditMismatchPixels);
        }

        private bool IsAtOrAfterOrigin(long presentTicks)
        {
            long origin = _timeline.Origin;
            return origin != CaptureTimeline.Unset && presentTicks >= origin;
        }

        private void AddArea(ref int count, RegionRect area)
        {
            if (_deltas == null)
            {
                return;
            }
            if (count == _areas.Length)
            {
                Array.Resize(ref _areas, _areas.Length * 2);
            }
            _areas[count++] = area;
        }

        // Compares one rectangle of the source with the reference, writes the pixels that differ into the reference
        // (and into alsoWrite, if given), and returns how many differed and their bounding box.
        private unsafe int CompareAndUpdate(byte* source, int pitch, RegionRect rect, int[]? alsoWrite, out RegionRect box)
        {
            int count = 0;
            int minX = int.MaxValue;
            int minY = -1;
            int maxX = -1;
            int maxY = -1;

            fixed (int* referenceBase = _reference)
            fixed (int* alsoBase = alsoWrite)
            {
                for (int row = rect.Y; row < rect.Bottom; row++)
                {
                    uint* src = (uint*)(source + (long)row * pitch) + rect.X;
                    uint* reference = (uint*)referenceBase + (long)row * _width + rect.X;
                    uint* also = alsoBase == null ? null : (uint*)alsoBase + (long)row * _width + rect.X;
                    int first = -1;
                    int last = -1;
                    int column = 0;

                    if (Vector128.IsHardwareAccelerated)
                    {
                        Vector128<uint> alpha = Vector128.Create(0xFF000000u);
                        for (; column <= rect.Width - 4; column += 4)
                        {
                            if ((Vector128.Load(src + column) | alpha) == Vector128.Load(reference + column))
                            {
                                continue;
                            }
                            for (int i = column; i < column + 4; i++)
                            {
                                UpdatePixel(src, reference, also, i, ref first, ref last, ref count);
                            }
                        }
                    }
                    for (; column < rect.Width; column++)
                    {
                        UpdatePixel(src, reference, also, column, ref first, ref last, ref count);
                    }

                    if (first >= 0)
                    {
                        minX = Math.Min(minX, rect.X + first);
                        maxX = Math.Max(maxX, rect.X + last);
                        if (minY < 0)
                        {
                            minY = row;
                        }
                        maxY = row;
                    }
                }
            }

            box = count > 0 ? new RegionRect(minX, minY, maxX - minX + 1, maxY - minY + 1) : default;
            return count;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        private static unsafe void UpdatePixel(uint* source, uint* reference, uint* also, int column, ref int first, ref int last, ref int count)
        {
            uint value = source[column] | 0xFF000000u;
            if (value != reference[column])
            {
                reference[column] = value;
                if (also != null)
                {
                    also[column] = value;
                }
                if (first < 0)
                {
                    first = column;
                }
                last = column;
                count++;
            }
        }
    }
}
