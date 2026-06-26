"""access.py

Contrôle d'accès aux commandes de l'antenne (autorisation, phase 3).

Le point d'entrée est ``guarded_send`` : il remplace les appels directs à
``command_thread.add_to_queue`` dans les callbacks Dash. Une commande n'est
réellement transmise au daemon que si l'utilisateur courant est authentifié,
a un rôle de pilotage (operator/admin) **et** détient le verrou de contrôle.

L'autorisation est évaluée côté serveur, à l'intérieur du callback (le cookie
de session est présent dans la requête POST de Dash). Masquer ou désactiver
les boutons côté UI ne suffit pas : c'est ``guarded_send`` qui fait foi.

Si l'authentification est désactivée (dépendances absentes ou
``DASHBOARD_AUTH: No``), ``control_lock`` vaut None et toutes les commandes
sont autorisées (compatibilité avec un poste isolé non sécurisé).
"""

try:
    from flask import current_app
    from flask_login import current_user
    _HAS_FLASK_LOGIN = True
except ImportError:  # pragma: no cover - environnement sans auth
    _HAS_FLASK_LOGIN = False

from .routes import STORE_KEY


def _audit(action, detail):
    """Journalise une action de commande (best effort)."""
    if not _HAS_FLASK_LOGIN:
        return
    try:
        store = current_app.config.get(STORE_KEY)
        if store is not None:
            login = getattr(current_user, "login", None)
            store.log(login, action, detail)
    except Exception:  # noqa: BLE001 - l'audit ne doit jamais casser une commande
        pass


def can_command(control_lock):
    """Indique si l'utilisateur courant peut piloter l'antenne maintenant.

    True si : auth désactivée (control_lock None), OU utilisateur authentifié
    avec rôle operator/admin détenant le verrou de contrôle.
    """
    if control_lock is None or not _HAS_FLASK_LOGIN:
        return True
    if not getattr(current_user, "is_authenticated", False):
        return False
    if not getattr(current_user, "is_operator", False):
        return False
    return control_lock.held_by(current_user.id)


def guarded_send(control_lock, command_thread, cmd):
    """Envoie ``cmd`` au daemon seulement si l'utilisateur y est autorisé.

    Retourne True si la commande a été transmise, False si refusée.
    Rafraîchit le bail du verrou en cas de succès (activité = présence).
    """
    if not can_command(control_lock):
        _audit("command_denied", cmd)
        return False
    command_thread.add_to_queue(cmd)
    _audit("command_sent", cmd)
    if control_lock is not None and _HAS_FLASK_LOGIN:
        uid = getattr(current_user, "id", None)
        if uid is not None:
            control_lock.heartbeat(uid)
    return True
