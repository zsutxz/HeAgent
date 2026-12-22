---
title: "E91-S01 · 核对手机项目切换与收发清单"
ticket: 1
status: built
baseline_revision: 1dd70a15be9a5e2f686bc72ac8e38d971347c7b9
---

# E91-S01 · 核对手机项目切换与收发清单

91.1 是 E91 唯一入口，after 为空。仅细化 [客户端清单](../../../client-checklist.md) 的 E91 小节，保留 E93。客户端工程与 Android 联调不在范围内。

## Tasks & Acceptance

<frozen-after-approval>

1. 对照项目列表、提交、受理、错误与事件协议，逐项列出展示项目、处理失效、隔离对话和草稿、匹配回执、投递迟到回复、显示拒绝原因六项操作。
2. 为 AC01（R01、R04–R06）列出选择、切换时序、回执与草稿版本检查，为 AC02（R07、R11）和 AC03（R02、R03、R08）列出执行隔离及失效重选步骤，区分客户端观察与服务端取证。
3. 为 AC05（R11–R13）说明项目、全局和同时满额时的提示、新增运行数及用户重发行为。

</frozen-after-approval>

## Verification

宿主从仓库根目录执行，按上述条目核对清单与协议，将结果记入 progress.md。

```sh
set -eu
base=1dd70a15be9a5e2f686bc72ac8e38d971347c7b9
file=docs/g7-multi-project/client-checklist.md
git -c safe.directory=/workspace diff --check "$base" -- "$file"
section=$(sed -n '/^## E91 /,/^## E93 /p' "$file")
printf '%s\n' "$section"
test "$(printf '%s\n' "$section" | grep -Fc -- '- [ ] **')" -eq 6
for item in AC01 AC02 AC03 AC05 run_conflict total_inflight_limit 重选 草稿版本 手动重发; do
  printf '%s\n' "$section" | grep -Fq "$item"
done
printf "%s\n" "$section" | grep -F "匹配受理回执" | grep -F "每条提交连接一次只等一个业务响应" | grep -F "只清除原对话中版本未变的草稿" | grep -Fq "停用旧连接，不自动重发"
printf "%s\n" "$section" | grep -F "显示拒绝原因" | grep -F "不排队，不新增运行" | grep -Fq "仅在用户点击重发时"
before=$(git -c safe.directory=/workspace show "$base:$file" | sed -n '/^## E93 /,$p' | sha256sum)
test "$before" = "$(sed -n '/^## E93 /,$p' "$file" | sha256sum)"
```

## Implementation Notes

### Code Map

- `docs/g7-multi-project/client-checklist.md` 的 E91 六项操作与四组自测。
- `docs/architecture/websocket.md` 和 `docs/architecture/network.md` 提供协议依据。

### Design Notes

按 brief 与架构约束，以本地原会话关联受理回执，按运行 ID 核对服务端记录。

### Plan Change Log

初稿按 91.1 的写入范围和验收条件建立。

协议核对后按 PRD 调整 AC 对应的需求编号，补入旧连接回执、受理后失效和双重满额的自测判据。范围不变。

### 实现与自查结论

已在 E91 六项操作下补齐四组自测。对照 G7-ADR-001 至 005、WebSocket 帧定义和 PRD 核查，清单区分了未确认、明确拒绝和受理后执行失败，覆盖本票 11 项需求。文档自查未发现 Critical 问题。未执行 Android 联调，正式验证与收口由宿主记录。

宿主复验通过。六项操作与四组自测齐全，E93 哈希未变。首次变体范围过宽，修正为仅在 E91 去掉 total_inflight_limit 后退出 1，原文退出 0。独立审查 R1、R2 通过。
