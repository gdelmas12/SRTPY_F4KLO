## Small Radio Telescope Docs
#### Moniteur ZMQ (`scripts/zmq_monitor.py`)

Visualiseur de la « pile » ZMQ de srt-py. Lance un **processus indépendant**
qui se branche en écoute sur les différents sockets ZMQ du projet et affiche,
dans une console, chaque message échangé **avec une couleur distincte par type
de flux**. Utile pour diagnostiquer la communication daemon ↔ dashboard ↔ GNU
Radio sans instrumenter le code.

Voir aussi : [`port_usage.md`](port_usage.md) pour la cartographie complète des
ports, et le skill `/debug-zmq` pour le diagnostic des problèmes de
communication.

### Flux observés

| Flux (tag)  | Port | Sens                       | Socket    | Payload                  | Couleur  |
|-------------|------|----------------------------|-----------|--------------------------|----------|
| `STATUS`    | 5555 | Daemon → Dashboard         | PUB/SUB   | JSON (statut complet)    | cyan     |
| `IQ-TAG`    | 5558 | GNU Radio → Daemon         | PUB/SUB   | I/Q taggés (complex64)   | magenta  |
| `IQ-RAW`    | 5559 | GNU Radio → Dashboard      | PUB/SUB   | I/Q bruts (complex64)    | bleu     |
| `SPEC-RAW`  | 5561 | GNU Radio → Dashboard      | PUB/SUB   | spectre brut (float32)   | vert     |
| `SPEC-CAL`  | 5563 | GNU Radio → Dashboard      | PUB/SUB   | spectre calibré (float32)| jaune    |
| `CMD`       | 5556 | Dashboard → Daemon         | PUSH/PULL | commandes (string)       | rouge    |

Non couverts par le moniteur : le port **5557** (XMLRPC, pas du ZMQ) et les
variantes *taggées* du spectre **5560 / 5562** (optionnelles, « User Opt. »).
On pourrait les ajouter au besoin sur le même modèle que les autres flux SUB.

### Écoute passive vs. vol de messages

Les 5 flux **PUB/SUB** (5555, 5558, 5559, 5561, 5563) sont écoutés
*passivement* : ajouter un abonné SUB supplémentaire ne perturbe ni le daemon,
ni le dashboard, ni GNU Radio.

Le port **5556 (commandes) est en PUSH/PULL** : on ne peut pas l'écouter sans
**voler** les messages au daemon (la distribution PUSH/PULL est en round-robin
entre les consommateurs PULL connectés). Il n'est donc capturé qu'avec l'option
explicite `--steal-commands`, **à n'utiliser que lorsque le daemon n'est PAS
lancé** (par ex. pour observer ce qu'émet le dashboard seul). Si le daemon
possède déjà le port, le moniteur l'indique clairement et continue avec les
autres flux au lieu de planter.

### Format d'affichage

```
HH:MM:SS.mmm  [    TAG ]  #compteur  résumé du message
```

Le résumé dépend du type de payload :

- **STATUS** (JSON) — champs clés (`motor_azel`, `motor_cmd_azel`,
  `is_pointing`, `tracking_object`, `center_frequency`, `bandwidth`,
  `queue_size`, `queued_item`, `vlsr`) ; en mode `--verbose`, le JSON complet
  est affiché indenté.
- **SPEC-RAW / SPEC-CAL** (float32) — nombre de bins, min / max / moyenne.
- **IQ-RAW / IQ-TAG** (complex64) — nombre d'échantillons, taille en octets,
  et un niveau (médiane de magnitude, robuste).
- **CMD** (string) — la commande texte telle qu'envoyée.

À l'arrêt (Ctrl-C), un récapitulatif du nombre de messages reçus par flux est
affiché.

### Options

| Option              | Effet                                                                                          |
|---------------------|------------------------------------------------------------------------------------------------|
| `--host HOST`       | Hôte où tournent daemon / dashboard / GNU Radio (défaut : `localhost`).                         |
| `--only LISTE`      | Flux à observer, séparés par des virgules (`status,iq_tagged,iq_raw,spec_raw,spec_cal,commands`). Défaut : tous les PUB/SUB. |
| `--interval SEC`    | Intervalle min entre deux affichages pour les flux à haut débit (spectres / I/Q). `0` = tout afficher (défaut : `0.5`). |
| `--verbose` / `-v`  | Contenu complet (JSON intégral, têtes de vecteurs).                                             |
| `--steal-commands`  | Capture aussi le port 5556 (commandes). À utiliser **uniquement daemon arrêté** (voir ci-dessus). |

### Exemples

```bash
# Tous les flux PUB/SUB, débit limité pour rester lisible
python scripts/zmq_monitor.py

# Statut + spectre calibré uniquement, en mode verbeux (JSON complet)
python scripts/zmq_monitor.py --only status,spec_cal --verbose

# Afficher absolument tous les messages (sans throttle)
python scripts/zmq_monitor.py --interval 0

# Capturer aussi les commandes (daemon arrêté !)
python scripts/zmq_monitor.py --steal-commands
```

### Notes d'implémentation

- **Aucune dépendance nouvelle** : `zmq` et `numpy` sont déjà requis ;
  `colorama` est utilisé s'il est présent (sinon les codes ANSI suffisent sous
  Linux). Un thread par flux, affichage sérialisé par un verrou.
- **Robustesse** : une trame malformée est ignorée sans tuer le thread
  d'écoute. Le flux taggé 5558 intercale des octets de métadonnées GNU Radio
  (la trame fait quelques octets de plus qu'un multiple de 8) ; le décodage
  tronque au multiple de la taille d'élément et utilise une **médiane** de
  magnitude plutôt qu'une moyenne (insensible à ces quelques octets parasites,
  qui sinon produisent une puissance aberrante / `inf`).
- **Validé contre un daemon réel** : décodage confirmé du statut, des I/Q
  (5558 / 5559) et du spectre calibré (5563) sur une instance en cours
  d'exécution.
