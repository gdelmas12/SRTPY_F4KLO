"""auth

Système d'authentification du dashboard SRT.

Phase 2 — socle :
    - ``store``   : persistance SQLite (utilisateurs + journal d'audit) et
                    hachage argon2 des mots de passe.
    - ``models``  : adaptateur ``User`` pour Flask-Login.
    - ``manager`` : initialisation Flask-Login + SECRET_KEY + blueprint.
    - ``routes``  : pages ``/login`` et ``/logout``.

La lecture du dashboard reste anonyme ; l'authentification ne fait
qu'établir l'identité. Le contrôle d'accès aux commandes (rôles + verrou
exclusif) est ajouté en phase 3.
"""

from .manager import init_auth
from .control_lock import ControlLock
from .access import can_command, guarded_send
from .routes import LOCK_KEY

__all__ = ["init_auth", "ControlLock", "can_command", "guarded_send", "LOCK_KEY"]
