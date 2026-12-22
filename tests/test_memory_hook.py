"""Zero-dependency Python 3 stdlib unittest suite for .agents/hooks/memory_hook.py."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = REPO_ROOT / ".agents"
HOOK_SCRIPT = AGENTS_DIR / "hooks" / "memory_hook.py"


def _run_event(event: str, payload: dict | str, env_extra: dict[str, str] | None = None) -> dict:
    env = dict(os.environ)
    for key in (
        "AGY_MEMORY_HIGH_WATER_TOKENS",
        "AGY_MEMORY_CONSOLIDATE_REMIND_TURNS",
        "AGY_MEMORY_ENTRY_SOFT_BYTES",
    ):
        env.pop(key, None)
    if env_extra:
        env.update(env_extra)
    stdin_text = payload if isinstance(payload, str) else json.dumps(payload)
    proc = subprocess.run(
        [sys.executable, "./hooks/memory_hook.py", "--event", event],
        cwd=str(AGENTS_DIR),
        input=stdin_text,
        text=True,
        capture_output=True,
        check=True,
        env=env,
    )
    assert proc.stderr == "", f"unexpected stderr: {proc.stderr}"
    return json.loads(proc.stdout)


def _run_check(
    args: list[str], env_extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop("AGY_MEMORY_ENTRY_SOFT_BYTES", None)
    if env_extra:
        env.update(env_extra)
    # Close stdin (devnull) to prove --check never blocks reading stdin.
    return subprocess.run(
        [sys.executable, str(HOOK_SCRIPT), "--check", *args],
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
        env=env,
        timeout=10,
    )


def _cleanup_subagent_markers(project_root: Path) -> None:
    h = hashlib.sha256(str(project_root.resolve()).encode("utf-8")).hexdigest()[:12]
    getuid = getattr(os, "getuid", None)
    u = str(getuid()) if callable(getuid) else "0"
    base = Path(tempfile.gettempdir())
    for suffix in ("dispatch.json", "sessions.json"):
        (base / f"agy_memory_subagent_{u}_{h}_{suffix}").unlink(missing_ok=True)


def _make_memory(
    *,
    p0_lines: list[str] | None = None,
    active_lines: list[str] | None = None,
    lesson_lines: list[str] | None = None,
    archive_lines: list[str] | None = None,
    extra_sections: list[str] | None = None,
    chinese: bool = False,
) -> str:
    if chinese:
        h_contract = "## 格式规范（写入与整合前必读）"
        h_p0 = "## 长期约束与用户偏好"
        h_active = "## 活跃项目记忆"
        h_lessons = "## 提炼的经验教训"
        h_archive = "## 分层归档索引"
    else:
        h_contract = "## Format Contract (Read Before Writing or Consolidating)"
        h_p0 = "## Long-Term Constraints & Preferences"
        h_active = "## Active Project Memory"
        h_lessons = "## Distilled Lessons Learned"
        h_archive = "## Hierarchical Archive Index"

    parts = [
        "# Project Memory",
        "",
        h_contract,
        "1. Keep one line per entry.",
        "```markdown",
        "- `[YYYY-MM-DD HH:MM]` `[P0|active|User|#tag]` **Template inside fence should be ignored**",
        "```",
        "",
        "---",
        "",
        h_p0,
        "",
        "<!-- Commented example with fence inside comment should NOT wedge parser:",
        "```markdown",
        "- `[2026-01-01 00:00]` malformed commented line",
        "```",
        "-->",
        *(p0_lines or []),
        "",
        "---",
        "",
        h_active,
        "",
        *(active_lines or []),
        "",
        "---",
        "",
        h_lessons,
        "",
        *(lesson_lines or []),
        "",
        "---",
        "",
        h_archive,
        "",
        *(archive_lines or ["> No archive files yet."]),
        *(extra_sections or []),
        "",
    ]
    return "\n".join(parts)


class MemoryHookEventTests(unittest.TestCase):
    def test_lifecycle_checkpoint_subagent_and_turn_rereminder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ws = td_path / "ws"
            (ws / ".agents").mkdir(parents=True)
            mem_file = ws / ".agents" / "memory.md"
            mem_file.write_text(
                _make_memory(
                    p0_lines=[
                        "- `[2026-12-10 10:00]` `[P0|active|User|#constraint]` **Keep stdlib only** `∵` portability `∴` zero pip `@.agents/`"
                    ]
                ),
                encoding="utf-8",
            )
            art = td_path / "art"
            art.mkdir()
            tp = td_path / "transcript_full.jsonl"
            tp.write_text(
                json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "hi"}) + "\n"
                + json.dumps(
                    {
                        "step_index": 2,
                        "type": "PLANNER_RESPONSE",
                        "content": 'mentions "CHECKPOINT"',
                        "input_tokens": 1000,
                        "cache_read_tokens": 5000,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            base = {
                "conversationId": "conv-main-1",
                "workspacePaths": [str(ws)],
                "cwd": str(ws),
                "artifactDirectoryPath": str(art),
                "transcriptPath": str(tp),
            }

            try:
                # SessionStart injects memory once via strict protojson injectSteps
                r = _run_event("session_start", base)
                self.assertEqual(list(r.keys()), ["injectSteps"])
                self.assertIn("Keep stdlib only", r["injectSteps"][0]["systemMessage"]["systemMessage"])

                # Normal PreInvocation is silent
                self.assertEqual(_run_event("pre_invocation", base), {})

                # Two-layer subagent suppression
                r_pt = _run_event("pre_tool_use", {**base, "toolCall": {"name": "invoke_subagent"}})
                self.assertEqual(r_pt, {"decision": "allow"})
                sub = {**base, "conversationId": "conv-sub-1", "artifactDirectoryPath": str(td_path / "sub_art")}
                self.assertEqual(_run_event("session_start", sub), {})
                self.assertEqual(_run_event("pre_invocation", sub), {})

                # Post-CHECKPOINT restoration is idempotent
                with tp.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"step_index": 50, "type": "CHECKPOINT", "source": "SYSTEM"}) + "\n")
                r = _run_event("pre_invocation", base)
                self.assertIn("CHECKPOINT step #50", r["injectSteps"][0]["systemMessage"]["systemMessage"])
                self.assertEqual(_run_event("pre_invocation", base), {})

                # High-water token reminder fires even if a subsequent GENERIC line mentions PLANNER_RESPONSE/input_tokens
                with tp.open("a", encoding="utf-8") as fh:
                    fh.write(
                        json.dumps(
                            {
                                "step_index": 60,
                                "type": "PLANNER_RESPONSE",
                                "content": 'discusses "CHECKPOINT"',
                                "input_tokens": 5000,
                                "cache_read_tokens": 360000,
                            }
                        )
                        + "\n"
                        + json.dumps(
                            {
                                "step_index": 61,
                                "type": "GENERIC",
                                "content": 'quoted "PLANNER_RESPONSE" and "input_tokens": 10',
                            }
                        )
                        + "\n"
                    )
                r = _run_event("pre_invocation", base)
                self.assertIn("Memory Pre-Compaction Reminder", r["injectSteps"][0]["systemMessage"]["systemMessage"])
                self.assertEqual(_run_event("pre_invocation", base), {})

                # Over threshold -> diagnostic breakdown + hotspot attached to initial notice
                fat_entry = (
                    "- `[2026-12-10 12:00]` `[P1|active|Agent|#test]` **"
                    + ("verbose " * 65)
                    + "** `∵` long cause `∴` trim it `@src/`"
                )
                over_text = _make_memory(
                    active_lines=[fat_entry]
                    + [
                        f"- `[2026-12-10 12:{i % 60:02d}]` `[P1|active|Agent|#test]` **Item {i}** `∵` cause {i} `∴` action {i} `@src/`"
                        for i in range(240)
                    ]
                )
                mem_file.write_text(over_text, encoding="utf-8")
                bumped_mtime = mem_file.stat().st_mtime + 10.0
                os.utime(mem_file, (bumped_mtime, bumped_mtime))

                r = _run_event("pre_invocation", {**base, "invocationNum": 2})
                msg = r["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertIn("[Memory Consolidation Needed]", msg)
                self.assertIn("Breakdown:", msg)
                self.assertIn("Hotspots:", msg)
                self.assertIn("--check --before-bytes", msg)

                # Mid-turn calls stay silent
                self.assertEqual(_run_event("pre_invocation", {**base, "invocationNum": 3}), {})

                # 3 new user turns (mixing explicit 0 and omitted protojson zero) trigger compact re-reminder
                self.assertEqual(_run_event("pre_invocation", {**base, "invocationNum": 0}), {})
                self.assertEqual(_run_event("pre_invocation", base), {})
                r = _run_event("pre_invocation", base)
                rem = r["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertIn("[Memory Consolidation Reminder]", rem)
                self.assertNotIn("Breakdown:", rem)

                # AGY_MEMORY_CONSOLIDATE_REMIND_TURNS=0 disables periodic re-reminders
                self.assertEqual(_run_event("pre_invocation", base), {})
                self.assertEqual(_run_event("pre_invocation", base), {})
                self.assertEqual(
                    _run_event("pre_invocation", base, {"AGY_MEMORY_CONSOLIDATE_REMIND_TURNS": "0"}),
                    {},
                )

                # Dropping below threshold clears warn state -> restoring same mtime immediately re-triggers
                mem_file.write_text(_make_memory(), encoding="utf-8")
                self.assertEqual(_run_event("pre_invocation", base), {})
                mem_file.write_text(over_text, encoding="utf-8")
                os.utime(mem_file, (bumped_mtime, bumped_mtime))
                r = _run_event("pre_invocation", {**base, "invocationNum": 1})
                self.assertIn("[Memory Consolidation Needed]", r["injectSteps"][0]["systemMessage"]["systemMessage"])

                # SessionStart on over-threshold file (fresh non-subagent session) includes diagnostics
                _cleanup_subagent_markers(ws)
                r_ss = _run_event("session_start", {**base, "conversationId": "conv-main-2", "artifactDirectoryPath": str(td_path / "art2")})
                ss_msg = r_ss["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertIn("[Memory Consolidation Needed]", ss_msg)
                self.assertIn("Breakdown:", ss_msg)
            finally:
                _cleanup_subagent_markers(ws)

    def test_event_fail_open_on_malformed_stdin(self) -> None:
        r = _run_event("pre_invocation", "{not-valid-json")
        self.assertIsInstance(r, dict)
        r_pt = _run_event("pre_tool_use", "{not-valid-json")
        self.assertEqual(r_pt, {"decision": "allow"})


class MemoryHookCheckCLITests(unittest.TestCase):
    def test_cli_mutual_exclusion(self) -> None:
        p_both = subprocess.run(
            [sys.executable, str(HOOK_SCRIPT), "--check", "--event", "session_start"],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertNotEqual(p_both.returncode, 0)
        p_none = subprocess.run(
            [sys.executable, str(HOOK_SCRIPT)],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertNotEqual(p_none.returncode, 0)

    def test_bundled_en_template_passes_check_json_and_text(self) -> None:
        proc = _run_check(["--file", str(AGENTS_DIR / "memory.md"), "--json"])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["checks"]["structure"]["ok"])
        self.assertTrue(data["checks"]["c2"]["ok"])
        self.assertTrue(data["checks"]["c4"]["ok"])
        self.assertTrue(data["checks"]["c5"]["ok"])
        self.assertEqual(data["checks"]["c6"]["status"], "PASS")
        self.assertEqual(data["floor_health"], "Healthy")
        self.assertLessEqual(data["sections"]["contract"]["bytes"], 1500)

        # Human-readable mode
        proc_txt = _run_check(["--file", str(AGENTS_DIR / "memory.md")])
        self.assertEqual(proc_txt.returncode, 0)
        self.assertIn("[Memory Check: PASS]", proc_txt.stdout)
        self.assertIn("Breakdown:", proc_txt.stdout)

    def test_missing_file_returns_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing-memory.md"
            proc = _run_check(["--file", str(missing), "--json"])
            self.assertEqual(proc.returncode, 1)
            self.assertFalse(json.loads(proc.stdout)["ok"])
            proc_txt = _run_check(["--file", str(missing)])
            self.assertEqual(proc_txt.returncode, 1)
            self.assertIn("[FAIL]", proc_txt.stdout)

    def test_fence_inside_html_comment_does_not_wedge_parser(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mem_path = Path(td) / "memory.md"
            # _make_memory includes a ``` fence INSIDE <!-- ... --> before p0_lines
            mem_path.write_text(
                _make_memory(
                    p0_lines=[
                        "- `[2026-12-10 10:00]` `[P0|active|User|#c]` **Valid after comment** `∵` ok `∴` ok",
                        "- `[2026-12-10 10:01]` `[P0|active|User|#c]` **Empty cause** `∵`   `∴` should fail",
                        "* `[2026-12-10 10:02]` `[P0|active|User|#c]` **Wrong bullet** `∵` star `∴` should fail",
                    ]
                ),
                encoding="utf-8",
            )
            proc = _run_check(["--file", str(mem_path), "--json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertEqual(data["sections"]["p0"]["count"], 3)
            self.assertFalse(data["checks"]["c2"]["ok"])
            self.assertEqual(len(data["checks"]["c2"]["errors"]), 2)

    def test_c4_blocks_absolute_traversal_and_symlink_escapes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "proj"
            arch_dir = proj / ".agents" / "memory" / "archive"
            arch_dir.mkdir(parents=True)
            outside = Path(td) / "outside.md"
            outside.write_text("# secret outside\n", encoding="utf-8")
            (proj / "README.md").write_text("# readme\n", encoding="utf-8")
            (arch_dir / "2026-12-ok.md").write_text("# ok\n", encoding="utf-8")
            (arch_dir / "2026-12-empty.md").write_text("", encoding="utf-8")
            symlink_escape = arch_dir / "2026-12-link.md"
            try:
                symlink_escape.symlink_to(outside)
                has_symlink = True
            except OSError:
                has_symlink = False

            refs = [
                "- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **OK** `∵` done `→` `.agents/memory/archive/2026-12-ok.md`",
                "- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **Empty** `∵` done `→` `.agents/memory/archive/2026-12-empty.md`",
                "- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **Missing** `∵` done `→` `.agents/memory/archive/2026-12-missing.md`",
                f"- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **Abs** `∵` bad `→` `{outside}`",
                "- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **Traversal** `∵` bad `→` `.agents/memory/archive/../../../README.md`",
            ]
            if has_symlink:
                refs.append(
                    "- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **Symlink** `∵` bad `→` `.agents/memory/archive/2026-12-link.md`"
                )

            mem_path = proj / ".agents" / "memory.md"
            mem_path.write_text(_make_memory(archive_lines=refs), encoding="utf-8")
            proc = _run_check(["--file", str(mem_path), "--project-root", str(proj), "--json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertFalse(data["checks"]["c4"]["ok"])
            expected_err_count = 5 if has_symlink else 4
            self.assertEqual(len(data["checks"]["c4"]["errors"]), expected_err_count)

    def test_bilingual_cjk_structure_missing_and_c5_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            mem_path = proj / ".agents" / "memory.md"
            mem_path.parent.mkdir(parents=True)
            # Missing standard headings + >237 lines -> structure FAIL and C5 FAIL
            body = "\n".join(
                [
                    "# Project Memory",
                    "## 格式规范",
                    "## 长期约束与用户偏好",
                    *[
                        f"- `[2026-12-10 10:{i % 60:02d}]` `[P0|active|用户|#约束]` **中文条目 {i}** `∵` 原因 {i} `∴` 行动 {i}"
                        for i in range(240)
                    ],
                ]
            )
            mem_path.write_text(body, encoding="utf-8")
            proc = _run_check(["--file", str(mem_path), "--json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertFalse(data["checks"]["structure"]["ok"])
            self.assertEqual(set(data["checks"]["structure"]["missing_headings"]), {"active", "lessons", "archive"})
            self.assertFalse(data["checks"]["c5"]["ok"])
            self.assertEqual(data["checks"]["c6"]["status"], "FAIL")
            self.assertEqual(sum(v["bytes"] for v in data["sections"].values()), data["total_bytes"])

            # Human-readable mode reports C5 and C6 reasons
            proc_txt = _run_check(["--file", str(mem_path)])
            self.assertEqual(proc_txt.returncode, 1)
            self.assertIn("C5:", proc_txt.stdout)
            self.assertIn("C6:", proc_txt.stdout)

    def test_c6_pass_fail_delta_and_strict_floor_saturated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            arch_dir = proj / ".agents" / "memory" / "archive"
            arch_dir.mkdir(parents=True)
            for idx in range(9):
                (arch_dir / f"2026-12-a{idx}.md").write_text(f"# a{idx}\n", encoding="utf-8")
            mem_path = proj / ".agents" / "memory.md"

            def make_entry(sec_status: str, weight: str, idx: int, pad: int) -> str:
                return (
                    f"- `[2026-12-10 10:{idx % 60:02d}]` `[{weight}|{sec_status}|User|#t]` "
                    f"**Entry {idx} {'x' * pad}** `∵` reason {idx} `∴` keep {idx} `@src/`"
                )

            # Case 1: Shallow consolidation -> FAIL
            mem_path.write_text(
                _make_memory(
                    p0_lines=[make_entry("active", "P0", i, 260) for i in range(25)],
                    active_lines=[make_entry("active", "P1", i, 260) for i in range(25)],
                ),
                encoding="utf-8",
            )
            proc = _run_check(["--file", str(mem_path), "--before-bytes", "20000", "--json"])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(proc.stdout)["checks"]["c6"]["status"], "FAIL")

            # Case 2: Delta pass (~15.86 KB, freed >= 25% from 24000, headroom >= 7500) -> PASS
            mem_path.write_text(
                _make_memory(p0_lines=[make_entry("active", "P0", i, 260) for i in range(43)]),
                encoding="utf-8",
            )
            b = mem_path.stat().st_size
            self.assertGreater(b, 15500)
            self.assertLessEqual(b, 16200)
            proc = _run_check(["--file", str(mem_path), "--before-bytes", "24000", "--json"])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(json.loads(proc.stdout)["checks"]["c6"]["status"], "PASS")

            # Case 3: P0+Contract < 15.5KB, Active=0, bloated Lessons -> MUST FAIL C6
            mem_path.write_text(
                _make_memory(
                    p0_lines=[make_entry("active", "P0", i, 260) for i in range(25)],
                    lesson_lines=[make_entry("lesson", "P1", i, 260) for i in range(28)],
                ),
                encoding="utf-8",
            )
            proc = _run_check(["--file", str(mem_path), "--json"])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(proc.stdout)["checks"]["c6"]["status"], "FAIL")

            # Case 4: True FLOOR_SATURATED -> exit 0 (JSON & human-readable)
            mem_path.write_text(
                _make_memory(
                    p0_lines=[make_entry("active", "P0", i, 260) for i in range(46)],
                    lesson_lines=[make_entry("lesson", "P1", 1, 80)],
                    archive_lines=[
                        "- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **Phase 1** `∵` done `→` `.agents/memory/archive/2026-12-a0.md`"
                    ],
                ),
                encoding="utf-8",
            )
            proc = _run_check(["--file", str(mem_path), "--project-root", str(proj), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            data = json.loads(proc.stdout)
            self.assertEqual(data["checks"]["c6"]["status"], "FLOOR_SATURATED")
            self.assertEqual(data["floor_health"], "High Floor")
            proc_txt = _run_check(["--file", str(mem_path), "--project-root", str(proj)])
            self.assertEqual(proc_txt.returncode, 0)
            self.assertIn("FLOOR_SATURATED", proc_txt.stdout)

            # Case 5: P0+Contract > 15.5KB BUT Lessons has >500B hotspot -> MUST FAIL C6
            mem_path.write_text(
                _make_memory(
                    p0_lines=[make_entry("active", "P0", i, 260) for i in range(46)],
                    lesson_lines=[make_entry("lesson", "P1", 1, 500)],
                ),
                encoding="utf-8",
            )
            proc = _run_check(["--file", str(mem_path), "--json"])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(proc.stdout)["checks"]["c6"]["status"], "FAIL")

            # Case 6: P0+Contract > 15.5KB BUT Archive > 8 pointers -> MUST FAIL C6
            mem_path.write_text(
                _make_memory(
                    p0_lines=[make_entry("active", "P0", i, 260) for i in range(46)],
                    archive_lines=[
                        f"- `[2026-12-10]` `[P2|archived-ref|Joint|#archive]` **P{i}** `∵` done `→` `.agents/memory/archive/2026-12-a{i}.md`"
                        for i in range(9)
                    ],
                ),
                encoding="utf-8",
            )
            proc = _run_check(["--file", str(mem_path), "--project-root", str(proj), "--json"])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(proc.stdout)["checks"]["c6"]["status"], "FAIL")

            # Case 7: P0+Contract > 15.5KB BUT custom "## Scratchpad" (other > 0) -> MUST FAIL C6
            mem_path.write_text(
                _make_memory(
                    p0_lines=[make_entry("active", "P0", i, 260) for i in range(46)],
                    extra_sections=["", "## Scratchpad", "unarchived notes"],
                ),
                encoding="utf-8",
            )
            proc = _run_check(["--file", str(mem_path), "--json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertEqual(data["checks"]["c6"]["status"], "FAIL")
            self.assertGreater(data["sections"]["other"]["bytes"], 0)
            proc_txt = _run_check(["--file", str(mem_path)])
            self.assertIn("Other ", proc_txt.stdout)


if __name__ == "__main__":
    unittest.main()
