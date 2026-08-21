"""Run repeatable retrieval and end-to-end smoke tests for the DevMind corpus."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests
from dotenv import dotenv_values


CASES = [
    {
        "question": "登录接口返回 AUTH_SESSION_REVOKED，且多个标签页同时刷新，应该怎么排查和处理？",
        "expected": ["登录401排查记录", "认证与会话API"],
    },
    {
        "question": "发布后核心 API 五分钟错误率超过 2%，应该怎样回滚和验证？",
        "expected": ["发布与回滚SOP"],
    },
    {
        "question": "企业知识库如何防止跨租户知识泄露？",
        "expected": ["权限密钥与数据安全基线", "账号角色与权限规则"],
    },
    {
        "question": "Webhook 为什么会重复投递，接收方怎样保证幂等？",
        "expected": ["Webhook重复投递排查", "Webhook回调规范"],
    },
    {
        "question": "知识空间从创建、试运行、正式发布到归档有哪些规则？",
        "expected": ["知识空间生命周期"],
    },
]

GENERAL_QUESTION = "为什么企业知识库必须同时做租户隔离和知识空间授权？"


def api_key(path: Path) -> str:
    keys = json.loads(str(dotenv_values(path).get("RAG_API_KEYS") or "{}"))
    if not keys:
        raise RuntimeError("没有可用的 RAG_API_KEYS")
    return str(next(iter(keys)))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--env", type=Path, default=Path(".env"))
    parser.add_argument("--chat", action="store_true")
    parser.add_argument("--chat-only", action="store_true")
    parser.add_argument("--general-chat-only", action="store_true")
    args = parser.parse_args()

    session = requests.Session()
    session.headers.update({"X-API-Key": api_key(args.env.resolve())})
    base = args.api.rstrip("/")
    passed = 0
    results = []
    skip_retrieval_cases = args.chat_only or args.general_chat_only
    for case in ([] if skip_retrieval_cases else CASES):
        response = session.post(
            f"{base}/api/search",
            json={"query": case["question"], "top_k": 5},
            timeout=300,
        )
        response.raise_for_status()
        payload = response.json()
        names = [item["document_name"] for item in payload["results"]]
        matched = [name for name in case["expected"] if any(name in hit for hit in names)]
        ok = bool(matched)
        passed += int(ok)
        results.append(
            {
                "question": case["question"],
                "passed": ok,
                "matched_expected": matched,
                "top_documents": names,
                "router_space_count": len(payload.get("space_ids") or []),
                "elapsed_ms": payload["elapsed_ms"],
            }
        )

    output = {
        "retrieval_passed": passed,
        "retrieval_total": 0 if skip_retrieval_cases else len(CASES),
        "cases": results,
    }
    if args.chat or args.chat_only or args.general_chat_only:
        question = GENERAL_QUESTION if args.general_chat_only else CASES[0]["question"]
        response = session.post(
            f"{base}/api/chat",
            json={"question": question, "top_k": 5},
            timeout=600,
        )
        response.raise_for_status()
        payload = response.json()
        if args.general_chat_only:
            quality_checks = {
                "grounded": payload["grounded"] is True,
                "local_qwen_used": payload["mode"] == "api",
                "citations_present": bool(payload["sources"]) and "[" in payload["answer"],
            }
        else:
            required_phrases = [
                "BroadcastChannel",
                "2 秒",
                "500 轮",
                "当前检索证据未提供独立回滚步骤",
            ]
            quality_checks = {
                "grounded": payload["grounded"] is True,
                "troubleshooting_route": payload["router"]["domain"] == "troubleshooting",
                "required_evidence_covered": all(
                    phrase in payload["answer"] for phrase in required_phrases
                ),
                "required_sections_present": all(
                    heading in payload["answer"]
                    for heading in ("### 现象判断", "### 可能原因", "### 解决方案", "### 验证", "### 回滚")
                ),
            }
        output["chat"] = {
            "question": question,
            "answer": payload["answer"],
            "grounded": payload["grounded"],
            "mode": payload["mode"],
            "model": payload["model"],
            "domain": payload["router"]["domain"],
            "source_documents": [item["document_name"] for item in payload["sources"]],
            "source_sections": [item["heading"] for item in payload["sources"]],
            "quality_checks": quality_checks,
            "elapsed_ms": payload["elapsed_ms"],
        }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if not skip_retrieval_cases and passed != len(CASES):
        raise SystemExit(1)
    if (
        args.chat or args.chat_only or args.general_chat_only
    ) and not all(output["chat"]["quality_checks"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
