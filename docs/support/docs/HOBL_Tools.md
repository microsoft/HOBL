# Tools

## audio_volume

Set specified audio volume.

Setting the 'volume' parameter will adjust the audio output volume accordingly.


<u>Parameters:</u>

`volume` - Desired audio output volume as a percentage (0-100) **Default:** `Unknown` 

## auto_charge

Turn off charger before scenario, turn it on after.

Gives the option to turn off charger before the scenario starts and turn it back on after the scenario ends.


<u>Parameters:</u>

`delay` - Delay in seconds before turning off the charger. **Default:** `5` 

`mode` - The charging mode, either 'DC' or 'AC'. If 'AC' is specified, the charger will not be turned off during scenario. **Default:** `DC` 

## auto_recharge

Pause run and recharge device when battery drops below [charge_threshold], then resume.

Monitors the battery level before each scenario and automatically recharges the device when it falls below the specified charge threshold. The device will resume normal operation once the battery reaches the resume threshold.


<u>Parameters:</u>

`charge_threshold` - The battery level percentage at which to start charging. **Default:** `40` 

`resume_threshold` - The battery level percentage at which to stop charging. **Default:** `95` 

`post_charge_delay` - How many seconds to wait after reaching the resume_threshold before disconnecting charger. **Default:** `1800` 

`charge_on_call` -  **Default:** `` 

`charge_off_call` -  **Default:** `` 

## battery_bar

Overlays a widget showing battery level.


<u>Parameters:</u>

`version` -  **Default:** `v1.0.0` 

## battery_stats

Deprecated.

## bat_logger

Surface only.  Logs battery details over time.

## call

Calls executables on the DUT, either blocking or non-blocking.


<u>Parameters:</u>

`executable` - Specify full path on DUT to file to be executed **Default:** `` 

`arguments` - Arguments to pass to the executable **Default:** `` 

`source_path` - Local path to the source file/folder to be copied to the DUT before the test **Default:** `` 

`results_path` - Path on the DUT where results will be stored and copied back after the test **Default:** `` 

`stop_command` - Command to stop the executable if it is non-blocking **Default:** `` 

`blocking` - Whether the call should be blocking ('True' or 'False') **Default:** `False` 

## collect_logs

Collect various system logs in the case of scenario failure.

Will collect various logs such as sleep study reports, battery reports, system event logs, and power shell logs.

## custom_trace

Allows a custom ETL trace to be recorded during the scenario.

Allows for multiple traces to be ran during the scenario or just a single trace.Modifying the parameters can customize the behavior of the ETL trace.


<u>Parameters:</u>

`providers` - ETL provider files to use **Default:** `power_light.wprp`  **Options:** `abl_perf.wprp, full_th.wprp, full_th_wpp.wprp, general_cpi_collector.wprp, GTPLight_CustomMemHardFaults.wprp, multimedia.wprp, perf_utc.wprp, pmu.wprp, power.wprp, power_heavy.wprp, power_light.wprp, power_memory.wprp, productivity_perf.wprp, stack_walk.wprp, thermal_power_light.wprp, utc_codemarkers.wprp, web_perf.wprp`

`trace_duration` - The duration of the trace in seconds **Default:** `300` 

`start_delay` - The start delay before the trace starts in seconds **Default:** `0` 

`enable_check` - Check the result of the trace. 0 = no check, 1 = check **Default:** `1`  **Options:** `0, 1`

`single_run` - Run the trace only once. 0 = no, 1 = yes **Default:** `0`  **Options:** `0, 1`

## debug_logs

Deprecated.


<u>Parameters:</u>

`bugreport` -  **Default:** `1` 

`appVersion` -  **Default:** `0` 

## detect_devices

Deprecated.

## display

Combined display settings tool. Configures one or more display properties
before a test. Initial values are saved to the DUT registry on first use
and only restored when display_restore=1 is set.

Only parameters that are explicitly provided are processed — empty parameters
are ignored, so the tool can be called for any subset of operations.


<u>Parameters:</u>

`als_adaptive_brightness` - Adaptive brightness (1=on, 0=off). **Default:** ``  **Options:** `0, 1`

`adaptive_color` - Adaptive color (1=on, 0=off). **Default:** ``  **Options:** `0, 1`

`content_adaptive_brightness` - CABC: Off, Always, or OnBatteryOnly. **Default:** ``  **Options:** `Off, Always, OnBatteryOnly`

`hdr` - HDR (1=on, 0=off). **Default:** ``  **Options:** `0, 1`

