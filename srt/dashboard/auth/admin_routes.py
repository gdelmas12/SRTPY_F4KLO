"""admin_routes.py

Interface d'administration web (phase 4), réservée au rôle ``admin`` :
gestion des comptes (création, rôle, mot de passe, (dés)activation,
suppression), visualisation/forçage du verrou de contrôle, et consultation
du journal d'audit.

Rendu Jinja via ``render_template_string`` (même approche que routes.py).
Les actions sont des POST ; sur un LAN, les cookies ``SameSite=Lax`` bloquent
déjà les POST cross-site (protection CSRF de base — durcissement Flask-WTF en
phase 5).
"""

from datetime import datetime
from functools import wraps

from flask import (
    Blueprint,
    request,
    redirect,
    url_for,
    render_template_string,
    current_app,
    flash,
    abort,
)
from flask_login import current_user

from .routes import STORE_KEY, LOCK_KEY
from .store import ROLES, AuthError
from .csrf import generate_csrf, require_csrf

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.before_request
def _csrf_protect():
    """Valide le jeton CSRF sur toute requête POST de l'interface admin."""
    require_csrf()


def admin_required(f):
    """Restreint l'accès au rôle admin (redirige vers login si anonyme)."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login", next=request.path))
        if not getattr(current_user, "is_admin", False):
            abort(403)
        return f(*args, **kwargs)
    return wrapper


def _store():
    store = current_app.config.get(STORE_KEY)
    if store is None:
        abort(503)
    return store


def _active_admins(store):
    return [u for u in store.list_users() if u["role"] == "admin" and u["active"]]


def _is_last_admin(store, login):
    admins = _active_admins(store)
    return len(admins) == 1 and admins[0]["login"].lower() == login.lower()


_ADMIN_TEMPLATE = """
<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Administration — SRT</title>
  <link rel="stylesheet"
        href="https://cdn.jsdelivr.net/npm/bootstrap@4.6.2/dist/css/bootstrap.min.css">
</head>
<body class="bg-light">
<div class="container" style="max-width: 960px; margin-top: 24px;">
  <div class="d-flex justify-content-between align-items-center mb-3">
    <h3 class="mb-0">Administration SRT</h3>
    <div>
      <span class="text-muted mr-3">connecté : {{ current_user.login }} (admin)</span>
      <a href="/" class="btn btn-sm btn-outline-secondary">Tableau de bord</a>
      <a href="/logout" class="btn btn-sm btn-outline-secondary">Déconnexion</a>
    </div>
  </div>

  {% with messages = get_flashed_messages(with_categories=true) %}
    {% for cat, msg in messages %}
      <div class="alert alert-{{ 'danger' if cat == 'error' else 'success' }}">{{ msg }}</div>
    {% endfor %}
  {% endwith %}

  <!-- Verrou de contrôle -->
  <div class="card mb-4">
    <div class="card-header">Verrou de contrôle de l'antenne</div>
    <div class="card-body">
      {% if lock is none %}
        <span class="text-muted">Verrou indisponible.</span>
      {% elif lock.held %}
        <p class="mb-2">🎮 Détenu par <strong>{{ lock.holder_login }}</strong>
           depuis {{ lock.since_str }}
           (expire dans ~{{ lock.expires_in_int }}s).</p>
        <form method="post" action="{{ url_for('admin.lock_release') }}"
              onsubmit="return confirm('Forcer la libération du verrou ?');">
          <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
          <button class="btn btn-sm btn-danger">Forcer la libération</button>
        </form>
      {% else %}
        <span class="text-success">🟢 Libre.</span>
      {% endif %}
    </div>
  </div>

  <!-- Utilisateurs -->
  <div class="card mb-4">
    <div class="card-header">Utilisateurs</div>
    <div class="card-body">
      <table class="table table-sm align-middle">
        <thead><tr><th>Login</th><th>Rôle</th><th>Actif</th><th>Créé</th><th>Actions</th></tr></thead>
        <tbody>
        {% for u in users %}
          <tr>
            <td>{{ u.login }}</td>
            <td>
              <form method="post" class="form-inline"
                    action="{{ url_for('admin.set_role', login=u.login) }}">
                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                <select name="role" class="form-control form-control-sm mr-1">
                  {% for r in roles %}
                    <option value="{{ r }}" {{ 'selected' if r == u.role }}>{{ r }}</option>
                  {% endfor %}
                </select>
                <button class="btn btn-sm btn-outline-primary">OK</button>
              </form>
            </td>
            <td>{{ 'oui' if u.active else 'non' }}</td>
            <td><small>{{ u.created_str }}</small></td>
            <td>
              <form method="post" class="form-inline mb-1"
                    action="{{ url_for('admin.set_password', login=u.login) }}">
                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                <input type="password" name="password" placeholder="nouveau mdp"
                       class="form-control form-control-sm mr-1" required>
                <button class="btn btn-sm btn-outline-secondary">Mot de passe</button>
              </form>
              <form method="post" class="d-inline"
                    action="{{ url_for('admin.toggle_active', login=u.login) }}">
                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                <button class="btn btn-sm btn-outline-warning">
                  {{ 'Désactiver' if u.active else 'Activer' }}</button>
              </form>
              <form method="post" class="d-inline"
                    action="{{ url_for('admin.delete', login=u.login) }}"
                    onsubmit="return confirm('Supprimer {{ u.login }} ?');">
                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                <button class="btn btn-sm btn-outline-danger">Suppr.</button>
              </form>
            </td>
          </tr>
        {% endfor %}
        </tbody>
      </table>

      <h6 class="mt-3">Créer un utilisateur</h6>
      <form method="post" action="{{ url_for('admin.create') }}" class="form-inline">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
        <input name="login" placeholder="login" required
               class="form-control form-control-sm mr-1">
        <input type="password" name="password" placeholder="mot de passe" required
               class="form-control form-control-sm mr-1">
        <select name="role" class="form-control form-control-sm mr-1">
          {% for r in roles %}<option value="{{ r }}">{{ r }}</option>{% endfor %}
        </select>
        <button class="btn btn-sm btn-primary">Créer</button>
      </form>
    </div>
  </div>

  <!-- Journal d'audit -->
  <div class="card mb-5">
    <div class="card-header">Journal d'audit (200 dernières entrées)</div>
    <div class="card-body" style="max-height: 360px; overflow-y: auto;">
      <table class="table table-sm">
        <thead><tr><th>Horodatage</th><th>Utilisateur</th><th>Action</th><th>Détail</th></tr></thead>
        <tbody>
        {% for a in audit %}
          <tr>
            <td><small>{{ a.when }}</small></td>
            <td>{{ a.login or '—' }}</td>
            <td>{{ a.action }}</td>
            <td><small>{{ a.detail or '' }}</small></td>
          </tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
  </div>
