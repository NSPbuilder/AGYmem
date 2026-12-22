# AGY Standalone Project Memory

> **English** | [简体中文](./README.zh-CN.md)

A zero-dependency, copy-paste **project memory system** for Google Antigravity (AGY) — built purely on Python 3 stdlib and AGY's native `.agents/` customizations.

**Why it exists:** AGY does not yet have built-in auto-memory. Across new sessions or `/compact` boundaries, durable user preferences, hard constraints, and hard-won pitfalls gradually fade or have to be repeated. This package gives any repository a self-describing, causal memory that injects itself cleanly, survives `/compact`, and consolidates itself in a background subagent before it bloats.

---

## What It Looks Like

Every memory entry in `.agents/memory.md` is **strictly one line** with a timestamp, priority weight (`P0`/`P1`/`P2`), status, actor, bolded decision, and explicit causal markers (`` `∵` `` because / `` `∴` `` therefore):

```markdown
- `[2026-01-15 10:00]` `[P0|active|User|#preference#constraint]` **Keep all hook scripts zero-dependency and free of absolute paths** `∵` `.agents/` is shared across machines where hardcoded paths or pip packages break portability `∴` use relative hook paths and Python 3 stdlib only `@.agents/`
```

The format contract is embedded at the top of `.agents/memory.md` itself — agents read it before every write or consolidation, so the file stays structured without external tooling.

---

## Quick Start (60 Seconds)

### Option A: Fresh project (no existing `.agents/hooks.json`)

Copy the `.agents/` folder into your project root:

```bash
cp -R .agents /path/to/your-project/
```

### Option B: Project already has `.agents/hooks.json`

1. Copy `.agents/memory.md`, `.agents/rules/memory.md`, `.agents/hooks/memory_hook.py`, and `.agents/skills/memory-consolidate/` into your project's `.agents/` directory.
2. Merge the top-level `"memory"` block from `.agents/hooks.json` into your existing `.agents/hooks.json`.
3. **Start a new AGY session** so AGY loads the new hooks, rule, and skill.

> **Zero absolute paths:** AGY runs hook commands with CWD set to the directory containing `hooks.json` (`.agents/`), so `python3 ./hooks/memory_hook.py ...` works out of the box on any machine.

---

## How It Works

Four decoupled pieces form the full lifecycle:

1. **Inject Once at Startup (`SessionStart`)**
   `.agents/hooks/memory_hook.py` injects `.agents/memory.md` once at the start of a main session using AGY's strict protojson `injectSteps` contract.
2. **Proactive Causal Writing (`.agents/rules/memory.md`)**
   An `always_on` rule instructs the agent to record durable preferences (`P0`), architectural decisions and verified pitfalls (`P1`), and milestone handoffs — while forbidding raw logs or one-off task chatter.
3. **Idempotent Post-Compaction Restore (`PreInvocation` + `PreToolUse`)**
   - Watches AGY's append-only transcript for new `type: "CHECKPOINT"` steps and re-injects `.agents/memory.md` **exactly once per compaction** (silent on normal turns; zero duplicate spam).
   - Emits an optional once-per-epoch `[Memory Pre-Compaction Reminder]` when `input_tokens + cache_read_tokens` crosses the high-water mark (default `350,000`).
   - Uses a two-layer subagent guard (`PreToolUse` `matcher: "*"` + stdin fields) so spawned subagents (such as read-only critics or the consolidator itself) are not polluted with main-session memory injections.
4. **Subagent-Delegated Deep Consolidation + `C1`–`C6` Deterministic Check (`.agents/skills/memory-consolidate/SKILL.md`)**
   When `.agents/memory.md` exceeds **237 lines or 23.7 KB (`23,700` bytes)** — intentionally right below AGY's 24,000-byte per-file rule cap — the hook emits a diagnostic `[Memory Consolidation Needed]` notice with per-section byte breakdown, base-floor health (`Healthy` / `Watch` / `High Floor`), and top-3 oversized hotspot lines. The main agent delegates consolidation to a dedicated `memory-consolidator` subagent (keeping main-session context clean):
   - Targets **`<= 14.5 KB`** (`>= 38%` headroom) via Step 2.5 lossless base-floor compaction (merging overlapping `P0` constraints without losing any clause and tightening verbose `Lessons`);
   - Archives finished project memories to `.agents/memory/archive/<YYYY-MM>-<topic>.md` with single-line `[P2|archived-ref|Joint|#archive]` pointers (rolling older pointers into quarterly indexes if `> 8` or `> 2.4 KB`);
   - Metabolizes (prunes) obsolete `P2` entries and runs `python3 .agents/hooks/memory_hook.py --check --before-bytes <N>` to verify `C1`–`C6` (honestly reporting `FLOOR_SATURATED` instead of dropping `P0` if `P0 + Contract > 15.5 KB`).

---

## How `/compact` Interacts With This Hook (Empirical Probe Notes)

AGY's built-in `/compact` already handles **in-flight task context** well (preserving `# User Requests` verbatim and summarizing active progress, file paths, and fixes inside `<summary>`). This package does **not** try to replace `/compact` — it complements it by guaranteeing your **durable cross-session memory** survives every compaction intact.

> [!NOTE]
> **Empirical AGY `/compact` Probe Findings (Observed in Live `PreInvocation` + `transcript_full.jsonl`)**
>
> Because AGY currently has no `PreCompact` or `PostCompact` hook events and its transcript internals are undocumented, we ran a read-only `PreInvocation` probe across a real `/compact` cycle before designing this hook. Sharing the exact observations here for other AGY hook authors:
>
> 1. **Append-only transcript**: `PreInvocation` receives `transcriptPath` pointing to `transcript_full.jsonl`. On `/compact`, the file is **never truncated or rewritten** — `step_index` continues monotonically.
> 2. **Dedicated `CHECKPOINT` record**: Compaction appends a distinct JSONL line:
>    ```json
>    {
>      "step_index": 507,
>      "source": "SYSTEM",
>      "type": "CHECKPOINT",
>      "status": "DONE",
>      "input_tokens": 3332,
>      "cache_read_tokens": 490667,
>      "output_tokens": 2660,
>      "content": "# Resuming from a compaction\n... # User Requests ... <summary>...</summary>"
>    }
>    ```
>    Anchoring restoration to `latest_checkpoint_step > last_checkpoint_step` gives 100% deterministic, zero-heuristic, once-per-compaction detection.
> 3. **Exact token visibility**: `PLANNER_RESPONSE` records expose `input_tokens`, `cache_read_tokens`, and `output_tokens` directly (in our probe, context dropped from ~494k tokens before `CHECKPOINT` to ~16k on the first post-compaction call), enabling accurate pre-compaction reminders without byte-size guessing.
> 4. **Critical timing quirk on `/compact <prompt>`**:
>    - `step N`: `USER_INPUT` (`/compact <prompt>`)
>    - `step N+1`: `PreInvocation (invocationNum: 0)` fires **before** compaction — `CHECKPOINT` does not exist yet, and any `SYSTEM_MESSAGE` injected here gets compacted away into `step N+2`.
>    - `step N+2`: `CHECKPOINT` is written (compaction occurs).
>    - `step N+3`: `PLANNER_RESPONSE` (first post-compaction model call; no `PreInvocation` runs between `step N+2` and `step N+3`).
>    - Next `PreInvocation` (`invocationNum: 1` after a tool call, or `invocationNum: 0` on the next user turn): `CHECKPOINT` is now present in `transcript_full.jsonl`, so post-compaction injection fires cleanly and survives.

**Best practice:** Run `/compact` **by itself** first, then send your next prompt — that way `PreInvocation(0)` on your next prompt detects the new `CHECKPOINT` and restores `.agents/memory.md` *before* the model replies. (If you run `/compact <prompt>` in one shot and the model replies with zero tool calls, memory restores automatically on the following turn.)

---

## File Layout

```text
.agents/
├── hooks.json                          # Registers SessionStart, PreInvocation, PreToolUse
├── memory.md                           # Self-describing hot memory (single-line causal format)
├── hooks/
│   └── memory_hook.py                  # Standalone Python 3 stdlib hook & --check CLI
├── rules/
│   └── memory.md                       # Always-on agent memory protocol
└── skills/
    └── memory-consolidate/
        └── SKILL.md                    # Subagent-delegated deep consolidation + C1-C6 critic
tests/
└── test_memory_hook.py                 # Zero-dependency Python 3 unittest suite
```

---

## Configuration & Requirements

- **Pre-compaction reminder threshold**: Set `AGY_MEMORY_HIGH_WATER_TOKENS` (default `350000`; set `0` to disable).
- **Consolidation re-reminder cadence**: Set `AGY_MEMORY_CONSOLIDATE_REMIND_TURNS` (default `3` new user turns while `.agents/memory.md` remains over threshold; set `0` for `mtime`-only debounce).
- **Per-entry hotspot threshold**: Set `AGY_MEMORY_ENTRY_SOFT_BYTES` (default `500` bytes for bilingual/CJK safety; English-only teams may tighten to `360`).
- **Deterministic CLI check & tests**: Run `python3 .agents/hooks/memory_hook.py --check [--json] [--before-bytes N]` anytime to inspect section breakdown, hotspots, base-floor health, and `C2`/`C4`/`C5`/`C6` (note: `C6` checks post-consolidation headroom `<= 15.5 KB` or delta pass, so an active `16–23.7 KB` file naturally reports `C6=FAIL` until consolidated); run `python3 -m unittest discover -s tests` for the full test suite.
- **Consolidation thresholds**: Edit `MAX_LINES` (`237`) and `MAX_BYTES` (`23700`) in `.agents/hooks/memory_hook.py` and keep the matching numbers in `.agents/memory.md`, `.agents/rules/memory.md`, and `.agents/skills/memory-consolidate/SKILL.md`.
- **Multilingual**: The hook is fully UTF-8 safe (`ensure_ascii=False`). Entries inside `.agents/memory.md` can be written in English, Chinese, or any mixed language.
- **Requirements**: Google Antigravity (AGY) with `.agents/` hooks, rules, and skills enabled; Python 3.10+ as `python3` on `PATH` (stdlib only, zero `pip` installs).
