"""架构契约的可执行断言。

把只写在 ``CLAUDE.md`` / docstring 里的**硬约束**钉成测试——它们此前只靠人工 grep 与「记得同步」
维持（本仓库已有先例：``_READ_ONLY_TOOLS`` 双份靠测试锁一致）。这类断言的价值不在发现今天的错误，
而在**拒绝明天的静默漂移**。
"""

from __future__ import annotations

import ast
import importlib
import re
import tomllib
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from heagent.engine.context import iso_now
from heagent.engine.checkpoint import _iso_now as workflow_iso_now
from heagent.events.protocol import _now_iso as events_now_iso

if TYPE_CHECKING:
    from collections.abc import Iterator

SRC = Path(__file__).resolve().parents[1] / "src" / "heagent"
TARGET_ROOT = Path(__file__).resolve().parents[1]  # 仓库根（TCP 残留判据用）

# 已知的 heagent 模块路径（``src/heagent`` 下的 .py 文件与包目录，点分形式、去 ``heagent.`` 前缀）：
# 用于识别 ``from heagent import <名>`` / ``from heagent.pub import <名>`` 这类**别名形态**。
# 不能直接用 ``(SRC / name).is_dir()``——Windows 文件系统大小写不敏感，
# ``from heagent import Agent``（包根符号再导出）会被误判成 ``heagent/agent`` 子包。
# 分层收敛后本表是识别器的唯一依据：包与模块、任意深度一视同仁
# （``pub.types`` / ``config.catalog`` 与 ``providers`` 同款处理，不再区分「子包」与「顶层模块」）。
_KNOWN_MODULES = frozenset(
    entry
    for entry in (
        {path.relative_to(SRC).with_suffix("").as_posix().replace("/", ".") for path in SRC.rglob("*.py")}
        | {path.relative_to(SRC).as_posix().replace("/", ".") for path in SRC.rglob("*") if path.is_dir()}
    )
    if not entry.endswith(("__init__", "__main__"))
)

# 包 → 运行期不得导入的 heagent 子模块（CLAUDE.md「硬约束（违反即架构错误）」）。
# 入口层模块（cli 包 / gui）：组合根与展示适配只属于入口层，下层一律不得反向导入
# （组合根收敛的契约化；新增入口模块须同步此表）。
# 原七个平铺模块 ``cli*.py`` 收进 ``heagent/cli/`` 包 ⇒ 本表按**包根**收敛为一条
# ``heagent.cli``（``_heagent_root`` 取模块路径第二段，故 ``heagent.cli.display`` 也归它）。
# 这比原先更严：``cli_display``（展示辅助）与 ``cli_dialogs``（原生目录选择）此前各自单列，
# 现在同属入口层——两者实测都只被入口层导入（GUI / cli/http.py）。
# 顶层 ``wiring.py``（provider 组合根）迁入 ``heagent/cli/wiring.py``——
# 它此前已单列在本表里，迁入后由 ``heagent.cli`` 包根覆盖，故条目删除（位置追上判据）。
_ENTRYPOINT_MODULES = (
    "heagent.cli",
    "heagent.gui",
)
# goal/ 是入口层**域模块**（cli/goal/ 子包的装载/文档层，framework.md 六）：与组合根同属「下层不得反向
# 导入」的入口面。此前只有 engine/memory 条目显式列它，其余包存在形式绕过
# （AST 实测运行期只有 cli/goal/ 子包导入 goal/）。
# housekeeping 是启动期维护模块（自 cli/ 迁回顶层）：与 goal 同档位——下层不得反向
# 导入（其 import 扇出 config/context/pub/tools，位置在运行栈之上）。迁出 cli/ 包根后原
# ``heagent.cli`` 伞不再覆盖，须显式登记，否则反向依赖断言出现形式绕过。
_ENTRY_LAYER_MODULES = (*_ENTRYPOINT_MODULES, "heagent.goal", "heagent.housekeeping")

FORBIDDEN_RUNTIME_IMPORTS: dict[str, tuple[str, ...]] = {
    "providers": ("heagent.agent", *_ENTRY_LAYER_MODULES),
    "tools": ("heagent.agent", *_ENTRY_LAYER_MODULES),
    "engine": ("heagent.agent", *_ENTRY_LAYER_MODULES),
    "memory": ("heagent.agent", "heagent.engine", *_ENTRY_LAYER_MODULES),
    # skills/ 是技能库域包（自 memory/ 迁出）：同 memory 档位，禁运行栈反向依赖。
    "skills": ("heagent.agent", "heagent.engine", *_ENTRY_LAYER_MODULES),
    "context": ("heagent.agent", *_ENTRY_LAYER_MODULES),
    "cron": ("heagent.agent", *_ENTRY_LAYER_MODULES),
    # events/ 是事件传输层，运行期零 engine 依赖（引擎类型仅出现在 TYPE_CHECKING 里）。
    "events": ("heagent.agent", "heagent.engine", *_ENTRY_LAYER_MODULES),
    # network/ 是入口传输层：只承载 framing / 协议 / 连接生命周期，运行期不得伸手进
    # 运行时栈——Provider/Engine/AgentLoop 的装配是入口层（cli / wiring）单向伸手。
    # 再收紧一档：**网络层不认识项目与配置**——``heagent.config``（Settings 本体 +
    # 配置目录 + 写通道 + envfile，一条覆盖整包）/ ``projects``（注册表）/ ``heagent.pub.workspace``
    # （状态根）一律不得出现在 network/ 里。
    # 粒度必须细到**模块**：``heagent.pub.safe_logging`` 是网络层唯一合法的 pub 依赖
    # （零依赖的日志安全模块），所以这里不能写成 ``heagent.pub``。
    "network": (
        "heagent.agent",
        "heagent.engine",
        "heagent.providers",
        "heagent.tools",
        "heagent.memory",
        "heagent.skills",
        "heagent.context",
        "heagent.cron",
        "heagent.events",
        "heagent.config",
        "heagent.pub.projects",
        "heagent.pub.workspace",
        *_ENTRY_LAYER_MODULES,
    ),
    # 公共层 ``heagent/pub/``（自顶层平铺模块收敛）：只许依赖标准库、Pydantic 与**同层**
    # 公共模块。这是「任何层都可以依赖 pub；pub 不依赖任何层」的可执行面——漏了这条，
    # ``pub/*.py`` 顺手 ``import heagent.engine`` 不会触发任何断言。
    "pub": (
        "heagent.providers",
        "heagent.tools",
        "heagent.context",
        "heagent.engine",
        "heagent.agent",
        "heagent.memory",
        "heagent.skills",
        "heagent.cron",
        "heagent.events",
        "heagent.network",
        "heagent.config",
        *_ENTRY_LAYER_MODULES,
    ),
    # 配置包 ``heagent/config/``：依赖 ``pub`` + stdlib/pydantic，不得伸手进运行栈。
    "config": (
        "heagent.providers",
        "heagent.tools",
        "heagent.context",
        "heagent.engine",
        "heagent.agent",
        "heagent.memory",
        "heagent.skills",
        "heagent.cron",
        "heagent.events",
        "heagent.network",
        *_ENTRY_LAYER_MODULES,
    ),
    # agent/ 是运行栈顶：不得导入任何入口层（组装是入口层单向伸手，不是运行栈反向伸手）。
    "agent": _ENTRY_LAYER_MODULES,
}


def _module_prefixes(module: str | None) -> set[str]:
    """``heagent.a.b`` → ``{"heagent.a", "heagent.a.b"}``（逐级前缀，供「按包禁依赖」匹配）。

    返回**全部前缀**而不是「只取前两段」，是 2026-09-26 分层收敛的硬需求：``pub`` / ``config``
    两包内部还有子模块（``heagent.pub.workspace`` / ``heagent.config.catalog``），只取两段会让
    「禁 ``heagent.pub.workspace`` 而放行 ``heagent.pub.safe_logging``」这类精确条目无法表达——
    ``network/`` 恰好是这个形状（它对 pub 的唯一合法依赖就是 ``safe_logging``）。
    """
    parts = (module or "").split(".")
    if parts[0] != "heagent" or len(parts) < 2:
        return set()
    return {".".join(parts[:size]) for size in range(2, len(parts) + 1)}


def _absolute_module(node: ast.ImportFrom, package: str | None) -> str | None:
    """把 ``from`` 语句的模块名解析成绝对路径：相对写法按**文件所属包**补全。

    ``from ..config import get_settings`` 写在 ``heagent/network/`` 里就是 ``heagent.config``——
    只认 ``node.module`` 的绝对名，会让包内最惯用的相对写法整条绕过反向依赖断言。
    ``package`` 缺省（纯源码文本用例）时退回旧口径：没有包上下文就推不出相对深度。
    """
    if not node.level or not package:
        return node.module
    anchor = package.split(".")
    anchor = anchor[: len(anchor) - (node.level - 1)]
    if not anchor:
        return node.module
    return ".".join([*anchor, node.module]) if node.module else ".".join(anchor)


def _imported_roots(node: ast.Import | ast.ImportFrom, *, package: str | None = None) -> set[str]:
    """把一条 import 语句映射为「heagent 子模块」集合（各种等价写法同样处理）。

    ``import heagent.providers.router``（子模块在 ``node.module`` 上）与
    ``from heagent import providers``（子模块在 alias 上）必须都被识别——此前只识别前者，
    后者可用于绕过反向依赖断言。别名形态只把**真实存在的模块路径**（``_KNOWN_MODULES``）计入，
    避免误伤 ``from heagent import Agent`` 这类包根符号再导出；``from heagent.pub import types``
    同样展开出 ``heagent.pub.types``。相对写法按 ``package`` 补全成绝对名后再匹配
    （见 :func:`_absolute_module`）。
    """
    if isinstance(node, ast.Import):
        return {prefix for alias in node.names for prefix in _module_prefixes(alias.name)}
    module = _absolute_module(node, package)
    if not module or not module.startswith("heagent"):
        return set()
    prefixes = _module_prefixes(module)
    tail = module.removeprefix("heagent").lstrip(".")
    for alias in node.names:
        candidate = f"{tail}.{alias.name}".strip(".")
        if candidate in _KNOWN_MODULES:
            prefixes |= _module_prefixes(f"heagent.{candidate}")
    return prefixes


def _package_of(path: Path) -> str:
    """文件所属包（``network/ws_commands.py`` → ``heagent.network``）：相对导入靠它补全。"""
    parts = list(path.relative_to(SRC).parts[:-1])
    return ".".join(["heagent", *parts]) if parts else "heagent"


