---
type: epic-review
code: E84
epic: epic-84-container-git-metadata
review_loop_iteration: 1
date: 2026-12-10
---

# E84 收口三审 · P1 容器内 .git 危险元数据只读挂载（+ 源文档计数订正）

## 范围

- **改动面**：提交区间 `68519b5a^..d7f1d59a`（84.1–84.5 五条 entry + 交接块）。源码三处
  `src/heagent/tools/sandbox/docker.py`（`_GIT_METADATA_WHITELIST` / `_git_metadata_mounts` / `build_run_argv` 接线）、
  `src/heagent/tools/mcp/stdio_sandbox.py`（复用同一函数）；测试四处 `tests/test_sandbox_docker.py`（判据 26/26b–26i、27/27b）、
  `tests/test_mcp_stdio_sandbox.py`、`tests/test_sandbox_docker_integration.py`、本轮新增 `tests/test_sandbox_git_metadata_probe.py`；
  文档 `docs/sandbox.md`、`docs/frame/tools.md`、`todo/solutions/T-20261130-5_外部参考借鉴清单.md`。
- **判据来源**：epic 文件 R1–R6 与 `Done when`、五份 plan 的 `<frozen-after-approval>` 与 `## Verification`、
  `architecture-sandcastle-adoption.md` 的 AD-84-1 / AD-84-2 与 INV-1 / INV-5。
- **本轮技能名**：镜头一 = `bmad-code-review`（规格与契约轴）；镜头二 = 子会话不变量扫描 + 宿主串行注入反证；
  镜头三 = `code_review`（对抗 / 边界追踪 / 验证缺口）。
- **执行形态**：三镜头 `task_parallel` 在本 epic 的已提交快照上**只读**并行审读（不落盘、不跑门禁），宿主收齐三份清单后
  合并去重、串行复核与落改。

**实跑命令表（宿主亲自执行）**

| 命令 | 结果 |
| --- | --- |
| `pytest tests/test_sandbox_docker.py -q` | 62 passed（改动前 60；+26h 盘符形态 / +26i 文档↔代码白名单） |
| `pytest tests/test_mcp_stdio_sandbox.py -q` | 20 passed |
| `pytest tests/test_sandbox_git_metadata_probe.py -q` | 12 passed（**本轮新增**，非 integration） |
| `pytest tests/test_sandbox_docker_integration.py -q` | 8 deselected（容器沙箱无 docker CLI） |
| `pytest tests/test_docs_links.py -q` | 5 passed |
| `pytest tests/test_deferred_ledger.py tests/test_deferred_id_registry.py -q` | 16 passed |
| `tickets.py status docs/Goal-6` | `counts {total: 18, review: 5, planned: 13}`、`problems` 空、四项检查空 |
| `ruff check src tests scripts` / `mypy src` / `mkdocs build --strict` | All checks passed / Success（248 files） / exit 0（0 warning） |

## 镜头一 · 规格对账

| Requirement | 结论 | 支撑 | 缺口 |
| --- | --- | --- | --- |
| R1 白名单 8 项 ro 覆盖、不存在则跳过、不造文件 | 已交付 | `docker.py:173-183` 字面 + `:191-241` 纯函数；判据 26/26b–26g | 机制面「只锁就地写」的边界原未成文 ⇒ F3 / F4 |
| R2 argv 顺序不回退、非 git 不产生空 spec、stdio 同源 | 已交付 | 判据 27 / 27b + stdio 同源 / 哨兵；26h 补盘符形态 | 原 26e 含两条恒真断言 ⇒ F8 |
| R3 真容器判据 + 缺 docker 显性 skip | **部分** | 用例 `test_real_git_metadata_mounts_are_read_only` 就绪，容器内只取到 `1 skipped` | 判据内核常驻门禁零覆盖 ⇒ F1；`1 passed` 无宿主凭证 ⇒ F2 |
| R4 计数订正三处一致 | 已交付 | 源文档 `:12` / `:46` / `:154`；`八条` / `M×4` 0 命中；不改面零 hunk | 分隔符三种写法（R4 未要求逐字，接受） |
| R5 deny-by-default（2026-12-10 重切） | 未交付（本轮排期） | 追加 entry `E84-S06` / `E84-S07` | 见 F3 / F4 / F11 / F12 |
| R6 判据（同上） | 未交付（本轮排期） | 同上 | — |

