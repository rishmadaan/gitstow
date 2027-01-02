# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read gitstow's own YAML files: names as typed, and no name used twice."""

from __future__ import annotations

from typing import TextIO

import yaml

_TEXT = "tag:yaml.org,2002:str"


class _Names(yaml.SafeLoader):
    """Every name is the text that was typed. YAML on its own reads 2048, 001 and true as a number, 1 and a
    yes, so one repo or workspace could go by two names. And PyYAML keeps only the last of two equal names,
    so the next save would drop the first.
    """

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            if key.value in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f'"{key.value}" is listed twice; join the two, then run gitstow again', key.start_mark
                )
            seen.add(key.value)
            if key.value != "<<":
                key.tag = _TEXT
            if key.value == "label" and isinstance(value, yaml.ScalarNode):
                value.tag = _TEXT  # a workspace's label is the name its repos are filed under
        return super().construct_mapping(node, deep)


def read_yaml(stream: TextIO) -> object:
    return yaml.load(stream, Loader=_Names)
