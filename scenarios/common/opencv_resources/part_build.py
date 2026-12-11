# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""DUT-side diagnostic build and CMake rule launcher; no HOBL or Python packages required."""

import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


HERE = Path(__file__).resolve().parent


def action(role, target, detail, separator, *cmd):
    if separator != '--' or not cmd:
        raise ValueError(f'Invalid CMake diagnostic rule: {role} {target} {detail}')
    store = os.environ.get('HOBL_OPENCV_PART_EVENTS')
    if not store:
        return subprocess.call(cmd)
    sources = [os.path.abspath(detail)] if role == 'compile' else []
    if role == 'link' and detail == 'STATIC_LIBRARY':
        role = 'archive'
    start = time.time_ns() // 1000
    tick = time.perf_counter_ns()
    result = subprocess.call(cmd)
    end = start + (time.perf_counter_ns() - tick) // 1000
    if result == 0:
        event = dict(role=role, target=target, sources=sources, start=start, end=end)
        (Path(store) / (uuid.uuid4().hex + '.json')).write_text(json.dumps(event), encoding='utf-8')
    return result


def msbuild_logger(builder, temp):
    framework = Path(os.environ['SystemRoot']) / 'Microsoft.NET' / 'Framework' / 'v4.0.30319'
    logger = temp / 'PartLogger.dll'
    events = temp / 'tasks.jsonl'
    receipt = temp / 'framework-path.txt'
    subprocess.run([builder, str(HERE / 'PartLogger.proj'), '/nologo', '/v:quiet', '/t:ResolveLoggerFramework',
                    '/p:ReferenceFile=' + str(receipt)], check=True)
    reference = Path(receipt.read_text(encoding='utf-8-sig').strip())
    if not reference.is_absolute() or reference.name.lower() != 'microsoft.build.framework.dll' or not reference.is_file():
        raise ValueError(f'{builder} reported an unusable ILogger assembly: {reference}')
    print(f'OpenCV MSBuild logger reference: {reference}', flush=True)
    subprocess.run([str(framework / 'csc.exe'), '/nologo', '/target:library', '/out:' + str(logger),
                    '/reference:' + str(reference),
                    '/reference:System.Web.Extensions.dll', str(HERE / 'PartLogger.cs')], check=True)
    return ['/verbosity:diagnostic', '/consoleloggerparameters:ErrorsOnly', f'/logger:PartLogger,{logger};{events}']


def check_msbuild_logger(builder):
    with tempfile.TemporaryDirectory(prefix='hobl-parts-check-') as tmp:
        temp = Path(tmp)
        flags = msbuild_logger(builder, temp)
        subprocess.run([builder, str(HERE / 'PartLogger.proj'), '/nologo', '/t:CheckLogger', *flags], check=True)
        with (temp / 'tasks.jsonl').open(encoding='utf-8') as stream:
            events = [json.loads(line) for line in stream]
        if not any(e['role'] == 'custom' and e['target'] == 'PartLogger' and e['end'] >= e['start'] for e in events):
            raise ValueError(f'{builder} did not record the preflight Exec task with the diagnostic logger')
    print('OpenCV MSBuild logger preflight passed.', flush=True)
    return 0


def observe(cmd, tool, temp):
    start = time.time_ns() // 1000
    tick = time.perf_counter_ns()
    subprocess.run(cmd, check=True, env={**os.environ, 'HOBL_OPENCV_PART_EVENTS': str(temp)})
    wall = (time.perf_counter_ns() - tick) // 1000
    if tool == 'msbuild':
        with (temp / 'tasks.jsonl').open(encoding='utf-8') as stream:
            events = [json.loads(line) for line in stream]
    else:
        events = [json.loads(p.read_bytes()) for p in temp.glob('*.json')]
    if not any(e['role'] == 'compile' and e['sources'] for e in events) or not any(e['role'] == 'link' for e in events):
        counts = {role: sorted({len(e['sources']) for e in events if e['role'] == role})
                  for role in sorted({e['role'] for e in events})}
        raise ValueError(f'Missing source-level compile or link events; observed source counts per role: {counts}')
    for event in events:
        event['start'] -= start
        event['end'] -= start
        if not 0 <= event['start'] <= event['end'] <= wall:
            raise ValueError(f'Diagnostic event outside the build clock: {event}')
    return dict(unit='us', wall=wall, command=cmd, events=sorted(events, key=lambda e: (e['start'], e['end'])))


def build(cmake, builder, tool, jobs, archive, group, commit, loop, *msbuild_args):
    if msbuild_args and tool != 'msbuild':
        raise ValueError('MSBuild scheduling properties require the MSBuild generator')
    cmd = [cmake, '--build', '.', '--config', 'Release', '--parallel', jobs]
    with tempfile.TemporaryDirectory(prefix='hobl-parts-', dir='.') as tmp:
        temp = Path(tmp).resolve()
        if tool == 'msbuild':
            cmd.extend(['--', *msbuild_logger(builder, temp), *msbuild_args])
        elif tool not in ('ninja', 'make'):
            raise ValueError(f'Unexpected diagnostic generator: {tool}')
        data = observe(cmd, tool, temp)
        if tool == 'msbuild' and any(e['role'] == 'compile' and len(e['sources']) > 1 for e in data['events']):
            # Keep the native batch timeline. Never divide a batch duration among its inputs.
            subprocess.run([cmake, '--build', '.', '--target', 'clean', '--config', 'Release'], check=True)
            # Only the single-file replay replaces MultiToolTask batching; keep the native pass intact.
            replay = ['/p:MultiProcCL=false' if arg.lower() == '/p:multiproccl=true' else arg for arg in cmd]
            replay.append('/p:ForceImportBeforeCppTargets=' + str(HERE / 'part_files.targets'))
            data['file_pass'] = observe(replay, tool, temp)
            def membership(trace):
                return sorted((e['target'], s) for e in trace['events'] if e['role'] == 'compile' for s in e['sources'])
            if membership(data) != membership(data['file_pass']):
                raise ValueError('File replay compiled different inputs from the native MSBuild pass')
            if not any(e['role'] == 'compile' and len(e['sources']) == 1 for e in data['file_pass']['events']):
                raise ValueError('MSBuild file replay did not yield any single-source compile tasks')
    data.update(schema=1, group=group, opencv_commit=commit, loop=int(loop), build_tool=tool)
    Path(archive).write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
    return 0


if __name__ == '__main__':
    result = {'action': action, 'build': build, 'check-msbuild': check_msbuild_logger}[sys.argv[1]](*sys.argv[2:])
    sys.exit(128 - result if result < 0 else result)
