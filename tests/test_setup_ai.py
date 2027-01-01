# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for AI integration setup prompts."""

import json
from io import StringIO

import pytest
import typer
from rich.console import Console

from gitstow.cli import setup_ai as setup_ai_module


def test_setup_ai_mcp_warning_markup_renders(monkeypatch):
    """Standalone setup-ai should render the MCP warning without markup errors."""
    output = StringIO()

    monkeypatch.setattr(
        setup_ai_module,
        "console",
        Console(file=output, force_terminal=False),
    )
    monkeypatch.setattr(
        setup_ai_module,
        "_detect_ai_tools",
        lambda: [{"name": "Cursor", "type": "mcp_config", "path": "mcp.json"}],
    )
    monkeypatch.setattr(setup_ai_module, "_setup_mcp_config", lambda *_args, **_kwargs: None)

    setup_ai_module.setup_ai(auto=False, quiet=False)

    assert "MCP Server" in output.getvalue()


def test_onboard_ai_integration_mcp_warning_markup_renders(monkeypatch):
    """Onboarding's AI section should render the MCP warning without markup errors."""
    output = StringIO()

    monkeypatch.setattr(
        setup_ai_module,
        "console",
        Console(file=output, force_terminal=False),
    )
    monkeypatch.setattr(
        setup_ai_module,
        "_detect_ai_tools",
        lambda: [{"name": "Cursor", "type": "mcp_config", "path": "mcp.json"}],
    )
    monkeypatch.setattr(setup_ai_module, "_setup_mcp_config", lambda *_args, **_kwargs: None)

    setup_ai_module._setup_ai_integrations()

    assert "MCP server" in output.getvalue()


@pytest.mark.parametrize("quiet", [False, True])
def test_setup_ai_does_not_say_complete_when_the_skill_was_not_installed(monkeypatch, quiet):
    from gitstow.cli import skill_cmd

    out, err = StringIO(), StringIO()
    monkeypatch.setattr(setup_ai_module, "console", Console(file=out, force_terminal=False))
    monkeypatch.setattr(setup_ai_module, "err_console", Console(file=err, force_terminal=False))
    monkeypatch.setattr(setup_ai_module, "_detect_ai_tools", lambda: [{"name": "Claude Code", "type": "claude_code", "path": "x"}])
    monkeypatch.setattr(skill_cmd, "_do_install_skill", lambda quiet: False)

    with pytest.raises(typer.Exit) as stopped:
        setup_ai_module.setup_ai(auto=True, quiet=quiet)

    assert stopped.value.exit_code == 1
    assert "complete" not in out.getvalue()
    assert ("was not installed" in err.getvalue()) is quiet


OTHERS = {"mcpServers": {"notes": {"command": "notes-mcp", "env": {"KEY": "k-é"}}}, "theme": "dark"}


@pytest.fixture
def cursor(tmp_path, monkeypatch):
    """One detected tool, Cursor, with its settings file in tmp_path; returns (file, what was said on stderr)."""
    said = StringIO()
    config = tmp_path / "cursor" / "mcp.json"
    config.parent.mkdir()
    monkeypatch.setattr(setup_ai_module, "err_console", Console(file=said, force_terminal=False))
    monkeypatch.setattr(setup_ai_module.shutil, "which", lambda _name: "/bin/gitstow-mcp")
    monkeypatch.setattr(
        setup_ai_module,
        "_detect_ai_tools",
        lambda: [{"name": "Cursor", "type": "mcp_config", "path": str(config)}],
    )
    return config, said


def run_setup_ai():
    """Its exit code. Returned, not asserted, so that what is left in the file gets checked first."""
    try:
        setup_ai_module.setup_ai(auto=True, quiet=True)
    except typer.Exit as stopped:
        return stopped.exit_code
    return 0


def test_setup_ai_adds_gitstow_and_keeps_the_rest(cursor):
    config, _ = cursor
    config.write_text(json.dumps(OTHERS, ensure_ascii=False), encoding="utf-8")

    assert run_setup_ai() == 0
    saved = json.loads(config.read_text(encoding="utf-8"))
    assert saved["mcpServers"].pop("gitstow") == {"command": "/bin/gitstow-mcp"}
    assert saved == OTHERS


@pytest.mark.parametrize("content", [
    b'{\n  // my servers\n  "mcpServers": {"notes": {"command": "notes-mcp"}}\n}',
    b'{"mcpServers": {"notes": {"command": "notes-mcp"},}}',
    b'{"mcpServers": {"notes": {"command": "caf\xe9"}}}',  # not UTF-8
    b'[{"command": "notes-mcp"}]',
    b'{"mcpServers": [{"command": "notes-mcp"}]}',
    b'{"mcpServers": {"notes": {"command": "notes-mcp"}}, "mcpServers": {"mail": {"command": "mail-mcp"}}}',
    b'{"limit": 1e400}',  # Python reads it as infinity, which JSON cannot hold
], ids=["comment", "trailing comma", "not utf-8", "a list", "servers as a list", "a name twice", "infinity"])
def test_setup_ai_leaves_a_file_it_cannot_read_alone(cursor, content):
    """It used to write the file back holding only gitstow, so every other server was gone."""
    config, said = cursor
    config.write_bytes(content)

    code = run_setup_ai()

    assert config.read_bytes() == content
    assert code == 1
    assert "Nothing was changed" in said.getvalue()
    assert '      "gitstow": {"command": "/bin/gitstow-mcp"}' in said.getvalue()  # pastes beside other servers


def test_setup_ai_refuses_a_link_the_system_cannot_follow(cursor, tmp_path):
    """It steps through a removed folder, so it reads as missing, but Python tidies it into a file that exists."""
    config, _ = cursor
    real = tmp_path / "dotfiles" / "mcp.json"
    real.parent.mkdir()
    real.write_text(json.dumps(OTHERS))
    before = real.read_bytes()
    try:
        config.symlink_to(tmp_path / "dotfiles" / "old" / ".." / "mcp.json")
    except OSError:
        pytest.skip("this system does not allow symlinks here")
    if config.exists():
        pytest.skip("this system follows such a link")

    code = run_setup_ai()

    assert real.read_bytes() == before
    assert code == 1


def test_setup_ai_that_fails_to_save_keeps_the_old_file(cursor):
    """A real failed write: the system refuses anything past the first 20 bytes, as a full disk would."""
    resource = pytest.importorskip("resource")
    config, said = cursor
    before = json.dumps(OTHERS).encode()
    config.write_bytes(before)

    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (20, hard))
    try:
        code = run_setup_ai()
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))

    assert config.read_bytes() == before
    assert [p.name for p in config.parent.iterdir()] == ["mcp.json"]  # no side file left behind
    assert code == 1
    assert "could not be saved" in said.getvalue()
