---
type: epic
code: E84
parent: brief
slug: epic-84-container-git-metadata
covers: ["R2", "R3", "R4", "R8", "R10"]
sources: [
  "docs/Goal-6/architecture-sandcastle-adoption/architecture-sandcastle-adoption.md","todo/solutions/T-20261130-5_外部参考借鉴清单.md", "docs/Goal-6/prd-sandcastle-adoption/prd-sandcastle-adoption.md", "src/heagent/tools/sandbox/docker.py", "docs/sandbox.md"]
after: []
risk: medium
refined: true
status: done
---

# E84 · P1 容器内 .git 危险元数据只读挂载（+ 源文档计数订正）

## Description

容器沙箱里 .git 的 config / config.worktree / hooks / info 与 worktree 元数据成为只读挂载面，容器内 agent 写不动「宿主 git 会执行什么」；非 git 工作区 argv 逐字节不变、不凭空造宿主文件，受保护项缺失时目录型挂 tmpfs 占位（argv 相应多两条 `--mount`，宿主零改动）；同时把源文档「八条 / S×3·M×4·L×1」订正为「7 条 / S=3·M=2·M–L=1·L=1」，PRD / brief / 源文档三处同口径。判据 = 纯函数单测四组（有 .git / 无 .git / worktree / Windows 盘符 posix）+ 宿主侧真容器一例（容器内改 .git/hooks 被拒、git add/commit 仍成功），缺 docker 时必须显性 skip。

## Outcome

收窄爆炸半径：容器内改不动宿主仓库的 git 元数据，且源文档计数口径不再自我矛盾。

## Done when（已知）

- [ ] 宿主跑的 docker 判据显示危险元数据为只读，且该工作区内的 `git add` / `git commit` 仍成功
- [ ] 容器内写 .git 配置失败并给出可读错误；非 git 工作区 argv 与今日一致
- [ ] PRD / brief / 源文档计数口径一致为「7 条 / S=3·M=2·M–L=1·L=1」

## Boundaries

- 只挂已知危险元数据文件，不挂整个 .git 目录
- 不新增沙箱后端、不改 hardening_flags 的旗标顺序约束
- 不引入 `.git` 整目录只读：git 会在 `.git/` 根创建瞬态锁文件（`index.lock` / `config.lock` /
  `HEAD.lock` 再 rename），整目录 ro 会让容器内 `git add` / `git commit` 必失败（2026-12-10 实现期实测，
  见 R5 的「明确不做」）。rename 免疫属机制上限，转台账 A89 待用户裁决；容器内 `git worktree add` 若与
  只读面冲突，以「不削弱只读面」为先并把限制成文

## Requirements

- **R1** 容器内 `.git` 的「决定 git 会执行什么」的元数据以只读覆盖挂载：`.git/config`、`.git/config.worktree`、`.git/hooks`、`.git/info`、`.git/commondir`、`.git/worktrees/*/{config.worktree,gitdir,commondir}`；路径不存在则跳过、不凭空造文件。
- **R2** argv 顺序与形态不回退：硬化旗标与全部 `-v` 都在 IMAGE 之前、workspace 挂载在 git 只读挂载之前；非 git 工作区与 Windows 盘符 posix 形态下不产生空 spec；MCP stdio 复用同一清单。
- **R3** 真容器判据：容器内改 `.git/hooks/*` 被拒（`Read-only file system` 或等价失败）、`git config --local` 失败，而 `git add` / `git commit` 仍成功；docker 不可用时显性 skip，不得假绿。
- **R4** 方案文档计数订正为「7 条 / S=3 · M=2 · M–L=1 · L=1」：正文不再出现「八条 / 8 条采纳项」与「S×3 / M×4 / L×1」，且不采纳表 11 条与各采纳项判据逐字不动。
- **R5**（2026-12-10 二次重切，实现期证据）缺**目录型**受保护项（`hooks` / `info`）时以 `tmpfs` 覆盖占位：容器
  在该路径上的写入落 tmpfs、不落宿主（封住「宿主缺该目录 ⇒ 容器自建 hook」通道），宿主侧文件系统不变。每次 run 打
  一条 INFO 计数（`git metadata mounts: N read-only + M placeholder(s)`），让「这次到底挂了几条」可对账。
  **明确不做**：`.git` 整目录 ro + 写路径 rw 放行——实现期证实 git 会在 `.git/` **根**创建瞬态锁文件
  （`index.lock` / `config.lock` / `HEAD.lock` 再 rename），整目录 ro 会让容器内 `git add` / `git commit` 必失败，
  与「只读面不打 dead git」自相矛盾；bind mount 模型没有 overlay 语义，rename 免疫不可达 ⇒ 转 A89 待用户裁决。
- **R6**（同上）判据：离线单测覆盖「缺失目录型项产出 tmpfs 占位 / 已存在时不产出 / 占位不写宿主 / 计数日志」
  与既有的形态、顺序、盘符判据；真容器侧的证据并入 A91 的宿主批次。两处机制文档同步（`docs/sandbox.md` §3、
  `docs/frame/tools.md`）；台账 A90 收窄为「文件型剩余」（仍 `active`，随 A89）、A89 升 `frozen` 待裁决。

## Notes

- `Decision: 2026-12-10 Step 06 重切（`/loop auto` 自动放行）—— E84-S03 的 write_set 追加 `tests/test_mcp_stdio_sandbox.py`。` 依据：该 entry 的 description 本身要求「stdio 侧断言片段与 docker 侧同源」，实现必然要改这个测试文件，原声明漏列属声明面笔误；只加一行，`id` / `covers` / `after` / 表序与各 Requirement 逐字不动。
- `Decision: 2026-12-10 二次重切（实现期，`/loop auto` 自动放行）—— R5 的「`.git` 整目录 ro + 写路径 rw 放行」被证**不可达**（git 在 `.git/` 根写 `index.lock` 等瞬态锁文件，整目录 ro ⇒ 容器内 `git add`/`commit` 必失败；bind mount 无 overlay 语义），R5/R6 改写为「缺失**目录型**受保护项 tmpfs 占位 + 挂载条数可观测」，84.6 缩到该可达面、84.7 `dropped`、rename 免疫转台账 A89（`frozen`，裁定指针 + 恢复条件已写）。`
- `Decision: 2026-12-10 Step 06 重切（`/loop auto` 自动放行）—— E84-S04 的 `verify` 命令补 `-m integration`。` 依据：`pyproject.toml` 的 `addopts` 默认 `-m "not integration and not benchmark"`，票面原字面不带 `-m integration` 会 `8 deselected` + exit 0（跑成功但一例没跑 = 假绿）。只订正命令形态，判据强度（docker 可用 1 passed / 不可用 1 skipped）与 `description` / `covers` / `after` / 表序逐字不动。
