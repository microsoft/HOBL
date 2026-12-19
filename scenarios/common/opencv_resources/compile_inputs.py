# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Read configure-time Release evidence from an archive; DUT paths are data, never local file names."""

import hashlib
import json
import logging
import ntpath
import posixpath
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath, PureWindowsPath


def verified_json(file, digest):
    if not digest or not file.is_file():
        raise ValueError(f'{file}: missing compile-input evidence; use a complete archive from the updated scenario')
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'{file}: SHA-256 does not match the scenario summary')
    return json.loads(data)


def source_location(roots):
    windows = bool(PureWindowsPath(roots['source']).drive)
    path_type, normalize = (PureWindowsPath, ntpath.normpath) if windows else (PurePosixPath, posixpath.normpath)
    build, source = (path_type(roots[k]) for k in ('build', 'source'))
    if not build.is_absolute() or not source.is_absolute():
        raise ValueError('Expected absolute DUT source and build roots')

    def location(raw):
        absolute = path_type(normalize(source / raw))
        if absolute.is_relative_to(build):
            return 'build/' + absolute.relative_to(build).as_posix()
        if absolute.is_relative_to(source):
            return 'source/' + absolute.relative_to(source).as_posix()
        return 'external/' + absolute.as_posix()

    return location


def configured_inputs(model, hashes, products, file):
    if model['stage'] != 'configure':
        raise ValueError(f'{file}: unexpected snapshot stage')
    location = source_location(model['paths'])
    if not isinstance(hashes, dict) or not isinstance(model['generated'], dict) or hashes.keys() != model['generated'].keys():
        raise ValueError(f'{file}: generated-input list does not match the configured model')
    snapped = {location(k): v for k, v in hashes.items()}
    options, generated, seen = defaultdict(Counter), {}, set()
    for product in model['targets']:
        target = product['target']
        if target in seen:
            raise ValueError(f'{file}: duplicate target {target}')
        seen.add(target)
        groups = [(g['language'], tuple(f['fragment'] for f in g.get('compileCommandFragments', [])),
                   tuple(d['define'] for d in g.get('defines', []))) for g in product['groups']]
        for unit in product['units']:
            idx = unit['compileGroupIndex']
            if type(idx) is not int or not 0 <= idx < len(groups):
                raise ValueError(f'{file}: invalid compile group for {target}')
            lang, flags, defines = groups[idx]
            key = location(unit['path'])
            options[target, key, lang][flags, defines] += 1
            if key.startswith('build/') or unit.get('isGenerated'):
                sha = snapped[key]
                if sha is not None and not re.fullmatch('[0-9a-f]{64}', sha):
                    raise ValueError(f'{file}: invalid generated-source digest for {key}')
                if key in generated and generated[key] != sha:
                    raise ValueError(f'{file}: inconsistent snapshots for {key}')
                generated[key] = sha
    if seen != products or not options or generated.keys() != snapped.keys():
        raise ValueError(f'{file}: product list or compiled-source inventory is inconsistent')
    return options, generated


def by_source(options):
    pooled = defaultdict(Counter)
    for (_, path, lang), contexts in options.items():
        pooled[path, lang].update(contexts)
    return pooled


def first_option_delta(left, right):
    def example(values):
        value = min(values, default=None)
        if value is not None and len(value) > 160:
            value = value[:157] + '...'
        return repr(value)

    for i, label in enumerate(('fragment', 'definition')):
        a = {value for context in left for value in context[i]}
        b = {value for context in right for value in context[i]}
        if a != b:
            return f'{label} example: left only {example(a - b)}; right only {example(b - a)}'
    return 'The ordering, grouping or occurrence counts differ; inspect the recorded compile groups.'


def compare_inputs(left, right):
    ao, ag = left
    bo, bg = right
    a, b = (Counter({k: sum(v.values()) for k, v in opts.items()}) for opts in (ao, bo))
    af, bf = by_source(ao), by_source(bo)
    differences = []
    if a != b:
        if {k: sum(v.values()) for k, v in af.items()} == {k: sum(v.values()) for k, v in bf.items()}:
            logging.info('Source paths, languages and occurrence counts match across products; target membership differs.')
        for side, extra in (('left', a - b), ('right', b - a)):
            if extra:
                target, path, lang = min(extra)
                differences.append(f'{side} only: {sum(extra.values())} compiled source membership(s); '
                                   f'example: {target}: {path} ({lang})')
    changed = sorted(k for k in ag.keys() & bg.keys() if ag[k] and bg[k] and ag[k] != bg[k])
    unavailable = sorted({k for side in (ag, bg) for k, v in side.items() if v is None})
    for label, paths in (('left-only generated inputs', sorted(ag.keys() - bg.keys())),
                         ('right-only generated inputs', sorted(bg.keys() - ag.keys())),
                         ('generated inputs with differing post-build bytes', changed),
                         ('generated inputs without byte evidence after the build', unavailable)):
        if paths:
            differences.append(f'{label}: {len(paths)}; example: {paths[0]}')
    def settings_differ(x, y):
        return x.keys() != y.keys() or (sum(x.values()) == sum(y.values()) and x != y)

    changed_flags = sorted(k for k in af.keys() & bf.keys() if settings_differ(af[k], bf[k]))
    if changed_flags:
        key = changed_flags[0]
        differences.append(f'compiler fragments or definitions require review for {len(changed_flags)} shared '
                           f'source/language entries; example: {key[0]} ({key[1]}). {first_option_delta(af[key], bf[key])}')
    elif any(settings_differ(ao[k], bo[k]) for k in ao.keys() & bo.keys()):
        differences.append('The same pooled compiler settings are assigned to different targets; review their compile groups.')
    return differences
