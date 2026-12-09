"""由单一显式 HeAgent 工作区根派生的规范路径。

路径双根模型（2026-12-05 裁定；runs / cron / memory 于 2026-12-09 改落项目声明区）：
- ``root/.heagent`` = **项目声明区**（skills / commands / agents / CONTEXT.md 等用户编辑、随项目走），并承载
  三项随项目走的运行态：``runs`` / ``cron`` / ``memory``；
- ``data_root`` = ``~/.heagent/projects/<slug>/`` = **其余运行态数据区**（sessions / ledger / checkpoints /
  sandboxes / backups / audit / console 等），不落项目树，参照 Claude Code 的 ``~/.claude/projects/`` 布局。

**slug 是数据根的名字**：``data_root`` 是工作区根的纯函数，改 slug 规则就等于换数据根——旧目录立刻变成
没人读的死数据（不报错，表现为会话清空 / 台账重置）。因此每一代规则都要在
:func:`historical_project_slugs` 里逐字留一条，:attr:`WorkspacePaths.data_root` 首次访问时据此探一次
并告警，迁移走 ``scripts/migrate_data_root_slug.py``。当前规则 = **可读路径、无摘要后缀**（2026-12-07
用户裁定），代价是「折名相同的两个项目共用数据根」，由 ``doctor.slug_collision`` 兜底报出。
"""

from __future__ import annotations

import logging
import os
import re
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

logger = logging.getLogger(__name__)

#: slug 的可读前缀上限：目录名 = 规范路径把非 ``[A-Za-z0-9._-]`` 折成 ``-`` 后的前 120 字符，**不带摘要后缀**
#: （2026-12-07 用户裁定「目录名要可读，后缀删掉」）。上限只为挡住「整条路径当目录名」撞单段名称长度上限，
#: 不参与唯一性——代价见 :func:`project_slug` 的「已知取舍」段与 ``doctor.slug_collision``。
#:
#: ⚠ 这**不是全路径上界**。摘要后缀年代按「40 + 1 + 16 = 57」反推过 Windows 传统 260 的余量，取消后缀后
#: 那条论证随之失效，现按 120 实测重算（``C:\Users\<user>\.heagent\projects\`` = 31 字符）：
#: ``data_root/sandboxes/<run_id>/`` = 31 + 120 + 11 + len(run_id) ⇒ 默认 ``uuid4().hex``（32）为 **194**
#: （安全）；顶到 ``RUN_ID_PATTERN`` 上限（128，见 ``engine/context.py``）为 **290** > 260 ⇒ 未开
#: ``LongPathsEnabled`` 的 Windows 会在 mkdir 阶段 ``OSError``。触发条件是「深项目路径 + 超长 run_id」
#: 同时成立（run_id 默认由服务端铸造为 32 字符），按已知取舍接受，不为此再压可读长度。
_SLUG_LABEL_LIMIT = 120

#: 历史两代**带摘要**的 slug（已废弃）只用于**识别旧数据根**：① 前缀 40 + 16 位摘要；② 前缀 120 + 全量
#: sha256。第三代（纯折名、无截断）没有参数，规则写在 ``historical_project_slugs`` 旁边的 :func:`_gen0_slug`
#: 里——它的判据就是「这一点长度处理都没有」，用常量表达反而失真（2026-12-08 审查 L1）。
_INTERIM_SLUG_LABEL_LIMIT = 40
_INTERIM_SLUG_DIGEST_CHARS = 16
_INTERIM_FULL_SLUG_LABEL_LIMIT = 120

#: 已探过的数据根（按当前 slug 记）：``data_root`` 是热路径（每个 store 属性都经过它），
#: 探活不能每次访问都做 ⇒ 每进程每个根只探一次。负结果同样记（旧目录不存在的常态零开销）。
_LEGACY_PROBED: set[str] = set()


