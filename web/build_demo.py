"""Construit les deux archives de démonstration (macOS et Windows).

Usage : python3 build_demo.py

Ce script :
- vérifie / installe les dépendances dans ``vendor/`` ;
- génère les visuels de démonstration s'ils manquent ;
- télécharge une fois Python « embarquable » pour Windows (cache local) ;
- produit ``dist/radcase-demo-mac.zip`` et ``dist/radcase-demo-windows.zip``.

Les archives sont autonomes : ni Python à installer, ni accès Internet au
lancement. Elles ne contiennent aucune donnée patient.
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
CACHE = ROOT / "build_cache"
VENDOR = ROOT / "vendor"
SEED = ROOT / "seed_images"
WIN_PY_DIR = CACHE / "python-win"

PYTHON_EMBED_VERSIONS = ("3.12.10", "3.12.9", "3.12.8", "3.11.9")
PYTHON_EMBED_URL = (
    "https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip"
)

INCLUDE_TOP = [
    "app.py",
    "schema.sql",
    "requirements.txt",
    "run.command",
    "run.bat",
]
INCLUDE_TREES = ["templates", "static", "seed_images", "vendor"]


# --- Préparation ------------------------------------------------------------


def run(command: list[str]) -> None:
    print("+", " ".join(command))
    subprocess.run(command, check=True, cwd=ROOT)


def ensure_vendor() -> None:
    if not (VENDOR / "flask").is_dir():
        run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--target",
                str(VENDOR),
                "--upgrade",
                "-r",
                "requirements.txt",
            ]
        )
    # MarkupSafe fournit une extension C propre à la plateforme ; sa version
    # Python pure suffit et rend ``vendor`` identique sur macOS et Windows.
    for pattern in ("markupsafe/_speedups*.so", "markupsafe/_speedups*.pyd"):
        for path in VENDOR.glob(pattern):
            path.unlink()
    for path in VENDOR.rglob("__pycache__"):
        shutil.rmtree(path, ignore_errors=True)
    for path in VENDOR.rglob("*.pyc"):
        path.unlink(missing_ok=True)
    shutil.rmtree(VENDOR / "bin", ignore_errors=True)

    native = [
        path
        for path in VENDOR.rglob("*")
        if path.suffix in (".so", ".pyd", ".dll", ".dylib")
    ]
    if native:
        print("ATTENTION : bibliothèques natives dans vendor :")
        for path in native:
            print("  ", path.relative_to(ROOT))


def ensure_seed_images() -> None:
    missing = [
        SEED / f"demo_{index:02d}.jpg"
        for index in range(1, 11)
        if not (SEED / f"demo_{index:02d}.jpg").is_file()
    ]
    if missing:
        run([sys.executable, "tools/make_demo_images.py"])


def ensure_windows_python() -> Path:
    marker = WIN_PY_DIR / "python.exe"
    if marker.is_file():
        return WIN_PY_DIR

    CACHE.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for version in PYTHON_EMBED_VERSIONS:
        url = PYTHON_EMBED_URL.format(version=version)
        archive = CACHE / f"python-{version}-embed-amd64.zip"
        try:
            if not archive.is_file():
                print(f"Téléchargement de Python {version} embarquable…")
                urllib.request.urlretrieve(url, archive)
            if WIN_PY_DIR.exists():
                shutil.rmtree(WIN_PY_DIR)
            WIN_PY_DIR.mkdir(parents=True)
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(WIN_PY_DIR)
            if marker.is_file():
                print(f"Python Windows prêt : {version}")
                return WIN_PY_DIR
        except Exception as error:  # noqa: BLE001 - on essaie la version suivante
            last_error = error
            print(f"  échec avec {version} : {error}")
    raise RuntimeError(f"Impossible de préparer Python Windows : {last_error}")


# --- Écriture des archives --------------------------------------------------


def add_file(
    bundle: zipfile.ZipFile,
    path: Path,
    arcname: str,
    mode: int | None = None,
) -> None:
    data = path.read_bytes()
    if path.name == "run.bat" or path.name.startswith("LISEZ-MOI"):
        # Bloc-notes et cmd.exe attendent des fins de ligne Windows.
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    info = zipfile.ZipInfo(arcname)
    info.date_time = time.localtime(path.stat().st_mtime)[:6]
    info.compress_type = zipfile.ZIP_DEFLATED
    if mode is None:
        mode = 0o755 if path.suffix == ".command" else 0o644
    info.external_attr = (mode & 0xFFFF) << 16
    bundle.writestr(info, data)


def add_tree(bundle: zipfile.ZipFile, directory: Path, arc_prefix: str) -> None:
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.name == ".DS_Store":
            continue
        if path.suffix == ".pyc":
            continue
        arcname = f"{arc_prefix}/{path.relative_to(directory).as_posix()}"
        mode = 0o755 if path.suffix == ".command" else 0o644
        add_file(bundle, path, arcname, mode)


def readme_mac() -> str:
    return """RadCase — démonstration (macOS)
