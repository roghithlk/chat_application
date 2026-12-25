import hashlib, hmac, os, re, secrets, sqlite3
from contextlib import closing
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel

DB = "chat.db"
app = FastAPI()
tokens = {}   # token -> username (cleared when server restarts)
online = {}   # username -> set of sockets (one per open tab)


def query(sql, args=()):
    with closing(sqlite3.connect(DB)) as con, con:
        return con.execute(sql, args).fetchall()


query("CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, salt BLOB, pw BLOB)")
query("""CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, room TEXT, sender TEXT, body TEXT,
    at TEXT DEFAULT CURRENT_TIMESTAMP)""")


class Login(BaseModel):
    username: str
    password: str


def hash_pw(password, salt):
    # never store the real password, only the salted hash
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)


def new_token(name):
    token = secrets.token_urlsafe(32)
    tokens[token] = name
    return {"token": token, "username": name}


@app.post("/register")
def register(data: Login):
    name = data.username.lower()
    if not re.fullmatch(r"[a-z0-9_]{3,20}", name) or len(data.password) < 6:
        raise HTTPException(400, "Username: 3-20 letters/numbers. Password: 6+ characters.")
    salt = os.urandom(16)
    try:
        query("INSERT INTO users VALUES (?,?,?)", (name, salt, hash_pw(data.password, salt)))
    except sqlite3.IntegrityError:
        raise HTTPException(400, "Username already taken")
    return new_token(name)


@app.post("/login")
def login(data: Login):
    name = data.username.lower()
    row = query("SELECT salt, pw FROM users WHERE name=?", (name,))
    if not row or not hmac.compare_digest(row[0][1], hash_pw(data.password, row[0][0])):
        raise HTTPException(401, "Wrong username or password")
    return new_token(name)


@app.get("/")
def home():
    return FileResponse("static/index.html")


def room_for(me, target):
    # "#name" is a group, "@name" is a private chat
    if re.fullmatch(r"#[a-z0-9_]{1,20}", target):
        return target
    if re.fullmatch(r"@[a-z0-9_]{3,20}", target):
        # sorted, so both people get the same room
        return "dm:" + ":".join(sorted([me, target[1:]]))
    return None


async def send_to(names, data):
    for name in names:
        for ws in list(online.get(name, ())):
            try:
                await ws.send_json(data)
            except Exception:
                pass  # that tab just closed


async def deliver(me, target, data):
    if target.startswith("#"):
        # groups are open: everyone online gets it, the page files it by group
        await send_to(list(online), {**data, "chat": target})
    else:
        other = target[1:]
        await send_to([me], {**data, "chat": target})
        if other != me:
            await send_to([other], {**data, "chat": "@" + me})


@app.websocket("/ws")
async def chat(ws: WebSocket):
    await ws.accept()
    me = None
    try:
        me = tokens.get((await ws.receive_json()).get("token"))
        if not me:
            await ws.close(code=4001)
            return
        online.setdefault(me, set()).add(ws)
        await send_to(list(online), {"type": "online", "users": sorted(online)})

        while True:
            msg = await ws.receive_json()
            kind, target = msg.get("type"), str(msg.get("to", ""))
            room = room_for(me, target)
            if not room:
                continue
            if kind == "history":
                rows = query("SELECT sender, body, at FROM messages WHERE room=? "
                             "ORDER BY id DESC LIMIT 50", (room,))
                items = [{"sender": s, "body": b, "at": a} for s, b, a in reversed(rows)]
                await ws.send_json({"type": "history", "chat": target, "items": items})
            elif kind == "typing":
                await deliver(me, target, {"type": "typing", "sender": me})
            elif kind == "message":
                body = str(msg.get("body", "")).strip()[:1000]
                if body:
                    query("INSERT INTO messages (room, sender, body) VALUES (?,?,?)",
                          (room, me, body))
                    await deliver(me, target, {"type": "message", "sender": me, "body": body})
    except WebSocketDisconnect:
        pass
    finally:
        if me in online:
            online[me].discard(ws)
            if not online[me]:
                del online[me]
            await send_to(list(online), {"type": "online", "users": sorted(online)})
