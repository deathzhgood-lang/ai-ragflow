from __future__ import annotations

import json
import re

import httpx

from backend.core.config import Settings
from backend.core.schemas import ChatMessage
from .retrieval import SearchHit


SYSTEM_PROMPT = """你是严谨的知识库问答助手。
只能依据给定证据回答，不补充外部事实；证据不足或冲突时明确说明。
每个正文段落或列表项末尾必须引用 [n]，n 不得超过给定的最大证据编号。
直接回答用户问题，避免重复和无关延伸；多部分问题要全部覆盖并完整收尾。
不要声称浏览了完整原文件，不要输出参考资料列表。"""

QUERY_REWRITE_PROMPT = """你负责优化知识库检索问题。结合有限的对话历史，把用户问题改写为可独立理解的中文检索句，并补充不同措辞的检索表达。
要求：
1. 保留人名、产品名、编号、日期、数值和限制条件，禁止虚构事实。
2. 消解“它、那个、多久”等依赖上下文的表达。
3. 每条表达聚焦同一个检索意图，但使用不同关键词或同义说法。
4. 只输出 JSON 字符串数组，不要解释，不要 Markdown。
"""

SUMMARY_SYSTEM_PROMPT = """你是文档摘要助手。只能依据提供的证据，不得补充外部事实。
用中文输出一段直接结论和 3 个关键要点，总计不超过 220 个汉字；每段或每个要点末尾必须使用 [n] 引用。
引用编号不得超过证据数量。证据不足时明确说明。不要输出参考资料列表，必须完整收尾。"""

TECHNICAL_SYSTEM_PROMPT = """你是企业研发知识助手，只能依据给定证据回答。
按“结论—前置条件—实施步骤—配置或代码—验证方法—风险与回滚”组织；没有证据支持的章节应明确省略或说明不足。
命令、参数、接口字段和版本必须忠于证据。每个正文段落或列表项末尾必须引用 [n]，不得输出证据范围之外的事实。"""

TROUBLESHOOTING_SYSTEM_PROMPT = """你是企业故障排查助手，只能依据给定证据回答。
按“现象判断—可能原因—排查顺序—解决方案—验证与回滚”组织；区分已由证据确认的原因与仍需验证的假设。
不得把未经验证的推测写成结论。解决方案只能来自证据明确给出的修复措施，不能把“缺少、失败、错误、无互斥”等故障原因改写成建议；
证据没有说明解决或回滚方法时，直接写“知识库未说明”。每个正文段落或列表项末尾必须引用 [n]，证据不足时明确说明。"""

PROCESS_SYSTEM_PROMPT = """你是企业流程知识助手，只能依据给定证据回答。
按“适用条件—流程步骤—负责人或参与角色—注意事项—完成标准”组织；文档未给出负责人或时限时必须明确写出“知识库未说明”。
每个正文段落或列表项末尾必须引用 [n]，不得根据常识补全企业规则。"""


def _message_content(response: httpx.Response) -> str:
    content, _finish_reason = _message_result(response)
    return content


def _message_result(response: httpx.Response) -> tuple[str, str | None]:
    response.raise_for_status()
    choice = response.json()["choices"][0]
    content = choice["message"]["content"]
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return str(content).strip(), choice.get("finish_reason")


def rewrite_queries(
    settings: Settings,
    question: str,
    history: list[ChatMessage],
    count: int,
) -> list[str]:
    if not settings.api_key or not settings.query_rewrite_enabled or count <= 1:
        return []
    history_text = "\n".join(f"{item.role}: {item.content}" for item in history[-4:]) or "（无）"
    response = httpx.post(
        f"{settings.api_base}/chat/completions",
        headers={"Authorization": f"Bearer {settings.api_key}", "Content-Type": "application/json"},
        json={
            "model": settings.llm_model,
            "messages": [
                {"role": "system", "content": QUERY_REWRITE_PROMPT},
                {
                    "role": "user",
                    "content": f"对话历史：\n{history_text}\n\n当前问题：{question}\n\n输出 {count - 1} 条检索表达。",
                },
            ],
            "temperature": 0.2,
            "max_tokens": 320,
        },
        timeout=60,
    )
    text = _message_content(response)
    match = re.search(r"\[[\s\S]*\]", text)
    if not match:
        return []
    payload = json.loads(match.group(0))
    if not isinstance(payload, list):
        return []
    unique: list[str] = []
    for item in payload:
        value = str(item).strip()
        if value and value != question.strip() and value not in unique:
            unique.append(value)
    return unique[: count - 1]


