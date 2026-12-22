---
title: "E90-S03 · 拒绝失效项目并隔离执行目录"
ticket: 3
status: built
baseline_revision: ae5bddbf345f7a38e60724e506a470005be868ee
---

# E90-S03 · 拒绝失效项目并隔离执行目录

Step06 单条 90.3，依据 `brief.md`、`architecture-multi-project/architecture-multi-project.md` 的 G7-ADR-004、`e90-project-runtime.md` 和 `entries.toml` 第 3 项。type = story，id = 3，covers = [R04, R07, R08]，after = [90.1]，risk = high，hitl = false，parallel_group = runtime。

## Tasks & Acceptance

<frozen-after-approval>

普通 Shell、持久会话、委派与沙箱分别遵从绑定项目，存活的隔离副本不能掩盖失效项目。

1. 复用运行绑定，在 Shell 分派和沙箱启动前复核项目根与适用的会话目录。保留默认根、合法子目录和既有执行策略。
2. 防止跨项目复用持久会话。按 ADR-004 修正 `test_valid_session_shadows_invalid_project` 和相关相反预期。
3. 用独立启动目录与 A、B 验证以下条件。

- AC1（R04、R07）四种路径在 A、B 写同名文件并核对内容。
- AC2（R08）绑定后分别删除根目录、替换为文件，断言命令未执行、启动目录无写入、B 仍可用。隔离副本存活时也必须拒绝。

</frozen-after-approval>

## Verification

宿主在仓库根目录串行执行，核对四种路径的文件内容、失败及默认行为。

```sh
mkdir -p .heagent/tmp/g7-multi-project/90.3
python -m pytest -q -p no:cacheprovider --basetemp=.heagent/tmp/g7-multi-project/90.3/pytest tests/test_shell_project_workspace.py
```

## Implementation Notes

### Code Map

- `src/heagent/tools/path_safety.py` 的 `bind_workspace_root` 提供运行根，`validated_runtime_workspace_root` 在执行前复核。
- `src/heagent/tools/sandbox/process.py` 的 `sandbox_launch_workspace` 选择后端启动目录。
- `src/heagent/tools/builtins/shell.py` 的 `shell` 在会话和 runner 分派前检查绑定。
- `tests/test_shell_project_workspace.py` 覆盖目录选择、跨项目写入与失效拒绝。

### Design Notes

90.1 在提交前校验登记项并保留默认根，本票在执行前复核，失败沿用工具错误路径，保留受理归属。委派继承运行上下文，独立沙箱使用绑定副本，服务进程不切换目录。CLI 诊断另票负责，保留 `session.py` 既有修改。存在不可读目录，无法审计并行，改为串行。临时副本仅限 `.heagent/tmp/g7-multi-project/90.3/`。仅宿主 mark、验收、审查、提交。

以会话对象的弱引用记录首次 Shell 分派时的原项目，后续复核项目、会话工作区及原生后端映射后的宿主 cwd。委派测试通过 `task_delegate` 注入异步子任务，沙箱写盘走 Firejail 不可用时的后端降级路径。另用模拟启动核对 Firejail 和 Docker 参数与失效拒绝。未覆盖完整模型委派、真实隔离环境或 Windows 实测。

### Plan Change Log

- Step06 在原 draft 补齐基线、任务、验收与验证，保留 ticket 和 status。`uv` 不可用，按宿主提供的 Step06 契约手工执行。

## 宿主验证结果

- `python -m pytest -q -p no:cacheprovider --basetemp=.heagent/tmp/g7-multi-project/90.3/pytest tests/test_shell_project_workspace.py`：首轮 26 passed，复审后 38 passed。
- Ruff check、Ruff format、`mypy src`（257 个源文件）和 Bandit 目标文件均通过。
- 反证：旧版 `sandbox_launch_workspace()` 会在独立会话目录存在时跳过已失效项目根，新版先调用 `validated_runtime_workspace_root()`，项目删除或替换为普通文件时拒绝，测试覆盖四种执行路径。
- 首次宿主命令因证据目录未创建退出 2，创建目录后重跑通过。首轮全量 6903 通过，复审后 6915 通过。

### 宿主验收与收口审查

计划命令 38 通过。首次反证过滤器未命中，改为旧 process 模块后捕获删除和替换两例错误启动，复原通过。首审补 Docker 和 Firejail 映射及 12 例替身测试，复审更新记录。Ruff、格式、mypy 和 Bandit 通过，全量 6915 通过、73 跳过、31 未选、1 预期失败。真实后端、Windows 及完整模型委派待验证。
