#if WINDOWS
using System;
using System.Diagnostics;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using Vortice.Direct3D;
using Vortice.Direct3D11;
using Vortice.DXGI;
using Vortice.Mathematics;
using static Vortice.Direct3D11.D3D11;

namespace InputInject;

internal enum DuplicationResult
{
    NewFrame,       // A desktop image was acquired (TryCaptureBgra32: and copied into the destination)
    Timeout,        // No desktop update arrived within the timeout
    PointerOnly,    // Only the mouse pointer changed; the desktop image did not
    AccessLost,     // The duplication has to be recreated (mode change, secure desktop, ...)
}

/// <summary>
/// A desktop image held by <see cref="DesktopDuplicationCapturer.AcquireFrame"/> until
/// <see cref="DesktopDuplicationCapturer.ReleaseFrame"/>.
/// </summary>
internal readonly struct AcquiredFrame
{
    public long PresentQpc { get; init; }        // When DWM presented the image (LastPresentTime)
    public long AcquiredQpc { get; init; }       // When AcquireNextFrame returned it
    public int AccumulatedFrames { get; init; }  // Desktop presents folded into it since the previous acquire
    public bool RectsCoalesced { get; init; }    // The rectangles may include unmodified pixels
    public bool MetadataMissing { get; init; }   // The rectangles weren't reported; the whole region is used
}

internal sealed class DesktopDuplicationCapturer : IDisposable
{
    /// <summary>Region-sized staging textures, so a copy can be queued while the previous one is read.</summary>
    public const int StagingSlots = 2;

    private readonly ID3D11Device _device;
    private readonly ID3D11DeviceContext _context;
    private readonly uint _outputIndex;
    private IDXGIOutputDuplication? _duplication;

    private readonly ID3D11Texture2D?[] _staging = new ID3D11Texture2D?[StagingSlots];
    private int _stagingWidth;
    private int _stagingHeight;

    // The frame held between AcquireFrame and ReleaseFrame.
    private IDXGIResource? _frameResource;
    private ID3D11Texture2D? _frameTexture;

    // Reused between frames for the move/dirty rectangles DXGI reports with each frame.
    private OutduplMoveRect[] _moveRects = new OutduplMoveRect[16];
    private Vortice.RawRect[] _dirtyRects = new Vortice.RawRect[64];

    // The held frame's rectangles that touch the region, clipped and region-relative.
    private RegionRect[] _regionRects = new RegionRect[64];
    private int _regionRectCount;

    /// <summary>
    /// Whether DXGI keeps the desktop image in system memory (IDXGIOutputDuplication::GetDesc), for the current
    /// duplication session. Logged only; the capture path doesn't depend on it.
    /// </summary>
    public bool? DesktopImageInSystemMemory { get; private set; }

    /// <summary>
    /// The held frame's move-destination and dirty rectangles that touch the region, clipped to it and relative to
    /// it. Empty if the frame didn't touch the region. The whole region if DXGI didn't report them.
    /// </summary>
    public ReadOnlySpan<RegionRect> Rects => _regionRects.AsSpan(0, _regionRectCount);

    public bool HasFrame => _frameResource is not null;

    public DesktopDuplicationCapturer(uint outputIndex)
    {
        // Note: this overload does not take a named "creationFlags" parameter in your Vortice version.
        // We pass BGRA support via DeviceCreationFlags.
        D3D11CreateDevice(
            adapter: null,
            driverType: DriverType.Hardware,
            flags: DeviceCreationFlags.BgraSupport,
            featureLevels: [],
            out ID3D11Device? device,
            out ID3D11DeviceContext? context).CheckError();

        _device = device ?? throw new InvalidOperationException("Failed to create D3D11 device.");
        _context = context ?? throw new InvalidOperationException("Failed to create D3D11 device context.");
        _outputIndex = outputIndex;
    }

    /// <summary>
    /// Creates the duplication session. Call before a capture burst.
    /// While a duplication session is active, DWM cannot use Direct Flip / MPO
    /// optimizations, which increases GPU power draw even when no frames are acquired.
    /// </summary>
    public void StartDuplication()
    {
        if (_duplication is not null)
            return;

        using var dxgiDevice = _device.QueryInterfaceOrNull<IDXGIDevice>()
            ?? throw new InvalidOperationException("Failed to query IDXGIDevice from D3D11 device.");

        using var adapter = dxgiDevice.GetAdapter();

        adapter.EnumOutputs(_outputIndex, out IDXGIOutput output).CheckError();
        using (output)
        {
            using var output1 = output.QueryInterfaceOrNull<IDXGIOutput1>()
                ?? throw new InvalidOperationException("Failed to query IDXGIOutput1.");

            _duplication = output1.DuplicateOutput(_device);
        }

        DesktopImageInSystemMemory = _duplication.Description.DesktopImageInSystemMemory;
    }

