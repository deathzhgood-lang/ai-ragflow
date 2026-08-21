"""Create DevMind knowledge spaces and ingest the planned enterprise corpus."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests
import yaml
from dotenv import dotenv_values


SPACE_DEFINITIONS = {
    "api": {
        "name": "API 与集成文档",
        "type": "api",
        "description": "DevMind 鉴权、知识空间、文档、问答和 Webhook 接口规范",
    },
    "bugs": {
        "name": "故障与事故复盘",
        "type": "bug",
        "description": "生产故障、客户问题、根因分析、修复和验证记录",
    },
    "engineering": {
        "name": "研发工程规范",
        "type": "engineering",
        "description": "架构、开发、发布、可观测性、安全和灾备规范",
    },
    "product": {
        "name": "产品需求与质量规则",
        "type": "product",
        "description": "角色权限、知识空间、回答规范、评测门槛和产品边界",
    },
    "business": {
        "name": "企业流程与培训",
        "type": "business",
        "description": "客户上线、支持升级、事故响应、新人培训和知识治理",
    },
}


def load_api_key(env_path: Path) -> str:
    raw = str(dotenv_values(env_path).get("RAG_API_KEYS") or "{}").strip()
    keys = json.loads(raw)
    if not isinstance(keys, dict) or not keys:
        raise RuntimeError(".env 中没有可用的 RAG_API_KEYS")
    return str(next(iter(keys)))


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}
    _, block, _ = text.split("---", 2)
    parsed = yaml.safe_load(block)
    return parsed if isinstance(parsed, dict) else {}


def request_json(session: requests.Session, method: str, url: str, **kwargs):
    response = session.request(method, url, timeout=300, **kwargs)
    response.raise_for_status()
    return response.json()


def ingest(corpus_dir: Path, base_url: str, env_path: Path) -> dict:
    session = requests.Session()
    session.headers.update({"X-API-Key": load_api_key(env_path)})
    api = base_url.rstrip("/")

    existing_spaces = {
        item["name"]: item
        for item in request_json(session, "GET", f"{api}/api/knowledge-spaces")
    }
    spaces: dict[str, dict] = {}
    created_spaces = 0
    for folder, definition in SPACE_DEFINITIONS.items():
        space = existing_spaces.get(definition["name"])
        if space is None:
            space = request_json(
                session,
                "POST",
                f"{api}/api/knowledge-spaces",
                json={**definition, "visibility": "restricted"},
            )
            created_spaces += 1
        spaces[folder] = space

    uploaded = 0
    skipped = 0
    failures: list[dict] = []
    for folder, space in spaces.items():
        existing_documents = {
            item["name"]
            for item in request_json(
                session,
                "GET",
                f"{api}/api/knowledge-spaces/{space['id']}/documents",
            )
        }
        for path in sorted((corpus_dir / folder).glob("*.md")):
            if path.name in existing_documents:
                skipped += 1
                continue
            metadata = frontmatter(path)
            data = {
                "space_id": space["id"],
                "document_version": str(metadata.get("version") or "1.0"),
                "author": str(metadata.get("owner") or "知流智能科技"),
                "source_updated_at": str(metadata.get("updated_at") or ""),
                "tags": json.dumps(metadata.get("tags") or [], ensure_ascii=False),
                "lifecycle_status": "active",
            }
            try:
                with path.open("rb") as stream:
                    request_json(
                        session,
                        "POST",
                        f"{api}/api/documents",
                        data=data,
                        files={"file": (path.name, stream, "text/markdown")},
                    )
                uploaded += 1
                print(f"[{uploaded:02d}] 已录入 {folder}/{path.name}", flush=True)
            except requests.RequestException as exc:
                failures.append({"file": str(path), "error": str(exc)})
                print(f"[失败] {folder}/{path.name}: {exc}", flush=True)

    summaries = request_json(session, "GET", f"{api}/api/knowledge-spaces")
    selected = [
        {
            "id": item["id"],
            "name": item["name"],
            "type": item["type"],
            "document_count": item["document_count"],
            "chunk_count": item["chunk_count"],
        }
        for item in summaries
        if item["name"] in {definition["name"] for definition in SPACE_DEFINITIONS.values()}
    ]
    return {
        "created_spaces": created_spaces,
        "uploaded_documents": uploaded,
        "skipped_documents": skipped,
        "failures": failures,
        "spaces": selected,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--env", type=Path, default=Path(".env"))
    parser.add_argument(
        "--corpus",
        type=Path,
        default=Path("sample_docs/enterprise_demo"),
    )
    args = parser.parse_args()
    result = ingest(args.corpus.resolve(), args.api, args.env.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
