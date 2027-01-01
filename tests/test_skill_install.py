# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""The standalone skill must retain its license after installation and upgrades."""

import os
from pathlib import Path
from zipfile import Path as ZipPath
from zipfile import ZipFile

import pytest
import yaml

from gitstow import __version__
from gitstow.cli import main, skill_cmd


@pytest.fixture
def target(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    monkeypatch.setattr(skill_cmd, "CLAUDE_SKILLS_DIR", skills)
    monkeypatch.setattr(skill_cmd, "SKILL_TARGET", skills / "gitstow")
    monkeypatch.setattr(main, "CLAUDE_SKILLS_DIR", skills)
    return skills / "gitstow"


@pytest.mark.parametrize("zipped", [False, True])
def test_install_includes_license_and_valid_skill_frontmatter(target, tmp_path, monkeypatch, zipped):
    source = skill_cmd.get_skill_source_dir()
    contents = {name: (source / name).read_bytes() for name in ("SKILL.md", "LICENSE")}
    with ZipFile(tmp_path / "skill.zip", "w") as archive:
        for name, content in contents.items():
            archive.writestr(name, content)
    with ZipFile(tmp_path / "skill.zip") as archive:
        if zipped:
            monkeypatch.setattr(skill_cmd, "get_skill_source_dir", lambda: ZipPath(archive))
        assert skill_cmd._do_install_skill(quiet=True)
    for name, content in contents.items():
        assert (target / name).read_bytes() == content
    assert (target / ".version").read_text() == __version__
    text = (target / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    metadata = yaml.safe_load(text.split("---", 2)[1])
    assert metadata["name"] == "gitstow"
    assert metadata["license"] == "GPL-3.0-or-later"


@pytest.mark.parametrize("complete", [False, True])
def test_auto_upgrade_only_marks_complete_licensed_install(target, tmp_path, monkeypatch, complete):
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("old skill")
    (target / ".version").write_text("0.7.2")
    if not complete:
        source = tmp_path / "incomplete"
        source.mkdir()
        (source / "SKILL.md").write_text("new skill without license")
        monkeypatch.setattr(skill_cmd, "get_skill_source_dir", lambda: source)
    main._auto_update_skill()
    if complete:
        assert (target / ".version").read_text() == __version__
        assert (target / "LICENSE").is_file()
        assert "GPL-3.0-or-later" in (target / "SKILL.md").read_text(encoding="utf-8")
    else:
        assert (target / ".version").read_text() == "0.7.2"
        assert (target / "SKILL.md").read_text() == "old skill"


def test_a_failed_install_keeps_the_old_copy(target):
    """It used to delete the installed skill first, so a full disk left part of one, or none."""
    resource = pytest.importorskip("resource")
    target.mkdir(parents=True)
    old = {"SKILL.md": "old skill", ".version": "0.7.2"}
    for name, text in old.items():
        (target / name).write_text(text)

    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (20, hard))  # a write past 20 bytes fails, as on a full disk
    try:
        installed = skill_cmd._do_install_skill(quiet=True)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))

    assert {p.name: p.read_text() for p in target.iterdir()} == old
    assert [p.name for p in target.parent.iterdir()] == ["gitstow"]  # no working copy left behind
    assert installed is False


@pytest.mark.parametrize("putting_back_fails", [False, True])
def test_a_swap_that_fails_never_loses_the_old_copy(target, monkeypatch, putting_back_fails):
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("old skill")
    real, asked = Path.rename, []

    def rename(self, to):
        asked.append(self.name)
        if len(asked) == 2 or (len(asked) == 3 and putting_back_fails):  # 1: old out, 2: new in, 3: old back
            raise OSError("refused")
        return real(self, to)

    with monkeypatch.context() as m:
        m.setattr(Path, "rename", rename)
        if putting_back_fails:
            with pytest.raises(OSError, match="refused"):
                skill_cmd._do_install_skill(quiet=True)
        else:
            assert skill_cmd._do_install_skill(quiet=True) is False

    assert "old skill" in [p.read_text(encoding="utf-8") for p in target.parent.rglob("SKILL.md")]
    if not putting_back_fails:
        assert (target / "SKILL.md").read_text() == "old skill"
        assert [p.name for p in target.parent.iterdir()] == ["gitstow"]


def test_a_skills_folder_that_cannot_be_written_is_said_not_raised(target):
    target.parent.mkdir()
    target.parent.chmod(0o500)
    try:
        if os.access(target.parent, os.W_OK):
            pytest.skip("this user can write in a read-only folder")
        assert skill_cmd._do_install_skill(quiet=True) is False
    finally:
        target.parent.chmod(0o700)


def test_an_install_leaves_a_linked_skill_alone(target, tmp_path):
    """Someone working on the skill links it to their checkout; an upgrade must not touch either."""
    mine = tmp_path / "checkout"
    mine.mkdir()
    (mine / "SKILL.md").write_text("my edits")
    target.parent.mkdir(parents=True)
    try:
        target.symlink_to(mine, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not allow symlinks here")

    assert skill_cmd._do_install_skill(quiet=True) is False
    assert target.is_symlink()
    assert {p.name: p.read_text() for p in mine.iterdir()} == {"SKILL.md": "my edits"}


def test_standalone_license_copies_match_package_notices():
    root = Path(__file__).resolve().parents[1]
    license_text = (root / "LICENSE").read_bytes()
    assert (root / "src/gitstow/skill/LICENSE").read_bytes() == license_text
    assert (root / "site/LICENSE.txt").read_bytes() == license_text
    for name in ("OFL-bricolage-grotesque.txt", "OFL-jetbrains-mono.txt"):
        assert (root / "site/assets/fonts" / name).read_bytes() == (
            root / "src/gitstow/web/static/fonts" / name
        ).read_bytes()
