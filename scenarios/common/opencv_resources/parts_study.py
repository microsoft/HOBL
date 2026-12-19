# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Run additional instrumented builds after all ordinary scores are on disk."""

import json
import re
from pathlib import Path, PureWindowsPath

from .deployment import capture_generated
from .results import loop_result
from .versions import prepared_group


PIN = '8b5e51541d6ae89aa8a122558d86cec67301eeca'
STACKS = (('msbuild', 'msvc'), ('ninja', 'msvc'), ('ninja', 'clang-cl'),
          ('make', 'apple-clang'), ('ninja', 'apple-clang'))


def prepared_parts_python(output):
    paths = re.findall(r'^HOBL_OPENCV_PART_PYTHON=([^"\r\n]+)\r?$', output, re.MULTILINE)
    if len(paths) != 1 or not PureWindowsPath(paths[0]).is_absolute() or PureWindowsPath(paths[0]).suffix.lower() != '.exe':
        raise ValueError(f'No unique absolute Windows DUT Python executable in attribution preflight: {output[-500:]}')
    return paths[0]


def collect_parts(scenario, invoke):
    count = scenario.config.get('part_loops')
    if not count:
        return
    base = scenario.groups[PIN]
    pinned = 'llvm_root' in scenario.config
    diag = prepared_group(scenario.configure_version(PIN, parts=True), pinned_llvm=pinned)
    if (diag['group'] == base['group'] or diag['opencv_commit'] != PIN or
            (pinned and diag['clang_cl_sha256'] != base['clang_cl_sha256']) or
            any(base[k] != diag[k] for k in ('workload_id', 'architecture', 'parallel_jobs', 'c_compiler',
                                             'cxx_compiler', 'device_hostname', 'cmake_executable'))):
        raise ValueError('Diagnostic tree must be separate and match the scored workload and tools')
    digests = []
    for loop in range(1, count + 1):
        receipt = loop_result(invoke(PIN, diag, 'parts', loop))
        if receipt['status'] != 'passed' or not re.fullmatch('[0-9a-f]{64}', receipt.get('parts_sha256', '')):
            raise ValueError(f'No verified diagnostic loop {loop}: {receipt}')
        digests.append(receipt['parts_sha256'])
    stamp = dict(schema=1, base_group=base['group'], run_id=scenario.testname, diagnostic=diag,
                 generated_inputs_id=capture_generated(scenario, diag), loops=digests)
    path = Path(scenario.result_dir) / 'opencv_raw' / base['group'] / 'parts-index.json'
    path.write_text(json.dumps(stamp, indent=2), encoding='utf-8')
