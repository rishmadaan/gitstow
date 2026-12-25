# gitstow — AI Developer Guide

## What is this?

A CLI tool that manages collections of git repositories across multiple workspaces. Think "package manager for repos" — whether they're open-source projects you learn from or active projects you work on.

## Key Concept: Workspaces

Repos are organized into **workspaces** — directories with a label and layout mode:
- **structured** layout: `workspace/owner/repo/` (open-source collections)
- **flat** layout: `workspace/repo/` (active projects, no owner subdirectory)

Each workspace can have auto-tags applied to all repos it discovers.

## Architecture

```
src/gitstow/
├── cli/          # Typer commands (thin — delegates to core)
│   ├── main.py          # App entry, command registration, global --workspace flag
│   ├── helpers.py       # Shared workspace resolution, repo lookup, iteration
│   ├── add.py, pull.py, list_cmd.py, status.py, remove.py  # Core commands
│   ├── workspace_cmd.py # workspace list/add/remove/scan subcommands
│   ├── manage.py        # freeze/unfreeze/tag/untag/info subcommands
│   ├── exec_cmd.py, search.py, open_cmd.py, stats.py       # Power commands
│   ├── export_cmd.py    # export/import collection
│   ├── shell.py         # Shell integration (fzf, aliases)
│   ├── serve.py         # Web dashboard launcher
│   ├── migrate.py, config_cmd.py, onboard.py, doctor.py, skill_cmd.py
│   └── __init__.py
├── core/         # Business logic (git ops, URL parsing, state)
│   ├── paths.py         # Path constants, central repos.yaml resolution
│   ├── config.py        # Workspace + Settings dataclasses, load/save
│   ├── repo.py          # Repo dataclass + RepoStore (nested YAML CRUD)
│   ├── url_parser.py    # URL → (host, owner, repo) extraction
│   ├── git.py           # All git subprocess calls
│   ├── discovery.py     # Walk directory tree (structured + flat), reconcile
│   ├── parallel.py      # Async execution with semaphore
│   ├── status_model.py  # Shared repo-state classifier — local composition vs remote relationship
│   ├── operations.py    # Shared filter + bulk-runner layer (pull/fetch/MCP)
│   ├── locking.py       # Cross-process file locks: repos.yaml writes, one pull at a time per repo
│   ├── incoming.py      # What a pull would bring (read between two resolved ids) + the exact pull
│   ├── tailscale.py     # Tailscale CLI detection (tailnet IP + MagicDNS) for ui --tailscale
│   └── __init__.py
├── web/          # FastAPI browser dashboard (gitstow ui)
│   ├── server.py          # FastAPI app, uvicorn runner, app.state.server stash
│   ├── static/app.css     # Dark theme, Bricolage Grotesque + JetBrains Mono
│   ├── templates/         # Jinja2 — base.html + page templates + partials/
│   └── routes/            # dashboard.py, repos.py, incoming.py, workspaces.py, collection.py, pages.py, system.py
└── skill/        # Claude Code skill (SKILL.md)
    └── SKILL.md
```

**Key rules:**
1. CLI never touches git directly — it calls `core/git.py`
2. `core/repo.py` (RepoStore) is the only module that reads/writes `repos.yaml`
3. `core/config.py` defines Workspace dataclass — all workspace logic flows from here
4. `cli/helpers.py` provides `resolve_workspaces()`, `resolve_repo()`, `iter_repos_with_workspace()`

## Key Files

