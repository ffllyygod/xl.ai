import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langgraph.checkpoint.memory import InMemorySaver

from test_api import UNRELATED, query, turn
from xlai.graph import build
from xlai.llm import GATEWAY, Model, ModelUnavailable, Plan, VercelToken, gateway_key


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


class SettingsTests(unittest.TestCase):
    def made(self, **settings):
        with patch.dict(os.environ, settings, clear=True):
            return Model.from_env()

    def test_vercel_needs_no_key_and_asks_for_no_training_and_no_retention(self):
        model = self.made(VERCEL="1", LLM_API_KEY="of another provider", LLM_EXTRA_BODY='{"theirs": 1}')
        self.assertEqual([chat.openai_api_base for chat in model.chats], [GATEWAY] * 2)
        self.assertEqual(len({chat.model_name for chat in model.chats}), 2)
        for chat in model.chats:
            self.assertEqual(chat.extra_body["reasoning"], {"enabled": False})
            asked = chat.extra_body["providerOptions"]["gateway"]
            self.assertTrue(asked["zeroDataRetention"] and asked["disallowPromptTraining"])

    def test_another_model_of_the_gateway_is_not_told_how_to_think(self):
        model = self.made(VERCEL="1", LLM_MODEL="anthropic/claude-haiku-5.5")
        self.assertEqual([(chat.model_name, set(chat.extra_body)) for chat in model.chats], [("anthropic/claude-haiku-5.5", {"providerOptions"}), ("zai/glm-5.3", {"providerOptions", "reasoning"})])

    def test_another_provider_gets_its_own_key_and_nothing_of_the_gateway(self):
        model = self.made(VERCEL="1", LLM_BASE_URL="https://models.example/v1", LLM_API_KEY="k", LLM_MODEL="m", LLM_EXTRA_BODY='{"theirs": 1}')
        self.assertEqual([(c.openai_api_base, c.model_name, c.extra_body) for c in model.chats], [("https://models.example/v1", "m", {"theirs": 1})] * 2)
        self.assertIsNone(self.made(LLM_BASE_URL="https://models.example/v1", LLM_MODEL="m"))

    def test_without_settings_there_is_no_model(self):
        self.assertIsNone(self.made())

    def test_each_request_uses_its_own_token(self):
        async def asks(token):
            seen = []
            async def app(*_):
                await asyncio.sleep(0)
                seen.append(await asyncio.create_task(gateway_key()))
            headers = [(b"x-vercel-oidc-token", token)] if token else []
            await VercelToken(app)({"type": "http", "headers": headers}, None, None)
            return seen[0]

        async def together():
            return await asyncio.gather(asks(b"one"), asks(b"two"), asks(None))
        with patch.dict(os.environ, {"VERCEL_OIDC_TOKEN": "local"}, clear=True):
            self.assertEqual(asyncio.run(together()), ["one", "two", "local"])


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

    def test_the_last_attempt_may_take_longer_than_the_first(self):
        class Patient(Model):
            FIRST_WORDS_SECONDS, PATIENCE = .5, .2

        async def collect(*chats):
            return [piece async for piece in Patient(*chats).answer("?", {})]
        self.assertEqual(asyncio.run(collect(Chat(.25, "slow"), Chat("other"))), ["other"])
        self.assertEqual(asyncio.run(collect(Chat(60), Chat(.25, "slow"))), ["slow"])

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
