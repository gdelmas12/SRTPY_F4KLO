"""limiter.py

Limiteur de débit (anti-bruteforce) partagé, basé sur Flask-Limiter.

Le limiteur est instancié sans application ; il est décoré sur les vues (cf.
``routes.login``) puis attaché au serveur via ``init_app`` dans
``manager.init_auth``. Stockage en mémoire : suffisant pour le dashboard
mono-process servi par waitress.
"""

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri="memory://",
    default_limits=[],  # aucune limite globale ; seules les vues décorées le sont
)
