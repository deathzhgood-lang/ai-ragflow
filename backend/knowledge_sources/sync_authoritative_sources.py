from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import fitz
import requests
import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG = Path(__file__).with_name("authority_sources.yaml")
DEFAULT_OUTPUT = Path("D:/ragagent-runtime/authoritative_sources") if os.name == "nt" else PROJECT_ROOT / ".data" / "authoritative_sources"
ALLOWED_HOSTS = {
    "www.cac.gov.cn",
    "www.tc260.org.cn",
    "nvlpubs.nist.gov",
    "airc.nist.gov",
    "owasp.org",
    "raw.githubusercontent.com",
    "std.samr.gov.cn",
}

fitz.TOOLS.mupdf_display_errors(False)


class TextExtractor(HTMLParser):
    BLOCK_TAGS = {
        "article", "blockquote", "br", "dd", "div", "dl", "dt", "h1", "h2", "h3",
        "h4", "h5", "h6", "li", "main", "p", "section", "table", "td", "th", "tr",
    }
    IGNORED_TAGS = {"script", "style", "nav", "footer", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.IGNORED_TAGS:
            self.ignored_depth += 1
        if not self.ignored_depth and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.IGNORED_TAGS and self.ignored_depth:
            self.ignored_depth -= 1
        if not self.ignored_depth and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.ignored_depth:
            self.parts.append(data)

    def text(self) -> str:
        value = unescape("".join(self.parts)).replace("\u3000", " ")
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r"\n[ \t]+", "\n", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
        return value.strip()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^\w\-.\u3400-\u9fff]+", "_", value).strip("_.")
    return cleaned[:150] or "document"


def validate_source(source: dict) -> None:
    host = urlparse(source["url"]).hostname
    if host not in ALLOWED_HOSTS:
        raise ValueError(f"来源域名不在白名单中：{host}")
    if source.get("ingest_mode") not in {"full", "metadata_only"}:
        raise ValueError(f"未知 ingest_mode：{source.get('ingest_mode')}")


def download(source: dict, timeout: int) -> tuple[bytes, str]:
    response = requests.get(
        source["url"],
        timeout=timeout,
        headers={"User-Agent": "AI-Expert-RAG-AuthoritySync/1.0 (+local knowledge base)"},
    )
    response.raise_for_status()
    content_type = response.headers.get("content-type", "").lower()
    if len(response.content) > 30 * 1024 * 1024:
        raise ValueError("源文件超过单文档 30 MB 限制")
    return response.content, content_type


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def content_to_text(source: dict, data: bytes, content_type: str) -> str:
    source_format = source["format"]
    if source_format == "pdf" or "application/pdf" in content_type:
        document = fitz.open(stream=data, filetype="pdf")
        pages = [page.get_text("text", sort=True).strip() for page in document]
        text = "\n\n".join(f"## 第 {index} 页\n\n{page}" for index, page in enumerate(pages, 1) if page)
        if len(re.sub(r"\s", "", text)) < 500:
            raise ValueError("PDF 可提取正文过少，可能需要 OCR；本轮不自动录入")
        return text
    if source_format == "html" or "text/html" in content_type:
        parser = TextExtractor()
        parser.feed(decode_text(data))
        text = parser.text()
        if urlparse(source["url"]).hostname == "www.cac.gov.cn":
            first_article = text.find("第一条")
            if first_article >= 0:
                title_start = text.rfind(source["title"], 0, first_article)
                if title_start >= 0:
                    text = text[title_start:]
            marker_positions = []
            for marker in (
                "\n分享到", "\n网站声明", "\n返回顶部", "\n中央网络安全和信息化委员会办公室",
                "\n关闭", "\n承办：", "\n学习强国",
            ):
                marker_at = text.find(marker, max(0, text.find("第一条")))
                if marker_at >= 0:
                    marker_positions.append(marker_at)
            if marker_positions:
                text = text[:min(marker_positions)]
        start_marker = source.get("content_start")
        if start_marker:
            marker_at = -1
            search_from = 0
            for _ in range(max(1, int(source.get("content_start_occurrence", 1)))):
                marker_at = text.find(str(start_marker), search_from)
                if marker_at < 0:
                    break
                search_from = marker_at + len(str(start_marker))
            if marker_at >= 0:
                text = text[marker_at:]
        end_marker = source.get("content_end")
        if end_marker:
            marker_at = text.find(str(end_marker), 1)
            if marker_at >= 0:
                text = text[:marker_at]
        if len(re.sub(r"\s", "", text)) < 300:
            raise ValueError("HTML 正文提取结果过短")
        return text
    return decode_text(data).strip()


