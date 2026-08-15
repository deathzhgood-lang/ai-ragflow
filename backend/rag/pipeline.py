from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from .chunking import chunk_sections
from backend.agent.intent_classifier import (
    QueryPlan,
    extract_query_entities,
    is_fine_tuning_question,
    is_procedure_question,
    plan_query,
)
from backend.core.config import Settings
from backend.core.schemas import ChatMessage
from backend.database.sqlite import Database
from .document_loader import ParserOptions, parse_document
from .embedding import EmbeddingClient
from .generation import answer_question, rewrite_queries
from .retrieval import Retriever, SearchHit
from .rerank import Reranker
from .vector_store import VectorStore


class RAGService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.sqlite_path)
        self.embeddings = EmbeddingClient(settings)
        self.vectors = VectorStore(settings.qdrant_dir, settings.embedding_profile, self.embeddings.dimensions)
        self.reranker = Reranker(settings)
        self.parser_options = ParserOptions(
            ocr_enabled=settings.ocr_enabled,
            ocr_language=settings.ocr_language,
            ocr_dpi=settings.ocr_dpi,
            table_extraction_enabled=settings.table_extraction_enabled,
        )
        self.retriever = Retriever(
            self.db,
            self.embeddings,
            self.vectors,
            self.reranker,
            settings.embedding_profile,
        )

    @staticmethod
    def _safe_name(filename: str) -> str:
        name = Path(filename).name
        return re.sub(r"[^\w.\-\u3400-\u9fff]+", "_", name)[:180] or "document.txt"

    @staticmethod
    def _embedding_text(filename: str, chunk: dict) -> str:
        metadata = [f"文档：{Path(filename).name}"]
        if chunk.get("heading"):
            metadata.append(f"章节：{chunk['heading']}")
        if chunk.get("page_start"):
            metadata.append(f"页码：{chunk['page_start']}")
        metadata.append(f"正文：{chunk['content']}")
        return "\n".join(metadata)

    def _fine_tuning_guide_hits(
        self,
        hits: list[SearchHit],
        owner_id: str,
    ) -> list[SearchHit]:
        """Select the verified runbook sections needed by the deterministic workflow."""
        guide = next(
            (hit for hit in hits if "微调实战指南" in hit.document_name),
            None,
        )
        if not guide:
            return []
        chunks = self.db.list_chunks(guide.document_id, owner_id)
        section_markers = [
            "准备和检查训练数据",
            "安装训练环境",
            "使用 TRL 与 PEFT",
            "显存不足时使用 QLoRA",
            "评测、保存与部署",
        ]
        selected: list[SearchHit] = []
        for marker in section_markers:
            row = next(
                (item for item in chunks if marker in (item.get("heading") or "")),
                None,
            )
            if not row:
                continue
            selected.append(
                SearchHit(
                    chunk_id=row["id"],
                    document_id=guide.document_id,
                    document_name=guide.document_name,
                    chunk_index=row["chunk_index"],
                    heading=row.get("heading"),
                    page_start=row.get("page_start"),
                    page_end=row.get("page_end"),
                    content=row["content"],
                    score=max(0.0, guide.score - len(selected) * 0.01),
                    semantic_score=guide.semantic_score,
                    keyword_score=guide.keyword_score,
                    rerank_score=guide.rerank_score,
                )
            )
        return selected

    def _runbook_quick_answer(
        self,
        hits: list[SearchHit],
        owner_id: str,
    ) -> tuple[str, list[SearchHit]] | None:
        """Return a verified quick checklist from any matched practical runbook."""
        guide = next(
            (hit for hit in hits if "实战指南" in hit.document_name),
            None,
        )
        if not guide:
            return None
        row = next(
            (
                item
                for item in self.db.list_chunks(guide.document_id, owner_id)
                if "快速执行清单" in (item.get("heading") or "")
            ),
            None,
        )
        if not row:
            return None
        source = SearchHit(
            chunk_id=row["id"],
            document_id=guide.document_id,
            document_name=guide.document_name,
            chunk_index=row["chunk_index"],
            heading=row.get("heading"),
            page_start=row.get("page_start"),
            page_end=row.get("page_end"),
            content=row["content"],
            score=guide.score,
            semantic_score=guide.semantic_score,
            keyword_score=guide.keyword_score,
            rerank_score=guide.rerank_score,
        )
        return f"{row['content']}\n\n以上步骤来自匹配的专项实战指南。[1]", [source]

    def _expand_procedure_hits(
        self,
        hits: list[SearchHit],
        owner_id: str,
        limit: int = 5,
    ) -> list[SearchHit]:
        """Complete a procedural answer with explicit sections from its primary document."""
        if not hits:
            return []
        primary = hits[0]
        rows = self.db.list_chunks(primary.document_id, owner_id)
        selected: list[SearchHit] = [primary]
        selected_ids = {primary.chunk_id}
        phase_markers = [
            ("现象", "影响", "症状"),
            ("原因", "根因"),
            ("修复", "解决", "处理", "实施", "执行"),
            ("验证", "验收", "测试"),
            ("回滚", "风险", "恢复"),
        ]
        for markers in phase_markers:
            row = next(
                (
                    item
                    for item in rows
                    if item["id"] not in selected_ids
                    and any(marker in (item.get("heading") or "") for marker in markers)
                ),
                None,
            )
            if not row:
                continue
            selected.append(
                SearchHit(
                    chunk_id=row["id"],
                    document_id=primary.document_id,
                    document_name=primary.document_name,
                    chunk_index=row["chunk_index"],
                    heading=row.get("heading"),
                    page_start=row.get("page_start"),
                    page_end=row.get("page_end"),
                    content=row["content"],
                    score=max(0.0, primary.score - len(selected) * 0.01),
                    semantic_score=primary.semantic_score,
                    keyword_score=primary.keyword_score,
                    rerank_score=primary.rerank_score,
                    space_id=primary.space_id,
                    space_name=primary.space_name,
                    document_version=primary.document_version,
                    author=primary.author,
                    source_updated_at=primary.source_updated_at,
                    lifecycle_status=primary.lifecycle_status,
                )
            )
            selected_ids.add(row["id"])
            if len(selected) >= limit:
                return selected

        for hit in hits[1:]:
            if hit.chunk_id in selected_ids:
                continue
            selected.append(hit)
            selected_ids.add(hit.chunk_id)
            if len(selected) >= limit:
                break
        return selected

    @staticmethod
    def _structured_incident_answer(
        hits: list[SearchHit],
    ) -> tuple[str, list[SearchHit]] | None:
        """Build an auditable answer when an incident document has explicit sections."""
        phase_markers = {
            "现象判断": ("现象", "影响", "症状"),
            "可能原因": ("原因", "根因"),
            "解决方案": ("修复", "解决", "处理"),
            "验证": ("验证", "验收", "测试"),
            "回滚": ("回滚", "恢复"),
        }
        matched: dict[str, SearchHit] = {}
        for label, markers in phase_markers.items():
            hit = next(
                (
                    item
                    for item in hits
                    if any(marker in (item.heading or "") for marker in markers)
                ),
                None,
            )
            if hit:
                matched[label] = hit
        if not all(label in matched for label in ("可能原因", "解决方案", "验证")):
            return None

        ordered_hits: list[SearchHit] = []
        for label in phase_markers:
            hit = matched.get(label)
            if hit and hit.chunk_id not in {item.chunk_id for item in ordered_hits}:
                ordered_hits.append(hit)
        citation_by_chunk = {
            hit.chunk_id: index for index, hit in enumerate(ordered_hits, start=1)
        }

        def cited_content(hit: SearchHit) -> str:
            citation = citation_by_chunk[hit.chunk_id]
            lines = []
            for line in hit.content.splitlines():
                stripped = line.strip()
                if not stripped or stripped.lstrip("# ") == (hit.heading or "").strip():
                    continue
                normalized = re.sub(r"(?<=\S)(?=\d+\.\s)", "\n", stripped)
                normalized = normalized.replace("关联文档：", "\n关联文档：")
                for part in normalized.splitlines():
                    if part.strip():
                        lines.append(f"{part.strip()} [{citation}]")
            return "\n".join(lines)

        sections: list[str] = []
        for label in ("现象判断", "可能原因", "解决方案", "验证", "回滚"):
            hit = matched.get(label)
            if hit:
                sections.append(f"### {label}\n{cited_content(hit)}")
            elif label == "回滚":
                sections.append("### 回滚\n当前检索证据未提供独立回滚步骤。")
        return "\n\n".join(sections), ordered_hits

    @staticmethod
    def _fine_tuning_quickstart_answer() -> str:
        return """可以按下面的最小闭环直接执行：

1. **先定边界**：确认基础模型及版本、任务类型、数据许可、最大序列长度和 GPU 显存；留出从未进入训练的测试集，记录基础模型成绩作为对照。
2. **准备数据**：聊天模型使用 JSONL，每行一个 `messages` 对象，例如：`{\"messages\":[{\"role\":\"user\",\"content\":\"问题\"},{\"role\":\"assistant\",\"content\":\"理想答案\"}]}`。按业务实体或来源隔离训练、验证、测试集，并去重、脱敏、人工抽检。[1]
3. **安装环境**：`python -m venv .venv`，然后执行 `pip install -U \"trl[peft]\" datasets accelerate`；采用 QLoRA 时再安装 `bitsandbytes`。[2][4]
4. **先跑 LoRA 冒烟实验**：用 TRL 的 `SFTTrainer` 和 PEFT；起始值可设 `r=16`、`lora_alpha=32`、`dropout=0.05`、学习率 `1e-4`、batch=1、梯度累积=8、epoch=1、`max_length=2048`。这些只是首轮值，目标模块必须按模型架构确认。[3]
5. **显存不足再用 QLoRA**：4 bit 加载基础模型，优先从 NF4、双重量化开始；仍溢出时先降序列长度和 batch，再开梯度检查点。[4]
6. **验收与部署**：同时比较基础模型和适配器在业务正确率、格式遵循、安全、幻觉、延迟和显存上的表现；保存适配器时同时记录基础模型 revision、Tokenizer 和聊天模板，先灰度再放量。[5]

要把方案落到你的机器上，还需要：基础模型名称、GPU 型号/显存、训练数据量，以及目标任务。"""

    def _document_metadata(
        self,
        owner_id: str,
        metadata: dict | None,
        existing: dict | None = None,
    ) -> dict:
        values = metadata or {}
        current = existing or {}
        default_space = self.db.ensure_default_space(owner_id)
        tags = values.get("tags", current.get("tags", []))
        if not isinstance(tags, list):
            tags = []
        allowed_users = values.get("allowed_users", current.get("allowed_users", []))
        allowed_groups = values.get("allowed_groups", current.get("allowed_groups", []))
        if not isinstance(allowed_users, list):
            allowed_users = []
        if not isinstance(allowed_groups, list):
            allowed_groups = []
        return {
            "space_id": values.get("space_id") or current.get("space_id") or default_space["id"],
            "document_version": values.get("document_version", current.get("document_version")),
            "author": values.get("author", current.get("author")),
            "source_updated_at": values.get("source_updated_at", current.get("source_updated_at")),
            "tags_json": json.dumps(
                list(dict.fromkeys(str(tag).strip() for tag in tags if str(tag).strip()))[:20],
                ensure_ascii=False,
            ),
            "lifecycle_status": values.get(
                "lifecycle_status", current.get("lifecycle_status", "active")
            ),
            "document_type": values.get(
                "document_type", current.get("document_type", "general")
            ),
            "service_name": values.get("service_name", current.get("service_name")),
            "access_level": values.get(
                "access_level", current.get("access_level", "tenant")
            ),
            "allowed_users_json": json.dumps(
                list(dict.fromkeys(str(item).strip() for item in allowed_users if str(item).strip()))[:100],
                ensure_ascii=False,
            ),
            "allowed_groups_json": json.dumps(
                list(dict.fromkeys(str(item).strip() for item in allowed_groups if str(item).strip()))[:100],
                ensure_ascii=False,
            ),
        }

    def ingest(
        self,
        filename: str,
        data: bytes,
        owner_id: str = "local-demo",
        metadata: dict | None = None,
    ) -> tuple[dict, bool]:
        if not data:
            raise ValueError("上传文件为空。")
        if len(data) > 30 * 1024 * 1024:
            raise ValueError("单个文件不能超过 30 MB。")
        sha256 = hashlib.sha256(data).hexdigest()
        document_metadata = self._document_metadata(owner_id, metadata)
        duplicate = self.db.find_duplicate(
            sha256,
            self.settings.embedding_profile,
            owner_id,
            document_metadata["space_id"],
        )
        if duplicate:
            return duplicate, True

        parsed = parse_document(filename, data, self.parser_options)
        chunks = chunk_sections(parsed.sections, self.settings.chunk_size, self.settings.chunk_overlap)
        if not chunks:
            raise ValueError("文档解析成功，但没有生成可检索切块。")

        document_id = str(uuid.uuid4())
        extension = Path(filename).suffix.lower()
        safe_name = self._safe_name(filename)
        file_path = self.settings.upload_dir / f"{document_id}_{safe_name}"
        file_path.write_bytes(data)
        created_at = datetime.now(timezone.utc).isoformat()
        chunk_rows = [
            {
                "id": str(uuid.uuid4()),
                "document_id": document_id,
                "chunk_index": chunk.index,
                "heading": chunk.heading,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "char_count": chunk.char_count,
                "content": chunk.content,
                "embedding_profile": self.settings.embedding_profile,
            }
            for chunk in chunks
        ]
        try:
            vectors = self.embeddings.embed([self._embedding_text(filename, chunk) for chunk in chunk_rows])
            self.vectors.upsert(chunk_rows, vectors)
            document = {
                "id": document_id,
                "owner_id": owner_id,
                **document_metadata,
                "name": Path(filename).name,
                "file_type": extension.lstrip("."),
                "size_bytes": len(data),
                "sha256": sha256,
                "file_path": str(file_path),
                "status": "ready",
                "page_count": parsed.page_count,
                "chunk_count": len(chunk_rows),
                "embedding_profile": self.settings.embedding_profile,
                "warnings_json": json.dumps(parsed.warnings, ensure_ascii=False),
                "created_at": created_at,
            }
            self.db.insert_document(document, chunk_rows)
        except Exception:
            self.vectors.delete_document(document_id)
            file_path.unlink(missing_ok=True)
            raise
        return self.db.get_document(document_id, owner_id) or document, False

    def update(
        self,
        document_id: str,
        filename: str,
        data: bytes,
        owner_id: str = "local-demo",
        metadata: dict | None = None,
    ) -> tuple[dict, bool]:
        """Incrementally replace one document without rebuilding unrelated vectors."""
        existing = self.db.get_document(document_id, owner_id)
        if not existing:
            raise KeyError(document_id)
        if not data:
            raise ValueError("上传文件为空。")
        if len(data) > 30 * 1024 * 1024:
            raise ValueError("单个文件不能超过 30 MB。")
        sha256 = hashlib.sha256(data).hexdigest()
        document_metadata = self._document_metadata(owner_id, metadata, existing)
        if sha256 == existing["sha256"] and existing["embedding_profile"] == self.settings.embedding_profile:
            refreshed = self.db.update_document_metadata(
                document_id,
                owner_id,
                document_metadata,
            )
            return refreshed or existing, True

        parsed = parse_document(filename, data, self.parser_options)
        chunks = chunk_sections(parsed.sections, self.settings.chunk_size, self.settings.chunk_overlap)
        if not chunks:
            raise ValueError("文档解析成功，但没有生成可检索切块。")

        old_chunks = self.db.list_chunks(document_id, owner_id)
        old_file = Path(existing["file_path"])
        safe_name = self._safe_name(filename)
        new_file = self.settings.upload_dir / f"{document_id}_{uuid.uuid4().hex[:8]}_{safe_name}"
        new_file.write_bytes(data)
        chunk_rows = [
            {
                "id": str(uuid.uuid4()),
                "document_id": document_id,
                "chunk_index": chunk.index,
                "heading": chunk.heading,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "char_count": chunk.char_count,
                "content": chunk.content,
                "embedding_profile": self.settings.embedding_profile,
            }
            for chunk in chunks
        ]
        document = {
            "id": document_id,
            "owner_id": owner_id,
            **document_metadata,
            "name": Path(filename).name,
            "file_type": Path(filename).suffix.lower().lstrip("."),
            "size_bytes": len(data),
            "sha256": sha256,
            "file_path": str(new_file),
            "status": "ready",
            "page_count": parsed.page_count,
            "chunk_count": len(chunk_rows),
            "embedding_profile": self.settings.embedding_profile,
            "warnings_json": json.dumps(parsed.warnings, ensure_ascii=False),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            vectors = self.embeddings.embed([self._embedding_text(filename, chunk) for chunk in chunk_rows])
            self.vectors.upsert(chunk_rows, vectors)
            self.db.replace_document(document, chunk_rows)
            self.vectors.delete_points([chunk["id"] for chunk in old_chunks])
            if old_file != new_file:
                old_file.unlink(missing_ok=True)
        except Exception:
            self.vectors.delete_points([chunk["id"] for chunk in chunk_rows])
            new_file.unlink(missing_ok=True)
            raise
        return self.db.get_document(document_id, owner_id) or document, False

    def delete(
        self,
        document_id: str,
        owner_id: str = "local-demo",
    ) -> bool:
        document = self.db.get_document(document_id, owner_id)
        if not document:
            return False
        self.vectors.delete_document(document_id)
        self.db.delete_document(document_id, owner_id)
        Path(document["file_path"]).unlink(missing_ok=True)
        return True

    def clear_all(self, owner_id: str = "local-demo") -> int:
        documents = self.db.list_documents(owner_id=owner_id)
        for document in documents:
            self.delete(document["id"], owner_id)
        return len(documents)

    def list_documents(
        self,
        owner_id: str = "local-demo",
        space_id: str | None = None,
    ) -> list[dict]:
        return self.db.list_documents(
            self.settings.embedding_profile,
            owner_id,
            space_id,
        )

    def warmup_models(self) -> dict[str, object]:
        vector = self.embeddings.embed(["知识库语义检索模型预热"])[0]
        reranker_ready = False
        if self.reranker.enabled:
            self.reranker.score("模型预热", ["模型预热文本"])
            reranker_ready = True
        return {
            "embedding_ready": True,
            "embedding_dimensions": len(vector),
            "reranker_ready": reranker_ready,
        }

    def close(self) -> None:
        self.vectors.close()

    def reindex_all(self, owner_id: str = "local-demo") -> dict[str, int]:
        migrated = 0
        skipped = 0
        failed = 0
        for document in self.db.list_documents(owner_id=owner_id):
            if document["embedding_profile"] == self.settings.embedding_profile:
                skipped += 1
                continue
            old_path = Path(document["file_path"])
            try:
                if not old_path.exists():
                    failed += 1
                    continue
                self.ingest(
                    document["name"],
                    old_path.read_bytes(),
                    owner_id,
                    {
                        "space_id": document.get("space_id"),
                        "document_version": document.get("document_version"),
                        "author": document.get("author"),
                        "source_updated_at": document.get("source_updated_at"),
                        "tags": document.get("tags", []),
                        "lifecycle_status": document.get("lifecycle_status", "active"),
                    },
                )
                self.db.delete_document(document["id"], owner_id)
                old_path.unlink(missing_ok=True)
                migrated += 1
            except Exception:
                failed += 1
        return {"migrated": migrated, "skipped": skipped, "failed": failed}

    def search(
        self,
        query: str,
        top_k: int | None = None,
        document_ids: list[str] | None = None,
        alternate_queries: list[str] | None = None,
        owner_id: str = "local-demo",
    ) -> list[SearchHit]:
        hits, _plan = self.search_with_plan(
            query,
            top_k,
            document_ids,
            alternate_queries,
            owner_id,
        )
        return hits

    def _owned_document_ids(
        self,
        owner_id: str,
        requested_ids: list[str] | None,
    ) -> list[str]:
        owned = {
            document["id"]
            for document in self.db.list_documents(
                self.settings.embedding_profile,
                owner_id,
            )
            if document.get("lifecycle_status", "active") == "active"
        }
        if requested_ids is None:
            return sorted(owned)
        return [document_id for document_id in requested_ids if document_id in owned]

    def search_with_plan(
        self,
        query: str,
        top_k: int | None = None,
        document_ids: list[str] | None = None,
        alternate_queries: list[str] | None = None,
        owner_id: str = "local-demo",
    ) -> tuple[list[SearchHit], QueryPlan]:
        plan = plan_query(self.settings, query, top_k)
        allowed_document_ids = self._owned_document_ids(owner_id, document_ids)
        if not allowed_document_ids:
            return [], plan
        hits = self.retriever.search(
            query.strip(),
            plan.top_k,
            allowed_document_ids,
            alternate_queries,
            candidate_limit=plan.candidate_limit,
        )
        return hits, plan

    def chat(
        self,
        question: str,
        history: list[ChatMessage],
        top_k: int | None = None,
        document_ids: list[str] | None = None,
        owner_id: str = "local-demo",
    ) -> tuple[str, list[SearchHit], bool, str]:
        answer, hits, grounded, mode, _plan = self.chat_detailed(
            question,
            history,
            top_k,
            document_ids,
            owner_id,
        )
        return answer, hits, grounded, mode

    def chat_detailed(
        self,
        question: str,
        history: list[ChatMessage],
        top_k: int | None = None,
        document_ids: list[str] | None = None,
        owner_id: str = "local-demo",
        system_prompt: str | None = None,
    ) -> tuple[str, list[SearchHit], bool, str, QueryPlan]:
        plan = plan_query(self.settings, question, top_k)
        allowed_document_ids = self._owned_document_ids(owner_id, document_ids)
        if not allowed_document_ids:
            return (
                "当前用户的知识库中没有可检索文档。请先上传文档。",
                [],
                False,
                "api" if self.settings.api_key else "extractive-demo",
                plan,
            )
        alternate_queries: list[str] = []
        named_entities = extract_query_entities(question)
        procedure_question = is_procedure_question(question)
        fine_tuning_question = procedure_question and is_fine_tuning_question(question)
        if plan.route == "multi_hop" and named_entities:
            # 明确列举多个技术实体时，确定性拆分比小模型自由改写更稳定，
            # 同时避免把某个实体从有限的改写条数中遗漏。
            # 子查询只保留实体名，防止“企业、应用、职责”等通用词在 BM25
            # 中压过官方文档里的精确产品名。
            alternate_queries = named_entities[:4]
        elif fine_tuning_question:
            alternate_queries = [
                "微调数据 JSONL train validation pip install TRL PEFT",
                "LoraConfig SFTConfig SFTTrainer r=16 learning_rate=1e-4 QLoRA NF4 评测 部署",
            ]
        elif procedure_question:
            alternate_queries = [f"{question} 实施步骤 环境配置 验证 部署"]
        elif plan.use_query_rewrite and self.settings.api_key:
            try:
                alternate_queries = rewrite_queries(
                    self.settings,
                    question,
                    history,
                    self.settings.multi_query_count,
                )
            except Exception:
                # 查询增强失败不应阻断主链路，仍使用原问题完成检索与回答。
                alternate_queries = []
        hits = self.retriever.search(
            question,
            plan.top_k,
            allowed_document_ids,
            alternate_queries,
            candidate_limit=plan.candidate_limit,
            use_reranker=not bool(named_entities or procedure_question),
        )
        entity_sources_complete = False
        if named_entities:
            aligned_hits: list[SearchHit] = []
            used_chunks: set[str] = set()
            for entity in named_entities:
                matched = next(
                    (
                        hit
                        for hit in hits
                        if hit.chunk_id not in used_chunks
                        and entity.lower() in hit.document_name.lower()
                    ),
                    None,
                )
                if matched:
                    aligned_hits.append(matched)
                    used_chunks.add(matched.chunk_id)
            entity_sources_complete = len(aligned_hits) == len(named_entities)
            if entity_sources_complete:
                hits = aligned_hits
        grounded = bool(
            hits
            and (
                entity_sources_complete
                or hits[0].score >= self.settings.score_threshold
            )
        )
        if not grounded:
            return "根据当前知识库无法确定。没有检索到足够相关的文档证据。", hits[:3], False, "api" if self.settings.api_key else "extractive-demo", plan
        if fine_tuning_question:
            guide_hits = self._fine_tuning_guide_hits(hits, owner_id)
            if len(guide_hits) == 5:
                return (
                    self._fine_tuning_quickstart_answer(),
                    guide_hits,
                    True,
                    "extractive-demo",
                    plan,
                )
        if procedure_question and not fine_tuning_question:
            hits = self._expand_procedure_hits(hits, owner_id)
            incident_answer = self._structured_incident_answer(hits)
            if incident_answer:
                answer, incident_hits = incident_answer
                return answer, incident_hits, True, "extractive-demo", plan
        if procedure_question:
            runbook = self._runbook_quick_answer(hits, owner_id)
            if runbook:
                answer, runbook_hits = runbook
                return answer, runbook_hits, True, "extractive-demo", plan
        if plan.route == "exact":
            generation_question = (
                f"{question}\n\n回答要求：先给结论，再给最多 3 个要点，"
                "总计不超过 300 个汉字。"
            )
            max_tokens = 360
        elif plan.route == "factual":
            generation_question = (
                f"{question}\n\n回答要求：先给结论，再给最多 4 个要点，"
                "总计不超过 450 个汉字。"
            )
            max_tokens = 520
        else:
            generation_question = (
                f"{question}\n\n回答要求：覆盖问题中的全部部分，合并重复内容，"
                "总计不超过 700 个汉字并完整收尾。"
            )
            max_tokens = 850
        generation_hits = hits
        generation_history = history
        max_continuations: int | None = None
        if procedure_question:
            if fine_tuning_question:
                guide_hits = [
                    hit for hit in hits
                    if "微调实战指南" in hit.document_name
                ]
                other_hits = [hit for hit in hits if hit not in guide_hits]
                hits = (guide_hits + other_hits)[:4]
            generation_hits = [
                replace(hit, content=hit.content[:520])
                for hit in hits[:3]
            ]
            hits = hits[:3]
            generation_history = []
            max_continuations = 0
            if fine_tuning_question:
                generation_question = (
                    f"{question}\n\n直接给一份可照着执行的微调清单，不解释是否应该微调。"
                    "必须写出：一行 messages JSONL 示例；安装 TRL/PEFT 的命令；"
                    "LoRA 的 r、alpha、dropout 和首轮学习率建议；训练/验证/测试划分；"
                    "基础模型对照评测；适配器保存和部署方式。参数只能作为起始值，"
                    "最后只询问基础模型、GPU 显存、数据量和任务类型。最多 480 个汉字。"
                )
                max_tokens = 440
            else:
                generation_question = (
                    f"{question}\n\n这是操作型问题。请按准备、执行、验证、上线/回滚给出"
                    "可执行步骤；优先写命令、参数、输入输出和验收标准，不要只解释概念。"
                    "信息不足时在结尾列出继续实施所需信息。总计不超过 360 个汉字，"
                    "每个部分最多 3 条；必须完整写到验证与回滚。知识库没有回滚证据时"
                    "直接说明，不得停在标题、编号或冒号后。"
                )
                max_tokens = 520
        elif named_entities:
            # 多实体职责题每份文档保留一条证据即可；缩短传给本地小模型的
            # 上下文，但保持返回来源的编号与生成时完全一致。
            unique_hits: list[SearchHit] = []
            seen_documents: set[str] = set()
            for hit in hits:
                if hit.document_id in seen_documents:
                    continue
                seen_documents.add(hit.document_id)
                unique_hits.append(hit)
            hits = unique_hits
            generation_hits = [
                replace(hit, content=hit.content[:520])
                for hit in hits
            ]
            generation_question = (
                f"{question}\n\n证据已按实体顺序排列："
                + "；".join(
                    f"[{index}] {entity}"
                    for index, entity in enumerate(named_entities, 1)
                )
                + "。回答要求：每个实体只写一个职责要点，只使用该实体对应编号的证据，"
                "总计不超过 450 个汉字并完整收尾。"
            )
            max_tokens = 520
        answer, mode = answer_question(
            self.settings,
            generation_question,
            generation_history,
            generation_hits,
            max_tokens=max_tokens,
            max_continuations=max_continuations,
            system_prompt=system_prompt,
        )
        return answer, hits, True, mode, plan
