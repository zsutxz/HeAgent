---
ticket: 3
ref: 84.3
code: E84-S03
epic: epic-84-container-git-metadata
risk: medium
hitl: false
covers: ["R1", "R2"]
baseline_revision: d910329a
status: built
---

# E84-S03 · `build_run_argv` 接线 + MCP stdio 复用 + 顺序断言

## Tasks & Acceptance

映射 epic 的 **R1**（只读挂载面真正生效）与 **R2**（argv 顺序与形态不回退、stdio 复用同一清单），依据 spine
**AD-84-1**（单处决定点：调用方只**调用**、不复制清单）、**INV-1**（硬化旗标与全部 `-v` 索引 < IMAGE 索引、workspace
挂载在 git 只读挂载之前）、**INV-5**（集合 ⊆ 白名单、无整目录项）。84.2 已交付 `_git_metadata_mounts` 与
`_GIT_METADATA_WHITELIST`，本 entry 只**接线**，不改清单本体、不改 `hardening_flags`。

**任务**

1. `src/heagent/tools/sandbox/docker.py::build_run_argv`：在 workspace 挂载（`-v <ws> -w /workspace`）之后、IMAGE
   之前，逐片段追加 `_git_metadata_mounts(workspace)` 的结果（片段本身即 `["-v", spec]`，直接 `argv += fragment`）。
   `workspace=None` / 非 git 工作区 ⇒ 零追加、argv 逐字节与今日一致。
2. `src/heagent/tools/mcp/stdio_sandbox.py::build_run_argv`：把 `-v <workspace>` 段的 git 元数据部分改为**调用同一函数**
   （`_git_metadata_mounts(Path(spec.workspace))`，`spec.workspace` 为 `str | None`；`None` ⇒ 不调用），位置在
   `_mount_arg(...)` 之后、IMAGE 之前；**不得**复制清单、不得新增 spec 字段/参数。
3. `tests/test_sandbox_docker.py`：新增顺序判据——用 `tmp_path` 造真实 `.git`（`config` / `hooks/` / `info/`）作为
   `workspace` 调 `build_run_argv`，断言：① 该 image 的索引 > 所有硬化旗标索引（`--cap-drop=ALL` / `--security-opt` /
   `--user`）与所有 `-v` 索引；② workspace 挂载值（`<ws>:/workspace`）的索引 < 第一条 git 只读挂载的索引；③ 每条 git
   只读 spec ⊆ `_git_metadata_mounts(ws)` 的产出且以 `:ro` 结尾。
4. `tests/test_mcp_stdio_sandbox.py`：新增「同源」判据——同一个 `tmp_path` workspace 下，stdio 侧 `build_run_argv` 的
   git 只读片段集合 == `heagent.tools.sandbox.docker._git_metadata_mounts(Path(tmp))` 的产出（证明两侧同一函数、无第二份
   清单），且这些片段索引 < IMAGE 索引、workspace 挂载在其之前。

**接受判据**：`pytest tests/test_sandbox_docker.py tests/test_mcp_stdio_sandbox.py -q` 全绿；`argv.index(image)` 大于
所有 `-v` 与硬化旗标索引；`grep -rn "_git_metadata_mounts" src/heagent | wc -l` ≥ 2（定义 + 两处调用，实测应为 3 行）。

**不做**：不改白名单 / `_GIT_METADATA_WHITELIST`（84.2 已钉）；不改 `hardening_flags` 顺序；不改 stdio 的 env 透传、
`--label`、容器命名；不引入 `.git` 全量只读。

## Code Map

- `src/heagent/tools/sandbox/docker.py`：`build_run_argv`（:253）第 213–216 行一带的挂载段之后插入 git 片段；
- `src/heagent/tools/mcp/stdio_sandbox.py`：import 行（:44 的 `from heagent.tools.sandbox.docker import …`）追加
  `_git_metadata_mounts`；`build_run_argv`（:120）在 `argv += _mount_arg(spec.workspace)` 之后插入；
- `tests/test_sandbox_docker.py`：顺序判据放 84.2 那组（`test_git_metadata_mounts_*`）之后；
- `tests/test_mcp_stdio_sandbox.py`：同源判据放 `TestArgvShape` 内。

## Design Notes

- **片段直接 `+=`**：`_git_metadata_mounts` 返回 `list[list[str]]`，每个内层元素已是完整 `["-v", spec]`；接线处不再拼
  字面 `-v`（否则同一清单出现第二种拼法）。
- **stdio 侧取 Path**：`StdioSandboxSpec.workspace` 是 `str`（入口层按 `Settings` 构造），故调用处 `Path(spec.workspace)`；
  `Path` 在 stdio_sandbox 是顶层导入（:41），无 `TYPE_CHECKING` 陷阱。
- **`workspace=None` 零调用**：`_git_metadata_mounts` 本身对 `None` 返回 `[]`，但 stdio 侧传 `Path(None)` 会炸 ⇒ 调用前
  必须判空（docker 侧可直接传 `workspace`，它已是 `Path | None`）。
- **顺序不可交换**：`docker run` 的选项只在 IMAGE 之前解析；git 只读挂载排在 workspace 之后（INV-1），便于人读 argv。