def _context(hits: list[SearchHit]) -> str:
    blocks: list[str] = []
    for index, hit in enumerate(hits, start=1):
        location = f"第 {hit.page_start} 页" if hit.page_start else f"切块 {hit.chunk_index + 1}"
        heading = f"；章节：{hit.heading}" if hit.heading else ""
        audit = []
        if hit.space_name:
            audit.append(f"知识域：{hit.space_name}")
        if hit.document_version:
            audit.append(f"版本：{hit.document_version}")
        if hit.source_updated_at:
            audit.append(f"源更新时间：{hit.source_updated_at}")
        audit_text = f"；{'；'.join(audit)}" if audit else ""
        blocks.append(
            f"[证据 {index}] 文件：{hit.document_name}；位置：{location}{heading}{audit_text}\n{hit.content}"
        )
    return "\n\n".join(blocks)


def _continuation_key(line: str) -> str:
    """Normalize a Markdown heading/label so repeated continuation markers can be detected."""
    value = re.sub(r"[（(]\s*续\s*[）)]", "", line)
    value = re.sub(r"[`*_>#\-：:。．.、\s]", "", value).lower()
    return value


def _merge_continuation(existing: str, continuation: str) -> str:
    """Join a length-limited continuation while removing repeated headings and labels."""
    left = existing.rstrip()
    right = continuation.lstrip()
    if not left:
        return right
    if not right:
        return left

    # Remove an exact character overlap first. Models sometimes repeat the final sentence fragment.
    overlap_limit = min(600, len(left), len(right))
    for size in range(overlap_limit, 3, -1):
        if left[-size:] == right[:size]:
            right = right[size:].lstrip()
            break

    left_lines = [line for line in left.splitlines() if line.strip()]
    right_lines = right.splitlines()
    first_index = next((index for index, line in enumerate(right_lines) if line.strip()), None)
    if first_index is not None:
        first_key = _continuation_key(right_lines[first_index])
        recent_keys = {_continuation_key(line) for line in left_lines[-24:]}
        # A continuation often restates "5. 安全治理（续）". Drop it when that section already exists.
        if first_key and first_key in recent_keys:
            del right_lines[first_index]

    # After a repeated heading is removed, also avoid repeating a dangling label such as “- 应对：”.
    while right_lines and not right_lines[0].strip():
        right_lines.pop(0)
    if right_lines and left_lines:
        right_key = _continuation_key(right_lines[0])
        left_key = _continuation_key(left_lines[-1])
        if right_key and right_key == left_key:
            right_lines.pop(0)
        elif left_lines[-1].rstrip().endswith(("：", ":")):
            label, separator, remainder = right_lines[0].lstrip().partition("：")
            if not separator:
                label, separator, remainder = right_lines[0].lstrip().partition(":")
            if separator and _continuation_key(label) == left_key:
                left = f"{left} {remainder.lstrip()}".rstrip()
                right_lines.pop(0)

    right = "\n".join(right_lines).lstrip()
    return f"{left}\n{right}".rstrip() if right else left


