# ============================================================
# researchskill 每日定时任务包装脚本（无人值守 headless，经 Claude Code）
# 2026-12-05 起日常调度迁到 heagent cron（researchclaude 09:10 / researchskill 10:10，见 .heagent/cron/jobs.json），
# 本脚本降级为**手工兜底**：直接 `powershell -File scripts\<本文件>` 可手工补跑一轮。
# 2026-10-26 自 codex exec 移植到 claude.cmd；技能本体在 .claude/skills/researchskill/（仓库项目级）
# 日志：news\runs\researchskill-last-run.log
# ============================================================
$ErrorActionPreference = 'Continue'
# 让 PowerShell 按 UTF-8 解析原生命令(claude.cmd)的中文输出，避免日志乱码
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
# 仓库根从脚本位置推导（scripts\ 的上一级），不再写死宿主绝对路径
Set-Location (Split-Path -Parent $PSScriptRoot)

$runDir = 'news\runs'
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
$log = Join-Path $runDir 'researchskill-last-run.log'
"=== run start ===" | Out-File -FilePath $log -Encoding utf8

$prompt = @"
使用 researchskill 技能（.claude/skills/researchskill/SKILL.md），从 GitHub 读取一个使用最广或 star 最多的 agent skill 对象，提取其核心观点与价值（其他事项附后），按该技能流程把案例卡（以核心观点与价值开篇，深度分析用长场景承载）写入 news/researchskill/<对象名>.md，并基于 news/researchskill/ 全部案例更新 news/researchskill/report.md 报告——报告只保留从各 skill 获取的核心价值（重复的整理合并）与检查点，保持结论简洁；研究过程与历史记录外置更新到 news/researchskill/log.md。研究时执行传播与接收面采样（star 增速分页抽样、contributors/commit 频次、HN/Reddit/博客正反讨论、issues 负面证据），结论标注 [文本]/〔传播〕/〔推断〕层级；材料优先读本机已装插件缓存。这是无人值守的定时任务(headless)，禁止停下来询问用户、禁止等待选择，必须一路执行到底。

联网回退链：优先 WebSearch / web_reader；若报错或被拦，改用 curl 直拉官方来源（如 GitHub raw 文件）；若联网工具整体不可用，则只更新检查日期并在来源说明如实记录"今日因网络受限未更新"，绝不编造来源或结论。

引用来源一律附 URL 与访问日期；无法访问的来源如实报告。
"@

# 不写死 claude.cmd 的宿主绝对路径：从 PATH 里找（换机器 / 换用户 / nvm 版本切换都自动适配）
$claude = (Get-Command claude.cmd -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1).Source
if (-not $claude) {
    Add-Content -Path $log -Value "=== run aborted: PATH 里没有 claude.cmd（检查 npm 全局 bin 是否在 PATH） ==="
    exit 1
}
& $claude -p $prompt --dangerously-skip-permissions --verbose *>&1 |
    Out-File -FilePath $log -Encoding utf8 -Append

Add-Content -Path $log -Value "`n=== run end, claude exit=$LASTEXITCODE ==="