`hdr_auto` - Auto HDR (1=on, 0=off). **Default:** ``  **Options:** `0, 1`

`refresh_rate` - Refresh rate: 60, 120, or dynamic. **Default:** ``  **Options:** `60, 120, dynamic`

`brightness` - Brightness slider percentage or desired nits (e.g. 65, 65%, 150nits).  If you specify nits, the nits_map parameter will be used to determine the corresponding slider value. **Default:** `150nits` 

`nits_map` - Nits-to-slider mapping.  Use luminance meter to determine for specific device. **Default:** `100nits:50% 150nits:65%` 

`display_restore` - Restore all display settings to saved initial values (1=restore). **Default:** ``  **Options:** `0, 1`

## display_brightness

Map display brightness slider percentage to nits value specified by scenarios.


<u>Parameters:</u>

`brightness` - The desired display brightness, specified in nits (e.g., '150nits') **Default:** `150nits` 

`nits_map` - A mapping of nits values to corresponding brightness slider percentages (e.g., '100nits:50% 150nits:65%') **Default:** `100nits:50% 150nits:65%` 

## dumpcap

Dump Wireshark capture.

Utilizes Wireshark's dumpcap tool to capture network traffic on the specified interface.


<u>Parameters:</u>

`interface` - The network interface on which to capture traffic (e.g., 'Wi-Fi') **Default:** `Wi-Fi` 

## etl_trace

Collect ETL trace from specified [providers].

Collects ETL traces from the specified providers. Multiple providers can be specified, separated by spaces. 


<u>Parameters:</u>

`providers` - ETL provider files to use **Default:** ``  **Options:** `abl_perf.wprp, full_th.wprp, full_th_wpp.wprp, general_cpi_collector.wprp, GTPLight_CustomMemHardFaults.wprp, multimedia.wprp, perf_utc.wprp, pmu.wprp, power.wprp, power_heavy.wprp, power_light.wprp, power_memory.wprp, productivity_perf.wprp, stack_walk.wprp, thermal_power_light.wprp, utc_codemarkers.wprp, web_perf.wprp`

## frame_data

Collect and parse framerate and timing data.  Does not have a significant impact on power consumption.

## hard_reboot_prior

Initiate a hard reboot (long press power button) before each scenario.
Make sure this tool is listed first in the tool list so that it doesn't interrupt tracing or recording initiated by other tools.


<u>Parameters:</u>

`post_reboot_delay` - How many seconds to wait after reboot to let the system settle before continuing with the scenario. **Default:** `120` 

## kill_teams

Kill all instances of Teams processes.


<u>Parameters:</u>

`restart` -  **Default:** `0` 

## kill_widgets

Stops the Windows Widgets from running.

## live_translation

Setups up the Live Translation feature on the DUT.

## mac_powermetrics

macOS-only lightweight power measurement tool based on powermetrics.


<u>Parameters:</u>

`interval_ms` - powermetrics sample interval in ms. **Default:** `1000` 

`samplers` - powermetrics -s sampler list. Specify 'all' to get all samplers. **Default:** `battery,cpu_power,gpu_power,ane_power` 

`output_file` - Output filename written in dut_data_path. **Default:** `powertrace.plist` 

## media_perf

Deprecated.

Media perf tool for post processing of Media ETL traces using Media eXperience Analyzer
ETL trace should have been collected using MediaEngine.wprp profile


<u>Parameters:</u>

`autoxa_path` -  **Default:** `C:\"Media eXperience Analyzer\AutoXA.exe"` 

## mep_toggle

Enable/disable specified MEP features.

Before scenario starts specified MEP features will be toggled according to the configured parameters.


<u>Parameters:</u>

`framing` - framing feature ('0' for off, '1' for on). **Default:** `0` 

`eye_gaze` - eye gaze feature ('0' for off, '1' for on). **Default:** `0` 

`blur` - blur feature ('0' for off, '1' for on). **Default:** `0` 

`portraitlight` - portrait light feature ('0' for off, '1' for on). **Default:** `0` 

`creative` - creative feature ('0' for off, '1' for on). **Default:** `0` 

`standardframing` - standard framing sub-feature ('0' for off, '1' for on). **Default:** `0` 

`cinematicframing` - cinematic framing sub-feature ('0' for off, '1' for on). **Default:** `0` 

`portraitblur` - portrait blur sub-feature ('0' for off, '1' for on). **Default:** `0` 

`standardblur` - standard blur sub-feature ('0' for off, '1' for on). **Default:** `0` 

`standardeye` - standard eye sub-feature ('0' for off, '1' for on). **Default:** `0` 

