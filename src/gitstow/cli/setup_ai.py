# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""gitstow setup-ai — detect and configure AI tool integrations.

This is the AI-first onboarding path. gitstow's primary interface is through
AI tools (Claude Code, Claude Desktop, Cursor, etc.), so this setup should
be part of the default installation flow, not an afterthought.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import typer
from beaupy import confirm as bconfirm
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from gitstow.core.safe_write import replacing

console = Console()
err_console = Console(stderr=True)

# Known AI tool config locations
CLAUDE_CODE_DIR = Path.home() / ".claude"
CLAUDE_CODE_SKILLS = CLAUDE_CODE_DIR / "skills"

# Claude Desktop config paths (macOS, Linux, Windows)
CLAUDE_DESKTOP_CONFIGS = [
    Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json",  # macOS
    Path.home() / ".config" / "claude" / "claude_desktop_config.json",  # Linux
    Path.home() / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json",  # Windows
]

# Cursor MCP config
CURSOR_CONFIG = Path.home() / ".cursor" / "mcp.json"

# Generic .mcp.json in home (some tools use this)
HOME_MCP_CONFIG = Path.home() / ".mcp.json"


def setup_ai(
    auto: bool = typer.Option(
        False, "--auto", "-a", help="Auto-configure everything without prompts.",
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress output.",
    ),
) -> None:
    """[bold]Set up AI integrations[/bold] — Claude Code skill, MCP server for Claude Desktop, Cursor, etc.

    Detects which AI tools are installed and configures gitstow for each.
    This is the recommended post-install step — gitstow is designed to be
    used primarily through AI tools.

    \b
    Examples:
      gitstow setup-ai              # Interactive setup
      gitstow setup-ai --auto       # Auto-configure everything detected
    """
    if not quiet:
        console.print(Panel(
            "[bold]AI Integration Setup[/bold]\n\n"
            "gitstow is designed to be used primarily through AI tools.\n"
            "The Claude Code skill is the recommended integration (zero\n"
            "context overhead, auto-updates). MCP is optional for tools\n"
            "that don't support Claude Code skills.",
            border_style="cyan",
            padding=(1, 2),
        ))
        console.print()

    detected = _detect_ai_tools()

    if not detected and not quiet:
        console.print("  [dim]No AI tools detected. You can still use gitstow from the terminal.[/dim]")
        console.print("  [dim]Re-run this command after installing an AI tool.[/dim]\n")
        return

    if not quiet:
        console.print(f"  [bold]Detected {len(detected)} AI tool{'s' if len(detected) != 1 else ''}:[/bold]\n")
        for tool in detected:
            console.print(f"    [green]✓[/green] {tool['name']}")
        console.print()

    # Always configure Claude Code skill first (primary integration)
    claude_code = [t for t in detected if t["type"] == "claude_code"]
    mcp_tools = [t for t in detected if t["type"] == "mcp_config"]

    results = [_setup_claude_code(auto=auto, quiet=quiet) for _ in claude_code]

    # Offer MCP for non-Claude-Code tools with clear context warning
    if mcp_tools:
        if not quiet:
            console.print()
            console.print("  [bold]MCP Server[/bold] (optional, for non-Claude-Code tools)")
            console.print("  [dim]Warning: MCP tools are always loaded into context,[/dim]")
            console.print("  [dim]costing tokens even when you're not managing repos.[/dim]")
            console.print("  [dim]The Claude Code skill has zero overhead when inactive.[/dim]")
            console.print()
        results += [
            _setup_mcp_config(tool["path"], tool["name"], auto=auto, quiet=quiet)
            for tool in mcp_tools
        ]

    if False in results:
        raise typer.Exit(code=1)

    if not quiet:
        console.print("  [bold green]AI setup complete.[/bold green]\n")


def _detect_ai_tools() -> list[dict]:
    """Detect which AI tools are installed on this machine."""
    detected = []

    # Claude Code
    if CLAUDE_CODE_DIR.exists():
        detected.append({
            "name": "Claude Code",
            "type": "claude_code",
            "path": str(CLAUDE_CODE_DIR),
        })

    # Claude Desktop
    for config_path in CLAUDE_DESKTOP_CONFIGS:
        if config_path.parent.exists():
            detected.append({
                "name": "Claude Desktop",
                "type": "mcp_config",
                "path": str(config_path),
            })
            break  # Only one Claude Desktop per machine

    # Cursor
    if CURSOR_CONFIG.parent.exists():
        detected.append({
            "name": "Cursor",
            "type": "mcp_config",
            "path": str(CURSOR_CONFIG),
        })

    return detected


def _setup_claude_code(auto: bool = False, quiet: bool = False) -> bool | None:
    """Install the Claude Code skill. False when it should have been installed and was not."""
    from gitstow.cli.skill_cmd import _do_install_skill

    skill_path = CLAUDE_CODE_SKILLS / "gitstow" / "SKILL.md"
    already_installed = skill_path.exists()

    if already_installed and not quiet:
        console.print("  [dim]Claude Code skill already installed.[/dim]")

    if not already_installed or auto:
        if auto or bconfirm("  Install Claude Code skill?", default_is_yes=True):
            installed = _do_install_skill(quiet=quiet)
            if not installed and quiet:
                err_console.print("  [red]✗[/red] The Claude Code skill was not installed. See why: gitstow install-skill")
            return installed
    elif not quiet:
        reinstall = bconfirm("  Reinstall Claude Code skill (update)?", default_is_yes=False)
        if reinstall:
            return _do_install_skill(quiet=quiet)
    return None


