import asyncio
import os
import unittest
import uuid
from pathlib import Path

from fpdf import FPDF

from xlai.documents import passages, read_pages
from xlai.migrate import migrate
from xlai.store import Store, pool

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
DATABASE = os.getenv("TEST_DATABASE_URL")


class ReadingTests(unittest.TestCase):
    def test_pdf_keeps_pages_and_prices(self):
        pages = read_pages("c.pdf", (SAMPLES / "contract-kestrel.pdf").read_bytes())
        self.assertEqual(len(pages), 2)
        self.assertIn("Bearing set: EUR 23.90 per set", pages[1])

    def test_unreadable_files_explain_why(self):
        blank = FPDF()
        blank.add_page()
        locked = FPDF()
        locked.add_page()
        locked.set_encryption(owner_password="a", user_password="b")
        for name, content, reason in (("a.pdf", b"%PDF-1.4 broken", "damaged"), ("a.pdf", bytes(blank.output()), "images"),
                                      ("a.pdf", bytes(locked.output()), "password"), ("a.txt", b"\xff\xfe\x00", "UTF-8"),
                                      ("a.md", b"  ", "no text"), ("a.txt", b"", "nonempty")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                read_pages(name, content)

    def test_passages_stay_on_their_page_and_lose_nothing(self):
        long = "One sentence here. " * 200
        found = passages([long.strip(), "Second page", "x" * 3000])
        self.assertTrue(all(len(p.text) <= 1200 for p in found))
        self.assertEqual({p.page for p in found}, {1, 2, 3})
        self.assertEqual("".join(p.text for p in found if p.page == 3), "x" * 3000)
        self.assertEqual(" ".join(p.text for p in found if p.page == 1).split(), long.split())


@unittest.skipUnless(DATABASE, "TEST_DATABASE_URL is not set")
class StoreTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        asyncio.run(migrate(DATABASE))
        asyncio.run(migrate(DATABASE))  # A second build must change nothing.

    async def asyncSetUp(self):
        self.pool = pool(DATABASE)
        await self.pool.open()
        self.addAsyncCleanup(self.pool.close)
        self.store = Store(self.pool)
        self.mine, self.other = f"test-{uuid.uuid4()}", f"test-{uuid.uuid4()}"

    async def test_price_search_finds_every_contract(self):
        found = await self.store.search("demo", ["contract unit price EUR per"])
        self.assertEqual(len({p["name"] for p in found if "contract" in p["name"] and p["page"] == 2}), 6)

    async def test_supplier_and_policy_search(self):
        first = (await self.store.search("demo", ["Kestrel bearing set price"]))[0]
        self.assertEqual((first["name"], first["page"]), ("contract-kestrel.pdf", 2))
        first = (await self.store.search("demo", ["approval limit managing director"]))[0]
        self.assertEqual((first["name"], first["page"]), ("purchasing-policy.pdf", 1))

    async def test_workspaces_are_separate(self):
        await self.store.add_document(self.mine, "secret.txt", b"The zebra budget is 42")
        self.assertEqual(len(await self.store.search(self.mine, ["zebra budget"])), 1)
        self.assertEqual(await self.store.search(self.other, ["zebra budget"]), [])
        self.assertEqual(await self.store.documents(self.other), [])
        thread = str(uuid.uuid4())
        self.assertTrue(await self.store.use_thread(self.mine, thread))
        self.assertTrue(await self.store.use_thread(self.mine, thread))
        self.assertFalse(await self.store.use_thread(self.other, thread))

    async def test_replacing_a_document_removes_old_passages(self):
        await self.store.add_document(self.mine, "a.txt", b"old walrus text")
        await self.store.add_document(self.mine, "a.txt", b"new text")
        self.assertEqual(await self.store.search(self.mine, ["walrus"]), [])

    async def test_odd_searches_are_harmless(self):
        for query in ("", "the of and", "'; DROP TABLE sources; --", "a & | ! :* <->", "\\", "50% (net)"):
            with self.subTest(query):
                self.assertIsInstance(await self.store.search("demo", [query]), list)
