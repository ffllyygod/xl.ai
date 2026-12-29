"""Loopback-only development server for the built client and file inspection."""
import csv
import io
import json
import sqlite3
from http.cookies import SimpleCookie, CookieError
from . import local_accounts as accounts
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from mimetypes import guess_type
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'client/dist'
LIMIT = 2 * 1024 * 1024


def preview(raw, kind):
    text = raw.decode('utf-8-sig')
    if not text.strip() or '\x00' in text:
        raise ValueError('Expected nonempty UTF-8 text')
    if kind in ('txt', 'md'):
        return {'characters': len(text), 'excerpt': text[:2000]}
    if kind not in ('csv', 'tsv'):
        raise ValueError('Choose CSV, TSV, TXT or Markdown')
    rows = csv.reader(io.StringIO(text, newline=''), delimiter=',' if kind == 'csv' else '\t', strict=True)
    headers = next(rows)
    if not headers or len(headers) > 200:
        raise ValueError('Expected a header with 1–200 columns')
    sample = []
    count = 0
    for row in rows:
        if not row:
            continue
        if len(row) != len(headers):
            raise ValueError(f'Inconsistent column count near line {rows.line_num}')
        count += 1
        if count <= 5:
            sample.append(row)
    return {'columns': headers, 'rows': count, 'first_rows': sample}


class Local(BaseHTTPRequestHandler):
    database = Path.home() / '.local/share/insipredict/accounts.sqlite3'

    def token(self):
        try:
            return SimpleCookie(self.headers.get('Cookie', ''))['insipredict'].value
        except (KeyError, CookieError):
            return ''


    def reply(self, status, data, mime='application/json', cookie=None):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        if cookie is not None:
            self.send_header('Set-Cookie', f'insipredict={cookie}; HttpOnly; SameSite=Strict; Path=/')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/api/health':
            return self.reply(200, {'preview': True, 'llm': False, 'database': True})
        if path == '/auth/check_login':
            user = accounts.current_user(self.database, self.token())
            return self.reply(200, {'logged_in': bool(user), 'user': user})
        if path.startswith(('/auth/', '/api/', '/socket.io/')):
            return self.reply(503, {'error': 'Legacy service unavailable in local preview'})
        if path == '/local':
            file = ROOT / 'backend/local.html'
        elif path.startswith('/assets/') or path == '/logo.svg':
            file = (DIST / path[1:]).resolve()
            if not file.is_relative_to(DIST) or not file.is_file():
                return self.send_error(404)
        else:
            file = DIST / 'index.html'
        self.reply(200, file.read_bytes(), guess_type(file.name)[0])

    def do_POST(self):
        if self.headers.get('Origin') != 'http://127.0.0.1:5173':
            return self.reply(403, {'error': 'Local requests only'})
        if self.path == '/auth/logout':
            accounts.logout(self.database, self.token())
            return self.reply(200, {'success': True}, cookie='; Max-Age=0')
        if self.path not in ('/api/preview', '/api/analyze', '/auth/signup', '/auth/login'):
            return self.reply(503, {'error': 'Service unavailable locally'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            limit = LIMIT if self.path == '/api/preview' else 6 * LIMIT
            if self.path.startswith('/auth/'):
                limit = 4096
            if not 0 < size <= limit:
                return self.reply(413, {'error': 'Empty request or size limit exceeded'})
            raw = self.rfile.read(size)
            if self.path == '/api/preview':
                return self.reply(200, preview(raw, self.headers.get('X-Format')))
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError('Expected a JSON object')
            if self.path == '/auth/signup':
                email = accounts.signup(self.database, data)
                return self.reply(201, {'success': True, 'requires_verification': False, 'email': email})
            if self.path == '/auth/login':
                result = accounts.login(self.database, data, self.token())
                if not result:
                    return self.reply(401, {'error': 'Incorrect email or password'})
                user_id, name, token, ttl = result
                if data.get('rememberMe') is True:
                    token += f'; Max-Age={ttl}'
                return self.reply(200, {'success': True, 'user_insipredict_id': user_id,
                                        'first_name': name}, cookie=token)
            if not accounts.current_user(self.database, self.token()):
                return self.reply(401, {'error': 'Sign in to analyze data'})
            from .analysis import analyze
            text = accounts.field(data, 'text')
            question = accounts.field(data, 'question')
            if len(text.encode()) > LIMIT or len(question) > 4096:
                raise ValueError('Use a file up to 2 MiB and a question up to 4096 characters')
            return self.reply(200, analyze(text, accounts.field(data, 'format'), question))
        except sqlite3.IntegrityError:
            self.reply(409, {'error': 'Email already registered'})
        except (ValueError, csv.Error) as exc:
            self.reply(400, {'error': str(exc)})


if __name__ == '__main__':
    if not (DIST / 'index.html').exists():
        raise SystemExit('Build client/dist first')
    accounts.initialize(Local.database)
    ThreadingHTTPServer(('127.0.0.1', 5173), Local).serve_forever()
