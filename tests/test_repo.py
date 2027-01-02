# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for RepoStore."""


import pytest
import yaml

from gitstow.core.repo import Repo, RepoStore


@pytest.fixture
def tmp_repos_file(tmp_path):
    """Create a temporary repos.yaml file."""
    return tmp_path / "repos.yaml"


@pytest.fixture
def store(tmp_repos_file):
    """Create a RepoStore with a temporary file."""
    return RepoStore(path=tmp_repos_file)


@pytest.fixture
def sample_repo():
    """Create a sample repo."""
    return Repo(
        owner="anthropic",
        name="claude-code",
        remote_url="https://github.com/anthropic/claude-code.git",
        tags=["ai", "tools"],
    )


class TestRepoDataclass:
    def test_key(self, sample_repo):
        assert sample_repo.key == "anthropic/claude-code"

    def test_get_path(self, sample_repo, tmp_path):
        path = sample_repo.get_path(tmp_path)
        assert path == tmp_path / "anthropic" / "claude-code"

    def test_to_dict(self, sample_repo):
        d = sample_repo.to_dict()
        assert d["remote_url"] == "https://github.com/anthropic/claude-code.git"
        assert d["tags"] == ["ai", "tools"]
        assert d["frozen"] is False
        # owner/name are NOT in the dict (they're the key)
        assert "owner" not in d
        assert "name" not in d

    def test_from_dict(self):
        data = {
            "remote_url": "https://github.com/test/repo.git",
            "frozen": True,
            "tags": ["test"],
            "added": "2026-04-05",
            "last_pulled": "",
        }
        repo = Repo.from_dict("test/repo", data)
        assert repo.owner == "test"
        assert repo.name == "repo"
        assert repo.frozen is True
        assert repo.tags == ["test"]


class TestRepoStore:
    def test_add_and_get(self, store, sample_repo):
        store.add(sample_repo)
        result = store.get("anthropic/claude-code")
        assert result is not None
        assert result.owner == "anthropic"
        assert result.name == "claude-code"

    def test_add_sets_added_date(self, store, sample_repo):
        store.add(sample_repo)
        result = store.get("anthropic/claude-code")
        assert result.added  # Should be set automatically

    def test_get_nonexistent(self, store):
        assert store.get("nonexistent/repo") is None

    def test_remove(self, store, sample_repo):
        store.add(sample_repo)
        assert store.remove("anthropic/claude-code") is True
        assert store.get("anthropic/claude-code") is None

    def test_remove_nonexistent(self, store):
        assert store.remove("nonexistent/repo") is False

    def test_list_all(self, store):
        store.add(Repo(owner="a", name="repo1", remote_url="url1", workspace="oss"))
        store.add(Repo(owner="b", name="repo2", remote_url="url2", workspace="oss"))
        repos = store.list_all()
        assert len(repos) == 2
        assert repos[0].key == "a/repo1"  # sorted

    def test_list_by_tag(self, store):
        store.add(Repo(owner="a", name="r1", remote_url="u1", tags=["ai"]))
        store.add(Repo(owner="b", name="r2", remote_url="u2", tags=["web"]))
        store.add(Repo(owner="c", name="r3", remote_url="u3", tags=["ai", "web"]))

        ai_repos = store.list_by_tag("ai")
        assert len(ai_repos) == 2

        web_repos = store.list_by_tag("web")
        assert len(web_repos) == 2

    def test_list_by_owner(self, store):
        store.add(Repo(owner="anthropic", name="r1", remote_url="u1"))
        store.add(Repo(owner="anthropic", name="r2", remote_url="u2"))
        store.add(Repo(owner="facebook", name="r3", remote_url="u3"))

        results = store.list_by_owner("anthropic")
        assert len(results) == 2

    def test_list_frozen_unfrozen(self, store):
        store.add(Repo(owner="a", name="r1", remote_url="u1", frozen=True))
        store.add(Repo(owner="b", name="r2", remote_url="u2", frozen=False))

        assert len(store.list_frozen()) == 1
        assert len(store.list_unfrozen()) == 1

    def test_update(self, store, sample_repo):
        store.add(sample_repo)
        store.update("anthropic/claude-code", frozen=True, tags=["ai", "tools", "new"])

        result = store.get("anthropic/claude-code")
        assert result.frozen is True
        assert "new" in result.tags

    def test_update_nonexistent(self, store):
        assert store.update("nonexistent/repo", frozen=True) is False

    def test_all_tags(self, store):
        store.add(Repo(owner="a", name="r1", remote_url="u1", tags=["ai", "tools"]))
        store.add(Repo(owner="b", name="r2", remote_url="u2", tags=["ai"]))

        tags = store.all_tags()
        assert tags["ai"] == 2
        assert tags["tools"] == 1

    def test_all_owners(self, store):
        store.add(Repo(owner="anthropic", name="r1", remote_url="u1"))
        store.add(Repo(owner="anthropic", name="r2", remote_url="u2"))
        store.add(Repo(owner="facebook", name="r3", remote_url="u3"))

        owners = store.all_owners()
        assert owners["anthropic"] == 2
        assert owners["facebook"] == 1

    def test_count(self, store):
        assert store.count() == 0
        store.add(Repo(owner="a", name="r1", remote_url="u1"))
        assert store.count() == 1

    def test_persistence(self, tmp_repos_file, sample_repo):
        # Write with one store instance
        store1 = RepoStore(path=tmp_repos_file)
        store1.add(sample_repo)

        # Read with a new store instance
        store2 = RepoStore(path=tmp_repos_file)
        result = store2.get("anthropic/claude-code")
        assert result is not None
        assert result.remote_url == sample_repo.remote_url


