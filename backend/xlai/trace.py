"""What happened during one question: steps, model calls, time, tokens and price. Never any content."""
import time
from uuid import uuid4


class Trace:
    def __init__(self, clock=time.monotonic):
        self.clock, self.id, self.started = clock, str(uuid4()), clock()
        self.spans, self.calls, self.first_word, self.warned = [], [], None, False

    def _now(self):
        return round(self.clock() - self.started, 3)

    def _close(self):
        if self.spans and self.spans[-1]["seconds"] is None:
            self.spans[-1]["seconds"] = round(self._now() - self.spans[-1]["start"], 3)

    def see(self, event):
        """Follow the events of a question. A step lasts until the next one begins."""
        match event["type"]:
            case "step":
                self._close()
                self.spans.append({"id": event["id"], "label": event["label"], "start": self._now(), "seconds": None})
            case "token" if self.first_word is None:
                self.first_word = self._now()
            case "checked":
                self.warned = bool(event["problems"])
            case "call":
                # A call is reported before the next step begins, so it belongs to the last one.
                self.calls.append({"step": len(self.spans) - 1, "purpose": event["purpose"], "model": event["model"], "start": round(event["at"] - self.started, 3),
                                   **{key: event.get(key) for key in ("seconds", "input", "output", "cached", "cost", "list", "error")}})

    def _tokens(self, kind):
        known = [call[kind] for call in self.calls if call[kind] is not None]
        return sum(known) if known else None  # Not every provider reports tokens. Unknown is not zero.

    def end(self):
        self._close()
        return {"id": self.id, "seconds": self._now(), "first_word": self.first_word, "input": self._tokens("input"),
                "output": self._tokens("output"), "cost": self._tokens("cost"), "list": self._tokens("list"), "spans": self.spans, "calls": self.calls}