def render_markdown(source: dict, body: str, raw_hash: str, retrieved_at: str) -> str:
    topics = ", ".join(source.get("topics") or [])
    metadata = [
        "---",
        f"source_id: {source['id']}",
        f"publisher: {source['publisher']}",
        f"source_url: {source['url']}",
        f"published_at: {source.get('published_at') or 'unknown'}",
        f"version: {source.get('version') or 'unknown'}",
        f"retrieved_at: {retrieved_at}",
        f"license: {source.get('license') or 'unknown'}",
        f"source_sha256: {raw_hash}",
        f"topics: {topics}",
        "authority_level: official",
        "---",
        "",
        f"# {source['title']}",
        "",
        f"> 发布机构：{source['publisher']}",
        f"> 官方来源：{source['url']}",
        f"> 版本：{source.get('version') or '未标注'}",
        f"> 使用说明：{source.get('license') or '未标注'}",
        "",
    ]
    aliases = [str(item).strip() for item in source.get("retrieval_aliases", []) if str(item).strip()]
    if aliases:
        metadata.extend(["## 检索别名", "", *(f"- {item}" for item in aliases), ""])
    metadata.extend(["## 正文", "", body.strip(), ""])
    return "\n".join(metadata)


def metadata_body(source: dict) -> str:
    return "\n".join(
        [
            source.get("description") or "该来源仅建立官方目录记录，不下载受限制的正文。",
            "",
            "检索或购买标准时，请从官方入口查询最新状态、标准号、实施日期和版权条件。",
        ]
    )


def ingest_files(paths: list[Path], owner_id: str) -> list[dict]:
    sys.path.insert(0, str(PROJECT_ROOT))
    from backend.core.config import get_settings
    from backend.rag.pipeline import RAGService

    service = RAGService(get_settings())
    results: list[dict] = []
    try:
        for path in paths:
            document, duplicate = service.ingest(path.name, path.read_bytes(), owner_id)
            results.append(
                {
                    "file": str(path),
                    "document_id": document["id"],
                    "chunks": document["chunk_count"],
                    "duplicate": duplicate,
                }
            )
    finally:
        service.close()
    return results


def ingest_files_via_api(paths: list[Path], api_base: str, api_key: str | None) -> list[dict]:
    headers = {"X-API-Key": api_key} if api_key else {}
    endpoint = f"{api_base.rstrip('/')}/api/documents"
    results: list[dict] = []
    for path in paths:
        with path.open("rb") as stream:
            response = requests.post(
                endpoint,
                headers=headers,
                files={"file": (path.name, stream, "text/markdown; charset=utf-8")},
                timeout=1800,
            )
        response.raise_for_status()
        payload = response.json()
        results.append(
            {
                "file": str(path),
                "document_id": payload["id"],
                "chunks": payload["chunk_count"],
                "duplicate": response.status_code == 200,
            }
        )
        print(f"[ingested] {path.name} -> {payload['chunk_count']} chunks")
    return results


def _api_headers(api_key: str | None) -> dict[str, str]:
    return {"X-API-Key": api_key} if api_key else {}


def _existing_documents(api_base: str, api_key: str | None) -> dict[str, dict]:
    response = requests.get(
        f"{api_base.rstrip('/')}/api/documents",
        headers=_api_headers(api_key),
        timeout=30,
    )
    response.raise_for_status()
    return {str(item["name"]): item for item in response.json()}


