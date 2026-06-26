"""store.py

Persistance SQLite des comptes utilisateurs et du journal d'audit du
dashboard SRT, et hachage des mots de passe (argon2).

La base est un fichier unique (``srt_auth.db``) placé dans le répertoire de
configuration, hors dépôt git. Toutes les fonctions ouvrent une connexion
courte (SQLite gère le verrouillage fichier) ; suffisant pour la charge d'un
dashboard mono-process servi par waitress.

Rôles
-----
``viewer``   : compte sans droit de pilotage (lecture, comme un anonyme).
``operator`` : peut piloter l'antenne (sous réserve du verrou — phase 3).
``admin``    : gestion des utilisateurs + pilotage.
"""

import sqlite3
import time
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

ROLES = ("viewer", "operator", "admin")

_hasher = PasswordHasher()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    login    TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash  TEXT    NOT NULL,
    role     TEXT    NOT NULL DEFAULT 'viewer',
    active   INTEGER NOT NULL DEFAULT 1,
    created  REAL    NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       REAL    NOT NULL,
    login    TEXT,
    action   TEXT    NOT NULL,
    detail   TEXT
);
"""


class AuthError(Exception):
    """Erreur fonctionnelle du store (login existant, rôle invalide…)."""


class UserStore:
    """Accès à la base d'authentification SQLite."""

    def __init__(self, db_path):
        self.db_path = str(db_path)
        self._init_db()

    # --- Connexion ----------------------------------------------------------
    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self):
        path = Path(self.db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
        # Restreindre les permissions du fichier (contient les hashs).
        try:
            path.chmod(0o600)
        except OSError:
            pass

    # --- Utilisateurs -------------------------------------------------------
    def add_user(self, login, password, role="viewer"):
        """Crée un utilisateur. Lève AuthError si le login existe déjà."""
        login = login.strip()
        if not login:
            raise AuthError("Login vide.")
        if role not in ROLES:
            raise AuthError(f"Rôle invalide : {role!r} (attendu {ROLES}).")
        if not password:
            raise AuthError("Mot de passe vide.")
        pw_hash = _hasher.hash(password)
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    "INSERT INTO users (login, pw_hash, role, active, created) "
                    "VALUES (?, ?, ?, 1, ?)",
                    (login, pw_hash, role, time.time()),
                )
                return cur.lastrowid
        except sqlite3.IntegrityError:
            raise AuthError(f"Le login {login!r} existe déjà.")

    def get_by_id(self, user_id):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_by_login(self, login):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE login = ? COLLATE NOCASE", (login,)
            ).fetchone()
        return dict(row) if row else None

    def list_users(self):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, login, role, active, created FROM users ORDER BY login"
            ).fetchall()
        return [dict(r) for r in rows]

    def count_users(self):
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def set_password(self, login, password):
        if not password:
            raise AuthError("Mot de passe vide.")
        pw_hash = _hasher.hash(password)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET pw_hash = ? WHERE login = ? COLLATE NOCASE",
                (pw_hash, login),
            )
            if cur.rowcount == 0:
                raise AuthError(f"Utilisateur inconnu : {login!r}.")

    def set_role(self, login, role):
        if role not in ROLES:
            raise AuthError(f"Rôle invalide : {role!r} (attendu {ROLES}).")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET role = ? WHERE login = ? COLLATE NOCASE",
                (role, login),
            )
            if cur.rowcount == 0:
                raise AuthError(f"Utilisateur inconnu : {login!r}.")

    def set_active(self, login, active):
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET active = ? WHERE login = ? COLLATE NOCASE",
                (1 if active else 0, login),
            )
            if cur.rowcount == 0:
                raise AuthError(f"Utilisateur inconnu : {login!r}.")

    def delete_user(self, login):
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM users WHERE login = ? COLLATE NOCASE", (login,)
            )
            if cur.rowcount == 0:
                raise AuthError(f"Utilisateur inconnu : {login!r}.")

    # --- Authentification ---------------------------------------------------
    def verify(self, login, password):
        """Vérifie les identifiants.

        Retourne le dict utilisateur si OK et le compte est actif, sinon None.
        Réhache le mot de passe de façon transparente si les paramètres argon2
        ont évolué.
        """
        user = self.get_by_login(login)
        if user is None or not user["active"]:
            # Vérifie tout de même un hash factice pour limiter l'oracle de
            # timing révélant l'existence d'un login.
            try:
                _hasher.verify(
                    "$argon2id$v=19$m=65536,t=3,p=4$"
                    "c2FsdHNhbHRzYWx0$c2FsdHNhbHRzYWx0c2FsdHNhbHQ",
                    password,
                )
            except Exception:
                pass
            return None
        try:
            _hasher.verify(user["pw_hash"], password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return None
        if _hasher.check_needs_rehash(user["pw_hash"]):
            try:
                self.set_password(login, password)
            except AuthError:
                pass
        return user

    # --- Audit --------------------------------------------------------------
    def log(self, login, action, detail=None):
        """Enregistre une entrée d'audit horodatée."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO audit (ts, login, action, detail) VALUES (?, ?, ?, ?)",
                (time.time(), login, action, detail),
            )

    def recent_audit(self, limit=200):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT ts, login, action, detail FROM audit "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
