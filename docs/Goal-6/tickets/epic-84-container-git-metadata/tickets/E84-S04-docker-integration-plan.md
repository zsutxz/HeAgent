---
ticket: 4
ref: 84.4
code: E84-S04
epic: epic-84-container-git-metadata
risk: medium
hitl: false
covers: ["R3"]
baseline_revision: ee9fb003
status: built
---

# E84-S04 · 真容器 integration（宿主跑）

## Tasks & Acceptance

映射 epic 的 **R3**（真容器判据：容器内改 `.git/hooks/*` 被拒、`git config --local` 失败，而 `git add` / `git commit`
仍成功；docker 不可用时显性 skip，不得假绿）。依据 spine 的失败处理（P1 ①/②）与 **INV-5**（不许把 `.git` 全量只读 ⇒
`git add` / `git commit` 必须仍可用）。

**任务（只改 `tests/test_sandbox_docker_integration.py`）**

新增一例 `test_real_git_metadata_mounts_are_read_only`（名字须含 `git_metadata`，entry verify 按 `-k git_metadata` 筛）：

1. `tmp_path` 里用宿主 `git init` 造真仓库（`subprocess.run(["git", "init"], cwd=tmp_path)`，带
   `-c safe.directory=*` 或 `safe.directory` 环境变量避免 dubious ownership），写一条 `README.md` 后 `git add` + `git commit`
   （`-c user.name` / `-c user.email` 显式给）作基线；
2. 沿用文件既有的 `requires_daemon` 装饰器与 `_ensure_image()`；镜像用模块常量 `IMAGE`；
3. 经 `DockerRunner` + `bind_sandbox_workspace(tmp_path)` 在**容器内**跑一条 `sh -c` 串，判据三段：
   - ① `echo x > .git/hooks/pre-commit` ⇒ 非零退出且输出含 `Read-only file system`（或等价只读文案）；
   - ② `git config --local core.pager cat` ⇒ 非零退出（`.git/config` 只读）；
   - ③ `git add -A && git commit -m t` ⇒ **成功**（`exit_code=0`），证明只读面没打死 git（INV-5 的反面）；
4. 断言方式与文件既有风格一致（`assert "exit_code=0" in result` 等；失败段把 `result` 全文带进断言消息，便于宿主排障）。
   **不要**改既有六例。

**接受判据**：宿主 `pytest -m integration tests/test_sandbox_docker_integration.py -q -k git_metadata` ⇒ docker 可用时
`1 passed`；docker 不可用时 `1 skipped`（`-rs` 显示 `docker daemon unavailable`）。**容器内**（本仓当前沙箱无 docker CLI）
跑同一命令应得 `1 skipped`，属冻结判据允许的显性降级，**不得**为了让它在容器里 passed 而伪造。

**不做**：不改 `DockerRunner` / `_git_metadata_mounts` / 测试夹具以外的文件；不加新 marker；不引入 root 权限用例。

## Code Map

- `tests/test_sandbox_docker_integration.py`：`requires_daemon`（:60）与 `_ensure_image`（:39）已就绪，新用例追加到文件末尾；
  `pytestmark = pytest.mark.integration`（:21）已在文件级生效。

## Design Notes

- **必须在宿主跑**：容器侧无 docker CLI（spine C5 / `docs/sandbox.md`），本仓沙箱里跑只能拿到 skip —— 这是判据的一部分
  （「测不了」是一等结论），不是失败。
- **`git init` 在宿主**：容器只挂 workspace，`.git` 由宿主 `git init` 造出来，才真实反映「宿主仓库被容器写入」的威胁模型。
- **命令串用 `sh -c`**：`DockerRunner.run` 本身就是 `sh -c`，多段用 `&&` / `;` 拼，别开多条 run（每条都是一台新容器，
  状态不跨命令）。
- **commit 的身份**：容器内 `git commit` 需要身份，用 `git -c user.name=t -c user.email=t@example.com commit`，不要为此
  往 `.git/config` 写（那正是被只读挂载挡住的东西）。

## Verification

```bash
# 容器内（本仓沙箱，无 docker CLI）——期望 1 skipped 且 skip 原因可读
pytest -m integration tests/test_sandbox_docker_integration.py -q -k git_metadata -rs
# 收集层不退化（integration 默认被 addopts 排除）
pytest tests/test_sandbox_docker_integration.py -q
ruff check tests/test_sandbox_docker_integration.py
```