def _imports(path: Path) -> tuple[set[str], set[str]]:
    """返回 ``(运行期导入的 heagent 子模块, TYPE_CHECKING 内导入的)``。

    区分两者是必要的：``events/protocol.py`` 有意在 ``TYPE_CHECKING`` 下引用引擎类型（类型注解
    需要、运行期不需要），若把类型期导入也算违反，这条契约就只能靠放宽来维持。
    函数体内的局部导入**算**运行期依赖——它同样构成模块间的层次耦合。
    """
    return _module_imports(path.read_text(encoding="utf-8"), package=_package_of(path))


def _module_imports(source: str, *, package: str | None = None) -> tuple[set[str], set[str]]:
    """按源码文本解析导入（``_imports`` 的可测内核：各种导入写法都必须被识别）。

    三种等价写法都要记：``import heagent.providers.router``（子模块在 ``node.module`` 上）、
    ``from heagent import providers``（子模块在 alias 上）与 ``from ..config import x``
    （相对写法，按 ``package`` 补全）。只认绝对名会让后两种写法绕过反向依赖断言；相对写法
    尤其隐蔽——它是包内最惯用的形态。只把**真实存在的模块路径**计入，避免误伤
    ``from heagent import Agent`` 这类包根符号再导出。
    """
    runtime: set[str] = set()
    typing_only: set[str] = set()

    def record(node: ast.stmt, bucket: set[str]) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            bucket |= _imported_roots(node, package=package)

    def walk(body: list[ast.stmt], bucket: set[str]) -> None:
        for node in body:
            if isinstance(node, ast.If):
                target = typing_only if "TYPE_CHECKING" in ast.unparse(node.test) else bucket
                walk(node.body, target)
                walk(node.orelse, bucket)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                walk(node.body, bucket)
            elif isinstance(node, ast.Try):
                walk(node.body, bucket)
                for handler in node.handlers:
                    walk(handler.body, bucket)
                walk(node.orelse, bucket)
                walk(node.finalbody, bucket)
            else:
                record(node, bucket)

    walk(ast.parse(source).body, runtime)
    return runtime, typing_only


def _package_modules(package: str) -> Iterator[Path]:
    base = SRC / package
    if base.is_dir():
        yield from sorted(base.rglob("*.py"))


def test_no_reverse_dependency_on_agent() -> None:
    """底层包运行期不得反向导入 ``agent``（memory/events 另外不得导入 ``engine``）。

    反向依赖会破坏「新增 provider / 工具不得反向导入 agent」的可插拔性——``AgentLoop`` 应当零改动
    地接纳新 provider 与工具；一旦底层包开始 import agent，扩展点就变成了循环。
    ``memory → engine`` 于 2026-09-17 收敛（``memory/dream.py`` 的整包导入改为入口层注入 +
    TYPE_CHECKING 引用）。engine→memory 的旧合法边（``workflow_runner`` 对 ``skill_packages``
    资源模型）已于 2026-09-20 消除：工作流模型迁至 ``engine/workflow_resource.py``，声明解析
    迁至 ``goal/workflow_loader.py``（入口层，goal→engine/memory 同向）。
    """
    offenders: list[str] = []
    # 存在性断言（2026-12-08 审查 M6）：包被改名/移动（git mv network net）而常量表没跟上时，
    # _package_modules 扫 0 个文件 ⇒ 这条断言空转成恒真。scripts/static_contract_check.py 同口径。
    for package in FORBIDDEN_RUNTIME_IMPORTS:
        assert any(_package_modules(package)), (
            f"FORBIDDEN_RUNTIME_IMPORTS 的 {package} 扫不到任何文件——包被改名/移动而常量表没跟上，这条契约已空转"
        )
    for package, forbidden in FORBIDDEN_RUNTIME_IMPORTS.items():
        for path in _package_modules(package):
            runtime, _ = _imports(path)
            rel = path.relative_to(SRC).as_posix()
            offenders.extend(f"{rel} → {target}" for target in sorted(runtime & set(forbidden)))
    assert offenders == [], "运行期反向依赖：" + ", ".join(offenders)


def test_tools_providers_edge_is_pinned_to_retry() -> None:
    """tools→providers 唯一声明边：仅 ``web_search_engine.py → providers.retry``（容错分类判据复用）。

    framework.md DAG 规则「providers 与 tools 互不依赖」的唯一声明例外，在此钉死唯一性——
    边扩散时本测试先红，届时裁定扩例或下沉 ``pub/``。
    """
    allowed = {"tools/builtins/web_search_engine.py"}
    offenders: list[str] = []
    for path in _package_modules("tools"):
        runtime, _ = _imports(path)
        rel = path.relative_to(SRC).as_posix()
        hits = sorted(t for t in runtime if t.startswith("heagent.providers"))
        if hits and rel not in allowed:
            offenders.append(f"{rel} → {hits}")
    assert offenders == [], "tools→providers 边扩散：" + ", ".join(offenders)


def test_workspace_paths_is_the_only_state_path_module() -> None:
    """workspace.py 是状态路径唯一真源（pub 层纯叶：不导入本仓其他包、不碰进程 cwd）。

    ``import os`` 曾整体禁止（叶纯性代理判据）；运行态迁用户目录（2026-12-05 裁定）后
    ``heagent_home()`` 必须读 env ``HEAGENT_HOME``（测试密封与便携安装的家根重定向都走它）
    ——这是「家根从哪来」的路径事实，cwd 纪律由 ``test_getcwd_configuration_is_limited_to_entrypoints``
    单独钉。故本测试钉：不导入本仓其他包 + 不用 ``os.getcwd``。
    """
    source = (SRC / "pub" / "workspace.py").read_text(encoding="utf-8")
    assert "from heagent" not in source
    assert "os.getcwd" not in source


def test_getcwd_configuration_is_limited_to_entrypoints() -> None:
    """cwd 兜底只许出现在入口层 ``heagent/cli/`` 包内（其余一律经 ``WorkspacePaths.from_root``）。

    判据按**包**而不是文件白名单：2026-09-26 起入口层是 ``cli/`` 包（console/composition/
    interactive/http/…），逐个文件名列举会在每次拆分时静默失效（漏掉的文件就变成豁免）。
    """
    offenders: list[str] = []
    for path in SRC.rglob("*.py"):
        if path.name == "workspace.py":
            continue
        text = path.read_text(encoding="utf-8")
        is_entry_layer = path.relative_to(SRC).parts[0] == "cli"
        if "os.getcwd()" in text and not is_entry_layer:
            offenders.append(path.relative_to(SRC).as_posix())
        for line in text.splitlines():
            if "os.getcwd()" in line and "WorkspacePaths.from_root" not in line:
                position = text.find(line)
                window = text[max(0, position - 160) : position + len(line) + 160]
                if "WorkspacePaths.from_root" not in window:
                    offenders.append(path.relative_to(SRC).as_posix())
    assert offenders == []


def test_types_only_imports_stay_types_only() -> None:
    """``events`` 对 ``engine`` 的引用必须仍只出现在 ``TYPE_CHECKING`` 下。

    上一条断言只保证「没有运行期导入」；若把某个类型期引用挪到运行期，那条会立刻红——这里再钉一层
    正向证据，避免「两边都改」把契约悄悄抹平。
    """
    typing_refs = 0
    for path in _package_modules("events"):
        _, typing_only = _imports(path)
        typing_refs += len(typing_only & {"heagent.engine"})
    assert typing_refs > 0, "events 对 engine 的类型期引用消失了？契约文档需要同步更新"


def test_forbidden_import_detection_covers_the_package_root_import_form() -> None:
    """两种等价导入写法必须同样计入运行期依赖。

    ``from heagent import providers``（子模块名在 alias 上）此前整条漏掉，新增的 network 反向
    依赖断言因此存在形式绕过：``network/`` 里写 ``from heagent import providers`` 不会被判违反。
    """
    runtime, typing_only = _module_imports(
        "import heagent.providers.router\n"
        "from heagent import providers\n"
        "from heagent.tools import registry\n"
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from heagent.agent import AgentLoop\n"
    )

    assert runtime == {
        "heagent.providers",
        "heagent.providers.router",
        "heagent.tools",
        "heagent.tools.registry",
    }
    assert typing_only == {"heagent.agent"}


def test_forbidden_import_detection_ignores_package_root_symbol_reexports() -> None:
    """``from heagent import Agent`` 是包根符号再导出，不是子包依赖（不得误伤）。"""
    runtime, typing_only = _module_imports("from heagent import Agent, Settings\n")

    assert runtime == set()
    assert typing_only == set()


def test_forbidden_import_detection_covers_top_level_modules() -> None:
    """模块/包的别名写法与分层路径同样计入运行期依赖。

    评审发现（镜头三③）：I1 要求「网络层不认识项目与配置」，但可执行断言此前只列子包 ⇒
    ``heagent.config`` / ``heagent.pub.projects`` / ``heagent.config.catalog`` 写进 ``network/`` 不会被
    判违反，契约形同虚设。本用例钉住识别器本身（谁漏了这几种写法，这里先红）——
    2026-09-26 分层收敛后还要覆盖 ``from heagent.pub import types`` 与 ``heagent.pub.workspace``
    这类**三层**路径（network 禁 workspace 而放行 safe_logging 全靠这个粒度）。
    """
    runtime, typing_only = _module_imports(
        "from heagent import config\n"
        "from heagent.pub.projects import ProjectRegistry\n"
        "from heagent.pub import types\n"
        "import heagent.pub.workspace\n"
    )

    assert runtime == {
        "heagent.config",
        "heagent.pub",
        "heagent.pub.projects",
        "heagent.pub.types",
        "heagent.pub.workspace",
    }
    assert typing_only == set()


def test_forbidden_import_detection_covers_relative_forms() -> None:
    """相对导入同样计入运行期依赖：``from ..config import x`` 在 ``network/`` 里就是 ``heagent.config``。

    E74 R2 反证（2026-11-23）：两条边界守卫此前只看 ``node.module`` 的绝对名，包内最惯用的相对写法
    因此整条绕过——把 ``from ..config import get_settings`` 写进 ``network/ws_commands.py``，架构契约
    与 ``tests/network/test_ws_error_codes.py`` 双绿（守卫无牙）。本用例钉住识别器本身。
    """
    runtime, typing_only = _module_imports(
        "from ..config import get_settings\nfrom .ws_protocol import WsCommand\n",
        package="heagent.network",
    )

    assert runtime == {"heagent.config", "heagent.network", "heagent.network.ws_protocol"}
    assert typing_only == set()


