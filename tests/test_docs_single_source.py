"""文档单源守卫：跨文档复述的固定事实串只允许出现在 canonical 位。

证据背景（2026-12-18 第三轮 correct）：固定工具执行链的完整四段式定义曾在
CLAUDE.md、framework §二图/§4.2/§4.12、architecture/engine、architecture/goal、architecture/call-chains
等处各存一份全文——违反 CLAUDE.md「项目事实一律外链不复述」纪律，改一处要同步七处。
收敛后 canonical = framework §4.12 约束行；CLAUDE.md 硬约束节是**代理指令形态**
（速查清单，不是事实复述）；图示/使用形态（数据流图、调用链图、goal 零旁路论证、
agent.md 的执行序详表）不计——守卫只钉「逐字完整定义串」。
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: 完整四段式定义串（反引号形态）——正文中每多一处就是一份会漂移的第二真相。
_CHAIN = "`PolicyEngine.evaluate()` → `ToolExecutor` → `SafetyGuard.check()` → handler"
_ALLOWED = {
    "docs/architecture/README.md": 1,  # canonical：§4.12 约束行，必须且仅一处完整定义
    "CLAUDE.md": 1,  # 代理指令形态：硬约束速查清单
}


def test_tool_chain_full_form_is_single_sourced() -> None:
    # 只扫架构文档面（CLAUDE.md + docs 顶层及各专题目录）；票树（docs/<goal>/）是需求
    # 上下文与只读归档，引用固定事实合法，不在守卫面内。
    doc_files = (
        REPO / "CLAUDE.md",
        *sorted((REPO / "docs").glob("*.md")),
        *(
            page
            for group in ("architecture", "guides", "development", "design")
            for page in (REPO / "docs" / group).glob("*.md")
        ),
    )
    hits = {
        p.relative_to(REPO).as_posix(): text.count(_CHAIN)
        for p in doc_files
        # 空白归一化：折叠换行与连续空白，跨行断开的复述串同样计入（否则换行即绕过守卫）。
        for text in [" ".join(p.read_text(encoding="utf-8").split())]
    }
    offenders = {name: n for name, n in hits.items() if n and name not in _ALLOWED}
    assert not offenders, f"执行链完整定义串出现第二真相（应外链 framework §4.12）：{offenders}"
    for name, expected in _ALLOWED.items():
        assert hits.get(name, 0) == expected, f"{name} 完整定义串应为 {expected} 处，实为 {hits.get(name, 0)}"
