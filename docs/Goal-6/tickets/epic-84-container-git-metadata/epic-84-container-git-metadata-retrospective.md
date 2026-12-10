---
type: epic-retrospective
code: E84
epic: epic-84-container-git-metadata
date: 2026-12-10
---

# E84 回顾 · P1 容器内 .git 危险元数据只读挂载（+ 源文档计数订正）

## 做了什么

五条 entry 把「容器内改不动宿主 git 会执行什么」这件事从候选方案落成机制：白名单 8 项（`config` /
`config.worktree` / `hooks` / `info` / `commondir` / `worktrees/*/{config.worktree,gitdir,commondir}`）以 `:ro`
覆盖挂载注入，清单单处决定（`_git_metadata_mounts`），`build_run_argv` 与 MCP stdio 容器复用同一函数，顺序钉在
workspace 挂载之后、IMAGE 之前；顺带把源文档「八条 / S×3·M×4·L×1」订正为「7 条 / S=3·M=2·M–L=1·L=1」。

## 数字

- 提交：`68519b5a`（84.1）、`e129037b`（84.2）、`50cbb79e`（84.3）、`eb333dfc`（84.4）、`f51cc28c`（84.5）。
- 判据基线（三审后实测）：`tests/test_sandbox_docker.py` 62、`tests/test_mcp_stdio_sandbox.py` 20、
  `tests/test_sandbox_git_metadata_probe.py` 12（新增）、`tests/test_sandbox_docker_integration.py` 8（容器内 deselected）。
- 两次 Step 06 重切：84.3 的 `write_set` 补 stdio 测试文件、84.4 的 `verify` 补 `-m integration`（防「8 deselected + exit 0」假绿）。

## 三审记录

| 镜头 | 结论 | 发现计数 | 落改去向 | 未闭合 |
| --- | --- | --- | --- | --- |
| 镜头一 · 规格对账（`bmad-code-review`） | 有条件的通过（R1 / R2 / R4 已交付，R3 真容器凭证属出 goal 三类） | 4（High 2 / Medium 2） | F1 新增离线判据文件；F2 出 goal 三类（A91 + brief 延期项）；F13 文档与 plan 数字订正；F17 补宿主前提 skip | 1（F2 凭证） |
| 镜头二 · 不变量与守卫反脆弱 | 有条件的通过（两处守卫原无牙，本轮补齐；5 条注入反证全部判红） | 9（Medium 5 / Low 4） | F5 加 WARNING + 判据；F7 新增判据 26i；F8 去恒真断言 + 26h；F9 平台无关注入；F10 `is_dir` 前置；F11 / F12 追加 `E84-S06`；F6 文档第 ② 条；F3 台账 A89 | 1（F3 / F11 / F12 的机制面） |
| 镜头三 · 三镜头对抗（`code_review`） | 不通过（F3 / F4 属规格层缺陷 ⇒ 收口被阻断） | 15（High 2 / Medium 5 / Low 7 / Info 1） | F3 / F4 追加 `E84-S06` / `E84-S07`；F14 / F15 / F16 已落改；F13 已落改 | 2（F3 / F4） |

- **注入反证实跑（本轮）**：5 条全部判红后复原 —— ① git 片段搬到 IMAGE 之后 ② 白名单多列 `objects`
  ③ 追加整目录 `-v <ws>/.git:/workspace/.git:ro` ④ 去掉跳过条目的 WARNING ⑤ `problems` 恒返回 `[]`。
  脚本 `.heagent/tmp/e84-injections.py`（gitignored，可重跑：注入 → pytest → 复原 → 计数）。
- **未闭合合计（去重后）= 2**：F3（rename / 替换绕过 + 覆盖面）与 F4（缺失项可自建）。两者由同 epic 追加的
  `E84-S06` / `E84-S07` 收；交付后本表「未闭合」两列改 0，本 epic 才算收口。

## 教训

1. **「按文件 ro 覆盖」不是隔离口径，只是「就地写」的封锁**：`.git` 目录本身仍可改名 / 替换 ⇒ 机制描述必须写清
   「锁的是哪一层」，否则文档比实现更乐观（本轮先把文档收窄，再排期机制强化）。
2. **判据内核住 integration 文件 = 常驻门禁零覆盖**：纯文本判据函数（`_probe_*`）明明可以离线跑，却因为
   `pytestmark = integration` 与 `addopts` 排除而从不执行——把解析逻辑改成恒绿也没人发现。判据函数与它的
   「真环境驱动用例」必须分文件。
3. **恒真断言比没有断言更糟**：`"\" not in tmp_path.as_posix()` 与「不带 `:ro` 的整目录字面」两条永不可能命中，
   读起来像有守卫。写断言时先问「什么实现会让它红」。
4. **空 catch 就是静默关掉安全控制**：`except OSError: continue` 让「本该挂却挂不上」与正常态在 argv 上逐字节相同，
   事后没有任何对账面。安全面的 fail-soft 必须留 WARNING。
5. **`tickets.py` 的 epic 级 `after` 一律等「该 epic 置 done」**：跨 epic 依赖想表达成 entry 级引用会让
   `undeclared_after` 红，硬把它写成 epic 门又会把链锁死到 Step 08。结论 = 跨 epic 依赖用 epic 门 + 在 epic 收口时
   写 `status: done`（本 epic 收口时按此处置）。