================================

1. Dézipper cette archive.
2. Double-cliquer sur « run.command ».
   La première fois, macOS peut bloquer le fichier : clic droit > Ouvrir.
3. Le navigateur s'ouvre tout seul sur http://127.0.0.1:8000 (ou 8010).
4. Choisir un nom dans la liste, puis cliquer sur un cas, en ajouter un, etc.

ARRÊTER : Ctrl+C dans la fenêtre Terminal, ou fermer la fenêtre.

CE DONT VOUS AVEZ BESOIN
- Un Mac avec Python 3.9 ou plus récent (déjà présent sur la plupart des Mac ;
  sinon https://www.python.org/downloads/).
- Aucun droit administrateur. Aucune connexion Internet au lancement.

DONNÉES
- Tout est dans le dossier « data/ », créé au premier lancement.
- Pour repartir de zéro : bouton « Réinitialiser la démo » en haut de l'écran.
- Supprimer le dossier de l'application supprime aussi les données de démo.

IMPORTANT
- Prototype de démonstration : données fictives, aucune donnée patient.
- L'identité est déclarative (pas de mot de passe). En production, elle viendra
  de l'authentification Windows du domaine RAD.
"""


def readme_windows() -> str:
    return """RadCase — démonstration (Windows)
=================================

1. Dézipper cette archive (clic droit > Extraire tout).
   Si Windows le propose : clic droit sur le fichier .zip > Propriétés >
   « Débloquer » avant d'extraire.
2. Double-cliquer sur « run.bat ».
3. Le navigateur s'ouvre tout seul sur http://127.0.0.1:8000 (ou 8010).
4. Choisir un nom dans la liste, puis cliquer sur un cas, en ajouter un, etc.

ARRÊTER : Ctrl+C dans la fenêtre noire, ou fermer la fenêtre.

CE DONT VOUS AVEZ BESOIN
- Rien à installer : Python est inclus dans le dossier « python/ ».
- Aucun droit administrateur. Aucune connexion Internet au lancement.
- Si Windows Defender demande une confirmation, autorisez l'exécution locale.

DONNÉES
- Tout est dans le dossier « data/ », créé au premier lancement.
- Pour repartir de zéro : bouton « Réinitialiser la démo » en haut de l'écran.
- Supprimer le dossier de l'application supprime aussi les données de démo.

IMPORTANT
- Prototype de démonstration : données fictives, aucune donnée patient.
- L'identité est déclarative (pas de mot de passe). En production, elle viendra
  de l'authentification Windows du domaine RAD.
"""


def write_readme(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8-sig")


def build_archive(
    name: str,
    readme: str,
    with_python: bool,
) -> Path:
    DIST.mkdir(parents=True, exist_ok=True)
    target = DIST / name
    tmp = DIST / (name + ".part")

    with zipfile.ZipFile(
        tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as bundle:
        for filename in INCLUDE_TOP:
            add_file(bundle, ROOT / filename, filename)
        for tree in INCLUDE_TREES:
            add_tree(bundle, ROOT / tree, tree)

        readme_path = CACHE / ("LISEZ-MOI-mac.txt" if not with_python else "LISEZ-MOI-windows.txt")
        write_readme(readme_path, readme)
        add_file(bundle, readme_path, "LISEZ-MOI.txt")

        if with_python:
            add_tree(bundle, ensure_windows_python(), "python")

    tmp.replace(target)
    size_mb = target.stat().st_size / (1024 * 1024)
    print(f"écrit {target.relative_to(ROOT)} ({size_mb:.1f} Mo)")
    return target


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    ensure_vendor()
    ensure_seed_images()

    mac = build_archive("radcase-demo-mac.zip", readme_mac(), with_python=False)
    windows = build_archive(
        "radcase-demo-windows.zip", readme_windows(), with_python=True
    )

    checksums = DIST / "SHA256SUMS.txt"
    checksums.write_text(
        f"{sha256(mac)}  {mac.name}\n{sha256(windows)}  {windows.name}\n",
        encoding="utf-8",
    )
    print(f"écrit {checksums.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
