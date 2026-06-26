#!/usr/bin/env python3
"""srt_user.py

Gestion en ligne de commande des comptes utilisateurs du dashboard SRT.

Sert notamment à créer le premier compte administrateur (l'interface
d'administration web n'arrive qu'en phase 4). La base SQLite est créée
automatiquement dans ``<config_dir>/srt_auth.db`` au premier appel.

Rôles : viewer (lecture seule, comme un anonyme), operator (pilotage),
admin (gestion des utilisateurs + pilotage).

Exemples
--------
  # Créer un administrateur (mot de passe demandé en interactif)
  python scripts/srt_user.py --config_dir /home/gdelmas/Observatoire/config \\
      add gdelmas --role admin

  # Lister les comptes
  python scripts/srt_user.py --config_dir … list

  # Changer un mot de passe / un rôle / (dés)activer / supprimer
  python scripts/srt_user.py --config_dir … passwd gdelmas
  python scripts/srt_user.py --config_dir … role bob operator
  python scripts/srt_user.py --config_dir … disable bob
  python scripts/srt_user.py --config_dir … enable bob
  python scripts/srt_user.py --config_dir … delete bob
"""

import argparse
import getpass
import sys
from datetime import datetime
from pathlib import Path

# Permet l'exécution directe (python scripts/srt_user.py) sans installation.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from srt.dashboard.auth.store import UserStore, AuthError, ROLES  # noqa: E402

_DB_FILENAME = "srt_auth.db"


def _store(config_dir):
    return UserStore(Path(config_dir).expanduser() / _DB_FILENAME)


def _prompt_password(confirm=True):
    pw = getpass.getpass("Mot de passe : ")
    if confirm:
        pw2 = getpass.getpass("Confirmer    : ")
        if pw != pw2:
            print("Les mots de passe ne correspondent pas.", file=sys.stderr)
            sys.exit(1)
    if not pw:
        print("Mot de passe vide refusé.", file=sys.stderr)
        sys.exit(1)
    return pw


def cmd_add(store, args):
    pw = args.password or _prompt_password()
    store.add_user(args.login, pw, role=args.role)
    store.log(args.login, "user_created", f"role={args.role} (cli)")
    print(f"Utilisateur {args.login!r} créé (rôle {args.role}).")


def cmd_list(store, args):
    users = store.list_users()
    if not users:
        print("Aucun utilisateur. Créez un admin avec : add <login> --role admin")
        return
    print(f"{'LOGIN':<20} {'RÔLE':<10} {'ACTIF':<6} CRÉÉ")
    for u in users:
        created = datetime.fromtimestamp(u["created"]).strftime("%Y-%m-%d %H:%M")
        active = "oui" if u["active"] else "non"
        print(f"{u['login']:<20} {u['role']:<10} {active:<6} {created}")


def cmd_passwd(store, args):
    pw = args.password or _prompt_password()
    store.set_password(args.login, pw)
    store.log(args.login, "password_changed", "(cli)")
    print(f"Mot de passe de {args.login!r} mis à jour.")


def cmd_role(store, args):
    store.set_role(args.login, args.role)
    store.log(args.login, "role_changed", f"role={args.role} (cli)")
    print(f"Rôle de {args.login!r} changé en {args.role}.")


def cmd_disable(store, args):
    store.set_active(args.login, False)
    store.log(args.login, "user_disabled", "(cli)")
    print(f"Utilisateur {args.login!r} désactivé.")


def cmd_enable(store, args):
    store.set_active(args.login, True)
    store.log(args.login, "user_enabled", "(cli)")
    print(f"Utilisateur {args.login!r} réactivé.")


def cmd_delete(store, args):
    if not args.yes:
        rep = input(f"Supprimer définitivement {args.login!r} ? [o/N] ").strip().lower()
        if rep not in ("o", "oui", "y", "yes"):
            print("Annulé.")
            return
    store.delete_user(args.login)
    store.log(args.login, "user_deleted", "(cli)")
    print(f"Utilisateur {args.login!r} supprimé.")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Gestion des comptes utilisateurs du dashboard SRT.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--config_dir",
        required=True,
        help="Répertoire de configuration (où réside/est créé srt_auth.db).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="Créer un utilisateur.")
    p_add.add_argument("login")
    p_add.add_argument("--role", choices=ROLES, default="viewer")
    p_add.add_argument("--password", help="Mot de passe (sinon demandé en interactif).")
    p_add.set_defaults(func=cmd_add)

    p_list = sub.add_parser("list", help="Lister les utilisateurs.")
    p_list.set_defaults(func=cmd_list)

    p_pw = sub.add_parser("passwd", help="Changer un mot de passe.")
    p_pw.add_argument("login")
    p_pw.add_argument("--password", help="Mot de passe (sinon demandé en interactif).")
    p_pw.set_defaults(func=cmd_passwd)

    p_role = sub.add_parser("role", help="Changer le rôle d'un utilisateur.")
    p_role.add_argument("login")
    p_role.add_argument("role", choices=ROLES)
    p_role.set_defaults(func=cmd_role)

    p_dis = sub.add_parser("disable", help="Désactiver un compte.")
    p_dis.add_argument("login")
    p_dis.set_defaults(func=cmd_disable)

    p_en = sub.add_parser("enable", help="Réactiver un compte.")
    p_en.add_argument("login")
    p_en.set_defaults(func=cmd_enable)

    p_del = sub.add_parser("delete", help="Supprimer un compte.")
    p_del.add_argument("login")
    p_del.add_argument("--yes", action="store_true", help="Ne pas demander confirmation.")
    p_del.set_defaults(func=cmd_delete)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    store = _store(args.config_dir)
    try:
        args.func(store, args)
    except AuthError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
