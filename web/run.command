#!/bin/bash
# RadCase — lanceur macOS de la démonstration.
# Double-clic depuis le Finder, ou : ./run.command
set -u
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo
  echo "Python 3 est introuvable sur ce Mac."
  echo "Installez-le depuis https://www.python.org/downloads/ puis relancez ce fichier."
  echo
  read -r -p "Appuyez sur Entrée pour fermer..."
  exit 1
fi

if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo
  echo "Python 3.9 ou plus récent est nécessaire."
  echo "Version détectée : $(python3 --version 2>&1)"
  echo
  read -r -p "Appuyez sur Entrée pour fermer..."
  exit 1
fi

echo "Démarrage de RadCase… (Ctrl+C pour arrêter)"
python3 app.py "$@"
status=$?
echo
read -r -p "Serveur arrêté. Appuyez sur Entrée pour fermer..."
exit $status
