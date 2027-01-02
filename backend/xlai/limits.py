"""How many questions and uploads are allowed. The numbers live in the two functions at the top."""
import hashlib
import time
from dataclasses import dataclass

MINUTE, HOUR, DAY = 60, 3600, 86400
BUSY = "Many people are asking right now. Please try again in a minute."


@dataclass(frozen=True)
class Rule:
    key: str
    most: int
    seconds: int
    message: str


def question_rules(visitor=None, member=None, stocks=False):
    """Rules for one question, checked in order. The first one that is used up stops the question.

    Every question costs the owner of this site money, so the days are limited as well as the minutes. The demo
    may use only a part of what everyone shares, so demo visitors can never lock out signed-in members. One person
    cannot use up a day either, not with several workspaces and not in the demo. The open stock page counts its days on its
    own, with more for each visitor, because a whole office can share one address.
    """
    everyone = [Rule("everyone", 12, MINUTE, BUSY), Rule("everyone:day", 600, DAY, "All questions for today are used up. Please try again tomorrow.")]
    if member:
        return [Rule(f"member:{member.user}", 6, MINUTE, "You can ask 6 questions a minute. Please wait a moment."),
                Rule(f"member:{member.user}:day", 100, DAY, "You have used your 100 questions for today."),
                Rule(f"questions:{member.workspace}", 100, DAY, "This workspace has used its 100 questions for today."),
                *everyone]
    a_minute = Rule(f"visitor:{visitor}", 6, MINUTE, "You can ask 6 questions a minute. Please wait a moment.")
    if stocks:
        return [a_minute,
                Rule(f"visitor:{visitor}:stocks:day", 100, DAY, "You have used your 100 questions about shares for today. Please try again tomorrow."),
                Rule("demo", 8, MINUTE, BUSY),
                Rule("stocks:day", 200, DAY, "The questions about shares are used up for today. Please try again tomorrow."),
                *everyone]
    return [a_minute,
            Rule(f"visitor:{visitor}:day", 60, DAY, "You have used your 60 demo questions for today. Please try again tomorrow."),
            Rule("demo", 8, MINUTE, BUSY),
            Rule("demo:day", 200, DAY, "The demo has used its questions for today. Please try again tomorrow."),
            *everyone]


def lookup_rules(visitor=None, member=None):
    """Rules for reading without the model. These protect the server, not the model provider."""
    who = f"workspace:{member.workspace}" if member else f"visitor:{visitor}"  # All keys of a workspace count together.
    return [Rule(f"lookups:{who}", 30, MINUTE, "At most 30 lookups a minute. Please wait a moment."),
            Rule(f"lookups:{'members' if member else 'demo'}", 300 if member else 60, MINUTE, BUSY)]


def view_rules(visitor=None, member=None):
    """For looking through tables, where every click is a lookup."""
    who = f"workspace:{member.workspace}" if member else f"visitor:{visitor}"
    return [Rule(f"views:{who}", 60, MINUTE, "At most 60 views a minute. Please wait a moment."),
            Rule(f"views:{'members' if member else 'demo'}", 300, MINUTE, BUSY)]


def upload_rules(member):
    return [Rule(f"uploads:{member.workspace}", 40, HOUR, "You can add 40 files an hour. Please try again later."),
            Rule("uploads", 500, DAY, "Uploads are paused for today. Please try again tomorrow.")]


def connection_rules(member):
    """Rules for reaching out to a customer's database. Without them, this server could be used to try passwords."""
    return [Rule(f"connections:{member.workspace}", 20, HOUR, "You can try 20 connections an hour. Please try again later."),
            Rule("connections", 300, DAY, "Connecting databases is paused for today. Please try again tomorrow.")]


def anonymous(address, secret):
    """A stand-in for an IP address that cannot be turned back into it without the secret."""
    return hashlib.blake2b(address.encode(), key=hashlib.sha256(secret.encode()).digest(), digest_size=16).hexdigest()


class MemoryCounter:
    """Used without a database, or while it is unreachable. Each server instance counts separately."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.windows = clock, {}

    async def count(self, key, seconds):
        now = self.clock()
        self.windows = {k: w for k, w in self.windows.items() if w[1] > now}
        count, ends = self.windows.get(key, (0, now + seconds))
        self.windows[key] = (count + 1, ends)
        return count + 1


async def refusal(counter, rules):
    """Count this request. Returns the message of the first rule that is used up, or None."""
    for rule in rules:
        if await counter.count(rule.key, rule.seconds) > rule.most:
            return rule.message
    return None
