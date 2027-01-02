# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""gitstow doctor — health check."""

from __future__ import annotations

import json
import sys

import typer
from rich.console import Console
from rich.markup import escape

from gitstow import __version__
from gitstow.cli.helpers import print_no_workspaces_hint
from gitstow.core.config import load_config
from gitstow.core.discovery import discover_repos, reconcile
from gitstow.core.git import is_git_installed
from gitstow.core.paths import APP_HOME, CONFIG_FILE, get_repos_file
from gitstow.core.repo import RepoStore

console = Console()


def doctor(
    output_json: bool = typer.Option(False, "--json", "-j", help="JSON output."),
) -> None:
    """[bold]Check[/bold] system health — git, config, and repo integrity."""
    settings = load_config()
    store = RepoStore()
    workspaces = settings.get_workspaces()

    checks: dict = {}

    # 1. System
    git_ok, git_version = is_git_installed()
    checks["system"] = {
        "git_installed": git_ok,
        "git_version": git_version,
        "gitstow_version": __version__,
    }

    # 2. Configuration
    repos_file = get_repos_file()
    checks["config"] = {
        "app_dir_exists": APP_HOME.exists(),
        "config_file_exists": CONFIG_FILE.exists(),
        "repos_file_exists": repos_file.exists(),
        "repos_file_path": str(repos_file),
        "workspaces": len(workspaces),
        # A config with zero workspaces is valid but unusable — surface it as a
        # failed check rather than a silent pass.
        "workspaces_configured": bool(workspaces),
        "repos_tracked": store.count(),
    }

    # 3. Per-workspace repo integrity
    checks["workspaces"] = {}
    total_on_disk = 0
    total_orphaned = []
    total_missing = []

    for ws in workspaces:
        root = ws.get_path()
        ws_check: dict = {"path": str(root), "layout": ws.layout, "exists": root.exists()}

        if root.exists():
            on_disk = discover_repos(root, layout=ws.layout)
            tracked = store.list_by_workspace(ws.label)
            tracked_map = {r.key: r for r in tracked}
            reconciled = reconcile(on_disk, tracked_map)

            ws_check["on_disk"] = len(on_disk)
            ws_check["tracked"] = len(tracked)
            ws_check["matched"] = len(reconciled["matched"])
            ws_check["orphaned"] = [r["key"] for r in reconciled["orphaned"]]
            ws_check["missing"] = reconciled["missing"]

            total_on_disk += len(on_disk)
            total_orphaned.extend([(ws.label, r["key"]) for r in reconciled["orphaned"]])
            total_missing.extend([(ws.label, k) for k in reconciled["missing"]])
        else:
            ws_check["error"] = "Directory does not exist"

        checks["workspaces"][ws.label] = ws_check

    # 4. Orphaned workspaces — repos tracked under labels no longer configured
    configured = {ws.label for ws in workspaces}
    orphaned_ws: dict[str, int] = {}
    for label, count in store.all_workspaces().items():
        if label not in configured:
            orphaned_ws[label] = count
    checks["orphaned_workspaces"] = orphaned_ws

    # 5. Records set aside on load: a key that is not a safe folder path in its workspace, or no fields
    set_aside = store.rejected()
    checks["set_aside_records"] = [{"workspace": ws, "key": key} for ws, key in set_aside]

    if output_json:
        json.dump(checks, sys.stdout, indent=2)
        print()
        return

    # Human output
    console.print("\n  [bold]gitstow doctor[/bold]\n")

    # System
    console.print("  [bold]1. System[/bold]\n")
    git_status = f"[green]{git_version}[/green]" if git_ok else "[red]not installed[/red]"
    console.print(f"     git:        {git_status}")
    console.print(f"     gitstow:    v{__version__}")

    # Config
    console.print("\n  [bold]2. Configuration[/bold]\n")
    _check("App directory", APP_HOME.exists())
    _check("Config file", CONFIG_FILE.exists())
    _check("Repos file", repos_file.exists(), str(repos_file))
    _check(
        "Workspaces", bool(workspaces),
        f"{len(workspaces)} configured" if workspaces else "",
        fail_label="None configured",
    )
    console.print(f"     Repos tracked: {store.count()}")

    if not workspaces:
        console.print()
        print_no_workspaces_hint(console, style="yellow", indent="     ")

    # Per-workspace health
    console.print("\n  [bold]3. Workspace Health[/bold]\n")
    for ws in workspaces:
        ws_info = checks["workspaces"].get(ws.label, {})
        exists = ws_info.get("exists", False)
        status_str = "[green]OK[/green]" if exists else "[red]Missing[/red]"
        console.print(f"     [cyan]{ws.label}[/cyan] ({ws.layout}) — {status_str}")
        console.print(f"       Path: {ws.path}")

        if exists and "error" not in ws_info:
            console.print(f"       On disk: {ws_info.get('on_disk', 0)}  Tracked: {ws_info.get('tracked', 0)}")

    if total_orphaned:
        console.print(f"\n     [yellow]⚠ {len(total_orphaned)} untracked repos on disk:[/yellow]")
        for ws_name, key in total_orphaned:
            # escape() the whole bracketed label: Rich reads a bare [label] as a
            # style tag and swallows it, printing a label-less row.
            console.print(f"       {escape(f'[{ws_name}]')} {key}")

    if total_missing:
        console.print(f"\n     [yellow]⚠ {len(total_missing)} tracked but missing from disk:[/yellow]")
        for ws_name, key in total_missing:
            console.print(f"       {escape(f'[{ws_name}]')} {key}")

    if not workspaces:
        console.print("     [dim]Nothing to check — no workspaces configured.[/dim]")
    elif not total_orphaned and not total_missing and not set_aside:
        console.print(f"\n     [green]✓ All repos in sync across {len(workspaces)} workspace(s)[/green]")

    if orphaned_ws:
        console.print("\n     [yellow]⚠ Repos tracked under removed workspaces (invisible to list/status):[/yellow]")
        for label, count in orphaned_ws.items():
            console.print(
                f"       {escape(f'[{label}]')} {count} repo{'s' if count != 1 else ''}"
            )
        console.print(
            "       [dim]Clear with 'gitstow workspace remove <label>', or re-add the workspace "
            "with 'gitstow workspace add <path> --label <label>'.[/dim]"
        )

    if set_aside:
        console.print(f"\n     [yellow]⚠ {len(set_aside)} repos.yaml entr{'ies' if len(set_aside) != 1 else 'y'} "
                      "set aside (the key is not a safe folder path inside its workspace, or no fields are filled in "
                      "under it; every command ignores "
                      f"{'them' if len(set_aside) != 1 else 'it'}):[/yellow]")
        for label, key in set_aside:
            console.print(f"       {escape(f'[{label}]')} {escape(repr(key))}")
        console.print(
            f"       [dim]gitstow keeps {'them' if len(set_aside) != 1 else 'it'} unchanged in {escape(str(repos_file))}. "
            f"Delete {'each entry' if len(set_aside) != 1 else 'the entry'} there, then add the repo "
            "again with 'gitstow add <url>' "
            "(or 'gitstow workspace scan <label>' for a folder already on disk). "
            "An entry with no fields can stay: adding the repo fills it in.[/dim]"
        )

    # 4. SSH connectivity hint
    # Skipped entirely with nothing configured: an up-to-10s network probe to
    # help repos that no workspace can reach is time spent for no answer.
    ssh_repos = [r for r in store.list_all() if r.remote_url and r.remote_url.startswith("git@")]
    if workspaces and ssh_repos:
        console.print("\n  [bold]4. SSH Connectivity[/bold]\n")
        ssh_ok = _check_ssh_connectivity()
        if ssh_ok:
            console.print("     [green]✓[/green] SSH connection to github.com works")
        else:
            console.print("     [yellow]⚠ SSH connection to github.com failed[/yellow]")
            console.print("       [dim]You have SSH repos but ssh-agent may not be running.[/dim]")
            console.print("       [dim]Check: ssh -T git@github.com[/dim]")

    console.print()


def _check_ssh_connectivity() -> bool:
    """Quick check if SSH to github.com works (exit code 1 = auth ok, 255 = failure)."""
    import subprocess
    try:
        result = subprocess.run(
            ["ssh", "-T", "-o", "ConnectTimeout=5", "git@github.com"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        # GitHub returns exit code 1 with "successfully authenticated" on success
        return result.returncode == 1 and "successfully authenticated" in result.stderr
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def _check(label: str, ok: bool, detail: str = "", fail_label: str = "Missing") -> None:
    """Print a check result."""
    status = "[green]OK[/green]" if ok else f"[red]{fail_label}[/red]"
    detail_str = f" [dim]({detail})[/dim]" if detail else ""
    console.print(f"     {label}: {status}{detail_str}")
