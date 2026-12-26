"""Lokale Embeddings (fastembed/ONNX, kein API-Key) und Relevanz-Score mit Lernen aus 👍/👎 (Rocchio)."""
import hashlib
import json
import re
from pathlib import Path
from typing import Protocol

import numpy as np

from .db import Database

ROCCHIO_PROFILE, ROCCHIO_LIKED, ROCCHIO_DISLIKED = 1.0, 0.75, 0.25
EMBED_CHARS = 2000          # Titel + Anfang der Anzeige reichen für die Relevanz
_E5 = "intfloat/multilingual-e5"


class Embedder(Protocol):
    model: str

    def embed(self, texts: list[str], query: bool = False) -> np.ndarray: ...


class FastEmbedder:
    """Modell wird beim ersten Lauf heruntergeladen (einmalig) und unter DATA_DIR/models abgelegt."""

    def __init__(self, model: str, cache_dir: Path):
        from fastembed import TextEmbedding  # erst hier: großer Import, nur bei Bedarf

        self.model = model
        self._m = TextEmbedding(model_name=model, cache_dir=str(cache_dir))

    def embed(self, texts: list[str], query: bool = False) -> np.ndarray:
        if self.model.startswith(_E5):        # e5 erwartet Präfixe
            texts = [("query: " if query else "passage: ") + t for t in texts]
        return normalize(np.array(list(self._m.embed(texts)), dtype=np.float32))


class HashEmbedder:
    """Deterministischer Wort-Hash-Vektor: nur für Tests (ohne Modell-Download)."""

    def __init__(self, dim: int = 256):
        self.model, self.dim = f"hash-{dim}", dim

    def embed(self, texts: list[str], query: bool = False) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in re.findall(r"[0-9a-zäöüß+#]+", t.lower()):
                out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1.0
        return normalize(out)


def normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return np.divide(m, n, out=np.zeros_like(m), where=n > 0)


def job_text(title: str, company: str, text: str) -> str:
    return f"{title}\n{company}\n{text[:EMBED_CHARS]}"


def profile_text(profile: dict) -> str:
    return "\n".join(x for x in (profile["text"], ", ".join(profile["keywords"])) if x)


def store_vectors(db: Database, emb: Embedder, job_ids: list[int]) -> int:
    """Berechnet fehlende oder mit anderem Modell erzeugte Vektoren."""
    if not job_ids:
        return 0
    rows = db.all("""SELECT j.id, j.title, j.company, j.text FROM jobs j LEFT JOIN job_vectors v ON v.job_id = j.id
                     WHERE j.id IN (SELECT value FROM json_each(?)) AND (v.job_id IS NULL OR v.model != ?)""", (json.dumps(job_ids), emb.model))
    if not rows:
        return 0
    vecs = emb.embed([job_text(r["title"], r["company"], r["text"]) for r in rows])
    with db.transaction() as c:
        for r, v in zip(rows, vecs):
            c.execute("INSERT INTO job_vectors(job_id, model, dim, vec) VALUES(?,?,?,?) "
                      "ON CONFLICT(job_id) DO UPDATE SET model=excluded.model, dim=excluded.dim, vec=excluded.vec",
                      (r["id"], emb.model, int(v.shape[0]), v.astype(np.float32).tobytes()))
    return len(rows)


def _vectors(db: Database, model: str, where: str = "", params: tuple = ()) -> tuple[list[int], np.ndarray]:
    rows = db.all(f"SELECT v.job_id, v.vec FROM job_vectors v JOIN jobs j ON j.id = v.job_id WHERE v.model = ? {where}",
                  (model, *params))
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    return [r["job_id"] for r in rows], np.stack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])


def preference_vector(db: Database, emb: Embedder, profile: dict) -> np.ndarray | None:
    """Rocchio: Profil + Mittel der 👍 − Mittel der 👎. None, wenn weder Profil noch Feedback vorhanden."""
    parts = []
    ptext = profile_text(profile)
    if ptext:
        parts.append(ROCCHIO_PROFILE * emb.embed([ptext], query=True)[0])
    for vote, weight in ((1, ROCCHIO_LIKED), (-1, -ROCCHIO_DISLIKED)):
        _, m = _vectors(db, emb.model, "AND j.id IN (SELECT job_id FROM feedback WHERE vote = ?)", (vote,))
        if len(m):
            parts.append(weight * m.mean(axis=0))
    if not parts or (not ptext and not db.one("SELECT 1 FROM feedback WHERE vote = 1")):
        return None
    return normalize(np.sum(parts, axis=0))


def rescore(db: Database, emb: Embedder, profile: dict) -> int:
    """Score (Kosinus, −1…1) für alle Stellen mit Vektor des aktuellen Modells neu berechnen."""
    pref = preference_vector(db, emb, profile)
    ids, m = _vectors(db, emb.model)
    if pref is None or not ids:
        return 0
    scores = m @ pref
    with db.transaction() as c:
        c.executemany("UPDATE jobs SET score = ? WHERE id = ?", [(float(s), i) for i, s in zip(ids, scores)])
    return len(ids)
