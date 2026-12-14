"""无第三方依赖的静态契约预检（容器 / 裸环境里的第一手定位门）。

**为什么需要这一门**：本仓的硬约束（反向依赖、文件规模、cli 包布局、基线完整性、文档链接）都写在
``tests/test_architecture_contracts.py`` 与 ``tests/test_docs_links.py`` 里，但前者 ``import heagent``
⇒ 要求 pydantic / pydantic-settings 已装。在没有装依赖的环境里（沙箱容器、刚 clone 的机器、CI 的
lint job 早期阶段），这些约束会**整体失去守卫**：pytest 在收集阶段就 ImportError，红的信息是
「缺包」，而不是「哪条依赖越线」。

源码规则共用 ``_source_checks`` 的扫描范围和判据。文档链接检查直接调用标准库测试。
其他依赖运行时的契约仍由 pytest 执行。

1. **AST 搬运**（:func:`_load_contract_kernel`）：从契约测试里抽出常量表与纯函数内核
   （``FORBIDDEN_RUNTIME_IMPORTS`` / ``MAX_SOURCE_FILE_LINES`` / ``_module_imports`` …）后 exec。
   规则真源仍在测试里——测试改了规则本脚本跟着改，改到抽不出来就 fail loud（退出码 2，列出缺失名）。
2. **直接加载**（:func:`_load_docs_link_tests`）：``tests/test_docs_links.py`` 只依赖标准库，
   按路径加载后直接调用它的用例函数，不做第二份实现。

判定循环是手抄复刻（非搬运）：pytest 侧改了循环逻辑（如给扫描面加排除项）本脚本不会跟随，多数
表现为响亮假红而非假绿。

**判据不成立时一律 fail loud**：基线目录为空、常量抽不到、纯函数抽不到、用例集合为空，都算失败。
「glob 打不到文件 ⇒ 0 个问题」是这类脚本最容易踩的恒真陷阱（本仓已发生过一次），这里显式拒绝。

用法::

    python scripts/static_contract_check.py               # 全检，人读输出
    python scripts/static_contract_check.py --json        # 机器可读（门禁 / 上游脚本消费）
    python scripts/static_contract_check.py --self-check  # 注入反证：证明判据有牙

退出码：``0`` 全绿；``1`` 有判据不成立（逐条点名）；``2`` **搬运面失败**——常量 / 纯函数 / 白名单 /
快照抽不到、登记的包扫不到文件（契约测试或包结构变了，本脚本的搬运表过期）。按码区分的消费方
不用再把「真源结构变了」误分类成普通违例（2026-12-08 审查 M5）。
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from typing import NoReturn

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src" / "heagent"
CONTRACT_TEST = REPO_ROOT / "tests" / "test_architecture_contracts.py"
DOCS_LINK_TEST = REPO_ROOT / "tests" / "test_docs_links.py"
BASELINE_DIR = REPO_ROOT / "tests" / "fixtures" / "contract_baselines"
#: 五份基线的文件名清单真源（``SNAPSHOT_NAMES``）所在的快照脚本——同样纯 stdlib，可直接加载。
CONTRACT_SNAPSHOT = REPO_ROOT / "scripts" / "contract_snapshot.py"

#: 需要从契约测试里搬运的模块级常量（名字是测试里的真名，改测试改这里）。
_KERNEL_CONSTANTS = (
    "_FROZEN_GLOBAL_PATH_REPLACEMENTS",
    "_ENTRYPOINT_MODULES",
    "_ENTRY_LAYER_MODULES",
    "FORBIDDEN_RUNTIME_IMPORTS",
    "MAX_SOURCE_FILE_LINES",
)

#: 需要搬运的纯函数内核：导入识别器（含相对写法与 ``from 包 import 名`` 的别名展开）+ 包遍历器。
_KERNEL_FUNCTIONS = (
    "_module_prefixes",
    "_absolute_module",
    "_imported_roots",
    "_package_of",
    "_module_imports",
    "_package_modules",
    "_missing_utf8_encoding_offenders",
    "_source_checks",
    "_frozen_global_path_offenders",
    "_bare_is_symlink_offenders",
    "_object_new_offenders",
    "_bare_lock_unlink_offenders",
)

#: cli 布局白名单所在的用例（白名单本身在它的 ``assert actual == [...]`` 里）。
_CLI_LAYOUT_TEST = "test_cli_package_layout_is_pinned"

#: 注入反证用的样例源码（``from 包 import 名`` 形态：只收 ``node.module`` 的识别器对这条恒真）。
_INJECT_FORBIDDEN = "from heagent.cli import wiring\n"
_INJECT_ALLOWED = "from heagent.pub.types import Message\n"


def _rel(path: Path) -> str:
    """仓库相对路径（POSIX 分隔符），用于错误信息里点名。"""
    return path.relative_to(REPO_ROOT).as_posix()


def _fail_loud(message: str) -> NoReturn:
    """搬运面失败（真源结构变了 / 包结构漂移 / 扫描面空了）：消息上 stderr、退出码 2。

    与「判据不成立」的退出码 1 分开——``raise SystemExit("消息")`` 的字符串形态退出码恒为 1，
    文档承诺的 2 从未真的出现过（2026-12-08 审查 M5）。
    """
    print(message, file=sys.stderr)
    raise SystemExit(2)


def _load_contract_kernel() -> dict:
    """从契约测试里抽出常量与纯函数内核（不 import heagent ⇒ 不触发 pydantic 依赖）。

    抽取失败**不是**可以降级的情形：它意味着契约测试的结构变了、本脚本的搬运表过期，
    此时静默返回空内核会让相关判据全部恒真。因此直接 ``SystemExit(2)`` 并列出缺失名。
    """
    tree = ast.parse(CONTRACT_TEST.read_text(encoding="utf-8"))
    namespace: dict = {"ast": ast, "Path": Path, "SRC": SRC}
    # 与测试同表达式复算「已知模块表」（识别 ``from heagent import providers`` 这类别名形态用）。
    namespace["_KNOWN_MODULES"] = frozenset(
        entry
        for entry in (
            {path.relative_to(SRC).with_suffix("").as_posix().replace("/", ".") for path in SRC.rglob("*.py")}
            | {path.relative_to(SRC).as_posix().replace("/", ".") for path in SRC.rglob("*") if path.is_dir()}
        )
        if not entry.endswith(("__init__", "__main__"))
    )
    assigned: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            if node.name in _KERNEL_FUNCTIONS:
                module = ast.Module(body=[node], type_ignores=[])
                ast.fix_missing_locations(module)
                exec(compile(module, f"<{node.name}>", "exec"), namespace)
                assigned.add(node.name)
            continue
        target, value = _assignment_of(node)
        if target in _KERNEL_CONSTANTS and value is not None:
            expression = ast.Expression(body=value)
            ast.fix_missing_locations(expression)
            namespace[target] = eval(compile(expression, f"<{target}>", "eval"), namespace)
            assigned.add(target)
    missing = [name for name in (*_KERNEL_CONSTANTS, *_KERNEL_FUNCTIONS) if name not in assigned]
    if missing:
        _fail_loud(
            f"从 {_rel(CONTRACT_TEST)} 抽不到这些符号：{missing}——"
            "契约测试结构变了，请同步本脚本的搬运表（静默放行会让判据全部恒真）"
        )
    return namespace


def _assignment_of(node: ast.stmt) -> tuple[str | None, ast.expr | None]:
    """取一条赋值语句的 ``(目标名, 值表达式)``；带注解的 ``AnnAssign`` 同样处理。"""
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id, node.value
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id, node.value
    return None, None


def _kernel_offenders(kernel: dict, source: str, package: str) -> list[str]:
    """把一段源码文本喂给内核，返回它撞上的禁依赖（判据的纯函数形态，供 dry-run 与自检共用）。"""
    runtime, _typing_only = kernel["_module_imports"](source, package=package)
    forbidden = set(kernel["FORBIDDEN_RUNTIME_IMPORTS"].get(package, ()))
    return sorted(runtime & forbidden)


def _check_reverse_imports(kernel: dict) -> list[str]:
    """逐包复核 ``FORBIDDEN_RUNTIME_IMPORTS``：运行期（含函数体内）不得反向导入上层。

    每个登记的包**必须至少扫到一个文件**：包被改名 / 移动（``git mv network net``）而常量表没跟上时，
    ``_package_modules`` 扫 0 个文件 ⇒ 这条契约就地空转、整包失去守卫（2026-12-08 审查 M6；
    pytest 侧同一盲区由 ``test_no_reverse_dependency_on_agent`` 的存在性断言钉住）。
    """
    problems: list[str] = []
    for package, forbidden in kernel["FORBIDDEN_RUNTIME_IMPORTS"].items():
        modules = list(kernel["_package_modules"](package))
        if not modules:
            _fail_loud(
                f"FORBIDDEN_RUNTIME_IMPORTS 的 {package!r} 扫不到任何文件——"
                "包被改名 / 移动而常量表没跟上，这条契约已空转，拒绝放行"
            )
        for path in modules:
            runtime, _typing_only = kernel["_module_imports"](
                path.read_text(encoding="utf-8"), package=kernel["_package_of"](path)
            )
            problems.extend(f"{_rel(path)} → {target}" for target in sorted(runtime & set(forbidden)))
    return problems


def _check_source_file_size(kernel: dict, root: Path = SRC) -> list[str]:
    """``src/heagent/**/*.py`` 不得超过 ``MAX_SOURCE_FILE_LINES``（范围与契约用例逐字一致）。

    扫描面为空同样是 fail loud：「glob 打不到文件 ⇒ 0 个问题」正是本模块声明要防的恒真陷阱
    （2026-12-08 审查 L16 顺带补上）。``root`` 参数供 ``--self-check`` 注入反证用。
    """
    limit = kernel["MAX_SOURCE_FILE_LINES"]
    paths = sorted(root.rglob("*.py"))
    if not paths:
        shown = _rel(root) if root == SRC else str(root)
        _fail_loud(f"{shown} 下扫不到任何 .py——扫描面空了，拒绝放行")
    problems: list[str] = []
    for path in paths:
        count = len(path.read_text(encoding="utf-8").splitlines())
        if count > limit:
            shown = _rel(path) if root == SRC else str(path)
            problems.append(f"{shown}: {count} 行 > {limit}")
    return problems


def _layout_problems(expected: list[str], actual: list[str]) -> list[str]:
    """布局白名单与实盘子模块集合的双向差集（两个方向都要报：多一个与少一个都是漂移）。"""
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    problems = [f"白名单里有、盘上没有：{name}" for name in missing]
    problems.extend(f"盘上有、白名单没有：{name}" for name in unexpected)
    return problems


def _cli_layout_whitelist(tree: ast.Module) -> list[str]:
    """从 ``test_cli_package_layout_is_pinned`` 的断言里取出 cli 子模块白名单（真源在测试里）。

    提取判据 = 该函数里**最长的**全字符串列表字面量（List 或 tuple，30 个子模块远长于同函数里的
    goal 4 项清单）；并列最长即 fail loud——真源歧义时拒绝猜（2026-12-08 审查 L14：旧判据「第一条
    字符串列表」会被真断言之前插入的别的列表骗走，或把 List 改成 tuple 后误报 26 条假红）。
    """
    function_defs = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    func = next((node for node in function_defs if node.name == _CLI_LAYOUT_TEST), None)
    if func is None:
        _fail_loud(f"{_rel(CONTRACT_TEST)} 里找不到 {_CLI_LAYOUT_TEST}——白名单真源没了，拒绝放行")
    best: list[str] | None = None
    for node in ast.walk(func):
        if not isinstance(node, ast.Assert) or not isinstance(node.test, ast.Compare):
            continue
        for comparator in (*node.test.comparators, node.test.left):
            if not isinstance(comparator, (ast.List, ast.Tuple)):
                continue
            try:
                values = [ast.literal_eval(element) for element in comparator.elts]
            except (ValueError, SyntaxError):
                continue
            if values and all(isinstance(value, str) for value in values):
                if best is not None and len(values) == len(best):
                    _fail_loud(f"{_CLI_LAYOUT_TEST} 里有两条等长的字符串列表断言——白名单真源歧义，拒绝猜")
                if best is None or len(values) > len(best):
                    best = list(values)
    if best is None:
        _fail_loud(f"{_CLI_LAYOUT_TEST} 里找不到字符串列表断言——白名单真源没了，拒绝放行")
    return best


def _goal_layout_whitelist(tree: ast.Module) -> list[str]:
    """取 ``cli/goal/`` 子包白名单：按 ``assert goal_modules == [...]`` 的变量名定位（真源在测试里）。

    pytest 侧专门钉了 goal 子包（audit H6·2）；预检漏掉它时，往 ``cli/goal/`` 塞新文件会
    「预检第 0 门绿、pytest 红」（2026-12-08 审查 M7）。
    """
    function_defs = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    func = next((node for node in function_defs if node.name == _CLI_LAYOUT_TEST), None)
    if func is None:
        _fail_loud(f"{_rel(CONTRACT_TEST)} 里找不到 {_CLI_LAYOUT_TEST}——goal 白名单真源没了，拒绝放行")
    for node in ast.walk(func):
        if not isinstance(node, ast.Assert) or not isinstance(node.test, ast.Compare):
            continue
        left, comparators = node.test.left, node.test.comparators
        if (
            isinstance(left, ast.Name)
            and left.id == "goal_modules"
            and comparators
            and isinstance(comparators[0], (ast.List, ast.Tuple))
        ):
            values = [ast.literal_eval(element) for element in comparators[0].elts]
            if values and all(isinstance(value, str) for value in values):
                return list(values)
    _fail_loud(f"{_CLI_LAYOUT_TEST} 里找不到 goal_modules 断言——goal 子包白名单真源没了，拒绝放行")


def _check_cli_layout() -> list[str]:
    """``cli/*.py`` 与 ``cli/goal/*.py`` 各自与白名单双向严格相等（新增/改名入口子模块必须先改白名单）。"""
    tree = ast.parse(CONTRACT_TEST.read_text(encoding="utf-8"))
    problems = _layout_problems(
        _cli_layout_whitelist(tree),
        sorted(path.stem for path in (SRC / "cli").glob("*.py") if path.stem != "__init__"),
    )
    problems.extend(
        _layout_problems(
            _goal_layout_whitelist(tree),
            sorted(path.stem for path in (SRC / "cli" / "goal").glob("*.py") if path.stem != "__init__"),
        )
    )
    return problems


def _source_class_index() -> dict[str, set[str]]:
    """``模块名 → 该类里定义的类名集合``（异常基线交叉校验用；纯 AST，不 import）。"""
    index: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC).with_suffix("").as_posix().replace("/", ".")
        module = f"heagent.{relative}".removesuffix(".__init__")
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:  # 语法坏掉即失败，不跳过（跳过等于少扫一片还判绿）
            _fail_loud(f"{_rel(path)} 语法错误：{exc}")
        index[module] = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    return index


def _missing_classes(payload: object, index: dict[str, set[str]]) -> list[str]:
    """``exception_types.json`` 的 ``classes[]`` 是否仍逐条存在于源码（模块 + 类名双命中）。

    payload 结构不对（缺 ``classes`` 列表）同样报出来：那是基线文件坏了，不是「0 个问题」。
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("classes"), list):
        return ["结构变了：缺少 classes 列表（基线文件损坏或格式换代）"]
    entries = payload["classes"]
    if not entries:
        # 空清单等于「不校验任何异常类」，是最隐蔽的假绿形态：文件在、解析过、断言全真。
        return ["classes 为空：异常基线退化成恒真（等于不校验任何类）"]
    problems: list[str] = []
    for position, entry in enumerate(entries):
        if not isinstance(entry, dict):
            problems.append(f"第 {position} 条不是对象：{entry!r}")
            continue
        module = entry.get("module")
        name = entry.get("name")
        if not isinstance(module, str) or not isinstance(name, str):
            problems.append(f"条目字段不全：{entry!r}")
        elif name not in index.get(module, set()):
            problems.append(f"{module}.{name}: 基线里有、源码里找不到")
    return problems


def _baseline_names() -> dict[str, str]:
    """五份基线的文件名清单，**复用** ``scripts/contract_snapshot.py`` 的 ``SNAPSHOT_NAMES``。

    在这里复制第二份清单必然与快照脚本分叉：快照那边新增一份基线，预检这边仍只认旧的
    ⇒ 少扫一份还判绿。抽不到就 fail loud，与内核抽取同一立场。
    """
    spec = importlib.util.spec_from_file_location("_heagent_contract_snapshot", CONTRACT_SNAPSHOT)
    if spec is None or spec.loader is None:
        _fail_loud(f"加载不到 {_rel(CONTRACT_SNAPSHOT)}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    names = getattr(module, "SNAPSHOT_NAMES", None)
    if not isinstance(names, dict) or not names:
        _fail_loud(f"{_rel(CONTRACT_SNAPSHOT)} 里抽不到 SNAPSHOT_NAMES——基线清单真源没了，拒绝放行")
    return {str(key): str(value) for key, value in names.items()}


def _baseline_gaps(found: set[str], expected: dict[str, str]) -> list[str]:
    """基线目录与 ``SNAPSHOT_NAMES`` 的**双向**差集：缺一份与多一份都是漂移（与布局白名单同口径）。"""
    wanted = set(expected.values())
    problems = [f"{name}: 基线缺失（SNAPSHOT_NAMES 要求它在）" for name in sorted(wanted - found)]
    problems.extend(f"{name}: 未在 SNAPSHOT_NAMES 登记（基线目录里的孤儿文件）" for name in sorted(found - wanted))
    return problems


def _check_baselines() -> list[str]:
    """五份契约基线：齐全（不缺、不留孤儿）+ JSON 可解析 + 异常类型基线逐条对得上源码。"""
    files = sorted(BASELINE_DIR.glob("*.json"))
    problems: list[str] = _baseline_gaps({path.name for path in files}, _baseline_names())
    index: dict[str, set[str]] | None = None
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{path.name}: 解析失败（{exc}）")
            continue
        if path.name == "exception_types.json":
            index = _source_class_index() if index is None else index
            problems.extend(f"{path.name}: {line}" for line in _missing_classes(payload, index))
    return problems


def _load_docs_link_tests(path: Path = DOCS_LINK_TEST) -> dict[str, object]:
    """按路径加载 ``tests/test_docs_links.py``（只依赖标准库 ⇒ 零依赖环境同样可跑）。"""
    spec = importlib.util.spec_from_file_location("_heagent_docs_link_contract", path)
    if spec is None or spec.loader is None:
        _fail_loud(f"加载不到 {_rel(path) if path == DOCS_LINK_TEST else path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {name: value for name, value in vars(module).items() if name.startswith("test_") and callable(value)}


def _brief(text: str, limit: int = 200) -> str:
    """把断言信息压成一行（空白折叠后截断）。

    不能只取 ``splitlines()[0]``：多行断言的首行往往只是标题（「跨文件链接失效:」），
    点名的文件在第二行——那样报错等于没点名。裸 ``assert x`` 的 message 是空串，这里给占位。
    """
    collapsed = " ".join(text.split())
    return collapsed[:limit] if collapsed else "（无断言信息）"


def _check_docs_links(path: Path = DOCS_LINK_TEST) -> list[str]:
    """直接跑文档链接契约的五个用例（锚点、跨文件链接、todo 池位置、framework 目录树）。

    用例抛**非 AssertionError**（长出 fixture 参数 ⇒ TypeError、新增 heagent import ⇒ 裸环境
    ImportError）也要点名到用例，而不是炸掉整份预检、把前四类已算出的结果全部丢掉
    （2026-12-08 审查 L15）。``path`` 参数供 ``--self-check`` 注入反证用。
    """
    tests = _load_docs_link_tests(path)
    if not tests:
        shown = _rel(DOCS_LINK_TEST) if path == DOCS_LINK_TEST else str(path)
        return [f"{shown}: 里没有可调用的 test_*——用例集合空了，拒绝放行"]
    problems: list[str] = []
    for name, case in sorted(tests.items()):
        try:
            case()
        except AssertionError as exc:
            problems.append(f"{name}: {_brief(str(exc))}")
        except Exception as exc:  # 用例自身的异常类型也要点名，不炸整份预检
            problems.append(f"{name}: 用例抛 {type(exc).__name__}：{_brief(str(exc))}")
    return problems


def _run_checks() -> dict[str, list[str]]:
    """按「越便宜越先跑」的顺序跑静态判据，返回 ``标签 → 问题清单``。"""
    kernel = _load_contract_kernel()
    try:
        source_checks = kernel["_source_checks"](REPO_ROOT)
    except (ValueError, SyntaxError, OSError) as exc:
        _fail_loud(f"源码扫描失败：{exc}")
    return {
        "reverse imports": _check_reverse_imports(kernel),
        "source file size": _check_source_file_size(kernel),
        "cli package layout": _check_cli_layout(),
        "contract baselines": _check_baselines(),
        "docs links": _check_docs_links(),
        **source_checks,
    }


def _report(results: dict[str, list[str]], *, as_json: bool) -> int:
    """打印结果并给退出码；``--json`` 供门禁/上层脚本消费（人读格式只用于排查）。"""
    failed = {label: problems for label, problems in results.items() if problems}
    if as_json:
        payload = {"verdict": "PASS" if not failed else "FAIL", "checks": results}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        total = len(results)
        for index, (label, problems) in enumerate(results.items(), start=1):
            state = "OK" if not problems else f"{len(problems)} 处"
            print(f"[{index}/{total}] {label}: {state}")
            for line in problems:
                print(f"    ✗ {line}")
        print("VERDICT:", "PASS" if not failed else "FAIL")
    return 0 if not failed else 1


def _self_check() -> int:
    """注入反证：故意造出违规样本，证明每条判据**抓得到**、且不误伤合法写法。

    没有这一步，静态预检很容易退化成「永远 PASS 的摆设」——本仓先例是「基线目录写成不存在的路径，
    glob 返回空 ⇒ 解析失败 0 ⇒ 假绿」。这里把「有牙」本身变成可执行断言。
    """
    kernel = _load_contract_kernel()
    forbidden_hit = _kernel_offenders(kernel, _INJECT_FORBIDDEN, "engine")
    allowed_hit = _kernel_offenders(kernel, _INJECT_ALLOWED, "engine")
    layout_diff = _layout_problems(["wiring"], ["wiring", "ghost_module"])
    layout_same = _layout_problems(["wiring"], ["wiring"])
    class_gap = _missing_classes({"classes": [{"module": "heagent.pub.types", "name": "NoSuchClass"}]}, {})
    known_classes = {"heagent.pub.types": {"Message"}}
    class_ok = _missing_classes({"classes": [{"module": "heagent.pub.types", "name": "Message"}]}, known_classes)
    expected_baselines = {"public": "public_exports.json", "exceptions": "exception_types.json"}
    gaps_missing = _baseline_gaps({"public_exports.json"}, expected_baselines)
    gaps_extra = _baseline_gaps({"public_exports.json", "stray.json"}, expected_baselines)
    gaps_ok = _baseline_gaps({"public_exports.json", "exception_types.json"}, expected_baselines)
    classes_empty = _missing_classes({"classes": []}, {})
    classes_broken = _missing_classes({"classes": ["not-an-object"]}, {})
    extra_cases = _self_check_teeth(kernel)
    cases = (
        ("反向依赖抓得到 from-包别名形态", forbidden_hit != []),
        ("反向依赖不误伤 pub 合法导入", allowed_hit == []),
        ("cli 布局差异双向抓得到", layout_diff != []),
        ("cli 布局相同不误报", layout_same == []),
        ("异常基线漏登抓得到", class_gap != []),
        ("异常基线齐备不误报", class_ok == []),
        ("异常基线缺 classes 时（空清单）抓得到", classes_empty != []),
        ("异常基线条目不是对象时抓得到", classes_broken != []),
        ("基线少一份抓得到", gaps_missing != []),
        ("基线目录有未登记文件抓得到", gaps_extra != []),
        ("基线清单齐备不误报", gaps_ok == []),
        *extra_cases,
    )
    for label, ok in cases:
        print(f"{'PASS' if ok else 'FAIL'} self-check: {label}")
    return 0 if all(ok for _label, ok in cases) else 1


def _source_check_examples(kernel: dict) -> list[tuple[str, bool]]:
    """验证各规则的作用范围、替代写法和空目录保护。"""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        for name, source in {
            "src/heagent/pub/persist.py": "def is_link_or_junction(p): return p.is_symlink()\nlock.unlink()",
            "src/heagent/sample.py": "lock_path.unlink(missing_ok=True)",
            "scripts/sample.py": "subprocess.run(command, text=True)\nlock.unlink()",
            "examples/sample.py": "from heagent.config import GLOBAL_SETTING_FILE\np.is_symlink()",
            "tests/sample.py": "handler = object.__new__(HttpAgentHandler)\nf.write_text('hello')",
        }.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        scan = kernel["_source_checks"]
        actual = {key: [hit.split(maxsplit=1)[0].split(":", 1) for hit in hits] for key, hits in scan(repo).items()}
        expected = {
            "text encoding": [["scripts/sample.py", "1"], ["tests/sample.py", "2"]],
            "test constructors": [["tests/sample.py", "1"]],
            "lock recovery": [["src/heagent/sample.py", "1"], ["scripts/sample.py", "2"]],
            "global paths": [["examples/sample.py", "1"]],
            "link checks": [["examples/sample.py", "2"]],
        }
        cases = [(f"源码检查定位 {key}", actual.get(key) == value) for key, value in expected.items()]
        sample = repo / "tests/sample.py"
        sample.write_text("handler = HttpAgentHandler(provider, settings)", encoding="utf-8")
        cases.append(("真实构造器不误报", not scan(repo)["test constructors"]))
        sample.unlink()
        try:
            scan(repo)
        except ValueError as exc:
            cases.append(("测试目录为空时拒绝放行", "tests/" in str(exc)))
        else:
            cases.append(("测试目录为空时拒绝放行", False))
        return cases


def _self_check_teeth(kernel: dict) -> list[tuple[str, bool]]:
    """文件规模比较、cli 白名单提取、文档链接用例加载三条「真实执行路径」的注入反证（审查 L16）。

    旧 self-check 只覆盖纯函数助手；这三类的逻辑写反（如 ``count < limit``）时旧自检与门禁全绿。
    """
    cases: list[tuple[str, bool]] = []

    cases.extend(_source_check_examples(kernel))

    # _fail_loud 的退出码契约：搬运面失败必须退出 2（M5）。
    try:
        _fail_loud("self-check 注入")
    except SystemExit as exc:
        cases.append(("搬运面失败退出码为 2（不是 1）", exc.code == 2))
    else:
        cases.append(("搬运面失败退出码为 2（不是 1）", False))

    # 文件规模：超限抓得到、恰在限上不误报、扫描面为空 fail loud。
    limit = kernel["MAX_SOURCE_FILE_LINES"]
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        (root / "big.py").write_text("\n" * (limit + 1), encoding="utf-8")
        (root / "edge.py").write_text("\n" * limit, encoding="utf-8")
        size_problems = _check_source_file_size(kernel, root=root)
        cases.append(("文件规模超限抓得到", len(size_problems) == 1 and "big.py" in size_problems[0]))
        cases.append(("文件规模恰在限上不误报", "edge.py" not in size_problems[0] if size_problems else False))
        empty = Path(raw) / "empty"
        empty.mkdir()
        try:
            _check_source_file_size(kernel, root=empty)
        except SystemExit:
            cases.append(("文件规模扫描面为空 fail loud", True))
        else:
            cases.append(("文件规模扫描面为空 fail loud", False))

    # cli 白名单提取：真断言之前的短列表诱饵骗不走；清单从 List 改成 tuple 仍抽得到。
    real_names = [f"module_{index}" for index in range(30)]
    listed = ", ".join(f'"{name}"' for name in real_names)
    plain = (
        "def test_cli_package_layout_is_pinned() -> None:\n"
        "    assert actual == ['ghost-decoy']\n"
        "    assert actual == [\n" + listed + "\n    ]\n"
    )
    tupled = (
        "def test_cli_package_layout_is_pinned() -> None:\n"
        "    assert actual == ('ghost-decoy',)\n"
        "    assert actual == (\n" + listed + "\n    )\n"
    )
    try:
        extracted_plain = _cli_layout_whitelist(ast.parse(plain))
    except SystemExit:
        extracted_plain = []
    cases.append(("cli 白名单提取不被短列表诱饵骗走", extracted_plain == real_names))
    try:
        extracted_tupled = _cli_layout_whitelist(ast.parse(tupled))
    except SystemExit:
        extracted_tupled = []
    cases.append(("cli 白名单改写为 tuple 仍抽得到", extracted_tupled == real_names))

    # 文档链接：断言失败与非 AssertionError 都点名到用例，不炸整份预检（L15）。
    with tempfile.TemporaryDirectory() as raw:
        module = Path(raw) / "synthetic_docs_links.py"
        module.write_text(
            "def test_docs_link_boom() -> None:\n"
            "    assert False, 'injected breakage'\n\n\n"
            "def test_docs_link_bang() -> None:\n"
            "    raise TypeError('not an assertion')\n",
            encoding="utf-8",
        )
        link_problems = _check_docs_links(path=module)
        cases.append(("文档链接断言失败点名到用例", any("boom" in line for line in link_problems)))
        cases.append(("文档链接非断言异常也点名到用例", any("TypeError" in line for line in link_problems)))

    return cases


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="static_contract_check.py",
        description="无第三方依赖的静态契约预检（反向依赖 / 文件规模 / cli 布局 / 基线完整性 / 文档链接）。",
    )
    parser.add_argument("--json", action="store_true", help="机器可读输出（verdict + 逐条判据的问题清单）")
    parser.add_argument("--self-check", action="store_true", help="注入反证：证明判据抓得到违规、且不误伤合法写法")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    if args.self_check:
        return _self_check()
    return _report(_run_checks(), as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
