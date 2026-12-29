"""Single-machine accounts for the loopback server. No remote identity provider."""
from contextlib import closing, contextmanager
import hashlib
import re
import secrets
import sqlite3
import time


@contextmanager
def connection(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def initialize(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    with connection(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, first_name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
                salt BLOB NOT NULL, password_hash BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                digest BLOB PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                expires INTEGER NOT NULL
            );
        """)


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 << 20)


def field(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Missing {key}')
    return value


def credentials(data):
    email = field(data, 'email').strip().lower()
    password = field(data, 'password')
    if len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        raise ValueError('Enter a valid email address')
    if not 8 <= len(password) <= 256:
        raise ValueError('Use 8–256 characters for your password')
    return email, password


def signup(path, data):
    email, password = credentials(data)
    name = field(data, 'firstName').strip()
    if len(name) > 80:
        raise ValueError('Use up to 80 characters for your name')
    salt = secrets.token_bytes(16)
    with connection(path) as db:
        db.execute('INSERT INTO users(first_name,email,salt,password_hash) VALUES(?,?,?,?)',
                   (name, email, salt, password_hash(password, salt)))
    return email


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def login(path, data, previous):
    email, password = credentials(data)
    with connection(path) as db:
        row = db.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
        candidate = password_hash(password, row['salt'] if row else bytes(16))
        if not row or not secrets.compare_digest(row['password_hash'], candidate):
            return None
        ttl = 30 * 86400 if data.get('rememberMe') is True else 12 * 3600
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute('DELETE FROM sessions WHERE expires<=? OR digest=?', (now, digest(previous)))
        db.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token), row['id'], now + ttl))
    return row['id'], row['first_name'], token, ttl


def current_user(path, token):
    if not token:
        return None
    with connection(path) as db:
        row = db.execute("""
            SELECT id, first_name, email FROM users JOIN sessions ON users.id=sessions.user_id
            WHERE sessions.digest=? AND sessions.expires>?
        """, (digest(token), int(time.time()))).fetchone()
        return dict(row) if row else None


def logout(path, token):
    with connection(path) as db:
        db.execute('DELETE FROM sessions WHERE digest=?', (digest(token),))