#: 用户级 HeAgent 家目录锚点（唯一推导点；``config.GLOBAL_CONFIG_DIR`` 也从这里取）。
def heagent_home() -> Path:
    """用户级 HeAgent 家目录 ``~/.heagent``；env ``HEAGENT_HOME`` 可重定向（测试与便携安装用）。"""
    override = os.environ.get("HEAGENT_HOME")
    return Path(override).expanduser() if override else Path.home() / ".heagent"


def _canonical(root: str | Path) -> str:
    """规范路径字符串（``resolve()`` 吸收相对写法与大小写，Windows 返回真实盘符大小写）。"""
    return str(Path(root).expanduser().resolve())


def _slug_label(resolved: str, limit: int) -> str:
    """可读前缀：非 ``[A-Za-z0-9._-]`` 一律折成 ``-`` 后截断到 ``limit``。

    只服务人眼（日志 / 手工排查），**不参与**唯一性——截掉的部分仍完整参与摘要。
    """
    return re.sub(r"[^A-Za-z0-9._-]", "-", resolved)[:limit]


def project_slug(root: str | Path) -> str:
    """项目路径 → 数据家根下的目录名（**可读路径，无摘要后缀**）。

    ``resolve()`` 吸收相对写法与大小写差异（Windows 返回真实盘符大小写）⇒ 同一项目的两个进程无论 cwd
    如何都落到同一个数据根。非 ``[A-Za-z0-9._-]`` 一律折成 ``-``，便于人眼在 ``~/.heagent/projects/``
    下一眼认出是哪个项目。

    **已知取舍（2026-12-07 用户裁定：目录名要可读，删掉摘要后缀）**：折名不是单射——
    ``D:\\my project`` 与 ``D:\\my\\project``（分隔符被折成 ``-``）、``E:\\AI\\HeAgent`` 与
    ``E:\\AI-HeAgent``（折完一模一样）会落进**同一个**数据根，两份状态互相覆盖。因此：

    - 已登记项目之间撞名，由 ``heagent doctor`` 的 ``doctor.slug_collision`` 报出（比对注册表里全部
      项目路径的折名，确定性判据，不做启发式猜测）；
    - 真要并存，用 ``HEAGENT_HOME`` 给其中一个分流，或给其中一个目录改名。

    长度截断（``_SLUG_LABEL_LIMIT``）只为避免「整条路径当目录名」撞单段名称上限，同样不参与唯一性。
    它**不是全路径上界**：120 字符的 slug 配 128 字符 run_id 时 ``data_root/sandboxes/<run_id>/``
    会越过 Windows 传统 260（未开 ``LongPathsEnabled`` 时 mkdir 抛 ``OSError``），算式见常量注释。
    """
    return _slug_label(_canonical(root), _SLUG_LABEL_LIMIT)


def historical_project_slugs(root: str | Path) -> tuple[str, ...]:
    """本工作区**历史上**用过的 slug（新→旧），只用于识别 / 迁移旧数据根。

    改 slug 规则等于换数据根：不在这里补一条，既有 ``sessions`` / ``ledger`` /
    ``console`` 就会**静默失联**（照旧躺在没人读的目录里）。当前规则之外的每一代
    规则都必须在这里留一条，且逐字复刻当时代码（含当时的截断长度与摘要取法）——近似匹配会把
    别的项目的目录当成本项目的。

    现有三代（都已废弃，新→旧）：① 「前缀 40 + 16 位摘要」（``6578d427``）；② 「前缀 120 + 全量
    sha256」（``24f21ccb``）；③ 最早那代「纯折名、无截断、无摘要」（``1e886aa9``，2026-12-05 引入、
    12-07 废弃）。第三代只在**折名超过 120 字符**的项目上与当前 slug 不同（否则两者逐字相同、由下面
    的等值过滤掉），窗口只有两天——风险极小，但「当前规则之外的每一代都必须留一条」这条不变量被违反
    本身就是缺陷（2026-12-08 审查 L1）：长路径项目在那两天写下的数据会留在 current 之外的那个目录
    里，且没有任何代码认得它。

    返回顺序即迁移扫描顺序，**新→旧**：① 40 + 16 ⇒ ② 120 + 全量 ⇒ ③ 纯折名（当前 slug 自身由等值
    过滤掉，不进这个元组）。
    """
    resolved = _canonical(root)
    full_digest = sha256(os.fsencode(resolved)).hexdigest()
    historical = (
        f"{_slug_label(resolved, _INTERIM_SLUG_LABEL_LIMIT)}-{full_digest[:_INTERIM_SLUG_DIGEST_CHARS]}",
        f"{_slug_label(resolved, _INTERIM_FULL_SLUG_LABEL_LIMIT)}-{full_digest}",
        _gen0_slug(resolved),
    )
    current = project_slug(resolved)
    return tuple(slug for slug in historical if slug != current)


