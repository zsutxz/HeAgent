# Goal 7 放行后复审

基线 `50b0c5e3`。按 [验收矩阵](prd-multi-project/prd-multi-project.md) 和 [客户端清单](client-checklist.md) 复核 E90 至 E93。初审发现 AC11 两个 P1，保留原放行记录。复核结果见文末。

## P1 · G7-R1 用户取消后，历史详情仍显示运行中

项目 A 收到首段文本后调用 `cancel_run`。实时记录为 `cancelled`，快照中 `context.status=running` 且 `metadata.cancelled=true`。同一运行 ID 的磁盘详情返回 `live=false, status=running`。如果用户离线错过取消事件，服务重启或记录被淘汰后，客户端无法从详情确认取消结果。

[取消写入](../../src/heagent/agent/cancel_runtime.py#L65) 保存了取消标记。[历史详情](../../src/heagent/cli/run_history.py#L271) 只映射引擎状态。建议在读取未完成快照时识别明确的用户取消标记，保留已有可信终态。验收时同时验证无标记的中断快照仍保持未确认。

## P1 · G7-R2 超时终态无法从磁盘恢复

项目 A 输出首段后等待，触发 1 秒请求时限。实时记录为 `timed_out`，快照为 `running`，没有用户取消标记。磁盘详情仍返回 `live=false, status=running`。[服务层](../../src/heagent/network/http_server/service.py#L458) 在执行器被取消后才确认超时。仅修改取消标记的读法无法恢复超时原因。

建议持久化服务层确认的超时终态及原因。验收时分别覆盖请求、空闲和工具超时，确保用户取消、服务关停和普通中断可区分。不要从无标记的 `running` 推断超时。

## 复现和回归

两项均使用 `tests/network/test_g7_run_routing.py` 的 `live` 夹具，在临时项目中运行真实 WebSocket 服务和测试模型。复现步骤如下。

1. 取消用例沿用默认配置。超时用例在提交前将测试服务的 `request_timeout` 设为 1 秒。
2. 使用 `_submit(client, a, 'task-A')`，订阅返回的运行 ID，收到 `A-start|` 后保持 `provider.advance` 未设置。
3. 分别调用 `await stack.service.cancel_run(rid)` 和 `await _wait_terminal(stack.service, rid)`，确认实时状态。
4. 用 `load_run_detail(tmp_path / 'A', rid)` 直接调用 HTTP 的磁盘详情来源，断言 `detail.status == record.status`。两个断言均失败。该步骤模拟内存未命中的读取路径，未重启服务进程。
5. 修复后追加内存淘汰和重启后的 HTTP 端点回归，核对原 ID、终态和原因，并确认查询未新增运行或模型调用。

现有测试共 323 项通过。第一组为 `2e0ece80..c488e660` 改动的七个测试文件和 `tests/network/test_multi_project_live.py`，共 281 项。第二组为 `tests/network/` 下的 `test_run_detail_endpoint.py`、`test_ws_project_admission.py` 和 `test_http_console_projects.py`，共 42 项。上述两个复现断言单独执行。未执行全量、Android、Windows 或真实沙箱验收。

## E94 复核

G7-R1 与 G7-R2 已由 94.1 实现并通过[三审与补充回归](tickets/e94-terminal-recovery/E94-terminal-recovery-review.md)。取消与三类超时的原 ID、原因、重复 GET 和维护后状态均已验证。
