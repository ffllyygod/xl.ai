"""Answers that can be shown again.

Many people ask the same questions. A checked answer to the very same question about the very same data is as good the second
time, costs nothing, and still works while the model provider is down. In a private workspace it is only shown there, and
only until a file, a definition or anything in a connected database changes.
"""
import hashlib
import json
import os
import re
from pathlib import Path

# An answer is only reused while everything that shaped it is the same, including this code.
SHAPING = ("describe", "documents", "graph", "guard", "large", "llm", "market", "rounding", "store", "tables", "verify")
SETTINGS = ("LLM_BASE_URL", "LLM_EXTRA_BODY")
TODAY = re.compile(r"current_date|\btoday\b|\bnow\b", re.I)


def version(model, tables, documents, definitions, live=None):
    """Changes whenever the model, the files, the definitions or the answering code change."""
    code = [(Path(__file__).parent / f"{name}.py").read_text("utf-8") for name in SHAPING]
    names = [chat.model_name for chat in getattr(model, "chats", ())]
    data = [[t.name, t.headers, t.types, t.rows] for t in tables]
    return hashlib.sha256(json.dumps([code, [os.getenv(name) for name in SETTINGS], names, data, documents, definitions, *([live] if live else [])]).encode()).hexdigest()


def key(version, question):
    """Capitals, spacing and closing punctuation do not change a question. Any other difference might."""
    plain = re.sub(r"\s+", " ", question.casefold()).strip(" ?.!")
    return hashlib.sha256(f"{version}\n{plain}".encode()).hexdigest()


def keepable(events):
    """The events to show again, or None. Only complete answers that passed the check and stay true tomorrow are kept."""
    last = events[-1]
    if last["type"] != "done" or last["mode"] != "model" or last["status"] not in ("answered", "not_in_data"):
        return None
    if any(e["type"] == "checked" and e["problems"] for e in events):
        return None
    if not any(e["type"] == "independent" for e in events) or any(e["type"] == "sql" and TODAY.search(e["sql"]) for e in events):
        return None
    kept, text = [], ""
    for event in events:
        if event["type"] == "restart":
            text = ""
        elif event["type"] == "token":
            text += event["text"]
        elif event["type"] != "independent":
            kept.append(event)
    # The text goes where the check follows it, or right before the end.
    place = next((i for i, e in enumerate(kept) if e.get("id") == "verify"), len(kept) - 1)
    return [*kept[:place], {"type": "token", "text": text}, *kept[place:]]
