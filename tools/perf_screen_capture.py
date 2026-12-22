# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Template for creating a tool wrapper

import os
import logging
from core.app_scenario import Scenario
import core.call_rpc as rpc

class Tool(Scenario):
    '''
    A template that can be used for creating new tools.
    '''
    module = __module__.split('.')[-1]
    perf_path_name = "perf_screenshots"

    def initCallback(self, scenario):
        # Initialization code
        if self.platform.lower() == "windows":
            if not self._check_remote_file_exists("ffmpeg.exe"):
                self._upload("downloads\\ffmpeg_win64\\bin\\ffmpeg.exe", self.dut_exec_path)

        # Keep a pointer to the scenario that this tools is being run with
        self.scenario = scenario
        self.scenario._input_capture_spans = {}
        self.saved_clips = {}
        self.saved_output_stamps = {}

        logging.info("Perf Screen Capture Tool - Clearing capture memory")
        rpc.plugin_clear_captures(self.dut_ip, self.rpc_port, "InputInject")
        return

    def testBeginCallback(self):
        return

    def testEndCallback(self):

        spans = {trace_id: span for trace_id, span in self.scenario._input_capture_spans.items()
                 if self.saved_clips.get(trace_id) != span}
        for trace_id in spans:
            self.saved_clips.pop(trace_id, None)
            filename = os.path.join(self.perf_path_name, trace_id, "capture.mp4")
            self.saved_output_stamps[trace_id] = self.scenario._prepare_recording_outputs([filename])
        logging.info("Perf Screen Capture Tool - Writing screenshots to results directory")
        output_path = os.path.join(self.scenario.dut_data_path, self.perf_path_name)
        result = rpc.plugin_write_captures_to_disk(self.dut_ip, self.rpc_port, "InputInject", output_path)
        if result == "":
            logging.warning("InputInject did not confirm saving captures; recording timing omitted")
            return
        self.saved_clips.update(spans)
        return

    def dataReadyCallback(self):
        # You can do any post processing of data here.
        logging.info("Perf Screen Capture Tool - dataReadyCallback")
        for trace_id, span in self.saved_clips.items():
            if self.scenario._input_capture_spans.get(trace_id) != span:
                continue
            filename = os.path.join(self.perf_path_name, trace_id, "capture.mp4")
            path = os.path.join(self.scenario.result_dir, filename)
            if not os.path.isfile(path) or os.path.getsize(path) == 0:
                logging.warning("InputInject has no nonempty clip; recording timing omitted: %s", filename)
                continue
            self.scenario._register_recording_outputs([filename], span, self.saved_output_stamps[trace_id])
        return

    def cleanup(self):
        self.kill_proc()

    def kill_proc(self):
        rpc.plugin_stop_performance_capture(self.dut_ip, self.rpc_port, "InputInject")
        rpc.plugin_clear_captures(self.dut_ip, self.rpc_port, "InputInject")
