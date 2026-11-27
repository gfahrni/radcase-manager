#!/usr/bin/env python3
"""Test de fumée de la démo RadCase (sans navigateur).

Usage : python3 tests/smoke_test.py
"""
from __future__ import annotations

import io
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

DATA_DIR = tempfile.mkdtemp(prefix="radcase-test-")
os.environ["RADCASE_DATA_DIR"] = DATA_DIR
os.environ["RADCASE_DEMO"] = "1"

import app as rad  # noqa: E402  (import après RADCASE_DATA_DIR)


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"  ok  {message}")


def csrf(client, path: str) -> str:
    html = client.get(path).get_data(as_text=True)
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    if not match:
        raise AssertionError(f"Jeton CSRF introuvable sur {path}")
    return match.group(1)


def login(client, name: str = "Dr Guillaume Fahrni"):
    token = csrf(client, "/qui-es-tu")
    return client.post(
        "/qui-es-tu",
        data={"csrf": token, "new_name": name},
        follow_redirects=True,
    )


def main() -> None:
    print("RadCase — test de fumée")
    client = rad.app.test_client()

    response = client.get("/healthz")
    check(response.status_code == 200 and response.data == b"ok", "healthz répond ok")

    response = client.get("/")
    check(response.status_code == 302, "le fil exige de saisir un nom")

    response = login(client)
    check(response.status_code == 200, "connexion par saisie du nom")
    check("Méningiome frontal gauche" in response.get_data(as_text=True), "le fil contient les cas de démo")

    response = client.get("/bibliotheque")
    check(response.status_code == 200 and "Embolie pulmonaire" in response.get_data(as_text=True), "bibliothèque")

    response = client.get("/recherche?q=embolie")
    check(response.status_code == 200 and "Embolie pulmonaire" in response.get_data(as_text=True), "recherche texte")

    response = client.get("/recherche?q=IPP&ocr=1")
    check(response.status_code == 200 and "Méningiome" in response.get_data(as_text=True), "recherche OCR")

    response = client.get("/export.csv")
    check(response.status_code == 200 and response.headers["Content-Type"].startswith("text/csv"), "export CSV")

    response = client.get("/media/demo-01")
    check(response.status_code == 200 and response.headers["Content-Type"] == "image/jpeg", "image servie")

    # Création avec image.
    token = csrf(client, "/cas/nouveau")
    image_bytes = (ROOT / "seed_images" / "demo_03.jpg").read_bytes()
    response = client.post(
        "/cas/nouveau",
        data={
            "csrf": token,
            "title": "Cas de test automatisé",
            "description": "Description du cas de test.",
            "case_type": "Typique",
            "visibility": "public",
            "request_number": "L11112222",
            "units": ["1", "5"],
            "image": (io.BytesIO(image_bytes), "test.jpg"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    html = response.get_data(as_text=True)
    check(response.status_code == 200 and "Cas de test automatisé" in html, "création d'un cas avec image")
    match = re.search(r"/cas/([0-9a-f]{12})", html)
    if not match:
        raise AssertionError("Identifiant du cas créé introuvable")
    case_id = match.group(1)

    response = client.get(f"/media/{case_id}")
    check(response.status_code == 200, "image du cas créé servie")

    # Réaction.
    token = csrf(client, f"/cas/{case_id}")
    response = client.post(
        f"/cas/{case_id}/reaction",
        data={"csrf": token, "emoji": "🔥"},
        headers={"X-Requested-With": "fetch"},
    )
    check(response.status_code == 200 and "🔥" in response.get_data(as_text=True), "réaction ajoutée")

    # Édition sans nouvelle image : l'image doit rester.
    token = csrf(client, f"/cas/{case_id}/modifier")
    response = client.post(
        f"/cas/{case_id}/modifier",
        data={
            "csrf": token,
            "title": "Cas de test modifié",
            "description": "Description modifiée.",
            "case_type": "Standard",
            "visibility": "public",
            "request_number": "L11112222",
            "units": ["3"],
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    check(response.status_code == 200 and "Cas de test modifié" in response.get_data(as_text=True), "édition d'un cas")
    check(client.get(f"/media/{case_id}").status_code == 200, "image conservée après édition")

    # Visibilité privée.
    token = csrf(client, f"/cas/{case_id}/modifier")
    response = client.post(
        f"/cas/{case_id}/modifier",
        data={
            "csrf": token,
            "title": "Cas de test modifié",
            "description": "Description modifiée.",
            "case_type": "Standard",
            "visibility": "private",
            "request_number": "L11112222",
            "units": ["3"],
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    check(response.status_code == 200 and "Privé" in response.get_data(as_text=True), "passage en privé")

    other = rad.app.test_client()
    login(other, name="Dr Sophie Martin")
    check(other.get(f"/cas/{case_id}").status_code == 404, "cas privé invisible pour un autre")
    check("Cas de test modifié" not in other.get("/").get_data(as_text=True), "cas privé absent du fil des autres")

    # Suppression.
    token = csrf(client, f"/cas/{case_id}/modifier")
    response = client.post(
        f"/cas/{case_id}/supprimer",
        data={"csrf": token},
        follow_redirects=True,
    )
    check(response.status_code == 200, "suppression")
    check(client.get(f"/cas/{case_id}").status_code == 404, "cas supprimé introuvable")

    # CSRF.
    check(
        client.post(f"/cas/demo-01/reaction", data={"csrf": "faux", "emoji": "👍"}).status_code == 400,
        "CSRF refusé",
    )

    # Nom libre : création d'une personne inconnue.
    newcomer = rad.app.test_client()
    response = login(newcomer, name="Dr Test Libre")
    check(response.status_code == 200 and "Dr Test Libre" in response.get_data(as_text=True), "nom libre créé")

    # Réinitialisation.
    token = csrf(client, "/")
    response = client.post("/demo/reset", data={"csrf": token}, follow_redirects=True)
    check(response.status_code == 200 and "Qui êtes-vous" in response.get_data(as_text=True), "réinitialisation de la démo")

    print("\nTous les tests sont passés.")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(DATA_DIR, ignore_errors=True)
