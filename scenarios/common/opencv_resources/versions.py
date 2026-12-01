# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import re


def selected_versions(value):
    if value == 'both':
        return ('4.x', '5.x')
    if value in ('4.x', '5.x') or re.fullmatch(r'[0-9a-f]{40}', value):
        return (value,)
    if re.fullmatch(r'[0-9]+\.[0-9]+', value):
        value += '.0'
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9]+)?', value):
        raise ValueError('opencv_version must be both, 4.x, 5.x, a release (e.g. 4.10.0) or a full commit SHA.')
    return (value,)


def prepared_commit(output):
    commits = re.findall(r'^HOBL_OPENCV_COMMIT=([0-9a-f]{40})\r?$', output, re.MULTILINE)
    if len(commits) != 1:
        raise ValueError('OpenCV setup did not report exactly one prepared commit.')
    return commits[0]


def prepared_group(output):
    def field(name, pattern):
        values = re.findall(rf'^HOBL_OPENCV_{name}=({pattern})\r?$', output, re.MULTILINE)
        if len(values) != 1:
            raise ValueError(f'OpenCV setup did not report exactly one {name}.')
        return values[0]

    return dict(opencv_commit=prepared_commit(output), group=field('GROUP', '[0-9a-f]{16}'),
                workload_id=field('WORKLOAD', '[0-9a-f]{64}'), architecture=field('ARCH', 'x64|arm64|x86_64'),
                device_hostname=field('HOST', r'[^\r\n]+'), parallel_jobs=field('JOBS', 'default|[1-9][0-9]*'),
                c_compiler=field('CC', r'[^\r\n]+'), cxx_compiler=field('CXX', r'[^\r\n]+'))
