---
review_loop_iteration: 1
---
# E90 项目执行隔离与诊断评审

## 范围

快照 `2e0ece80..bd4d17b3`，五份计划与合并变更，R04–R13。按 bmad-code-review、守卫核查、code_review 分组审读。

## 镜头一 · 规格对账

F1 高，http_console.py:699 登记根与首次构建根可能不同。F2 高，:575 会话解析期间删除完成后仍可能受理。F3 中，test_g7_run_routing.py:133 缺少 A 完成后 B 的历史核对。R04–06、R08 见落改复验。

## 镜头二 · 不变量与守卫反脆弱

F4 高，session.py:107,133,224 首次执行目录没有适配 Firejail 的私有 HOME。R07 见落改复验。

## 镜头三 · 三镜头对抗

R09–13 的来源索引、只读查询、拒绝优先级和手动重发有测试。无规则时分隔符计费沿用旧逻辑（loader.py:304），本次只核对实际快照，未承诺改变预算算法。

## 落改清单


- F1 高，已落改 `http_console.py:695–726`。登记根、解析根与运行时根保持一致，`test_http_console_project_run.py` 覆盖首次、构建中、缓存和提交前改向。
- F2 高，已落改 `http_console.py:557,584`。重复删除拒绝，受理前确认会话文件仍在，同文件回归覆盖显式和默认会话。
- F3 中，已落改 `test_g7_run_routing.py:134`。A 完成后重新续聊 B，历史仅含 B。
- F4 高，已落改 `sandbox/session.py:134–146`。已绑定的可用 Firejail 从私有 HOME 起步，模拟挂载并用真实 sh 验证首次写入、子目录保持及降级路径。未实测原生挂载。

## 复验记录

| 检查 | 结果 |
|---|---|
| `PYTHONPATH=src python .heagent/tmp/g7-multi-project/90.4/priority.py` | 交换检查顺序，双满误报全局错误，1 例失败 |
| `python -m pytest -q tests/test_http_console_project_run.py tests/test_ws_project_adapter.py tests/network/test_g7_run_routing.py tests/test_shell_project_workspace.py tests/test_g7_rules_snapshot.py tests/network/test_http_run_service.py` | 退出变异进程后 184 通过，落改后 192 通过 |
| `python -m pytest -q` | 6933 通过、73 跳过、31 未选、1 预期失败 |
| `python -m ruff check src tests scripts examples`、`python -m ruff format --check src tests scripts examples`、`python -m mypy src`、`python -m bandit -r src/ -ll` | 全通过 |

## 结论

R1 三项、R2 一项均已修复，R3 无新增缺陷。复查空目标、项目单满、双满、重发、取消、续订、目录替换、并发删除、禁用及预算省略，已有测试覆盖，不重复列为缺陷。未闭合 0。
