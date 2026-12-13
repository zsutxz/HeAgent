# Issue tracker: Repo-Local BMAD Ticket Tree + Todo Pool

This repo does not track work in GitHub Issues (and `gh` is not assumed to be installed). Issues, specs, and known gaps live as tracked files in this repo across three surfaces:

- **Active specs & tickets (BMAD ticket tree)**: `docs/current` holds the active goal ID (e.g. `Goal-6`). PRDs, architecture docs, and briefs live under `docs/<goal-id>/`; epics and stories live under `docs/<goal-id>/tickets/` (`tickets.toml` + epic/story `.md` plans).
- **Backlog / intake pool**: `todo/todo.md` is the single manual intake table (`T-YYYYMMDD-N`, statuses `进行中` / `部分完成` / `草案` / `已完成`). Solution docs live under `todo/solutions/T-<id>_<topic>.md` and are only written when the user asks for them.
- **Known open gaps ledger**: `_bmad-output/open-items.md` tracks active technical gaps (`A<N>`), guarded by `tests/test_deferred_id_registry.py` and `tests/test_deferred_ledger.py`.

Historical trees (`_bmad-output/Goal-3/tickets/`, `_bmad-output/Goal-2-v6/tickets/`) are read-only archives.

## Conventions

- **Read ticket status / next ticket**: use `tickets.py {status,next} <goal|epic dir>` (or inspect `docs/<goal-id>/tickets/tickets.toml` directly).
- **Mutate ticket status**: `tickets.py mark <goal|epic dir>` is the sole legal write path for BMAD ticket state (do not hand-edit ticket statuses out of band).
- **Never call `gh issue` / `gh pr`** as an issue tracker for this repo.
- **Ledger discipline**: never alter `A<N>` open-item counts or IDs without running the deferred-ledger guard tests.

## When a skill says "publish to the issue tracker"

- Planned multi-step work goes into the active BMAD ticket tree under `docs/<goal-id>/tickets/` via the BMAD workflow (never invent parallel ticket files in another folder).
- Unscheduled ideas or user-stated requests append to `todo/todo.md` with status `草案` only after confirming with the user.

## When a skill says "fetch the relevant ticket"

Look up the referenced identifier directly in the repo:

- Goal / Epic / Story ID (e.g. `Goal-6`, `E84`, `E84-S01`): read `docs/<goal-id>/brief.md`, the epic file, `tickets.toml`, and the story plan under `docs/<goal-id>/tickets/`.
- Todo ID (`T-YYYYMMDD-N`): read the row in `todo/todo.md` and its linked `todo/solutions/T-<id>_*.md` if present.
- Open-item ID (`A<N>`): read the entry in `_bmad-output/open-items.md`.
- Direct file path passed by the user: read that file.

If commits carry none of these references and the user supplies no path, ask the user or report `no spec available`.

## Wayfinding operations

Used by `/wayfinder`. Keep exploratory maps and child notes isolated under `.scratch/<effort>/` (`map.md` + `issues/NN-<slug>.md` with `Type:` / `Status:` / `Blocked by:` lines) so exploration does not pollute `docs/<goal-id>/tickets/`. Promote settled work into the BMAD ticket tree once approved.