- `core/config.py` — Workspace + Settings dataclasses. `get_workspaces()` returns exactly what is configured and **never synthesizes a workspace**; zero workspaces is a valid state and `get_default_workspace()` returns `None` for it. The legacy `root_path` → `oss` migration shim lives only in `load_config()`, where it is persisted to disk. Both one-time migrations (`root_path` → `oss`, and adopting the pre-0.7.2 implicit `oss` workspace at `~/opensource`) run there too, gated by `config_version` — the provenance marker every save writes, which is what keeps an explicit `workspaces: []` from being re-migrated into a workspace the user just removed. `NO_WORKSPACES_HINT` is the one empty-state message every surface (CLI, MCP, web) reuses.
- `core/repo.py` — Repo with workspace field, RepoStore with nested YAML format, legacy auto-migration.
- `core/discovery.py` — `discover_repos(root, layout)` supports structured and flat layouts.
- `core/url_parser.py` — URL parsing (the hardest part). Test changes here thoroughly.
- `core/git.py` — All git subprocess calls. `get_status()` reads one capture (`capture_branch`: a byte-exact `for-each-ref` of the local branches with the HEAD marker and each upstream, then `rev-parse` of the upstream by its full name), counts ahead/behind between those two exact ids (`rev-list --left-right --count`), and runs a branch-less `git status --porcelain=v2` only for the local-edit counts.
- `core/parallel.py` — Async execution with semaphore (max 6 concurrent).
- `core/status_model.py` — `RepoState` — the single source of truth for local (modified/staged/untracked) vs remote (in-sync/ahead/behind/diverged) classification, consumed by CLI, web, and JSON.
- `core/operations.py` — Shared `filter_repo_pairs()` + bulk-runner used by `pull`, `fetch`, and the MCP server so surfaces can't drift.
- `core/locking.py` — `file_lock()` cross-process advisory lock guarding `repos.yaml` against concurrent CLI/web writes; `repo_lock()` is the per-repo pull lock every pull path takes (`git.pull()` and `incoming.pull_exact()`).
- `core/incoming.py` — `read_incoming()` reads branch..upstream between two commit ids read once; `pull_exact()` moves the branch to exactly the reviewed commit after re-checking the `Snapshot` the page or row was drawn from, under the repo lock, never fetching. Rendered by `web/routes/incoming.py` (the repo page's Incoming tab) and `gitstow diff --incoming`.
- `get_status()` / `get_changed_files()` / `get_file_diff()` report a failed read (`error`) instead of a clean/empty result; every caller shows it, never a clean state.
- `core/tailscale.py` — `detect_tailscale()` / `tailscale_available()`. Shells out to the `tailscale` CLI (3s timeouts, None on any failure). Powers `gitstow ui --tailscale`: `web/server.py` binds the tailnet IP as a second socket and widens the Host/Origin guard by exact match to the machine's own tailnet identity only — never `0.0.0.0`. Every failure mode degrades to localhost-only with a warning.
- `cli/helpers.py` — Shared workspace resolution used by all CLI commands.
- `cli/workspace_cmd.py` — workspace list/add/remove/scan subcommands.
- `cli/main.py` — Typer app, global `-w/--workspace` option, command registration.

## Data Files

- `~/.gitstow/config.yaml` — Settings (workspaces list, default host, SSH pref, `ui_tailscale` dashboard-over-tailnet toggle).
- `~/.gitstow/repos.yaml` — Repo metadata nested by workspace label. Central location.
- `~/.gitstow/repos.lock` — Cross-process advisory lock file (`core/locking.py`) held during `repos.yaml` writes. Not user-facing data; safe to ignore/delete if orphaned.
- `~/.gitstow/locks/pull-<hash>.lock` — per-repo pull locks (`repo_lock()`), one per repo folder. Same: not data, safe to delete when no pull runs.

### repos.yaml format
```yaml
oss:
  anthropic/claude-code:
    remote_url: https://github.com/anthropic/claude-code.git
    tags: [ai]
active:
  gitstow:
    remote_url: https://github.com/rishmadaan/gitstow.git
    tags: [active]
```

## All Commands (38)

**Core:** `add`, `pull`, `fetch`, `list`, `status`, `diff`, `remove`, `migrate`
**Workspace:** `workspace list`, `workspace add`, `workspace remove`, `workspace scan`
**Repo management:** `repo freeze`, `repo unfreeze`, `repo tag`, `repo untag`, `repo tags`, `repo info`
**Power:** `exec`, `search`, `open`, `stats`
**Sharing:** `collection export`, `collection import`
**Shell:** `shell pick`, `shell init`, `shell completions`, `shell setup`, `ui`
**Setup:** `onboard`, `config show/set/path/migrate-root`, `doctor`, `install-skill`, `setup-ai`, `update`

## Website

- `site/` — static marketing landing page (plain HTML/CSS + ~25 lines JS), live at https://gitstow.com.
- Deployed by `.github/workflows/pages.yml`: any push to `main` touching `site/**` republishes automatically — merging IS deploying, no build step.
- Domain: Cloudflare DNS → GitHub Pages (`rishmadaan.github.io/gitstow` redirects to gitstow.com).
- Design tokens mirror the product brand — keep `site/style.css` visually in sync with `src/gitstow/web/static/app.css` (same colors, fonts, spacing). Design source: `design_handoff_gitstow_landing/` (reference bundle, tracked in the repo).

## Development

```bash
cd ~/labs/projects/gitstow
pip install -e ".[dev]"
pytest                    # full suite — keep green
ruff check src/
```

- **Worktrees test their own code:** `pythonpath = ["src"]` in `pyproject.toml` puts the checkout you run pytest from first, ahead of the editable install. From a worktree, run `<main checkout>/.venv/bin/python -m pytest -q` inside it.
- **Spend test and review time where the change is.** The suite runs thousands of real git commands and takes minutes, not seconds.
  - While iterating, run the test files that cover the change (`pytest tests/test_x.py -k name`). Run the full suite once, before the push.
  - Never start a second full run while one is going, on this machine or in another agent. A reviewer reads the builder's recorded result and reruns only the tests it doubts.
  - When a run is slow, add `--durations=15` and write the output to a file. Piping it through `tail` hides progress, so a slow run looks stuck.
  - After a review fix, re-review the fix, not the whole branch again. Push once per review round, not once per finding: every push to a pull request starts five CI jobs.
- **Releasing publishes to PyPI.** `scripts/release.sh X.Y.Z` tags and pushes; the tag triggers a public PyPI publish. Require the user's explicit in-session instruction to release — plan approval or a "let's go" on implementation does not cover it.
- **Lint with CI's ruff, not the venv's.** CI installs fresh (`ruff>=0.16` floor); the local venv keeps whatever was installed last. Before trusting "ruff clean" ahead of a push or release, compare `ruff --version` to the pyproject floor and `pip install -U ruff` if older (this blocked the v0.7.0 publish).
- **Pressure-test before merging a feature branch.** Run `/code-review <PR#> high` and fix confirmed findings before merge — plan-scoped task reviews and even a clean whole-branch review do not count as the pressure test (on v0.7.0 it found 10 real issues after both were green).

## Patterns

- `--json -j` and `--quiet -q` on all main commands
- Global `-w/--workspace` flag filters all commands to a single workspace
- `cli/helpers.py` for workspace resolution (don't repeat in each command)
- Rich console for stdout, err_console for stderr
- Typer with `rich_markup_mode="rich"`, `typer.Context` for global options
- YAML for persistence (not JSON, not SQLite)
- asyncio with semaphore for parallel git ops
- Status is one capture plus a branch-less `git status --porcelain=v2` (see `core/git.py`): every label, id and count on a surface, and the pull token built from it, comes from that one capture, never from a second read
- Repo.global_key (`workspace:key`) for unique identification across workspaces
- Legacy format auto-migration (flat repos.yaml → nested, root_path → workspaces) — migration happens in `load_config()` and is written to disk, never synthesized on read
- `app.state.tailscale_serving` — `run()` records what it actually bound; the settings page compares saved config against that instead of guessing, so restart notices state facts (and direction), never implied live changes

## Product & Implementation Standards

- Prefer proper long-term solutions over shortcut patches. If a feature is incomplete in one surface, build the feature into that surface instead of papering over it with wording, partial conditionals, or one-off display logic.
- Do not recommend quick fixes, temporary patches, or narrow workarounds unless the user explicitly asks for a shortcut.
- Keep CLI, web dashboard, JSON output, docs, and tests semantically aligned when changing user-facing status behavior.
- **Feature scope includes every surface that states the behavior.** A user-facing feature plan must carry, as explicit in-scope tasks: README, CHANGELOG, `docs/user/commands.md`, `src/gitstow/skill/SKILL.md`, and the landing page (`site/`) with core-feature billing. Enumerate the surfaces by grepping the repo for the old behavior's claim (e.g. `grep -rn "127.0.0.1" --include="*.md" --include="*.html"`) during planning — every hit becomes a plan task. Reviews inherit the plan's surface list, so a surface missed at planning stays stale through every review.
- For repo state presentation, avoid using "dirty" as a broad user-facing bucket for every local change. Present it as local/uncommitted changes with the composition visible: modified, staged, and untracked counts.
- Keep local working-tree state separate from remote relationship state. For example: local changes, clean, ahead, behind, diverged, frozen, missing.
- When improving the web dashboard, implement the actual missing dashboard feature and shared classification/model behavior instead of copying a CLI-only assumption into the template.
- For `web/` changes, HTTP-level tests (pytest TestClient, curl) are necessary but not sufficient — they pass on bugs that live below the HTTP layer. Before calling a UI change done, verify form structure against the parsed DOM (browsers silently drop nested `<form>` tags) and verify layout/geometry in a real browser (e.g. `overflow-x: auto` clips absolutely-positioned children even without horizontal overflow).

## AI Integration

**Primary: Claude Code skill** (`src/gitstow/skill/SKILL.md`)
- Installed to `~/.claude/skills/gitstow/` via `gitstow install-skill` or `gitstow onboard`
- Auto-updates on version bumps (checks `.version` marker on every CLI invocation)
- Zero context cost when inactive — only loaded when task matches the skill description
- Claude runs gitstow CLI commands via Bash — full access to all commands

**Optional: MCP server** (`src/gitstow/mcp/server.py`)
- For non-Claude-Code AI tools (Claude Desktop, Cursor, Windsurf)
- Install: `pip install gitstow[mcp]`, entry point: `gitstow-mcp`
- 14 tools + 3 resources, wraps same `core/` modules as CLI
- **Tradeoff:** MCP tools are always loaded into context (costs tokens even when idle).
  The skill has no such cost. Only use MCP for dedicated repo-management setups.
