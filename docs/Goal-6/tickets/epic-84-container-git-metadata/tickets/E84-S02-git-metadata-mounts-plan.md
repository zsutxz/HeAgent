---
ticket: 2
ref: 84.2
code: E84-S02
epic: epic-84-container-git-metadata
risk: medium
hitl: false
covers: ["R1", "R2"]
baseline_revision: 9e3f6e7723427d872f2142e71cdf2c9e085a89c3
status: built
---

# E84-S02 · `_git_metadata_mounts` 纯函数 + 单测

## Tasks & Acceptance

映射 epic 的 **R1**（只读白名单与「不存在则跳过」）与 **R2**（形态不走样：`:ro` 单处、posix 宿主段、不产生空
spec），依据 spine **AD-84-1**（单处决定点，返回完整 argv 片段）与 **AD-84-2**（白名单边界，不挂整个 `.git`）。
本 entry **只新增纯函数与单测**，**不接线** `build_run_argv`（那是 84.3 的边界）。

**任务（全部落 `src/heagent/tools/sandbox/docker.py` 与 `tests/test_sandbox_docker.py` 两个文件）**

1. 新增 `_git_metadata_mounts(workspace: Path) -> list[list[str]]`：内层元素是**完整 argv 片段** `["-v", "<posix host>:<posix container>:ro"]`；
2. 白名单（相对 `.git`）：`config`、`config.worktree`、`hooks`、`info`、`commondir`，加 `.git/worktrees/*/` 的
   `config.worktree`、`gitdir`、`commondir`（`*` 按目录枚举、排序稳定）；
3. 路径不存在 ⇒ 跳过该条（**不 mkdir / 不 touch**）；单条 `OSError` ⇒ 只跳过该条（不抛、不中断其余条目）；
4. `workspace` 为 `None` 或 `workspace/.git` 不存在 ⇒ 返回 `[]`；`workspace/.git` 是**文件**（worktree / submodule 指针）
   ⇒ 返回 `[]` 并打一条 INFO（不得当作目录继续往下走）；
5. 宿主段一律 `Path.as_posix()`；容器段固定 `/workspace/.git/...`；`:ro` 只在单处拼一次（每个 spec 恰好一个 `:ro` 结尾）；
6. `tests/test_sandbox_docker.py` 新增四组用例：① 有 `.git`（片段集合 == 白名单 ∩ 存在）；② 无 `.git`（`== []`）；③
   `worktrees/<wt>` 形态（含 `gitdir` / `commondir` / `config.worktree` 三条）；④ Windows 盘符 posix 形态（宿主段无反斜杠、
   恰好一个 `:ro`）。

**接受判据**：`pytest tests/test_sandbox_docker.py -q` 全绿且新增四组用例存在；`_git_metadata_mounts` 的返回里永不出现
`/workspace/.git:/workspace/.git…` 这类**整目录**项；不接线 ⇒ 既有 `test_run_argv_shape_with_and_without_workspace` 逐字节不变。

**不做**：不改 `build_run_argv` / `stdio_sandbox.py`（84.3）；不扩白名单（除 AD-84-2 列举项）；不改 `hardening_flags`。

## Code Map

- `src/heagent/tools/sandbox/docker.py`：`_mount_spec`（:155）之后插入 `_git_metadata_mounts` 与其两个私有常量
  （容器内 `/workspace/.git` 前缀、白名单元组），放在 `hardening_flags`（:166）之前，保持「路径 → argv 片段」一族相邻；
- `tests/test_sandbox_docker.py`：新增用例放 `test_run_argv_shape_with_and_without_workspace`（:124）之后，import 面
  在该文件顶部 `from heagent.tools.sandbox.docker import (...)` 块内追加。

## Design Notes

- **单处决定点**：84.3 的 `build_run_argv` 与 `tools/mcp/stdio_sandbox.py` 都只**调用**本函数，不复制清单（AD-84-1）。
- **不挂整个 `.git`**：全量只读会让容器内 `git status`（写 `index.lock`）、`git add`、`git worktree add` 全失效 ⇒ P1 变成
  「容器里 git 不可用」（AD-84-2 / INV-5）。
- **`commondir` / `gitdir`**：worktree 与 submodule 的元数据**重定向**指针，写它们等于改写宿主 git 的行为 ⇒ 一并只读。
- **fail-soft 而非 fail-loud**：单条 `OSError` 只跳过该条（权限、竞态删除都属环境噪声；抛出去会让整个 run 起不来）。
  缺 `.git` 不打 WARNING（非 git 工作区是常态，AD-84-3 同口径）。
