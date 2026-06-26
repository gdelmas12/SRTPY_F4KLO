"""csrf.py

Protection CSRF ciblée pour les formulaires Jinja (login, admin).

On n'active PAS ``CSRFProtect`` au niveau application : il protégerait aussi les
POST internes de Dash (``/_dash-update-component``) et casserait l'interface.
On valide donc explicitement le jeton sur les seules routes de formulaires,
via ``generate_csrf`` (gabarit) et ``require_csrf`` (handler POST).

Les cookies de session ``SameSite=Lax`` bloquent déjà l'envoi du cookie sur un
POST cross-site ; le jeton CSRF est une défense en profondeur complémentaire.
"""

from flask import request, abort
from flask_wtf.csrf import generate_csrf, validate_csrf
from wtforms import ValidationError

__all__ = ["generate_csrf", "require_csrf"]


def require_csrf():
    """Valide le jeton CSRF d'une requête POST ; abort(400) si invalide."""
    if request.method != "POST":
        return
    token = request.form.get("csrf_token", "")
    try:
        validate_csrf(token)
    except ValidationError:
        abort(400, description="Jeton CSRF invalide ou expiré.")