def test_frontmatter_parsing_is_centralized() -> None:
    """frontmatter 分隔正则只允许出现在共享模块 ``frontmatter.py`` 中。

    2026-09-17 勘察发现六处手写 ``---`` frontmatter 解析器各自漂移（同一文档在不同模块
    可能解析出不同结果），已收敛为 ``heagent.pub.frontmatter``。此断言拒绝「明天又有人就地
    手写一份」的静默回退——新增解析需求必须走共享模块。
    """
    needle = "---\\s*\\n"  # 源码中正则字面量的原始字符序列
    offenders = [
        path.relative_to(SRC).as_posix()
        for path in sorted(SRC.rglob("*.py"))
        if path.name != "frontmatter.py" and needle in path.read_text(encoding="utf-8")
    ]
    assert offenders == [], "frontmatter 正则漂移出共享模块 heagent.pub.frontmatter：" + ", ".join(offenders)


def test_timestamps_are_naive_and_parseable() -> None:
    """各处时间戳必须是 **naive** ISO（可被 ``datetime.fromisoformat`` 解析、无 tzinfo）。

    **精度有意不同，不要「顺手统一」**（本次加断言时实测发现，此前被误以为三处同格式）：

      - ``engine.context.iso_now`` / ``events.protocol._now_iso``：秒精度。两者是「同一格式的独立
        实现」——``events/`` 运行期不得依赖 ``engine``（见上方断言），所以这份格式是照抄而非共用。
      - ``engine.checkpoint._iso_now``：**微秒**精度（源码里显式写 ``timespec="microseconds"``，用途是
        状态迁移的 ``updated_at``）。它是否需要亚秒分辨率没有测试或注释佐证，故本测试**不锁定**其精度。

    真正会出事的是 **naive 与否**：某处一旦带上 tzinfo，与存量 naive 状态（checkpoint / rollout /
    ledger 记录）比较就会 ``TypeError``——``ledger._parse_iso_to_naive`` 正是为抹平这种混用而存在。
    """
    for name, factory in (
        ("engine.context.iso_now", iso_now),
        ("engine.checkpoint._iso_now", workflow_iso_now),
        ("events.protocol._now_iso", events_now_iso),
    ):
        value = factory()
        assert datetime.fromisoformat(value).tzinfo is None, f"{name} 不再是 naive：{value!r}"

    # 同一格式的一对独立实现：格式必须一致（任一处改精度/加时区即红）。
    seconds = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
    for name, factory in (("engine.context.iso_now", iso_now), ("events.protocol._now_iso", events_now_iso)):
        assert seconds.match(factory()), f"{name} 与另一处不再同格式：{factory()!r}"


def test_loop_strategy_modules_do_not_runtime_import_loop_facade() -> None:
    """Phase 2：loop 策略模块**运行期**禁止导入 ``heagent.agent.loop``（反向导入即成环）。

    ``loop.py``（façade）运行期导入五个策略模块；策略模块对 ``AgentLoop`` 的引用只允许
    出现在 ``TYPE_CHECKING`` 下（首参类型注解需要）。包级 ``FORBIDDEN_RUNTIME_IMPORTS``
    的粒度是包根（``heagent.agent``），会把策略模块间合法的兄弟导入一并误伤，故此处按
    **完整模块路径**单独扫描。
    """

    def runtime_imports(path: Path) -> set[str]:
        """完整模块路径粒度的运行期导入集（TYPE_CHECKING 块不算）。"""
        found: set[str] = set()

        def record(node: ast.stmt) -> None:
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)

        def walk(body: list[ast.stmt]) -> None:
            for node in body:
                if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
                    continue
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    walk(node.body)
                elif isinstance(node, ast.Try):
                    walk(node.body)
                    walk(node.orelse)
                    walk(node.finalbody)
                    for handler in node.handlers:
                        walk(handler.body)
                else:
                    record(node)

        walk(ast.parse(path.read_text(encoding="utf-8")).body)
        return found

    # 被扫描集**从 loop.py（façade）的运行期导入派生**：façade 运行期导入的每个
    # ``heagent.agent.*`` 子模块自动进扫描面——新增策略模块只要被 façade 导入即受检，
    # 手工清单（漏登记即双绿）退役。``sub.py`` 等 façade 不导入的模块单向依赖 loop、
    # 不成环，天然不在面内。
    facade_imports = runtime_imports(SRC / "agent" / "loop.py")
    scanned = sorted(
        name.rpartition(".")[2] + ".py"
        for name in facade_imports
        if name.startswith("heagent.agent.") and name != "heagent.agent.loop"
    )
    assert scanned, "loop façade 运行期导入不含任何 agent 子模块——派生失效（导入形态变了？）"
    offenders = [f"agent/{name}" for name in scanned if "heagent.agent.loop" in runtime_imports(SRC / "agent" / name)]
    assert offenders == [], "策略模块运行期导入 loop façade（成环）：" + ", ".join(offenders)


def test_goal_application_use_case_is_click_free() -> None:
    """Phase 3：goal/application.py 与 goal/workflow_support.py 的 use-case **运行期**禁止依赖 Click 与入口模块。

    workflow 校验 / gate 渲染 / story 选择 / checkpoint 恢复与推进全部收敛在
    ``goal/application``；用户可见文案以结构化 outcome（messages）携带、由 cli/goal/
    子包统一渲染。该模块一旦 import ``click`` / ``heagent.cli*`` / ``heagent.gui*``，
    use-case 就再也离不开 Click 环境（test.md Phase 3 验收「同一 workflow use-case
    可在无 Click 环境下运行」），GUI 原生渲染的演进路径也被焊死。``goal/naming.py``
    的 click.echo 是入口侧回退提示，不属 use-case，不在本契约内。
    """
    forbidden_prefixes = ("heagent.cli", "heagent.gui")

    def runtime_imports(path: Path) -> set[str]:
        """完整模块路径粒度的运行期导入集（TYPE_CHECKING 块不算）。"""
        found: set[str] = set()

        def record(node: ast.stmt) -> None:
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)

        def walk(body: list[ast.stmt]) -> None:
            for node in body:
                if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
                    continue
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    walk(node.body)
                elif isinstance(node, ast.Try):
                    walk(node.body)
                    walk(node.orelse)
                    walk(node.finalbody)
                    for handler in node.handlers:
                        walk(handler.body)
                else:
                    record(node)

        walk(ast.parse(path.read_text(encoding="utf-8")).body)
        return found

    offenders = [
        f"goal/{name}"
        for name in ("application.py", "workflow_support.py")
        for module in runtime_imports(SRC / "goal" / name)
        if module == "click" or module.startswith(forbidden_prefixes)
    ]
    assert offenders == [], "goal use-case 运行期依赖 Click/入口模块（无 Click 验收失效）：" + ", ".join(offenders)


def test_sandbox_and_mcp_subpackages_are_click_free() -> None:
    """Phase 4：``tools/sandbox/*`` 与 ``tools/mcp/*`` 运行期禁止依赖 Click。

    两子包是确定性基础设施（沙箱后端 / MCP 生命周期），用户可见文案属入口层职责
    （如 MCP discovery_failures 由 cli 渲染）——一旦 import ``click``，基础设施就再也
    离不开 Click 环境、无法在 GUI / cron / 库消费方下独立运行。heagent 侧入口模块
    （``heagent.cli*`` / ``heagent.gui*`` / ``heagent.agent``）的反向导入已由
    ``FORBIDDEN_RUNTIME_IMPORTS["tools"]`` 钉死，本契约只补第三方 Click 这一格。
    """
    offenders: list[str] = []
    for sub in ("sandbox", "mcp"):
        for path in sorted((SRC / "tools" / sub).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
                    continue
                is_click_import = (
                    isinstance(node, ast.Import)
                    and any(alias.name == "click" or alias.name.startswith("click.") for alias in node.names)
                ) or (
                    isinstance(node, ast.ImportFrom)
                    and node.module
                    and (node.module == "click" or node.module.startswith("click."))
                )
                if is_click_import:
                    offenders.append(f"tools/{sub}/{path.relative_to(SRC / 'tools' / sub)}")
    assert offenders == [], "基础设施子包运行期依赖 Click（入口渲染职责泄漏）：" + ", ".join(offenders)


def test_os_open_is_whitelisted_to_safe_open_and_lock_files() -> None:
    """Phase 4：``os.open`` 仅允许出现在安全读取内核与锁文件两处。

    ``tools/path_safety.open_text_under_root`` 是「解析后安全打开」的单一入口（围栏 +
    O_NOFOLLOW + fstat）；``persist.py`` 的 ``os.open`` 是跨进程 ``.lock`` 文件创建
    （O_CREAT|O_RDWR，非内容读取路径，强行并入读取内核属扭曲）。其余模块一律经这两处
    ——分散的底层 open 即分散的 TOCTOU/符号链接暴露面。
    """
    allowed = {"tools/path_safety.py", "pub/persist.py"}
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel in allowed:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "open"
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
            ):
                offenders.append(rel)
    assert offenders == [], "os.open 逃出白名单（安全读取内核单点被稀释）：" + ", ".join(offenders)


def test_skill_modules_do_not_read_files_directly() -> None:
    """Phase 4：skill 拆分层四文件禁止裸 ``read_text`` / ``open`` 读取技能文件。

    全部读取须走 ``path_safety.open_text_under_root``（TOCTOU/路径逃逸/并发替换的
    统一覆盖面）。``skill_importer.py`` 的 manifest.csv（csv raw newline 语义）与
    ``_hash``（字节流）是已留档的例外，不在本契约文件集合内。
    """
    guarded = ("skill_models.py", "skill_catalog.py", "skill_store.py", "skill_rewrite.py")
    offenders: list[str] = []
    for name in guarded:
        path = SRC / "skills" / name
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "read_text":
                offenders.append(name)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
                offenders.append(name)
    assert offenders == [], "skill 模块裸读文件（绕过 safe-open 单一入口）：" + ", ".join(offenders)


# ── HTTP 网页入口的可选依赖与投递面 ──

# 可选 HTTP 栈的顶层包名（pyproject 的 ``http`` extra 直接声明）。
_OPTIONAL_ASGI_ROOTS = frozenset({"starlette", "uvicorn"})


def _top_level_runtime_imports(tree: ast.Module) -> set[str]:
    """模块顶层的**运行期**导入的顶层包名（``if TYPE_CHECKING:`` 块内的不算）。"""
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
            continue
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_optional_asgi_stack_is_only_imported_lazily() -> None:
    """starlette / uvicorn 只能**延迟导入**（``importlib.import_module``，在真要服务时才加载）。

    机械保证「基础安装（不含 ``heagent[http]``）下，普通 CLI 用法、gui、init、
    replay 与库用法都不会因为导入而拉起 ASGI 栈，也不会因为缺依赖而失败」：源码里不存在
    顶层的 starlette/uvicorn 导入——传输层刻意用 ``importlib`` 在函数体内加载它们。
    """
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if _top_level_runtime_imports(tree) & _OPTIONAL_ASGI_ROOTS:
            offenders.append(path.relative_to(SRC).as_posix())
    assert offenders == [], "可选 ASGI 栈被顶层导入（可选依赖会变成硬依赖）：" + ", ".join(offenders)


