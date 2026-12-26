"""API-Keys und SMTP-Passwort für Hintergrundläufe: DATA_DIR/secrets.json, nur für den Besitzer lesbar (0600).
Nie in Sync, Export, Logs oder API-Antworten (dort nur maskiert)."""
import json
import os
import re
import threading
from pathlib import Path

NAMES = ("anthropic", "gemini", "openai", "custom", "smtp_password", "adzuna_id", "adzuna_key")
_KEY_RE = re.compile(r"^[\x21-\x7e]{8,300}$")
_PASSWORD_MAX = 300
_LOCK = threading.Lock()


class KeystoreError(ValueError):
    """Ungültiger Key (Text für den Nutzer)."""


class Keystore:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except ValueError:               # beschädigt: zur Seite legen, damit Keys neu eingetragen werden können
            os.replace(self.path, self.path.with_suffix(".broken"))
            print(f"{self.path.name} war beschädigt. Keys bitte neu eintragen.", flush=True)
            return {}
        return {k: v for k, v in data.items() if k in NAMES and isinstance(v, str) and v} if isinstance(data, dict) else {}

    def get(self, name: str) -> str:
        return self._read().get(name, "")

    def masked(self) -> dict[str, str]:
        return {k: mask(v) for k, v in self._read().items()}

    def update(self, changes: dict[str, str | None]) -> dict[str, str]:
        """Setzt Keys (leerer Text oder None löscht). Gibt die maskierte Übersicht zurück."""
        with _LOCK:
            return self._update(changes)

    def _update(self, changes: dict[str, str | None]) -> dict[str, str]:
        data = self._read()
        for name, value in changes.items():
            if name not in NAMES:
                raise KeystoreError(f"Unbekannter Eintrag: {name}")
            if value is None or (isinstance(value, str) and not value.strip()):
                data.pop(name, None)
                continue
            if not isinstance(value, str):
                raise KeystoreError(f"{name}: Text erwartet.")
            value = value.strip() if name != "smtp_password" else value
            if name == "smtp_password":
                if len(value) > _PASSWORD_MAX or any(c in value for c in "\r\n\0"):
                    raise KeystoreError("SMTP-Passwort ist ungültig.")
            elif name == "adzuna_id":
                if not re.fullmatch(r"[A-Za-z0-9]{4,64}", value):
                    raise KeystoreError("Die Adzuna App-ID hat ein ungültiges Format.")
            elif not _KEY_RE.match(value):
                raise KeystoreError(f"Der Key für {name} hat ein ungültiges Format.")
            data[name] = value
        self._write(data)
        return {k: mask(v) for k, v in data.items()}

    def _write(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)      # falls die Datei schon mit anderen Rechten existierte
        os.replace(tmp, self.path)


def mask(value: str) -> str:
    return "•••" + value[-4:] if len(value) >= 12 else "•••"
