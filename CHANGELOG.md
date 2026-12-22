# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - 2026-12-21

### Added
- **Diagnostic breakdown & hotspot alerts in `memory_hook.py`**: Over-threshold `[Memory Consolidation Needed]` notices now include a lazy 2-line breakdown (`Contract`, `P0`, `Active`, `Lessons`, `Archive`), base-floor health (`Healthy` / `Watch` / `High Floor`), and top-3 oversized entries (computed only when over threshold; zero overhead on normal turns).
- **Deterministic `--check` CLI mode**: Mutually exclusive with `--event` and completely stdin-free (`python3 .agents/hooks/memory_hook.py --check [--json] [--file PATH] [--project-root DIR] [--before-bytes N]`), deterministically validating structure, `C2` (single-line causal syntax), `C4` (non-empty archive targets), `C5` (hard budget), and `C6` (anti-shallow headroom + strict `FLOOR_SATURATED` guard).
- **Deep base-floor consolidation (`Step 2.5`) & Archive Index Rollup in `SKILL.md`**: Tightens consolidation target from `<= 18 KB` to `<= 14.5 KB` (`>= 38%` headroom), authorizes lossless merging of overlapping `P0` entries and tightening of verbose `Lessons` without losing any `P0` clause, rolls older archive pointers into quarterly indexes when `> 8` pointers or `> 2.4 KB`, and upgrades Critic self-check to `C1`–`C6`.
- **`AGY_MEMORY_ENTRY_SOFT_BYTES` environment variable**: Configurable per-entry hotspot threshold (default `500` bytes for bilingual/CJK UTF-8 compatibility; English-only projects can tighten to `360`).
- **Committed stdlib test suite (`tests/test_memory_hook.py`)**: Zero-dependency Python 3 `unittest` suite covering `--event`, v0.2.0 turn re-reminders, bilingual `_analyze_memory()`, and `--check` pass/fail/`FLOOR_SATURATED` scenarios.

### Changed
- **Trimmed `Format Contract` in `.agents/memory.md` template**: Reduced header + contract boilerplate from `~2.37 KB` to `~1.4 KB` (`1,445` bytes) while preserving all four rules and standard section headings, freeing `~0.9 KB` of permanent headroom on new projects.
- **Per-entry soft byte discipline in `rules/memory.md`**: Added writing guidelines (`<= 360 B` EN / `<= 480 B` CJK/mixed, `archived-ref <= 220 B`) and explicitly prohibited `> 500 B` single-line essays.

## [0.2.0] - 2026-12-14

### Added
- **Turn-based consolidation re-reminder (`[Memory Consolidation Reminder]`)**: When `.agents/memory.md` remains over the `237 lines / 23.7 KB` threshold across subsequent user turns without further file edits, the hook emits a concise reminder every `3` new user turns instead of staying silent after the initial `mtime` warning.
- **`AGY_MEMORY_CONSOLIDATE_REMIND_TURNS` environment variable**: Configures the re-reminder interval in new user turns (default `3`; set `0` to revert to `mtime`-only debounce). Documented in `README.md` and `README.zh-CN.md`.

### Changed
- **Actionable initial consolidation instruction**: Tightened `[Memory Consolidation Needed]` to instruct the agent to finish the current atomic step and invoke `memory-consolidate` before ending the turn, with an explicit guard not to spawn a duplicate `memory-consolidator` subagent if one is already running in the background.

### Fixed
- **Automatic warn-state reset below threshold**: Clears `last_consolidate_warn_mtime` and `over_threshold_turns_since_warn` once `.agents/memory.md` returns within budget, preventing stale debounce state if a file with an older `mtime` is later restored.
- **Protojson zero-value compatibility**: `_is_turn_start()` defaults omitted `invocationNum` to `0` so turn-start counting remains reliable under protobuf3 `protojson`, while staying silent during mid-turn tool loops (`invocationNum > 0`).

## [0.1.0] - 2026-12-10

### Added
- Initial public release of the zero-dependency standalone project memory system for Google Antigravity (AGY).
- Self-describing single-line causal memory template (`.agents/memory.md`) with embedded Format Contract, `P0`/`P1`/`P2` priority weights, inline causal markers (`` `∵` `` / `` `∴` ``), and four fixed sections.
- Always-on maintenance protocol (`.agents/rules/memory.md`).
- Standalone Python 3 stdlib hook (`.agents/hooks/memory_hook.py` + `.agents/hooks.json`) using AGY's strict protojson `injectSteps` contract, relative paths, `SessionStart` injection, idempotent post-`CHECKPOINT` restoration, `237 lines / 23.7 KB` consolidation threshold detection, optional `AGY_MEMORY_HIGH_WATER_TOKENS` pre-compaction reminder, and two-layer subagent isolation.
- Subagent-delegated consolidation skill (`.agents/skills/memory-consolidate/SKILL.md`) with hierarchical archiving under `.agents/memory/archive/`, lesson distillation, `P2` metabolism, no-concurrent-write guard, and mandatory `C1`–`C5` lightweight Critic self-check.
- Bilingual documentation (`README.md` and `README.zh-CN.md`) including empirical AGY `/compact` probe notes, MIT `LICENSE`, and `.gitignore`.
