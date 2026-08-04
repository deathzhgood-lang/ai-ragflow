from __future__ import annotations

import re

import httpx

from backend.core.config import Settings
from backend.core.schemas import ChatMessage


SYSTEM_PROMPT = """你是企业智能知识助手。当前请求属于普通聊天，不需要访问知识库。
请自然、简洁地回应。不要声称已经检索文档，不要编造企业内部信息。
如果用户转而询问专业知识，提醒其可以直接提出知识问题或选择文档进行总结。"""


def answer_general_chat(
    settings: Settings,
    question: str,
    history: list[ChatMessage],
) -> tuple[str, str]:
    if not settings.api_key:
        if re.search(r"(?:谢谢|感谢)", question):
            return "不客气。如果需要查询知识库或总结文档，可以继续告诉我。", "extractive-demo"
        return "你好，我可以回答知识库问题，也可以总结你指定的文档。", "extractive-demo"

    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT}
    ]
    messages.extend(
        {"role": item.role, "content": item.content} for item in history[-6:]
    )
    messages.append({"role": "user", "content": question})
    try:
        response = httpx.post(
            f"{settings.api_base}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.llm_model,
                "messages": messages,
                "temperature": 0.4,
                "max_tokens": min(600, settings.llm_max_tokens),
            },
            timeout=90,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return str(content).strip(), "api"
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(
            f"普通聊天模型调用失败（{exc.response.status_code}）："
            f"{exc.response.text[:500]}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(f"普通聊天模型调用失败：{exc}") from exc