## Implementation Notes

**实测结果（宿主 2026-12-10，容器内；基线 `ee9fb003` 之上）**

- 容器内无 docker CLI ⇒ 冻结判据按设计**显性降级**：`pytest -m integration tests/test_sandbox_docker_integration.py -q -k git_metadata -rs`
  ⇒ `1 skipped, 7 deselected`，`SKIPPED …:262: docker daemon unavailable`；不带 `-m integration` 时 `8 deselected`（`addopts` 默认排除）。
- `ruff check` / `ruff format --check` 该文件 ⇒ `All checks passed!` / `1 file already formatted`；写集只有本文件（+ plan 与两处 Step 06 重切）。
- 交付形态：一例 `test_real_git_metadata_mounts_are_read_only`（宿主 `git init` 造真仓 → 容器内三段探针）+ 三个**纯文本**判据函数
  `_probe_segment` / `_probe_rcs` / `_git_metadata_probe_problems`（无 docker 也能离线复算断言逻辑）。

**entry 级收口审查（只读子会话，第 1 轮）：不通过（1 Critical）→ 当轮落改后闭环**

- **F1（Critical）**：③ 段在**干净工作树**上 `git add -A && git commit -m t` ⇒ git 回 `nothing to commit` + `rc=1` ⇒ **实现正确时也必红**，
  冻结判据「docker 可用时 1 passed」不可达。落改：③ 段先 `echo t > t.txt` 造真实改动再 add/commit，并把「`nothing to commit` 出现在输出里」本身
  记为一条问题（防止退回到干净树形态）。
- **F2（Medium，票面）**：`verify` 字面缺 `-m integration` ⇒ `8 deselected` + exit 0 = 假绿通道 ⇒ 走 **Step 06 重切**（`auto` 自动放行，
  epic Notes 记 `Decision:`），只订正命令形态，判据强度与 `description` / `covers` / `after` / 表序逐字不动。
- **F3 / F5（Low）**：只读签名原先在**整份 result** 上搜 ⇒ 一段的 `Read-only` 会给另一段冒充。落改：三段各打 `===<段名>===` 标记，
  ① 只认含 `pre-commit` 的行、② 只认 config 段内，并**额外**加一条「直接 `>> .git/config` 追加」的写路径（内核给文案，比 git 的 lock+rename 稳）。
- **F4（Low–Medium，宿主前提）**：容器用户 `sandbox` 与宿主属主不齐时 ③ 会真失败 ⇒ **宿主前提 = Windows Docker Desktop 或 uid 对齐的 POSIX 宿主**；
  容器内 git 一律带 `-c safe.directory=/workspace`（`docs/sandbox.md` §6）。**F6（Info）**：ownership 断言失败消息里补「Permission denied 先查属主/uid」提示。
- **离线注入反证（宿主实跑，四态 + 一态）**：正常态 `[]`（全绿）／挂载没生效 `hooks_rc=0` ⇒ ① 红／整目录只读 `commit_rc=128` ⇒ ③ 红／
  干净树 `nothing to commit` + `commit_rc=1` ⇒ ③ 红（两条）／config 段 `Permission denied` ⇒ ② 红（文案签名拦住冒充）。

**未闭环（出 goal 类别待定，交 epic 三审）**：epic `Done when` 第一条（「宿主跑的 docker 判据显示危险元数据为只读」）在本会话**无凭证** ——
容器无 docker CLI，只能在装了 docker 的宿主上跑 `pytest -m integration tests/test_sandbox_docker_integration.py -q -k git_metadata -rs` 取 `1 passed`。
属「真实联调与证据缺口」，E84 收口时按三类例外登记。

## Plan Change Log

- 2026-12-10 建 plan（`ready-for-dev`）：源自 E84 `tickets.toml` 第 4 条；真容器判据只能在宿主得 passed，容器内显性 skip。
- 2026-12-10 entry 级审查第 1 轮：F1（干净树 commit 必红）落改 + F3/F5（只读签名分段）+ Step 06 重切 `verify` 补 `-m integration`；F4 宿主前提与 F6 提示写进 docstring / 本节。
