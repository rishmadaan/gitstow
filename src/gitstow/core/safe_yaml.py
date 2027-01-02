# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read gitstow's own YAML files: names as typed, and no name used twice."""

from __future__ import annotations

from typing import TextIO

import yaml


class _Names(yaml.SafeLoader):
    """Every name is the text that was typed. YAML on its own reads 2048, 001 and true as a number, 1 and a
    yes, so one repo or workspace could go by two names. And PyYAML keeps only the last of two equal names,
    so the next save would drop the first.
    """

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                if key.value in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f'"{key.value}" is listed twice; join the two, then run gitstow again', key.start_mark
                    )
                seen.add(key.value)
        self.flatten_mapping(node)  # `<<` first, so that names merged in are text too
        # A workspace's label is the name its repos are filed under.
        node.value = [
            (_as_text(key), _as_text(value) if key.value == "label" else value) for key, value in node.value
        ]
        return super().construct_mapping(node, deep)


def _as_text(node: yaml.Node) -> yaml.Node:
    """A copy: an alias (`*name`) elsewhere in the file can share the node."""
    if not isinstance(node, yaml.ScalarNode):
        return node
    return yaml.ScalarNode("tag:yaml.org,2002:str", node.value, node.start_mark, node.end_mark)


def read_yaml(stream: TextIO) -> object:
    return yaml.load(stream, Loader=_Names)
