from __future__ import annotations

import hashlib
from pathlib import Path

from qdrant_client import QdrantClient, models


class VectorStore:
    def __init__(self, path: Path, profile: str, dimensions: int):
        self.path = path
        digest = hashlib.sha1(profile.encode("utf-8")).hexdigest()[:12]
        self.collection = f"rag_chunks_{digest}"
        self.client = QdrantClient(path=str(path))
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(size=dimensions, distance=models.Distance.COSINE),
            )

    def upsert(self, chunks: list[dict], vectors: list[list[float]]) -> None:
        points = [
            models.PointStruct(
                id=chunk["id"],
                vector=vector,
                payload={"document_id": chunk["document_id"], "chunk_index": chunk["chunk_index"]},
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        for start in range(0, len(points), 128):
            self.client.upsert(collection_name=self.collection, points=points[start : start + 128], wait=True)

    def delete_document(self, document_id: str) -> None:
        self.client.delete(
            collection_name=self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
                )
            ),
            wait=True,
        )

    def delete_points(self, chunk_ids: list[str]) -> None:
        if not chunk_ids:
            return
        self.client.delete(
            collection_name=self.collection,
            points_selector=models.PointIdsList(points=chunk_ids),
            wait=True,
        )

    def search(self, vector: list[float], limit: int, document_ids: list[str] | None = None) -> list[tuple[str, float]]:
        query_filter = None
        if document_ids:
            query_filter = models.Filter(
                must=[models.FieldCondition(key="document_id", match=models.MatchAny(any=document_ids))]
            )
        result = self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=False,
        ).points
        return [(str(point.id), float(point.score)) for point in result]

    def close(self) -> None:
        self.client.close()
