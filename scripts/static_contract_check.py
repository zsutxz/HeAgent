"""无第三方依赖的静态契约预检（容器 / 裸环境里的第一手定位门）。

**为什么需要这一门**：本仓的硬约束（反向依赖、文件规模、cli 包布局、基线完整性、文档链接）都写在
``tests/test_architecture_contracts.py`` 与 ``tests/test_docs_links.py`` 里，但前者 ``import heagent``
⇒ 要求 pydantic / pydantic-settings 已装。在没有装依赖的环境里（沙箱容器、刚 clone 的机器、CI 的
lint job 早期阶段），这些约束会**整体失去守卫**：pytest 在收集阶段就 ImportError，红的信息是
「缺包」，而不是「哪条依赖越线」。

本脚本用两条零依赖路径把同一批约束复算一遍，**不引入第二份规则**：

1. **AST 搬运**（:func:`_load_contract_kernel`）：从契约测试里抽出常量表与纯函数内核
   （``FORBIDDEN_RUNTIME_IMPORTS`` / ``MAX_SOURCE_FILE_LINES`` / ``_module_imports`` …）后 exec。
   规则真源仍在测试里——测试改了规则本脚本跟着改，改到抽不出来就 fail loud（``SystemExit`` 列出缺失名）。
2. **直接加载**（:func:`_load_docs_link_tests`）：``tests/test_docs_links.py`` 只依赖标准库，
   按路径加载后直接调用它的用例函数，不做第二份实现。

**判据不成立时一律 fail loud**：基线目录为空、常量抽不到、纯函数抽不到、用例集合为空，都算失败。
「glob 打不到文件 ⇒ 0 个问题」是这类脚本最容易踩的恒真陷阱（本仓已发生过一次），这里显式拒绝。

用法::

    python scripts/static_contract_check.py               # 全检，人读输出
    python scripts/static_contract_check.py --json        # 机器可读（门禁 / 上游脚本消费）
    python scripts/static_contract_check.py --self-check  # 注入反证：证明判据有牙

退出码：``0`` 全绿；``1`` 有判据不成立（逐条点名）；``2`` 内核抽取失败（契约测试结构变了）。
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src" / "heagent"
CONTRACT_TEST = REPO_ROOT / "tests" / "test_architecture_contracts.py"
DOCS_LINK_TEST = REPO_ROOT / "tests" / "test_docs_links.py"
BASELINE_DIR = REPO_ROOT / "tests" / "fixtures" / "contract_baselines"
#: 五份基线的文件名清单真源（``SNAPSHOT_NAMES``）所在的快照脚本——同样纯 stdlib，可直接加载。
CONTRACT_SNAPSHOT = REPO_ROOT / "scripts" / "contract_snapshot.py"

#: 需要从契约测试里搬运的模块级常量（名字是测试里的真名，改测试改这里）。
_KERNEL_CONSTANTS = (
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
)

#: cli 布局白名单所在的用例（白名单本身在它的 ``assert actual == [...]`` 里）。
_CLI_LAYOUT_TEST = "test_cli_package_layout_is_pinned"

#: 注入反证用的样例源码（``from 包 import 名`` 形态：只收 ``node.module`` 的识别器对这条恒真）。
_INJECT_FORBIDDEN = "from heagent.cli import wiring\n"
_INJECT_ALLOWED = "from heagent.pub.types import Message\n"


def _rel(path: Path) -> str:
    """仓库相对路径（POSIX 分隔符），用于错误信息里点名。"""
    return path.relative_to(REPO_ROOT).as_posix()


def _load_contract_kernel() -> dict:
    """从契约测试里抽出常量与纯函数内核（不 import heagent ⇒ 不触发 pydantic 依赖）。

    抽取失败**不是**可以降级的情形：它意味着契约测试的结构变了、本脚本的搬运表过期，
    此时静默返回空内核会让五条判据全部恒真。因此直接 ``SystemExit(2)`` 并列出缺失名。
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
        raise SystemExit(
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
    """逐包复核 ``FORBIDDEN_RUNTIME_IMPORTS``：运行期（含函数体内）不得反向导入上层。"""
    problems: list[str] = []
    for package, forbidden in kernel["FORBIDDEN_RUNTIME_IMPORTS"].items():
        for path in kernel["_package_modules"](package):
            runtime, _typing_only = kernel["_module_imports"](
                path.read_text(encoding="utf-8"), package=kernel["_package_of"](path)
            )
            problems.extend(f"{_rel(path)} → {target}" for target in sorted(runtime & set(forbidden)))
    return problems


def _check_source_file_size(kernel: dict) -> list[str]:
    """``src/heagent/**/*.py`` 不得超过 ``MAX_SOURCE_FILE_LINES``（范围与契约用例逐字一致）。"""
    limit = kernel["MAX_SOURCE_FILE_LINES"]
    problems: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        count = len(path.read_text(encoding="utf-8").splitlines())
        if count > limit:
            problems.append(f"{_rel(path)}: {count} 行 > {limit}")
    return problems


def _layout_problems(expected: list[str], actual: list[str]) -> list[str]:
    """布局白名单与实盘子模块集合的双向差集（两个方向都要报：多一个与少一个都是漂移）。"""
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    problems = [f"白名单里有、盘上没有：{name}" for name in missing]
    problems.extend(f"盘上有、白名单没有：{name}" for name in unexpected)
    return problems


def _cli_layout_whitelist(tree: ast.Module) -> list[str]:
    """从 ``test_cli_package_layout_is_pinned`` 的断言里取出 cli 子模块白名单（真源在测试里）。"""
    function_defs = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    func = next((node for node in function_defs if node.name == _CLI_LAYOUT_TEST), None)
    if func is None:
        raise SystemExit(f"{_rel(CONTRACT_TEST)} 里找不到 {_CLI_LAYOUT_TEST}——白名单真源没了，拒绝放行")
    for node in ast.walk(func):
        if not isinstance(node, ast.Assert) or not isinstance(node.test, ast.Compare):
            continue
        for comparator in node.test.comparators:
            if not isinstance(comparator, ast.List):
                continue
            values = [ast.literal_eval(element) for element in comparator.elts]
            if values and all(isinstance(value, str) for value in values):
                return list(values)
    raise SystemExit(f"{_CLI_LAYOUT_TEST} 里找不到字符串列表断言——白名单真源没了，拒绝放行")


def _check_cli_layout() -> list[str]:
    """``src/heagent/cli/*.py`` 与白名单双向严格相等（新增/改名入口子模块必须先改白名单）。"""
    tree = ast.parse(CONTRACT_TEST.read_text(encoding="utf-8"))
    expected = _cli_layout_whitelist(tree)
    actual = sorted(path.stem for path in (SRC / "cli").glob("*.py") if path.stem != "__init__")
    return _layout_problems(expected, actual)


def _source_class_index() -> dict[str, set[str]]:
    """``模块名 → 该类里定义的类名集合``（异常基线交叉校验用；纯 AST，不 import）。"""
    index: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC).with_suffix("").as_posix().replace("/", ".")
        module = f"heagent.{relative}".removesuffix(".__init__")
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:  # 语法坏掉即失败，不跳过（跳过等于少扫一片还判绿）
            raise SystemExit(f"{_rel(path)} 语法错误：{exc}") from exc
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
        raise SystemExit(f"加载不到 {_rel(CONTRACT_SNAPSHOT)}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    names = getattr(module, "SNAPSHOT_NAMES", None)
    if not isinstance(names, dict) or not names:
        raise SystemExit(f"{_rel(CONTRACT_SNAPSHOT)} 里抽不到 SNAPSHOT_NAMES——基线清单真源没了，拒绝放行")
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


def _load_docs_link_tests() -> dict[str, object]:
    """按路径加载 ``tests/test_docs_links.py``（只依赖标准库 ⇒ 零依赖环境同样可跑）。"""
    spec = importlib.util.spec_from_file_location("_heagent_docs_link_contract", DOCS_LINK_TEST)
    if spec is None or spec.loader is None:
        raise SystemExit(f"加载不到 {_rel(DOCS_LINK_TEST)}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {
        name: value for name, value in vars(module).items() if name.startswith("test_") and callable(value)
    }


def _brief(text: str, limit: int = 200) -> str:
    """把断言信息压成一行（空白折叠后截断）。

    不能只取 ``splitlines()[0]``：多行断言的首行往往只是标题（「跨文件链接失效:」），
    点名的文件在第二行——那样报错等于没点名。裸 ``assert x`` 的 message 是空串，这里给占位。
    """
    collapsed = " ".join(text.split())
    return collapsed[:limit] if collapsed else "（无断言信息）"


def _check_docs_links() -> list[str]:
    """直接跑文档链接契约的五个用例（锚点、跨文件链接、todo 池位置、framework 目录树）。"""
    tests = _load_docs_link_tests()
    if not tests:
        return [f"{_rel(DOCS_LINK_TEST)}: 里没有可调用的 test_*——用例集合空了，拒绝放行"]
    problems: list[str] = []
    for name, case in sorted(tests.items()):
        try:
            case()
        except AssertionError as exc:
            problems.append(f"{name}: {_brief(str(exc))}")
    return problems


def _run_checks() -> dict[str, list[str]]:
    """按「越便宜越先跑」的顺序跑五条静态判据，返回 ``标签 → 问题清单``。"""
    kernel = _load_contract_kernel()
    return {
        "reverse imports": _check_reverse_imports(kernel),
        "source file size": _check_source_file_size(kernel),
        "cli package layout": _check_cli_layout(),
        "contract baselines": _check_baselines(),
        "docs links": _check_docs_links(),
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
    )
    for label, ok in cases:
        print(f"{'PASS' if ok else 'FAIL'} self-check: {label}")
    return 0 if all(ok for _label, ok in cases) else 1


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
