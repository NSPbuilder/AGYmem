#!/usr/bin/env python3
"""Standalone project-level AGY Memory Hook (Python 3 stdlib only, zero external deps).

Handles:
- --event session_start: inject .agents/memory.md once for main sessions and check scale thresholds.
- --event pre_invocation:
  1. Detect new AGY compaction records (type == "CHECKPOINT") in transcriptPath
     and idempotently re-inject .agents/memory.md once per checkpoint.
  2. Detect when .agents/memory.md exceeds 237 lines or 23.7 KB (23,700 bytes),
     emit a diagnostic breakdown + hotspot notice, and gently re-remind every N
     new user turns (default 3) if still over threshold.
  3. Optionally remind the agent to persist unsaved decisions/lessons when
     context tokens cross a configurable high-water mark (once per checkpoint epoch).
- --event pre_tool_use (matcher: "*"):
  Record a short-lived dispatch marker on subagent-spawning tools so newly spawned
  subagent sessions are suppressed from receiving main-session memory injections.
- --check [--json] [--file PATH] [--project-root DIR] [--before-bytes N]:
  Standalone, stdin-free deterministic checker for structure, C2, C4, C5, C6,
  section breakdown, hotspots, and base-floor health lamp.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

MAX_LINES = 237
MAX_BYTES = 23700  # 23.7 KB (decimal; sits just under AGY's 24,000-byte per-file rule cap)
DEFAULT_HIGH_WATER_TOKENS = 350_000
DEFAULT_CONSOLIDATE_REMIND_TURNS = 3
DEFAULT_ENTRY_SOFT_BYTES = 500
ARCHIVE_MAX_COUNT = 8
ARCHIVE_MAX_BYTES = 2400
C6_TARGET_BYTES = 14500
C6_PASS_BYTES = 15500
C6_FREED_MIN_RATIO = 0.25
C6_MIN_HEADROOM_BYTES = 7500
FLOOR_HEALTHY_BYTES = 12000
FLOOR_WATCH_BYTES = 15500
SUBAGENT_DISPATCH_TTL_SECONDS = 15.0
SUBAGENT_MAX_TRACKED = 128
_SUBAGENT_DISPATCH_TOOLS = frozenset({"invoke_subagent", "swarm", "run_workflow"})

_SECTION_PREFIXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("contract", ("## Format Contract", "## 格式规范")),
    ("p0", ("## Long-Term Constraints", "## 长期约束")),
    ("active", ("## Active Project Memory", "## 活跃项目记忆")),
    ("lessons", ("## Distilled Lessons Learned", "## 提炼的经验教训")),
    ("archive", ("## Hierarchical Archive Index", "## 分层归档索引")),
)

_HOT_ENTRY_RE = re.compile(
    r"^- `\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\]` "
    r"`\[(P[012])\|(active|lesson)\|[^|\]]+\|#[^\]]+\]` "
    r"\*\*.+?\*\*.*`∵`.*?\S.*?`∴`\s*\S"
)
_ARCHIVE_ENTRY_RE = re.compile(
    r"^- `\[\d{4}-\d{2}-\d{2}\]` "
    r"`\[P[012]\|archived-ref\|[^|\]]+\|#[^\]]+\]` "
    r"\*\*.+?\*\*.*`∵`.+`→`\s*`([^`]+)`"
)
_ARCHIVE_PATH_FALLBACK_RE = re.compile(r"`([^`]*\.agents/memory/archive/[^`]+\.md)`")


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _emit_inject(text: str) -> None:
    """Emit strict AGY protojson injectSteps payload for SessionStart / PreInvocation."""
    if not text.strip():
        _emit({})
        return
    _emit(
        {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": text,
                    }
                }
            ]
        }
    )


def _read_stdin_json() -> dict[str, Any]:
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _normalize_project_root(p: Path) -> Path:
    return p.parent if p.name == ".agents" else p


def _script_project_root() -> Path:
    parents = Path(__file__).resolve().parents
    return parents[2] if len(parents) > 2 else parents[-1]


def _resolve_project_root(hook_input: dict[str, Any]) -> Path:
    paths = hook_input.get("workspacePaths")
    if isinstance(paths, list) and paths:
        first = str(paths[0]).strip()
        if first:
            p = _normalize_project_root(Path(first))
            if p.is_dir():
                return p
    cwd_str = str(hook_input.get("cwd", "")).strip()
    if cwd_str:
        p = _normalize_project_root(Path(cwd_str))
        if p.is_dir():
            return p
    # Fallback: <project>/.agents/hooks/memory_hook.py -> <project>
    return _script_project_root()


def _project_hash(project_root: Path) -> str:
    return hashlib.sha256(str(project_root.resolve()).encode("utf-8")).hexdigest()[:12]


def _uid_tag() -> str:
    getuid = getattr(os, "getuid", None)
    return str(getuid()) if callable(getuid) else "0"


def _subagent_marker_paths(project_root: Path) -> tuple[Path, Path]:
    base = Path(tempfile.gettempdir())
    h = _project_hash(project_root)
    u = _uid_tag()
    return (
        base / f"agy_memory_subagent_{u}_{h}_dispatch.json",
        base / f"agy_memory_subagent_{u}_{h}_sessions.json",
    )


def _write_json_atomic(path: Path, data: Any) -> None:
    tmp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass


def _is_subagent_session(project_root: Path, hook_input: dict[str, Any]) -> bool:
    """Two-layer standalone subagent detection (stdin fields + dispatch TTL marker)."""
    for key in (
        "agent_id",
        "agentId",
        "parentConversationId",
        "parent_conversation_id",
        "subagentType",
        "subagent_type",
    ):
        val = hook_input.get(key)
        if isinstance(val, str) and val.strip():
            return True
    for key in ("isSubagent", "is_subagent", "subagent"):
        if hook_input.get(key) is True:
            return True

    session_id = str(hook_input.get("conversationId", "")).strip()
    if not session_id:
        return False

    dispatch_path, sessions_path = _subagent_marker_paths(project_root)
    tracked: list[str] = []
    try:
        if sessions_path.is_file():
            raw = json.loads(sessions_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                tracked = [item for item in raw if isinstance(item, str)]
    except Exception:
        tracked = []

    if session_id in tracked:
        return True

    try:
        if dispatch_path.is_file():
            record = json.loads(dispatch_path.read_text(encoding="utf-8"))
            if isinstance(record, dict):
                parent_id = str(record.get("parent_session_id", "")).strip()
                dispatched_at = float(record.get("dispatched_at", 0.0) or 0.0)
                ttl = float(record.get("ttl_seconds", SUBAGENT_DISPATCH_TTL_SECONDS))
                age = time.time() - dispatched_at
                if 0.0 <= age <= ttl and parent_id and session_id != parent_id:
                    tracked.append(session_id)
                    tracked = tracked[-SUBAGENT_MAX_TRACKED:]
                    _write_json_atomic(sessions_path, tracked)
                    return True
    except Exception:
        pass

    return False


def _resolve_state_path(hook_input: dict[str, Any], project_root: Path) -> Path:
    artifact_dir = str(hook_input.get("artifactDirectoryPath", "")).strip()
    if artifact_dir:
        return Path(artifact_dir) / "scratch" / ".agy_memory_hook_state.json"
    conv_id = str(hook_input.get("conversationId", "")).strip() or str(project_root)
    digest = hashlib.sha256(conv_id.encode("utf-8")).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / f"agy_memory_hook_{_uid_tag()}_{digest}.json"


def _load_state(state_path: Path) -> dict[str, Any]:
    try:
        if state_path.is_file():
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _resolve_transcript_path(hook_input: dict[str, Any]) -> Path | None:
    tp = str(hook_input.get("transcriptPath", "")).strip()
    if tp:
        p = Path(tp)
        if p.is_file():
            return p
    artifact_dir = str(hook_input.get("artifactDirectoryPath", "")).strip()
    if artifact_dir:
        for name in ("transcript_full.jsonl", "transcript.jsonl"):
            candidate = Path(artifact_dir) / ".system_generated" / "logs" / name
            if candidate.is_file():
                return candidate
    return None


def _scan_transcript(transcript_path: Path | None) -> tuple[int, int]:
    """Return (latest_checkpoint_step, latest_context_tokens) in a single fast pass."""
    if not transcript_path or not transcript_path.is_file():
        return 0, 0

    latest_checkpoint_step = 0
    latest_context_tokens = 0

    try:
        with transcript_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                has_cp = '"CHECKPOINT"' in line
                has_pr = '"PLANNER_RESPONSE"' in line and '"input_tokens"' in line
                if not (has_cp or has_pr):
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                rec_type = obj.get("type")
                if rec_type == "CHECKPOINT":
                    step = int(obj.get("step_index", 0) or 0)
                    if step > latest_checkpoint_step:
                        latest_checkpoint_step = step
                elif rec_type == "PLANNER_RESPONSE":
                    inp = int(obj.get("input_tokens", 0) or 0)
                    cache_read = int(obj.get("cache_read_tokens", 0) or 0)
                    latest_context_tokens = inp + cache_read
    except Exception:
        return latest_checkpoint_step, latest_context_tokens

    return latest_checkpoint_step, latest_context_tokens


def _read_memory_file(memory_path: Path) -> tuple[str, int, int, float] | None:
    """Return (text, line_count, byte_size, mtime) or None if missing/empty."""
    if not memory_path.is_file():
        return None
    try:
        stat = memory_path.stat()
        raw = memory_path.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        if not text.strip():
            return None
        line_count = len(text.splitlines())
        return text, line_count, len(raw), float(stat.st_mtime)
    except Exception:
        return None


def _is_over_threshold(line_count: int, byte_size: int) -> bool:
    return line_count > MAX_LINES or byte_size > MAX_BYTES


def _entry_soft_bytes() -> int:
    raw = os.environ.get("AGY_MEMORY_ENTRY_SOFT_BYTES", "").strip()
    if not raw:
        return DEFAULT_ENTRY_SOFT_BYTES
    try:
        return max(100, int(raw))
    except ValueError:
        return DEFAULT_ENTRY_SOFT_BYTES


def _classify_heading(stripped_line: str) -> str | None:
    if not stripped_line.startswith("## "):
        return None
    for key, prefixes in _SECTION_PREFIXES:
        if any(stripped_line.startswith(prefix) for prefix in prefixes):
            return key
    return "other"


def _analyze_memory(text: str, soft_bytes: int | None = None) -> dict[str, Any]:
    """Single-pass bilingual analyzer for section bytes, active counts, hotspots, and C2/C4 data."""
    if soft_bytes is None:
        soft_bytes = _entry_soft_bytes()

    sections: dict[str, dict[str, int]] = {
        key: {"bytes": 0, "count": 0}
        for key in ("contract", "p0", "active", "lessons", "archive", "other")
    }
    found_headings: set[str] = set()
    hotspots: list[dict[str, Any]] = []
    c2_errors: list[dict[str, Any]] = []
    archive_refs: list[dict[str, Any]] = []
    lessons_hotspots_count = 0

    current_section = "contract"
    fence_marker: str | None = None
    in_html_comment = False

    raw_lines = text.splitlines(keepends=True)
    for lineno, raw_line in enumerate(raw_lines, 1):
        stripped = raw_line.strip()
        line_bytes = len(raw_line.encode("utf-8"))

        if fence_marker is None and not in_html_comment:
            new_sec = _classify_heading(stripped)
            if new_sec is not None:
                current_section = new_sec
                if new_sec != "other":
                    found_headings.add(new_sec)

        sections[current_section]["bytes"] += line_bytes

        # 1. Active fenced code block takes precedence over HTML comments
        if fence_marker is not None:
            ch = fence_marker[0]
            if len(stripped) >= len(fence_marker) and set(stripped) == {ch}:
                fence_marker = None
            continue

        # 2. Active HTML comment takes precedence over opening new fences
        if in_html_comment:
            if "-->" in stripped:
                in_html_comment = False
            continue

        # 3. Open fenced code block (CommonMark: backtick fence info cannot contain backticks)
        m_fence = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if m_fence:
            marker, info = m_fence.group(1), m_fence.group(2)
            if not (marker[0] == "`" and "`" in info):
                fence_marker = marker
                continue

        # 4. Open HTML comment
        if stripped.startswith("<!--"):
            if "-->" not in stripped:
                in_html_comment = True
            continue

        if current_section not in ("p0", "active", "lessons", "archive"):
            continue

        # Detect disallowed indented sub-bullets (-, *, +) inside memory sections
        if re.match(r"^[ \t]+[-*+]\s+", raw_line):
            c2_errors.append(
                {
                    "line": lineno,
                    "section": current_section,
                    "reason": "indented multi-line sub-bullet not allowed (strictly 1 line per entry)",
                }
            )
            continue

        # Detect alternate top-level bullet markers (* or +)
        if re.match(r"^[*+]\s+", raw_line):
            sections[current_section]["count"] += 1
            c2_errors.append(
                {
                    "line": lineno,
                    "section": current_section,
                    "reason": "non-standard bullet marker (use `- ` instead of `* ` or `+ `)",
                }
            )
            continue

        if not raw_line.startswith("- "):
            continue

        sections[current_section]["count"] += 1
        entry_bytes = len(stripped.encode("utf-8"))

        if current_section in ("p0", "active", "lessons"):
            if not _HOT_ENTRY_RE.match(stripped):
                c2_errors.append(
                    {
                        "line": lineno,
                        "section": current_section,
                        "reason": "malformed single-line causal entry (expected timestamp, [P0|P1|P2|status|actor|#tags], **headline**, `∵`, `∴`)",
                    }
                )
            if entry_bytes > soft_bytes:
                hotspots.append(
                    {"line": lineno, "section": current_section, "bytes": entry_bytes}
                )
                if current_section == "lessons":
                    lessons_hotspots_count += 1
        elif current_section == "archive":
            m = _ARCHIVE_ENTRY_RE.match(stripped)
            if m:
                archive_refs.append({"line": lineno, "path": m.group(1).strip()})
            else:
                c2_errors.append(
                    {
                        "line": lineno,
                        "section": "archive",
                        "reason": "malformed archived-ref pointer (expected `[YYYY-MM-DD]` `[P2|archived-ref|actor|#tag]` **summary** `∵` reason `→` `path`)",
                    }
                )
                fb = _ARCHIVE_PATH_FALLBACK_RE.search(stripped)
                if fb:
                    archive_refs.append({"line": lineno, "path": fb.group(1).strip()})

    hotspots.sort(key=lambda item: (-item["bytes"], item["line"]))
    total_bytes = len(text.encode("utf-8"))
    total_lines = len(text.splitlines())
    base_floor_bytes = (
        sections["contract"]["bytes"]
        + sections["p0"]["bytes"]
        + sections["lessons"]["bytes"]
        + sections["archive"]["bytes"]
    )
    if base_floor_bytes < FLOOR_HEALTHY_BYTES:
        floor_health = "Healthy"
    elif base_floor_bytes <= FLOOR_WATCH_BYTES:
        floor_health = "Watch"
    else:
        floor_health = "High Floor"

    required_headings = ("contract", "p0", "active", "lessons", "archive")
    missing_headings = [k for k in required_headings if k not in found_headings]

    return {
        "total_lines": total_lines,
        "total_bytes": total_bytes,
        "soft_bytes": soft_bytes,
        "sections": sections,
        "base_floor_bytes": base_floor_bytes,
        "floor_health": floor_health,
        "hotspots": hotspots,
        "lessons_hotspots_count": lessons_hotspots_count,
        "c2_errors": c2_errors,
        "archive_refs": archive_refs,
        "missing_headings": missing_headings,
    }


def _format_diagnostic_lines(analysis: dict[str, Any]) -> str:
    sec = analysis["sections"]
    other_part = (
        f" | Other {sec['other']['bytes'] / 1000:.1f}KB"
        if sec["other"]["bytes"] > 0
        else ""
    )
    breakdown = (
        f"Breakdown: Contract {sec['contract']['bytes'] / 1000:.1f}KB | "
        f"P0 {sec['p0']['bytes'] / 1000:.1f}KB ({sec['p0']['count']}) | "
        f"Active {sec['active']['bytes'] / 1000:.1f}KB ({sec['active']['count']}) | "
        f"Lessons {sec['lessons']['bytes'] / 1000:.1f}KB ({sec['lessons']['count']}) | "
        f"Archive {sec['archive']['bytes'] / 1000:.1f}KB ({sec['archive']['count']}){other_part}"
    )
    hotspots = analysis["hotspots"]
    soft = analysis["soft_bytes"]
    floor_kb = analysis["base_floor_bytes"] / 1000.0
    if hotspots:
        top3 = ", ".join(f"L{h['line']} {h['bytes']}B" for h in hotspots[:3])
        hotspot_str = f"{len(hotspots)} entries > {soft}B (top: {top3})"
    else:
        hotspot_str = f"0 entries > {soft}B"
    action_hint = (
        " -> run Step 2.5 lossless P0/Lessons compaction in addition to archiving Active."
        if analysis["base_floor_bytes"] > FLOOR_WATCH_BYTES
        else "."
    )
    return f"{breakdown}\nHotspots: {hotspot_str}; Base floor = {floor_kb:.1f}KB ({analysis['floor_health']}){action_hint}"


def _format_consolidation_notice(
    line_count: int, byte_size: int, analysis: dict[str, Any] | None = None
) -> str:
    kb = byte_size / 1000.0
    diag = f"\n{_format_diagnostic_lines(analysis)}" if analysis is not None else ""
    return (
        f"[Memory Consolidation Needed]\n"
        f"`.agents/memory.md` is currently **{line_count} lines / {kb:.2f} KB**, "
        f"exceeding the threshold ({MAX_LINES} lines / {MAX_BYTES / 1000:.1f} KB).{diag}\n"
        f"Finish the current atomic step, then immediately invoke the `memory-consolidate` skill "
        f"before ending this turn to delegate consolidation to a dedicated `memory-consolidator` "
        f"subagent (do not write to `.agents/memory.md` concurrently from the main session; if a "
        f"`memory-consolidator` subagent is already running in the background, wait for it to finish "
        f"instead of spawning another): target `<= {C6_TARGET_BYTES / 1000:.1f} KB`, archive finished "
        f"Active entries, run Step 2.5 lossless P0/Lessons compaction if needed, and verify with "
        f"`python3 .agents/hooks/memory_hook.py --check --before-bytes {byte_size}`."
    )


def _format_consolidation_re_reminder(line_count: int, byte_size: int) -> str:
    kb = byte_size / 1000.0
    return (
        f"[Memory Consolidation Reminder]\n"
        f"`.agents/memory.md` is still over threshold (**{line_count} lines / {kb:.2f} KB**; "
        f"limit {MAX_LINES} lines / {MAX_BYTES / 1000:.1f} KB). Finish the current atomic step, "
        f"then immediately invoke `memory-consolidate` before ending this turn (if "
        f"`memory-consolidator` is already running in the background, wait for it instead of spawning another)."
    )


def _format_high_water_notice(tokens: int, threshold: int) -> str:
    return (
        f"[Memory Pre-Compaction Reminder]\n"
        f"Current context usage is ~**{tokens:,} tokens** (high-water mark: {threshold:,}). "
        f"Before `/compact` occurs, check whether any important decisions, user preferences, "
        f"or verified pitfalls from this session have not yet been persisted, and append them "
        f"to `.agents/memory.md` following its top Format Contract."
    )


def _high_water_threshold() -> int:
    raw = os.environ.get("AGY_MEMORY_HIGH_WATER_TOKENS", "").strip()
    if not raw:
        return DEFAULT_HIGH_WATER_TOKENS
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_HIGH_WATER_TOKENS


def _consolidate_remind_turns() -> int:
    raw = os.environ.get("AGY_MEMORY_CONSOLIDATE_REMIND_TURNS", "").strip()
    if not raw:
        return DEFAULT_CONSOLIDATE_REMIND_TURNS
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_CONSOLIDATE_REMIND_TURNS


def _is_turn_start(hook_input: dict[str, Any]) -> bool:
    """Return True on the start of a new user turn (handles omitted protojson zero)."""
    try:
        return int(hook_input.get("invocationNum", 0) or 0) == 0
    except (TypeError, ValueError):
        return False


def handle_pre_tool_use(hook_input: dict[str, Any]) -> None:
    tool_call = hook_input.get("toolCall")
    tool_name = ""
    if isinstance(tool_call, dict):
        tool_name = str(tool_call.get("name", "")).strip()
    if not tool_name:
        tool_name = str(hook_input.get("tool_name", "")).strip()
    if tool_name in _SUBAGENT_DISPATCH_TOOLS:
        project_root = _resolve_project_root(hook_input)
        parent_id = str(hook_input.get("conversationId", "")).strip()
        if parent_id:
            dispatch_path, _ = _subagent_marker_paths(project_root)
            _write_json_atomic(
                dispatch_path,
                {
                    "parent_session_id": parent_id,
                    "dispatched_at": time.time(),
                    "ttl_seconds": SUBAGENT_DISPATCH_TTL_SECONDS,
                },
            )
    _emit({"decision": "allow"})


def handle_session_start(hook_input: dict[str, Any]) -> None:
    project_root = _resolve_project_root(hook_input)
    if _is_subagent_session(project_root, hook_input):
        _emit({})
        return

    memory_path = project_root / ".agents" / "memory.md"
    mem = _read_memory_file(memory_path)
    if mem is None:
        _emit({})
        return

    text, line_count, byte_size, mtime = mem
    transcript_path = _resolve_transcript_path(hook_input)
    latest_cp, _ = _scan_transcript(transcript_path)

    state_path = _resolve_state_path(hook_input, project_root)
    state = _load_state(state_path)
    state["conversation_id"] = str(hook_input.get("conversationId", ""))
    state["session_injected"] = True
    state["last_checkpoint_step"] = max(int(state.get("last_checkpoint_step", 0) or 0), latest_cp)

    parts = [
        "[Project Memory Loaded (SessionStart) — Source: .agents/memory.md]\n"
        + text.strip()
    ]

    if _is_over_threshold(line_count, byte_size):
        analysis = _analyze_memory(text)
        parts.append(_format_consolidation_notice(line_count, byte_size, analysis))
        state["last_consolidate_warn_mtime"] = mtime
        state["over_threshold_turns_since_warn"] = 0
    else:
        state["last_consolidate_warn_mtime"] = 0.0
        state["over_threshold_turns_since_warn"] = 0

    _write_json_atomic(state_path, state)
    _emit_inject("\n\n".join(parts))


def handle_pre_invocation(hook_input: dict[str, Any]) -> None:
    project_root = _resolve_project_root(hook_input)
    if _is_subagent_session(project_root, hook_input):
        _emit({})
        return

    memory_path = project_root / ".agents" / "memory.md"
    mem = _read_memory_file(memory_path)
    if mem is None:
        _emit({})
        return

    text, line_count, byte_size, mtime = mem
    over_threshold = _is_over_threshold(line_count, byte_size)
    transcript_path = _resolve_transcript_path(hook_input)
    latest_cp, latest_tokens = _scan_transcript(transcript_path)

    state_path = _resolve_state_path(hook_input, project_root)
    state = _load_state(state_path)
    last_cp = int(state.get("last_checkpoint_step", 0) or 0)
    last_warn_mtime = float(state.get("last_consolidate_warn_mtime", 0.0) or 0.0)
    raw_hw = state.get("last_high_water_checkpoint")
    last_hw_cp = int(raw_hw) if raw_hw is not None else -1

    parts: list[str] = []
    dirty = False
    warned_consolidate = False

    # 1. Idempotent post-compaction re-injection anchored to CHECKPOINT.step_index
    if latest_cp > last_cp:
        parts.append(
            f"[Project Memory Restored After Compaction (CHECKPOINT step #{latest_cp}) — Source: .agents/memory.md]\n"
            + text.strip()
        )
        state["last_checkpoint_step"] = latest_cp
        dirty = True
        if over_threshold:
            analysis = _analyze_memory(text)
            parts.append(_format_consolidation_notice(line_count, byte_size, analysis))
            state["last_consolidate_warn_mtime"] = mtime
            state["over_threshold_turns_since_warn"] = 0
            warned_consolidate = True

    # 2. Debounced scale threshold warning (> 237 lines or > 23.7 KB) + periodic turn re-reminder
    if over_threshold:
        if not warned_consolidate:
            if abs(mtime - last_warn_mtime) > 1e-6:
                analysis = _analyze_memory(text)
                parts.append(_format_consolidation_notice(line_count, byte_size, analysis))
                state["last_consolidate_warn_mtime"] = mtime
                state["over_threshold_turns_since_warn"] = 0
                dirty = True
            else:
                remind_turns = _consolidate_remind_turns()
                if remind_turns > 0 and _is_turn_start(hook_input):
                    turns = int(state.get("over_threshold_turns_since_warn", 0) or 0) + 1
                    if turns >= remind_turns:
                        parts.append(_format_consolidation_re_reminder(line_count, byte_size))
                        state["over_threshold_turns_since_warn"] = 0
                    else:
                        state["over_threshold_turns_since_warn"] = turns
                    dirty = True
    elif last_warn_mtime != 0.0 or int(state.get("over_threshold_turns_since_warn", 0) or 0) != 0:
        state["last_consolidate_warn_mtime"] = 0.0
        state["over_threshold_turns_since_warn"] = 0
        dirty = True

    # 3. Optional high-token pre-compaction flush reminder (once per compaction epoch)
    hw = _high_water_threshold()
    if hw > 0 and latest_tokens >= hw and last_hw_cp != latest_cp:
        parts.append(_format_high_water_notice(latest_tokens, hw))
        state["last_high_water_checkpoint"] = latest_cp
        dirty = True

    if dirty:
        state["conversation_id"] = str(hook_input.get("conversationId", ""))
        _write_json_atomic(state_path, state)

    if parts:
        _emit_inject("\n\n".join(parts))
    else:
        _emit({})


def run_check(
    *,
    file_arg: str | None,
    project_root_arg: str | None,
    before_bytes: int | None,
    as_json: bool,
) -> int:
    """Run deterministic offline/CLI checks (structure, C2, C4, C5, C6) without reading stdin."""
    if file_arg:
        memory_path = Path(file_arg)
    else:
        base_root = Path(project_root_arg) if project_root_arg else _script_project_root()
        memory_path = _normalize_project_root(base_root) / ".agents" / "memory.md"

    if project_root_arg:
        project_root = _normalize_project_root(Path(project_root_arg))
    elif file_arg and memory_path.resolve().parent.name == ".agents":
        project_root = memory_path.resolve().parent.parent
    else:
        project_root = _script_project_root()

    try:
        if not memory_path.is_file():
            err = {"ok": False, "error": f"memory file not found: {memory_path}"}
            if as_json:
                _emit(err)
            else:
                sys.stdout.write(f"[FAIL] memory file not found: {memory_path}\n")
            return 1
        raw = memory_path.read_bytes()
    except OSError as exc:
        err = {"ok": False, "error": f"cannot read memory file {memory_path}: {exc}"}
        if as_json:
            _emit(err)
        else:
            sys.stdout.write(f"[FAIL] cannot read memory file {memory_path}: {exc}\n")
        return 1

    text = raw.decode("utf-8", errors="replace")
    analysis = _analyze_memory(text)
    sec = analysis["sections"]
    total_lines = analysis["total_lines"]
    total_bytes = analysis["total_bytes"]

    # Structure check
    structure_ok = len(analysis["missing_headings"]) == 0

    # C2: single-line causal format
    c2_ok = len(analysis["c2_errors"]) == 0

    # C4: archive reachability (strictly relative inside .agents/memory/archive/, exists & non-empty)
    archive_root = (project_root / ".agents" / "memory" / "archive").resolve()
    c4_errors: list[dict[str, Any]] = []
    for ref in analysis["archive_refs"]:
        rel_path = ref["path"]
        candidate = Path(rel_path)
        if candidate.is_absolute():
            c4_errors.append(
                {
                    "line": ref["line"],
                    "path": rel_path,
                    "reason": "absolute path not allowed (must be relative under .agents/memory/archive/)",
                }
            )
            continue
        try:
            target = (project_root / candidate).resolve()
            if not target.is_relative_to(archive_root):
                c4_errors.append(
                    {
                        "line": ref["line"],
                        "path": rel_path,
                        "reason": "path escapes .agents/memory/archive/",
                    }
                )
            elif not target.is_file():
                c4_errors.append({"line": ref["line"], "path": rel_path, "reason": "file not found"})
            elif target.stat().st_size == 0:
                c4_errors.append({"line": ref["line"], "path": rel_path, "reason": "file is empty"})
        except (OSError, ValueError):
            c4_errors.append({"line": ref["line"], "path": rel_path, "reason": "invalid or unreadable path"})
    c4_ok = len(c4_errors) == 0

    # C5: hard budget
    c5_ok = (total_lines <= MAX_LINES) and (total_bytes <= MAX_BYTES)

    # C6: anti-shallow headroom + strict FLOOR_SATURATED guard
    valid_before = before_bytes if (before_bytes is not None and before_bytes > 0) else None
    headroom_bytes = MAX_BYTES - total_bytes
    freed_bytes = (valid_before - total_bytes) if valid_before is not None else None
    freed_ratio = (
        (freed_bytes / valid_before)
        if (valid_before is not None and freed_bytes is not None)
        else None
    )
    c6_static_pass = total_bytes <= C6_PASS_BYTES
    c6_delta_pass = (
        freed_ratio is not None
        and freed_ratio >= C6_FREED_MIN_RATIO
        and headroom_bytes >= C6_MIN_HEADROOM_BYTES
    )
    p0_plus_contract = sec["contract"]["bytes"] + sec["p0"]["bytes"]
    if c5_ok and (c6_static_pass or c6_delta_pass):
        c6_status = "PASS"
    elif (
        c5_ok
        and sec["active"]["count"] == 0
        and sec["other"]["bytes"] == 0
        and sec["archive"]["count"] <= ARCHIVE_MAX_COUNT
        and sec["archive"]["bytes"] <= ARCHIVE_MAX_BYTES
        and analysis["lessons_hotspots_count"] == 0
        and p0_plus_contract > C6_PASS_BYTES
    ):
        c6_status = "FLOOR_SATURATED"
    else:
        c6_status = "FAIL"

    overall_ok = structure_ok and c2_ok and c4_ok and c5_ok and c6_status in ("PASS", "FLOOR_SATURATED")

    result: dict[str, Any] = {
        "ok": overall_ok,
        "file": str(memory_path),
        "total_lines": total_lines,
        "total_bytes": total_bytes,
        "headroom_bytes": headroom_bytes,
        "max_lines": MAX_LINES,
        "max_bytes": MAX_BYTES,
        "before_bytes": valid_before,
        "freed_bytes": freed_bytes,
        "freed_ratio": round(freed_ratio, 4) if freed_ratio is not None else None,
        "sections": sec,
        "base_floor_bytes": analysis["base_floor_bytes"],
        "p0_plus_contract_bytes": p0_plus_contract,
        "floor_health": analysis["floor_health"],
        "soft_bytes": analysis["soft_bytes"],
        "hotspots": analysis["hotspots"],
        "checks": {
            "structure": {"ok": structure_ok, "missing_headings": analysis["missing_headings"]},
            "c2": {"ok": c2_ok, "errors": analysis["c2_errors"]},
            "c4": {"ok": c4_ok, "errors": c4_errors},
            "c5": {"ok": c5_ok, "lines": total_lines, "bytes": total_bytes},
            "c6": {
                "status": c6_status,
                "ok": c6_status in ("PASS", "FLOOR_SATURATED"),
                "target_bytes": C6_TARGET_BYTES,
                "pass_bytes": C6_PASS_BYTES,
                "headroom_bytes": headroom_bytes,
                "p0_plus_contract_bytes": p0_plus_contract,
            },
        },
    }

    if as_json:
        _emit(result)
    else:
        status_tag = "PASS" if overall_ok else "FAIL"
        lines_out = [
            f"[Memory Check: {status_tag}] {total_lines}/{MAX_LINES} lines | {total_bytes}/{MAX_BYTES} bytes ({total_bytes / 1000:.2f} KB, headroom {headroom_bytes / 1000:.2f} KB)",
            _format_diagnostic_lines(analysis),
            f"Checks: Structure={'PASS' if structure_ok else 'FAIL'} | C2={'PASS' if c2_ok else 'FAIL'} | C4={'PASS' if c4_ok else 'FAIL'} | C5={'PASS' if c5_ok else 'FAIL'} | C6={c6_status}",
        ]
        if c6_status == "FLOOR_SATURATED":
            lines_out.append(
                f"Advisory: C6 FLOOR_SATURATED (P0+Contract = {p0_plus_contract / 1000:.2f} KB > {C6_PASS_BYTES / 1000:.1f} KB); do NOT drop P0 — ask the user which P0 constraints can be moved to repo docs."
            )
        if not structure_ok:
            lines_out.append(f"  Missing headings: {', '.join(analysis['missing_headings'])}")
        for err in analysis["c2_errors"]:
            lines_out.append(f"  C2 L{err['line']} ({err['section']}): {err['reason']}")
        for err in c4_errors:
            lines_out.append(f"  C4 L{err['line']} ({err['path']}): {err['reason']}")
        if not c5_ok:
            lines_out.append(
                f"  C5: exceeds hard budget ({total_lines}/{MAX_LINES} lines, {total_bytes}/{MAX_BYTES} bytes)"
            )
        if c6_status == "FAIL":
            lines_out.append(
                f"  C6: {total_bytes / 1000:.2f} KB exceeds {C6_PASS_BYTES / 1000:.1f} KB post-consolidation limit (and does not satisfy >=25% freed + >=7.5 KB headroom or FLOOR_SATURATED); archive Active, roll up Archive Index, or run Step 2.5 lossless compaction"
            )
        sys.stdout.write("\n".join(lines_out) + "\n")
        sys.stdout.flush()

    return 0 if overall_ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Standalone AGY Project Memory Hook & Checker")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--event",
        choices=("session_start", "pre_invocation", "pre_tool_use"),
        help="AGY hook lifecycle event (reads JSON payload from stdin).",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="Run deterministic memory checks (structure, C2, C4, C5, C6) without reading stdin.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output (with --check).")
    parser.add_argument("--file", default=None, help="Path to memory.md to inspect (with --check).")
    parser.add_argument(
        "--project-root",
        default=None,
        help="Project root for resolving relative archive paths (with --check).",
    )
    parser.add_argument(
        "--before-bytes",
        type=int,
        default=None,
        help="Pre-consolidation byte count for C6 freed-ratio check (with --check).",
    )
    args = parser.parse_args()

    if args.check:
        rc = run_check(
            file_arg=args.file,
            project_root_arg=args.project_root,
            before_bytes=args.before_bytes,
            as_json=args.json,
        )
        sys.exit(rc)

    hook_input = _read_stdin_json()
    try:
        if args.event == "session_start":
            handle_session_start(hook_input)
        elif args.event == "pre_invocation":
            handle_pre_invocation(hook_input)
        elif args.event == "pre_tool_use":
            handle_pre_tool_use(hook_input)
    except Exception:
        # Fail-open: never break AGY lifecycle on hook error
        if args.event == "pre_tool_use":
            _emit({"decision": "allow"})
        else:
            _emit({})


if __name__ == "__main__":
    main()
