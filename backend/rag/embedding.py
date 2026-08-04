from __future__ import annotations

import hashlib
import math
import os
import re
from dataclasses import dataclass
from typing import Any

import httpx

from backend.core.config import Settings


ASCII_WORD = re.compile(r"[a-zA-Z0-9_]+")
CJK_RUN = re.compile(r"[\u3400-\u9fff]+")


def lexical_tokens(text: str) -> list[str]:
    lowered = text.lower()
    tokens = ASCII_WORD.findall(lowered)
    for run in CJK_RUN.findall(lowered):
        tokens.extend(run)
        tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
        if len(run) >= 3:
            tokens.extend(run[index : index + 3] for index in range(len(run) - 2))
    return tokens


@dataclass
class EmbeddingClient:
    settings: Settings

    def __post_init__(self) -> None:
        self._model: Any | None = None

    @property
    def dimensions(self) -> int:
        if self.settings.use_api_embeddings:
            return self.settings.embedding_dimensions or 1536
        return self.settings.embedding_dimensions or 1024

    @property
    def mode(self) -> str:
        return self.settings.embedding_backend

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.settings.use_api_embeddings:
            return self._embed_api(texts)
        if self.settings.use_semantic_embeddings:
            return self._embed_bge(texts)
        return [self._embed_local(text) for text in texts]

    def _get_bge_model(self):
        if self._model is not None:
            return self._model
        try:
            os.environ.setdefault("HF_HOME", str(self.settings.embedding_cache_dir))
            os.environ.setdefault("SENTENCE_TRANSFORMERS_HOME", str(self.settings.embedding_cache_dir))
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "已启用 BGE-M3，但尚未安装 sentence-transformers。"
                "请安装 backend/requirements-ml.txt 后重启服务。"
            ) from exc
        try:
            self._model = SentenceTransformer(
                self.settings.embedding_model,
                cache_folder=str(self.settings.embedding_cache_dir),
                device=self.settings.embedding_device,
                model_kwargs={"use_safetensors": False},
            )
        except Exception as exc:
            raise RuntimeError(f"BGE-M3 加载失败：{exc}") from exc
        dimension_reader = getattr(self._model, "get_embedding_dimension", None)
        model_dimensions = dimension_reader() if dimension_reader else self._model.get_sentence_embedding_dimension()
        if model_dimensions and int(model_dimensions) != self.dimensions:
            raise RuntimeError(
                f"Embedding 维度配置为 {self.dimensions}，但模型输出 {model_dimensions} 维。"
            )
        return self._model

    def _embed_bge(self, texts: list[str]) -> list[list[float]]:
        try:
            vectors = self._get_bge_model().encode(
                texts,
                batch_size=self.settings.embedding_batch_size,
                show_progress_bar=False,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )
            return vectors.astype("float32").tolist()
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"BGE-M3 向量生成失败：{exc}") from exc

    def _embed_api(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        headers = {"Authorization": f"Bearer {self.settings.embedding_api_key}"}
        for start in range(0, len(texts), 64):
            batch = texts[start : start + 64]
            payload: dict[str, object] = {"model": self.settings.embedding_model, "input": batch}
            if self.settings.embedding_dimensions:
                payload["dimensions"] = self.settings.embedding_dimensions
            try:
                response = httpx.post(
                    f"{self.settings.embedding_api_base}/embeddings",
                    headers=headers,
                    json=payload,
                    timeout=90,
                )
                response.raise_for_status()
                data = response.json().get("data", [])
                ordered = sorted(data, key=lambda item: item.get("index", 0))
                vectors.extend(item["embedding"] for item in ordered)
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text[:500]
                raise RuntimeError(f"Embedding API 调用失败（{exc.response.status_code}）：{detail}") from exc
            except Exception as exc:
                raise RuntimeError(f"Embedding API 调用失败：{exc}") from exc
        if len(vectors) != len(texts):
            raise RuntimeError("Embedding API 返回的向量数量与输入不一致。")
        return vectors

    def _embed_local(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        tokens = lexical_tokens(text)
        if not tokens:
            return vector
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=16).digest()
            index_a = int.from_bytes(digest[:4], "little") % self.dimensions
            index_b = int.from_bytes(digest[4:8], "little") % self.dimensions
            sign_a = 1.0 if digest[8] & 1 else -1.0
            sign_b = 0.5 if digest[9] & 1 else -0.5
            weight = 1.35 if len(token) >= 2 else 0.7
            vector[index_a] += sign_a * weight
            vector[index_b] += sign_b * weight
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]