    /// <summary>
    /// Releases the duplication session and staging texture, allowing DWM to
    /// resume power-efficient Direct Flip / MPO composition.
    /// </summary>
    public void StopDuplication()
    {
        if (HasFrame)
        {
            try
            {
                ReleaseFrame();
            }
            catch (SharpGen.Runtime.SharpGenException)
            {
                // The duplication is being discarded, possibly after access was lost.
            }
        }

        ResetStagingTexture();

        _duplication?.Dispose();
        _duplication = null;
    }

    /// <summary>
    /// Waits up to <paramref name="timeoutMilliseconds"/> for the next desktop image and copies the region
    /// into <paramref name="destination"/>. Frames without a desktop present are never copied: right after
    /// DuplicateOutput, DXGI can deliver a pointer-only frame whose image isn't populated yet (black). Used for the
    /// baseline; the capture loop uses <see cref="AcquireFrame"/>.
    /// </summary>
    /// <param name="presentQpc">When DWM presented the copied image (LastPresentTime, QPC).</param>
    public DuplicationResult TryCaptureBgra32(int x, int y, int width, int height, Span<int> destination, uint timeoutMilliseconds, out long presentQpc)
    {
        presentQpc = 0;

        if (_duplication is null)
            throw new InvalidOperationException("Duplication session is not active. Call StartDuplication() first.");

        if (HasFrame)
            throw new InvalidOperationException("A frame is still held. Call ReleaseFrame() first.");

        if (width <= 0)
            throw new ArgumentOutOfRangeException(nameof(width));

        if (height <= 0)
            throw new ArgumentOutOfRangeException(nameof(height));

        if (destination.Length < width * height)
            throw new ArgumentException("Destination buffer is too small.", nameof(destination));

        SharpGen.Runtime.Result acquire = _duplication.AcquireNextFrame(timeoutMilliseconds, out OutduplFrameInfo frameInfo, out IDXGIResource? desktopResource);
        if (acquire.Code == Vortice.DXGI.ResultCode.WaitTimeout.Code)
            return DuplicationResult.Timeout;

        // DXGI_ERROR_ACCESS_LOST, or any other failure: the duplication has to be recreated.
        if (acquire.Failure)
            return DuplicationResult.AccessLost;

        try
        {
            if (desktopResource is null)
                return DuplicationResult.Timeout;

            using var resource = desktopResource;

            // LastPresentTime is 0 when only the mouse pointer was updated.
            if (frameInfo.LastPresentTime == 0)
                return DuplicationResult.PointerOnly;

            using var desktopTexture = resource.QueryInterfaceOrNull<ID3D11Texture2D>();
            if (desktopTexture is null)
                return DuplicationResult.Timeout;

            ID3D11Texture2D staging = EnsureStaging(0, desktopTexture, width, height);

            var srcBox = new Box(x, y, 0, x + width, y + height, 1);
            _context.CopySubresourceRegion(staging, 0, 0, 0, 0, desktopTexture, 0, srcBox);

            MappedSubresource mapped = _context.Map(staging, 0, MapMode.Read, Vortice.Direct3D11.MapFlags.None);

            try
            {
                int dstRowBytes = checked(width * 4);
                int srcRowBytes = (int)mapped.RowPitch;

                unsafe
                {
                    byte* srcBase = (byte*)mapped.DataPointer;

                    fixed (int* dstPixels = destination)
                    {
                        byte* dstBase = (byte*)dstPixels;

                        // Copy rows 
                        for (int row = 0; row < height; row++)
                        {
                            byte* srcRow = srcBase + (row * srcRowBytes);
                            byte* dstRow = dstBase + (row * dstRowBytes);

                            Buffer.MemoryCopy(srcRow, dstRow, dstRowBytes, dstRowBytes);
                        }

                        // Force A=0xFF in case the source is BGRX.
                        uint* p = (uint*)dstPixels;
                        int pixelCount = checked(width * height);

                        for (int i = 0; i < pixelCount; i++)
                        {
                            p[i] |= 0xFF000000u;
                        }
                    }
                }
            }
            finally
            {
                _context.Unmap(staging, 0);
            }

            presentQpc = frameInfo.LastPresentTime;
        }
        finally
        {
            _duplication.ReleaseFrame();
        }

        return DuplicationResult.NewFrame;
    }

