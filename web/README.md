# RadCase — démonstration intranet

Prototype de la version **serveur interne** de RadCase : les cas quittent le
dossier partagé pour une base **SQLite** et des images sur le disque du serveur,
et les utilisateurs passent par un simple navigateur. Rien à installer sur les
postes, aucune mise à jour GitHub, aucun accès Internet.

> **Prototype de démonstration.** Données fictives, aucune donnée patient.
> L'identité est déclarative (pas de mot de passe) ; la version de production
> utilisera l'authentification Windows du domaine RAD.

## Ce que montre la démo

- **Fil d'actualité** : derniers cas, filtres par unité, pagination.
- **Bibliothèque** : tri par titre ou date, recherche rapide, filtre d'unité.
- **Recherche avancée** : texte, auteur, unité, période, type, collection,
  texte OCR optionnel, export CSV.
- **Nouveau cas** : coller une capture (`Ctrl+V` / `⌘V`), glisser une image ou
  choisir un fichier ; titre, description, unités, type, visibilité, numéro de
  demande.
- **Fiche cas** : image en plein écran, description, métadonnées, réactions.
- **Réactions anonymes** : un emoji au plus par personne et par cas ; seuls les
  compteurs sont affichés.
- **Unités** : vocabulaire partagé, ajout libre.
- **Identité** : un champ libre « Votre nom » au premier passage, mémorisé par
  un cookie signé. En production, un en-tête `REMOTE_USER` fourni par le
  reverse proxy remplacera cette saisie.

## Lancer sur un Mac

Python 3.9+ est nécessaire. Les dépendances sont dans `vendor/` (Flask) : rien
à installer si ce dossier est présent.

```bash
# Première fois, ou si vendor/ est absent :
python3 -m pip install --target vendor -r requirements.txt

python3 app.py
```

Le navigateur s'ouvre sur <http://127.0.0.1:8000/>. Options :

- `--no-browser` : ne pas ouvrir le navigateur ;
- `--lan` : écouter sur le réseau local (démo à plusieurs, réseau maîtrisé).

Pour arrêter : `Ctrl+C`. Les données sont dans `data/` (base + images) et sont
créées au premier lancement. Le bouton **Réinitialiser la démo** remet les
10 cas fictifs.

## Construire les archives de démonstration

```bash
python3 build_demo.py
```

Produit :

- `dist/radcase-demo-mac.zip` : lanceur `run.command`, Python du Mac ;
- `dist/radcase-demo-windows.zip` : Python embarqué inclus, lanceur `run.bat`.

Le script installe `vendor/` si besoin, génère les visuels manquants et
télécharge une fois Python embarquable pour Windows (cache dans
`build_cache/`). Les archives ne contiennent que des données fictives.

## Structure

```
web/
├── app.py                  # routes, modèles SQLite, seed de démonstration
├── schema.sql              # schéma SQLite
├── templates/              # Jinja2
├── static/                 # CSS, JS, logo
├── seed_images/            # 10 visuels abstraits de démo
├── tools/make_demo_images.py
├── build_demo.py           # fabrique les deux zips
├── run.command / run.bat   # lanceurs inclus dans les zips
├── requirements.txt        # Flask (versions épinglées)
└── tests/smoke_test.py
```

## Modèle de données

Cinq tables métier : `persons`, `units`, `cases`, `case_units`, `reactions`,
plus une table `audit_log`. Les images sont des fichiers dans `data/images/`, référencés par
`cases.image_filename`. Les cas supprimés sont marqués (`deleted_at`) et
exclus des requêtes.

## Passer en production

Les points à traiter, dans l'ordre :

1. **Identité** : remplacer `current_person()` par la lecture de l'en-tête
   `REMOTE_USER` (ou `X-Remote-User`) fourni par IIS/nginx après
   authentification Kerberos. Ne jamais faire confiance à cet en-tête si
   l'application est joignable directement : lier Flask à `127.0.0.1`.
2. **Serveur** : `waitress` (Windows) ou `gunicorn` (Linux) derrière le reverse
   proxy ; pas le serveur de développement Flask.
3. **Images** : ajouter Pillow au serveur pour ré-encoder en JPEG, retirer
   l'EXIF et générer des vignettes. Le code le fait déjà si Pillow est présent,
   sinon il stocke l'image brute.
4. **Sauvegardes** : `sqlite3 data/radcase.db ".backup ..."` + archive de
   `data/images/`, chaque nuit, copie hors machine, test de restauration.
5. **TLS** : certificat interne, HTTPS obligatoire avant les vrais cas.
6. **Gouvernance** : anonymisation des captures, durée de conservation,
   journalisation des accès selon la politique de l'établissement.

## Limites assumées de la démo

- L'identité déclarative est **usurpable** : ne pas s'appuyer sur les cas
  privés tant que le SSO n'est pas en place.
- Pas d'OCR : le numéro de demande se saisit à la main. Le champ `ocr_text`
  existe et la recherche peut l'inclure.
- Pas de vignettes : les images de démo font ~45 Ko, suffisant pour la démo.
- Le serveur de développement Flask affiche un avertissement : c'est normal
  pour une démo locale.

## Validation

Les deux archives ont été extraites et lancées sur macOS, et les parcours
principaux ont été vérifiés dans un navigateur (fil, détail, formulaire,
réactions, plein écran, mode sombre, mobile). La variante Windows embarque
Python 3.12 et le même code, mais n'a pas pu être exécutée sur une machine
Windows dans cet environnement : un premier lancement chez l'IT reste
nécessaire pour valider le lanceur `run.bat`.

## Tests

```bash
python3 tests/smoke_test.py
```

Le script utilise un dossier de données temporaire et vérifie : connexion,
fil, bibliothèque, recherche, export, création avec image, réaction, édition,
visibilité privée, suppression et réinitialisation.