def ingest_files_via_background_api(
    paths: list[Path],
    api_base: str,
    api_key: str | None,
    *,
    max_pending: int = 2,
    poll_interval: float = 5.0,
    checkpoint: Path | None = None,
    refresh_existing: bool = False,
) -> list[dict]:
    """Queue a bounded number of background jobs and resume by document name.

    The API keeps uploaded bytes in each queued closure, so the client never queues more than
    ``max_pending`` files. This bounds server memory while the single index worker processes
    long documents. Completed document names are skipped on reruns.
    """

    base = api_base.rstrip("/")
    headers = _api_headers(api_key)
    existing = _existing_documents(base, api_key)
    pending: dict[str, dict] = {}
    results: list[dict] = []

    def save_checkpoint() -> None:
        if checkpoint is None:
            return
        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "pending": list(pending.values()),
            "results": results,
        }
        checkpoint.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def poll_until_slot(*, drain: bool = False) -> None:
        while pending and (drain or len(pending) >= max_pending):
            completed_ids: list[str] = []
            for job_id, item in list(pending.items()):
                response = requests.get(f"{base}/api/jobs/{job_id}", headers=headers, timeout=30)
                response.raise_for_status()
                job = response.json()
                item.update({"status": job["status"], "progress": job["progress"]})
                if job["status"] == "completed":
                    result = job.get("result") or {}
                    results.append(
                        {
                            "file": item["file"],
                            "job_id": job_id,
                            "status": "completed",
                            "document_id": result.get("id") or job.get("document_id"),
                            "chunks": result.get("chunk_count"),
                            "duplicate": bool(result.get("duplicate")),
                        }
                    )
                    completed_ids.append(job_id)
                    print(f"[completed] {item['name']} -> {result.get('chunk_count', '?')} chunks", flush=True)
                elif job["status"] == "failed":
                    results.append(
                        {
                            "file": item["file"],
                            "job_id": job_id,
                            "status": "failed",
                            "error": job.get("error") or "后台索引失败",
                        }
                    )
                    completed_ids.append(job_id)
                    print(f"[failed] {item['name']}: {job.get('error')}", flush=True)
            for job_id in completed_ids:
                pending.pop(job_id, None)
            save_checkpoint()
            if completed_ids and not drain:
                return
            if pending and (drain or len(pending) >= max_pending):
                time.sleep(max(0.5, poll_interval))

    for path in paths:
        current_document = existing.get(path.name)
        if current_document and not refresh_existing:
            results.append(
                {
                    "file": str(path),
                    "status": "completed",
                    "document_id": None,
                    "chunks": None,
                    "duplicate": True,
                    "resume_skip": True,
                }
            )
            print(f"[skipped] {path.name} already exists", flush=True)
            save_checkpoint()
            continue
        poll_until_slot()
        endpoint = f"{base}/api/documents/background"
        request_method = requests.post
        if current_document:
            endpoint = f"{base}/api/documents/{current_document['id']}/background"
            request_method = requests.put
        with path.open("rb") as stream:
            response = request_method(
                endpoint,
                headers=headers,
                files={"file": (path.name, stream, "text/markdown; charset=utf-8")},
                timeout=120,
            )
        response.raise_for_status()
        job = response.json()
        pending[job["id"]] = {
            "job_id": job["id"],
            "file": str(path),
            "name": path.name,
            "status": job["status"],
            "progress": job["progress"],
            "operation": "update" if current_document else "ingest",
        }
        print(f"[queued] {path.name} -> {job['id']}", flush=True)
        save_checkpoint()

    while pending:
        poll_until_slot(drain=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="同步并可选录入官方 AI 权威资料")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--ingest", action="store_true")
    parser.add_argument("--owner-id", default="local-demo")
    parser.add_argument("--api-base", help="通过正在运行的 FastAPI 服务入库，例如 http://127.0.0.1:8000")
    parser.add_argument("--api-key", help="启用 API 鉴权时使用的密钥")
    parser.add_argument("--background", action="store_true", help="使用后台索引任务并等待全部完成")
    parser.add_argument("--max-pending", type=int, default=2, help="后台队列中最多保留的未完成文件数")
    parser.add_argument("--poll-interval", type=float, default=5.0, help="后台任务轮询间隔（秒）")
    parser.add_argument("--refresh-existing", action="store_true", help="对同名文档执行后台增量更新")
    parser.add_argument("--source-id", action="append", help="只同步指定 source id，可重复使用")
    args = parser.parse_args()
    if args.background and (not args.ingest or not args.api_base):
        parser.error("--background 必须与 --ingest 和 --api-base 一起使用")
    if args.max_pending < 1 or args.max_pending > 4:
        parser.error("--max-pending 必须在 1 到 4 之间")

    catalog = yaml.safe_load(args.catalog.read_text(encoding="utf-8"))
    args.output.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(timezone.utc).isoformat()
    records: list[dict] = []
    generated: list[Path] = []

    selected_ids = set(args.source_id or [])
    available_ids = {str(item.get("id")) for item in catalog.get("sources", [])}
    unknown_ids = selected_ids - available_ids
    if unknown_ids:
        parser.error(f"未知 source id：{', '.join(sorted(unknown_ids))}")
    selected_sources = [
        source for source in catalog.get("sources", [])
        if not selected_ids or source.get("id") in selected_ids
    ]

    for source in selected_sources:
        record = {"id": source.get("id"), "title": source.get("title"), "url": source.get("url")}
        try:
            validate_source(source)
            if source["ingest_mode"] == "metadata_only":
                data = metadata_body(source).encode("utf-8")
                body = data.decode("utf-8")
                raw_hash = sha256(data)
                record["downloaded"] = False
            else:
                data, content_type = download(source, args.timeout)
                body = content_to_text(source, data, content_type)
                raw_hash = sha256(data)
                record.update({"downloaded": True, "bytes": len(data), "content_type": content_type})
            output = args.output / f"{safe_filename(source['id'])}_{safe_filename(source['title'])}.md"
            markdown = render_markdown(source, body, raw_hash, retrieved_at)
            output.write_text(markdown, encoding="utf-8")
            record.update({"status": "ready", "output": str(output), "source_sha256": raw_hash})
            generated.append(output)
        except Exception as exc:  # Each source is independent; preserve the complete audit trail.
            record.update({"status": "failed", "error": str(exc)})
        records.append(record)
        print(f"[{record['status']}] {record['title']}")

    report = {
        "catalog_version": catalog.get("version"),
        "retrieved_at": retrieved_at,
        "output_dir": str(args.output),
        "summary": {
            "total": len(records),
            "ready": sum(item["status"] == "ready" for item in records),
            "failed": sum(item["status"] == "failed" for item in records),
        },
        "sources": records,
    }
    selection_suffix = "_".join(sorted(selected_ids)) if selected_ids else ""
    selection_suffix = safe_filename(selection_suffix)[:100] if selection_suffix else ""
    checkpoint_name = f"ingestion_checkpoint_{selection_suffix}.json" if selection_suffix else "ingestion_checkpoint.json"
    if args.ingest and generated:
        if args.background:
            report["ingestion"] = ingest_files_via_background_api(
                generated,
                args.api_base,
                args.api_key,
                max_pending=args.max_pending,
                poll_interval=args.poll_interval,
                checkpoint=args.output / checkpoint_name,
                refresh_existing=args.refresh_existing,
            )
        elif args.api_base:
            report["ingestion"] = ingest_files_via_api(generated, args.api_base, args.api_key)
        else:
            report["ingestion"] = ingest_files(generated, args.owner_id)
    manifest_name = f"manifest_{selection_suffix}.json" if selection_suffix else "manifest.json"
    (args.output / manifest_name).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
