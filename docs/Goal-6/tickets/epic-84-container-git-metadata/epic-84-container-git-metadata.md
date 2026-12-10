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
---

# E84 · P1 容器内 .git 危险元数据只读挂载（+ 源文档计数订正）

## Description

容器沙箱里 .git 的 config / config.worktree / hooks / info 与 worktree 元数据成为只读挂载面，容器内 agent 写不动「宿主 git 会执行什么」；非 git 工作区与不存在的路径不凭空造文件、argv 逐字节不变；同时把源文档「八条 / S×3·M×4·L×1」订正为「7 条 / S=3·M=2·M–L=1·L=1」，PRD / brief / 源文档三处同口径。判据 = 纯函数单测四组（有 .git / 无 .git / worktree / Windows 盘符 posix）+ 宿主侧真容器一例（容器内改 .git/hooks 被拒、git add/commit 仍成功），缺 docker 时必须显性 skip。

## Outcome

收窄爆炸半径：容器内改不动宿主仓库的 git 元数据，且源文档计数口径不再自我矛盾。

## Done when（已知）

- [ ] 宿主跑的 docker 判据显示危险元数据为只读，且允许写路径表里的路径写入不受影响
- [ ] 容器内写 .git 配置失败并给出可读错误；非 git 工作区 argv 与今日一致
- [ ] PRD / brief / 源文档计数口径一致为「7 条 / S=3·M=2·M–L=1·L=1」

## Boundaries

- 只挂已知危险元数据文件，不挂整个 .git 目录
- 不新增沙箱后端、不改 hardening_flags 的旗标顺序约束
- 不引入**没有 rw 放行面**的 `.git` 全量只读（会挡掉 `git add` / `git commit`）；带写路径白名单放行的
  整目录只读属 R5 的形态（2026-12-10 重切，见 Notes）。容器内 `git worktree add` 若与 ro 面冲突，
  以「不削弱只读面」为先，把限制成文（原「会挡掉 git worktree add」的顾虑由此显式化）

## Requirements

- **R1** 容器内 `.git` 的「决定 git 会执行什么」的元数据以只读覆盖挂载：`.git/config`、`.git/config.worktree`、`.git/hooks`、`.git/info`、`.git/commondir`、`.git/worktrees/*/{config.worktree,gitdir,commondir}`；路径不存在则跳过、不凭空造文件。
- **R2** argv 顺序与形态不回退：硬化旗标与全部 `-v` 都在 IMAGE 之前、workspace 挂载在 git 只读挂载之前；非 git 工作区与 Windows 盘符 posix 形态下不产生空 spec；MCP stdio 复用同一清单。
- **R3** 真容器判据：容器内改 `.git/hooks/*` 被拒（`Read-only file system` 或等价失败）、`git config --local` 失败，而 `git add` / `git commit` 仍成功；docker 不可用时显性 skip，不得假绿。
- **R4** 方案文档计数订正为「7 条 / S=3 · M=2 · M–L=1 · L=1」：正文不再出现「八条 / 8 条采纳项」与「S×3 / M×4 / L×1」，且不采纳表 11 条与各采纳项判据逐字不动。
- **R5**（2026-12-10 重切）容器内 git 元数据改为 **deny-by-default**：`.git` 整目录只读覆盖挂载（目录本身成为
  mountpoint ⇒ 改名 / 替换返回 `EBUSY`），git 正常写路径（`index` / `HEAD` / `packed-refs` / `ORIG_HEAD` /
  `COMMIT_EDITMSG` / `FETCH_HEAD` / `objects` / `refs` / `logs` / `worktrees/<name>/{index,HEAD,ORIG_HEAD,logs}`）
  以 rw 覆盖逐项放行（清单单处决定、字面判据钉住）；白名单里宿主**不存在**的路径挂 tmpfs ro 占位（不造宿主
  文件，也不给容器留自建通道）；bind 挂载改 `--mount type=bind,source=…,destination=…`（消除 `-v` 的 `:`
  歧义与缺失源自动建目录）；符号链接解析后落在 workspace 之外 ⇒ 跳过 + WARNING；`worktrees/*` 展开上限 64。
- **R6**（2026-12-10 重切）判据：离线单测覆盖 argv 形态 / 顺序 / 占位 / 上限 / symlink / 盘符形态；真容器判据
  （宿主跑）覆盖「改名或替换 `.git` 失败」「宿主删掉 hooks 后容器无法创建同名 hook」「`git add` / `commit` 仍成功」。
  三处文档（`docs/sandbox.md` §3、`docs/frame/tools.md`、`docs/framework.md` §4.18 要素 2）同批更新，
  `docs/sandbox.md` 的覆盖面边界段随之删除，台账 A89 / A90 闭合。

## Notes

- `Decision: 2026-12-10 Step 06 重切（`/loop auto` 自动放行）—— E84-S03 的 write_set 追加 `tests/test_mcp_stdio_sandbox.py`。` 依据：该 entry 的 description 本身要求「stdio 侧断言片段与 docker 侧同源」，实现必然要改这个测试文件，原声明漏列属声明面笔误；只加一行，`id` / `covers` / `after` / 表序与各 Requirement 逐字不动。
- `Decision: 2026-12-10 Step 06 重切（`/loop auto` 自动放行）—— E84-S04 的 `verify` 命令补 `-m integration`。` 依据：`pyproject.toml` 的 `addopts` 默认 `-m "not integration and not benchmark"`，票面原字面不带 `-m integration` 会 `8 deselected` + exit 0（跑成功但一例没跑 = 假绿）。只订正命令形态，判据强度（docker 可用 1 passed / 不可用 1 skipped）与 `description` / `covers` / `after` / 表序逐字不动。
