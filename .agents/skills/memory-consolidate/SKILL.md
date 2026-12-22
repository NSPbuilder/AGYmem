---
name: memory-consolidate
description: >-
  Consolidate, hierarchically archive, losslessly compact base floor, metabolize,
  and C1-C6 critic-audit `.agents/memory.md` via a dedicated subagent when it
  exceeds 237 lines or 23.7 KB (23,700 bytes), or when the user asks to organize
  project memory. Preserves the embedded single-line causal narrative format.
---

# Memory Consolidate (Subagent-Delegated Deep Archiving, Base-Floor Compaction & Metabolism)

Run this workflow when `.agents/memory.md` exceeds **237 lines** or **23.7 KB (`23,700` bytes)** (hook emits `[Memory Consolidation Needed]` or `[Memory Consolidation Reminder]`), or when the user asks to consolidate project memory.

## Dispatch Mode: Dedicated Subagent (Default)

To avoid bloating the main session's context (which could itself trigger `/compact`) and to keep audit perspective fresh, **delegate consolidation to a dedicated subagent by default**:

1. **Define and invoke `memory-consolidator`**:
   - Register via `define_subagent` with `Name: "memory-consolidator"`, `EnableWriteTools: true`, `EnableSubagentTools: false`, `EnableMCPTools: false`.
   - Pass Steps 1–5 below (along with the pre-consolidation byte count if known) as its task prompt and launch via `invoke_subagent`.
   - **Strict write boundary**: Explicitly restrict the subagent to reading/writing ONLY `.agents/memory.md` and `.agents/memory/archive/`. Do not modify any other project files.
2. **No-concurrent-write & single-instance guard**:
   - After dispatching `memory-consolidator`, the main session MUST NOT write to `.agents/memory.md` or spawn a second `memory-consolidator` until the running subagent reports completion.
3. **Inline fallback**:
   - If the host environment does not support `define_subagent` / `invoke_subagent`, execute Steps 1–5 directly inline and note `inline fallback` in the final summary.

---

## Subagent Execution Procedure (Steps 1–5)

### Step 1: Read the Format Contract & Deterministic Baseline
1. Read `.agents/memory.md` in full, starting with **`## Format Contract`** at the top, and note the single-line causal narrative format and the four fixed section headings.
2. Run `python3 .agents/hooks/memory_hook.py --check --json` to capture exact baseline `before_bytes`, line count, per-section byte breakdown, base-floor health lamp (`Healthy` / `Watch` / `High Floor`), and hotspot line numbers (`> 500 B` by default, or `AGY_MEMORY_ENTRY_SOFT_BYTES`).
3. List any existing archive files under `.agents/memory/archive/` (create the directory on demand when archiving).

### Step 2: Classify Every Entry into Four Buckets
Review every entry in `.agents/memory.md` by weight (`P0`/`P1`/`P2`) and activity status:
1. **Keep Hot**:
   - `P0` durable user preferences and hard constraints (`## Long-Term Constraints & Preferences`; never dropped or weakened);
   - Active `P1` ongoing work context and open decisions (`## Active Project Memory`).
2. **Archive Finished Project Memory**:
   - Move completed, closed, or inactive project/phase entries intact into `.agents/memory/archive/<YYYY-MM>-<topic-slug>.md`;
   - Preserve the single-line causal narrative format in archive files and add a header noting the archive date and covered date range;
   - Add a concise single-line pointer (`<= 220 B`) in `## Hierarchical Archive Index`:
     `- \`[YYYY-MM-DD]\` \`[P2|archived-ref|Joint|#archive]\` **Topic summary (date range)** \`∵\` archive reason \`→\` \`.agents/memory/archive/<YYYY-MM>-<topic-slug>.md\``
   - **Archive Index Rollup**: If `## Hierarchical Archive Index` exceeds **8 pointers** OR **`2,400` bytes**, roll older monthly pointers into a single quarterly index file (`.agents/memory/archive/<YYYY>-Q<N>-index.md`) and replace them in the hot index with one `[P2|archived-ref|Joint|#archive]` pointer to that quarterly index.
3. **Distill Lessons Learned**:
   - Extract cross-phase, reusable principles, verified pitfalls, and design takeaways from finished work into `## Distilled Lessons Learned` in strict single-line causal format:
     `- \`[YYYY-MM-DD HH:MM]\` \`[P0|P1|lesson|User|Agent|Joint|#tags]\` **Core Lesson** \`∵\` cause/evidence \`∴\` constraint/action/takeaway \`@scope\`` (`@scope` optional; strictly 1 line per entry).
