---
title: "E94-S02 · 技能候选、多行输入与图片收发"
ticket: 2
baseline_revision: f246811347330312e919afc87e83e30b806082f9
risk: medium
status: done
---

# E94-S02 · 技能候选、多行输入与图片收发

## Tasks & Acceptance

在 `tests/test_chat_input.py` 编写用例，在 `cli/slash.py` 和 `cli/chat_input.py` 实现交互，接入 `cli/interactive.py`。

1. 给定磁盘技能与命令，输入 / 时分层展示，输入非连续字符时显示匹配项，Tab 可补全并保留原命令。
2. 给定交互终端，换行或粘贴多行后按 Enter，作为一个提示词提交。粘贴剪贴板图片后可编辑本地引用。
3. 给定 CLI WS 旁路，显式发送工作区图片时客户端能还原图片，越界、过大、无通道时给出提示。

## Verification

`python -m pytest -q tests/test_chat_input.py tests/test_slash.py tests/test_cli_run_prompt.py tests/network/test_cli_event_hub.py`

## Review & Acceptance

磁盘技能用临时 SkillStore 验证，保留原名，增加冒号别名。修复组合方向键残留字符与命令历史导航冲突。Linux 伪终端验证中文多行粘贴。真实回环 WS 客户端按序重组跨帧图片并比对字节。剪贴板读取使用替身，未实测各平台图形剪贴板或手机渲染。图片引用是本地路径，未增加模型视觉接口。

2026-12-23 联合回归 309 项通过。Ruff 检查变更 Python 文件通过，mypy 检查三个 CLI 模块通过。

```sh
python -m pytest -q tests/test_chat_input.py tests/test_slash.py tests/test_cli_run_prompt.py tests/network/test_cli_event_hub.py tests/network/test_cli_ws_e2e.py tests/test_architecture_contracts.py tests/test_cli.py tests/test_context_rules.py tests/test_cli_http_lifecycle.py tests/test_patch_targets_resolve.py tests/network/test_terminal_recovery.py
```

2026-12-24 格式门禁恢复。仅调整 slash.py 空行和切片空白，忽略空白后差异为空。单条复审通过。上列两组命令分别 83、336 项通过，全库 Ruff 检查与 641 文件格式检查通过。

2026-12-24 追加复验。清除提交身份后 Git 归属两项通过，注释一致性仍失败。剪贴板工具的参数由平台分支固定，剪贴板内容只从输出读取。该调用同一行补齐 B603 及理由，调用语义未变。两项 Git 归属与三项安全标记检查共 5 通过，上述两组回归分别 83、336 通过，单条复审通过。
