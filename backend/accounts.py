"""Local academic prototype accounts. Private workspaces are separate SQLite files."""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

active_db = ContextVar('folioiq_active_db', default=None)
ITERATIONS = 600_000
TTL = 7 * 24 * 3600

class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=8, max_length=128)

def username_key(value):
    value = value.strip().lower()
    if not re.fullmatch(r'[a-z0-9_.-]{3,40}', value):
        raise HTTPException(422, 'Use 3–40 letters, numbers, dots, underscores or hyphens for your username.')
    return value

def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), ITERATIONS).hex()

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def register(app, legacy_path, initialize_workspace):
    legacy_path = Path(legacy_path).resolve()
    registry = legacy_path.with_name(legacy_path.stem + '_accounts.sqlite3')
    workspace_dir = legacy_path.with_name(legacy_path.stem + '_workspaces')
    workspace_dir.mkdir(parents=True, exist_ok=True)
    @contextmanager
    def registry_db():
        conn = sqlite3.connect(registry, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()
    with registry_db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password_hash TEXT NOT NULL, legacy INTEGER UNIQUE)')
        c.execute('CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires INTEGER NOT NULL)')
    def user_path(row):
        return legacy_path if row['legacy'] == 1 else workspace_dir / (row['id'] + '.sqlite3')
    def session(c, user):
        token = secrets.token_urlsafe(32)
        c.execute('DELETE FROM sessions WHERE expires<=?', (int(time.time()),))
        c.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token), user['id'], int(time.time()) + TTL))
        return {'token':token, 'username':user['username'], 'existing_workspace':user['legacy']==1}
    def auth_token(req):
        value = req.headers.get('authorization','')
        return value[7:] if value.startswith('Bearer ') and len(value)<512 else ''
    def lookup(req):
        token = auth_token(req)
        if not token: return None
        with registry_db() as c:
            return c.execute('SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=? AND s.expires>?', (digest(token),int(time.time()))).fetchone()
    @app.middleware('http')
    async def account_scope(req: Request, call_next):
        path = req.url.path.rstrip('/')
        public = path in ('/api/health','/api/auth/status','/api/auth/register','/api/auth/login')
        if req.method == 'OPTIONS' or not (path == '/api' or path.startswith('/api/')) or public:
            return await call_next(req)
        user = lookup(req)
        if user is None:
            # Keep CORS headers for the two supported local frontend origins.
            headers = {'Cache-Control':'no-store'}
            origin = req.headers.get('origin')
            if origin in ('http://localhost:5173','http://127.0.0.1:5173'):
                headers.update({'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Credentials':'true','Vary':'Origin'})
            return JSONResponse({'detail':'Please sign in again.'}, status_code=401, headers=headers)
        ctx = active_db.set(user_path(user))
        try:
            res = await call_next(req)
            res.headers['Cache-Control'] = 'no-store'
            return res
        finally:
            active_db.reset(ctx)
    @app.get('/api/auth/status')
    def status():
        with registry_db() as c:
            return {'first_setup':not bool(c.execute('SELECT 1 FROM users LIMIT 1').fetchone())}
    @app.post('/api/auth/register')
    def create(data:Credentials):
        key=username_key(data.username)
        salt=secrets.token_hex(16); encoded=password_hash(data.password,salt)
        uid=secrets.token_hex(16)
        with registry_db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM users WHERE username=?',(key,)).fetchone():
                raise HTTPException(409,'That username is already taken.')
            first=not bool(c.execute('SELECT 1 FROM users LIMIT 1').fetchone())
            # First local account claims the existing DB in place. Never copy or overwrite it.
            if not first:
                ctx=active_db.set(workspace_dir / (uid+'.sqlite3'))
                try: initialize_workspace()
                finally: active_db.reset(ctx)
            c.execute('INSERT INTO users VALUES(?,?,?,?,?)',(uid,key,salt,encoded,1 if first else None))
            return session(c,{'id':uid,'username':key,'legacy':1 if first else None})
    @app.post('/api/auth/login')
    def login(data:Credentials):
        key=username_key(data.username)
        with registry_db() as c:
            user=c.execute('SELECT * FROM users WHERE username=?',(key,)).fetchone()
            calculated=password_hash(data.password,user['salt'] if user else '00'*16)
            if user is None or not hmac.compare_digest(calculated,user['password_hash']):
                raise HTTPException(401,'Incorrect username or password.')
            return session(c,user)
    @app.get('/api/auth/me')
    def me(req:Request):
        row=lookup(req)
        if row is None: raise HTTPException(401,'Please sign in again.')
        return {'username':row['username'],'existing_workspace':row['legacy']==1}
    @app.post('/api/auth/logout')
    def logout(req:Request):
        with registry_db() as c:
            c.execute('DELETE FROM sessions WHERE token_hash=?',(digest(auth_token(req)),))
        return {'signed_out':True}