    /// <summary>
    /// Waits up to <paramref name="timeoutMilliseconds"/> for the next desktop image and holds it until
    /// <see cref="ReleaseFrame"/>. Pointer-only frames (no desktop present) are released immediately. On
    /// <see cref="DuplicationResult.NewFrame"/>, <see cref="Rects"/> holds the frame's rectangles that touch the region;
    /// it is empty if the region didn't change, and the caller still has to release the frame.
    /// </summary>
    public DuplicationResult AcquireFrame(int x, int y, int width, int height, uint timeoutMilliseconds, out AcquiredFrame frame)
    {
        frame = default;
        _regionRectCount = 0;

        if (_duplication is null)
            throw new InvalidOperationException("Duplication session is not active. Call StartDuplication() first.");

        if (HasFrame)
            throw new InvalidOperationException("A frame is still held. Call ReleaseFrame() first.");

        SharpGen.Runtime.Result acquire = _duplication.AcquireNextFrame(timeoutMilliseconds, out OutduplFrameInfo frameInfo, out IDXGIResource? desktopResource);
        long acquiredQpc = Stopwatch.GetTimestamp();
        if (acquire.Code == Vortice.DXGI.ResultCode.WaitTimeout.Code)
            return DuplicationResult.Timeout;

        // DXGI_ERROR_ACCESS_LOST, or any other failure: the duplication has to be recreated.
        if (acquire.Failure)
            return DuplicationResult.AccessLost;

        bool hold = false;
        try
        {
            if (desktopResource is null)
                return DuplicationResult.Timeout;

            // LastPresentTime is 0 when only the mouse pointer was updated.
            if (frameInfo.LastPresentTime == 0)
                return DuplicationResult.PointerOnly;

            CollectRegionRects(_duplication, x, y, width, height, frameInfo.TotalMetadataBufferSize, out bool metadataMissing);

            frame = new AcquiredFrame
            {
                PresentQpc = frameInfo.LastPresentTime,
                AcquiredQpc = acquiredQpc,
                AccumulatedFrames = (int)frameInfo.AccumulatedFrames,
                RectsCoalesced = frameInfo.RectsCoalesced,
                MetadataMissing = metadataMissing
            };
            _frameResource = desktopResource;
            hold = true;
            return DuplicationResult.NewFrame;
        }
        finally
        {
            if (!hold)
            {
                desktopResource?.Dispose();
                _duplication.ReleaseFrame();
            }
        }
    }

    /// <summary>
    /// Queues GPU copies from the held frame into staging texture <paramref name="slot"/>, at the same
    /// region-relative positions: one copy per rectangle, or one copy of the whole region. Pixels outside the copied
    /// rectangles keep whatever the slot held before.
    /// </summary>
    public void CopyToStaging(int slot, int x, int y, int width, int height, ReadOnlySpan<RegionRect> rects, bool wholeRegion)
    {
        if (_frameResource is null)
            throw new InvalidOperationException("No frame is held. Call AcquireFrame() first.");

        _frameTexture ??= _frameResource.QueryInterface<ID3D11Texture2D>();
        ID3D11Texture2D staging = EnsureStaging(slot, _frameTexture, width, height);

        if (wholeRegion)
        {
            _context.CopySubresourceRegion(staging, 0, 0, 0, 0, _frameTexture, 0, new Box(x, y, 0, x + width, y + height, 1));
            return;
        }

        foreach (RegionRect rect in rects)
        {
            var srcBox = new Box(x + rect.X, y + rect.Y, 0, x + rect.Right, y + rect.Bottom, 1);
            _context.CopySubresourceRegion(staging, 0, (uint)rect.X, (uint)rect.Y, 0, _frameTexture, 0, srcBox);
        }
    }

    /// <summary>Maps staging texture <paramref name="slot"/> for reading, waiting for its queued copies.</summary>
    public MappedSubresource MapStaging(int slot)
    {
        ID3D11Texture2D staging = _staging[slot] ?? throw new InvalidOperationException($"Staging texture {slot} has not been created.");
        return _context.Map(staging, 0, MapMode.Read, Vortice.Direct3D11.MapFlags.None);
    }

    public void UnmapStaging(int slot)
    {
        ID3D11Texture2D staging = _staging[slot] ?? throw new InvalidOperationException($"Staging texture {slot} has not been created.");
        _context.Unmap(staging, 0);
    }

    /// <summary>Submits queued GPU work.</summary>
    public void Flush()
    {
        _context.Flush();
    }

    /// <summary>Releases the frame held by <see cref="AcquireFrame"/>, so DWM can update the desktop image.</summary>
    public void ReleaseFrame()
    {
        if (_frameResource is null)
            return;

        _frameTexture?.Dispose();
        _frameTexture = null;
        _frameResource.Dispose();
        _frameResource = null;
        _duplication?.ReleaseFrame();
    }