`enhancedeye` - enhanced eye sub-feature ('0' for off, '1' for on). **Default:** `0` 

`illustrated` - illustrated sub-feature ('0' for off, '1' for on). **Default:** `0` 

`animated` - animated sub-feature ('0' for off, '1' for on). **Default:** `0` 

`watercolor` - watercolor sub-feature ('0' for off, '1' for on). **Default:** `0` 

## netsh

Get ETL trace of wns_client.

## network_ping

Deprecated.


<u>Parameters:</u>

`dut_ip` -  **Default:** `` 

## net_speed_test

Run speedtest.exe to gauge internet bandwidth.

## net_stat

Reports number of bytes transferred over Wi-Fi vs Cellular.

## perf

Calculates a MOS score from an abl_perf run.

Collects an ETL trace with abl_perf.wprp and will parse results from it to calculate a MOS score.


<u>Parameters:</u>

`provider` -  **Default:** `abl_perf.wprp` 

## perfmon_util

Trace specified performance counters that report utilization.


<u>Parameters:</u>

`include_processes` - Include counters for individual processes **Default:** `0`  **Options:** `0, 1`

`process_id_counter` - Process ID counter to use (per process) **Default:** `\Process(*)\ID Process` 

`process_cpu_counter` - Process CPU counter to use (per process) **Default:** `\Process(*)\% Processor Time` 

`process_mem_counter` - Process memory counter to use (per process) **Default:** `\Process(*)\Working Set` 

`cpu_counter` - CPU counter to use **Default:** `\Processor(_Total)\% Processor Time` 

`memory_counter` - Memory counter to use **Default:** `\Memory\Available Bytes` 

`gpu_counter` - GPU counter to use (per process, per instance) **Default:** `\GPU Engine(*engtype_3D)\Utilization Percentage` 

`npu_counter` - NPU counter to use (per process, per instance) **Default:** `\GPU Engine(*engtype_Compute)\Utilization Percentage` 

## perf_codemarker

Collects and processes code marker performance metrics.
Writes <testname>_PerfUtcMetrics.csv in the perf_utc results subdirectory.


<u>Parameters:</u>

`provider` - WPRP file to use for code marker traces. **Default:** `utc_codemarkers.wprp`  **Options:** `abl_perf.wprp, full_th.wprp, full_th_wpp.wprp, general_cpi_collector.wprp, GTPLight_CustomMemHardFaults.wprp, multimedia.wprp, perf_utc.wprp, pmu.wprp, power.wprp, power_heavy.wprp, power_light.wprp, power_memory.wprp, productivity_perf.wprp, stack_walk.wprp, thermal_power_light.wprp, utc_codemarkers.wprp, web_perf.wprp`

## perf_screen_capture

Performance screen capture tool for collecting and saving screenshots during performance tests.


<u>Parameters:</u>

`video` - Also record a video of each traced action, for debugging. 0 = no, 1 = yes **Default:** `0`  **Options:** `0, 1`

## perf_utc

Collects and processes UTC Perftrack scenarios
Writes <testname>_PerfUtcMetrics.csv in the perf_utc results subdirectory.


<u>Parameters:</u>

`provider` - WPRP file to use for UTC Perftrack traces. **Default:** `perf_utc.wprp`  **Options:** `abl_perf.wprp, full_th.wprp, full_th_wpp.wprp, general_cpi_collector.wprp, GTPLight_CustomMemHardFaults.wprp, multimedia.wprp, perf_utc.wprp, pmu.wprp, power.wprp, power_heavy.wprp, power_light.wprp, power_memory.wprp, productivity_perf.wprp, stack_walk.wprp, thermal_power_light.wprp, utc_codemarkers.wprp, web_perf.wprp`

`cm` - Use the ConsumerMultitaskerPTs.xml manifest. **Default:** `0` 

`enabled` - Enabled the UTC Perftrack tool. **Default:** `1` 

## phm

Run Intel's Power House Mountain tool.

Requires PHM to be installed on the DUT. Can be installed by running phm_prep scenario.
After PHM trace is completed, it will be copied back and results will be parsed. 


<u>Parameters:</u>

`node` -  **Default:** `C:\Program Files\nodejs\node.exe` 

`phm_args` -  **Default:** `!cpup` 