</div>
</body>
</html>
"""


def _fmt(ts):
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


@admin_bp.route("/")
@admin_required
def index():
    store = _store()
    users = store.list_users()
    for u in users:
        u["created_str"] = _fmt(u["created"])

    lock_obj = current_app.config.get(LOCK_KEY)
    lock = None
    if lock_obj is not None:
        st = lock_obj.status()
        lock = type("L", (), {})()
        lock.held = st["held"]
        lock.holder_login = st["holder_login"]
        lock.since_str = _fmt(st["since"])
        lock.expires_in_int = int(st["expires_in"] or 0)

    audit = store.recent_audit(200)
    for a in audit:
        a["when"] = _fmt(a["ts"])

    return render_template_string(
        _ADMIN_TEMPLATE, users=users, roles=ROLES, lock=lock, audit=audit,
        csrf_token=generate_csrf()
    )


@admin_bp.route("/users/create", methods=["POST"])
@admin_required
def create():
    store = _store()
    login = (request.form.get("login") or "").strip()
    password = request.form.get("password") or ""
    role = request.form.get("role") or "viewer"
    try:
        store.add_user(login, password, role=role)
        store.log(current_user.login, "admin_user_created", f"{login} role={role}")
        flash(f"Utilisateur {login!r} créé.")
    except AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.index"))


@admin_bp.route("/users/<login>/role", methods=["POST"])
@admin_required
def set_role(login):
    store = _store()
    role = request.form.get("role") or "viewer"
    if role != "admin" and _is_last_admin(store, login):
        flash("Impossible : c'est le dernier administrateur actif.", "error")
        return redirect(url_for("admin.index"))
    try:
        store.set_role(login, role)
        store.log(current_user.login, "admin_role_changed", f"{login} -> {role}")
        flash(f"Rôle de {login!r} changé en {role}.")
    except AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.index"))


@admin_bp.route("/users/<login>/password", methods=["POST"])
@admin_required
def set_password(login):
    store = _store()
    password = request.form.get("password") or ""
    try:
        store.set_password(login, password)
        store.log(current_user.login, "admin_password_reset", login)
        flash(f"Mot de passe de {login!r} mis à jour.")
    except AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.index"))


@admin_bp.route("/users/<login>/active", methods=["POST"])
@admin_required
def toggle_active(login):
    store = _store()
    user = store.get_by_login(login)
    if user is None:
        flash(f"Utilisateur inconnu : {login!r}.", "error")
        return redirect(url_for("admin.index"))
    new_active = not user["active"]
    if not new_active and _is_last_admin(store, login):
        flash("Impossible de désactiver le dernier administrateur actif.", "error")
        return redirect(url_for("admin.index"))
    if not new_active and login.lower() == current_user.login.lower():
        flash("Vous ne pouvez pas désactiver votre propre compte.", "error")
        return redirect(url_for("admin.index"))
    try:
        store.set_active(login, new_active)
        store.log(current_user.login,
                  "admin_user_enabled" if new_active else "admin_user_disabled",
                  login)
        flash(f"Utilisateur {login!r} {'activé' if new_active else 'désactivé'}.")
    except AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.index"))


@admin_bp.route("/users/<login>/delete", methods=["POST"])
@admin_required
def delete(login):
    store = _store()
    if login.lower() == current_user.login.lower():
        flash("Vous ne pouvez pas supprimer votre propre compte.", "error")
        return redirect(url_for("admin.index"))
    if _is_last_admin(store, login):
        flash("Impossible de supprimer le dernier administrateur actif.", "error")
        return redirect(url_for("admin.index"))
    try:
        store.delete_user(login)
        store.log(current_user.login, "admin_user_deleted", login)
        flash(f"Utilisateur {login!r} supprimé.")
    except AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.index"))


@admin_bp.route("/lock/release", methods=["POST"])
@admin_required
def lock_release():
    lock_obj = current_app.config.get(LOCK_KEY)
    if lock_obj is not None:
        lock_obj.force_release()
        store = current_app.config.get(STORE_KEY)
        if store is not None:
            store.log(current_user.login, "admin_lock_released", None)
        flash("Verrou de contrôle libéré.")
    return redirect(url_for("admin.index"))