- **`.git` 是文件**：元数据在 workspace 外（`gitdir:` 指向），本机制**不覆盖**；记 INFO 便于对账，不追加任何挂载。

## Verification

```bash
pytest tests/test_sandbox_docker.py -q
pytest tests/test_architecture_contracts.py -q
ruff check src/heagent/tools/sandbox/docker.py tests/test_sandbox_docker.py
mypy src/heagent/tools/sandbox/docker.py
```

## Implementation Notes

**实测结果（宿主 2026-12-10，基线 `9e3f6e77` 之上）**

- `pytest tests/test_sandbox_docker.py -q` ⇒ `58 passed in 10.73s`（基线 51 ⇒ +7 例：判据 26 / 26b / 26c / 26d / 26e / 26f / 26g）。
- `pytest tests/test_architecture_contracts.py -q` ⇒ `43 passed`；`ruff check`（两文件）⇒ `All checks passed!`；`mypy src/heagent/tools/sandbox/docker.py` ⇒ `Success`。
- 写集审计：`git status --porcelain` 只有 `M src/heagent/tools/sandbox/docker.py`、`M tests/test_sandbox_docker.py`（未跟踪只有本 plan），批内无越界。
- 交付形态：`docker.py` 新增 `_GIT_MOUNT_ROOT` / `_GIT_METADATA_WHITELIST`（8 项）与 `_git_metadata_mounts`（纯函数、fail-soft、无副作用、运行期不引用 `Path` 名字）；
  `build_run_argv` / `hardening_flags` / `tools/mcp/stdio_sandbox.py` **零改动**（接线属 84.3）。

**entry 级收口审查（只读子会话，第 1 轮）：有条件的通过 → 条件已当轮闭环**

- R1 规格对账：13 条逐项达标（含「不接线」「无副作用」「白名单 = AD-84-2 八项」「`.git` 文件 ⇒ `[]` + INFO 恰一条」），无偏差。
- R2 守卫有牙：形态类走偏有牙（`:ro` 缺失/重复、整目录项、先 mkdir、`.git` 文件仍往下走均判红），但**清单本体**与**fail-soft 作用域**零覆盖 ⇒ 落改四条：
  - **F1（High）** 白名单字面 + 顺序钉住 ⇒ 判据 26f（多列 `objects` / 漏列 `commondir` / 顺序翻转都红）；
  - **F2（Medium）** 单条 `OSError` 只跳过该条 ⇒ 判据 26g（`ENAMETOOLONG` 触发，断言其后条目照常产出）；
  - **F3（Low）** 组②补 `caplog`「不打 WARNING」断言；
  - **F4（Low）** 组⑤补 `rstrip("/.")` 挡 `/workspace/.git/.` 形态；**F5（Low）** 保留字面 `not in` 但不作 INV-5 主判据（已在本节记明）。
- **宿主注入反证（复原后逐字节相等）**：① 追加整目录 `.git` 片段 ⇒ 26e 红；② 白名单多列 `objects` ⇒ 26f 红（`1 failed`）；③ 单条坏条目后 `return mounts`（等价「一条坏吞掉其余」）⇒ 26g 红（`1 failed`）；复原后 `58 passed`。
- **不可闭环项**：Windows 盘符 posix 形态在 POSIX 容器里不可反证（`str(path)` 与 `as_posix()` 输出逐字节相同、`WindowsPath` 在 POSIX 实例化即 `NotImplementedError`）⇒ 只能由宿主 Windows 侧验证；`worktrees` 枚举的 `except OSError` 分支（EACCES 触发）同理。

**供 84.3 的实现事实**：`gitdir` 文件内容是宿主绝对路径，挂它只是压制写入口、不等于容器内 worktree 可用；`.git` 为**悬空符号链接**时落「非文件非目录」分支返回 `[]`（不打 INFO）。

## Plan Change Log

- 2026-12-10 建 plan（`ready-for-dev`）：源自 E84 `tickets.toml` 第 2 条；只新增纯函数 + 单测，接线留 84.3。
- 2026-12-10 entry 级审查第 1 轮回实现落改：补判据 26f / 26g 与两条低危断言（F1–F4），措辞订正 F5；`src/` 零改动。
