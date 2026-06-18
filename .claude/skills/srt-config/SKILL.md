---
name: srt-config
description: Workflow pour modifier et valider la configuration de l'observatoire srt-py (/home/gdelmas/Observatoire/). Invoquer pour éditer config.yaml, ajouter des objets célestes, configurer INDI, ou valider le schéma.
disable-model-invocation: true
---

Workflow pour modifier la configuration locale de l'observatoire.

## Fichiers de configuration

```
/home/gdelmas/Observatoire/
├── config.yaml        # Configuration principale (à modifier)
├── schema.yaml        # Schéma de validation yamale (référence)
├── sky_coords.csv     # Objets célestes personnalisés (RA, Dec, nom)
└── indi_config.yaml   # Config INDI optionnelle (si MOTOR_TYPE: INDI)
```

Schéma de référence dans le projet : `config/schema.yaml`
Exemple de config : `config/config.yaml`

## Validation après modification

Toujours valider après avoir modifié `config.yaml` :

```bash
cd /home/gdelmas/srt-py && \
/home/gdelmas/radioconda/bin/python -c "
import yamale
schema = yamale.make_schema('config/schema.yaml')
data = yamale.make_data('/home/gdelmas/Observatoire/config.yaml')
yamale.validate(schema, data)
print('Config valide !')
"
```

## Ajouter un objet céleste dans sky_coords.csv

Format du CSV : `SOURCE,RA_deg,DEC_deg` (coordonnées J2000, degrés décimaux)

Exemple :
```
CasA,350.866,58.815
SunJupMoon,0,0
```

Les lignes `SunJupMoon` et `SunMoon` sont des objets dynamiques gérés par `object_tracker.py` — ne pas les modifier.

## Configuration INDI (si MOTOR_TYPE: INDI)

Nécessite `indiclient` (installé via pip dans l'env radioconda) et un serveur INDI actif.

Dans `config.yaml` :
```yaml
MOTOR_TYPE: INDI
MOTOR_PORT: "localhost:7624"
```

Dans `indi_config.yaml` (voir `config/indi_config.yaml` et `config/indi_schema.yaml` pour la structure).

## Test rapide après modification

```bash
/home/gdelmas/radioconda/bin/python -c "
from srt.config_loader import load_config
cfg = load_config('/home/gdelmas/Observatoire/config.yaml', '/home/gdelmas/srt-py/config/schema.yaml')
print('Config chargée :', list(cfg.keys()))
"
```