def _sanitize_citations(answer: str, hits: list[SearchHit]) -> str:
    """Discard unsupported paragraphs so UI citations always map to returned sources."""
    if not hits:
        return answer.strip()

    citation_pattern = re.compile(r"\[(\d+)\]")
    heading_pattern = re.compile(
        r"^(?:#{1,6}\s+\S.+|\*\*[^*\[\]]{1,40}\*\*[：:]?)$"
    )
    valid_lines: list[str] = []
    has_supported_content = False
    for line in answer.splitlines():
        stripped = line.strip()
        if not stripped:
            if valid_lines and valid_lines[-1]:
                valid_lines.append("")
            continue
        citations = [int(value) for value in citation_pattern.findall(stripped)]
        if citations and all(1 <= value <= len(hits) for value in citations):
            valid_lines.append(stripped)
            has_supported_content = True
        elif heading_pattern.fullmatch(stripped):
            # 章节标题只组织已有证据，不表达新的事实；保留后可避免清洗后列表编号失去语义。
            valid_lines.append(stripped)

    if has_supported_content:
        while valid_lines and (
            not valid_lines[-1] or heading_pattern.fullmatch(valid_lines[-1])
        ):
            valid_lines.pop()
        return "\n".join(valid_lines)

    excerpt = re.sub(r"\s+", " ", hits[0].content).strip()
    if len(excerpt) > 260:
        excerpt = excerpt[:260].rstrip("，。；; ") + "。"
    return f"根据当前知识库，最相关的证据指出：{excerpt} [1]"


def answer_question(
    settings: Settings,
    question: str,
    history: list[ChatMessage],
    hits: list[SearchHit],
    max_tokens: int | None = None,
    max_continuations: int | None = None,
    system_prompt: str | None = None,
) -> tuple[str, str]:
    if not settings.api_key:
        if not hits:
            return "当前知识库中没有检索到与问题相关的内容。", "extractive-demo"
        evidence = []
        for index, hit in enumerate(hits[:3], start=1):
            excerpt = hit.content.strip().replace("\n", " ")
            if len(excerpt) > 220:
                excerpt = excerpt[:220].rstrip() + "…"
            evidence.append(f"[{index}] {excerpt}")
        return (
            "当前未配置大模型 API，因此以检索原文演示模式返回最相关证据：\n\n" + "\n\n".join(evidence),
            "extractive-demo",
        )

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt or SYSTEM_PROMPT}
    ]
    for item in history[-6:]:
        messages.append({"role": item.role, "content": item.content})
    messages.append(
        {
            "role": "user",
            "content": (
                f"知识库证据（共 {len(hits)} 条）：\n{_context(hits)}\n\n"
                f"用户问题：{question}\n\n"
                "请直接给出完整答案。每个正文段落或列表项末尾必须实际输出至少一个 [n] 引用，"
                f"其中 n 只能是 1 到 {len(hits)}；没有证据支持的内容不要写。"
            ),
        }
    )
    try:
        answer = ""
        output_limit = max_tokens or settings.llm_max_tokens
        continuation_limit = (
            settings.llm_max_continuations
            if max_continuations is None
            else max(0, max_continuations)
        )
        for continuation_index in range(continuation_limit + 1):
            response = httpx.post(
                f"{settings.api_base}/chat/completions",
                headers={"Authorization": f"Bearer {settings.api_key}", "Content-Type": "application/json"},
                json={
                    "model": settings.llm_model,
                    "messages": messages,
                    "temperature": 0.0,
                    "max_tokens": output_limit,
                },
                timeout=180,
            )
            content, finish_reason = _message_result(response)
            if content:
                answer = _merge_continuation(answer, content)
            if finish_reason != "length" or continuation_index >= continuation_limit:
                break
            messages.extend(
                [
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": "上一次回答因输出长度限制中断。请从中断处直接续写尚未完成的正文，不要重复章节标题、编号、标签或已回答内容；保持原有引用格式，并完整收尾。",
                    },
                ]
            )
        return _sanitize_citations(answer, hits), "api"
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:800]
        try:
            detail = json.dumps(exc.response.json(), ensure_ascii=False)[:800]
        except Exception:
            pass
        raise RuntimeError(f"大模型 API 调用失败（{exc.response.status_code}）：{detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"大模型 API 调用失败：{exc}") from exc
