# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([ValidateSet('NTFS', 'ReFS')][string]$WorkspaceFileSystem)

. (Join-Path $PSScriptRoot 'opencv_build_ninja_common.ps1')
if (-not (Test-Path -LiteralPath $srcDir)) {
    New-Item -ItemType Directory -Force -Path $workDir | Out-Null
    git clone --quiet --depth 1 --branch 4.10.0 https://github.com/opencv/opencv.git $srcDir
    if ($LASTEXITCODE -ne 0) { throw ' ERROR - Could not fetch OpenCV 4.10.0.' }
}
Assert-OpenCvSource
$tools = @{}
foreach ($name in 'clang++', 'lld-link', 'llvm-ar', 'llvm-ranlib') {
    $tools[$name] = (Get-Item -LiteralPath (Join-Path $llvmBin "$name.exe")).FullName
}
Write-Host "OpenCV $opencvCommit; VS $vs; CMake $cmake; Ninja $ninja; LLVM $llvmBin ($triple)"
& $cmake --version
& $ninja --version
& $clang --version
& $tools['lld-link'] --version

# These are the Windows opencv_build feature selections at HOBL b31b5a5.
$options = @(
    '-DCMAKE_BUILD_TYPE=Release', '-DBUILD_opencv_world=ON',
    '-DWITH_ITT=OFF', '-DWITH_OPENCL=OFF', '-DWITH_OPENCLAMDBLAS=OFF', '-DWITH_OPENCLAMDFFT=OFF',
    '-DWITH_OPENCL_D3D11_NV=OFF', '-DWITH_DIRECTML=OFF', '-DWITH_DIRECTX=OFF', '-DWITH_ADE=OFF', '-DWITH_CAROTENE=OFF',
    '-DBUILD_opencv_python2=OFF', '-DBUILD_opencv_python3=OFF', '-DWITH_PYTHON=OFF',
    '-DBUILD_opencv_python_bindings_generator=OFF', '-DBUILD_opencv_python_tests=OFF',
    '-DOPENCV_SKIP_PYTHON_LOADER=ON', '-DOPENCV_PYTHON_SKIP_DETECTION=ON', '-DBUILD_PERF_TESTS=OFF', '-DBUILD_TESTS=OFF',
    '-DPYTHON_EXECUTABLE=', '-DPYTHON3_EXECUTABLE=', '-DPYTHON2_EXECUTABLE='
)
if ($arch -eq 'arm64') {
    # OpenCV 4.10's softfloat typedefs otherwise shadow Clang's NEON scalar types during delayed parsing.
    $options += '-DCMAKE_CXX_FLAGS=-fno-delayed-template-parsing'
} else {
    # Bundled WebP selects its SSE4.1 C kernels for the Windows x64 ABI even with the GNU Clang driver.
    $options += '-DCMAKE_C_FLAGS=-msse4.1'
}
& $cmake --fresh -S $srcDir -B $buildDir -G Ninja "-DCMAKE_MAKE_PROGRAM=$ninja" `
    "-DCMAKE_C_COMPILER=$clang" "-DCMAKE_CXX_COMPILER=$($tools['clang++'])" `
    "-DCMAKE_LINKER=$($tools['lld-link'])" '-DCMAKE_LINKER_TYPE=LLD' `
    "-DCMAKE_AR=$($tools['llvm-ar'])" "-DCMAKE_RANLIB=$($tools['llvm-ranlib'])" @options
if ($LASTEXITCODE -ne 0) { throw ' ERROR - OpenCV Ninja/LLVM configuration failed.' }
if ($WorkspaceFileSystem) {
    & $workspaceAudit -BuildDirectory $buildDir -ExpectedFileSystem $WorkspaceFileSystem -ExpectedDriveLetter $workspace.DriveLetter
}