逐 entry：84.1 可判定（`grep -c "7 条采纳项"` = 2 复核为真）；84.2 可判定（58 = 56 函数 + 1 个三参 parametrize）；
84.3 可判定（80 = docker 60 + stdio 20，静态收集数逐项相符；plan 原记的「63 ⇒ +17」与收集数不符 ⇒ F13 已订正）；
84.4 可判定但**无通过凭证**（`-m integration` 已补，不再是 8 deselected 假绿）；84.5 可判定（两条 grep 复核为真，
74 passed 与 mkdocs strict 由本轮实跑重现）。

## 镜头二 · 不变量与守卫反脆弱

不变量表（守卫位置 → 是否有牙）：

| 不变量 | 守卫 | 有牙？ |
| --- | --- | --- |
| 白名单本体 8 项字面 | 判据 26f | 有（多列 `objects` / 漏 `commondir` 都红） |
| 清单 = 白名单 ∩ 存在，容器段固定 | 判据 26 / 26c | 有 |
| 不存在则跳过、不 mkdir / touch | 判据 26 的集合相等 + `exists()` 双断言 | 有 |
| 无 `.git` / `None` ⇒ `[]` 且不告警 | 判据 26b | 有 |
| 单条 `OSError` 只跳过自己 | 判据 26g（本轮改为平台无关注入） | 有（原实现依赖 ENAMETOOLONG ⇒ F9） |
| 安全面降级留痕 | **原无**（空 catch） | 本轮补：判据 26g 断言 WARNING 含被跳过的相对路径 |
| `.git` 是文件 ⇒ `[]` + 一条 INFO | 判据 26d | 有 |
| spec 形态：恰好一个 `:ro`、无整目录项 | 判据 26e / 26h | 26e 原有两条恒真断言 ⇒ F8 已修；26h 补盘符形态 |
| 顺序：`-v` 与硬化旗标都在 IMAGE 前、workspace 先于 git 片段 | 判据 27 / 27b + stdio 同形 | 有 |
| stdio 复用同一清单 | 判据（集合相等）+ `is` + 哨兵 | 有（`is` 单向脆 ⇒ F14 已注释写实） |
| 真容器：只读面生效且 git 仍可用 | integration 用例（宿主） | **默认门禁跑不到** ⇒ F1 / F2 |
| 文档白名单 ↔ 代码白名单 | **原无** | 本轮补判据 26i |

发现（严重度 / 位置 / 问题 → 去向见「落改清单」）：

- **F3（High，三镜头共同命中）** `docker.py` 的 ro 覆盖只锁「已存在路径的就地写」，`.git` 目录本身不是 mountpoint
  ⇒ 容器可 `mv .git .git-old && cp -r .git-old .git` 重建同名目录再塞 hook，宿主下次 `git commit` 仍执行它；
  同族还有 `.git` 为文件（worktree / submodule）零覆盖、`core.hooksPath` 指向 workspace 内目录、`.git/modules/*` 缺项。
  87 处文档却写「这条路被堵住」。
- **F4（High）** 白名单项在宿主**不存在**时被跳过 ⇒ 容器可经 rw 的 workspace 自建 `.git/hooks`（84.5 审查遗留 F1）。
- **F1（High，两镜头命中）** `_probe_segment` / `_probe_rcs` / `_git_metadata_probe_problems` 约 60 行判据逻辑只被
  integration 用例调用，而 `pytestmark = integration` + `addopts` 排除 ⇒ 常驻门禁零执行；把 `problems` 改成恒 `[]`
  也全绿。
- **F2（High）** epic `Done when` 第一条（宿主 `1 passed`）零凭证，且没有「谁跑 / 何时跑 / 记在哪」的落点。
- **F5（Medium，两镜头命中）** `except OSError: continue` 无任何日志 ⇒ 安全控制静默降级为「零挂载」，
  argv 与正常态逐字节相同（违反 framework §8.4「空 catch 具名」）。
- **F6（Medium）** `.git` 是文件时零保护，两处文档未写这个例外。
- **F7（Medium）** 文档清单与代码白名单没有判据兜底，加第 9 项时文档静默漂移。
- **F8（Medium）** 判据 26e 两条恒真断言：`"\" not in spec`（`tmp_path.as_posix()` 恒不含反斜杠）、
  `f"{base}/.git:/workspace/.git" not in specs`（所有 spec 恒以 `:ro` 收尾）。
