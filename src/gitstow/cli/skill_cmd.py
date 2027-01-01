# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""gitstow install-skill — install the Claude Code skill."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from gitstow.core.paths import CLAUDE_SKILLS_DIR, SKILL_TARGET, get_skill_source_dir

console = Console()


def _do_install_skill(quiet: bool = False) -> bool:
    """Install the skill. Returns True on success."""
    source = get_skill_source_dir()

    # Read the complete standalone skill before replacing an existing install.
    try:
        files = {name: (source / name).read_bytes() for name in ("SKILL.md", "LICENSE")}
    except (OSError, KeyError):
        if not quiet:
            console.print("  [red]✗[/red] Could not read bundled skill and license")
        return False

    if SKILL_TARGET.is_symlink():
        if not quiet:
            console.print(f"  [red]✗[/red] {escape(str(SKILL_TARGET))} is a link, so it was left alone. Remove the link first.")
        return False

    from gitstow import __version__

    # Write the whole new copy beside the installed one, then swap: a write that fails keeps the old copy.
    try:
        CLAUDE_SKILLS_DIR.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=CLAUDE_SKILLS_DIR, prefix=".gitstow-"))
    except OSError as e:
        return _not_installed(e, quiet)
    new, old = staging / "new", staging / "old"
    try:
        new.mkdir()
        # Traversable resources work for filesystem and zip-backed packages alike.
        for name, content in files.items():
            (new / name).write_bytes(content)
        (new / ".version").write_text(__version__)  # for auto-update detection
        if SKILL_TARGET.exists():
            SKILL_TARGET.rename(old)
        new.rename(SKILL_TARGET)
    except OSError as e:
        if old.exists() and not SKILL_TARGET.exists():
            old.rename(SKILL_TARGET)
        return _not_installed(e, quiet)
    finally:
        if SKILL_TARGET.exists() or not old.exists():  # never the only copy left
            shutil.rmtree(staging, ignore_errors=True)

    if not quiet:
        console.print(f"  [green]✓[/green] Skill installed to {SKILL_TARGET}")
    return True


def _not_installed(error: OSError, quiet: bool) -> bool:
    if not quiet:
        console.print(f"  [red]✗[/red] Could not install the skill: {escape(str(error))}")
    return False


def install_skill() -> None:
    """[bold]Install[/bold] the Claude Code skill for AI-assisted repo management.

    Copies the gitstow skill to ~/.claude/skills/gitstow/ so Claude Code
    can manage your repos conversationally.
    """
    success = _do_install_skill(quiet=False)
    if not success:
        raise typer.Exit(code=1)
    console.print("\n  You can now use gitstow from Claude Code!")
    console.print("  Try saying: [cyan]\"add this repo\"[/cyan] or [cyan]\"update my repos\"[/cyan]\n")
