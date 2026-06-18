---
name: release-srt
description: Guide pas-à-pas pour créer une release conda de srt-py (bump version, conda-build, conda install, tag git). Invoquer quand on veut publier une nouvelle version.
disable-model-invocation: true
---

Guide l'utilisateur à travers le processus de release de srt-py.

## Étapes

1. **Vérifier l'état du dépôt**
   - `git status` pour s'assurer qu'il n'y a pas de modifications non commitées
   - `git log --oneline -5` pour voir les derniers commits

2. **Bump la version**
   - Modifier la version dans `setup.py` (variable `version=`) ET dans `srt/__init__.py` (variable `__version__`)
   - Mettre à jour `recipe/meta.yaml` (champ `version:`)
   - La convention de version est `vX.Y.Z` (ex. `v1.2.0`)

3. **Committer le bump de version**
   ```
   git add setup.py srt/__init__.py recipe/meta.yaml
   git commit -m "Bump version to vX.Y.Z"
   ```

4. **Créer le tag git**
   ```
   git tag vX.Y.Z
   ```
   (versioneer utilise les tags git pour générer la version automatiquement)

5. **Builder le paquet conda**
   ```
   /home/gdelmas/radioconda/bin/conda build recipe/ -c conda-forge
   ```
   Attendre la fin du build. Le paquet sera dans `${CONDA_PREFIX}/conda-bld/noarch/`.

6. **Installer et tester localement**
   ```
   /home/gdelmas/radioconda/bin/conda install -c file:///home/gdelmas/radioconda/conda-bld/ -c conda-forge srt-py --force-reinstall
   ```
   Puis tester avec `/lancer-srt`.

7. **Pousser le tag**
   ```
   git push origin master
   git push origin vX.Y.Z
   ```

## Notes

- Le projet utilise versioneer mais la version est aussi codée en dur dans `setup.py` et `srt/__init__.py` — les deux doivent être synchronisés
- `rever.xsh` est disponible pour automatiser certaines étapes mais nécessite `xonsh`
- Pour un dev sans release : utiliser `conda develop .` dans l'env radioconda