    /// <summary>
    /// Fills <see cref="Rects"/> with the acquired frame's move-destination and dirty rectangles that touch the region,
    /// clipped to it and made region-relative. If DXGI doesn't report the rectangles, the whole region is used so a
    /// real change is never missed, and <paramref name="metadataMissing"/> is set.
    /// </summary>
    private void CollectRegionRects(IDXGIOutputDuplication duplication, int x, int y, int width, int height, uint metadataSize, out bool metadataMissing)
    {
        _regionRectCount = 0;
        metadataMissing = false;

        if (metadataSize == 0)
        {
            UseWholeRegion(width, height, out metadataMissing);
            return;
        }

        // Move rectangles: content copied to DestinationRect. The area it left is reported as dirty.
        uint moveBytes;
        SharpGen.Runtime.Result result = duplication.GetFrameMoveRects(ByteSize(_moveRects), _moveRects, out moveBytes);
        if (result.Code == Vortice.DXGI.ResultCode.MoreData.Code)
        {
            _moveRects = new OutduplMoveRect[moveBytes / (uint)Unsafe.SizeOf<OutduplMoveRect>() + 1];
            result = duplication.GetFrameMoveRects(ByteSize(_moveRects), _moveRects, out moveBytes);
        }
        if (result.Failure)
        {
            UseWholeRegion(width, height, out metadataMissing);
            return;
        }

        int moveCount = (int)(moveBytes / (uint)Unsafe.SizeOf<OutduplMoveRect>());
        for (int i = 0; i < moveCount; i++)
        {
            Vortice.RawRect destination = _moveRects[i].DestinationRect;
            AddRegionRect(RegionRect.Clip(destination.Left, destination.Top, destination.Right, destination.Bottom, x, y, width, height));
        }

        // Dirty rectangles: content that was redrawn.
        uint dirtyBytes;
        result = duplication.GetFrameDirtyRects(ByteSize(_dirtyRects), _dirtyRects, out dirtyBytes);
        if (result.Code == Vortice.DXGI.ResultCode.MoreData.Code)
        {
            _dirtyRects = new Vortice.RawRect[dirtyBytes / (uint)Unsafe.SizeOf<Vortice.RawRect>() + 1];
            result = duplication.GetFrameDirtyRects(ByteSize(_dirtyRects), _dirtyRects, out dirtyBytes);
        }
        if (result.Failure)
        {
            UseWholeRegion(width, height, out metadataMissing);
            return;
        }

        int dirtyCount = (int)(dirtyBytes / (uint)Unsafe.SizeOf<Vortice.RawRect>());
        for (int i = 0; i < dirtyCount; i++)
        {
            Vortice.RawRect dirty = _dirtyRects[i];
            AddRegionRect(RegionRect.Clip(dirty.Left, dirty.Top, dirty.Right, dirty.Bottom, x, y, width, height));
        }
    }

    private void UseWholeRegion(int width, int height, out bool metadataMissing)
    {
        _regionRectCount = 0;
        AddRegionRect(new RegionRect(0, 0, width, height));
        metadataMissing = true;
    }

    private void AddRegionRect(RegionRect rect)
    {
        if (rect.IsEmpty)
            return;

        if (_regionRectCount == _regionRects.Length)
        {
            Array.Resize(ref _regionRects, _regionRects.Length * 2);
        }
        _regionRects[_regionRectCount++] = rect;
    }

    private static uint ByteSize<T>(T[] buffer) where T : struct => (uint)(buffer.Length * Unsafe.SizeOf<T>());

    // Creates every staging slot together, on the first copy (the baseline), so none is created during a trace.
    private ID3D11Texture2D EnsureStaging(int slot, ID3D11Texture2D desktopTexture, int width, int height)
    {
        if (_stagingWidth != width || _stagingHeight != height)
        {
            ResetStagingTexture();
            _stagingWidth = width;
            _stagingHeight = height;
        }

        ID3D11Texture2D? staging = _staging[slot];
        if (staging is not null)
            return staging;

        Texture2DDescription desc = desktopTexture.Description;
        desc.Width = (uint)width;
        desc.Height = (uint)height;
        desc.Usage = ResourceUsage.Staging;
        desc.BindFlags = BindFlags.None;
        desc.CPUAccessFlags = CpuAccessFlags.Read;
        desc.MiscFlags = ResourceOptionFlags.None;

        for (int i = 0; i < _staging.Length; i++)
        {
            _staging[i] ??= _device.CreateTexture2D(desc);
        }
        return _staging[slot]!;
    }

    public void ResetStagingTexture()
    {
        for (int i = 0; i < _staging.Length; i++)
        {
            _staging[i]?.Dispose();
            _staging[i] = null;
        }
        _stagingWidth = 0;
        _stagingHeight = 0;
    }

    public void Dispose()
    {
        StopDuplication();
        _context.Dispose();
        _device.Dispose();
    }
}
#endif