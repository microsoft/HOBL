# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""DUT-side diagnostic build and CMake rule launcher; no HOBL or Python packages required."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


HERE = Path(__file__).resolve().parent


def windows_cpu_launcher(temp):
    exe = temp / 'PartCpu.exe'
    csc = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    subprocess.run([str(csc), '/nologo', '/target:exe', '/platform:anycpu', '/out:' + str(exe),
                    '/reference:System.Web.Extensions.dll', str(HERE / 'PartCpu.cs')], check=True)
    return exe


def compile_cpu(cmd, store):
    if os.name == 'nt':
        driver = shutil.which(cmd[0])
        if not driver:
            raise FileNotFoundError(cmd[0])
        receipt = Path(store) / (uuid.uuid4().hex + '.cpu')
        result = subprocess.call([os.environ['HOBL_PART_CPU_EXE'], *cmd[1:]],
                                 env={**os.environ, 'HOBL_PART_CPU_DRIVER': os.path.abspath(driver),
                                      'HOBL_PART_CPU_RECEIPT': str(receipt)})
        if result:
            return result, {}
        data = json.loads(receipt.read_bytes())
        receipt.unlink()
        # Keep framework startup and receipt serialization out of the Ninja file interval.
        return result, {k: data[k] for k in ('cpu', 'cpu_status', 'start', 'end')}
    # Each rule has its own single-use launcher. Only this launcher waits for
    # this command, so simultaneous builds cannot contribute to its counters.
    import resource
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    result = subprocess.call(cmd)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return result, dict(cpu_status='measured', cpu=dict(
        user_us=round((after.ru_utime - before.ru_utime) * 1e6),
        kernel_us=round((after.ru_stime - before.ru_stime) * 1e6)))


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
    result, counters = compile_cpu(cmd, store) if role == 'compile' else (subprocess.call(cmd), {})
    end = start + (time.perf_counter_ns() - tick) // 1000
    if result == 0:
        event = dict(role=role, target=target, sources=sources, start=start, end=end)
        event.update(counters)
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


def merge_msbuild_cpu(events, records):
    # The logger owns source identity. The proxy wraps exactly one child tree.
    # Join only unique, fully enclosed invocations from the same project/CL task.
    tasks = {}
    for event in events:
        if event.get('task', '').upper() == 'CL':
            tasks.setdefault(os.path.normcase(event['project']), []).append(event)
    joined = {}
    for record in records:
        matches = [e for e in tasks.get(os.path.normcase(record['project']), [])
                   if e['start'] <= record['start'] <= record['end'] <= e['end']]
        for event in matches:
            joined.setdefault(id(event), []).append(record if len(matches) == 1 else None)
    for event in events:
        if event['role'] != 'compile':
            continue
        found = joined.get(id(event), [])
        if len(event['sources']) == 1 and len(found) == 1 and found[0] is not None:
            event.update({k: found[0][k] for k in ('cpu', 'cpu_status')})
        else:
            event.update(cpu=None, cpu_status='no unique single-source compiler invocation')


def observe(cmd, tool, temp, extra_env=None, file_replay=False):
    start = time.time_ns() // 1000
    tick = time.perf_counter_ns()
    subprocess.run(cmd, check=True, env={**os.environ, 'HOBL_OPENCV_PART_EVENTS': str(temp), **(extra_env or {})})
    wall = (time.perf_counter_ns() - tick) // 1000
    if tool == 'msbuild':
        with (temp / 'tasks.jsonl').open(encoding='utf-8') as stream:
            events = [json.loads(line) for line in stream]
        if file_replay:
            merge_msbuild_cpu(events, (json.loads(p.read_bytes()) for p in temp.glob('*.cpu')))
        for event in events:
            event.pop('project')
            event.pop('task')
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
    trace = dict(unit='us', wall=wall, command=cmd, events=sorted(events, key=lambda e: (e['start'], e['end'])))
    if tool != 'msbuild' or file_replay:
        if not any(e.get('cpu_status') == 'measured' and len(e['sources']) == 1 for e in events):
            raise ValueError('Diagnostic build recorded no single-source compiler CPU times')
        trace['cpu_method'] = 'windows-job' if os.name == 'nt' else 'posix-waited-children'
    return trace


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
        cpu_env = {'HOBL_PART_CPU_EXE': str(windows_cpu_launcher(temp))} if os.name == 'nt' else {}
        data = observe(cmd, tool, temp, cpu_env)
        if tool == 'msbuild':
            # Keep the native batch timeline. Never divide a batch duration among its inputs.
            subprocess.run([cmake, '--build', '.', '--target', 'clean', '--config', 'Release'], check=True)
            # MultiToolTask ignores object-name batching; replay through ordinary CL tasks.
            replay_cmd = [arg for arg in cmd if not arg.lower().startswith(
                ('/p:multiproccl=', '/p:enableclservermode=', '/p:usemultitooltask='))]
            replay_cmd.extend(['/p:MultiProcCL=false', '/p:EnableClServerMode=false', '/p:UseMultiToolTask=false',
                               '/p:HoblCpuTools=' + str(temp),
                               '/p:ForceImportBeforeCppTargets=' + str(HERE / 'part_files.targets')])
            driver = os.environ.get('HOBL_PART_MSVC_COMPILER') or shutil.which('cl.exe')
            if not driver or not Path(driver).is_absolute() or not Path(driver).is_file():
                raise FileNotFoundError('MSVC compiler for file CPU replay: cl.exe')
            data['file_pass'] = observe(replay_cmd, tool, temp, {'HOBL_PART_CPU_DRIVER': driver}, file_replay=True)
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