- **F9（Medium）** 判据 26g 用 5000 字符名撞 ENAMETOOLONG 触发异常——依赖 POSIX 行为，Windows 上可能空转绿。
- **F10（Low）** `worktrees` 枚举靠异常接住「目录不存在」，绝大多数仓库每次 run 都留一份无意义 DEBUG traceback。
- **F11（Low）** `worktrees/*` 展开无上限（N 个 worktree ⇒ 每条命令 3N 次 `stat`）。
- **F12（Low）** `-v` 形态三坑：宿主路径含 `:` 被 docker 按段切错、源路径在扫描后消失时 docker 会在宿主建目录、
  `.git` / `.git/hooks` 是符号链接时挂载源可能逃出 workspace。
- **F13（Low）** 文档与 plan 的实证数字漂移：`docs/sandbox.md` §3.1 的 argv 形状行未反映新增片段、
  S03 plan「基线 63 ⇒ +17」与收集数不符、S05 plan 的 Plan Change Log 末行重复、stdio 判据重复写死镜像名。
- **F14（Low）** `is` 同一对象判据单向脆（保留同对象 + 调本地副本即可绕过；反向又会错杀模块式委托）。
- **F15（Info）** `_probe_rcs` docstring 说「三段」，实际 `_PROBE_RC_KEYS` 有 4 个 key。

**注入反证（宿主串行执行，本轮实做）**

| # | 注入 | 预期红判据 | 结果 |
| --- | --- | --- | --- |
| 1 | 把 git 片段循环搬到 `argv += [image, …]` 之后 | 判据 27 `max(dash_v) < image_at` | 红（复原后绿） |
| 2 | 白名单元组追加 `objects` | 判据 26f / 26 / 26c | 红 |
| 3 | 纯函数末尾追加整目录项 `-v <ws>/.git:/workspace/.git:ro` | 判据 26e 的 `container_seg != /workspace/.git` + 27b | 红 |
| 4 | `except OSError: continue` 去掉 WARNING（复原 F5 前形态） | 新判据 26g 的 `any(bad in warnings)` | 红（本轮新增守卫的牙） |
| 5 | `problems` 改成恒 `[]` | `tests/test_sandbox_git_metadata_probe.py` 六态 | 红（本轮新增守卫的牙） |

## 镜头三 · 三镜头对抗

12 条对抗发现与 3 条验证缺口的完整清单见三镜头子会话回报，合并去重后落入上表 F1–F15。新增（未与一 / 二重复）的
独有角度：

- **F16（Low）** 只读面把 `git config` / `git remote add` / `git submodule add` 一并打死（都写 `.git/config`），
  文档只列「三条不受影响」，读者会以为其余照旧。
- **F17（Medium）** integration 用例带未声明宿主前提：宿主无 `git` 时是 `FileNotFoundError` 而非可读 skip；
  Linux 宿主属主与容器 `sandbox` uid 不齐时 ③ 段会真红并**报成 INV-5 回归**（环境问题伪装成实现缺陷）。
- **验证缺口 1**：`test_real_git_metadata_mounts_are_read_only` 的整段容器命令（三段 marker、引号、`>>` 签名）**一次都没
  真执行过**，被验证的只有解析逻辑。
- **验证缺口 2**：`scripts/quality_gate.py` 与 `pyproject.toml` 的 `addopts` 都排除 integration ⇒ R3 完全依赖「有人记得在宿主手跑」。

## 落改清单

