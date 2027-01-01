# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read gitstow's own YAML files, refusing a name used twice."""

from __future__ import annotations

from typing import TextIO

import yaml


class _NoRepeats(yaml.SafeLoader):
    """PyYAML keeps only the last of two equal names, so the next save would drop the first."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                if key.value in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f'"{key.value}" is listed twice; join the two, then run gitstow again', key.start_mark
                    )
                seen.add(key.value)
        return super().construct_mapping(node, deep)


def read_yaml(stream: TextIO) -> object:
    return yaml.load(stream, Loader=_NoRepeats)
