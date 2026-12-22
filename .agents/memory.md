# Project Memory (Hot Layer)

> Auto-injected by the standalone Memory Hook on `SessionStart` and once after every `/compact` (`CHECKPOINT`).

## Format Contract (Read Before Writing or Consolidating)

1. **One Line Per Entry** (no multi-line sub-bullets; soft target `<= 360 B` EN / `<= 480 B` CJK, `archived-ref <= 220 B`; never write `> 500 B` single-line essays):
   - Hot (`active` / `lesson`):
     ```markdown
     - `[YYYY-MM-DD HH:MM]` `[P0|P1|P2|active|lesson|User|Agent|Joint|#tags]` **Core Decision** `∵` cause `∴` action `@scope`
     ```
   - Archive pointer (`## Hierarchical Archive Index` only):
     ```markdown
     - `[YYYY-MM-DD]` `[P2|archived-ref|Joint|#archive]` **Topic (date range)** `∵` reason `→` `.agents/memory/archive/<YYYY-MM>-<topic>.md`
     ```
   - Weights: `P0` hard constraint (never dropped; overlapping `P0`s may be losslessly merged) | `P1` key decision/pitfall | `P2` routine context (prune first). `@scope` optional.
2. **Do NOT record**: raw logs, one-off chatter, or implementation specs easily linked by path.
3. **Threshold & Consolidation**: Exceeding **237 lines** or **23.7 KB (`23,700` B)** triggers `memory-consolidate` via `memory-consolidator` subagent (target `<= 14.5 KB`, lossless P0/Lessons compaction, Archive Index rollup `> 8` / `> 2.4 KB`, `C1`–`C6` via `memory_hook.py --check`).
4. **Structure**: Never delete this contract or the four `##` section headings below.

---

## Long-Term Constraints & Preferences

<!-- Durable user preferences & hard constraints (`P0`). Example:
- `[2026-01-15 10:00]` `[P0|active|User|#preference#constraint]` **Keep hook scripts stdlib-only with relative paths** `∵` `.agents/` is shared across machines where hardcoded paths break portability `∴` use relative hook paths and Python 3 stdlib only `@.agents/`
-->

---

## Active Project Memory

<!-- Ongoing `P1` decisions and active handoff context. Archive finished phases under `.agents/memory/archive/`. -->

---

## Distilled Lessons Learned

<!-- Reusable cross-phase lessons (`P0`/`P1`, status `lesson`) in single-line causal format. -->

---

## Hierarchical Archive Index

> Single-line `[P2|archived-ref|Joint|#archive]` pointers to `.agents/memory/archive/*.md` (roll older pointers into `<YYYY>-Q<N>-index.md` if `> 8` or `> 2.4 KB`). No archive files yet.
