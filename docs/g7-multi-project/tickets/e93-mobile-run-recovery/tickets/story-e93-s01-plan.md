---
title: "E93-S01 · 核对手机断线恢复清单"
ticket: 1
status: built
baseline_revision: edecdce48e7eee681aedfac2adfd4e1d2e925dba
risk: low
route: oneshot
route_source: auto
created: '2026-12-22'
---

# E93-S01 · 核对手机断线恢复清单

## Tasks & Acceptance

<frozen-after-approval>

仅细化 `docs/g7-multi-project/client-checklist.md` 的 E93。核对接口后保留四项操作，为 AC08 至 AC11 分列自测步骤和预期结果。无需访问客户端工程或 Android 联调。服务端证据由 HeAgent 核验。

1. 保存恢复位置（R16）。受理后切换项目或重启，仍按原项目、会话、运行 ID 和连续游标恢复，A 离线完成不串入 B（AC10）。
2. 处理确认前断线（R18）。分别模拟已受理与未受理，无法唯一关联时保留原消息并提示待确认，不按文本猜测，不自动重发（AC08）。
3. 重连先查后订（R16、R17）。反复断线、重复投递并重启时，按已处理位置续订，按运行与事件序号去重，进度及回答各显示一次（AC09）。
4. 处理缺口和终态（R17、R18）。过期或缺失时回查并说明缺口，区分断网、失败、取消和待确认（AC11）。回看与恢复新增提交、运行和额外模型调用均为零，仅用户明确重发可新建运行。

</frozen-after-approval>

## Verification

宿主从仓库根目录逐条执行。确认无空白错误、E93 之前无变化、四项操作与四行自测齐全。逐行对照 PRD、协议和上述验收条件，核对游标、去重、缺口与重发边界。

```sh
git -c safe.directory=/workspace diff --check edecdce48e7eee681aedfac2adfd4e1d2e925dba -- docs/g7-multi-project/client-checklist.md
git -c safe.directory=/workspace diff edecdce48e7eee681aedfac2adfd4e1d2e925dba -- docs/g7-multi-project/client-checklist.md
grep -nE '^\| AC(08|09|10|11) ' docs/g7-multi-project/prd-multi-project/prd-multi-project.md
grep -nE 'last_event_id|resync_required|GET /api/runs/\{run_id\}' docs/architecture/websocket.md docs/architecture/network.md
sed -n '/^## E93 /,$p' docs/g7-multi-project/client-checklist.md
```

宿主复跑以上五项，基线差异仅涉及 E93，空白检查通过，PRD 四行与接口、清单逐项一致。

## Implementation Notes

单条低风险文档变更，直接在现有清单内补齐操作与自测。

### Code Map

- `docs/g7-multi-project/client-checklist.md` 仅改 E93，沿用 E91 的发送记录和原对话映射。
- `src/heagent/network/ws_protocol.py` 的 `WsAckFrame`、`WsRunEntry`、`WsEventFrame` 及 `ws_server.py` 的 `_parse_cursor` 定义关联字段和游标。`http_protocol.py` 的 `RunDetailResponse`、`RunStatus` 定义详情和终态。

### Design Notes

按 G7-ADR-008、009，将消息落盘与连续游标推进分开检查。运行列表缺少请求关联键，不能据此认领未知运行。过期游标无法补齐事件时改查原运行详情，保留缺口提示。

### Plan Change Log

冻结段未变更。

### 实现评审结论

自审已逐项对照 R16 至 R18 和 AC08 至 AC11，覆盖落盘后游标尚未更新就重启、跨项目离线完成、过期后仍在运行及查无记录。未发现阻断项。仅核对文档与接口，未执行客户端或服务端联调。宿主负责复跑、状态与收口。

### Entry 收口审查

2026-12-22 宿主委派只读收口审查。R1 规格对账 PASS，R2 守卫有牙检查 PASS。四项操作、AC08 至 AC11、自测计数、游标和禁止自动重发边界均有可核验判据。纯文档 entry 没有可执行守卫，反证注入记为 N/A。发现 OBS-01、OBS-02 均为 INFO，不阻断收口。客户端与服务端联调证据不属于本 entry 的交付范围。

OBS-01 指基线尚未包含新计划，冻结段以首次提交为准。OBS-02 指文档审查不能证明手机运行效果。本条只改文档，变更风险低，恢复行为仍按高风险审查。