@pytest.mark.parametrize("content, name", [
    ("work:\n  a:\n    remote_url: u1\nwork:\n  b:\n    remote_url: u2\n", "work"),
    ("work:\n  a:\n    remote_url: u1\n  a:\n    remote_url: u2\n", "a"),
], ids=["a workspace twice", "a repo twice"])
def test_a_name_listed_twice_is_refused_not_dropped(tmp_path, content, name):
    """Only the last of the two was read, so the next save erased the first."""
    path = tmp_path / "repos.yaml"
    path.write_text(content)

    error = None
    try:
        RepoStore(path=path).add(Repo(owner="", name="c", remote_url="u3", workspace="work"))
    except yaml.YAMLError as e:
        error = str(e)

    assert path.read_text() == content
    assert f'"{name}" is listed twice' in str(error)


def _names_and_values(data, path=()):
    """Every (names down to it, value) in a repos.yaml, names as text; an empty value counts as nothing."""
    for name, value in (data or {}).items():
        if isinstance(value, dict) and value:
            yield from _names_and_values(value, (*path, name))
        else:
            yield (*path, name), value or None


WRITTEN_BY_0_10 = """\
'2048':
  '001':
    remote_url: https://x/001
    frozen: false
    tags:
    - keep
    added: '2026-11-21'
    last_pulled: ''
    last_fetched: ''
  'true':
    remote_url: https://x/true
    frozen: true
    tags: []
    added: ''
    last_pulled: ''
    last_fetched: ''
"""
R = "remote_url: https://x/r"


