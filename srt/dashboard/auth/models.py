"""models.py

Adaptateur ``User`` pour Flask-Login, construit à partir d'une ligne du
``UserStore``.
"""

from flask_login import UserMixin


class User(UserMixin):
    """Utilisateur authentifié exposé à Flask-Login.

    Flask-Login identifie un utilisateur par ``get_id()`` (ici l'id entier en
    base, sérialisé en str dans le cookie de session). Les rôles servent au
    contrôle d'accès ajouté en phase 3.
    """

    def __init__(self, row):
        self.id = row["id"]
        self.login = row["login"]
        self.role = row["role"]
        self.active = bool(row["active"])

    # Flask-Login attend un identifiant str.
    def get_id(self):
        return str(self.id)

    @property
    def is_active(self):
        # Un compte désactivé ne peut pas rester connecté.
        return self.active

    @property
    def is_operator(self):
        return self.role in ("operator", "admin")

    @property
    def is_admin(self):
        return self.role == "admin"

    @classmethod
    def from_row(cls, row):
        return cls(row) if row else None
