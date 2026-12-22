# macOS OpenCV Release build

This scenario defaults to Ninja + Apple Clang and the shared Windows/macOS
`aligned_workload` recipe, which enables `opencv_world`, examples, the OpenEXR
codec and the SDK-backed Orbbec camera backend. The first setup provisions
the dependencies before timing. Building does not require a connected camera.
See the [common operator guide](../../windows/opencv_build/README.md)
for source pins, independent compiler/generator selection, per-loop data,
report naming and Excel summaries. To replay the historical Mac workload:

```text
mac_opencv_build:opencv_version=4.10.0 mac_opencv_build:build_config=legacy mac_opencv_build:build_tool=make mac_opencv_build:compiler=apple-clang
```

The historical Make result is a separate configuration from a Ninja build.
For independent Make and Ninja references with stage, module and file timings, use the
[paired or five-stack offline comparison](../../windows/opencv_build/README.md#compare-build-parts-offline).

For hosted runs, use the [separate Mac plan row](../../windows/opencv_build/README.md#run-from-a-lab-plan).
Set `mac_opencv_build:workspace_volume=APFS` to verify the source and build mount
before timing; a report name ending in `apfs` alone is not storage evidence.
Compare the extracted Mac and Windows **run folders** with the
[offline archive checker](../../windows/opencv_build/README.md#compare-the-same-work).
