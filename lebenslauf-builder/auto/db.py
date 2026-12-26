"""Lokale SQLite-Datenbank (DATA_DIR/auto.db): Schema mit Versionsnummer und Migrationen."""
import json
import sqlite3
import threading
import weakref
from datetime import datetime, timezone
from pathlib import Path

# Jede Migration genau einmal, in dieser Reihenfolge. Bestehende Einträge nie ändern, nur neue anhängen.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE jobs (
        id            INTEGER PRIMARY KEY,
        source        TEXT NOT NULL,
        external_id   TEXT,
        url           TEXT,
        url_key       TEXT,
        content_hash  TEXT NOT NULL UNIQUE,
        title         TEXT NOT NULL,
        company       TEXT NOT NULL DEFAULT '',
        location      TEXT NOT NULL DEFAULT '',
        remote        INTEGER CHECK (remote IN (0, 1)),
        salary_min    INTEGER,
        salary_max    INTEGER,
        posted_at     TEXT,
        found_at      TEXT NOT NULL,
        text          TEXT NOT NULL DEFAULT '',
        profile_text  TEXT NOT NULL DEFAULT '',
        status        TEXT NOT NULL DEFAULT 'new'
                      CHECK (status IN ('new', 'filtered', 'scored', 'verified', 'rejected', 'extracted', 'ready', 'applied', 'archived')),
        filter_reason TEXT,
        score         REAL,
        raw           TEXT
    );
    CREATE UNIQUE INDEX jobs_url_key ON jobs(url_key) WHERE url_key IS NOT NULL;
    CREATE INDEX jobs_status ON jobs(status);
    CREATE TABLE job_vectors (
        job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        model  TEXT NOT NULL,
        dim    INTEGER NOT NULL,
        vec    BLOB NOT NULL
    );
    CREATE TABLE feedback (
        job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        vote   INTEGER NOT NULL CHECK (vote IN (-1, 1)),
        at     TEXT NOT NULL
    );
    CREATE TABLE job_checks (
        job_id   INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        kind     TEXT NOT NULL CHECK (kind IN ('verify', 'extract', 'gaps')),
        result   TEXT NOT NULL,
        provider TEXT NOT NULL,
        model    TEXT NOT NULL,
        at       TEXT NOT NULL,
        PRIMARY KEY (job_id, kind)
    );
    CREATE TABLE skills (
        id         INTEGER PRIMARY KEY,
        name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
        aliases    TEXT NOT NULL DEFAULT '[]',
        status     TEXT NOT NULL CHECK (status IN ('has', 'has_not', 'similar_confirmed')),
        evidence   TEXT NOT NULL DEFAULT '',
        source     TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    );
    CREATE TABLE questions (
        id          INTEGER PRIMARY KEY,
        job_id      INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
        term        TEXT NOT NULL COLLATE NOCASE,
        kind        TEXT NOT NULL CHECK (kind IN ('renamed', 'similar', 'unknown')),
        suggestion  TEXT NOT NULL DEFAULT '',
        status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'dismissed')),
        answer      TEXT,
        created_at  TEXT NOT NULL,
        answered_at TEXT
    );
    CREATE UNIQUE INDEX questions_open_term ON questions(term) WHERE status = 'open';
    CREATE TABLE cv_versions (
        id         INTEGER PRIMARY KEY,
        base_id    INTEGER REFERENCES cv_versions(id),
        job_id     INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
        cv         TEXT NOT NULL,
        patches    TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL
    );
    CREATE TABLE applications (
        id            INTEGER PRIMARY KEY,
        job_id        INTEGER NOT NULL UNIQUE REFERENCES jobs(id),
        cv_version_id INTEGER REFERENCES cv_versions(id),
        cover_letter  TEXT NOT NULL DEFAULT '',
        status        TEXT NOT NULL DEFAULT 'draft'
                      CHECK (status IN ('draft', 'approved', 'sent', 'reply', 'interview', 'rejected', 'failed', 'manual')),
        channel       TEXT CHECK (channel IN ('email', 'portal', 'manual')),
        created_at    TEXT NOT NULL,
        approved_at   TEXT,
        sent_at       TEXT,
        updated_at    TEXT NOT NULL,
        error         TEXT
    );
    CREATE TABLE runs (
        id          INTEGER PRIMARY KEY,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        status      TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed')),
        counts      TEXT NOT NULL DEFAULT '{}',
        error       TEXT
    );
    CREATE TABLE batches (
        id         TEXT PRIMARY KEY,
        step       TEXT NOT NULL,
        provider   TEXT NOT NULL,
        model      TEXT NOT NULL,
        status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ended', 'failed')),
        item_count INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        ended_at   TEXT
    );
    CREATE TABLE batch_items (
        batch_id  TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
        custom_id TEXT NOT NULL,
        job_id    INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
        PRIMARY KEY (batch_id, custom_id)
    );
    CREATE TABLE llm_calls (
        id                 INTEGER PRIMARY KEY,
        at                 TEXT NOT NULL,
        step               TEXT NOT NULL,
        provider           TEXT NOT NULL,
        model              TEXT NOT NULL,
        batch              INTEGER NOT NULL DEFAULT 0,
        job_id             INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
        input_tokens       INTEGER NOT NULL DEFAULT 0,
        output_tokens      INTEGER NOT NULL DEFAULT 0,
        cache_write_tokens INTEGER NOT NULL DEFAULT 0,
        cache_read_tokens  INTEGER NOT NULL DEFAULT 0,
        cost_usd           REAL NOT NULL DEFAULT 0,
        ok                 INTEGER NOT NULL DEFAULT 1,
        error              TEXT
    );
    CREATE TABLE events (
        id     INTEGER PRIMARY KEY,
        at     TEXT NOT NULL,
        kind   TEXT NOT NULL,
        job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
        detail TEXT NOT NULL DEFAULT '{}'
    );
    """,
    # 2: Versand (Etappe 6): Empfänger und Betreff je Bewerbung
    """
    ALTER TABLE applications ADD COLUMN recipient TEXT NOT NULL DEFAULT '';
    ALTER TABLE applications ADD COLUMN subject TEXT NOT NULL DEFAULT '';
    """,
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """Eine Verbindung pro Prozess, Zugriffe über eine Sperre serialisiert (ThreadingHTTPServer + Hintergrundläufe)."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        weakref.finalize(self, self.conn.close)
        self.conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    @property
    def version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self) -> None:
        with self.lock:
            current = self.version
            if current > len(MIGRATIONS):
                raise RuntimeError(f"Datenbank ist neuer (v{current}) als diese App (v{len(MIGRATIONS)}). Bitte App aktualisieren.")
            for i in range(current, len(MIGRATIONS)):
                # executescript committet selbst; BEGIN/COMMIT im Skript macht die Migration atomar
                try:
                    self.conn.executescript(f"BEGIN;\n{MIGRATIONS[i]}\nPRAGMA user_version = {i + 1};\nCOMMIT;")
                except sqlite3.Error:
                    if self.conn.in_transaction:
                        self.conn.execute("ROLLBACK")
                    raise

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, params)

    def all(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, params).fetchone()

    def transaction(self):
        return _Tx(self)

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    # ── Einstellungen (JSON pro Schlüssel) ──
    def get_setting(self, key: str, default=None):
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value) -> None:
        self.execute("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (key, json.dumps(value, ensure_ascii=False, sort_keys=True)))

    # ── Protokoll ──
    def log_event(self, kind: str, job_id: int | None = None, **detail) -> None:
        self.execute("INSERT INTO events(at, kind, job_id, detail) VALUES(?, ?, ?, ?)",
                     (now(), kind, job_id, json.dumps(detail, ensure_ascii=False, sort_keys=True)))


class _Tx:
    def __init__(self, db: Database):
        self.db = db

    def __enter__(self) -> sqlite3.Connection:
        self.db.lock.acquire()
        try:
            self.db.conn.execute("BEGIN")
        except BaseException:
            self.db.lock.release()      # sonst blockiert jeder weitere Zugriff für immer
            raise
        return self.db.conn

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.db.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        except sqlite3.Error:
            if self.db.conn.in_transaction:     # z. B. Platte voll: nicht in der Transaktion hängen bleiben
                self.db.conn.execute("ROLLBACK")
            raise
        finally:
            self.db.lock.release()
