---
ticket: 5
ref: 84.5
code: E84-S05
epic: epic-84-container-git-metadata
risk: low
hitl: false
covers: ["R1"]
baseline_revision: bf8338da
status: built
---

# E84-S05 · 安全口径成文（两处文档各一句）

## Tasks & Acceptance

映射 epic 的 **R1**（只读元数据面成文），依据 spine **AD-84-1**（单处清单函数）、**AD-84-2**（白名单边界，不挂整个 `.git`）与
**INV-5**（`.git` 其余部分仍可写）。

**任务（只改两个文档文件）**

1. `docs/sandbox.md` §3 的 container 档硬化条目列表（「`--cap-drop=ALL` …」那一段）**后**补一条 bullet：
   危险 git 元数据（`config` / `config.worktree` / `hooks` / `info` / `commondir` 与 `worktrees/*/{config.worktree,gitdir,commondir}`）
   以**只读覆盖挂载**注入（宿主路径不存在则跳过），`.git` 其余部分（`index` / `refs` / `objects`）仍可写 —— 因此「容器内改
   `.git/config` / hooks 让宿主 git 执行任意命令」这条路被堵住，而 `git add` / `git commit` / `git worktree add` 不受影响；
   清单单处决定在 `tools/sandbox/docker.py::_git_metadata_mounts`，MCP stdio 容器复用同一函数。判据 `tests/test_sandbox_docker.py`（判据 26/26f/26g/27/27b）
   与 `tests/test_sandbox_docker_integration.py::test_real_git_metadata_mounts_are_read_only`（宿主跑）。
2. `docs/frame/tools.md` 的 DockerRunner 段（「…容器硬化 `--cap-drop=ALL` + `no-new-privileges` + 非 root `sandbox` 用户…」那一句所在长段）里
   补同一句并指回 `docs/Goal-6/architecture-sandcastle-adoption/architecture-sandcastle-adoption.md` 的 AD-84-1 / AD-84-2；
   若该段已很长，允许独立成一句短句 + 括号指回，不改段内既有事实。

**接受判据**：`grep -n "只读" docs/sandbox.md docs/frame/tools.md` 各 ≥1 命中且同行/邻行含 `.git/config`；`pytest tests/test_docs_links.py -q` 绿；
`mkdocs build --strict` 无 warning。

**不做**：不改 `docs/framework.md` §4.18（安全口径 canonical 不动）；不改 CLAUDE.md 的派生副本；不改 `docs/sandbox.md` 的「每条命令都是一台新的一次性容器」
口径（B2）；不新增文档文件。

## Code Map

- `docs/sandbox.md`：§3 container 档硬化 bullet 列表（`:96`–`:106` 一带，末条是「镜像缺席不隐式拉取」）；
- `docs/frame/tools.md`：`:58` 的 DockerRunner 长段。

## Design Notes

- **只写一句、不铺开**：口径事实的真源是 spine AD-84-1/AD-84-2，文档只需让读者知道「有这么一层只读面 + 不挂整个 `.git` + 去哪看清单」。
- **两侧同口径**：`docs/sandbox.md` 面向使用者（写「因此什么被堵住 / 什么仍可用」），`docs/frame/tools.md` 面向实现（写清单单处决定点与守卫测试）。
- **`mkdocs build --strict` 是 CI 文档门**：改 `docs/` 后必须本地跑（本容器已装 mkdocs）。

## Verification

```bash
grep -n "只读" docs/sandbox.md docs/frame/tools.md
grep -n "\.git/config" docs/sandbox.md docs/frame/tools.md
pytest tests/test_docs_links.py -q
mkdocs build --strict 2>&1 | tail -3
```

## Implementation Notes

**实测结果（宿主 2026-12-10，基线 `bf8338da` 之上）**

- 改动：`docs/sandbox.md:106-111` 新增 container 档硬化 bullet（白名单 8 项 + `.git` 其余部分仍可写 + 单处决定点）；`docs/frame/tools.md:58-62` 在 DockerRunner 段末补同一句并指回 AD-84-1 / AD-84-2。既有行零删改（tools.md 唯一的 `-` 是长段自我折行，程序化核对前缀逐字保留）。
- `grep -n "只读"` ⇒ `docs/sandbox.md:106`、`docs/frame/tools.md:59`；`grep -n "\.git/config"` ⇒ `sandbox.md:106/109`、`tools.md:58`。
- `pytest tests/test_docs_links.py tests/test_sandbox_gates_image.py tests/test_security_posture_contract.py -q` ⇒ `74 passed`；`mkdocs build --strict` ⇒ exit 0、0 warning。

**entry 级收口审查（只读子会话）：通过（无条件）**

- R1 逐条对账：白名单 8 项与代码 `_GIT_METADATA_WHITELIST` 逐一相同、未写成「整个 `.git` 只读」、写了「不存在则跳过」、点名 `_git_metadata_mounts` 单处决定、tools.md 指回的两条 AD 在 spine 里确有；与 §4.18「非绝对边界」不冲突（新句只声明具体威胁路径被堵）。
- R2「不适用成立」：白名单字面已由判据 26f 钉死、接线与同源由 27 / stdio 同源判据钉死、链接与渲染由 `test_docs_links` + `mkdocs --strict` 覆盖；措辞级断言只会随后续合法改写假红。
- **F1（Low，交 epic 三审裁定）**：宿主上白名单项**不存在**时按 R1 跳过 ⇒ 容器可经 rw 的 workspace 挂载自行新建 `.git/hooks/pre-commit`，宿主 git 后续仍会执行 ⇒「这条路被堵住」在「该路径原本不存在」时不完全成立（`git init` 默认建 `hooks/`，故对真实仓库不触发）。属冻结 R1「不存在则跳过」的设计边界，不是本 entry 的实现偏差。
- **F2 / F3 / F4（Low / Info）**：verify 的两条 grep 需按「两条独立 grep」读（tools.md 的句子折行）；「其余部分」非穷举清单；`.git` 是文件时元数据在挂载面外故无需展开。

## Plan Change Log

- 2026-12-10 建 plan（`ready-for-dev`）：源自 E84 `tickets.toml` 第 5 条；两处文档各一句，canonical 口径不动。
- 2026-12-10 entry 级审查一次通过；F1（不存在项可被容器新建 hooks）登记为 epic 三审裁定项。
- 2026-12-10 epic 收口三审：F1 的裁定 = 同 epic 追加 `E84-S06` / `E84-S07`（台账 A89 / A90）；两处文档的措辞已收窄为「锁就地写入」+ 五条覆盖面边界（本 plan 的 verify 已随三审落改同步）。
