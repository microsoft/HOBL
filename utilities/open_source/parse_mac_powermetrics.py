# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import math
import plistlib
from pathlib import Path
from xml.parsers.expat import ExpatError


class MacPowermetricsParser:
    """Parses powermetrics plist file"""

    def __init__(self, file_path: str | Path):
        self.samples = []
        end_tag = b"</plist>"
        separators = b"\x00 \t\r\n"
        pending = b""

        with open(file_path, "rb") as file:
            while chunk := file.read(64 * 1024):
                pending += chunk
                while (end := pending.find(end_tag)) != -1:
                    end += len(end_tag)
                    document = pending[:end].strip(separators)
                    pending = pending[end:]
                    sample_number = len(self.samples)
                    try:
                        sample = plistlib.loads(document)
                    except (plistlib.InvalidFileException, ExpatError, ValueError) as error:
                        raise ValueError(
                            f"Cannot parse sample {sample_number}: {error}"
                        ) from error
                    self.samples.append(sample)

        if not self.samples:
            raise ValueError("No powermetrics samples found")

    def get_power_data(self) -> dict[str, float]:
        """Returns component power in W"""

        weighted_power = dict.fromkeys(("cpu", "gpu", "ane"), 0.0)
        total_duration = 0

        for sample_number, sample in enumerate(self.samples):
            duration = sample.get("elapsed_ns")
            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration <= 0
            ):
                raise ValueError(
                    f"Sample {sample_number}: elapsed_ns must be a finite, positive number"
                )
            processor = sample.get("processor")
            for component in weighted_power:
                field = f"{component}_power"
                power = processor.get(field)
                if (
                    isinstance(power, bool)
                    or not isinstance(power, (int, float))
                    or not math.isfinite(power)
                    or power < 0
                ):
                    raise ValueError(
                        f"Sample {sample_number}: {field} must be a finite, nonnegative number"
                    )
                weighted_power[component] += power * duration
            total_duration += duration

        return {
            component: value / total_duration / 1000
            for component, value in weighted_power.items()
        }
