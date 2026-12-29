from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import local_accounts as accounts


class LocalAccountsTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / 'accounts.sqlite3'
        accounts.initialize(self.db)
        self.data = dict(firstName='Demo', email='Test@example.test', password='sample passphrase')
        accounts.signup(self.db, self.data)

    def test_user_login_expiry_and_revocation(self):
        self.assertIsNone(accounts.login(self.db, dict(self.data, password='wrong password'), ''))
        _, _, token, ttl = accounts.login(self.db, self.data, '')
        self.assertEqual(accounts.current_user(self.db, token)['email'], 'test@example.test')
        with patch('backend.local_accounts.time.time', return_value=10**10 + ttl):
            self.assertIsNone(accounts.current_user(self.db, token))
        accounts.logout(self.db, token)
        self.assertIsNone(accounts.current_user(self.db, token))

    def test_duplicate_email_and_private_storage(self):
        with self.assertRaises(sqlite3.IntegrityError):
            accounts.signup(self.db, dict(self.data, email='test@example.test'))
        self.assertNotIn(self.data['password'].encode(), self.db.read_bytes())
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