def _setup_mcp_config(config_path: str, tool_name: str, auto: bool = False, quiet: bool = False) -> bool | None:
    """Add gitstow MCP server to an AI tool's config.

    The file belongs to the other tool: one that cannot be read, or saved, is
    left exactly as it was, and the answer is False.
    """
    path = Path(config_path)

    # Check if gitstow-mcp is available
    mcp_bin = shutil.which("gitstow-mcp")
    if not mcp_bin:
        if not quiet:
            console.print("  [yellow]⚠[/yellow] gitstow-mcp not found on PATH.")
            console.print("    Install with: [bold]pip install gitstow[mcp][/bold]")
        return

    # Check if already configured
    existing_config = {}
    problem = None
    try:
        text = path.read_text(encoding="utf-8")
        existing_config = json.loads(text, object_pairs_hook=_no_repeats) if text.strip() else {}
    except FileNotFoundError:
        pass
    except json.JSONDecodeError as e:
        problem = f"{e}. gitstow reads plain JSON only: no comments, no trailing commas"
    except (OSError, ValueError) as e:  # ValueError: a repeated name, or not UTF-8
        problem = str(e)
    else:
        if not isinstance(existing_config, dict) or not isinstance(existing_config.get("mcpServers", {}), dict):
            problem = "it is not laid out as expected"
    if problem:
        _left_alone(tool_name, config_path, mcp_bin, f"could not be read: {problem}")
        return False

    if "gitstow" in existing_config.get("mcpServers", {}):
        if not quiet:
            console.print(f"  [dim]{tool_name} MCP already configured.[/dim]")
        return

    # Offer to configure
    if not auto:
        if not quiet:
            console.print(f"\n  [bold]{tool_name}[/bold] — configure MCP server?")
            console.print(f"    Config: {config_path}")
            console.print(f"    Command: {mcp_bin}")
        proceed = bconfirm(f"  Add gitstow to {tool_name}?", default_is_yes=True)
        if not proceed:
            return

    # Add to config
    if "mcpServers" not in existing_config:
        existing_config["mcpServers"] = {}

    existing_config["mcpServers"]["gitstow"] = {
        "command": mcp_bin,
    }

    try:
        text = json.dumps(existing_config, indent=2, allow_nan=False) + "\n"  # Infinity is not JSON
        path.parent.mkdir(parents=True, exist_ok=True)
        with replacing(path) as f:
            f.write(text)
    except (OSError, ValueError) as e:
        _left_alone(tool_name, config_path, mcp_bin, f"could not be saved: {e}")
        return False

    if not quiet:
        console.print(f"  [green]✓[/green] {tool_name} MCP configured ({config_path})")


def _no_repeats(pairs: list[tuple[str, object]]) -> dict:
    """Refuse a name used twice: Python keeps only the last, so saving would drop the first."""
    names = [name for name, _ in pairs]
    for name in names:
        if names.count(name) > 1:
            raise ValueError(f'"{name}" is in it twice')
    return dict(pairs)


def _left_alone(tool_name: str, config_path: str, mcp_bin: str, problem: str) -> None:
    """Say, even when quiet, that a tool's settings were not touched, and what to add by hand."""
    err_console.print(f"  [red]✗[/red] {tool_name}: its settings file {escape(problem)}")
    err_console.print(f"    Nothing was changed in {escape(config_path)}", soft_wrap=True)
    err_console.print(
        '    If gitstow is not in it yet, add this line yourself, inside the { } after "mcpServers" and beside any '
        "servers already there, with a comma between them:",
        soft_wrap=True,
    )
    err_console.print(f'      "gitstow": {escape(json.dumps({"command": mcp_bin}))}', soft_wrap=True)
    err_console.print(
        '    (No "mcpServers" in the file? First add "mcpServers": { } inside the outermost { }, with a comma between '
        "it and any other setting.)",
        soft_wrap=True,
    )


# Also make this callable from onboard.py
def _setup_ai_integrations(auto: bool = False, quiet: bool = False) -> None:
    """Run AI setup as part of onboarding.

    During onboarding, only the Claude Code skill is installed by default.
    MCP setup is offered but explained as opt-in, since MCP tools are always
    loaded into context and cost tokens even when not in use.
    """
    console.print("  [bold]5. AI Integration[/bold]\n")

    detected = _detect_ai_tools()

    if not detected:
        console.print("     [dim]No AI tools detected. You can set up later with 'gitstow setup-ai'.[/dim]\n")
        return

    # Always install Claude Code skill (zero context cost when not in use)
    claude_code = [t for t in detected if t["type"] == "claude_code"]
    if claude_code:
        _setup_claude_code(auto=True, quiet=quiet)

    # Offer MCP setup but explain the tradeoff
    mcp_tools = [t for t in detected if t["type"] == "mcp_config"]
    if mcp_tools:
        console.print()
        console.print("     [bold]MCP server[/bold] (optional)")
        console.print("     The MCP server lets Claude Desktop, Cursor, etc. manage repos.")
        console.print("     [dim]Note: MCP tools are always loaded into context and use tokens[/dim]")
        console.print("     [dim]even when you're not managing repos. Best for dedicated setups.[/dim]")
        console.print("     [dim]You can set this up later with: gitstow setup-ai[/dim]")
        console.print()

        for tool in mcp_tools:
            _setup_mcp_config(tool["path"], tool["name"], auto=False, quiet=quiet)

    console.print()