| 发现 | 严重度 | 去向 |
| --- | --- | --- |
| F1 判据内核零覆盖 | High | **已落改**：新增 `tests/test_sandbox_git_metadata_probe.py`（12 例，非 integration，常驻门禁） |
| F2 真容器凭证缺失 | High | **出 goal 三类（真实联调与证据缺口）**：台账 A91 + `brief.md` 延期项；同时补宿主 `git` 缺失时的显性 skip |
| F3 `.git` 改名 / 替换绕过 + 覆盖面未成文 | High | **① 已落改**：`docs/sandbox.md` §3 与 `docs/frame/tools.md` 收窄为「锁就地写入」+ 六条覆盖面边界（含 `.git` 整个不存在 / 为文件两档）；**② 机制面的裁定留痕**：`E84-S06` / `E84-S07` 曾被追加，实现期证实「整目录 ro + 写路径 rw 放行」不可达（git 在 `.git/` 根写 `index.lock` 等瞬态锁文件 ⇒ 容器内 `git add`/`commit` 必失败；bind mount 无 overlay 语义）⇒ `E84-S07` `dropped`、机制上限转 **台账 A89（`frozen`）**，属**出 goal 三类之「待用户裁决」**（是否引入 overlayfs / FUSE 换 rename 免疫，附恢复条件） |
| F4 缺失项可被容器自建 | High | **已落改（目录型）**：`E84-S06` 交付——`hooks` / `info` 缺失时挂**可写 tmpfs** 占位（容器写入随容器销毁、宿主零改动），判据 26j（正 / 反两例）+ 27c（占位位置）+ 26k（枚举失败留痕）；**文件型剩余**（`config` / `config.worktree` / `commondir` / `worktrees/*/{config.worktree,gitdir,commondir}`）无等价手段 ⇒ 台账 **A90（`active`）** 随 A89 裁定 |
| F5 fail-soft 静默降级 | Medium | **已落改**：`docker.py` 每条跳过打 WARNING（含相对路径与异常）+ 判据 26g 断言留有痕迹 |
| F6 `.git` 为文件零保护未成文 | Medium | **已落改**：覆盖面边界第 ② 条（代码侧维持 INFO，避免 worktree 用户每次 run 都吃 WARNING） |
| F7 文档 ↔ 代码白名单无判据 | Medium | **已落改**：判据 26i（叶名逐项 + `worktrees/*` 展开形态） |
| F8 两条恒真断言 | Medium | **已落改**：26e 改 `:ro` 完整字面 + 抽出盘符形态判据 26h（`E:/demo/ws` 逐字断言） |
| F9 26g 依赖平台 errno | Medium | **已落改**：改用 `Path.exists` 替身注入 `OSError(13)`，平台无关 |
| F10 常态 DEBUG traceback | Low | **已落改**：`is_dir()` 前置判定，异常分支只留给真错（并升 WARNING） |
| F11 枚举无上限 | Low | **已落改**：`_MAX_WORKTREES = 64` + 截断 WARNING，判据 26l（`monkeypatch` 到 2 逐条断言） |
| F12 `-v` 三坑（`:` / 缺源建目录 / symlink 逃逸） | Low | **部分落改**：symlink 逃出 workspace ⇒ 跳过 + WARNING（判据 26m，`_inside_workspace`）；`:` 解析与「缺源建目录」属 `-v` 形态本身，迁移到 `--mount type=bind` 会改 argv 形态与全部判据 ⇒ 随 **A89** 的裁定一并处置（已在 A89 正文列明两坑） |
| F13 文档与 plan 数字漂移 | Low | **已落改**：§3.1 argv 形状行补 git 片段；S03 plan 数字订正；S05 plan 重复行删除；stdio 判据改用 `_spec().image` |
| F14 `is` 判据单向脆 | Low | **已落改**：注释写实适用范围（行为面的牙是哨兵），不删 `is`（它盯的是 `from … import` 绑定形态） |
| F15 docstring「三段」vs 4 key | Info | **已落改**：`_probe_rcs` docstring 说明 `config` 段承载两条写路径 |
| F16 `git config` / `remote add` 被拒未成文 | Low | **已落改**：两处文档补「设计如此」 |
| F17 integration 未声明宿主前提 | Medium | **已落改**：宿主无 `git` ⇒ 显性 skip；uid 对齐前提写进 docstring |

## 结论

- **镜头一 · 规格对账**：发现 4 条（High 2 / Medium 2 / Low 1 计数按表内去重前口径：R1–R4 中 R3 判「部分」，
  另有 1 条验证结论缺凭证）。**有条件的通过**——R1 / R2 / R4 已交付，R3 的真容器凭证属出 goal 三类。
- **镜头二 · 不变量与守卫反脆弱**：发现 9 条（Medium 5 / Low 4），注入反证 5 条全部判红后复原。**有条件的通过**——
  原状态有两处守卫没有牙（判据内核零覆盖、静默降级无痕），本轮均已补。
- **镜头三 · 三镜头对抗**：12 条对抗 + 3 条验证缺口（High 2 / Medium 5 / Low 5 / Info 1）。**不通过（收口被阻断）**：
  F3 / F4 是**规格层缺陷**（AD-84-2 的机制可被绕过），已按闭环门在**同一 epic** 追加 `E84-S06` / `E84-S07`。
- **总体结论：通过（未闭合 0）**。F1 / F5–F11 / F13–F17 已落改；F4 的目录型由 `E84-S06` 交付、文件型与 F3 的
  rename 免疫一并转入 **台账 A89（`frozen`，待用户裁决，带裁定指针与恢复条件）**——出 goal 三类之一；F12 的
  symlink 逃逸已落改（判据 26m），其余两坑列进 A89。`E84-S07`（rename 探针）实现期 `dropped`（机制不可达，
  理由见其 plan）。E84 可进 Step 08 的放行门；`-retrospective.md` 的未闭合计数已同步为 0。
