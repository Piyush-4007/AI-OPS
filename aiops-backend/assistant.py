"""Claude chat. The API key stays on the server and usage is capped per day."""
import logging
import threading
from datetime import datetime, timezone

import anthropic

import config

log = logging.getLogger("assistant")

MAX_MESSAGE_CHARS = 1000
SYSTEM = (
    "You are a DevOps assistant inside a monitoring dashboard. The metrics you are given describe one monitored "
    "container: CPU and memory are percentages of its limits, while disk, network and load describe its host. "
    "Answer in under 150 words of plain text without Markdown. Base claims on the metrics given, and say what you "
    "would check next when they are not enough to know the cause."
)

_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=30.0, max_retries=1) if config.ANTHROPIC_API_KEY else None
_lock = threading.Lock()
_usage = {"day": None, "count": 0}


class AssistantError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def _reserve_call():
    today = datetime.now(timezone.utc).date()
    with _lock:
        if _usage["day"] != today:
            _usage.update(day=today, count=0)
        if _usage["count"] >= config.CHAT_DAILY_LIMIT:
            raise AssistantError("Daily AI limit reached. Try again tomorrow.", 429)
        _usage["count"] += 1


def chat(message, context):
    if not isinstance(message, str) or not message.strip():
        raise AssistantError("Message is required.", 400)
    if len(message) > MAX_MESSAGE_CHARS:
        raise AssistantError(f"Message is longer than {MAX_MESSAGE_CHARS} characters.", 400)
    if _client is None:
        raise AssistantError("AI chat is not configured on this server.", 503)
    _reserve_call()
    try:
        response = _client.messages.create(
            model=config.CLAUDE_MODEL,
            max_tokens=2000,
            output_config={"effort": "low"},
            system=SYSTEM,
            messages=[{"role": "user", "content": f"Current metrics:\n{context}\n\nQuestion: {message.strip()}"}],
        )
    except anthropic.RateLimitError as exc:
        raise AssistantError("The AI service is busy. Try again shortly.", 503) from exc
    except anthropic.APIStatusError as exc:
        log.error("Claude API returned %s: %s", exc.status_code, exc.message)
        raise AssistantError("The AI service rejected the request.", 502) from exc
    except anthropic.APIConnectionError as exc:
        raise AssistantError("The AI service is unreachable.", 502) from exc
    log.info("Claude call: %s in, %s out, stop=%s", response.usage.input_tokens, response.usage.output_tokens, response.stop_reason)
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if response.stop_reason == "refusal" or not text:
        raise AssistantError("The AI did not return an answer.", 502)
    return text
