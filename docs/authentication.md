## Small Radio Telescope Docs
#### Authentification et contrôle d'accès du dashboard

Le dashboard intègre un système d'authentification pour protéger le **pilotage
de l'antenne** (actionneur physique). Objectifs : **lecture anonyme** libre,
**pilotage réservé** aux comptes autorisés, **exclusivité mono-utilisateur**
(un seul opérateur à la fois) et **interface d'administration** des comptes.

Conçu pour un déploiement sur **LAN de confiance**. Pour un accès distant,
placer le dashboard derrière un reverse proxy TLS (voir plus bas).

### Rôles

| Rôle       | Droits                                                                 |
|------------|-----------------------------------------------------------------------|
| *(anonyme)*| Lecture seule : spectres, position, statut. Aucun pilotage.            |
| `viewer`   | Identique à l'anonyme (compte sans droit de pilotage).                 |
| `operator` | Pilotage de l'antenne **s'il détient le verrou de contrôle**.         |
| `admin`    | Pilotage + interface d'administration (`/admin`).                      |

Une commande n'atteint le daemon que si l'utilisateur est **authentifié**, a un
rôle **operator/admin**, **et détient le verrou de contrôle**. Le contrôle est
appliqué **côté serveur** dans les callbacks (masquer les boutons ne suffit pas).

### Verrou de contrôle exclusif

Un seul opérateur pilote à la fois. Depuis la barre de contrôle de la page
monitor :

- **Prendre le contrôle** — acquiert le verrou s'il est libre. Le bail se
  rafraîchit automatiquement tant que l'onglet est ouvert ; il **expire** après
  `CONTROL_LOCK_TTL` secondes sans activité (onglet fermé / opérateur parti).
- **Libérer** — relâche le verrou.
- Un **admin** peut **préempter** (prendre le contrôle de force) et le forcer
  depuis `/admin`.

### Comptes : CLI de gestion

Premier compte (l'interface web exige déjà un admin) et gestion hors ligne via
`scripts/srt_user.py` :

```bash
# Créer le premier administrateur
python scripts/srt_user.py --config_dir <CONFIG_DIR> add gdelmas --role admin
# Autres commandes
python scripts/srt_user.py --config_dir <CONFIG_DIR> list
python scripts/srt_user.py --config_dir <CONFIG_DIR> role bob operator
python scripts/srt_user.py --config_dir <CONFIG_DIR> passwd bob
python scripts/srt_user.py --config_dir <CONFIG_DIR> disable bob
python scripts/srt_user.py --config_dir <CONFIG_DIR> delete bob
```

### Interface d'administration (`/admin`)

Réservée au rôle `admin` (lien « Administration » dans la sidebar) :

- CRUD utilisateurs (création, rôle, réinitialisation de mot de passe,
  activation/désactivation, suppression) ;
- état et **forçage** du verrou de contrôle ;
- **journal d'audit** (200 dernières actions).

Garde-fous : impossible de supprimer/désactiver son propre compte ni de retirer
le **dernier administrateur actif**.

### Fichiers créés dans le `config_dir`

| Fichier              | Contenu                                              | Perm |
|----------------------|------------------------------------------------------|------|
| `srt_auth.db`        | SQLite : utilisateurs (hash **argon2**) + audit.     | 0600 |
| `.srt_secret_key`    | Clé de signature des sessions, générée au 1er lancement. | 0600 |

Les deux sont **hors dépôt** (à exclure via `.gitignore` du `config_dir`).

### Options de configuration (`config.yaml`)

Toutes optionnelles :

| Clé                     | Défaut | Effet                                                        |
|-------------------------|--------|-------------------------------------------------------------|
| `DASHBOARD_AUTH`        | `Yes`  | `No` désactive entièrement l'auth (poste isolé) : pilotage libre. |
| `CONTROL_LOCK_TTL`      | `300`  | Durée (s) du bail du verrou sans heartbeat.                 |
| `DASHBOARD_COOKIE_SECURE` | `No`  | `Yes` derrière TLS : cookie de session `Secure`.            |

> Si `flask-login`/`argon2-cffi` sont absents, l'auth se **désactive
> gracieusement** (mode anonyme) au lieu de planter.

### Mesures de sécurité

- **Mots de passe** hachés argon2 (réhachage transparent si paramètres changés).
- **Sessions** signées (`SECRET_KEY` persistante hors git), cookies
  `HttpOnly` + `SameSite=Lax` (+ `Secure` optionnel).
- **Anti-bruteforce** : `/login` limité à **5/min ; 30/h** par IP (Flask-Limiter).
- **CSRF** : jeton sur les formulaires login et admin (`SameSite=Lax` bloque déjà
  les POST cross-site ; le jeton est une défense en profondeur). Les POST internes
  de Dash ne sont volontairement pas soumis à CSRFProtect global.
- **Message de login générique** (pas de distinction login inexistant / mauvais
  mot de passe / compte désactivé) + audit des échecs.
- **Audit** horodaté de toute commande (envoyée/refusée) et action admin.

### Durcissement réseau

- Le daemon **bind ses sockets ZMQ de statut (5555) et de commande (5556) sur
  `127.0.0.1`** : impossible de piloter l'antenne en parlant directement au
  daemon depuis le réseau, ce qui contournerait l'auth.
- Les sinks ZMQ de GNU Radio (5558-5563) bindent déjà sur `127.0.0.1`.
- En LAN, `DASHBOARD_HOST` peut rester accessible ; derrière un reverse proxy,
  le mettre à `127.0.0.1`.

### Accès distant : reverse proxy TLS

waitress sert en HTTP simple. Pour un accès hors LAN, terminer le TLS sur un
reverse proxy et exposer le dashboard en loopback.

`config.yaml` :
```yaml
DASHBOARD_HOST: 127.0.0.1
DASHBOARD_PORT: 8080
DASHBOARD_COOKIE_SECURE: Yes
```

Exemple Caddy (`Caddyfile`) :
```
srt.exemple.org {
    reverse_proxy 127.0.0.1:8080
}
```

Exemple nginx :
```nginx
server {
    listen 443 ssl;
    server_name srt.exemple.org;
    ssl_certificate     /etc/letsencrypt/live/srt.exemple.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/srt.exemple.org/privkey.pem;
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### Limites connues

- Le **verrou de contrôle** et le **limiteur** sont en mémoire : valables pour le
  dashboard **mono-process** (waitress par défaut). Un déploiement multi-process
  nécessiterait un stockage partagé (Redis).
- Sans reverse proxy TLS, le trafic (dont le cookie de session) circule en clair
  sur le LAN.
