"""输出契约与完成标记的纯函数（E86 P2 / P3）。

本模块只做**文本 → 结构**的判定，不碰 provider、不碰 run 状态、不写盘：
``agent/run_lifecycle`` 在 run 收尾（P2）与每轮迭代收尾（P3）时调用它们，据此决定「重问」还是「短路」。

三条函数各自的边界：

- :func:`extract_tagged_json`：从**最后一条** assistant 文本里取 ``<tag>…</tag>`` 之间的 JSON。
  标签缺失 / JSON 坏 / 顶层不是对象 ⇒ ``None``（**不抛**——「模型没按格式答」是常态而不是故障）。
- :func:`validate_payload`：按**内置固定 schema** 校验，返回**问题清单**（空 = 合规）。schema 刻意不进
  配置：可配置的契约会让判据与文档一起漂（E86-S01 的 Decision）。
- :func:`detect_marker`：只看文本**结尾 200 字符**（``_MARKER_TAIL_CHARS``）。为什么只看尾巴：完成标记
  中间被提及（「等拿到 DONE 后再跑」）不该短路，只有「最后一句宣告完成」才算。

默认关闭（``output_tag=""`` / ``completion_signal=""``）时三个函数都立即返回空结果，调用方据此零开销跳过。
"""

from __future__ import annotations

import json
import re
from typing import Any

#: 完成标记只扫结尾这么多字符：既够放下一句宣告，也不会被历史里的同名提及误触。
_MARKER_TAIL_CHARS = 200
#: 内置 schema 的必填键（``tag`` 是标签名，``payload`` 是模型自报的结构）。
_REQUIRED_KEYS = ("tag", "payload")
#: payload 里本仓消费的键：``declared_paths`` 是 ``scripts/verify_world.py ledger`` 的声明写集。
_DECLARED_PATHS_KEY = "declared_paths"


def _strip_code_fence(block: str) -> str:
    """去掉 ```json 围栏（模型最常见的「多此一举」），保留裸 JSON 文本。"""
    fenced = re.match(r"^\s*```[a-zA-Z0-9_-]*\s*\n(.*?)\n?\s*```\s*$", block, re.DOTALL)
    return fenced.group(1) if fenced else block


def extract_tagged_json(text: str, tag: str) -> dict[str, Any] | None:
    """取 ``<tag>…</tag>`` 里的 JSON 对象；缺失 / 坏 JSON / 顶层非对象 ⇒ ``None``（不抛）。

    取**最后一段**匹配：一次回答里若出现多个同名块，模型真正交付的是最后那段；``tag`` 为空 ⇒ 直接 ``None``
    （关闭档零扫描）。
    """
    if not tag or not text:
        return None
    pattern = re.compile(rf"<{re.escape(tag)}>(.*?)</{re.escape(tag)}>", re.DOTALL)
    matches = pattern.findall(text)
    if not matches:
        return None
    payload_text = _strip_code_fence(matches[-1]).strip()
    if not payload_text:
        return None
    try:
        payload = json.loads(payload_text)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def validate_payload(payload: dict[str, Any]) -> list[str]:
    """按内置 schema 校验，返回**问题清单**（空 = 合规）。

    规则（固定，不进配置）：

    1. ``tag`` / ``payload`` 两个键都在；
    2. ``tag`` 是非空字符串；
    3. ``payload`` 不是 ``None``；
    4. 若 ``payload`` 是对象且带 ``declared_paths``：它必须是字符串列表（ledger 拿它当声明写集比对，
       形状错了会让「干净」变成假象）。
    """
    problems: list[str] = []
    missing = [key for key in _REQUIRED_KEYS if key not in payload]
    if missing:
        problems.append(f"missing keys: {', '.join(missing)}")
    tag = payload.get("tag")
    if "tag" in payload and (not isinstance(tag, str) or not tag.strip()):
        problems.append("tag must be a non-empty string")
    if "payload" in payload and payload["payload"] is None:
        problems.append("payload must not be null")
    body = payload.get("payload")
    if isinstance(body, dict) and _DECLARED_PATHS_KEY in body:
        declared = body[_DECLARED_PATHS_KEY]
        if not isinstance(declared, list) or not all(isinstance(item, str) for item in declared):
            problems.append(f"payload.{_DECLARED_PATHS_KEY} must be a list of strings")
    return problems


def detect_marker(text: str, marker: str) -> str | None:
    """结尾 200 字符里出现 ``marker`` ⇒ 返回它（命中），否则 ``None``；``marker`` 空 ⇒ ``None``。"""
    if not marker or not text:
        return None
    return marker if marker in text[-_MARKER_TAIL_CHARS:] else None


__all__ = [
    "detect_marker",
    "extract_tagged_json",
    "validate_payload",
]
