# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import re


def mixed_opencv_series(series_ids):
    """Unmarked studies use normal HOBL grouping; a marked OpenCV series needs matching peers."""
    ids = set(series_ids)
    if len(ids) != 1:
        return bool(ids)
    series = ids.pop()
    return series is not None and re.fullmatch(r'opencv-[0-9a-f]{20}', str(series)) is None