## Verification

```bash
pytest tests/test_sandbox_docker.py tests/test_mcp_stdio_sandbox.py -q
pytest tests/test_architecture_contracts.py -q
python -c "import subprocess,sys;print(subprocess.run(['grep','-rn','_git_metadata_mounts','src/heagent'],capture_output=True,text=True).stdout)" | grep -c _git_metadata_mounts
ruff check src/heagent/tools/sandbox/docker.py src/heagent/tools/mcp/stdio_sandbox.py tests/test_sandbox_docker.py tests/test_mcp_stdio_sandbox.py
mypy src/heagent/tools/sandbox/docker.py src/heagent/tools/mcp/stdio_sandbox.py
```

## Implementation Notes

**实测结果（宿主 2026-12-10，基线 `d910329a` 之上）**

- `pytest tests/test_sandbox_docker.py tests/test_mcp_stdio_sandbox.py -q` ⇒ `80 passed in 11.35s`（2026-12-10 三审复核订正：基线 `tests/test_sandbox_docker.py` 58 例 + `tests/test_mcp_stdio_sandbox.py` 16 例 = 74 ⇒ 新增 6 例；原记「基线 63 ⇒ +17」与收集数不符。新增项：判据 27 / 27b + stdio 侧同源 / 哨兵 / 无 workspace / 空串四例）。
- `pytest tests/test_architecture_contracts.py -q` ⇒ `43 passed`；`ruff check`（4 文件）⇒ `All checks passed!`；`ruff format --check` ⇒ `4 files already formatted`；`mypy` 两源文件 ⇒ `Success`。
- `grep -rn "_git_metadata_mounts" src/heagent --include=*.py | wc -l` ⇒ **4**（定义 + 两个调用点 + stdio 的 import 行；entry verify 的「≥2」达标，plan 里预估的「3」低估了 import 行）。
- 真仓库 sanity（`workspace=Path.cwd()`）：产出 5 条只读片段（`config` / `hooks` / `info` / `worktrees/heagent-head/{gitdir,commondir}`），与 `_git_metadata_mounts` 逐条一致，全部在 IMAGE 之前（`max -v idx 25 < image idx 27`）。
- 写集：`M docker.py` / `M stdio_sandbox.py` / `M test_sandbox_docker.py` / `M test_mcp_stdio_sandbox.py`（+ 本 entry 的 `tickets.toml` / epic Notes 重切与 plan）；`hardening_flags` 与 `_GIT_METADATA_WHITELIST` 逐字未变，既有判据零删改。

**entry 级收口审查（只读子会话，第 1 轮）：有条件通过 → 条件已当轮闭环**

- R1 规格对账 13 条全达标（接线位置、片段自带 `-v`、stdio 同函数对象 `is` 成立、`workspace=None` 不调用、无新增 spec 字段、`INV-1` 顺序、单文件行数）。
- 发现与处置：
  - **F1（High）** `tickets.toml` 的 `write_set` 漏 `tests/test_mcp_stdio_sandbox.py` ⇒ 走 **Step 06 重切**（`auto` 自动放行，epic Notes 记 `Decision:`），只加一行、`id` / `covers` / `after` / 表序与 Requirements 逐字不动；
  - **F2（Medium）** 同源判据可在「保留绑定、实际调本地副本」下保持绿 ⇒ 补**哨兵判据**（patch `stdio_module` 名字，argv 必须出现哨兵值）；
  - **F3（Medium）** 夹具太浅（5 条白名单分支无覆盖）⇒ 两侧夹具加深为「8 项全在场」的 `_git_workspace` / `_git_workspace_deep`，并断言 `len(expected) == 8`；
  - **F4（Low）** `spec.workspace == ""` 语义上判据（不崩、零挂载，与 `_mount_arg("")` 一致；生产不可达）；
  - **F5（Low）** 判据 27b 补第三档「`.git` 是目录但零元数据」；**F6（Info）** `is` 判据会错杀「合法委托包装」，方向安全、保留，改法是哨兵而非放宽。
- **宿主注入反证（复原后逐字节相等，58→80 绿）**：① docker 侧把 git 片段搬到 IMAGE 之后 ⇒ 判据 27 红；② stdio 侧改成复制清单函数 ⇒ 同源断言红；③ stdio 侧改成「本地包装再委托共享函数」⇒ 哨兵 + `is` 两例红（`2 failed`）。

**供 84.4 / 84.5 的事实**：容器侧无 docker CLI，真容器判据（R3）只能在宿主跑；`worktrees/*/config.worktree` 在当前仓库不存在（只有 `gitdir` / `commondir`），夹具里造了它但真仓库 argv 不会出现该条。

## Plan Change Log

- 2026-12-10 建 plan（`ready-for-dev`）：源自 E84 `tickets.toml` 第 3 条；接线 + 顺序/同源判据，清单本体与白名单不动。
- 2026-12-10 entry 级审查第 1 轮：Step 06 重切 `write_set`（补 stdio 测试文件）+ 回实现补判据（哨兵 / 深夹具 / 空串 / 空 `.git` 目录）。
