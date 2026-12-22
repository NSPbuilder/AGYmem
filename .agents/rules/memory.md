---
trigger: always_on
description: Project-level standalone Memory protocol — maintain .agents/memory.md in single-line causal narrative format and consolidate via memory-consolidate subagent when exceeding 237 lines or 23.7 KB.
---

# Project Memory Maintenance Protocol

This rule governs how agents read, write, and consolidate the project hot memory file `.agents/memory.md`.

## 1. When to Proactively Update `.agents/memory.md`

Update `.agents/memory.md` alongside (or immediately after) completing work whenever any of the following emerges:
1. **Durable user preferences or hard constraints**: Workflow expectations, style rules, naming/format conventions, or explicit prohibitions (mark `P0`).
2. **Key architectural or design decisions**: Settled approaches, trade-off rationales, and boundary contracts (mark `P1`).
3. **Verified pitfalls and runtime findings**: Non-obvious platform behavior, subtle bugs, or verification lessons that took effort to uncover (mark `P1`).
4. **Milestone handoff state**: Concise status and reusable takeaways at the end of a major phase (mark `P1`/`P2`).
5. **Pre-compaction reminder**: When the hook emits `[Memory Pre-Compaction Reminder]`, check whether any high-value conclusions from the current session have not yet been persisted and record them.

**Do NOT write**: Raw command output, one-off exploration chatter, step-by-step logs, or trivial details easily checked directly in code.

## 2. Read the Format Contract First (Single-Line & Byte Budget Discipline)

- Before every edit to `.agents/memory.md`, **read `## Format Contract (Read Before Writing or Consolidating)` at the top of the file**.
- Strictly follow the **one-line-per-entry** causal narrative format:
  `- \`[YYYY-MM-DD HH:MM]\` \`[P0|P1|P2|active|lesson|User|Agent|Joint|#tags]\` **Core Event/Decision** \`∵\` cause/evidence \`∴\` constraint/action/takeaway \`@scope\`` (`@scope` is optional; never split an entry into multi-line sub-bullets).
- **Per-entry soft byte budget**: Keep each hot entry concise — target **`<= 360 B` (English)** / **`<= 480 B` (CJK or mixed)** and **`<= 220 B` for `archived-ref` pointers**. **Never** cram multi-file diffs, test counts, or full parameter specs into a `> 500 B` single-line essay; store only the decision/constraint + cause and point `@scope` to the relevant file or doc.
- Never remove or corrupt the top Format Contract block or the four standard section headings (`Long-Term Constraints & Preferences`, `Active Project Memory`, `Distilled Lessons Learned`, `Hierarchical Archive Index`).

## 3. Threshold & Subagent Consolidation

- When the hook warns that `.agents/memory.md` exceeds **237 lines** or **23.7 KB (`23,700` bytes)** (`[Memory Consolidation Needed]` or `[Memory Consolidation Reminder]`), finish the current atomic step and invoke the **`memory-consolidate`** skill before ending the turn to delegate consolidation to a dedicated **`memory-consolidator` subagent**:
  - Protect `P0` hard constraints from loss or weakening (lossless merging of overlapping `P0` entries is allowed and encouraged when base floor is high);
  - Archive finished project memories to `.agents/memory/archive/` and maintain single-line `[P2|archived-ref|Joint|#archive]` pointers (rolling up into quarterly index files if `> 8` pointers or `> 2.4 KB`);
  - Distill reusable lessons learned in single-line causal narrative format and tighten verbose base-floor entries;
  - Metabolize (prune) obsolete or redundant entries (starting with `P2`) and pass `C1`–`C6` verification via `python3 .agents/hooks/memory_hook.py --check`.
- **No concurrent writes**: Do not write to `.agents/memory.md` from the main session while `memory-consolidator` is running, and do not spawn a duplicate `memory-consolidator` if one is already running.
- **Never** blindly truncate or delete memory entries just to shrink file size.
