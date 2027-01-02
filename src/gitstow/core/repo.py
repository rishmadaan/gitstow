# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""Repo dataclass and RepoStore — CRUD for repos.yaml.

The RepoStore is the single interface for reading and writing per-repo metadata.
repos.yaml is central (~/.gitstow/repos.yaml), nested by workspace label.
"""

from __future__ import annotations

import contextlib
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

from gitstow.core.locking import file_lock
from gitstow.core.paths import get_repos_file
from gitstow.core.safe_yaml import read_yaml
from gitstow.core.url_parser import ParsedURL, same_repo, valid_segment


def _check_key(key: str) -> None:
    if not all(valid_segment(seg) for seg in key.split("/")):
        raise ValueError(f"'{key}' is not a safe folder path inside a workspace")


@dataclass
class Repo:
    """A managed git repository."""

    owner: str              # "anthropic" (may be "" for flat-layout repos)
    name: str               # "claude-code"
    remote_url: str         # "https://github.com/anthropic/claude-code.git"
    workspace: str = ""     # workspace label this repo belongs to
    frozen: bool = False
    tags: list[str] = field(default_factory=list)
    added: str = ""         # ISO date (YYYY-MM-DD)
    last_pulled: str = ""   # ISO datetime
    last_fetched: str = ""  # ISO datetime

    def __post_init__(self) -> None:
        # The key becomes a folder under the workspace: no Repo that could point
        # elsewhere (.., an absolute path, a drive letter) can exist.
        _check_key(f"{self.owner}/{self.name}" if self.owner else self.name)

    @property
    def key(self) -> str:
        """Unique identifier within a workspace: owner/repo or just name."""
        if self.owner:
            return f"{self.owner}/{self.name}"
        return self.name

    @property
    def global_key(self) -> str:
        """Globally unique identifier: workspace:key."""
        return f"{self.workspace}:{self.key}"

    def get_path(self, workspace_path: Path) -> Path:
        """Absolute path on disk, using the workspace's resolved path."""
        if self.owner:
            return workspace_path / self.owner / self.name
        return workspace_path / self.name

    def to_dict(self) -> dict:
        """Serialize for YAML (excludes owner/name/workspace — those are structural keys)."""
        return {
            "remote_url": self.remote_url,
            "frozen": self.frozen,
            "tags": self.tags,
            "added": self.added,
            "last_pulled": self.last_pulled,
            "last_fetched": self.last_fetched,
        }

    @classmethod
    def from_dict(cls, key: str, data: dict, workspace: str = "") -> Repo:
        """Deserialize from YAML entry. Raises ValueError for a key that is not a safe folder path."""
        _check_key(key)  # before splitting: "/abs" would otherwise lose its empty first segment
        parts = key.split("/", 1)
        owner = parts[0] if len(parts) > 1 else ""
        name = parts[1] if len(parts) > 1 else parts[0]
        return cls(
            owner=owner,
            name=name,
            remote_url=data.get("remote_url", ""),
            workspace=workspace,
            frozen=data.get("frozen", False),
            tags=data.get("tags", []),
            added=data.get("added", ""),
            last_pulled=data.get("last_pulled", ""),
            last_fetched=data.get("last_fetched", ""),
        )


def target_for(parsed: ParsedURL, layout: str, root: Path) -> tuple[str, str, Path]:
    """(owner, key, folder) a parsed URL takes in a workspace of `layout` rooted at `root`.

    Derived through a Repo, so the segment rule holds: every clone or register target
    comes from here, never from joining URL parts by hand.
    """
    repo = Repo(owner="" if layout == "flat" else parsed.owner, name=parsed.repo,
                remote_url=parsed.clone_url)
    return repo.owner, repo.key, repo.get_path(root)


