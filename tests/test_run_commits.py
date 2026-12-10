"""run 事实三字段（E85 R1）：``RunSnapshot`` 的 commits / dirty_files / base_head 与旧快照兼容。

本 entry 只交付**字段 + 兼容判据**（采集属 85.2 的 ``engine/vcs_state.py``、收尾接线属 85.3），
故用例都只碰 ``RunSnapshot`` 本身，不起 engine / store，也不跑真 git。

钉死三件事：
1. 旧七字段 JSON（无新键）仍能 ``model_validate``，三字段取默认（``commits == []`` /
   ``dirty_files is None`` / ``base_head is None``）；
2. 三字段写进快照后能序列化回写、再读一致（``model_dump`` → ``model_validate`` 真往返），
   且 ``dirty_files=0``（真的干净）不会塌成 ``None``（未采集）；
3. 判据**有牙**：三字段确实进了 ``model_fields`` 且形状不合法时显性 ``ValidationError``——
   否则「旧快照能读」这条对「压根没加字段、键被 extra=ignore 吞掉」的实现也恒真。
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from heagent.engine import RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunSnapshot
from heagent.pub.types import Message, Role

#: 85.1 之前的「原七字段」= 旧快照 JSON 的键集（本 entry 新增的三字段不在其中）。
_LEGACY_FIELD_SET = {"context", "prompt", "system", "messages", "results", "final_answer", "error"}
#: 本 entry 新增的三字段（R1）；顺序与 store.py 的声明一致。
_FACT_FIELDS = ("commits", "dirty_files", "base_head")
_PROMPT = "跑一遍门禁并报告结果"


def _legacy_payload() -> dict[str, Any]:
    """造一份**只含原七字段**的快照 JSON（= 80.x 时代 ``RunStore.save`` 的落盘形状）。

    先按现行模型真造一份、再剥掉新键：这样「旧七字段」的口径由 ``RunSnapshot`` 自己派生，
    不会在测试里手抄一份和模型漂开的字面量。剥完立刻断言键集，防 85.2 / 85.3 再加字段时
    这例悄悄退化成「现行快照」而失去判据意义。
    """
    context = RunContext(run_id="6f1b2c3d4e5a4b6c8d9e0f1a2b3c4d5e", status=RunStatus.RUNNING, iteration=3)
    snapshot = RunSnapshot(
        context=context,
        prompt=_PROMPT,
        system="You are HeAgent.",
        messages=[Message(role=Role.USER, content=_PROMPT)],
    )
    payload = snapshot.model_dump(mode="json")
    for name in _FACT_FIELDS:
        payload.pop(name, None)
    assert set(payload) == _LEGACY_FIELD_SET, "旧快照形状漂了：这例必须只含原七字段"
    return payload


def test_legacy_seven_field_json_validates_with_new_field_defaults() -> None:
    """① 旧七字段 JSON 能 ``model_validate``，三字段各取默认值。"""
    payload = _legacy_payload()

    snapshot = RunSnapshot.model_validate(payload)

    assert snapshot.commits == []
    assert snapshot.dirty_files is None
    assert snapshot.base_head is None
    # 既有字段照旧读出：证明走的是正常反序列化（不是把整份 payload 当垃圾丢掉）。
    assert snapshot.prompt == _PROMPT
    assert snapshot.context.run_id == "6f1b2c3d4e5a4b6c8d9e0f1a2b3c4d5e"
    assert snapshot.messages[0].content == _PROMPT


@pytest.mark.parametrize(
    ("commits", "dirty_files", "base_head"),
    [
        # 有提交、有脏文件的 run。
        (["abc1234\tfeat(engine): 快照加 run 事实三字段", "def5678\ttest(engine): 补旧快照兼容用例"], 2, "0" * 40),
        # 干净 run：0 是「采集到了，确实没有改动」，不能塌成 None（未采集）。
        ([], 0, "f" * 40),
    ],
)
def test_fact_fields_survive_a_serialize_then_load_roundtrip(
    commits: list[str], dirty_files: int, base_head: str
) -> None:
    """② 三字段写进快照 → ``model_dump`` → ``model_validate`` 再读，值逐个一致。"""
    context = RunContext(run_id="a" * 32, status=RunStatus.COMPLETED, iteration=7)
    snapshot = RunSnapshot(
        context=context, prompt=_PROMPT, commits=commits, dirty_files=dirty_files, base_head=base_head
    )

    payload = snapshot.model_dump(mode="json")

    assert payload["commits"] == commits
    assert payload["dirty_files"] == dirty_files
    assert payload["base_head"] == base_head
    assert RunSnapshot.model_validate(payload) == snapshot
    # 落盘走的是 JSON 文本形态（``RunStore.save``），同一条往返也要成立。
    assert RunSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot


def test_fact_fields_are_real_model_fields_and_validate_shapes() -> None:
    """③ 有牙的反证：三字段是真字段、形状错即报错（防「键被 extra=ignore 吞掉」的假绿）。"""
    for name in _FACT_FIELDS:
        assert name in RunSnapshot.model_fields, f"{name} 没进 model_fields ⇒ 旧快照的键会被当垃圾吞掉"

    # 形态自检（不是牙）：pydantic v2 对可变默认本就深拷贝，这行恒真；真正的牙是上面那句
    # `name in RunSnapshot.model_fields`——没有它，「旧快照能读」对被 extra=ignore 吞掉的实现也恒真。
    first = RunSnapshot.model_validate(_legacy_payload())
    second = RunSnapshot.model_validate(_legacy_payload())
    assert first.commits is not second.commits

    # 形状不合法必须显性失败：若三字段没真加，这里的 extra 键只会被静默忽略、validate 照样成功。
    with pytest.raises(ValidationError):
        RunSnapshot.model_validate(_legacy_payload() | {"commits": "不是列表"})
    with pytest.raises(ValidationError):
        RunSnapshot.model_validate(_legacy_payload() | {"dirty_files": "两个"})