def _gen0_slug(resolved: str) -> str:
    """第一代 slug 规则（逐字复刻）：非 ``[A-Za-z0-9._-]`` 折成 ``-``，**不截断、不带摘要**。

    单独一个函数而不是给 :func:`_slug_label` 传 ``limit=len(resolved)``：这一代的判据就是「没有
    任何长度处理」，用一个「恰好等于长度」的上限表达会把「无上限」读成「上限是长度」。
    """
    return re.sub(r"[^A-Za-z0-9._-]", "-", resolved)


def _warn_stale_data_roots(paths: WorkspacePaths, data_root: Path) -> None:
    """一次性告警：本工作区存在**旧 slug** 数据根，而当前数据根用不上它。

    为什么必须出声：换 slug 等于换数据根，旧目录里的 sessions / ledger / checkpoints / console
    不会被任何人读回，对外表现为「会话清空、幂等账本重置、审计归零」，且**全程无报错**
    ——静默失联只能靠这一条告警打破。判据 = 旧目录里有内容；当前数据根不存在时是「本次会从空目录起步」，
    已存在时是「两份并存，只读当前那份」。

    探活每进程每根只做一次（``_LEGACY_PROBED`` 按 ``data_root`` 去重）：``data_root`` 是每个 store
    属性都要经过的热路径，旧 slug 的推导因此只在**第一次**访问时进行。
    """
    key = str(data_root)
    if key in _LEGACY_PROBED:
        return
    _LEGACY_PROBED.add(key)
    populated: list[Path] = []
    for candidate in paths.historical_data_roots:
        try:
            if candidate.is_dir() and any(candidate.iterdir()):
                populated.append(candidate)
        except OSError:  # 权限 / 竞态：判不出就当没有（告警是尽力而为，不能反噬主路径）
            continue
    if not populated:
        return
    old = ", ".join(str(path) for path in populated)
    if data_root.exists():
        logger.warning(
            "旧 slug 数据根与当前数据根并存：运行期只读 %s；%s 里的会话 / 台账 / 审计不再被读取"
            "（确认内容后可删，或先跑 python scripts/migrate_data_root_slug.py %s --apply 合并）",
            data_root,
            old,
            paths.root,
        )
        return
    logger.warning(
        "检测到旧 slug 数据根 %s，而当前数据根 %s 不存在：本次运行从空目录开始——会话 / 台账 / 审计都不会被读回"
        "（不是故障，是数据根换了名字）。迁移：python scripts/migrate_data_root_slug.py %s --apply",
        old,
        data_root,
        paths.root,
    )