def inside_workspace(path: Path, workspace_root: Path) -> bool:
    """Whether `path` resolves strictly inside `workspace_root`: the check every delete or move runs.

    Resolved, because a symlink inside the workspace can still point out of it.
    """
    resolved, root = path.resolve(), workspace_root.resolve()
    return resolved != root and resolved.is_relative_to(root)


def _is_legacy_format(data: dict) -> bool:
    """Detect old flat repos.yaml format (pre-workspace).

    Legacy format has repos directly at the top level, with their
    'remote_url'. New format has workspace labels at the top level, each
    containing a dict of repos. Old only when every entry that holds anything
    is such a repo, with a repo's fields and no others: the move to the new
    format rewrites the whole file.
    """
    fields = {"remote_url", "frozen", "tags", "added", "last_pulled", "last_fetched"}
    filled = [value for value in data.values() if value not in (None, [], {})]
    return bool(filled) and all(
        isinstance(value, dict) and isinstance(value.get("remote_url"), str) and fields >= value.keys()
        for value in filled
    )


# Every add surface answers a tracked record whose folder is gone with this; `remove`
# names that surface's way to untrack it.
MISSING_FOLDER_HINT = (
    "Tracked as {key}, but its folder is missing on disk. Remove it from gitstow "
    "({remove}), then add it again to re-clone."
)


