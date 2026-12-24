---
title: 'E94-S04 · 修复交互输入保真与提交回归'
ticket: 4
created: '2026-12-24'
status: built
baseline_revision: 873168fade111623a90dfe2a054ae9ebc130fa32
risk: medium
review_loop_iteration: 3
---

<frozen-after-approval>

## Intent

按 R19、R20 和 AC12、AC13 修复编辑丢字、光标和历史回归，验证建议只用于下一次输入，异常收回监听，连续发送图片可逐轮还原。

## Boundaries & Constraints

- Always 沿用 S03、ADR010/011 的 SlashRegistry、本地预测、CLI WS 与现有取消顺序。
- Never 自动发送、额外调用模型、改协议或改变非交互路径。
- 仅改下列 Code Map 五文件及本计划，串行处理 94.4。

## I/O & Edge-Case Matrix

|输入或异常|可观察结果|
|---|---|
|历史 /hex 退格、Tab，精确 /help 上键|补成 /help，能回看历史|
|ab 左移 Tab X，a Esc b，括号粘贴带连接符文本|aXb、ab、原文|
|成功后 Tab 编辑、空回车、直接输入或命令|仅明确采纳后提交编辑结果，无额外请求|
|失败、中断、清空或意外异常|无旧建议或遗留监听，保持取消语义|
|同一连接先后发 PNG、JPEG，含 1 MiB|独立轮次、帧数与字节准确，单帧不超限|
|越界、类型错误、超限或无通道|逐项提示，未发布图片|

</frozen-after-approval>

## Code Map

- `src/heagent/cli/chat_input.py` 的 terminal_input 调用 edit，`tests/test_chat_input.py` 已用按键序列覆盖基本补全、多行及预览，缺历史编辑、Esc 和连接符。图片命令经 SlashRegistry.dispatch 测提示。
- `src/heagent/cli/interactive.py` 的交互循环串接输入、命令与 run_stream。通过输入和模型边界核对跨轮提交。`tests/test_cli_run_prompt.py` 已覆盖父取消与正常收尾，缺意外异常的任务回收。
- `tests/network/test_cli_ws_e2e.py` 通过 send_image 和真实 WS 接收，原单轮收帧依赖生产缓冲，缺独立边界证据。

## Tasks & Acceptance

- [x] 首条路径从历史退格到 Tab 再提交。
- [x] 精确命令回看、行中 Tab、Esc 和 Unicode 粘贴分别回归。
- [x] 预览采纳编辑、跨轮清除和调用计数。
- [x] 异常退出回收监听并复验取消顺序。
- [x] 逐项提示与 WS 连续两轮边界还原。

## Design Notes

编辑后离开历史浏览，保留多候选切换与非连续匹配。沿用默认订阅队列，独立核算图像帧数。

## Implementation Notes
两轮修复后通过单条审查。历史退格索引复位移除时测试判红，恢复后转绿。终端已识别控制序列仍按控制键解释。

首条路径从历史取回 `/hex`，退格得到 `/he` 后退出历史浏览，Tab 补全并回车提交 `/help`。唯一精确匹配时上键可回看历史，行中 Tab 保持光标位置，Esc 保留下一个普通字符，括号粘贴保留 U+200C 和 U+200D。

`_run_prompt` 在 `finally` 中取消并等待中断、暂停和恢复监听任务，意外异常继续向上传播。用户取消仍先标记意图再取消运行任务。

交互回归核对模型收到的文本和调用次数。Tab 采纳后可编辑再提交，空回车、命令、失败和中断后旧建议失效，直接输入可替换建议。图片测试逐项核对越界、类型错误、超限和无通道提示。同一 WS 连接连续发送 PNG 和 1 MiB JPEG，两轮运行 ID 不同，分别收到 1 和 86 个文本帧，每帧最多 16,384 字符，各以 `done` 结束，独立解码后逐字节匹配。

首次子会话迭代超限，无法确认逐项先红后绿。宿主随后用原工作区 `src` 对照复验新增测试，6 项失败、18 项通过。失败项为历史退格后无法补全、唯一精确命令拦截上键、行中 Tab 移动光标、Esc 吞掉后键、粘贴丢失连接符和异常退出遗留监听。切回工作树 `src` 后上述 6 项均随回归通过。

## Plan Change Log

按 94.4 票面与追加评审建立草案。

## Review Triage Log

单条复审通过。R1、R2 与原评审 1–5、7–10 已落实，第 6 项保留非连续匹配。首审补 Esc 前缀与大写命令回归，采纳改为固定预期。二审补 O2K 和 [2x，三审确认无阻塞。

## Verification

在工作树根目录执行。

```sh
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider --basetemp=/tmp/loop944pytest'
python -m pytest -q tests/test_chat_input.py tests/test_cli_run_prompt.py tests/test_slash.py tests/network/test_cli_ws_e2e.py tests/network/test_cli_event_hub.py
ruff check --no-cache src/heagent/cli/chat_input.py src/heagent/cli/interactive.py tests/test_chat_input.py tests/test_cli_run_prompt.py tests/network/test_cli_ws_e2e.py
mypy src/heagent/cli/chat_input.py src/heagent/cli/interactive.py
```

宿主在工作树 `src` 上复验，五个测试文件共 95 项通过，Ruff 检查五个变更文件通过，mypy 检查两个源码文件通过。