class WorkspacePaths(BaseModel):
    """一个项目的全部持久运行时路径，由 ``root`` 派生。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    root: Path

    #: 用户级数据家根覆盖；``None`` = 缺省 ``heagent_home()``（测试注入 tmp 家根用）。
    data_home: Path | None = None

    @field_validator("data_home", mode="before")
    @classmethod
    def _resolve_data_home(cls, value: str | Path | None) -> Path | None:
        return Path(value).expanduser().resolve() if value is not None else None

    @field_validator("root", mode="before")
    @classmethod
    def _resolve_root(cls, value: str | Path) -> Path:
        return Path(value).expanduser().resolve()

    @classmethod
    def from_root(cls, root: str | Path, *, data_home: str | Path | None = None) -> WorkspacePaths:
        """由工作区根构造路径对象；只做字符串拼接，不建目录、不做 IO。"""
        return cls(root=Path(root), data_home=Path(data_home) if data_home is not None else None)

    @property
    def projects_home(self) -> Path:
        """数据家根下的 ``projects/``：本工作区各代 slug 目录的共同父目录。"""
        home = self.data_home if self.data_home is not None else heagent_home()
        return home / "projects"

    @property
    def data_root(self) -> Path:
        """运行态数据根 ``~/.heagent/projects/<slug>/``：sessions / ledger / checkpoints 等运行态产物的真实落点
        （runs / cron / memory 不在此，见模块 docstring）。

        ``data_home`` 覆盖缺省家根（测试注入 tmp 家根）；``data_home=None`` 时每次调用求
        ``heagent_home()``——env 重定向即时生效，不用重建对象。

        首次访问时探一次 ``historical_data_roots`` 并告警（不改行为，只为打破「旧数据根静默失联」；
        探活结果按进程缓存，见 ``_warn_stale_data_roots``）。
        """
        data_root = self.projects_home / project_slug(self.root)
        _warn_stale_data_roots(self, data_root)
        return data_root

    @property
    def historical_data_roots(self) -> tuple[Path, ...]:
        """旧 slug 规则下的数据根（新→旧）：**只**用于识别与迁移，不参与任何运行期读写。"""
        return tuple(self.projects_home / slug for slug in historical_project_slugs(self.root))

    @property
    def state_dir(self) -> Path:
        """项目声明区 `<root>/.heagent`（skills/commands/agents/CONTEXT.md 等用户编辑物，随项目走；runs /
        cron / memory 三项运行态也在这里）。"""
        return self.root / ".heagent"

    @property
    def sessions(self) -> Path:
        """会话 JSON 目录（每个会话一个文件）。"""
        return self.data_root / "sessions"

    @property
    def skills(self) -> Path:
        """项目级技能根；全局根 `~/.heagent/skills` 同名时优先于这里。"""
        return self.state_dir / "skills"

    @property
    def memory_file(self) -> Path:
        """长期记忆 `MEMORY.md` 的位置（项目声明区，随项目走）。"""
        return self.state_dir / "memory/MEMORY.md"

    @property
    def profile_file(self) -> Path:
        """用户画像 `USER.md` 的位置。"""
        return self.data_root / "user/USER.md"

    @property
    def cron_file(self) -> Path:
        """cron 作业定义 `jobs.json` 的位置（项目声明区，随项目走）。"""
        return self.state_dir / "cron/jobs.json"

    @property
    def runs(self) -> Path:
        """run 快照目录（每个 run 一个 JSON，runtime_stats 的数据源之一；项目声明区，随项目走）。"""
        return self.state_dir / "runs"

    @property
    def ledger(self) -> Path:
        """幂等账本目录（键的 sha1 作文件名，防同一工作被执行两次）。"""
        return self.data_root / "ledger"

    @property
    def checkpoints(self) -> Path:
        """工作流检查点目录（步骤级断点续跑用）。"""
        return self.data_root / "checkpoints"

    @property
    def sandboxes(self) -> Path:
        """沙箱会话状态目录（容器名/句柄等跨调用状态）。"""
        return self.data_root / "sandboxes"

    @property
    def edit_snapshots(self) -> Path:
        """编辑快照目录（写文件前的留底，误改后悔药）。"""
        return self.data_root / "tmp/edit-snapshots"

    @property
    def console_dir(self) -> Path:
        """网页控制台状态目录（审计、项目登记、配置备份索引都在其下）。"""
        return self.data_root / "console"

    @property
    def env_file(self) -> Path:
        """项目级 ``.env`` —— 配置写入通道**唯一**的目的地（I4：全局 ``~/.heagent/.env`` 永久只读）。"""
        return self.root / ".env"

    @property
    def config_backups(self) -> Path:
        """配置写入前的备份目录（时间戳 + 指纹前缀）。"""
        return self.data_root / "backups"

    @property
    def projects_file(self) -> Path:
        """网页控制台的项目登记表 `projects.json`。"""
        return self.data_root / "console/projects.json"
