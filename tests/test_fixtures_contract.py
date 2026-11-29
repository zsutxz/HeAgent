"""测试数据集中宿契约（Story 63.7 · Epic 80 补双向数据域判据）。

四条判据钉死 ``tests/fixtures/`` 是 ``tests/`` 树内唯一的静态测试数据存放点：

1. ``tests/`` 下任何非 ``.py`` 文件必须位于 ``fixtures/`` 内——数据散落即红并点名
   （``.heagent`` / ``__pycache__`` / ``.pytest_cache`` 是运行期产物，不参与判定）；
2. ``fixtures/README.md`` 的「数据域」**表格行**必须逐域登记（写法 `` `<域>/` ``，带反引号与尾斜杠，
   避免 ``tls`` 被 ``ws_tls`` 顺带命中而假通过；散文里提一句不算）；
3. ``fixtures/`` 下磁盘真实子目录集合必须与模块级白名单 ``_DATA_DOMAINS`` **双向相等**
   （少一个 = 新域无人看守；多一个 = 白名单留下的假声明）；
4. conftest 的 ``fixtures_dir`` fixture 必须解析到真实 fixtures 根（``__file__`` 锚定，
   与启动 CWD 无关），且 ``ws_tls`` 材料真实存在。

纪律（本条最容易被绕过的一处）：**新增数据域必须同时进 ``_DATA_DOMAINS`` 白名单与
``tests/fixtures/README.md``，否则本守卫对该域不设防**——只往磁盘加目录不改白名单，第 3 条判据
立刻转红逼你补；只改白名单不建目录，同样转红（反方向），白名单不会退化成无人校验的注释。
"""

from __future__ import annotations

from pathlib import Path

TESTS_ROOT = Path(__file__).resolve().parents[0]
FIXTURES_ROOT = TESTS_ROOT / "fixtures"

# 运行期产物目录：不参与数据宿判定（README「约定」节的口径）。
_RUNTIME_RESIDUE = {"__pycache__", ".heagent", ".pytest_cache"}

# ── 数据域白名单（唯一声明点） ──
#: `tests/fixtures/` 下**必须恰好存在**的子目录集合。新增域 = 建目录 + 登记本元组 +
#: 登记 `fixtures/README.md` 三件事一起做；任何一件漏掉都会被下方判据挡下。
_DATA_DOMAINS: tuple[str, ...] = (
    "ws_tls",
    "contract_baselines",
    "js",
    "tls",
    "run_snapshots",
)


def _candidate_files() -> list[Path]:
    files: list[Path] = []
    for path in TESTS_ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(TESTS_ROOT).parts
        if _RUNTIME_RESIDUE.intersection(rel_parts):
            continue
        files.append(path)
    return files


def _disk_data_domains() -> set[str]:
    """磁盘真源：`fixtures/` 下的真实数据域（只取目录，排除运行期残留）。

    刻意**不**排除点前缀目录：点前缀只是命名风格，不是运行期产物；排除它会让
    `fixtures/.legacy/` 这类域在双向判据与 stray 判据两侧都不可见（实测注入可静默通过）。
    """
    return {path.name for path in FIXTURES_ROOT.iterdir() if path.is_dir() and path.name not in _RUNTIME_RESIDUE}


def test_no_stray_data_files_outside_fixtures() -> None:
    """tests/ 下非 .py 文件必须住 fixtures/；散落即红并点名。"""
    stray = [p for p in _candidate_files() if p.suffix != ".py" and p.relative_to(TESTS_ROOT).parts[0] != "fixtures"]
    assert not stray, (
        f"发现 fixtures/ 之外的测试数据（迁入 tests/fixtures/<域>/，或为未清理的临时文件）: "
        f"{[str(p.relative_to(TESTS_ROOT)) for p in stray]}"
    )


def test_readme_registers_all_data_domains() -> None:
    """白名单里每个域都必须在 fixtures/README.md 的**表格行**里占一格（写成 `域/`）。

    判据刻意只看表格行（`|` 起头）：散文里顺带提一句不算登记——实测「删掉表格行、改在约定节
    散文里写一句」会让全文子串匹配假通过。
    """
    rows = [
        line
        for line in (FIXTURES_ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        if line.lstrip().startswith("|")
    ]
    missing = [domain for domain in _DATA_DOMAINS if not any(f"`{domain}/`" in row for row in rows)]
    assert not missing, f"tests/fixtures/README.md 的数据域表未登记这些域（表格里应写成 `域/`）: {missing}"


def test_disk_data_domains_match_whitelist() -> None:
    """双向判据：磁盘真实子目录集合 == 声明白名单，两侧都不许单飞。

    单向（`for domain in 白名单: domain in 磁盘`）只挡「白名单写了空域」，对「磁盘多了未登记的域」
    完全不设防——`fixtures/tls/` 长期就这么躺在判据之外。因此以磁盘为真源求双向差集：
    新增域未进白名单 ⇒ 红；白名单留了不存在的域 ⇒ 红。
    """
    on_disk = _disk_data_domains()
    declared = set(_DATA_DOMAINS)
    undeclared = sorted(on_disk - declared)
    phantom = sorted(declared - on_disk)
    assert not undeclared and not phantom, (
        "tests/fixtures/ 的数据域与 _DATA_DOMAINS 白名单不一致"
        f"（磁盘有而未声明: {undeclared}；声明了但磁盘没有: {phantom}）"
        " —— 新增数据域必须同时进白名单与 fixtures/README.md，否则本守卫对该域不设防"
    )


def test_fixtures_dir_fixture_resolves(fixtures_dir: Path) -> None:
    """fixtures_dir fixture 解析到真实根：__file__ 锚定 + ws_tls 材料在位。"""
    assert fixtures_dir == FIXTURES_ROOT
    assert (fixtures_dir / "ws_tls" / "cert.pem").is_file()
    assert (fixtures_dir / "contract_baselines" / "public_exports.json").is_file()
