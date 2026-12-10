---
title: "E84-S06 · 缺失目录型受保护项 tmpfs 占位 + 挂载条数可观测"
ticket: 6
status: built
---

# E84-S06 · 缺失目录型受保护项 tmpfs 占位 + 挂载条数可观测

## Intent（单目标）

宿主缺 `.git/hooks` 或 `.git/info` 时，容器不能再经 rw 的 workspace 把 hook **写进宿主**（台账 A90 的通道）；
同时每次 run 都能从日志回答「这次到底挂了几条」。**不做** `.git` 整目录 ro（见下「实现期否决」）。

## <frozen-after-approval>

- 只碰 `_git_metadata_mounts` 的产出与它的判据、两处机制文档、台账；不动 `build_run_argv` / stdio 的接线形状。
- 不引入新沙箱后端、不改 hardened flags 顺序、"每条命令一台新容器" 口径。
- 八项白名单本体与既有顺序约束逐字不动。

## 实现期否决（原 R5 的 deny-by-default 形态）

原 R5 想改「`.git` 整目录 ro + 写路径 rw 放行」。实现期确认**不可达**：git 会在 `.git/` **根**创建瞬态锁文件
（`index.lock` → rename `index`、`config.lock`、`HEAD.lock`），整目录 ro 会让容器内 `git add` / `git commit` 必失败——
与 R6「add/commit 仍成功」自相矛盾；bind mount 模型没有 overlay 语义，rename 免疫无解。已按开发阶段变更规则
`mark 84.6 blocked --blocked …` 并重切成现在的形态；rename 免疫转台账 A89（`frozen`，待用户裁决）。

## Tasks & Acceptance

| # | 任务 | 验收 |
| --- | --- | --- |
| 1 | `docker.py` 增 `_GIT_PLACEHOLDER_DIRS = ("hooks", "info")`，缺失时追加 `["--mount", "type=tmpfs,destination=/workspace/.git/<name>"]` | 判据 26j 断言两条占位片段、宿主无新文件 |
| 2 | 占位只补缺口：两项目录都在场时不产出占位 | 判据 26j 的反面用例 |
| 3 | 非空时打一条 INFO 计数（`N read-only + M placeholder(s)`） | 判据 26j 断言日志文案与片段数一致 |
| 4 | 既有判据适配（`_git_specs` 只抽 `:ro`；26g/27b 的 docstring 与断言写实） | `tests/test_sandbox_docker.py` 全绿 |
| 5 | 两处机制文档把「覆盖面边界 ⑤」改写为「目录型已封 / 文件型与 rename 转 A89」 | `grep -c E88` 0；覆盖面边界段仍留（A89 未闭合） |
| 6 | 台账：A90 收窄为「文件型待 A89 裁定」、A89 升 `frozen`（裁定指针 + 恢复条件），四处计数同步 | `tests/test_deferred_ledger.py` / `test_deferred_id_registry.py` 绿 |

## Verification

本轮实测（2026-12-10，容器沙箱）：

- `pytest tests/test_sandbox_docker.py -q` ⇒ **64 passed**（新增判据 26j 两例）
- `pytest tests/test_mcp_stdio_sandbox.py -q` ⇒ **20 passed**（同源复用未受影响）
- `pytest tests/test_sandbox_git_metadata_probe.py -q` ⇒ **12 passed**
- `pytest tests/test_docs_links.py -q` ⇒ 5 passed
- `pytest tests/test_deferred_ledger.py tests/test_deferred_id_registry.py -q` ⇒ 16 passed
- `ruff check src tests scripts` / `mypy src` ⇒ 全绿

## Implementation Notes

- 占位选 `--mount type=tmpfs` 而不是 `-v /path`（匿名卷）：语义更直白（临时不可持久），且与「宿主零改动」一致；
  tmpfs 默认可写，但写入随容器销毁 —— 目的不是禁写，而是让写入**不落宿主**。
- 占位**不**覆盖文件路径（`config` / `config.worktree` / `commondir` / `worktrees/*/gitdir`）：tmpfs 只能挂在目录上；
  文件型缺失项留给 A89 的裁定（rename / 替换 / 文件型是同一条机制上限）。
- 计数日志用 INFO 而不是 DEBUG：这是安全面的「挂了什么」对账面，默认级别要看得见。
- 实现期发现的两条事实（值得记住）：① `.git` 整目录 ro 会打死容器内 `git add`（瞬态锁文件在 `.git/` 根）；
  ② 占位对**已存在**项无意义 —— 已存在项由 ro 覆盖保证只读，占位只补缺口。

## 实现记录（entry 级收口审查后）

- 审查（只读子会话）结论：机制与判据交付面到位；规格面残留 6 条（epic Description / Done-when / Boundaries 仍是
  deny-by-default 旧口径、`.git` 整个不存在这一档未成文、占位在 argv 中的位置零判据、`_git_specs` 只抽 `:ro`
  造成 26e 对非 `:ro` 片段失明、26 的 `--mount` 断言在自家夹具下恒真、27b docstring 与断言脱节）⇒ **当轮全部落改**。
- 追加守卫：**27c**（占位片段必须排在 IMAGE 之前——此前把占位循环搬到镜像后，所有判据仍绿）、
  **26k**（`.git/worktrees` 是文件 ⇒ 必须 WARNING；旧 `is_dir()` 会把 `OSError` 吞成 False、静默零挂载）、
  **26l**（`_MAX_WORKTREES = 64` 截断 + WARNING）、**26m**（`.git/hooks` 指向 workspace 外 ⇒ 跳过 + WARNING）。
- 反证 3/3 判红（删占位 / 追加整目录 `--mount` / 占位挪到 IMAGE 后），脚本 `.heagent/tmp/e84s06-injections.py`。
- `ruff format --check` 修复（HEAD 遗留 2 处 + 本轮 1 处）。
