"""
ai/client.py — DeepSeek API 客户端
call_ai(messages) -> str，含重试逻辑
"""
import asyncio
import logging
import time
from typing import Optional, Tuple
import httpx
import sentry_sdk
from config import AI_API_KEY, AI_BASE_URL, AI_MODEL
from ai.tracing import ProviderDispatchBlocked, artifact, record, span, traced

logger = logging.getLogger("mindtrace.ai")  # AI 调用统一日志

MAX_RETRIES = 2
AI_CALL_TIMEOUT_SECONDS = 120.0  # Includes retries and thinking-mode fallback.


class AINotConfiguredError(Exception):
    """AI_API_KEY 未配置时抛出（在 call_ai 的 try 之外），由 main.py 统一转为 503。

    缺失密钥不再静默返回空串/兜底，而是给前端明确错误。
    """


async def _post_chat(url: str, payload: dict) -> dict:
    """发起一次 Chat Completion 请求，返回解析后的 JSON"""
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            url,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {AI_API_KEY}",
            },
            json=payload,
        )
        response.raise_for_status()
        return response.json()


async def _request_chat(url, payload, reason):
    with span("provider_call", reason=reason) as observation:
        observation["attributes"]["request"] = {
            key: value for key, value in payload.items() if key in {
                "model", "max_tokens", "temperature", "reasoning_effort", "thinking", "response_format"
            }
        }
        observation["attributes"]["messages"] = artifact(payload["messages"])
        try:
            data = await _post_chat(url, payload)
        except ProviderDispatchBlocked:
            observation["attributes"]["dispatch_blocked"] = True
            raise
        except httpx.HTTPStatusError as error:
            observation["attributes"]["http_status"] = error.response.status_code
            raise
        choices = data.get("choices") or []
        first = choices[0] if choices else {}
        observation["attributes"].update({
            "response_id": data.get("id"), "provider_model": data.get("model"),
            "usage": data.get("usage"), "finish_reason": first.get("finish_reason"),
            "provider_error_present": bool(data.get("error")),
            "content": artifact(first.get("message", {}).get("content")),
        })
        return data


@traced("model_call")
async def call_ai(messages: list, max_tokens: int = 1024, json_object: bool = False, disable_thinking: bool = False, reasoning_effort: str = "high", *, model: str | None = None) -> Optional[str]:
    """调用 OpenAI 兼容 Chat API，返回 content 字符串

    Args:
        messages: 对话消息列表
        max_tokens: 最大输出 token 数。不同功能建议值：
            - generate/follow_up: 512
            - summarize/echo: 2048
            - profile: 2048
        json_object: 是否启用 response_format=json_object（要求 prompt 含 "json" 字样）
        disable_thinking: 是否关闭思考模式（deepseek-v4 官方参数 thinking.type=disabled；
            低复杂度功能开启可避免 reasoning_content 吃满 max_tokens 导致 content 为空）
        reasoning_effort: 思考强度 low/high/max（官方文档：flash 支持三档，默认 high）

    官方文档要点（https://api-docs.deepseek.com/zh-cn/）：
    - 思考模式默认开启，reasoning_content 计入 max_tokens 输出预算
    - 思考模式下 temperature/top_p 不生效（设置不报错但被忽略）
    - max_tokens 到达上限时 finish_reason=length，content 可能为空或截断
    - 本函数内置降级：思考模式下若 reasoning 吃满预算导致 content 为空，
      自动关闭思考模式重试一次（对调用方透明）
    """
    if not AI_API_KEY:
        raise AINotConfiguredError(
            "AI 服务未配置：请在 .env 中设置 AI_API_KEY（AI 相关功能暂不可用）"
        )

    try:
        url = f"{AI_BASE_URL}/chat/completions"
        selected_model = model or AI_MODEL
        logger.info("[AI] → %s | model=%s | msgs=%d | max_tokens=%s | json_object=%s | thinking=%s | effort=%s", url, selected_model, len(messages), max_tokens, json_object, "off" if disable_thinking else "on", reasoning_effort)

        payload = {
            "model": selected_model,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": max_tokens,
        }
        if json_object:
            payload["response_format"] = {"type": "json_object"}
        if disable_thinking:
            payload["thinking"] = {"type": "disabled"}
        else:
            payload["reasoning_effort"] = reasoning_effort

        data = await _request_chat(url, payload, "initial")

        if data.get("error") or not data.get("choices"):
            logger.error("[AI] 接口返回错误或缺少 choices")
            return None

        message = data["choices"][0]["message"]
        content = message.get("content") or ""

        # 降级：思考模式下 reasoning 吃满 max_tokens → content 为空 → 关闭思考重试一次
        if not content and message.get("reasoning_content") and not disable_thinking:
            logger.warning("[AI] reasoning 吃满 max_tokens，关闭思考模式重试")
            payload.pop("reasoning_effort", None)
            payload["thinking"] = {"type": "disabled"}
            data = await _request_chat(url, payload, "empty_content_disable_thinking")
            if data.get("error") or not data.get("choices"):
                logger.error("[AI] 降级重试返回错误或缺少 choices")
                return None
            content = (data["choices"][0]["message"].get("content") or "").strip()
            if not content:
                return None
            logger.info("[AI] 降级重试成功（content %d 字）", len(content))

        return content
    except Exception as e:
        logger.error("[AI] 调用失败: %s", type(e).__name__)
        return None


