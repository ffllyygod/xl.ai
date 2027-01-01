import asyncio
import unittest
from types import SimpleNamespace

from langgraph.checkpoint.memory import InMemorySaver

from test_api import UNRELATED, query, turn
from xlai.graph import build
from xlai.llm import Model, ModelUnavailable, Plan


class Chat:
    """A provider that sends the given pieces. A number means: stay silent for that many seconds."""

    model_name = "fake"

    def __init__(self, *pieces, plan=None):
        self.pieces, self.reply = pieces, plan

    async def astream(self, messages):
        for piece in self.pieces:
            if isinstance(piece, (int, float)):
                await asyncio.sleep(piece)
            else:
                yield SimpleNamespace(text=piece)

    def with_structured_output(self, *_, **__):
        return self

    async def ainvoke(self, messages):
        if self.reply is None:
            await asyncio.sleep(60)
        return self.reply


class Quick(Model):
    PLAN_SECONDS = FIRST_WORDS_SECONDS = NEXT_WORDS_SECONDS = .05


def answer(*chats):
    async def collect():
        return [piece async for piece in Quick(*chats).answer("?", {})]
    return asyncio.run(collect())


class DeadlineTests(unittest.TestCase):
    def test_healthy_model_is_used_alone(self):
        self.assertEqual(answer(Chat("a", "", "b"), Chat("other")), ["a", "b"])

    def test_silence_moves_to_the_other_model(self):
        self.assertEqual(answer(Chat(60, "late"), Chat("ok")), ["ok"])
        self.assertEqual(answer(Chat("half", 60), Chat("ok")), ["half", None, "ok"])
        self.assertEqual(answer(Chat(), Chat("ok")), ["ok"])

    def test_silence_everywhere_is_an_error(self):
        with self.assertRaises(ModelUnavailable):
            answer(Chat(60), Chat("half", 60))

    def test_plan_moves_on_after_its_deadline(self):
        plan = Plan(action="answer")
        self.assertIs(asyncio.run(Quick(Chat(), Chat(plan=plan)).plan("?", [], [])), plan)
        with self.assertRaises(ModelUnavailable):
            asyncio.run(Quick(Chat(), Chat()).plan("?", [], []))

    def test_it_is_not_there_needs_a_reason(self):
        silent, said, sent = Plan(action="cannot_answer"), Plan(action="cannot_answer", message="No such column."), []
        for second, expected in ((Plan(action="query", sql="SELECT 1"), "query"), (said, "cannot_answer")):
            self.assertEqual(asyncio.run(Quick(Chat(plan=silent), Chat(plan=second)).plan("?", [], [], sent=lambda messages: sent.append(len(messages)))).action, expected)
        self.assertEqual(sent, [2, 3, 2, 3])
        self.assertIs(asyncio.run(Quick(Chat(plan=silent), Chat()).plan("?", [], [])), silent)
        self.assertIs(asyncio.run(Quick(Chat(plan=said), Chat()).plan("?", [], [])), said)

    def test_restarted_answer_keeps_only_the_second_text(self):
        plan = query('SELECT "Temperature" FROM stations')
        model = Quick(Chat("It is 99", 60, plan=plan), Chat("It is 22.", plan=plan))
        events = asyncio.run(turn(build(InMemorySaver()), "How warm?", [UNRELATED], model))
        kinds = [e["type"] for e in events]
        self.assertLess(kinds.index("restart"), len(kinds) - 1 - kinds[::-1].index("token"))
        self.assertEqual((events[-2]["problems"], events[-1]["status"]), ([], "answered"))
