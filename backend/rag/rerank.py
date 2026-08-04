from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Any

from backend.core.config import Settings


@dataclass
class Reranker:
    settings: Settings

    def __post_init__(self) -> None:
        self._model: Any | None = None

    @property
    def enabled(self) -> bool:
        return self.settings.reranker_enabled

    def _get_model(self):
        if self._model is not None:
            return self._model
        try:
            os.environ.setdefault("HF_HOME", str(self.settings.embedding_cache_dir))
            os.environ.setdefault("SENTENCE_TRANSFORMERS_HOME", str(self.settings.embedding_cache_dir))
            from sentence_transformers import CrossEncoder
        except ImportError as exc:
            raise RuntimeError(
                "已启用 BGE Reranker，但尚未安装 sentence-transformers。"
                "请安装 backend/requirements-ml.txt 后重启服务。"
            ) from exc
        try:
            self._model = CrossEncoder(
                self.settings.reranker_model,
                device=self.settings.reranker_device,
                cache_folder=str(self.settings.embedding_cache_dir),
                trust_remote_code=True,
                max_length=self.settings.reranker_max_length,
            )
        except Exception as exc:
            raise RuntimeError(f"BGE Reranker 加载失败：{exc}") from exc
        return self._model

    @staticmethod
    def _probability(value: float) -> float:
        # BGE reranker 输出相关性 logit；sigmoid 后便于与检索分数一起展示。
        clipped = max(-30.0, min(30.0, value))
        return 1.0 / (1.0 + math.exp(-clipped))

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        if not self.enabled:
            return [0.0] * len(passages)
        try:
            from torch import nn

            raw_scores = self._get_model().predict(
                [(query, passage) for passage in passages],
                batch_size=self.settings.reranker_batch_size,
                show_progress_bar=False,
                convert_to_numpy=True,
                activation_fn=nn.Identity(),
            )
            flattened = raw_scores.reshape(-1).tolist()
            return [self._probability(float(value)) for value in flattened]
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"BGE Reranker 重排失败：{exc}") from exc
