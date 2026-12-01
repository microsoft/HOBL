# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

from core.parameters import Params
from scenarios.windows.opencv_build.opencv_build import OpencvBuild


class OpencvBuildNinja(OpencvBuild):
    module = __module__.split('.')[-1]
    resources = module + '_resources'
    prep_version = '2'

    Params.setDefault(module, 'loops', '1')