`phm_base_path` -  **Default:** `C:\Program Files\PowerhouseMountain\` 

`phm_server` -  **Default:** `app.js` 

`phm_trace` -  **Default:** `phm-client.js` 

`phm_dut_trace_path` -  **Default:** `C:\Program Files\PowerhouseMountain\traces` 

## pktmon_count

Count types of network packets transmitted and received.


<u>Parameters:</u>

`comp` -  **Default:** `` 

## pktmon_log

Use pktmon to log network traffic.


<u>Parameters:</u>

`comp` -  **Default:** `` 

## postures_screen_rotation

Deprecated.


<u>Parameters:</u>

`posture_code` -  **Default:** `5` 

## powercfg

Collect sleep study and battery reports.


<u>Parameters:</u>

`battery_report` -  **Default:** `1` 

## power_heavy

Collect and parse a detailed power trace.  Has a significant impact on power consumption.


<u>Parameters:</u>

`soc` -  **Default:** `` 

`wifi` -  **Default:** `` 

`memory` -  **Default:** `` 

`display` -  **Default:** `` 

`storage` -  **Default:** `` 

`total` -  **Default:** `` 

`total_active` -  **Default:** `` 

`total_standby` -  **Default:** `` 

## power_light

Collect and parse a lightweight power trace.  Does not have a significant impact on power consumption.


<u>Parameters:</u>

`soc` -  **Default:** `` 

`wifi` -  **Default:** `` 

`cellular` -  **Default:** `` 

`memory` -  **Default:** `` 

`backlight` -  **Default:** `` 

`display` -  **Default:** `` 

`storage` -  **Default:** `` 

`camera` -  **Default:** `` 

`audio` -  **Default:** `` 

`display_light` -  **Default:** `` 

`display_logic` -  **Default:** `` 

`sam` -  **Default:** `` 

`touch` -  **Default:** `` 

`trackpad` -  **Default:** `` 

`blade` -  **Default:** `` 

`keyboard` -  **Default:** `` 

`retimers` -  **Default:** `` 

`total` -  **Default:** `` 

`total_active` -  **Default:** `` 

`total_standby` -  **Default:** `` 

`provider` - WPRP file to use for power light traces. **Default:** `power_light.wprp`  **Options:** `power_light.wprp, thermal_power_light.wprp`

## power_mode

Switch to specified power mode (best power efficiency, recommended/balanced, better, best/best performance). Returns to last mode on test end.


<u>Parameters:</u>

`mode` - The power mode to switch to (best power efficiency, recommended/balanced, better, best performance). **Default:** `best power efficiency`  **Options:** `best power efficiency, recommended/balanced, better, best performance`

## ppm_core_parking_epp_sched

Opt-in Windows PPM tool (global:tools=+ppm_core_parking_epp_sched).
Temporarily adjusts AC core parking minimum cores (CPMINCORES/CPMINCORES1),
energy performance preference (PERFEPP/PERFEPP1), and heterogeneous
scheduling policy (SCHEDPOLICY/SHORTSCHEDPOLICY), then restores original
values on test end/cleanup.


<u>Parameters:</u>

`cp_min_cores` - Core parking min cores % for Class 0 and Class 1 (0-100). **Default:** `100` 

`epp` - Energy Performance Preference for Class 0 and Class 1 (0-100; 0=max performance). **Default:** `0` 

`sched_policy` - Heterogeneous thread scheduling policy for normal and short threads (0-5; 2=prefer performant). **Default:** `2` 

## random_fail

Randomly fail a test, for development/debug purposes.

## run_report

Generate a report for the test run.


<u>Parameters:</u>

`script` -  **Default:** `` 

`goals` -  **Default:** `` 

`template` -  **Default:** `` 

`report_level` -  **Default:** `2` 

`result_path` -  **Default:** `` 

`phase_power_type` -  **Default:** `Total` 

`fail_on` -  **Default:** `` 

`files` -  **Default:** `run_info.csv study_vars.csv rundown.csv *power_data.csv maxim_summary*.csv *power_light_summary.csv *e3_power_summary.csv *ConfigPre.csv *ConfigPost.csv *top_processes.csv *socwatch.csv *.csv` 

`name_prefix` -  **Default:** `` 

## screenshot

Record periodic screen shots, for debug purposes.


<u>Parameters:</u>

`pause` -  **Default:** `0` 

## screen_record

Records a screen cast from the DUT for debug purposes.  Has considerable power impact.


<u>Parameters:</u>

`device_index` - MacOS-only.  1 for older or non-Pro macbooks **Default:** `2`  **Options:** `1, 2`

## serialize_copyback

Deprecated.


<u>Parameters:</u>

`counter` -  **Default:** `900` 

`lock_path` -  **Default:** `` 

## socwatch

Run Intel's SOCWatch tool and parses results.


<u>Parameters:</u>

`delay` -  **Default:** `0` 

`additional_args` -  **Default:** `-f cpu-pkgc-dbg -f pcie -f platform-ltr -f panel-srr -f cpu-cstate -f cpu-pstate -f gfx-cstate -f gfx-pstate -f acpi-dstate -f sstate -f ddr-bw -f timer-resolution -f cpu-gpu-concurrency -f pch-slps0 -f pcie-lpm -f hw-gfx-pstate -f ddr-bw -f pch-ip-active-all -f pch-ip-status -f sys -f sa-freq -f pch-all` 

## stress_utc

Collects and processes UTC performance metrics for stress workloads.
Outputs a CSV with manifest id instead of Scenario name.


<u>Parameters:</u>

`provider` - WPRP file to use for UTC traces. **Default:** `GTPLight_CustomMemHardFaults.wprp`  **Options:** `abl_perf.wprp, full_th.wprp, full_th_wpp.wprp, general_cpi_collector.wprp, GTPLight_CustomMemHardFaults.wprp, multimedia.wprp, perf_utc.wprp, pmu.wprp, power.wprp, power_heavy.wprp, power_light.wprp, power_memory.wprp, productivity_perf.wprp, stack_walk.wprp, thermal_power_light.wprp, utc_codemarkers.wprp, web_perf.wprp`

## study_report

Generate a report for the study (all runs in the same study directory).


<u>Parameters:</u>

`result_path` -  **Default:** `` 

`template` -  **Default:** `docs\hobl_study_report_template.xlsx` 

`weights` -  **Default:** `` 

`trend` -  **Default:** `` 

`goals` -  **Default:** `` 

`adders` -  **Default:** `` 

`name` -  **Default:** `` 

`active_target` -  **Default:** `` 

`hobl_target` -  **Default:** `` 

`battery_capacity` -  **Default:** `` 

`battery_min_capacity` -  **Default:** `` 

`battery_derating` -  **Default:** `` 

`battery_reserve` -  **Default:** `` 

`os_shutdown_reserve` -  **Default:** `` 

`hibernate_timeout` -  **Default:** `` 

`hibernate_budget_target` -  **Default:** `` 

`device_name` -  **Default:** `` 

`comments` -  **Default:** `` 

`csv_path` -  **Default:** `` 

`enable_phase_report` -  **Default:** `1` 

`uploader` -  **Default:** `` 

## surface_logger

Surface-only.  Run SurfaceLogger tool for debug.


<u>Parameters:</u>

`start_args` -  **Default:** `-Start SSHLogs -Method Tracelog -Drivers SurfaceSerialHubDriver` 

`stop_args` -  **Default:** `-Stop SSHLogs -Method Tracelog` 

## system_deck

AMD-only.

## tearcheck

Check stdin for 'teardown' and end test when consumed

## thermal_daq

A tool for reading thermocouple data from a thermal DAQ server.


<u>Parameters:</u>

`thermal_daq_host` -  **Default:** `127.0.0.1` 

`thermal_daq_port` -  **Default:** `5000` 

`polling_interval` -  **Default:** `5` 

`channels` -  **Default:** `None` 

## timeout_wake

Deprecated. Wake the DUT on timeout.

## tool_template

A template that can be used for creating new tools.


<u>Parameters:</u>

`example_parameter` -  **Default:** `example value` 

## touch_activation

Surface-only.  Digitizer debug.


<u>Parameters:</u>

`single_touch_time` -  **Default:** `0` 

`multi_touch_time` -  **Default:** `48` 

`pen_track_time` -  **Default:** `0` 

`idle_time` -  **Default:** `12` 

`sid` -  **Default:** `3` 

`control_list` -  **Default:** `` 

`start_delay` -  **Default:** `0` 

`timer` -  **Default:** `` 

## ttd

Run TTD (Time Travel Debugging)


<u>Parameters:</u>

`start` - Start time during test execution in seconds. **Default:** `0` 

`end` - End time during test execution in seconds. **Default:** `0` 

`process` - Process to attach to. **Default:** `` 

## video_record

Record a video of the scenario using a camera attached to the Host USB, or an RTSP stream.


<u>Parameters:</u>

`camera_num` -  **Default:** `0` 

`rtsp_url` -  **Default:** `` 

`camera_name` -  **Default:** `` 

`fps` -  **Default:** `5` 

`xres` -  **Default:** `1920` 

`yres` -  **Default:** `1080` 

`quality` -  **Default:** `25` 

`rotation` -  **Default:** `0` 

`show` -  **Default:** `0` 

