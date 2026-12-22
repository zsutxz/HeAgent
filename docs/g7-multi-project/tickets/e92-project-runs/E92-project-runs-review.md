---
review_loop_iteration: 1
---
# E92 评审
## 范围
9396ef95..e20bf25e，92.1 与 92.2，R14/R15、ADR-007、AC06/07。bmad-code-review、功能不变量复核、code_review。
## 镜头一 · 规格对账
列表缺状态、读后替换夹具各中，示例对应数据集低。
## 镜头二 · 不变量与守卫反脆弱
与 R3 共同命中提交区间缺失，按高处理。反证待执行。
## 镜头三 · 三镜头对抗
runs_cmd.py:336、vcs_state.py:94 高，起点缺失时 HEAD..HEAD 不足以证明零提交。其余见落改清单。
## 落改清单
以下行号指回修后 runs_cmd.py 或 test_runs_cmd.py。原快照的读取异常继续逐份处理。查询没有网络请求、自动重试或任务取消操作。

|发现|严重度与去向|复验依据|
|---|---|---|
|F01 R2/R3 零提交误报|高，已落改 `_show_commits`:352，显式空列表且非空运行起点匹配基线才报无|test_show_empty_commits|
|F02 缺目标丢回答、F03 无关旧结果损坏|中，已落改 :220–267，严格要求 ID 与项目，仅校验展示所需数据|test_history_legacy_fields|
|F04 全坏档提示|中，核对后排除。无法确认归属时不提示文件存在，:332 空提示指无可列记录。可归属残缺档按 F02 与 A 处理|test_recent_empty_project、test_history_legacy_fields|
|F05 读取无关文件|中，已落改 :288，枚举后先按 stem 过滤|test_show_prefilters_stem|
|F06 本地与偏移混排|中，已落改 :315，无偏移按查询机器本地解释，迁移时无法复原原时区|test_recent_mixes_local_and_offset_times|
|F07 纯日期补午夜|低，已落改 :312，缺时刻不排名|test_recent_skips_date_only|
|F08 布尔值变文件数|低，已落改 :390，非负且非布尔整数才展示|test_show_dirty_files|
|F09 R1/R3 打开文件替换、F10 组合缺失|中、低，已落改测试 :690，读取后关流，列表与详情各测两种打开方式。仅 Linux 实测，未宣称 Windows 通过|test_history_rejects_replacement_after_read|
|F11 真实 B-7 下零调用|低，已落改测试 :532，异项目记录与探针同场|test_recent_and_show_without_execution|
|F12 列表失败可能误过|低，已落改测试 :483，核对退出码及五条顺序|test_show_after_restart_reads_sixth_run_and_isolates_projects|
|A R1 缺状态|中，已落改 :338，时间可靠时显示未知并参与排序|test_recent_missing_status_still_counts_toward_limit|
|B R1 示例数据集|低，已落改 92.2 Verification，AC06 第六条与 B-7、AC07 失败和残缺分场景|测试 :483、532|

### 宿主实跑

|命令|观察|
|---|---|
|`PYTHONPATH=src python .heagent/tmp/g7-multi-project/92.2/auto-e20bf25e/red.py`|仅进程内把摘要 `>` 变 `>=`，80 字符错误截断，1 红 2 绿。恢复后下行全绿|
|`PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/cli/test_runs_cmd.py tests/test_architecture_contracts.py --tb=short`|128 通过，含上述全部用例|
|`PYTHONPATH=src python -m pytest -q -p no:cacheprovider --tb=short`|7000 通过、73 跳过、31 未选、1 预期失败、1 弃用警告|
|92.2 Verification 的 Ruff、格式、mypy、Bandit 命令|全部退出 0，mypy 257 文件|

## 结论
R1 三项、R2 一项、R3 十二项均已处置，F01、F09 共同命中，去重十四项。独立复核通过，未闭合 0。
