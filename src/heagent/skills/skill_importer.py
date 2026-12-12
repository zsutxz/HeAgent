"""把清单声明的 BMad 技能包导入本地 HeAgent 技能目录。"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from heagent.pub.persist import atomic_write_text, is_link_or_junction
from heagent.skills.skill_packages import SkillCatalog, SkillPackage
from heagent.tools.path_safety import WorkspacePathError, open_text_under_root, resolve_under_root


class SkillImportError(ValueError):
    """清单无法在无歧义、无丢失的前提下导入时抛出。"""

    def __init__(self, skill_id: str, reason: str) -> None:
        self.skill_id = skill_id
        self.reason = reason
        super().__init__(f"Skill import '{skill_id}': {reason}")


class SkillManifestEntry(BaseModel):
    """BMad 技能清单中的一行。"""

    model_config = ConfigDict(extra="forbid")

    canonical_id: str
    name: str = ""
    description: str = ""
    module: str = ""
    path: str


class SkillLockEntry(BaseModel):
    """Immutable source and content metadata recorded after import.

    ``resources`` 是本包**逐文件**的内容钉（相对 POSIX 路径 → sha256，覆盖 ``SKILL.md`` 与
    ``references`` / ``templates`` / ``assets`` / ``scripts`` 下的全部常规文件）；``source_hash``
    仍只是**源 ``SKILL.md``** 的摘要（导入幂等的判据）。读侧由
    :meth:`~heagent.skills.skill_packages.SkillPackage._imported_hashes` 逐资源比对——即把凭据从
    「只钉入口」补成「钉整棵包」（活动台账 A1④）。
    **老 lock**（本字段缺失）解析为 ``{}`` ⇒ 读取行为与改动前逐字节一致，下一次导入自动补齐。
    """

    canonical_id: str
    source_id: str
    source_path: str
    destination_path: str
    version: str = ""
    source_hash: str
    resources: dict[str, str] = Field(default_factory=dict)


class SkillManifestLock(BaseModel):
    """导入索引文件 `manifest.lock` 的模型：版本号 + 每个已导入包的逐文件摘要表。"""

    version: int = 1
    entries: list[SkillLockEntry] = Field(default_factory=list)


class SkillImporter:
    """把清单条目落地为规范包目录。"""

    _REQUIRED_COLUMNS = frozenset({"canonicalId", "path"})

    def __init__(
        self,
        manifest_path: str | Path,
        destination_root: str | Path,
        *,
        source_root: str | Path | None = None,
    ) -> None:
        self.manifest_path = Path(manifest_path).expanduser().resolve(strict=False)
        self.destination_root = Path(destination_root).expanduser().resolve(strict=False)
        # 仓库自带的清单在 <root>/_bmad/_config/；测试与调用方可以
        # 显式传根路径，以支持其他布局的清单。
        manifest_dir = self.manifest_path.parent
        inferred_root = (
            manifest_dir.parent.parent
            if manifest_dir.name == "_config" and manifest_dir.parent.name == "_bmad"
            else manifest_dir
        )
        self.source_root = (Path(source_root).expanduser() if source_root is not None else inferred_root).resolve(
            strict=False
        )
        self.lock_path = self.destination_root / "manifest.lock"

    def import_manifest(self) -> list[SkillLockEntry]:
        """把一批技能目录登记进 `manifest.lock`（逐资源记 sha256，供读取期完整性校验）。"""
        entries = self._read_manifest()
        lock = self._read_lock()
        existing = {entry.canonical_id: entry for entry in lock.entries}
        planned: list[SkillLockEntry] = []
        seen: set[str] = set()

        for manifest_entry in entries:
            canonical_id = self._canonical_id(manifest_entry)
            if canonical_id in seen:
                raise SkillImportError(canonical_id, "duplicate manifest entry")
            seen.add(canonical_id)

        for manifest_entry in entries:
            canonical_id = self._canonical_id(manifest_entry)
            source_file = self._source_file(manifest_entry)
            source_package = source_file.parent
            try:
                package = SkillPackage(skill_id=canonical_id, root=source_package)
                metadata = package.read_entry().metadata
            except (ValueError, OSError) as exc:
                raise SkillImportError(canonical_id, f"invalid source package '{source_package}': {exc}") from exc
            source_hash = self._hash(source_file)
            destination = self.destination_root / canonical_id
            record = SkillLockEntry(
                canonical_id=canonical_id,
                source_id=manifest_entry.canonical_id,
                source_path=str(source_package),
                destination_path=str(destination),
                version=metadata.version,
                source_hash=source_hash,
                resources=self._tree_hashes(source_package),
            )
            prior = existing.get(canonical_id)
            if prior is not None and prior != record:
                if prior.source_hash != source_hash:
                    raise SkillImportError(canonical_id, "source hash differs from manifest.lock")
                if prior.resources and prior.resources != record.resources:
                    raise SkillImportError(canonical_id, "package resources differ from manifest.lock")
                # 老 lock 只差 resources（内容未变）⇒ 允许本次补齐钉；其余字段仍须逐字一致。
                if prior.model_copy(update={"resources": record.resources}) != record:
                    raise SkillImportError(canonical_id, "manifest.lock metadata differs from current source")
            planned.append(record)

        for record, manifest_entry in zip(planned, entries, strict=True):
            destination = Path(record.destination_path)
            if destination.exists():
                prior = existing.get(record.canonical_id)
                # 已物化且内容未变（老 lock 只差 resources ⇒ 视为同一包）⇒ 跳过，只把钉补进 lock。
                if prior is not None and prior.model_copy(update={"resources": record.resources}) == record:
                    continue
                if prior is None and self._tree_hashes(destination) == record.resources:
                    # 半途失败自愈（G8）：上次导入在 lock 写入前中断——落地物与清单逐文件摘要
                    # 一致 ⇒ 视为已落地（本 record 留在 planned，lock 随本次补齐）；不一致仍显性失败。
                    continue
                raise SkillImportError(record.canonical_id, f"destination already exists: {destination}")
            self._materialize(self._source_file(manifest_entry).parent, destination, expected=record.resources)

        merged = [existing[key] for key in sorted(existing) if key not in seen]
        merged.extend(sorted(planned, key=lambda entry: entry.canonical_id))
        lock_payload = SkillManifestLock(entries=merged).model_dump_json(indent=2) + "\n"
        atomic_write_text(self.lock_path, lock_payload, lock=True)
        return planned

    def _read_manifest(self) -> list[SkillManifestEntry]:
        if not self.manifest_path.is_file():
            raise SkillImportError("manifest", f"manifest is missing: {self.manifest_path}")
        try:
            with self.manifest_path.open(newline="", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                columns = set(reader.fieldnames or ())
                missing = self._REQUIRED_COLUMNS - columns
                if missing:
                    raise SkillImportError("manifest", f"missing columns: {', '.join(sorted(missing))}")
                rows = list(reader)
        except SkillImportError:
            raise
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            raise SkillImportError("manifest", f"cannot read manifest: {exc}") from exc
        result: list[SkillManifestEntry] = []
        for row_number, row in enumerate(rows, start=2):
            try:
                result.append(
                    SkillManifestEntry(
                        canonical_id=(row.get("canonicalId") or "").strip(),
                        name=(row.get("name") or "").strip(),
                        description=(row.get("description") or "").strip(),
                        module=(row.get("module") or "").strip(),
                        path=(row.get("path") or "").strip(),
                    )
                )
            except ValueError as exc:
                raise SkillImportError(f"manifest row {row_number}", str(exc)) from exc
        return result

    def _read_lock(self) -> SkillManifestLock:
        if not self.lock_path.exists():
            return SkillManifestLock()
        try:
            # 文本读取经 open_text_under_root 单一安全入口（manifest.csv 例外：
            # csv.DictReader 需 raw newline 语义；_hash 需字节流——两者保留直读）。
            payload = open_text_under_root(self.lock_path.parent, self.lock_path)
            return SkillManifestLock.model_validate_json(payload)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise SkillImportError("manifest.lock", f"lock is corrupt: {exc}") from exc

    def _source_file(self, entry: SkillManifestEntry) -> Path:
        try:
            source = resolve_under_root(entry.path, self.source_root)
        except WorkspacePathError as exc:
            raise SkillImportError(entry.canonical_id, f"source path escapes root: {entry.path} ({exc})") from exc
        if source.name != "SKILL.md":
            raise SkillImportError(entry.canonical_id, f"source entry must be SKILL.md: {entry.path}")
        if not source.is_file():
            raise SkillImportError(entry.canonical_id, f"source file is missing: {entry.path}")
        return source

    @staticmethod
    def _canonical_id(entry: SkillManifestEntry) -> str:
        try:
            return SkillCatalog._canonical_id(entry.canonical_id)
        except ValueError as exc:
            raise SkillImportError(entry.canonical_id, f"invalid canonical id: {exc}") from exc

    @staticmethod
    def _hash(path: Path) -> str:
        digest = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise SkillImportError(str(path), f"cannot hash source: {exc}") from exc
        return digest.hexdigest()

    @classmethod
    def _tree_hashes(cls, root: Path) -> dict[str, str]:
        """整棵包树的 ``{相对 POSIX 路径: sha256}``（只列常规文件，不进入符号链接）。

        形状与渲染器凭据（``manifest.json`` 的 ``outputs``）一致，读侧因此复用同一套比对逻辑。
        符号链接一律**不钉**：`~shutil.copytree` 会把链接指向的内容复制成常规文件，落地侧的那份
        以「新文件」出现（读侧只比对已列出的键，未列出即不在校验范围）。
        """
        hashes: dict[str, str] = {}
        for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
            for name in sorted(filenames):
                path = Path(dirpath) / name
                if is_link_or_junction(path):
                    continue
                hashes[path.relative_to(root).as_posix()] = cls._hash(path)
        return hashes

    @classmethod
    def _materialize(cls, source: Path, destination: Path, *, expected: dict[str, str]) -> None:
        """复制整棵包并**在落地之前**复核逐文件摘要（复制期间被改写的包不许落地）。

        失败时不留下半成品：`destination` 只有在复核通过后才由 ``os.replace`` 创建。
        """
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=f".{destination.name}-", dir=destination.parent))
        try:
            shutil.copytree(source, temporary / destination.name)
            materialized = temporary / destination.name
            actual = cls._tree_hashes(materialized)
            drifted = sorted(key for key, digest in expected.items() if actual.get(key) != digest)
            if drifted:
                raise SkillImportError(
                    destination.name,
                    f"materialized package differs from source: {', '.join(drifted[:3])}",
                )
            os.replace(materialized, destination)
        except (OSError, shutil.Error) as exc:
            raise SkillImportError(destination.name, f"cannot materialize package: {exc}") from exc
        finally:
            shutil.rmtree(temporary, ignore_errors=True)


__all__ = [
    "SkillImportError",
    "SkillImporter",
    "SkillLockEntry",
    "SkillManifestEntry",
    "SkillManifestLock",
]