class RepoStore:
    """CRUD operations on repos.yaml.

    repos.yaml is central (~/.gitstow/repos.yaml), nested by workspace label:

        oss:
          anthropic/claude-code:
            remote_url: ...
        active:
          gitstow:
            remote_url: ...
    """

    def __init__(self, path: Path | None = None):
        self._path = path or get_repos_file()
        self._repos: dict[str, Repo] = {}  # keyed by global_key (workspace:key)
        # Records gitstow cannot use (the key is not a safe folder path, or the entry
        # has no fields under it): hidden from every command,
        # written back verbatim (nothing lost), named by `gitstow doctor`.
        self._rejected: dict[str, dict[str, object]] = {}
        self._loaded = False
        self._in_bulk = False

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.load()

    def load(self) -> None:
        """Load repos from repos.yaml, handling both legacy and new formats."""
        self._repos = {}
        self._rejected = {}
        if not self._path.exists():
            self._loaded = True
            return

        with open(self._path) as f:
            data = read_yaml(f) or {}
        if not isinstance(data, dict):
            raise TypeError(f"{self._path} does not list workspaces by name. Correct it, then run gitstow again.")

        if _is_legacy_format(data):
            # Legacy flat format — wrap under "oss" workspace and re-save
            for key, repo_data in data.items():
                self._load_one("oss", key, repo_data)
            self._loaded = True
            self._write()  # migrate to new format on disk (atomic; lock-free is fine here)
            return

        # New nested format: {workspace_label: {repo_key: repo_data}}
        for ws_label, ws_repos in data.items():
            if ws_repos in (None, [], {}):
                self._rejected.setdefault(ws_label, {})  # nothing under it: keep the name
                continue
            if not isinstance(ws_repos, dict):
                raise TypeError(
                    f'In {self._path}, "{ws_label}" does not list its repos by name. Correct it, then run gitstow again.'
                )
            for key, repo_data in ws_repos.items():
                self._load_one(ws_label, key, repo_data)

        self._loaded = True

    def _load_one(self, ws_label: str, key: object, repo_data: object) -> None:
        if not repo_data or not isinstance(repo_data, dict):  # nothing filled in, or only an address
            self._rejected.setdefault(ws_label, {})[key] = repo_data
            return
        try:
            repo = Repo.from_dict(str(key), repo_data, workspace=ws_label)
        except ValueError:
            self._rejected.setdefault(ws_label, {})[key] = repo_data
            return
        self._repos[repo.global_key] = repo

    def rejected(self) -> list[tuple[str, str]]:
        """(workspace, key) of every record set aside on load: gitstow cannot use it."""
        self._ensure_loaded()
        return sorted((ws, str(key)) for ws, entries in self._rejected.items() for key in entries)

    def _lock_path(self) -> Path:
        return self._path.with_suffix(".lock")

    def _write(self) -> None:
        """Atomically serialize current state to disk. Caller holds the lock
        (or accepts last-writer-wins, e.g. the legacy-migration path)."""
        self._path.parent.mkdir(parents=True, exist_ok=True)

        by_workspace: dict[str, dict[str, dict]] = {}
        for repo in sorted(self._repos.values(), key=lambda r: r.global_key):
            ws = repo.workspace or "oss"
            if ws not in by_workspace:
                by_workspace[ws] = {}
            by_workspace[ws][repo.key] = repo.to_dict()
        for ws, entries in self._rejected.items():
            ws_entries = by_workspace.setdefault(ws, {})
            ws_entries = {**entries, **ws_entries}  # a repo added since under the same name wins
            by_workspace[ws] = {k: ws_entries[k] for k in sorted(ws_entries, key=str)}

        data = {k: by_workspace[k] for k in sorted(by_workspace)}
        tmp = self._path.with_name(self._path.name + ".tmp")
        with open(tmp, "w") as f:
            yaml.dump(data, f, default_flow_style=False, sort_keys=False)
        os.replace(tmp, self._path)

    def save(self) -> None:
        """Write repos to repos.yaml in nested workspace format."""
        with file_lock(self._lock_path()):
            self._write()

    @contextlib.contextmanager
    def bulk(self):
        """Batch many mutations into ONE locked read-modify-write cycle.

        Bulk operations (pull/fetch all) stamp N timestamps; without this,
        each stamp is a full locked reload-mutate-rewrite of repos.yaml. Inside
        this block, add/remove/update mutate in memory and the single write
        happens on exit.

        Holds the lock for the whole block and sets _in_bulk so the inner
        mutators become lock-free (flock is per-open-file-description — a nested
        acquisition on a new fd would self-deadlock). Not re-entrant: nesting
        bulk() calls would attempt a second lock on a new fd and deadlock, so
        callers must not nest bulk() blocks.
        """
        with file_lock(self._lock_path()):
            self.load()
            self._in_bulk = True
            try:
                yield self
            finally:
                self._in_bulk = False
                self._write()

    @contextlib.contextmanager
    def _mutate(self):
        """Locked read-modify-write cycle: reload fresh state, apply the
        caller's mutation, write atomically. Prevents lost updates when the
        CLI and web UI run concurrently.

        Inside bulk(), the lock is already held and the write is deferred to
        block exit, so this becomes a bare yield (no nested lock, no write)."""
        if self._in_bulk:
            yield
            return
        with file_lock(self._lock_path()):
            self.load()
            yield
            self._write()

    def add(self, repo: Repo) -> None:
        """Add a repo. Overwrites if global_key already exists."""
        with self._mutate():
            if not repo.added:
                repo.added = datetime.now().strftime("%Y-%m-%d")
            self._repos[repo.global_key] = repo

    def remove(self, key: str, workspace: str | None = None) -> bool:
        """Remove a repo by key. If workspace is None, tries to find a unique match."""
        with self._mutate():
            global_key = self._resolve_global_key(key, workspace)
            if global_key and global_key in self._repos:
                del self._repos[global_key]
                return True
            return False

    def get(self, key: str, workspace: str | None = None) -> Repo | None:
        """Get a repo by key. If workspace is None, tries to find a unique match."""
        self._ensure_loaded()
        global_key = self._resolve_global_key(key, workspace)
        if global_key:
            return self._repos.get(global_key)
        return None

    def find_tracked(self, key: str, workspace: str, remote_url: str,
                     default_host: str) -> Repo | None:
        """The record for this repo in `workspace`: by key, else by remote identity.

        The second lookup finds the same repo tracked under another key (e.g. an
        Azure SSH `v3/...` key from before 0.9.0), so an add never clones a second copy.
        """
        return self.get(key, workspace=workspace) or next(
            (r for r in self.list_by_workspace(workspace)
             if r.remote_url and same_repo(r.remote_url, remote_url, default_host)), None)

    def find_all(self, key: str) -> list[Repo]:
        """Find all repos matching a key across all workspaces."""
        self._ensure_loaded()
        return [r for r in self._repos.values() if r.key == key]

    def _resolve_global_key(self, key: str, workspace: str | None = None) -> str | None:
        """Resolve a repo key to a global_key.

        If workspace is given, uses workspace:key directly.
        Otherwise, looks for a unique match across all workspaces.
        """
        if workspace:
            return f"{workspace}:{key}"

        # Try exact global key first (user passed workspace:key)
        if ":" in key and key in self._repos:
            return key

        # Search across all workspaces — resolve only when unique.
        matches = [gk for gk, r in self._repos.items() if r.key == key]
        return matches[0] if len(matches) == 1 else None

    def list_all(self) -> list[Repo]:
        """Return all repos, sorted by global key."""
        self._ensure_loaded()
        return sorted(self._repos.values(), key=lambda r: r.global_key)

    def list_by_workspace(self, workspace: str) -> list[Repo]:
        """Return repos in a specific workspace."""
        self._ensure_loaded()
        return sorted(
            [r for r in self._repos.values() if r.workspace == workspace],
            key=lambda r: r.key,
        )

    def list_by_tag(self, tag: str) -> list[Repo]:
        """Return repos that have a specific tag."""
        self._ensure_loaded()
        return sorted(
            [r for r in self._repos.values() if tag in r.tags],
            key=lambda r: r.global_key,
        )

    def list_by_owner(self, owner: str) -> list[Repo]:
        """Return repos owned by a specific owner."""
        self._ensure_loaded()
        return sorted(
            [r for r in self._repos.values() if r.owner == owner],
            key=lambda r: r.global_key,
        )

    def list_frozen(self) -> list[Repo]:
        """Return frozen repos."""
        self._ensure_loaded()
        return [r for r in self._repos.values() if r.frozen]

    def list_unfrozen(self) -> list[Repo]:
        """Return unfrozen repos."""
        self._ensure_loaded()
        return sorted(
            [r for r in self._repos.values() if not r.frozen],
            key=lambda r: r.global_key,
        )

    def update(self, key: str, workspace: str | None = None, **kwargs) -> bool:
        """Update specific fields on a repo. Returns True if repo exists."""
        with self._mutate():
            global_key = self._resolve_global_key(key, workspace)
            if not global_key:
                return False
            repo = self._repos.get(global_key)
            if not repo:
                return False
            for field_name, value in kwargs.items():
                if hasattr(repo, field_name):
                    setattr(repo, field_name, value)
            return True

    def all_tags(self) -> dict[str, int]:
        """Return all tags with repo counts."""
        self._ensure_loaded()
        tags: dict[str, int] = {}
        for repo in self._repos.values():
            for tag in repo.tags:
                tags[tag] = tags.get(tag, 0) + 1
        return dict(sorted(tags.items()))

    def all_owners(self) -> dict[str, int]:
        """Return all owners with repo counts."""
        self._ensure_loaded()
        owners: dict[str, int] = {}
        for repo in self._repos.values():
            owners[repo.owner] = owners.get(repo.owner, 0) + 1
        return dict(sorted(owners.items()))

    def all_workspaces(self) -> dict[str, int]:
        """Return all workspace labels with repo counts."""
        self._ensure_loaded()
        workspaces: dict[str, int] = {}
        for repo in self._repos.values():
            ws = repo.workspace or "oss"
            workspaces[ws] = workspaces.get(ws, 0) + 1
        return dict(sorted(workspaces.items()))

    def count(self) -> int:
        """Total number of tracked repos."""
        self._ensure_loaded()
        return len(self._repos)