4. **Metabolize (Prune)**:
   - Merge duplicates;
   - Prioritize removing superseded, contradicted, expired, or minor `P2` entries.

### Step 2.5: Base-Floor Lossless Compaction (Required When Still `> 14.5 KB`)
If archiving finished `Active` entries and pruning `P2` still leaves `.agents/memory.md` **`> 14,500` bytes (`> 14.5 KB`)**, execute lossless base-floor compaction without dropping any `P0` constraint:
1. **Lossless `P0` Deduplication & Tightening** (distinguishing *"never drop/weaken `P0`"* from *"losslessly merge overlapping `P0`"*):
   - Merge multiple `P0` entries covering the same domain/topic into one crisp entry while preserving every original constraint clause, keyword, and `@scope`;
   - Rewrite any verbose hotspot entry (`> 500 B`, or exceeding `AGY_MEMORY_ENTRY_SOFT_BYTES`) into a tight causal line (compacting the `<= 480 B` CJK writing target down to `<= 360 B` EN / `<= 450 B` CJK/mixed), pointing `@scope` to existing repo docs instead of repeating detailed specs inline.
2. **Distilled Lessons Compaction**:
   - Remove obsolete one-off patch lessons whose full record already lives in `.agents/memory/archive/`;
   - Tighten remaining reusable lessons to `<= 360 B` (EN) / `<= 450 B` (CJK/mixed), ensuring zero `> entry_soft_bytes` hotspots remain in `## Distilled Lessons Learned`.
3. **Archive Index Rollup**: Ensure `## Hierarchical Archive Index` is `<= 8` pointers and `<= 2,400` bytes.

### Step 3: Write Back Within Health Target
1. Update `.agents/memory.md`, **preserving the top Format Contract block and all four standard section headings verbatim**.
2. Target healthy headroom: strictly **`<= 237` lines AND `<= 23,700` bytes**, with deep-consolidation target **`<= 14,500` bytes (`<= 14.5 KB`, leaving `>= 38%` headroom)**.

### Step 4: Mandatory Deterministic Verification & Lightweight Critic (`C1`–`C6`)
1. **Run deterministic checker first**:
   ```bash
   python3 .agents/hooks/memory_hook.py --check --before-bytes <before_bytes> --json
   ```
   This deterministically verifies Structure, `C2`, `C4`, `C5`, `C6`, section breakdown, hotspots, and base-floor health lamp.
2. **Complete semantic Critic audit (`C1` & `C3`)** and verify all six checks pass. **If any check fails, fix it in place and re-run `--check` before reporting done**:

| Check | Criterion | Pass Condition |
| :--- | :--- | :--- |
| **C1** | Zero `P0` Hard-Constraint Loss | Every active `P0` preference, hard constraint, and sub-clause from before consolidation remains intact and unweakened (lossless merges must retain all clauses) |
| **C2** | Single-Line Causal Format Integrity | Verified by `--check`: every hot `active`/`lesson` entry is strictly 1 line with timestamp, `[P0/P1/P2\|status\|actor\|#tags]`, bolded headline, `` `∵` ``, `` `∴` ``; every `archived-ref` matches pointer syntax |
| **C3** | Zero Fabrication / Drift | No invented timestamps, facts, causes, or conclusions absent from the original memory or verified workspace files |
| **C4** | Archive Reachability | Verified by `--check`: every referenced `.agents/memory/archive/*.md` file exists on disk and is non-empty |
| **C5** | Hard Budget | Verified by `--check`: `lines <= 237` AND `bytes <= 23700` |
| **C6** | Anti-Shallow Headroom | Verified by `--check`: `bytes <= 15,500`, OR (`freed >= 25%` AND `headroom >= 7.5 KB`). If `P0 + Contract > 15.5 KB` makes `<= 15.5 KB` unreachable even after `active_count == 0`, rolled-up `Archive Index`, and compact `Lessons`, **never drop `P0`** — report `C6: FLOOR_SATURATED (P0+Contract = X KB)` so the user can decide which `P0`s move to repo docs |

### Step 5: Report Summary to Main Agent
Return a concise summary (which the main agent relays to the user):
- Size delta & headroom: `before lines / before KB -> after lines / after KB (freed X KB, headroom Y KB, Floor Health lamp)`;
- Newly archived files & any quarterly index rollups (relative paths);
- `P0` lossless merges & lessons distilled/tightened;
- Entries metabolized/pruned;
- Critic verdict (`PASS` or `PASS with C6: FLOOR_SATURATED`, plus `C1`–`C6` status from `--check`).
