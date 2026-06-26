"""routes.py

Blueprint Flask des pages d'authentification (rendu Jinja, hors Dash) :
``/login`` et ``/logout``.

Le rendu se fait via ``render_template_string`` (pas de fichiers templates à
déployer) avec le même thème Bootstrap que le dashboard.
"""

from urllib.parse import urlparse

from flask import (
    Blueprint,
    request,
    redirect,
    url_for,
    render_template_string,
    current_app,
    flash,
)
from flask_login import login_user, logout_user, login_required, current_user

from .models import User
from .limiter import limiter
from .csrf import generate_csrf, require_csrf

# Clés de rangement dans server.config (définies ici pour éviter un import
# circulaire avec manager.py, qui importe ce module).
STORE_KEY = "SRT_USER_STORE"
AUTH_ENABLED_KEY = "SRT_AUTH_ENABLED"
LOCK_KEY = "SRT_CONTROL_LOCK"

auth_bp = Blueprint("auth", __name__)


_LOGIN_TEMPLATE = """
<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Connexion — SRT</title>
  <link rel="stylesheet"
        href="https://cdn.jsdelivr.net/npm/bootstrap@4.6.2/dist/css/bootstrap.min.css">
</head>
<body class="bg-light">
  <div class="container" style="max-width: 420px; margin-top: 8vh;">
    <h3 class="mb-4 text-center">Connexion SRT</h3>
    {% with messages = get_flashed_messages() %}
      {% if messages %}
        {% for msg in messages %}
          <div class="alert alert-danger">{{ msg }}</div>
        {% endfor %}
      {% endif %}
    {% endwith %}
    <form method="post" action="{{ url_for('auth.login', next=next_url) }}">
      <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
      <div class="form-group">
        <label for="login">Identifiant</label>
        <input type="text" class="form-control" id="login" name="login"
               autocomplete="username" autofocus required>
      </div>
      <div class="form-group">
        <label for="password">Mot de passe</label>
        <input type="password" class="form-control" id="password" name="password"
               autocomplete="current-password" required>
      </div>
      <button type="submit" class="btn btn-primary btn-block">Se connecter</button>
    </form>
    <p class="text-center mt-3">
      <a href="/">&larr; Retour au tableau de bord (lecture seule)</a>
    </p>
  </div>
</body>
</html>
"""


def _is_safe_next(target):
    """N'autorise une redirection ``next`` que vers une URL locale (anti open-redirect)."""
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute; 30 per hour", methods=["POST"])
def login():
    store = current_app.config.get(STORE_KEY)
    next_url = request.args.get("next", "")

    if current_user.is_authenticated:
        return redirect(next_url if _is_safe_next(next_url) else "/")

    if request.method == "POST":
        require_csrf()
        login_name = (request.form.get("login") or "").strip()
        password = request.form.get("password") or ""
        user_row = store.verify(login_name, password) if store else None
        if user_row is None:
            # Message volontairement générique (pas de distinction
            # login inexistant / mauvais mot de passe / compte désactivé).
            store and store.log(login_name, "login_failed",
                                 request.remote_addr)
            flash("Identifiant ou mot de passe incorrect.")
            return render_template_string(
                _LOGIN_TEMPLATE, next_url=next_url, csrf_token=generate_csrf()
            ), 401
        login_user(User.from_row(user_row))
        store.log(login_name, "login_ok", request.remote_addr)
        return redirect(next_url if _is_safe_next(next_url) else "/")

    return render_template_string(
        _LOGIN_TEMPLATE, next_url=next_url, csrf_token=generate_csrf()
    )


@auth_bp.route("/logout")
@login_required
def logout():
    store = current_app.config.get(STORE_KEY)
    if store is not None:
        store.log(getattr(current_user, "login", None), "logout",
                  request.remote_addr)
    logout_user()
    return redirect("/")