def test_web_package_has_no_runtime_imports() -> None:
    """``heagent/web/`` 只是投递面（HTML/CSS/JS + 包标记）：不得依赖任何 heagent 运行时模块。

    页面资源经 ``importlib.resources`` 读取（AD-11），因此这个包被导入时必须没有任何副作用，
    也不能把传输层/运行栈拖进来。
    """
    offenders: list[str] = []
    for path in sorted((SRC / "web").rglob("*.py")):
        runtime, typing_only = _module_imports(path.read_text(encoding="utf-8"))
        if runtime or typing_only:
            offenders.append(path.relative_to(SRC).as_posix())
    assert offenders == [], "web 包出现了 heagent 运行时导入：" + ", ".join(offenders)


def test_workspace_module_only_imports_stdlib_and_pydantic() -> None:
    import sys

    tree = ast.parse((SRC / "pub" / "workspace.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module.split(".")[0] in sys.stdlib_module_names | {"pydantic"}
        elif isinstance(node, ast.Import):
            assert all(alias.name.split(".")[0] in sys.stdlib_module_names | {"pydantic"} for alias in node.names)


def test_entrypoints_do_not_duplicate_runtime_store_paths() -> None:
    modules = [
        "cli/console.py",
        "cli/composition.py",
        "cli/interactive.py",
        *sorted(f"cli/goal/{path.name}" for path in (SRC / "cli" / "goal").glob("*.py")),
        "cli/http.py",
        "cli/http_config.py",
        "cli/http_console.py",
        "engine/container.py",
        "gui/__init__.py",
        "housekeeping.py",
        "tools/edits.py",
        "tools/sandbox/session.py",
    ]
    for module in modules:
        tree = ast.parse((SRC / module).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not re.match(
                    r"^\.heagent[\\/](sessions|skills|runs|ledger|memory|user|cron|checkpoints|sandboxes|tmp|console|backups)([\\/]|$)",
                    node.value,
                ), module


def test_config_layer_stays_out_of_the_runtime_stack() -> None:
    """Story 50-7 T6：配置面（catalog / envfile / config_write / projects）不得伸手进运行时栈。

    ``network/`` 的依赖面已由 ``FORBIDDEN_RUNTIME_IMPORTS`` 钉住；这几个**顶层模块**是 Epic 50 新加的
    同层面（配置来源求解 / 保真写 / 写流水线 / 项目注册表），同样只允许依赖 stdlib + pydantic + 底层
    共用模块。漏掉它们的话，``config/write.py`` 这类模块顺手 ``import heagent.engine`` 不会触发任何断言。
    """
    forbidden = {
        "heagent.agent",
        "heagent.engine",
        "heagent.providers",
        "heagent.tools",
        "heagent.memory",
        "heagent.context",
        "heagent.cron",
        "heagent.events",
        *_ENTRY_LAYER_MODULES,
    }
    # catalog 可能是单文件，也可能已拆成 config/catalog/ 子包——
    # 两种形态都要覆盖，否则拆包后本断言读不到文件（FileNotFoundError）且新子模块漏检。
    catalog_dir = SRC / "config" / "catalog"
    catalog_single = SRC / "config" / "catalog.py"
    catalog_modules = (
        [p.relative_to(SRC).as_posix() for p in sorted(catalog_dir.rglob("*.py"))]
        if catalog_dir.is_dir()
        else [catalog_single.relative_to(SRC).as_posix()]
    )
    for module in (
        "config/__init__.py",
        *catalog_modules,
        "config/envfile.py",
        "config/write.py",
        "pub/projects.py",
    ):
        runtime, _typing = _imports(SRC / module)
        assert runtime & forbidden == set(), f"{module}: {sorted(runtime & forbidden)}"


def test_write_whitelist_is_a_subset_of_settings_and_holds_no_credentials() -> None:
    """Story 50-7 T6 / 负向验证②：白名单 ⊆ ``Settings`` 字段（env 大写口径）**且**不含凭证键。

    两个方向都要断言：① 白名单里出现一个不存在（或拼错）的字段名 ⇒ 用户会看到一个永远写不进去的项
    （静默走「未知键」分支）；② 白名单里混进 `*_API_KEY` ⇒ 直接打破「凭证永不回传、永不写入」的承诺。
    另加一条「白名单里的键必须真的被判成可写」，防止靠「没被分类」蒙混过关。
    """
    from heagent.config import catalog
    from heagent.config import Settings

    whitelist = catalog.whitelist()
    env_keys = {name.upper() for name in Settings.model_fields}
    assert whitelist <= env_keys, f"白名单里有不存在的字段名：{sorted(whitelist - env_keys)}"
    assert [key for key in whitelist if key.endswith(("_API_KEY", "_API_KEYS"))] == []
    assert {key for key in whitelist if not catalog.classify(key).writable} == set()

    for key in ("KIMI_API_KEY", "OPENAI_API_KEYS", "ANTHROPIC_API_KEY"):
        verdict = catalog.classify(key)
        assert verdict.writable is False
        assert verdict.reason is not None and verdict.reason in catalog.LABELS, key


# ── CLI 入口层收进 `heagent/cli/` 包（原七个平铺 ``cli*.py``）──


def test_cli_package_shell_stays_thin() -> None:
    """``heagent/cli/__init__.py`` 必须零 import。

    包一旦在 ``__init__`` 里导入子模块，``import heagent.cli.display``（GUI 的轻量用法）就会先执行
    ``console.py`` 的整条入口装配图（click + wiring + provider + engine），把「展示辅助」变成重型
    导入；同时包 ``__init__`` 会成为后端子模块函数体内延迟导入的必经节点，扩大既有的成环面。
    """
    tree = ast.parse((SRC / "cli" / "__init__.py").read_text(encoding="utf-8"))
    offenders = [node.lineno for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert offenders == [], f"cli/__init__.py 出现 import（第 {offenders} 行）——包壳必须保持零 import"


def test_cli_package_layout_is_pinned() -> None:
    """布局即契约：新增/重命名入口子模块必须同步本表与 framework.md 的目录树。"""
    actual = sorted(path.stem for path in (SRC / "cli").glob("*.py") if path.stem != "__init__")
    assert actual == [
        "audit_cmd",
        "composition",
        "console",
        "cron_cmd",
        "dialogs",
        "display",
        "doctor",
        "errors",
        "help_view",
        "http",
        "http_config",
        "http_console",
        "http_project",
        "http_status",
        "init",
        "interactive",
        "port_finder",
        "progress",
        "run_history",
        "runs_cmd",
        "settings_audit",
        "skill_merge",
        "slash",
        "suggestions",
        "terminal",
        "tls_cmd",
        "wiring",
        "wizard",
        "wizard_catalog",
        "ws_project_adapter",
    ]
    # cli/goal/ 子包也钉清单（audit H6·2）：入口层唯一的包中包，新增文件必须同步本表与 layout.md。
    goal_modules = sorted(path.stem for path in (SRC / "cli" / "goal").glob("*.py") if path.stem != "__init__")
    assert goal_modules == ["commands", "execution", "messages", "verify"]


def test_documented_slash_commands_exist_in_registry() -> None:
    """文档承诺的斜杠命令必须真实注册（audit H6·1：文档清单 ⊆ SlashRegistry）。

    ``/skill-merge`` 曾漏登记 README 与 faq 两份文档（H7·2 同根因）。注册表由
    ``interactive._build_slash_registry`` 运行期装配、依赖 provider/session 等运行时对象，
    契约测试无法实例化 ⇒ 用 **AST 扫描** cli 包里 ``register`` / ``register_command`` 的
    首参字符串字面量提取内置名；``.heagent/commands/*.md``（随仓库分发的自定义命令，
    运行期经 ``load_custom_commands`` 同目录加载）按 frontmatter ``name:`` 并入注册面。
    文档侧只取两处权威清单：README「交互模式内置」句与 faq 斜杠问答的 fenced 块——
    prose 里的零散 ``/xxx``（如「旧名 /route 已不注册」）不进校验面。
    """
    registered: set[str] = set()
    for path in (SRC / "cli").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in {"register", "register_command"} or not node.args:
                continue
            if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                registered.add(node.args[0].value)

    for md in sorted((SRC.parents[1] / ".heagent" / "commands").glob("*.md")):
        match = re.match(r"^---\s*\n(.*?)\n---", md.read_text(encoding="utf-8"), re.DOTALL)
        name_match = match and re.search(r"^name:\s*(\S+)\s*$", match.group(1), re.MULTILINE)
        assert name_match, f"自定义命令 {md.name} 缺 frontmatter name——文档契约无法核对"
        registered.add(name_match.group(1))

    documented: set[str] = set()
    readme = (SRC.parents[1] / "README.md").read_text(encoding="utf-8")
    for line in readme.splitlines():
        if line.startswith("交互模式内置"):
            # 只认反引号包裹的 `/name`——路径（.heagent/commands）不是斜杠命令。
            documented.update(re.findall(r"`/([a-z][a-z0-9-]*)`", line))
    faq_section = (
        (SRC.parents[1] / "docs" / "faq.md")
        .read_text(encoding="utf-8")
        .split("### 交互模式有哪些斜杠命令？", 1)[1]
        .split("\n### ", 1)[0]
    )
    for fenced in re.findall(r"```text\n(.*?)```", faq_section, re.DOTALL):
        # 只认行首命令（/goal 行内枚举的子命令与文件路径不进校验面）。
        documented.update(re.findall(r"^/([a-z][a-z0-9-]*)", fenced, re.MULTILINE))

    unknown = sorted(documented - registered)
    assert unknown == [], "文档承诺了未注册的斜杠命令：" + ", ".join(f"/{name}" for name in unknown)


def test_entrypoint_script_points_at_an_importable_module() -> None:
    """``[project.scripts]`` 的目标必须可导入且 ``main`` 可调用。

    这条断言的价值：入口点字符串是**纯文本**，改包结构时最容易漏——``heagent.cli:main`` 在
    ``cli/__init__.py`` 不再 re-export 之后会静默坏掉，直到有人真的敲 ``heagent`` 才发现。
    """
    pyproject = (SRC.parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^heagent = "([^"]+)"$', pyproject, re.MULTILINE)
    assert match is not None, "pyproject 里找不到 heagent 入口脚本声明"
    target = match.group(1)
    assert target == "heagent.cli.console:main", target
    module_name, _, attr = target.partition(":")
    assert callable(getattr(importlib.import_module(module_name), attr))


# ── 公共层 ``pub/`` 与配置包 ``config/`` 的分层收敛（原顶层平铺模块）──


def test_shared_layer_layout_is_pinned() -> None:
    """布局即契约：``pub/``（零运行栈依赖）与 ``config/``（配置面）的文件清单。

    2026-09-26 自顶层平铺模块收敛为两个包：``pub/`` 收零依赖公共模块（任何层可依赖），
    ``heagent.config`` 收配置面四件套（依赖 ``pub``、被运行栈与入口层共同依赖）。
    2026-09-26 同日：``projects``（网页控制台项目注册表）自顶层迁入 ``pub/``——它零运行栈依赖，
    本就是数据面；network 侧仍**显式**禁导 ``heagent.pub.projects``（见下表 network 条目）。
    ``heagent.config`` 的名字**刻意保持不变**（模块 → 包）——``from heagent.config import Settings``
    这条最大宗的导入面因此零改动。新增/搬移模块必须同步本表与 ``docs/framework.md`` 的目录树。
    2026-11-11：``config/catalog`` 由单文件拆成子包（E3 绞杀者），仍在 ``heagent.config.catalog``
    这个公共名下 re-export 全部符号；此处只把「平铺模块清单」与「子包清单」分开断言。
    """
    pub_modules = sorted(path.stem for path in (SRC / "pub").glob("*.py") if path.stem != "__init__")
    config_modules = sorted(path.stem for path in (SRC / "config").glob("*.py") if path.stem != "__init__")
    # `catalog` 由单文件拆成子包，故出现在 packages 而非 modules。
    config_packages = sorted(
        path.name for path in (SRC / "config").iterdir() if path.is_dir() and (path / "__init__.py").is_file()
    )

    assert pub_modules == [
        "audit",
        "event_lines",
        "exceptions",
        "frontmatter",
        "log_config",
        "persist",
        "projects",
        "roles",
        "safe_logging",
        "task_shutdown",
        "types",
        "validation",
        "workspace",
    ]
    assert config_modules == ["envfile", "keyring_store", "rotation", "user_settings", "validation", "write"]
    assert config_packages == ["catalog"]


def test_engine_layout_is_pinned() -> None:
    """布局即契约：``engine/`` 的平铺模块清单钉死（audit H5 补缺口）。

    ``cli`` / ``pub`` / ``config`` 之外，engine 是运行栈里唯一无清单判据的包：搬移/新增
    不触发契约同步。清单钉住后，新增/搬移必须同步本表与 ``docs/frame/layout.md`` 目录树。
    """
    engine_modules = sorted(path.stem for path in (SRC / "engine").glob("*.py") if path.stem != "__init__")
    assert engine_modules == [
        "approval",
        "checkpoint",
        "container",
        "context",
        "executor",
        "hooks",
        "ledger",
        "observability",
        "policy",
        "state_machine",
        "store",
        "story_batch",
        "tasks",
        "vcs_state",
        "workflow_events",
        "workflow_resource",
        "workflow_runner",
        "workflow_transition",
    ]


def test_pub_package_shell_stays_thin() -> None:
    """``pub/__init__.py`` 必须零 import（与 ``cli/__init__.py`` 同款理由）。

    ``pub`` 是公共层：``from heagent.pub import types`` 不应该顺带把其余公共模块全拉起来。
    包壳一旦 import 子模块，「导入一个公共模块」的成本就不再可控。
    """
    tree = ast.parse((SRC / "pub" / "__init__.py").read_text(encoding="utf-8"))
    offenders = [node.lineno for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert offenders == [], f"pub/__init__.py 出现 import（第 {offenders} 行）——包壳必须保持零 import"


def test_config_package_only_depends_on_the_public_layer() -> None:
    """``config/__init__.py``（``Settings`` 本体）只许依赖 ``pub`` 与 stdlib/pydantic。

    它是原顶层 ``config.py`` 整体迁入的包壳，因此「包壳零 import」不适用（它就是实现本体），
    但**不得伸手进运行栈**——配置面一旦依赖 engine/agent，「配置」就成了运行栈的下游环路，
    入口层与运行栈共用同一份 Settings 的快照前提随之破坏。
    """
    forbidden = {
        "heagent.providers",
        "heagent.tools",
        "heagent.context",
        "heagent.engine",
        "heagent.agent",
        "heagent.memory",
        "heagent.cron",
        "heagent.events",
        "heagent.network",
        *_ENTRY_LAYER_MODULES,
    }
    runtime, _typing = _imports(SRC / "config" / "__init__.py")
    assert runtime & forbidden == set(), f"config/__init__.py: {sorted(runtime & forbidden)}"


#: TCP 入口整体删除后留下的**活文件残留**判据。
#: 只禁「专有名词」令牌，不禁裸词 ``TCP``——``http_server`` 的「真实 TCP 连接」与
#: ``tools/safety.py`` 的 ``/dev/tcp/`` 反连模式都是正当用法。
_TCP_RESIDUE_TOKENS_CI = (
    "tcp_server",  # network/tcp_server.py
    "tcp-server",  # heagent tcp-server 子命令
    "cli/tcp",  # heagent/cli/tcp.py
    "cli.tcp",  # 同上（点分写法）
    "tcpserver",  # TcpServer 类
    "tcpagenthandler",  # TcpAgentHandler 类
)
#: 大小写**敏感**：8 个 `TCP_*` 设置随入口一并删除，不得再出现在代码或配置样例里。
_TCP_RESIDUE_TOKENS_EXACT = ("TCP_",)


def test_live_files_hold_no_reference_to_the_removed_tcp_entry() -> None:
    """TCP 入口删除后，活文件里不得再出现它的模块名 / 子命令 / 设置键。

    为什么需要这条：入口删除若只改源码不清文档，`README.md`、`CLAUDE.md`、`.env.example`
    与多处 docstring 会继续宣告一个不存在的入口——**没有判据的清理会在下一次改文档时静默漂回去**。
    """
    root = TARGET_ROOT
    targets = sorted((root / "src" / "heagent").rglob("*.py"))
    targets += [root / name for name in ("README.md", "AGENTS.md", "CLAUDE.md", ".env.example")]
    # 显式列举而非 `docs/*.md`：`docs/news.md` 是**生成物**（且被 gitignore），新闻正文里出现
    # `tcp` 完全正常，把它扫进来只会产生假红；`docs/iteration/` 是历史历程，按「历史不动」豁免。
    targets += [root / "docs" / name for name in ("README.md", "framework.md", "design.md")]
    offenders: dict[str, list[str]] = {}
    for path in targets:
        if not path.exists():
            # 扫描对象是有意维护的活文件清单，个别成员可被有意移除（如 CLAUDE.md）：
            # 缺席即无可扫内容，跳过而非报错。
            continue
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        hit = [token for token in _TCP_RESIDUE_TOKENS_CI if token in text.lower()]
        hit += [token for token in _TCP_RESIDUE_TOKENS_EXACT if token in text]
        if hit:
            offenders[rel] = hit
    assert offenders == {}, f"活文件里仍有已删除 TCP 入口的引用：{offenders}"


def test_pyproject_does_not_declare_a_dead_pytest_benchmark_table() -> None:
    """`[tool.pytest_benchmark]` 是**死配置**：写进去的设置不会生效。

    2026-09-28 实测（读已安装插件的源码）：`pytest_benchmark/plugin.py` 里唯一的 `addini` 只注册了
    `benchmark` marker 一项，`autosave` / `storage` / `min_rounds` / `timer` / `save` 全部走
    `group.addoption('--benchmark-…')`。于是 pyproject 里那张表曾经写着 `autosave = true` /
    `storage = "./benchmark-data/"`，**跑基准却什么都不落盘**——读配置的人（含未来的我）会据此判断错。
    本仓库因此删表、改为注释写明必须显式带旗标；这条断言防止它被「顺手加回来」。
    """

    text = (TARGET_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    table = tomllib.loads(text).get("tool", {}).get("pytest_benchmark")
    assert table is None, f"该表不会被读取，基准设置必须走 CLI 旗标（当前内容：{table!r}）"
    assert "--benchmark-autosave" in text, "注释里必须写清「基准落盘要显式带的旗标」"


#: 工作流包名的静态兜底名单：派生通道（SKILL.md 读盘）失效（目录缺失等）时判据不致漏空。
_STATIC_WORKFLOW_PACKAGE_NAMES = ("he-goal", "he-loop")


def _workflow_package_names() -> tuple[str, ...]:
    """从 ``.heagent/skills/*/meta.yaml`` 派生 goal workflow 包名（canonical_id + aliases）。

    只取 ``he-*`` 的 canonical id——goal workflow 包遵循技能目录的 ``he-*`` canonical 约定
    （bmad-* 是别名形态的普通技能，其 workflow.md 不是 goal 工作流）。新增包自动入列；
    静态两名保留为兜底并集。aliases 是短词（如 ``product`` / ``security``），故扫描按
    **词边界**匹配——``engine/ledger.py`` 的 ``usedforsecurity=False`` 是合法标识符，
    子串匹配会误报。
    """
    names: set[str] = set(_STATIC_WORKFLOW_PACKAGE_NAMES)
    skills_root = TARGET_ROOT / ".heagent" / "skills"
    if not skills_root.is_dir():
        return tuple(sorted(names))
    from heagent.pub.frontmatter import parse_strict_pairs  # noqa: PLC0415

    for meta_file in sorted(skills_root.glob("*/meta.yaml")):
        values = parse_strict_pairs(meta_file.read_text(encoding="utf-8"))
        canonical = values.get("canonical_id", "").strip()
        if not canonical.startswith("he-"):
            continue
        names.add(canonical)
        aliases = values.get("aliases", "").strip().strip("[]")
        names.update(alias.strip().strip("\"'") for alias in aliases.split(",") if alias.strip())
    return tuple(sorted(names))


def test_engine_and_goal_layers_hold_no_workflow_package_name_branches() -> None:
    """Story 51-6（AD-13/AD-14）：engine/ 与 goal/ 源码不得出现工作流包名分支字面量。

    「绑定哪个包」只能是数据（goal 文档里冻结的 ``workflow:`` 键、入口注入的
    ``Settings.goal_workflow_skill``），不能烧进引擎层——出现包名字面量即「为某个包开
    专用分支」的回潮。application.py 的 ``GOAL_SKILLS_ROOT`` 是路径不是分支，不在此列；
    入口层（cli）的用户可见提示文案允许出现包 id，不在扫描范围。

    banned 名单从 ``.heagent/skills/*/meta.yaml`` 的 canonical_id + aliases **派生**（新增包
    自动入列，静态五名兜底），aliases 短词按词边界匹配（见
    :func:`_workflow_package_names`）。
    """
    banned = _workflow_package_names()
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(name) for name in banned) + r")\b")
    offenders: list[str] = []
    for package in ("engine", "goal"):
        for path in sorted(_package_modules(package)):
            text = path.read_text(encoding="utf-8")
            for match in pattern.finditer(text):
                offenders.append(f"{path.relative_to(SRC)} -> {match.group(0)}")
    assert offenders == [], "工作流包名分支字面量进了引擎层：" + ", ".join(offenders)


def test_workflow_state_writes_go_through_the_transition_table() -> None:
    """Story 51-2 AC-6：src/ 中 workflow 状态赋值必须经唯一转换表，禁止直写。

    背景（2026-09-29）：`run_step` 异常分支曾直写 ``PENDING``、``pause_resume`` 曾直写
    ``WAITING_USER``，非法转换被静默修正。收敛后每个状态赋值必须可追溯到一个事件。
    本判据扫描 ``model_copy(update={..., "status": ...})`` 的全部出现：值表达式必须是
    ``transition(...)`` 调用。
    新增任何 ``WorkflowStatus.X`` 字面量直写即红——请改走 ``transition(status, event)``。

    **2026-10-23（A38）起本判据只覆盖一半**：runner 里的状态写点改为
    ``update={**self._transition_fields(event), ...}`` 展开，字面 ``"status"`` 键就此消失，
    展开形态在 AST 里看不见。另一半——helper 内部确实走 ``transition()`` 且同时写
    ``last_event``——由 :func:`test_transition_fields_helper_is_the_only_status_writer` 钉住。
    放行表因此清空（两条旧条目 ``self._callback_status(result.status)`` / ``next_status``
    已随重构消失，留着只会让人误以为那些形态仍被允许）。
    """
    allowed_expressions: set[str] = set()
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "model_copy"
            ):
                continue
            for kw in node.keywords:
                if kw.arg != "update" or not isinstance(kw.value, ast.Dict):
                    continue
                for key, value in zip(kw.value.keys, kw.value.values, strict=True):
                    if not (isinstance(key, ast.Constant) and key.value == "status"):
                        continue
                    rendered = ast.unparse(value)
                    call = value if isinstance(value, ast.Call) else None
                    is_direct_transition = (
                        isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "transition"
                    )
                    if not is_direct_transition and rendered not in allowed_expressions:
                        offenders.append(f"{path.relative_to(SRC)}:{node.lineno} -> {rendered}")
    assert offenders == [], "状态直写绕过 transition()：" + "; ".join(offenders)


def test_transition_fields_helper_is_the_only_status_writer() -> None:
    """A38：``_transition_fields(event)`` 必须走 ``transition()`` 并同时写 ``last_event``。

    直接读 helper 的 AST 而不是跑行为：行为判据只能证明「某条路径结果对」，证明不了
    「helper 自己还在走转换表」。若只留上一个字面键判据，把 helper 改成
    ``{"status": WorkflowStatus.PENDING, ...}`` 这种直写**不会变红**——守卫静默失效的样子。
    """
    tree = ast.parse((SRC / "engine" / "state_machine.py").read_text(encoding="utf-8"))
    helpers = [
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_transition_fields"
    ]
    assert len(helpers) == 1, f"helper 必须唯一：{len(helpers)}"
    returns = [node for node in ast.walk(helpers[0]) if isinstance(node, ast.Return)]
    assert len(returns) == 1, f"helper 必须只有一个 return：{len(returns)}"
    value = returns[0].value
    assert isinstance(value, ast.Dict), "helper 必须返回字面 dict（审计要能读到键名）"
    assert [key.value for key in value.keys if isinstance(key, ast.Constant)] == [
        "status",
        "last_event",
        "transition_reason",
    ]
    status_value, last_event_value, reason_value = value.values
    assert ast.unparse(status_value.func) == "transition", ast.unparse(status_value)
    assert ast.unparse(status_value.args[1]) == "event", ast.unparse(status_value)
    assert ast.unparse(last_event_value) == "event.value", ast.unparse(last_event_value)
    # 理由必须过 `_bounded_reason` 收敛（直接落 `reason` 会让 2000 字符上限失效）。
    assert isinstance(reason_value, ast.Call), ast.unparse(reason_value)
    assert ast.unparse(reason_value.func) == "_bounded_reason", ast.unparse(reason_value)


def test_workflow_runner_error_kind_comes_from_the_closed_mapping() -> None:
    """S-2 / I-6：失败事件的 ``error_kind`` 必须来自 ``error_kind_for``，不得内联映射表。

    失败分类是**封闭映射**（``events/protocol.py::_ERROR_KIND_BY_TYPE`` + 兜底
    ``ERROR_KIND_EXCEPTION``）：消费方靠它做聚合，一旦 runner 自己在调用点写
    ``{"RuntimeError": "boom"}`` 之类的字典，同一异常在不同路径会有两种分类名，聚合静默失真。
    判据读 AST 而非行为——行为只能证明「某条路径分对了」，证明不了「没有第二套映射」。
    """
    tree = ast.parse((SRC / "engine" / "workflow_runner.py").read_text(encoding="utf-8"))
    emit_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_emit_step_event"
    ]
    assert emit_calls, "_emit_step_event 调用点消失：判据失去观测面"
    offenders: list[str] = []
    checked = 0
    for call in emit_calls:
        for kw in call.keywords:
            if kw.arg != "error_kind":
                continue
            checked += 1
            value = kw.value
            is_closed = (
                isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "error_kind_for"
            )
            if not is_closed:
                offenders.append(f"line {call.lineno} -> {ast.unparse(value)}")
    assert checked >= 2, f"失败路径的 error_kind 发射点不足：{checked}"
    assert offenders == [], "error_kind 绕过封闭映射：" + "; ".join(offenders)


def test_ws_server_does_not_import_the_http_transport_module() -> None:
    """Epic 56 Story 56-3：两条 WS 端点的实现不得反向依赖 HTTP 传输模块。

    ``ws_server`` 是端点逻辑（提交 / 订阅 / CLI 旁路），``http_server`` 是 HTTP app + 运行服务；
    同层传输模块互相导入会把「WS 拆分出去」这件事悄悄退回去（改 HTTP 的装配就会波及 WS）。
    共享契约（``HttpRunConflictError`` / ``RunRequest`` / 错误信封）住在 ``http_protocol``——那才是
    两边都该伸手的地方。延迟导入辅助住 ``optional_deps``（2026-11-12 自 ``http_server`` 私有名
    ``_require_module`` 迁出），``ws_host`` 因此也不再导入 ``http_server``。
    """
    offenders: list[str] = []
    for module in ("network/ws_server.py", "network/ws_auth.py", "network/ws_protocol.py"):
        runtime, _typing = _imports(SRC / module)
        offenders.extend(f"{module} → {name}" for name in runtime | _typing if name == "heagent.network.http_server")
    assert offenders == [], "WS 端点反向依赖了 HTTP 传输模块：" + "; ".join(offenders)

    # ws_host 经 optional_deps 取延迟导入辅助，不再伸手 http_server 的私有名。
    runtime, _typing = _imports(SRC / "network/ws_host.py")
    assert "heagent.network.http_server" not in runtime | _typing
    assert "heagent.network.optional_deps" in runtime


def test_ws_endpoints_and_commands_stay_closed() -> None:
    """四条 WS 端点路径与命令集是**封闭契约**：多一条端点 = 多一个对外面，必须走 story 评审。

    D2 的能力边界（配置 / 项目 / 会话 / 对话框只走本机 HTTP）靠这条断言兜底：WS listener 上只允许
    ``/api/runs/ws``（提交）、``/api/runs/{run_id}/ws``（订阅）、``/api/cli/ws``（旁路）、
    ``/api/notifications/ws``（Epic 58 只读通知流）。命令集**不随端点增加**——通知流只放行 ``ping``。
    """
    from heagent.network.ws_protocol import WsCommand
    from heagent.network.ws_server import __all__ as ws_server_all

    source = (SRC / "network/ws_host.py").read_text(encoding="utf-8")
    paths = sorted(
        set(
            re.findall(
                r'^(?:RUNS_WS_PATH|RUNS_SUBMIT_PATH|CLI_WS_PATH|NOTIFICATIONS_WS_PATH) = "([^"]+)"',
                source,
                re.M,
            )
        )
    )
    assert paths == ["/api/cli/ws", "/api/notifications/ws", "/api/runs/ws", "/api/runs/{run_id}/ws"]
    # 新增命令逐条在这里登记：``cancel_run``（E74）带显式目标 ``run_id``，是「无绑定连接的取消
    # 形态」；``projects``（E75）是集合级项目列表查询；``runs``（断线恢复）是集合级 run 列表
    # 查询——三者都复用既有四点路径、不新增端点。
    assert {item.value for item in WsCommand} == {"run", "cancel", "cancel_run", "ping", "projects", "runs"}
    assert "build_runs_collection_endpoint" in ws_server_all
    assert "build_notification_ws_endpoint" in ws_server_all


def test_external_ws_listener_never_exposes_the_cli_bypass_surface() -> None:
    """期二 D9：对外 listener 的 WS 路由集**恰为** {提交, 订阅}——终端旁路只属于本地 listener。

    这条判据把「对外多一个端点 = 多一个暴露面」变成可执行的：即使调用方把 hub 传给对外
    listener（最坏情况），`build_ws_app` 也必须按 `mode` 拒绝注册 `/api/cli/ws`。
    """
    import pytest

    pytest.importorskip("starlette")
    from starlette.routing import WebSocketRoute

    from heagent.network.ws_host import WsServerConfig, build_ws_app

    def _paths(config: WsServerConfig) -> list[str]:
        app = build_ws_app(config, run_service=object(), cli_hub=object())
        return sorted(route.path for route in app.routes if isinstance(route, WebSocketRoute))

    assert _paths(WsServerConfig(host="127.0.0.1")) == [
        "/api/cli/ws",
        "/api/runs/ws",
        "/api/runs/{run_id}/ws",
    ]
    assert _paths(WsServerConfig(host="0.0.0.0", auth_token="s3cret")) == [
        "/api/runs/ws",
        "/api/runs/{run_id}/ws",
    ]
    # 只读旁观：提交端点在路由表里**不存在**，只留订阅。
    assert _paths(WsServerConfig(host="0.0.0.0", auth_token="s3cret", readonly=True)) == [
        "/api/runs/{run_id}/ws",
    ]


def test_notification_stream_is_registered_on_every_listener_but_never_carries_the_terminal_bypass() -> None:
    """Epic 58 D2：只读通知流三档 listener 都注册；**旁路仍然只挂本地**（D9 不被本周期放宽）。

    通知流送的是「宿主自己排的 cron 的产物」，对外 listener 本身已强制 token（fail-closed）；
    旁路旁观的是「宿主的终端」，两者暴露面不同，不能因为多了一条流就顺手把旁路也放到对外。
    """
    import pytest

    pytest.importorskip("starlette")
    from starlette.routing import WebSocketRoute

    from heagent.network.ws_host import WsServerConfig, build_ws_app

    def _paths(config: WsServerConfig, *, notification_hub: object | None = object()) -> list[str]:
        app = build_ws_app(config, run_service=object(), cli_hub=object(), notification_hub=notification_hub)
        return sorted(route.path for route in app.routes if isinstance(route, WebSocketRoute))

    assert _paths(WsServerConfig(host="127.0.0.1")) == [
        "/api/cli/ws",
        "/api/notifications/ws",
        "/api/runs/ws",
        "/api/runs/{run_id}/ws",
    ]
    assert _paths(WsServerConfig(host="0.0.0.0", auth_token="s3cret")) == [
        "/api/notifications/ws",
        "/api/runs/ws",
        "/api/runs/{run_id}/ws",
    ]
    assert _paths(WsServerConfig(host="0.0.0.0", auth_token="s3cret", readonly=True)) == [
        "/api/notifications/ws",
        "/api/runs/{run_id}/ws",
    ]
    # 中枢缺席 ⇒ 路由不注册（客户端拿 403，不是应用层 404）。
    assert _paths(WsServerConfig(host="127.0.0.1"), notification_hub=None) == [
        "/api/cli/ws",
        "/api/runs/ws",
        "/api/runs/{run_id}/ws",
    ]


# ── 代理入口文档单源（2026-12-04 `CLAUDE.md` 与 `AGENTS.md` 合并，以 `CLAUDE.md` 为主） ──
def _entry_doc_single_source_problems(agents: str, claude: str) -> list[str]:
    """给两份入口文档的**正文**，回「破坏单源」的问题清单（空列表 = 合规）。

    抽成吃文本的纯函数，注入反证不必落盘（口径同 `_imported_modules_of_source`：判据要能被
    「喂一份坏文本」当场打红，而不是只能靠改盘上文件试）。
    """
    problems: list[str] = []
    if "<!-- bmad:context -->" in agents:
        problems.append("AGENTS.md 重新长出 bmad 块：refresh 回填后应把块搬回 CLAUDE.md、并把 AGENTS.md 清回指针")
    if "<!-- bmad:context -->" not in claude:
        problems.append("CLAUDE.md 缺 `bmad:context` 标记：受管块必须住单源文件")
    if "安全声明" not in claude:
        problems.append("CLAUDE.md 缺「安全声明」派生副本（真源 = framework §4.18）")
    if "](CLAUDE.md)" not in agents:
        problems.append("AGENTS.md 缺指向 CLAUDE.md 的链接：占位文件必须能带读者去找真源")
    if "](AGENTS.md)" in claude:
        problems.append("CLAUDE.md 指向 AGENTS.md：把读者推回占位文件，等于把单源拆回两份")
    return problems


def test_agent_entry_doc_is_single_source() -> None:
    """唯一代理指引必须是单源：`CLAUDE.md` 持全部事实与受管块，`AGENTS.md` 只留一页指针。

    为什么需要这条：`bmad-project-context` 的目标文件**硬编码**为 `AGENTS.md`（`customize.toml`
    无目标文件键、skill 自述「its own output (AGENTS.md)」），而本仓 2026-12-04 裁定把单源放在
    `CLAUDE.md` ⇒ 下一次 refresh 会把块写回 `AGENTS.md`，同一批规则被两份 loaded 文件各付一次
    token（skill 自己的 doctrine 也禁止「instruction lives in two loaded files」）。人工记得搬不算
    机制，故用这条判据把「回填」变成当场可见的红。
    """
    agents = (TARGET_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    claude = (TARGET_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert _entry_doc_single_source_problems(agents, claude) == [], (
        "代理入口文档不再是单源；看 `_entry_doc_single_source_problems` 的问题清单逐条修"
    )
    # 注入反证：把受管块标记塞回 AGENTS.md 必须转红（否则这条守卫恒真、只是装饰）。
    injected = _entry_doc_single_source_problems(agents + "\n<!-- bmad:context -->\n", claude)
    assert injected, "把 bmad 块标记塞回 AGENTS.md 后守卫仍绿 ⇒ 这条判据没有牙齿"


def test_ws_entry_docs_stay_in_sync() -> None:
    """用户可见的四份文档必须同时反映「单 listener + 内网免认证模式」与端点可见性不变量。

    文档漂移是真实的运维风险（运维按 `deploy/README.md` 配环境；按 `CLAUDE.md` 判断暴露面）。
    这条判据只钉「关键事实在场 / 退役事实不在场」，不比较文案措辞——措辞自由，事实不许缺。
    第二 listener（`WS_EXTERNAL_*`）已随 Epic 72 退役：文档里不得再把它当可用配置介绍
    （`doctor` 的退役键表与迁移说明除外）。
    """
    frame = (TARGET_ROOT / "docs/framework.md").read_text(encoding="utf-8")
    # 唯一代理指引 = CLAUDE.md（2026-12-04 与 AGENTS.md 合并）；AGENTS.md 只剩一页指针。
    agents = (TARGET_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    deploy = (TARGET_ROOT / "deploy/README.md").read_text(encoding="utf-8")
    example = (TARGET_ROOT / ".env.example").read_text(encoding="utf-8")

    for name, text in (("docs/framework.md", frame), ("deploy/README.md", deploy), (".env.example", example)):
        assert "WS_LAN_NO_AUTH" in text, name
        # 退役键不得再被当作可用配置介绍（墓志铭式的「已退役」叙述可以提 `WS_EXTERNAL_*` 通配，
        # 但完整键名出现在文档里就等于还在教用户去配它）。
        assert "WS_EXTERNAL_HOST" not in text, name
        assert "WS_EXTERNAL_TLS_CERT_FILE" not in text, name
    # 端点可见性不变量必须在「安全声明」与「部署说明」两处都写明（只写在代码注释里等于没写）。
    for name, text in (("CLAUDE.md", agents), ("deploy/README.md", deploy), ("docs/framework.md", frame)):
        assert "/api/cli/ws" in text, name
    assert "WS_LAN_NO_AUTH" in agents
    assert "只挂" in deploy


# 单文件行数上限（Epic 62 Outcome「单文件 ≤1000 行」的可执行化）。
# 门限取整不取紧：971 行的 interactive.py 是当前最大值，留 29 行余量给小的增补，
# 真正的意图是「不再长出 2000 行的上帝模块」，不是逼人为了 5 行去拆文件。
MAX_SOURCE_FILE_LINES = 1000


def test_source_files_stay_under_the_line_ceiling() -> None:
    """``src/heagent`` 下任何 .py 不得超过 ``MAX_SOURCE_FILE_LINES``；超限即红并点名。

    为什么用行数而不是圈复杂度：行数是**可协商的硬边界**（不需要工具、不会因重构漂移），
    复杂度已有 ``scripts/complexity.py`` 的 ratchet 单独守。两者互补——行数管「文件装了什么」，
    cc 管「函数写了什么」。新增长到 1000 行以上时先拆（如 ``cli/help_view.py`` 的拆法），再加功能。
    """
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        if line_count > MAX_SOURCE_FILE_LINES:
            offenders.append(f"{path.relative_to(TARGET_ROOT).as_posix()}: {line_count}")
    assert offenders == [], f"以下源文件超过 {MAX_SOURCE_FILE_LINES} 行，请先拆模块再加功能：\n" + "\n".join(offenders)


# ── 禁止仓内代码消费 import 期固化的 GLOBAL_* 路径常量 ──
_FROZEN_GLOBAL_PATH_REPLACEMENTS: dict[str, str] = {
    "GLOBAL_CONFIG_DIR": "heagent.config.global_config_dir()（或 heagent.pub.workspace.heagent_home()）",
    "GLOBAL_SETTING_FILE": (
        "heagent.config.global_setting_file()（或 AUTO_GLOBAL_SETTING + resolve_global_setting_file）"
    ),
    "LEGACY_GLOBAL_ENV_FILE": "heagent.config.legacy_global_env_file()",
}


def _frozen_global_path_offenders(source: str, label: str) -> list[str]:
    """扫描单份源码是否导入或引用了 import 期固化的 ``GLOBAL_*`` 路径常量。"""
    tree = ast.parse(source)
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("heagent.config", "config"):
            for alias in node.names:
                if alias.name in _FROZEN_GLOBAL_PATH_REPLACEMENTS:
                    hits.append(
                        f"{label}:{node.lineno} 导入了固化常量 {alias.name} → "
                        f"改用 {_FROZEN_GLOBAL_PATH_REPLACEMENTS[alias.name]}"
                    )
        elif isinstance(node, ast.Attribute) and node.attr in _FROZEN_GLOBAL_PATH_REPLACEMENTS:
            hits.append(
                f"{label}:{node.lineno} 引用了固化常量 .{node.attr} → "
                f"改用 {_FROZEN_GLOBAL_PATH_REPLACEMENTS[node.attr]}"
            )
    return hits


def test_no_internal_frozen_global_config_constants() -> None:
    """``src/heagent``（除 ``config/__init__.py`` 兼容导出定义处）与 ``scripts/`` 不得消费 ``GLOBAL_*`` 固化常量。

    为什么必须从结构上拦住：import 期求值的 ``GLOBAL_CONFIG_DIR`` / ``GLOBAL_SETTING_FILE`` /
    ``LEGACY_GLOBAL_ENV_FILE`` 不响应运行期或测试期改写的 ``HEAGENT_HOME``，且用作函数默认参数时连
    ``monkeypatch.setattr`` 都改不到，导致测试静默读写开发机真实 ``~/.heagent/setting.md``。
    """
    config_init = (SRC / "config" / "__init__.py").resolve()
    scan_files = [
        *[p for p in sorted(SRC.rglob("*.py")) if p.resolve() != config_init],
        *sorted((TARGET_ROOT / "scripts").rglob("*.py")),
    ]
    offenders: list[str] = []
    for path in scan_files:
        label = path.relative_to(TARGET_ROOT).as_posix()
        offenders.extend(_frozen_global_path_offenders(path.read_text(encoding="utf-8"), label))
    assert offenders == [], "以下仓内代码引用了 import 期固化的 GLOBAL_* 路径常量：\n  " + "\n  ".join(offenders)

    # 注入反证：复现历史真实漏网形态（如 doctor.py / report.py 曾导入 GLOBAL_SETTING_FILE），判据必须转红。
    bad_import = _frozen_global_path_offenders("from heagent.config import GLOBAL_SETTING_FILE\n", "synthetic.py")
    bad_attr = _frozen_global_path_offenders(
        "import heagent.config as cfg\nx = cfg.GLOBAL_CONFIG_DIR\n", "synthetic.py"
    )
    assert bad_import and bad_attr, "注入固化常量引用后守卫仍绿 ⇒ 这条判据没有牙齿"


# ── 禁止仓内源码与脚本裸调 .is_symlink()（Windows NTFS junction 会穿透） ──
def _bare_is_symlink_offenders(source: str, label: str, *, allow_func: str | None = None) -> list[str]:
    """扫描单份源码中绕过 ``is_link_or_junction`` 的裸 ``.is_symlink()`` 调用。"""
    tree = ast.parse(source)
    allowed_nodes: set[int] = set()
    if allow_func is not None:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == allow_func:
                allowed_nodes = {id(child) for child in ast.walk(node)}
                break
    hits: list[str] = []
    for node in ast.walk(tree):
        if id(node) in allowed_nodes:
            continue
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "is_symlink":
            hits.append(
                f"{label}:{node.lineno} 裸调 .is_symlink()（Windows NTFS junction 返回 False）"
                " → 改用 heagent.pub.persist.is_link_or_junction(path)"
            )
    return hits


def test_no_bare_is_symlink_calls() -> None:
    """``src/heagent``（除 ``pub/persist.py::is_link_or_junction`` 本体）与 ``scripts/`` 禁止裸调 ``.is_symlink()``。

    Windows NTFS junction 的 ``Path.is_symlink()`` 为 False，会穿透删除 / 搬迁 / 沙箱挂载防线
    （2026-12-08 审计 M3 实测复现）。全仓统一走 ``heagent.pub.persist.is_link_or_junction``。
    """
    persist_path = (SRC / "pub" / "persist.py").resolve()
    scan_files = [
        *sorted(SRC.rglob("*.py")),
        *sorted((TARGET_ROOT / "scripts").rglob("*.py")),
    ]
    offenders: list[str] = []
    for path in scan_files:
        label = path.relative_to(TARGET_ROOT).as_posix()
        allow = "is_link_or_junction" if path.resolve() == persist_path else None
        offenders.extend(_bare_is_symlink_offenders(path.read_text(encoding="utf-8"), label, allow_func=allow))
    assert offenders == [], "以下位置裸调了 .is_symlink()：\n  " + "\n  ".join(offenders)

    # 注入反证：复现历史绕过形态，守卫必须转红。
    injected = _bare_is_symlink_offenders("if p.is_symlink():\n    pass\n", "synthetic.py")
    assert injected, "注入裸 .is_symlink() 后守卫仍绿 ⇒ 这条判据没有牙齿"


# ── 禁止省略文本编码（Windows 默认 GBK 静默解码炸错） ──
def _missing_utf8_encoding_offenders(source: str, label: str) -> list[str]:
    """扫描单份源码中未显式传 ``encoding=`` 的文本子进程与文本 I/O 调用。"""
    tree = ast.parse(source)
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kws = {kw.arg: kw.value for kw in node.keywords if kw.arg}
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in ("run", "check_output", "Popen"):
            text_flag = kws.get("text") or kws.get("universal_newlines")
            if isinstance(text_flag, ast.Constant) and text_flag.value is True and "encoding" not in kws:
                hits.append(f"{label}:{node.lineno} {ast.unparse(func)}(text=True) 缺 encoding='utf-8'")
        elif isinstance(func, ast.Attribute) and func.attr == "read_text":
            if "encoding" not in kws and len(node.args) < 1:
                hits.append(f"{label}:{node.lineno} .read_text() 缺 encoding='utf-8'")
        elif isinstance(func, ast.Attribute) and func.attr == "write_text":
            if "encoding" not in kws and len(node.args) < 2:
                hits.append(f"{label}:{node.lineno} .write_text() 缺 encoding='utf-8'")
        elif isinstance(func, ast.Name) and func.id == "open":
            mode = kws.get("mode") or (node.args[1] if len(node.args) >= 2 else None)
            is_binary = isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" in mode.value
            if not is_binary and "encoding" not in kws and len(node.args) < 4:
                hits.append(f"{label}:{node.lineno} open() 文本模式缺 encoding='utf-8'")
    return hits


def _text_encoding_offenders(repo: Path) -> list[str]:
    """让 pytest 与无依赖静态预检共用扫描范围和判据。"""
    offenders: list[str] = []
    for root in (repo / "src" / "heagent", repo / "scripts", repo / "tests"):
        paths = sorted(root.rglob("*.py"))
        if not paths:
            offenders.append(f"{root} 未找到 Python 源文件，请检查扫描路径")
        for path in paths:
            label = path.relative_to(repo).as_posix()
            offenders.extend(_missing_utf8_encoding_offenders(path.read_text(encoding="utf-8"), label))
    return offenders


def test_explicit_utf8_encoding_for_subprocess_and_text_io() -> None:
    """``src/``、``scripts/``、``tests/`` 的子进程文本模式与文本读写必须显式传 ``encoding=``。

    Windows 默认 locale 为 GBK（CP936），缺 ``encoding="utf-8"`` 时中文子进程输出与文件读写会静默
    触发 ``UnicodeDecodeError`` 或读线程吞错返回 ``stdout=None``（ruff PLW1514 只管 open，不管 subprocess/Path）。
    """
    offenders = _text_encoding_offenders(TARGET_ROOT)
    assert offenders == [], "以下调用缺少显式 encoding='utf-8'：\n  " + "\n  ".join(offenders)

    # 注入反证：三类常见遗漏形态必须全被拦住。
    bad_sub = _missing_utf8_encoding_offenders("subprocess.run(['echo'], text=True)\n", "synthetic.py")
    bad_rw = _missing_utf8_encoding_offenders("p.read_text()\np.write_text('hi')\n", "synthetic.py")
    bad_open = _missing_utf8_encoding_offenders("open('a.txt', 'r')\n", "synthetic.py")
    assert bad_sub and len(bad_rw) == 2 and bad_open, "注入缺 encoding 调用后守卫未全拦"


# ── 禁止绕过 persist.retire_lock 裸删 .lock 文件 ──
def _bare_lock_unlink_offenders(source: str, label: str) -> list[str]:
    """扫描对名称/属性/后缀含 ``lock`` 的对象直接调 ``.unlink()`` 的位置。"""
    tree = ast.parse(source)
    hits: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "unlink"):
            continue
        target_expr = ast.unparse(node.func.value)
        if "lock" in target_expr.lower():
            hits.append(
                f"{label}:{node.lineno} 裸删锁文件 `{target_expr}.unlink(...)` → 改用 heagent.pub.persist.retire_lock()"
            )
    return hits


def _lock_recovery_offenders(repo: Path) -> list[str]:
    """让静态预检和测试复用相同的检查范围。"""
    src = repo / "src" / "heagent"
    persist_path = (src / "pub" / "persist.py").resolve()
    scan_files = [
        *[p for p in sorted(src.rglob("*.py")) if p.resolve() != persist_path],
        *sorted((repo / "scripts").rglob("*.py")),
    ]
    offenders: list[str] = []
    for path in scan_files:
        label = path.relative_to(repo).as_posix()
        offenders.extend(_bare_lock_unlink_offenders(path.read_text(encoding="utf-8"), label))
    return offenders


def test_no_bare_lock_file_unlink() -> None:
    """``src/heagent``（除 ``pub/persist.py`` 本体）与 ``scripts/`` 禁止裸调 ``.unlink()`` 删除锁文件。

    锁文件回收必须先非阻塞持锁再删（``persist.retire_lock``），否则持有者仍锁在旧 inode 上、新写入者
    建出同路径新文件，跨进程互斥当场失效（历史在 store / ledger / 两个迁移脚本复发 3 次）。
    """
    offenders = _lock_recovery_offenders(TARGET_ROOT)
    assert offenders == [], "以下位置绕过 persist.retire_lock 裸删锁文件：\n  " + "\n  ".join(offenders)

    # 注入反证：复现 eca0d014^ ledger.py 与 f9d598b5^ migrate_state_to_userhome.py 两种历史形态。
    bad_ledger = _bare_lock_unlink_offenders("lock_path.unlink(missing_ok=True)\n", "ledger.py")
    bad_script = _bare_lock_unlink_offenders("lock.unlink()\n", "migrate.py")
    assert bad_ledger and bad_script, "注入裸删锁文件后守卫仍绿 ⇒ 这条判据没有牙齿"


# ── 禁止 tests/ 用 object.__new__ 绕过 __init__ ──
def _object_new_offenders(source: str, label: str) -> list[str]:
    """扫描测试代码中绕过构造器的 ``object.__new__(...)`` 调用。"""
    tree = ast.parse(source)
    hits: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "__new__"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "object"
        ):
            hits.append(
                f"{label}:{node.lineno} 使用了 `{ast.unparse(node)}` 绕过 __init__ → "
                "请用真实构造器构造被测对象（避免新增实例属性后测试静默断层）"
            )
    return hits


def _test_constructor_offenders(repo: Path) -> list[str]:
    """让静态预检和测试复用相同的检查范围。"""
    offenders: list[str] = []
    for path in sorted((repo / "tests").rglob("*.py")):
        label = path.relative_to(repo).as_posix()
        offenders.extend(_object_new_offenders(path.read_text(encoding="utf-8"), label))
    return offenders


def test_no_object_new_bypassing_init_in_tests() -> None:
    """``tests/`` 禁止用 ``object.__new__(Cls)`` 跳过 ``__init__`` 拼半成品对象。

    历史事故（2026-12-08 审计 L19）：``object.__new__(HttpAgentHandler)`` 漏掉 A1 新增的
    ``session_store``，孤立运行即炸 AttributeError 却被并行套件顺序掩护多轮。
    """
    offenders = _test_constructor_offenders(TARGET_ROOT)
    assert offenders == [], "以下测试绕过 __init__ 构造对象：\n  " + "\n  ".join(offenders)

    injected = _object_new_offenders("h = object.__new__(HttpAgentHandler)\n", "synthetic.py")
    assert injected, "注入 object.__new__ 后守卫仍绿 ⇒ 这条判据没有牙齿"