@traced("model_operation")
async def call_ai_with_retry(messages: list, max_tokens: int = 1024, json_object: bool = False, disable_thinking: bool = False, reasoning_effort: str = "high", *, model: str | None = None, max_retries: int | None = None) -> Tuple[Optional[str], int]:
    """
    带重试的 AI 调用
    首次失败 → 按 json_object 区分 JSON 与纯文本输出契约
    返回 (content, retries)，总等待时间包含所有重试和思考降级。
    
    Args:
        messages: 对话消息列表
        max_tokens: 最大输出 token 数（透传给 call_ai）
        json_object: 是否启用 response_format=json_object
        disable_thinking: 是否关闭思考模式（透传给 call_ai）
        reasoning_effort: 思考强度 low/high/max（透传给 call_ai）
    """
    request_messages = [dict(message) for message in messages]
    deadline = time.monotonic() + AI_CALL_TIMEOUT_SECONDS
    allowed_retries = MAX_RETRIES if max_retries is None else max_retries
    model_options = {} if model is None else {"model": model}
    for attempt in range(allowed_retries + 1):
        record("retry_attempt", outer_attempt=attempt + 1)
        try:
            result = await asyncio.wait_for(
                call_ai(request_messages, max_tokens=max_tokens, json_object=json_object,
                        disable_thinking=disable_thinking, reasoning_effort=reasoning_effort, **model_options),
                timeout=max(0.0, deadline - time.monotonic()),
            )
        except asyncio.TimeoutError:
            logger.warning("[AI] 调用超出总时间预算")
            break
        if result:
            return result, attempt

        if attempt < allowed_retries:
            logger.warning("[AI] 重试 %d/%d", attempt + 1, allowed_retries)
            request_messages.append({
                "role": "user",
                "content": ("请严格按照 JSON 格式返回，不要加任何额外文字。" if json_object
                            else "请按原任务要求返回纯文本，不要使用 JSON 或代码块包装。"),
            })

    # 最终失败：Sentry 上报（未配置 DSN 时为 no-op）——AI 故障可观测的关键信号
    sentry_sdk.capture_message(
        f"[AI] 调用最终失败（{len(messages)} msgs，{attempt + 1} 次尝试）",
        level="error",
    )
    return None, attempt


# ============================================================
# 各功能的推荐 max_tokens
# 注：deepseek-v4-flash 为推理模型，输出预算需覆盖 reasoning_content + 正文
# ============================================================
TOKENS_GENERATE = 2048    # 生成问题：reasoning + 1主+1-2延伸+focus_topic（1536 仍偏紧）
TOKENS_FOLLOW_UP = 512    # 追问：关闭推理后 512 足够 15-40 字（保留 512 常量）
TOKENS_SUMMARIZE = 3072   # 洞察总结：reasoning + mirror+blind_spot+thread+thinker_echo
TOKENS_ECHO = 3072        # 回响：reasoning + connection+history_snippets+thinker_echo
TOKENS_KEYWORDS = 256     # 关键词提取：关闭推理后 256 足够
TOKENS_PROFILE = 3072     # 用户画像：reasoning + trait_description+mental_model
TOKENS_CONDENSE = 1536    # 长记录概述：reasoning + essence+key_details+raw_moments+unresolved

# ============================================================
# 五主功能 max_tokens 调配（设置页调配器）
# TOKEN_LIMITS 为默认定档；用户可在设置页覆盖（存 preferences.max_tokens）
# 范围钳制：防止用户调得过小导致思考吃满预算 content 为空（功能降级）
# ============================================================
TOKEN_LIMITS = {
    "generate_questions": TOKENS_GENERATE,
    "follow_up": TOKENS_FOLLOW_UP,
    "summarize": TOKENS_SUMMARIZE,
    "echo": TOKENS_ECHO,
    "profile": TOKENS_PROFILE,
}

TOKEN_MIN = 256   # 下限：再小则 reasoning 吃满预算，content 为空（历史教训）
TOKEN_MAX = 8192  # 上限：控制成本与延迟


def resolve_max_tokens(key: str, prefs=None) -> int:
    """返回某功能最终 max_tokens：用户覆盖优先（钳制在安全范围），否则默认定档。"""
    if not prefs:
        return TOKEN_LIMITS[key]
    override = (prefs.get("max_tokens") or {}).get(key)
    if override is None:
        return TOKEN_LIMITS[key]
    try:
        value = int(override)
    except (TypeError, ValueError):
        return TOKEN_LIMITS[key]
    return max(TOKEN_MIN, min(TOKEN_MAX, value))
