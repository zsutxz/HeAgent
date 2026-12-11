# E87 收口三审（`epic-87-p5-tradeoff-doc-review`）

审读对象：E87 唯一一条 entry（87.1）在 `2af7afe2..af23f5d5` 的改动 + 本轮三审落改。
三镜头由宿主串行执行（本机子会话无工具面），注入反证实跑。

## 范围

| 项 | 内容 |
| --- | --- |
| 改动面 | `docs/sandbox.md`（新增 §3.3、订正 §3.2 与 §7 两处过时结论）、`tests/test_sandbox_docker.py`（判据 28/29/30）、`_bmad-output/open-items.md`（A91 追加同根因说明） |
| 判据来源 | epic R1–R3、`Done when` 三条、`E87-S01-p5-tradeoff-plan.md` |
| 实跑命令 | `pytest tests/test_sandbox_docker.py -q`（71）/ `tests/test_sandbox_gates_image.py` + `test_docs_links.py`（16）/ 全量 `pytest -m "not integration and not benchmark"` = **6481 passed** / `mkdocs build --strict` rc 0 / `ruff check src tests` / 四注四红 |

## 镜头一 · 规格对账

| 判据 | 结论 | 证据 |
| --- | --- | --- |
| R1 记录「命令 A 装的依赖对命令 B 不可见」+「镜像内已装依赖时门禁可跑」 | **首版不全（Medium），本轮补齐** | 首版只测了 `/tmp` 文件的不跨命令；R1 的字面形态（**装的依赖**）未测。本轮补测：A 现造零依赖包 → `pip install --no-index --target /tmp/ephem-lib` → `PYTHONPATH=/tmp/ephem-lib python -c "import ephemmod"` = `VALUE = 42`；B 同一条命令 = `ModuleNotFoundError`，且 `/tmp/ephem-lib` 不存在 ⇒ 实测落在 §3.3 第一张表 |
| R1 后半「镜像内已装依赖时门禁可跑（八门）」 | **已交付** | §3.3 表列镜像内七件工具版本（`pytest 9.2.0` / `ruff 0.16.10` / `mypy 2.3.1` / `mkdocs 1.6.1` / `mkdocstrings 1.0.8` / `bandit 1.9.4` / `coverage 7.18.0`）与当日实跑结果（6479 passed / ruff / mypy / mkdocs rc 0 / bandit 0 Medium 0 High） |
| R2 书面取舍：理由 + 再评估条件 | **已交付** | §3.3 五条理由（拆掉一次性口径 / 与只读挂载前提冲突 / 租约与孤儿清理要重写 / 收益仅冷启动 / 与 A89 纠缠）+ 三项阈值表（冷启动 ≥2s、层数 ≥25 或重建 ≥5min、`shell` 调用中位 ≥10 且 ≥50% 依赖前序状态） |
| R3 反向断言三条：argv 逐字节 / 无新增模式参数 / `SANDBOX_BACKEND` 无新增档位字面 | **首版缺第三条（Medium），本轮补齐** | 判据 28（22 项整表 + 五类复用痕迹 + `--rm` 正面证据）、判据 29（`src` 无 `per_run`/`shared_container`）、**判据 30（`SandboxTier` 仍是四档字面）**本轮新增；注入「加第五档 `shared`」= `1 failed` |
| `Done when` ① 宿主三项实测 | **未承兑（出 goal 三类）** | 容器内无 docker CLI 与 socket ⇒ build 时间 / 层数 / 冷启动取不到；§3.3 给四条可粘命令与回填口径，台账 A91 追加同根因说明（与 E85 的 `1 passed` 同一台宿主一并闭合） |
| `Done when` ②③ | **已承兑** | 判据 28/29/30 全绿；§3.3 有理由与再评估条件 |

## 镜头二 · 不变量与守卫反脆弱

| 不变量 | 守者 | 结论 |
| --- | --- | --- |
| 一次性容器口径（命令之间无残留状态） | 实测量表 + `docs/sandbox.md` §0/§3.1 既有口径 | 守住（本轮把「依赖不跨命令」从推断升级为实测） |
| 固定输入 argv 形态不变 | 判据 28（整表 22 项） | 守住（注入 `--reuse` / 挪 `--pull` 各 2 红） |
| 档位集合仍是四档 | 判据 30（本轮新增） | 守住（注入第五档 1 红） |
| `src` 无共享容器字面 | 判据 29 | 守住（注入 `per_run` 1 红） |
| 文档承诺与实际一致 | §3.2 与 §7 两处过时结论本轮订正（文档门容器内可跑） | **曾漂（Medium），已修** |
| 结论可翻案 | 再评估条件三项带阈值与数据来源 | 守住 |

**注入反证（4 注 4 红，脚本 `.heagent/tmp/Goal-6/87.1/injections.py`）**：`--reuse` / `--pull` 移位 / 第五档 `shared` / `src` 塞 `per_run`；复原 71 passed。

## 镜头三 · 三镜头对抗

1. **【落改 Medium】** R1 的字面形态（装的依赖不可见）首版未实测 ⇒ 补 `pip install --no-index --target` 实测。
2. **【落改 Medium】** R3 第三条（无新增档位字面）首版只扫 `per_run` 字符串 ⇒ 补 `SandboxTier` 四档断言。
3. **【落改 Medium】** §7 仍写「文档门在容器内不可验证」，与 §3.2 的订正自相矛盾 ⇒ 两处同步订正并注明日期。
4. **【Info】** §3.2 的「镜像约 150MB → 700MB、启动多几百毫秒」仍是估算值（未测 `docker image ls` / 冷启动）——已在 §3.3 指明这三项归属 A91，不重复标注。
5. **【Info】** 判据 29 只扫 `src/heagent`：新档位若起别的名字（如 `shared`）不会被字面扫到，靠判据 30 的档位枚举兜底。
6. **【Info】** 若将来确要共享容器，`--pull=never` 与 `--name heagent-…` 的一次性语义都要重写（§3.3 理由 3/4 已写）。
7. **【Info】** 再评估条件里的「单 run 内 `shell` 调用中位」需要 `runtime_stats/collect.py` 的 run 级数据，目前无该指标的现成报告列（要另做一次聚合）。

## 结论

- 未闭合：**0**（7 条发现：3 条本轮落改、4 条 Info 具名保留）。
- 延期项：1 条属「真实联调与证据缺口」（宿主三项成本），已挂在 A91 并写明回填口径。
