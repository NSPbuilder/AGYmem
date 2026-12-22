# AGY 独立项目记忆系统（Standalone Project Memory）

> [English](./README.md) | **简体中文**

一套**零外部依赖、复制即用**的 Google Antigravity (AGY) 项目级记忆与 Hook 方案——仅依赖 Python 3 标准库与 AGY 原生 `.agents/` 扩展机制，不绑定任何外部框架或数据库。

**解决什么痛点：** AGY 目前没有原生自动记忆；跨新会话或触发 `/compact` 后，用户的长期偏好、硬约束和辛苦踩出来的坑往往逐渐稀释，不得不反复重说。这套方案为任意仓库提供一份自带格式契约的因果记忆：启动自动注入、压缩后精准补回、超规模时自动交由独立 Subagent 归档提炼，不污染主会话上下文。

---

## 记忆长什么样

`.agents/memory.md` 中的每条记忆**严格占一整行**，用时间戳、轻重分级（`P0`/`P1`/`P2`）、状态、主体、加粗核心结论与显式因果标记（`` `∵` `` 因为 / `` `∴` `` 所以）表达完整上下文：

```markdown
- `[2026-01-15 10:00]` `[P0|active|用户|#偏好#约束]` **所有 Hook 脚本保持零外部依赖且禁止出现绝对路径** `∵` `.agents/` 会跨机器和仓库复用，硬编码路径或第三方依赖会破坏可移植性 `∴` 统一使用相对路径命令与 Python 3 标准库 `@.agents/`
```

格式规范直接内嵌在 `.agents/memory.md` 顶部——Agent 每次写入或整合前都先读规范再落盘，无需额外校验工具也能长期保持结构整洁。

---

## 60 秒快速安装

### 方式 A：新项目（尚无 `.agents/hooks.json`）

直接将 `.agents/` 目录复制到目标项目根目录：

```bash
cp -R .agents /path/to/your-project/
```

### 方式 B：项目已有 `.agents/hooks.json`

1. 将 `.agents/memory.md`、`.agents/rules/memory.md`、`.agents/hooks/memory_hook.py` 和 `.agents/skills/memory-consolidate/` 复制到目标项目的 `.agents/` 目录。
2. 把本仓库 `.agents/hooks.json` 里的顶层 `"memory"` 配置块合并进目标项目的 `.agents/hooks.json`。
3. **新开一个 AGY 会话**，让 AGY 加载新的 Hook、Rule 与 Skill。

> **零绝对路径设计：** AGY 执行 Hook 命令时会将工作目录固定在 `hooks.json` 所在目录（`.agents/`），因此 `python3 ./hooks/memory_hook.py ...` 复制到任何机器、任何路径都开箱即用。

---

## 工作机制

四个解耦模块构成完整记忆生命周期：

1. **会话启动注入（`SessionStart`）**
   `.agents/hooks/memory_hook.py` 按 AGY 严格 protojson 协议（`injectSteps`）在主会话启动时注入一次 `.agents/memory.md`。
2. **主动因果写入（`.agents/rules/memory.md`）**
   `always_on` 规则约束 Agent 在出现长期偏好/硬约束（`P0`）、关键架构决策与踩坑结论（`P1`）、阶段交接时主动落盘，同时禁止记录流水账和原始命令日志。
3. **压缩后幂等补注入与子会话隔离（`PreInvocation` + `PreToolUse`）**
   - 监听 AGY 追加式 transcript 中新增的 `type: "CHECKPOINT"` 记录，每次压缩后**精确补注入一次** `.agents/memory.md`（正常对话轮次完全静默，绝不重复刷屏）。
   - 当上下文（`input_tokens + cache_read_tokens`）达到高水位（默认 `350,000`）时，每个压缩周期提醒一次把尚未落盘的重要结论写入记忆。
   - 内置双层 Subagent 隔离（`PreToolUse` `matcher: "*"` + stdin 子会话字段），避免只读审查或整合 Subagent 被主会话记忆注入干扰。
4. **Subagent 委派深度整合 + `C1`–`C6` 确定性校验（`.agents/skills/memory-consolidate/SKILL.md`）**
   当 `.agents/memory.md` 超过 **237 行或 23.7 KB（`23,700` 字节）**（刚好卡在 AGY 单文件 24,000 字节上限之下）时，Hook 会发出附带分区字节占用、底座健康灯号（`Healthy` / `Watch` / `High Floor`）与 Top-3 超肥热点行号的 `[Memory Consolidation Needed]` 告警。主 Agent 派发专职 `memory-consolidator` subagent 在独立上下文完成深度整理（期间主会话不并发写）：
   - 瘦身健康目标收紧至 **`<= 14.5 KB`**（留出 `>= 38%` 呼吸空间），支持 Step 2.5 无损底座压实（在不删弱任何子条款前提下无损合并重叠 `P0`，并精炼 `## Distilled Lessons Learned`）；
   - 将已结束项目的具体记忆完整归档至 `.agents/memory/archive/<YYYY-MM>-<topic>.md`，并在索引区留下 `[P2|archived-ref|Joint|#archive]` 单行指针（超 `8` 条或 `2.4 KB` 时自动卷叠进季度总索引）；
   - 优先代谢清理过期/冗余的 `P2` 条目，并运行 `python3 .agents/hooks/memory_hook.py --check --before-bytes <N>` 确定性核验 `C1`–`C6`（若因 `P0 + Contract > 15.5 KB` 确实无法压至 `<= 15.5 KB`，绝不偷删 `P0`，而是诚实上报 `FLOOR_SATURATED`）。

---

## 与 AGY `/compact` 的协作边界（探针实测注释）

AGY 内置 `/compact` 对**当前进行中的任务现场**已经处理得比较扎实（会自动逐字保留 `# User Requests`，并在 `<summary>` 中汇总进度、文件路径与报错修复）。本方案**不试图替代 `/compact`**，而是专注补齐它不负责的那一块——**跨会话持久记忆与硬约束的零丢失恢复**。

> [!NOTE]
> **AGY `/compact` 实测探针记录（来自真实 `PreInvocation` + `transcript_full.jsonl` 采集）**
>
> 由于 AGY 目前没有 `PreCompact` / `PostCompact` Hook 事件且 transcript 内部格式未公开文档化，我们在设计本 Hook 前先挂载只读 `PreInvocation` 探针采集了一次真实 `/compact` 周期，现将一手结构整理分享给其他 AGY 开发者：
>
> 1. **Transcript 为纯追加写入**：`PreInvocation` 传入的 `transcriptPath` 指向 `transcript_full.jsonl`。执行 `/compact` 时文件**不会截断或重写**，`step_index` 持续单调递增。
> 2. **压缩有专属 `CHECKPOINT` 记录**：压缩发生时会追加一条独立 JSONL 记录：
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
>    因此只要锚定 `latest_checkpoint_step > last_checkpoint_step`，就能实现 100% 确定性、零启发式猜测、每次压缩仅触发一次的补注入。
> 3. **精确 Token 可见**：`PLANNER_RESPONSE` 行直接暴露 `input_tokens`、`cache_read_tokens`、`output_tokens` 字段（实测中上下文从压缩前约 494k tokens 骤降至压缩后首调约 16k），因此压缩前高水位提醒可直接基于精确 token 数，无需靠字节数估算。
> 4. **`/compact <指令>` 的关键时序特征**：
>    - `step N`：`USER_INPUT`（`/compact <指令>`）
>    - `step N+1`：`PreInvocation (invocationNum: 0)` **先于压缩执行**——此时 `CHECKPOINT` 尚未写入，且这一步注入的任何 `SYSTEM_MESSAGE` 都会被紧接着的 `step N+2` 一起压缩掉。
>    - `step N+2`：`CHECKPOINT` 写入（压缩发生）。
>    - `step N+3`：`PLANNER_RESPONSE`（压缩后首次模型响应；`step N+2` 与 `step N+3` 之间不会再触发新的 `PreInvocation`）。
>    - 下一次 `PreInvocation`（本轮调用工具后的 `invocationNum: 1`，或下一轮用户提问的 `invocationNum: 0`）：`transcript_full.jsonl` 中已稳定存在该 `CHECKPOINT`，此时补注入的内容绝不会被压缩吞掉。

**推荐用法：** 手动压缩时先**单独输入 `/compact`**，等压缩完成后再发下一条指令——这样下一轮 `PreInvocation(0)` 会在模型开口前检测到新 `CHECKPOINT` 并精准补回 `.agents/memory.md`。（若在 `/compact <问题>` 中顺带提问且模型未调工具直接纯文字作答，记忆会在下一轮自动补回。）

---

## 目录结构

```text
.agents/
├── hooks.json                          # 注册 SessionStart、PreInvocation、PreToolUse
├── memory.md                           # 自描述热记忆文档（单行因果格式）
├── hooks/
│   └── memory_hook.py                  # 独立 Python 3 标准库 Hook & --check 校验 CLI
├── rules/
│   └── memory.md                       # 常驻记忆维护规则
└── skills/
    └── memory-consolidate/
        └── SKILL.md                    # Subagent 委派深度整合 + C1-C6 轻量 Critic
tests/
└── test_memory_hook.py                 # 零依赖 Python 3 unittest 自动化测试套件
```

---

## 自定义配置与环境要求

- **压缩前高水位提醒**：通过环境变量 `AGY_MEMORY_HIGH_WATER_TOKENS` 调整（默认 `350000`，设为 `0` 可关闭）。
- **超限复提醒间隔**：通过环境变量 `AGY_MEMORY_CONSOLIDATE_REMIND_TURNS` 调整（`.agents/memory.md` 持续超标时默认每 `3` 个新用户回合温和复提醒一次；设为 `0` 退回纯 `mtime` 去抖）。
- **单条热点字节门槛**：通过环境变量 `AGY_MEMORY_ENTRY_SOFT_BYTES` 调整（默认 `500` 字节以兼顾中英混排 UTF-8；纯英文团队可收紧至 `360`）。
- **确定性自检 CLI 与测试套件**：随时运行 `python3 .agents/hooks/memory_hook.py --check [--json] [--before-bytes N]` 查看分区字节、热点行、底座灯号及 `C2`/`C4`/`C5`/`C6` 结果（注：`C6` 校验整理后健康余量 `<= 15.5 KB` 或降幅达标，活跃期内 `16–23.7 KB` 文件报 `C6=FAIL` 属预期行为，整理后即转绿）；运行 `python3 -m unittest discover -s tests` 跑完整测试套件。
- **整合阈值**：修改 `.agents/hooks/memory_hook.py` 中的 `MAX_LINES`（`237`）和 `MAX_BYTES`（`23700`），并同步更新 `.agents/memory.md`、`.agents/rules/memory.md` 与 `.agents/skills/memory-consolidate/SKILL.md` 中的对应数字。
- **多语言支持**：Hook 全程 UTF-8（`ensure_ascii=False`），`.agents/memory.md` 中的条目可自由使用中文、英文或中英混写。
- **运行环境**：启用 `.agents/` 扩展的 Google Antigravity (AGY)；`PATH` 中具备 Python 3.10+（`python3`，仅用标准库，无需 `pip`）。