@pytest.mark.parametrize("content", [
    WRITTEN_BY_0_10,
    f"work:\n  a:\n  b: https://x/b\n  e: {{}}\n  c:\n    {R}\n    tags: [keep]\n",
    f"work:\n  123:\n  001: https://x/001\n  true:\n  null:\n  yes: https://x/yes\n  c:\n    {R}\n",
    f"2048:\nwork:\n  a:\n3000:\n  b:\n  c:\n    {R}\n",
    f"old: []\nnone: {{}}\nwork:\n  c:\n    {R}\n",
    f"work:\n  api:\n    {R}\n    tags: [keep]\nx/b:\n  {R}\n",  # an old-format repo pasted into a new file
    f"work:\n  api:\nx/b:\n  {R}\n",
    f"a:\n  remote_url:\nz:\n  b:\n    {R}\n",  # a repo named remote_url
    f"work:\n  remote_url: https://x/remote_url\n  api:\n    {R}\n    tags: [keep]\n",  # the same, address only
    "work:\n  remote_url: https://x/remote_url\n  api:\n",
    f"x/b:\nx/a:\n  {R}\n  tags: [keep]\n",  # the old format, one entry empty
    f"api:\n  {R}\n",
    "x/a:\nx/b: {}\n",
    f"old:\n- a\nwork:\n  c:\n    {R}\n",  # from here on: refused
    f"old: off\nwork:\n  c:\n    {R}\n",
    f"old: 0\nwork:\n  c:\n    {R}\n",
    "x/a: https://x/a\n",
    "- work\n",
])
@pytest.mark.parametrize("add", ["work/new", "work/a", "work/123", "work/1", "work/true", "2048/new", "2048/001"])
def test_a_hand_edited_file_is_refused_or_kept_whole(tmp_path, content, add):
    """Whatever was typed: the file is left alone with an error, or everything in it is still there after a save."""
    path = tmp_path / "repos.yaml"
    path.write_text(content)
    workspace, name = add.split("/")

    try:
        RepoStore(path=path).add(Repo(owner="", name=name, remote_url="https://x/new", workspace=workspace))
    except TypeError:
        assert path.read_text() == content
        return

    def read():
        return yaml.load(path.read_text(), Loader=yaml.BaseLoader)  # names and values as the text typed

    before = dict(_names_and_values(yaml.load(content, Loader=yaml.BaseLoader)))
    after = dict(_names_and_values(read()))
    for names, value in before.items():
        if names[:2] == (workspace, name) or names == (workspace,):
            continue  # filled in, or replaced, by the repo just added
        places = [names, ("oss", *names)]  # the second: moved from the old format
        assert any(after.get(p, "gone") == value or (value is None and any(a[:len(p)] == p for a in after)) for p in places), names
    again = RepoStore(path=path)
    assert again.get(name, workspace=workspace).remote_url == "https://x/new"
    saved = path.read_text()
    again.save()
    assert path.read_text() == saved


def test_a_file_written_by_0_10_is_saved_unchanged(tmp_path):
    path = tmp_path / "repos.yaml"
    path.write_text(WRITTEN_BY_0_10)
    store = RepoStore(path=path)
    store.load()
    store.save()
    assert path.read_text() == WRITTEN_BY_0_10


def test_an_alias_shared_with_a_name_keeps_its_value(tmp_path):
    path = tmp_path / "repos.yaml"
    path.write_text("work:\n  label: &off false\n  &n 2048:\n    remote_url: u\n    frozen: *off\n    tags: [*n]\n")
    repo = RepoStore(path=path).get("2048", workspace="work")
    assert (repo.frozen, repo.tags) == (False, [2048])


def test_entries_with_no_fields_are_named(tmp_path):
    path = tmp_path / "repos.yaml"
    path.write_text("work:\n  a:\n  b: https://x/b\n  e: {}\n  c:\n    remote_url: u\n2048:\n  d:\n")
    assert RepoStore(path=path).rejected() == [("2048", "d"), ("work", "a"), ("work", "b"), ("work", "e")]


class TestBulkWrites:
    def test_bulk_writes_once(self, tmp_repos_file, monkeypatch):
        from gitstow.core.repo import Repo, RepoStore

        store = RepoStore(path=tmp_repos_file)
        for i in range(5):
            store.add(Repo(owner="o", name=f"r{i}", remote_url="u", workspace="oss"))

        writes = []
        original_write = RepoStore._write

        def counting_write(self):
            writes.append(1)
            original_write(self)

        monkeypatch.setattr(RepoStore, "_write", counting_write)

        with store.bulk():
            for i in range(5):
                store.update(f"o/r{i}", workspace="oss", frozen=True)

        assert len(writes) == 1  # five updates, one file write

        fresh = RepoStore(path=tmp_repos_file)
        assert all(r.frozen for r in fresh.list_all())

    def test_bulk_completes_without_deadlock_and_single_write(self, tmp_repos_file):
        # flock is per-open-file-description: if a mutator inside bulk() tried
        # to re-acquire the lock on a new fd, this would hang forever.
        import threading
        from gitstow.core.repo import Repo, RepoStore

        store = RepoStore(path=tmp_repos_file)
        store.add(Repo(owner="o", name="r", remote_url="u", workspace="oss"))

        done = threading.Event()

        def run():
            with store.bulk():
                store.update("o/r", workspace="oss", frozen=True)
                store.update("o/r", workspace="oss", tags=["x"])
            done.set()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        assert done.wait(timeout=10), "bulk() deadlocked on nested lock acquisition"
        fresh = RepoStore(path=tmp_repos_file)
        repo = fresh.get("o/r", workspace="oss")
        assert repo.frozen is True and repo.tags == ["x"]
