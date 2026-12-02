# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([ValidateNotNullOrEmpty()][string]$VolumePath)

$ErrorActionPreference = 'Stop'
# Discovery also runs on fresh DUTs, before pyenv or Python is installed.
if (-not ('HoblFastApiDevVolume' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

public static class HoblFastApiDevVolume {
    [StructLayout(LayoutKind.Sequential)]
    private struct VolumeState { public uint Flags, Mask, Version, Reserved; }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    private static extern SafeFileHandle CreateFileW(string path, uint access, FileShare share,
        IntPtr security, FileMode mode, uint flags, IntPtr template);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    private static extern bool DeviceIoControl(SafeFileHandle h, uint code, ref VolumeState input,
        int inputSize, out VolumeState output, int outputSize, out uint bytes, IntPtr overlapped);

    public static bool IsDevDrive(string volumeRoot) {
        // FSCTL_QUERY_PERSISTENT_VOLUME_STATE and PERSISTENT_VOLUME_STATE_DEV_VOLUME (winioctl.h).
        const uint queryPersistentVolumeState = 0x9023c, devVolume = 0x2000;
        const uint readAttributes = 0x80, backupSemantics = 0x02000000;
        var input = new VolumeState { Mask = devVolume, Version = 1 };
        int size = Marshal.SizeOf<VolumeState>();
        using (var h = CreateFileW(volumeRoot, readAttributes, FileShare.ReadWrite | FileShare.Delete,
                                   IntPtr.Zero, FileMode.Open, backupSemantics, IntPtr.Zero)) {
            VolumeState output;
            uint bytes;
            if (h.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
            if (!DeviceIoControl(h, queryPersistentVolumeState, ref input, size, out output, size,
                                 out bytes, IntPtr.Zero)) {
                var error = new Win32Exception(Marshal.GetLastWin32Error());
                // Filesystems/OS versions without this flag can reject the query itself.
                if (error.NativeErrorCode == 1 || error.NativeErrorCode == 50 || error.NativeErrorCode == 87)
                    return false;
                throw new IOException("Cannot read Dev Drive state for " + volumeRoot + ": " + error.Message, error);
            }
            if (bytes != size) throw new IOException("Incomplete volume state for " + volumeRoot);
            return (output.Flags & devVolume) != 0;
        }
    }
}
'@
}

if ($VolumePath) { return [HoblFastApiDevVolume]::IsDevDrive($VolumePath) }

Get-Volume | Where-Object {
    $_.DriveLetter -match '\A[A-Z]\z' -and $_.DriveType -eq 'Fixed' -and $_.FileSystem -eq 'ReFS' -and
        $_.Path -and (Test-Path -LiteralPath "$($_.DriveLetter):\" -PathType Container) -and
        [HoblFastApiDevVolume]::IsDevDrive($_.Path)
} | Sort-Object DriveLetter | ForEach-Object { "$($_.DriveLetter): $($_.Path)" }
