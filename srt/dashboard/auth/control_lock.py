"""control_lock.py

Verrou de contrôle exclusif de l'antenne (« mono-utilisateur »).

Un seul opérateur détient le droit d'envoyer des commandes à la fois. Le
verrou est un objet en mémoire, partagé par les threads de waitress (mono-
process) ; toutes les opérations sont protégées par un verrou ``threading``.

Modèle de bail (lease)
----------------------
- Acquisition explicite par un utilisateur (bouton « Prendre le contrôle »).
- Bail à expiration : sans *heartbeat* pendant ``ttl`` secondes, le verrou est
  considéré libre (l'opérateur a fermé son onglet / quitté). Le dashboard
  rafraîchit le bail périodiquement tant que l'onglet est ouvert.
- Libération manuelle par le détenteur.
- Préemption par un administrateur (prise de force).
"""

import threading
import time

_DEFAULT_TTL = 300.0  # secondes sans heartbeat avant expiration du bail


class ControlLock:
    """Verrou exclusif d'autorisation de pilotage de l'antenne."""

    def __init__(self, ttl=_DEFAULT_TTL):
        self.ttl = float(ttl)
        self._mutex = threading.Lock()
        self._holder_id = None
        self._holder_login = None
        self._acquired_at = None
        self._last_heartbeat = None

    # --- Internes (à appeler sous _mutex) -----------------------------------
    def _expired(self):
        return (
            self._last_heartbeat is None
            or (time.time() - self._last_heartbeat) > self.ttl
        )

    def _clear(self):
        self._holder_id = None
        self._holder_login = None
        self._acquired_at = None
        self._last_heartbeat = None

    def _expire_if_stale(self):
        if self._holder_id is not None and self._expired():
            self._clear()

    # --- API ----------------------------------------------------------------
    def status(self):
        """État courant du verrou (dict sérialisable)."""
        with self._mutex:
            self._expire_if_stale()
            held = self._holder_id is not None
            expires_in = None
            if held:
                expires_in = max(
                    0.0, self.ttl - (time.time() - self._last_heartbeat)
                )
            return {
                "held": held,
                "holder_id": self._holder_id,
                "holder_login": self._holder_login,
                "since": self._acquired_at,
                "expires_in": expires_in,
            }

    def held_by(self, user_id):
        """True si ``user_id`` détient effectivement le verrou (non expiré)."""
        if user_id is None:
            return False
        with self._mutex:
            self._expire_if_stale()
            return self._holder_id == user_id

    def acquire(self, user):
        """Tente d'acquérir le verrou pour ``user``.

        Réussit si le verrou est libre, expiré, ou déjà détenu par cet
        utilisateur. Échoue (False) s'il est détenu par quelqu'un d'autre.
        """
        with self._mutex:
            self._expire_if_stale()
            now = time.time()
            if (
                self._holder_id is not None
                and self._holder_id != user.id
            ):
                return False
            new_holder = self._holder_id != user.id
            self._holder_id = user.id
            self._holder_login = user.login
            if new_holder or self._acquired_at is None:
                self._acquired_at = now
            self._last_heartbeat = now
            return True

    def heartbeat(self, user_id):
        """Rafraîchit le bail si ``user_id`` est le détenteur. Retourne bool."""
        with self._mutex:
            self._expire_if_stale()
            if self._holder_id == user_id and user_id is not None:
                self._last_heartbeat = time.time()
                return True
            return False

    def release(self, user_id):
        """Libère le verrou si ``user_id`` en est le détenteur."""
        with self._mutex:
            if self._holder_id == user_id and user_id is not None:
                self._clear()
                return True
            return False

    def preempt(self, user):
        """Préemption : ``user`` (admin) prend le contrôle de force."""
        with self._mutex:
            now = time.time()
            self._holder_id = user.id
            self._holder_login = user.login
            self._acquired_at = now
            self._last_heartbeat = now
            return True

    def force_release(self):
        """Libère le verrou inconditionnellement (admin)."""
        with self._mutex:
            self._clear()
            return True
