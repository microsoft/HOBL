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


def measurements(revisions, loops):
    for loop in range(1, loops + 1):
        for version, commit in revisions.items():
            # Keep the canonical result filename for a single-version, single-loop job.
            suffix = '' if len(revisions) == loops == 1 else f'_{version}_loop{loop}'
            yield version, commit, loop, suffix
