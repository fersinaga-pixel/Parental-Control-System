import os
import sqlite3
from datetime import datetime, timezone
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Parental Control API")

DB = os.getenv("DATABASE_PATH", "parental.db")
PARENT_KEY = os.getenv("PARENT_KEY", "change-parent-key")
CHILD_KEY = os.getenv("CHILD_KEY", "change-child-key")


def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                battery INTEGER DEFAULT 0,
                usage_today INTEGER DEFAULT 0,
                screen_limit INTEGER DEFAULT 120,
                last_seen TEXT
            )
        """)


init_db()


def authorize(key, expected):
    if key != f"Bearer {expected}":
        raise HTTPException(status_code=401, detail="Unauthorized")


class RegisterInput(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    consent: bool


class HeartbeatInput(BaseModel):
    device_id: str
    battery: int = Field(ge=0, le=100)


class UsageInput(BaseModel):
    device_id: str
    minutes: int = Field(ge=0, le=1440)


class LimitInput(BaseModel):
    device_id: str
    minutes: int = Field(ge=1, le=1440)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/child/register")
def register(data: RegisterInput,
             authorization: str = Header(default="")):
    authorize(authorization, CHILD_KEY)

    if not data.consent:
        raise HTTPException(403, "User consent required")

    with connect() as db:
        db.execute("""
            INSERT OR REPLACE INTO devices
            (id, name, battery, usage_today, screen_limit, last_seen)
            VALUES (?, ?, 0, 0, 120, ?)
        """, (data.device_id, data.name, datetime.now(timezone.utc).isoformat()))

    return {"registered": True}


@app.post("/api/child/heartbeat")
def heartbeat(data: HeartbeatInput,
              authorization: str = Header(default="")):
    authorize(authorization, CHILD_KEY)

    with connect() as db:
        result = db.execute("""
            UPDATE devices SET battery=?, last_seen=?
            WHERE id=?
        """, (
            data.battery,
            datetime.now(timezone.utc).isoformat(),
            data.device_id
        ))

        if result.rowcount == 0:
            raise HTTPException(404, "Device not registered")

    return {"received": True}


@app.post("/api/child/usage")
def report_usage(data: UsageInput,
                 authorization: str = Header(default="")):
    authorize(authorization, CHILD_KEY)

    with connect() as db:
        result = db.execute("""
            UPDATE devices SET usage_today=? WHERE id=?
        """, (data.minutes, data.device_id))

        if result.rowcount == 0:
            raise HTTPException(404, "Device not registered")

    return {"received": True}


@app.get("/api/parent/devices")
def devices(authorization: str = Header(default="")):
    authorize(authorization, PARENT_KEY)

    with connect() as db:
        rows = db.execute("SELECT * FROM devices").fetchall()

    now = datetime.now(timezone.utc)

    output = []
    for row in rows:
        last_seen = row["last_seen"]
        online = False

        if last_seen:
            seen = datetime.fromisoformat(last_seen)
            online = (now - seen).total_seconds() < 120

        output.append({
            "id": row["id"],
            "name": row["name"],
            "online": online,
            "battery": row["battery"],
            "usage_today": row["usage_today"],
            "screen_limit_minutes": row["screen_limit"]
        })

    return output


@app.post("/api/parent/set_limit")
def set_limit(data: LimitInput,
              authorization: str = Header(default="")):
    authorize(authorization, PARENT_KEY)

    with connect() as db:
        result = db.execute("""
            UPDATE devices SET screen_limit=? WHERE id=?
        """, (data.minutes, data.device_id))

        if result.rowcount == 0:
            raise HTTPException(404, "Device not registered")

    return {"updated": True, "minutes": data.minutes}


@app.get("/api/parent/usage/{device_id}")
def usage(device_id: str,
          authorization: str = Header(default="")):
    authorize(authorization, PARENT_KEY)

    with connect() as db:
        row = db.execute("""
            SELECT usage_today, screen_limit FROM devices WHERE id=?
        """, (device_id,)).fetchone()

    if row is None:
        raise HTTPException(404, "Device not found")

    return dict(row)
