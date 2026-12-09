"""Readers of the agents' log lines: Claude Code's project logs and Codex's
rollout files. Each turns one parsed JSON line (and the file's running
state) into requests, prompts and tool calls; anything else is skipped."""

import datetime
import re
from typing import Any, Dict, Iterator, Tuple

Record = Tuple[str, Dict[str, Any]]
FRACTION = re.compile(r"\.(\d{6})\d+")
TAG = re.compile(r"</?[a-zA-Z][\w-]*(?:\s[^>]*)?>")
NOT_PROMPTS = ("<local-command", "Caveat:", "<system-reminder>", "[Request interrupted")


def parse_time(value: Any) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) / (1000.0 if value > 1e11 else 1.0)
    text = str(value or "").strip()
    if not text:
        return 0.0
    text = FRACTION.sub(r".\1", text.replace("Z", "+00:00"))
    try:
        stamp = datetime.datetime.fromisoformat(text)
    except ValueError:
        return 0.0
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=datetime.timezone.utc)
    return stamp.timestamp()


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def snippet(text: Any, limit: int = 90) -> str:
    return " ".join(TAG.sub(" ", str(text or "")).split())[:limit]


def is_prompt(text: str) -> bool:
    head = text.lstrip()[:40]
    return bool(head) and not head.startswith(NOT_PROMPTS)


def _prompt_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_result":
            return ""
        if block.get("type") == "text":
            texts.append(str(block.get("text") or ""))
    return " ".join(texts)


def claude(obj: Any, state: Dict[str, Any], project_hint: str = "") -> Iterator[Record]:
    if not isinstance(obj, dict):
        return
    kind = obj.get("type")
    session = str(obj.get("sessionId") or obj.get("session_id") or state.get("session") or "")
    if session:
        state["session"] = session
    cwd = str(obj.get("cwd") or "")
    if cwd:
        state["cwd"] = cwd
    ts = parse_time(obj.get("timestamp"))
    message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    if kind == "user" and not obj.get("isSidechain") and not obj.get("isMeta"):
        text = _prompt_text(message.get("content"))
        if is_prompt(text) and obj.get("uuid") and session:
            state["turn"] = str(obj["uuid"])
            yield "turn", {"id": state["turn"], "session": session, "ts": ts, "prompt": snippet(text)}
        return
    if kind != "assistant" or not session:
        return
    usage = message.get("usage")
    model = str(message.get("model") or "")
    if not isinstance(usage, dict) or model == "<synthetic>":
        return
    turn = state.get("turn")
    for block in message.get("content") or []:
        if isinstance(block, dict) and block.get("type") in ("tool_use", "server_tool_use") and block.get("id"):
            yield "tool", {"id": str(block["id"]), "turn": turn, "session": session,
                           "name": str(block.get("name") or ""), "ts": ts}
    msg_id = message.get("id")
    req_id = obj.get("requestId")
    key = f"{msg_id}:{req_id}" if msg_id and req_id else str(msg_id or obj.get("uuid") or "")
    if not key:
        return
    created = _int(usage.get("cache_creation_input_tokens"))
    split = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    one_hour = min(created, _int(split.get("ephemeral_1h_input_tokens")))
    five_min = max(created - one_hour, _int(split.get("ephemeral_5m_input_tokens")))
    yield "msg", {
        "key": "claude:" + key, "source": "claude", "session": session,
        "project": state.get("cwd") or project_hint, "turn": turn, "ts": ts, "model": model,
        "input": _int(usage.get("input_tokens")), "output": _int(usage.get("output_tokens")),
        "cache_read": _int(usage.get("cache_read_input_tokens")), "cache_5m": five_min, "cache_1h": one_hour,
    }


def codex(obj: Any, state: Dict[str, Any], session_hint: str = "") -> Iterator[Record]:
    if not isinstance(obj, dict):
        return
    kind = obj.get("type")
    payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
    ts = parse_time(obj.get("timestamp"))
    if kind == "session_meta":
        state["session"] = str(payload.get("id") or payload.get("session_id") or state.get("session") or "")
        if payload.get("cwd"):
            state["cwd"] = str(payload["cwd"])
        if payload.get("model"):
            state["model"] = str(payload["model"])
        return
    if kind == "turn_context":
        if payload.get("model"):
            state["model"] = str(payload["model"])
        if payload.get("cwd"):
            state["cwd"] = str(payload["cwd"])
        return
    session = state.get("session") or session_hint
    if not session:
        return
    if kind == "event_msg" and payload.get("type") == "user_message":
        state["turns"] = int(state.get("turns") or 0) + 1
        state["turn"] = f"codex:{session}:{state['turns']}"
        yield "turn", {"id": state["turn"], "session": session, "ts": ts, "prompt": snippet(payload.get("message"))}
        return
    if kind == "response_item" and payload.get("type") in ("function_call", "custom_tool_call", "local_shell_call",
                                                            "web_search_call"):
        call = payload.get("call_id") or payload.get("id")
        if call:
            yield "tool", {"id": f"codex:{session}:{call}", "turn": state.get("turn"), "session": session,
                           "name": str(payload.get("name") or payload.get("type") or ""), "ts": ts}
        return
    if kind != "event_msg" or payload.get("type") != "token_count":
        return
    info = payload.get("info") if isinstance(payload.get("info"), dict) else None
    if not info:
        return
    last = info.get("last_token_usage") if isinstance(info.get("last_token_usage"), dict) else None
    total = info.get("total_token_usage") if isinstance(info.get("total_token_usage"), dict) else {}
    if last is None:
        return
    marker = _int(total.get("total_tokens")) or _int(total.get("input_tokens")) + _int(total.get("output_tokens"))
    if marker and marker == state.get("last_total"):
        return
    state["last_total"] = marker
    cached = _int(last.get("cached_input_tokens"))
    written = _int(last.get("cache_write_input_tokens"))
    fresh = max(0, _int(last.get("input_tokens")) - cached - written)
    yield "msg", {
        "key": f"codex:{session}:{marker or obj.get('ordinal') or ts}", "source": "codex", "session": session,
        "project": state.get("cwd") or "", "turn": state.get("turn"), "ts": ts,
        "model": state.get("model") or "codex-unknown",
        "input": fresh, "output": _int(last.get("output_tokens")), "cache_read": cached,
        "cache_5m": written, "cache_1h": 0,
    }
