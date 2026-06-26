"""manager.py

Initialisation de l'authentification sur le serveur Flask sous-jacent au
dashboard : clé secrète de session, Flask-Login, store SQLite et blueprint
des routes ``/login`` / ``/logout``.

Appeler ``init_auth(server, config_dir, config_dict)`` une fois, juste après
la création de l'objet Dash/Flask.
"""

import os
import secrets
from pathlib import Path

from flask_login import LoginManager

from .store import UserStore
from .models import User
from .routes import auth_bp, STORE_KEY, AUTH_ENABLED_KEY, LOCK_KEY
from .admin_routes import admin_bp
from .limiter import limiter

_SECRET_FILENAME = ".srt_secret_key"
_DB_FILENAME = "srt_auth.db"


def _load_or_create_secret(config_dir):
    """Charge la SECRET_KEY de session, en la générant au premier lancement.

    Stockée dans ``config_dir/.srt_secret_key`` (hors dépôt git), permissions
    0600. Une clé stable évite d'invalider les sessions à chaque redémarrage.
    """
    secret_path = Path(config_dir).expanduser() / _SECRET_FILENAME
    if secret_path.is_file():
        return secret_path.read_text().strip()
    secret = secrets.token_hex(32)
    secret_path.write_text(secret)
    try:
        secret_path.chmod(0o600)
    except OSError:
        pass
    return secret


def init_auth(server, config_dir, config_dict):
    """Branche l'authentification sur le serveur Flask.

    Parameters
    ----------
    server : flask.Flask
        Serveur Flask sous-jacent au Dash.
    config_dir : str
        Répertoire de configuration (y sont rangés la base et la clé secrète).
    config_dict : dict
        Configuration du dashboard. Clé optionnelle ``DASHBOARD_AUTH`` (bool,
        défaut True) pour désactiver le système (poste isolé).

    Returns
    -------
    UserStore
        Le store initialisé (également accessible via ``server.config``).
    """
    enabled = config_dict.get("DASHBOARD_AUTH", True)

    server.config["SECRET_KEY"] = _load_or_create_secret(config_dir)
    # Cookie de session durci. Secure à activer derrière TLS (reverse proxy
    # HTTPS) via DASHBOARD_COOKIE_SECURE: Yes — sinon le cookie ne serait pas
    # émis sur une liaison HTTP simple (LAN).
    server.config.setdefault("SESSION_COOKIE_HTTPONLY", True)
    server.config.setdefault("SESSION_COOKIE_SAMESITE", "Lax")
    server.config["SESSION_COOKIE_SECURE"] = bool(
        config_dict.get("DASHBOARD_COOKIE_SECURE", False)
    )

    store = UserStore(Path(config_dir).expanduser() / _DB_FILENAME)
    server.config[STORE_KEY] = store
    server.config[AUTH_ENABLED_KEY] = enabled

    login_manager = LoginManager()
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Veuillez vous connecter pour accéder à cette page."
    login_manager.init_app(server)

    # Anti-bruteforce sur /login (cf. routes.login). Stockage mémoire,
    # adapté au dashboard mono-process.
    limiter.init_app(server)

    @login_manager.user_loader
    def load_user(user_id):
        try:
            row = store.get_by_id(int(user_id))
        except (TypeError, ValueError):
            return None
        return User.from_row(row)

    server.register_blueprint(auth_bp)
    server.register_blueprint(admin_bp)

    return store
