"""Validate written coach requests and keep history within the prompt budget."""

import json


def parse_coach_input(body):
    try:
        data = json.loads(body)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Invalid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("message", ""), str):
        raise ValueError("Invalid message")
    message = data.get("message", "").strip()
    history = data.get("history") or []
    if len(message) > 15000 or not isinstance(history, list):
        raise ValueError("Invalid message")
    return {
        **data,
        "message": message,
        "history": [
            {"role": item["role"], "content": item["content"][:4000]}
            for item in history[-8:]
            if isinstance(item, dict) and item.get("role") in ("user", "assistant")
            and isinstance(item.get("content"), str)
        ],
    }
