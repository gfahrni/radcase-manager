"""RadCase — démonstration d'une version intranet (Flask + SQLite).

Concept repris de l'application desktop RadCase Manager, mais :
- tout vit sur un serveur : une base SQLite + un dossier d'images ;
- les utilisateurs passent par un navigateur, sans rien installer ;
- l'identité est déclarative dans cette démo (pas de mot de passe). En
  production, elle viendra de l'authentification Windows (SSO) transmise par
  le reverse proxy.

Lancer :  python3 app.py
Arrêter : Ctrl+C
"""
from __future__ import annotations

import csv
import io
import math
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import unicodedata
import uuid
import webbrowser
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
# Le dossier « vendor » contient Flask et ses dépendances : il est inclus dans
# les archives de démonstration pour ne rien installer sur le poste.
sys.path.insert(0, str(BASE_DIR))
if (BASE_DIR / "vendor").is_dir():
    sys.path.insert(0, str(BASE_DIR / "vendor"))

from flask import (  # noqa: E402  (import après l'ajustement de sys.path)
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

try:  # Pillow est optionnel : sans lui, l'image est stockée telle quelle.
    from PIL import Image, ImageOps

    _RESAMPLE = getattr(Image, "Resampling", Image).LANCZOS
except Exception:  # pragma: no cover - dépend de l'environnement
    Image = None
    ImageOps = None
    _RESAMPLE = None

APP_NAME = "RadCase"
APP_VERSION = "0.1.0-demo"

DATA_DIR = Path(os.environ.get("RADCASE_DATA_DIR", str(BASE_DIR / "data")))
IMAGES_DIR = DATA_DIR / "images"
DB_PATH = DATA_DIR / "radcase.db"
SEED_IMAGES_DIR = BASE_DIR / "seed_images"
DEMO_MODE = os.environ.get("RADCASE_DEMO", "1") != "0"

FEED_PAGE_SIZE = 8
LIBRARY_PAGE_SIZE = 20
MAX_IMAGE_BYTES = 20 * 1024 * 1024

CASE_TYPES = {
    "Standard": "📄",
    "Typique": "🎓",
    "Exceptionnel": "🤩",
}
DEFAULT_CASE_TYPE = "Standard"
VISIBILITIES = {
    "public": "Public",
    "private": "Privé (moi seul)",
}

EMOJIS = ("👍", "👀", "⭐", "😨", "😅", "😮", "🔥")
EMOJI_LABELS = {
    "👍": "J'aime",
    "👀": "Vu",
    "⭐": "Intéressant",
    "😨": "Inquiétant",
    "😅": "Stressant",
    "😮": "Surprenant",
    "🔥": "Excellent",
}

MONTHS = (
    "janv.", "févr.", "mars", "avr.", "mai", "juin",
    "juil.", "août", "sept.", "oct.", "nov.", "déc.",
)

#: Règle reprise de l'application desktop (voir storage.extract_request_number).
_REQUEST_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{10,}(?![A-Za-z0-9])")


# --- Initialisation ---------------------------------------------------------


def load_secret_key() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "secret_key"
    if path.is_file():
        key = path.read_text(encoding="utf-8").strip()
        if key:
            return key
    key = secrets.token_hex(32)
    path.write_text(key, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


DATA_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.secret_key = load_secret_key()
app.config["MAX_CONTENT_LENGTH"] = MAX_IMAGE_BYTES + 5 * 1024 * 1024
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["JSON_SORT_KEYS"] = False


# --- Base de données --------------------------------------------------------


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


SCHEMA = (BASE_DIR / "schema.sql").read_text(encoding="utf-8")


# --- Petites fonctions texte / date ----------------------------------------


def normalize(value: str) -> str:
    """Minuscules + accents retirés, pour la recherche plein texte."""
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return " ".join(value.casefold().split())


def like_pattern(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    return f"%{escaped}%"


def slugify(value: str) -> str:
    value = normalize(value).replace(" ", ".")
    value = re.sub(r"[^a-z0-9._-]", "", value)
    return value[:40] or "user"


def frdate(value: str) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{dt.day} {MONTHS[dt.month - 1]} {dt.year}"


def relative_date(value: str) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return str(value)
    seconds = (datetime.now() - dt).total_seconds()
    if seconds < 60:
        return "à l'instant"
    if seconds < 3600:
        return f"il y a {int(seconds // 60)} min"
    if seconds < 86400:
        return f"il y a {int(seconds // 3600)} h"
    days = int(seconds // 86400)
    if days == 1:
        return "hier"
    if days < 7:
        return f"il y a {days} jours"
    return frdate(value)


def initials(value: str) -> str:
    titles = {"dr", "dre", "pr", "prof", "docteur", "docteure"}
    parts = [
        part for part in (value or "").split()
        if part and part.casefold().strip(".") not in titles
    ]
    return "".join(part[0].upper() for part in parts[:2]) or "?"


app.jinja_env.filters["frdate"] = frdate
app.jinja_env.filters["relative"] = relative_date
app.jinja_env.filters["initials"] = initials


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def extract_request_number(text: str) -> str:
    """Même règle que le desktop : premier jeton de 10+ alphanumériques."""
    for match in _REQUEST_NUMBER_RE.finditer(text or ""):
        candidate = match.group(0)
        if candidate[0] == "1":
            candidate = "L" + candidate[1:]
        elif candidate[0].upper() in ("L", "R", "E"):
            candidate = candidate[0].upper() + candidate[1:]
        else:
            continue
        if sum(ch.isdigit() for ch in candidate) >= 8:
            return candidate
    return ""


# --- Identité ---------------------------------------------------------------


def current_person():
    """Personne de la session, ou None. En production : en-tête SSO."""
    if "person" in g:
        return g.person
    pid = session.get("person_id")
    person = None
    if pid:
        try:
            person = get_db().execute(
                "SELECT * FROM persons WHERE id = ?", (int(pid),)
            ).fetchone()
        except (TypeError, ValueError):
            person = None
    g.person = person
    return person


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_person() is None:
            nxt = request.full_path if request.query_string else request.path
            return redirect(url_for("who", next=nxt))
        return view(*args, **kwargs)

    return wrapped


def csrf_token() -> str:
    token = session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = (
            request.form.get("csrf")
            or request.headers.get("X-CSRF-Token")
            or ""
        )
        expected = session.get("csrf") or ""
        if not expected or not sent or not secrets.compare_digest(expected, sent):
            abort(400, description="Jeton de sécurité invalide. Rechargez la page.")


@app.context_processor
def inject_globals():
    return {
        "APP_NAME": APP_NAME,
        "APP_VERSION": APP_VERSION,
        "CASE_TYPES": CASE_TYPES,
        "VISIBILITIES": VISIBILITIES,
        "EMOJIS": EMOJIS,
        "EMOJI_LABELS": EMOJI_LABELS,
        "current_person": current_person(),
        "units_nav": all_units(),
        "demo_mode": DEMO_MODE,
    }


# --- Unités / cas : lecture -------------------------------------------------


def all_units():
    return get_db().execute(
        "SELECT * FROM units ORDER BY position, name COLLATE NOCASE"
    ).fetchall()


def fetch_case(case_id: str):
    return get_db().execute(
        "SELECT * FROM cases WHERE id = ? AND deleted_at IS NULL", (case_id,)
    ).fetchone()


def can_view(case, person) -> bool:
    if case is None:
        return False
    if case["visibility"] != "private":
        return True
    return person is not None and case["author_id"] == person["id"]


def get_visible_or_404(case_id: str):
    case = fetch_case(case_id)
    if case is None or not can_view(case, current_person()):
        abort(404)
    return case


def unit_ids_of(case_id: str) -> set[int]:
    rows = get_db().execute(
        "SELECT unit_id FROM case_units WHERE case_id = ?", (case_id,)
    ).fetchall()
    return {row["unit_id"] for row in rows}


def decorate_cases(rows, me: int):
    """Ajoute unités, compteurs de réactions et réaction personnelle."""
    cases = [dict(row) for row in rows]
    if not cases:
        return []
    db = get_db()
    ids = [case["id"] for case in cases]
    marks = ",".join("?" for _ in ids)

    units = {}
    for row in db.execute(
        f"""SELECT cu.case_id, u.name, u.emoji
            FROM case_units cu JOIN units u ON u.id = cu.unit_id
            WHERE cu.case_id IN ({marks})
            ORDER BY u.position, u.name""",
        ids,
    ):
        units.setdefault(row["case_id"], []).append(
            {"name": row["name"], "emoji": row["emoji"]}
        )

    counts = {}
    for row in db.execute(
        f"""SELECT case_id, emoji, COUNT(*) AS n FROM reactions
            WHERE case_id IN ({marks}) GROUP BY case_id, emoji""",
        ids,
    ):
        counts.setdefault(row["case_id"], {})[row["emoji"]] = row["n"]

    mine = {
        row["case_id"]: row["emoji"]
        for row in db.execute(
            f"SELECT case_id, emoji FROM reactions WHERE person_id = ? AND case_id IN ({marks})",
            [me] + ids,
        )
    }

    for case in cases:
        case["units"] = units.get(case["id"], [])
        case["reaction_counts"] = counts.get(case["id"], {})
        case["my_reaction"] = mine.get(case["id"], "")
        case["is_owner"] = case["author_id"] == me
    return cases


# --- Filtres de recherche ---------------------------------------------------


def parse_date(value: str, end: bool = False):
    if not value:
        return None
    try:
        dt = datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    if end:
        dt = dt.replace(hour=23, minute=59, second=59)
    return dt.isoformat(timespec="seconds")


def build_where(args, me: int):
    """Construit le WHERE commun au fil, à la bibliothèque et à la recherche."""
    where = [
        "c.deleted_at IS NULL",
        "(c.visibility = 'public' OR c.author_id = ?)",
    ]
    params: list = [me]

    unit = (args.get("unite") or "").strip()
    if unit:
        where.append(
            """EXISTS (SELECT 1 FROM case_units cu JOIN units u ON u.id = cu.unit_id
                       WHERE cu.case_id = c.id AND u.name = ?)"""
        )
        params.append(unit)

    text = (args.get("q") or "").strip()
    if text:
        needle = like_pattern(normalize(text))
        if args.get("ocr") == "1":
            where.append(
                "(c.search_text LIKE ? ESCAPE '\\' OR LOWER(c.ocr_text) LIKE ? ESCAPE '\\')"
            )
            params.extend([needle, like_pattern(text.lower())])
        else:
            where.append("c.search_text LIKE ? ESCAPE '\\'")
            params.append(needle)

    author = (args.get("auteur") or "").strip()
    if author:
        where.append("c.author_name LIKE ? ESCAPE '\\'")
        params.append(like_pattern(author))

    types = [t for t in args.getlist("type") if t in CASE_TYPES]
    if types:
        where.append(f"c.case_type IN ({','.join('?' for _ in types)})")
        params.extend(types)

    date_from = parse_date(args.get("du") or "")
    date_to = parse_date(args.get("au") or "", end=True)
    if date_from:
        where.append("c.created_at >= ?")
        params.append(date_from)
    if date_to:
        where.append("c.created_at <= ?")
        params.append(date_to)

    visibility = args.get("visibilite")
    if visibility in VISIBILITIES:
        where.append("c.visibility = ?")
        params.append(visibility)

    return " AND ".join(where), params


def page_url(endpoint: str, page: int) -> str:
    params = request.args.to_dict(flat=True)
    params["page"] = page
    return url_for(endpoint, **params)


def sort_url(field: str) -> str:
    params = request.args.to_dict(flat=True)
    current = params.get("tri", "date")
    order = params.get("ordre", "desc" if current == "date" else "asc")
    params["tri"] = field
    if current == field:
        params["ordre"] = "asc" if order == "desc" else "desc"
    else:
        params["ordre"] = "asc" if field == "titre" else "desc"
    params.pop("page", None)
    return url_for("library", **params)


# --- Routes : fil, bibliothèque, recherche ---------------------------------


@app.get("/")
@login_required
def feed():
    me = current_person()["id"]
    unit = (request.args.get("unite") or "").strip()
    page = max(1, request.args.get("page", type=int) or 1)
    db = get_db()

    where, params = build_where(request.args, me)
    total = db.execute(f"SELECT COUNT(*) FROM cases c WHERE {where}", params).fetchone()[0]
    pages = max(1, math.ceil(total / FEED_PAGE_SIZE))
    page = min(page, pages)
    rows = db.execute(
        f"""SELECT c.* FROM cases c WHERE {where}
            ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?""",
        params + [FEED_PAGE_SIZE, (page - 1) * FEED_PAGE_SIZE],
    ).fetchall()
    cases = decorate_cases(rows, me)

    counts = {
        row["name"]: row["n"]
        for row in db.execute(
            """SELECT u.name, COUNT(c.id) AS n
               FROM units u
               LEFT JOIN case_units cu ON cu.unit_id = u.id
               LEFT JOIN cases c ON c.id = cu.case_id
                    AND c.deleted_at IS NULL
                    AND (c.visibility = 'public' OR c.author_id = ?)
               GROUP BY u.id ORDER BY u.position, u.name""",
            (me,),
        )
    }
    total_all = db.execute(
        "SELECT COUNT(*) FROM cases WHERE deleted_at IS NULL AND (visibility = 'public' OR author_id = ?)",
        (me,),
    ).fetchone()[0]

    return render_template(
        "feed.html",
        cases=cases,
        selected_unit=unit,
        unit_counts=counts,
        total_all=total_all,
        page=page,
        pages=pages,
        total=total,
        prev_url=page_url("feed", page - 1) if page > 1 else None,
        next_url=page_url("feed", page + 1) if page < pages else None,
    )


@app.get("/bibliotheque")
@login_required
def library():
    me = current_person()["id"]
    db = get_db()
    page = max(1, request.args.get("page", type=int) or 1)
    tri = request.args.get("tri", "date")
    if tri not in ("titre", "date"):
        tri = "date"
    order = request.args.get("ordre", "desc" if tri == "date" else "asc")
    if order not in ("asc", "desc"):
        order = "desc" if tri == "date" else "asc"

    where, params = build_where(request.args, me)
    total = db.execute(f"SELECT COUNT(*) FROM cases c WHERE {where}", params).fetchone()[0]
    pages = max(1, math.ceil(total / LIBRARY_PAGE_SIZE))
    page = min(page, pages)

    sort_column = "c.title COLLATE NOCASE" if tri == "titre" else "c.created_at"
    rows = db.execute(
        f"""SELECT c.* FROM cases c WHERE {where}
            ORDER BY {sort_column} {'ASC' if order == 'asc' else 'DESC'}, c.id DESC
            LIMIT ? OFFSET ?""",
        params + [LIBRARY_PAGE_SIZE, (page - 1) * LIBRARY_PAGE_SIZE],
    ).fetchall()

    return render_template(
        "library.html",
        cases=decorate_cases(rows, me),
        total=total,
        page=page,
        pages=pages,
        tri=tri,
        ordre=order,
        sort_links={"titre": sort_url("titre"), "date": sort_url("date")},
        prev_url=page_url("library", page - 1) if page > 1 else None,
        next_url=page_url("library", page + 1) if page < pages else None,
    )


@app.get("/recherche")
@login_required
def search():
    me = current_person()["id"]
    db = get_db()
    searched = bool(request.args)
    results = []
    if searched:
        where, params = build_where(request.args, me)
        rows = db.execute(
            f"""SELECT c.* FROM cases c WHERE {where}
                ORDER BY c.created_at DESC LIMIT 200""",
            params,
        ).fetchall()
        results = decorate_cases(rows, me)

    return render_template(
        "search.html",
        results=results,
        searched=searched,
        types_selected=set(request.args.getlist("type")),
        args=request.args,
        export_query=request.query_string.decode("utf-8"),
    )


@app.get("/export.csv")
@login_required
def export_csv():
    me = current_person()["id"]
    where, params = build_where(request.args, me)
    rows = get_db().execute(
        f"SELECT c.* FROM cases c WHERE {where} ORDER BY c.created_at DESC",
        params,
    ).fetchall()
    cases = decorate_cases(rows, me)

    def safe(value) -> str:
        text = str(value if value is not None else "")
        if text[:1] in ("=", "+", "-", "@"):
            return "'" + text
        return text

    buffer = io.StringIO()
    buffer.write("\ufeff")  # BOM : Excel reconnaît l'UTF-8
    writer = csv.writer(buffer, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            "Date",
            "Titre",
            "Auteur",
            "Unités",
            "Type",
            "Visibilité",
            "N° de demande",
            "Description",
        ]
    )
    for case in cases:
        writer.writerow(
            [
                frdate(case["created_at"]),
                safe(case["title"]),
                safe(case["author_name"]),
                safe(", ".join(u["name"] for u in case["units"])),
                case["case_type"],
                VISIBILITIES.get(case["visibility"], case["visibility"]),
                safe(case["request_number"]),
                safe(case["description"]),
            ]
        )

    data = buffer.getvalue().encode("utf-8")
    return send_file(
        io.BytesIO(data),
        mimetype="text/csv",
        as_attachment=True,
        download_name="radcase_export.csv",
    )


# --- Routes : détail et écriture -------------------------------------------


@app.get("/cas/<case_id>")
@login_required
def case_detail(case_id: str):
    me = current_person()["id"]
    case = get_visible_or_404(case_id)
    return render_template("case_detail.html", case=decorate_cases([case], me)[0])


def validate_form(values, case=None):
    errors = []
    if not values["title"]:
        errors.append("Le titre est obligatoire.")
    elif len(values["title"]) > 200:
        errors.append("Le titre est limité à 200 caractères.")
    if values["case_type"] not in CASE_TYPES:
        errors.append("Type de cas inconnu.")
    if values["visibility"] not in VISIBILITIES:
        errors.append("Visibilité inconnue.")
    if len(values["request_number"]) > 40:
        errors.append("Le numéro de demande est limité à 40 caractères.")
    return errors


def form_from_request(case=None):
    if request.method == "POST":
        return {
            "title": (request.form.get("title") or "").strip(),
            "description": (request.form.get("description") or "").strip(),
            "case_type": request.form.get("case_type") or DEFAULT_CASE_TYPE,
            "visibility": request.form.get("visibility") or "public",
            "request_number": (request.form.get("request_number") or "").strip(),
            "unit_ids": {
                int(value)
                for value in request.form.getlist("units")
                if value.isdigit()
            },
        }
    if case is not None:
        return {
            "title": case["title"],
            "description": case["description"],
            "case_type": case["case_type"],
            "visibility": case["visibility"],
            "request_number": case["request_number"],
            "unit_ids": unit_ids_of(case["id"]),
        }
    return {
        "title": "",
        "description": "",
        "case_type": DEFAULT_CASE_TYPE,
        "visibility": "public",
        "request_number": "",
        "unit_ids": set(),
    }


def render_case_form(case, values, errors=None):
    return render_template(
        "case_form.html",
        case=case,
        form=values,
        errors=errors or [],
        all_units=all_units(),
        current_image_url=(
            url_for("media", case_id=case["id"])
            if case is not None and case["image_filename"]
            else None
        ),
    )


def save_upload(file_storage):
    """Enregistre l'image envoyée ; retourne un dict de colonnes ou None."""
    if file_storage is None:
        return None
    raw = file_storage.read()
    if not raw:
        return None
    if len(raw) > MAX_IMAGE_BYTES:
        abort(413, description="Image trop volumineuse (max 20 Mo).")

    mime = None
    if raw.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        mime = "image/webp"
    if mime is None:
        abort(400, description="Format d'image non reconnu (JPEG, PNG ou WebP).")

    if Image is not None:
        try:
            image = Image.open(io.BytesIO(raw))
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGB")
            image.thumbnail((2200, 2200), _RESAMPLE)
            filename = uuid.uuid4().hex + ".jpg"
            image.save(
                IMAGES_DIR / filename,
                "JPEG",
                quality=88,
                progressive=True,
                optimize=True,
            )
            return {
                "filename": filename,
                "mime": "image/jpeg",
                "width": image.width,
                "height": image.height,
            }
        except Exception:
            abort(400, description="Image illisible ou corrompue.")

    extension = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[mime]
    filename = uuid.uuid4().hex + extension
    (IMAGES_DIR / filename).write_bytes(raw)
    return {"filename": filename, "mime": mime, "width": None, "height": None}


@app.route("/cas/nouveau", methods=["GET", "POST"])
@login_required
def new_case():
    person = current_person()
    if request.method == "POST":
        values = form_from_request()
        errors = validate_form(values)
        upload = None
        if not errors:
            upload = save_upload(request.files.get("image"))
        if errors:
            for error in errors:
                flash(error, "error")
            return render_case_form(None, values, errors)

        case_id = uuid.uuid4().hex[:12]
        timestamp = now_iso()
        search_text = normalize(
            f"{values['title']}\n{values['description']}\n{values['request_number']}"
        )
        db = get_db()
        db.execute(
            """INSERT INTO cases
               (id, title, description, case_type, visibility, author_id,
                author_name, created_at, updated_at, request_number, ocr_text,
                ocr_status, search_text, image_filename, image_mime,
                image_width, image_height, deleted_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?, ?, ?, ?, NULL)""",
            (
                case_id,
                values["title"],
                values["description"],
                values["case_type"],
                values["visibility"],
                person["id"],
                person["display_name"],
                timestamp,
                timestamp,
                values["request_number"],
                search_text,
                upload["filename"] if upload else None,
                upload["mime"] if upload else None,
                upload["width"] if upload else None,
                upload["height"] if upload else None,
            ),
        )
        for unit_id in values["unit_ids"]:
            db.execute(
                "INSERT OR IGNORE INTO case_units (case_id, unit_id) VALUES (?, ?)",
                (case_id, unit_id),
            )
        db.execute(
            "INSERT INTO audit_log (at, person_id, action, case_id, details) VALUES (?, ?, 'create', ?, ?)",
            (timestamp, person["id"], case_id, values["title"]),
        )
        db.commit()

        flash(f"Cas « {values['title']} » enregistré.", "success")
        return redirect(url_for("case_detail", case_id=case_id))

    return render_case_form(None, form_from_request())


@app.route("/cas/<case_id>/modifier", methods=["GET", "POST"])
@login_required
def edit_case(case_id: str):
    me = current_person()["id"]
    case = get_visible_or_404(case_id)
    if case["author_id"] != me:
        abort(403)

    if request.method == "POST":
        values = form_from_request(case)
        errors = validate_form(values, case)
        if errors:
            for error in errors:
                flash(error, "error")
            return render_case_form(case, values, errors)

        upload = save_upload(request.files.get("image"))
        timestamp = now_iso()
        search_text = normalize(
            f"{values['title']}\n{values['description']}\n{values['request_number']}"
        )
        db = get_db()
        if upload:
            db.execute(
                """UPDATE cases SET title = ?, description = ?, case_type = ?,
                   visibility = ?, updated_at = ?, request_number = ?,
                   search_text = ?, image_filename = ?, image_mime = ?,
                   image_width = ?, image_height = ? WHERE id = ?""",
                (
                    values["title"],
                    values["description"],
                    values["case_type"],
                    values["visibility"],
                    timestamp,
                    values["request_number"],
                    search_text,
                    upload["filename"],
                    upload["mime"],
                    upload["width"],
                    upload["height"],
                    case_id,
                ),
            )
        else:
            db.execute(
                """UPDATE cases SET title = ?, description = ?, case_type = ?,
                   visibility = ?, updated_at = ?, request_number = ?,
                   search_text = ? WHERE id = ?""",
                (
                    values["title"],
                    values["description"],
                    values["case_type"],
                    values["visibility"],
                    timestamp,
                    values["request_number"],
                    search_text,
                    case_id,
                ),
            )

        old_image = case["image_filename"]
        db.execute("DELETE FROM case_units WHERE case_id = ?", (case_id,))
        for unit_id in values["unit_ids"]:
            db.execute(
                "INSERT OR IGNORE INTO case_units (case_id, unit_id) VALUES (?, ?)",
                (case_id, unit_id),
            )
        db.execute(
            "INSERT INTO audit_log (at, person_id, action, case_id, details) VALUES (?, ?, 'update', ?, ?)",
            (timestamp, me, case_id, values["title"]),
        )
        db.commit()

        if upload and old_image and old_image != upload["filename"]:
            try:
                (IMAGES_DIR / old_image).unlink(missing_ok=True)
            except OSError:
                pass

        flash("Cas modifié.", "success")
        return redirect(url_for("case_detail", case_id=case_id))

    return render_case_form(case, form_from_request(case))


@app.post("/cas/<case_id>/supprimer")
@login_required
def delete_case(case_id: str):
    me = current_person()["id"]
    case = get_visible_or_404(case_id)
    if case["author_id"] != me:
        abort(403)
    timestamp = now_iso()
    db = get_db()
    db.execute("UPDATE cases SET deleted_at = ? WHERE id = ?", (timestamp, case_id))
    db.execute(
        "INSERT INTO audit_log (at, person_id, action, case_id, details) VALUES (?, ?, 'delete', ?, ?)",
        (timestamp, me, case_id, case["title"]),
    )
    db.commit()
    flash(f"Cas « {case['title']} » supprimé.", "success")
    return redirect(url_for("feed"))


@app.post("/cas/<case_id>/reaction")
@login_required
def react(case_id: str):
    case = get_visible_or_404(case_id)
    emoji = request.form.get("emoji") or ""
    if emoji not in EMOJIS:
        abort(400, description="Réaction inconnue.")
    me = current_person()["id"]
    db = get_db()
    existing = db.execute(
        "SELECT emoji FROM reactions WHERE case_id = ? AND person_id = ?",
        (case_id, me),
    ).fetchone()
    if existing is not None and existing["emoji"] == emoji:
        db.execute(
            "DELETE FROM reactions WHERE case_id = ? AND person_id = ?",
            (case_id, me),
        )
    else:
        db.execute(
            """INSERT INTO reactions (case_id, person_id, emoji, created_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(case_id, person_id) DO UPDATE SET
                 emoji = excluded.emoji, created_at = excluded.created_at""",
            (case_id, me, emoji, now_iso()),
        )
    db.commit()

    if request.headers.get("X-Requested-With") == "fetch":
        fresh = decorate_cases([fetch_case(case_id)], me)[0]
        return render_template("_reactions.html", case=fresh)
    return redirect(request.referrer or url_for("case_detail", case_id=case_id))


@app.get("/media/<case_id>")
@login_required
def media(case_id: str):
    case = fetch_case(case_id)
    if case is None or not can_view(case, current_person()):
        abort(404)
    if not case["image_filename"]:
        abort(404)
    path = IMAGES_DIR / case["image_filename"]
    if not path.is_file():
        abort(404)
    response = send_file(
        path,
        mimetype=case["image_mime"] or "image/jpeg",
        conditional=True,
        max_age=3600,
    )
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


# --- Routes : unités, identité, démo ---------------------------------------


@app.route("/unites", methods=["GET", "POST"])
@login_required
def units():
    db = get_db()
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        emoji = (request.form.get("emoji") or "").strip()[:4]
        if not name:
            flash("Le nom de l'unité est obligatoire.", "error")
        elif len(name) > 60:
            flash("Nom d'unité trop long (60 caractères max).", "error")
        elif db.execute(
            "SELECT 1 FROM units WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone():
            flash("Cette unité existe déjà.", "error")
        else:
            position = db.execute(
                "SELECT COALESCE(MAX(position), 0) + 10 FROM units"
            ).fetchone()[0]
            db.execute(
                "INSERT INTO units (name, emoji, position) VALUES (?, ?, ?)",
                (name, emoji or "🏷️", position),
            )
            db.execute(
                "INSERT INTO audit_log (at, person_id, action, details) VALUES (?, ?, 'unit', ?)",
                (now_iso(), current_person()["id"], name),
            )
            db.commit()
            flash(f"Unité « {name} » ajoutée.", "success")
        return redirect(url_for("units"))

    rows = db.execute(
        """SELECT u.*, COUNT(cu.case_id) AS n
           FROM units u LEFT JOIN case_units cu ON cu.unit_id = u.id
           GROUP BY u.id ORDER BY u.position, u.name COLLATE NOCASE"""
    ).fetchall()
    return render_template("units.html", units=rows)


@app.route("/qui-es-tu", methods=["GET", "POST"])
def who():
    """Démo : l'utilisateur saisit librement son nom.

    En production, cette étape disparaît : le reverse proxy transmet le nom de
    la session Windows du domaine RAD (SSO), et l'application le reprend sans
    champ à remplir.
    """
    if request.method == "POST":
        db = get_db()
        name = " ".join((request.form.get("new_name") or "").split())
        if not name:
            flash("Entrez votre nom.", "error")
            return redirect(url_for("who"))
        if len(name) > 80:
            flash("Nom trop long (80 caractères max).", "error")
            return redirect(url_for("who"))

        # Même nom (à la casse près) = même personne : on la réutilise.
        person = db.execute(
            "SELECT * FROM persons WHERE display_name = ? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if person is None:
            base = slugify(name)
            username = base
            suffix = 2
            while db.execute(
                "SELECT 1 FROM persons WHERE username = ?", (username,)
            ).fetchone():
                username = f"{base}-{suffix}"
                suffix += 1
            db.execute(
                "INSERT INTO persons (username, display_name, created_at) VALUES (?, ?, ?)",
                (username, name, now_iso()),
            )
            db.commit()
            person = db.execute(
                "SELECT * FROM persons WHERE username = ?", (username,)
            ).fetchone()

        session["person_id"] = person["id"]
        session["csrf"] = secrets.token_urlsafe(32)
        flash(f"Bienvenue, {person['display_name']}.", "success")

        target = request.form.get("next") or request.args.get("next") or url_for("feed")
        if not target.startswith("/") or target.startswith("//"):
            target = url_for("feed")
        return redirect(target)

    return render_template("who.html", next=request.args.get("next", ""))


@app.get("/changer")
def switch_user():
    session.pop("person_id", None)
    return redirect(url_for("who"))


@app.post("/demo/reset")
@login_required
def reset_demo():
    if not DEMO_MODE:
        abort(404)
    db = get_db()
    db.commit()
    db.execute("PRAGMA foreign_keys = OFF")
    for table in ("reactions", "case_units", "cases", "units", "persons", "audit_log"):
        db.execute(f"DELETE FROM {table}")
    try:
        db.execute("DELETE FROM sqlite_sequence")
    except sqlite3.OperationalError:
        pass
    db.commit()
    db.execute("PRAGMA foreign_keys = ON")

    for path in IMAGES_DIR.iterdir():
        if path.is_file():
            path.unlink(missing_ok=True)

    seed_demo(db)
    session.clear()
    flash("Démo réinitialisée. Choisissez à nouveau un nom.", "success")
    return redirect(url_for("who"))


@app.get("/healthz")
def healthz():
    return "ok", 200, {"Content-Type": "text/plain; charset=utf-8"}


# --- Démo : données ---------------------------------------------------------


DEMO_PERSONS = [
    ("gfahrni", "Dr Guillaume Fahrni"),
    ("smartin", "Dr Sophie Martin"),
    ("lbernard", "Dr Léa Bernard"),
    ("mrossier", "Dr Marc Rossier"),
]

DEMO_UNITS = [
    ("Neuro", "🧠"),
    ("Thorax", "🫁"),
    ("Ostéo", "🦴"),
    ("Cardio-vasculaire", "🫀"),
    ("Urgences", "🚑"),
    ("Pédiatrie", "👶"),
    ("Echographie", "🌊"),
    ("Divers", "🧩"),
]

DEMO_CASES = [
    {
        "title": "Méningiome frontal gauche",
        "description": (
            "Patiente de 62 ans, céphalées progressives depuis plusieurs semaines. "
            "IRM cérébrale : masse extra-axiale frontale gauche, rehaussement "
            "homogène après injection, signe de la queue durale. Pas d'œdème "
            "périlésionnel significatif. À discuter en RCP de neurochirurgie."
        ),
        "type": "Typique",
        "author": "smartin",
        "days": 2,
        "units": ["Neuro"],
        "request": "L12345678",
        "ocr": "CHU — RADIOLOGIE\nIPP 0000000\nDemande L12345678\nIRM encéphale",
        "reactions": {"👍": ["gfahrni"], "👀": ["lbernard"], "🔥": ["mrossier"]},
    },
    {
        "title": "Embolie pulmonaire bilatérale",
        "description": (
            "Angio-TDM thoracique : défects de remplissage bilatéraux des artères "
            "pulmonaires lobaires, prédominant à droite. Saturation à 89 % à "
            "l'admission. Anticoagulation débutée, surveillance en unité de soins "
            "intensifs. Facteurs de risque : immobilisation récente."
        ),
        "type": "Exceptionnel",
        "author": "gfahrni",
        "days": 3,
        "units": ["Thorax", "Urgences"],
        "request": "R98765432",
        "ocr": "",
        "reactions": {"🔥": ["smartin", "mrossier"], "😨": ["lbernard"]},
    },
    {
        "title": "Fracture du radius distal",
        "description": (
            "Chute de hauteur, réception sur la main gauche. Radiographie du "
            "poignet : fracture distale du radius, bascule postérieure, déplacement "
            "modéré. Réduction sous anesthésie locale et immobilisation par "
            "attelle. Contrôle radiographique à une semaine."
        ),
        "type": "Standard",
        "author": "lbernard",
        "days": 1,
        "units": ["Ostéo"],
        "request": "E24681357",
        "ocr": "",
        "reactions": {"👍": ["smartin"]},
    },
    {
        "title": "Dissection aortique type B",
        "description": (
            "Douleur thoracique brutale chez un patient hypertendu. Angio-TDM : "
            "flap intimal de l'aorte descendante, sans extension à l'aorte "
            "ascendante ni aux troncs supra-aortiques. Prise en charge médicale "
            "avec contrôle tensionnel strict. Surveillance en réanimation."
        ),
        "type": "Exceptionnel",
        "author": "mrossier",
        "days": 5,
        "units": ["Cardio-vasculaire", "Urgences"],
        "request": "L13579246",
        "ocr": "",
        "reactions": {"😮": ["gfahrni", "smartin"], "🔥": ["lbernard"]},
    },
    {
        "title": "Appendicite aiguë de l'enfant",
        "description": (
            "Garçon de 9 ans, douleur de la fosse iliaque droite et fièvre. "
            "Échographie : appendice augmenté de volume, non compressible, avec "
            "stéatite péri-appendiculaire et un petit épanchement. Appendicectomie "
            "laparoscopique le jour même. Évolution simple."
        ),
        "type": "Typique",
        "author": "smartin",
        "days": 6,
        "units": ["Pédiatrie", "Urgences"],
        "request": "R86420975",
        "ocr": "",
        "reactions": {"👀": ["lbernard", "mrossier"]},
    },
    {
        "title": "Hémorragie sous-arachnoïdienne",
        "description": (
            "Céphalée en coup de tonnerre d'apparition brutale. TDM cérébrale sans "
            "injection : hyperdensité des citernes de la base et du sillon "
            "interhémisphérique. Angio-TDM en cours à la recherche d'un anévrisme. "
            "Transfert en neuroradiologie interventionnelle."
        ),
        "type": "Exceptionnel",
        "author": "gfahrni",
        "days": 8,
        "units": ["Neuro", "Urgences"],
        "request": "L97531864",
        "ocr": "CHU — RADIOLOGIE\nDemande L97531864\nTDM cérébrale sans injection",
        "reactions": {"😨": ["smartin", "mrossier"], "🔥": ["lbernard"]},
    },
    {
        "title": "Kyste simple hépatique",
        "description": (
            "Découverte fortuite à l'échographie abdominale : formation anéchogène "
            "du foie droit, paroi fine, sans cloison ni nodule mural, avec "
            "renforcement postérieur. Aspect typique de kyste simple. Aucun suivi "
            "nécessaire en l'absence de symptôme."
        ),
        "type": "Standard",
        "author": "lbernard",
        "days": 10,
        "units": ["Echographie", "Divers"],
        "request": "E11223344",
        "ocr": "",
        "reactions": {"👍": ["gfahrni"]},
    },
    {
        "title": "Pneumothorax compressif",
        "description": (
            "Dyspnée brutale chez un patient BPCO. Radiographie thoracique : "
            "pneumothorax droit complet avec déviation controlatérale du médiastin "
            "et aplatissement du diaphragme. Drainage pleural en urgence, "
            "amélioration immédiate de la saturation."
        ),
        "type": "Typique",
        "author": "mrossier",
        "days": 12,
        "units": ["Thorax", "Urgences"],
        "request": "R55667788",
        "ocr": "",
        "reactions": {"😮": ["smartin"], "👀": ["gfahrni"]},
    },
    {
        "title": "Descellement de prothèse de hanche",
        "description": (
            "Douleur inguinale chronique après prothèse totale de hanche. "
            "Radiographie du bassin : liseré périlimbaire évolutif et migration de "
            "la cupule. Bilan de révision prothétique programmé. Comparaison avec "
            "les clichés antérieurs indispensable."
        ),
        "type": "Standard",
        "author": "smartin",
        "days": 14,
        "units": ["Ostéo"],
        "request": "L33445566",
        "ocr": "",
        "reactions": {"👍": ["mrossier"]},
    },
    {
        "title": "Masse rénale de découverte fortuite",
        "description": (
            "TDM abdominale réalisée pour un autre motif : masse rénale droite de "
            "4 cm, rehaussement hétérogène après injection, sans envahissement "
            "veineux visible. À caractériser par IRM rénale et à discuter en RCP "
            "d'urologie. Antécédent de tabagisme."
        ),
        "type": "Typique",
        "author": "gfahrni",
        "days": 16,
        "units": ["Divers"],
        "request": "E77889900",
        "ocr": "",
        "reactions": {"⭐": ["smartin", "lbernard"], "👀": ["mrossier"]},
    },
]


def seed_demo(db: sqlite3.Connection) -> None:
    """Crée les personnes, unités, cas et réactions de la démonstration."""
    now = datetime.now()
    for username, display_name in DEMO_PERSONS:
        db.execute(
            "INSERT OR IGNORE INTO persons (username, display_name, created_at) VALUES (?, ?, ?)",
            (username, display_name, now.isoformat(timespec="seconds")),
        )
    person_ids = {
        row["username"]: row["id"]
        for row in db.execute("SELECT id, username FROM persons")
    }

    for index, (name, emoji) in enumerate(DEMO_UNITS):
        db.execute(
            "INSERT OR IGNORE INTO units (name, emoji, position) VALUES (?, ?, ?)",
            (name, emoji, (index + 1) * 10),
        )
    unit_ids = {
        row["name"]: row["id"] for row in db.execute("SELECT id, name FROM units")
    }

    for index, data in enumerate(DEMO_CASES, start=1):
        case_id = f"demo-{index:02d}"
        created = (
            now
            - timedelta(days=data.get("days", 1), hours=index, minutes=index * 7)
        ).isoformat(timespec="seconds")
        image_name = f"demo_{index:02d}.jpg"
        source = SEED_IMAGES_DIR / image_name
        if source.is_file():
            shutil.copyfile(source, IMAGES_DIR / image_name)
        else:
            image_name = None

        search_text = normalize(
            f"{data['title']}\n{data['description']}\n{data['request']}"
        )
        db.execute(
            """INSERT OR IGNORE INTO cases
               (id, title, description, case_type, visibility, author_id,
                author_name, created_at, updated_at, request_number, ocr_text,
                ocr_status, search_text, image_filename, image_mime,
                image_width, image_height, deleted_at)
               VALUES (?, ?, ?, ?, 'public', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)""",
            (
                case_id,
                data["title"],
                data["description"],
                data["type"],
                person_ids[data["author"]],
                next(
                    name
                    for username, name in DEMO_PERSONS
                    if username == data["author"]
                ),
                created,
                created,
                data["request"],
                data.get("ocr", ""),
                "ok" if data.get("ocr") else "",
                search_text,
                image_name,
                "image/jpeg" if image_name else None,
                1000 if image_name else None,
                620 if image_name else None,
            ),
        )
        for unit_name in data["units"]:
            db.execute(
                "INSERT OR IGNORE INTO case_units (case_id, unit_id) VALUES (?, ?)",
                (case_id, unit_ids[unit_name]),
            )
        for emoji, usernames in data.get("reactions", {}).items():
            for username in usernames:
                db.execute(
                    """INSERT OR IGNORE INTO reactions
                       (case_id, person_id, emoji, created_at) VALUES (?, ?, ?, ?)""",
                    (case_id, person_ids[username], emoji, created),
                )

    db.execute(
        "INSERT INTO audit_log (at, person_id, action, details) VALUES (?, NULL, 'seed', ?)",
        (now.isoformat(timespec="seconds"), "Données de démonstration"),
    )
    db.commit()


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    db.commit()
    count = db.execute("SELECT COUNT(*) FROM cases").fetchone()[0]
    if count == 0:
        seed_demo(db)
    db.close()


# --- Erreurs ----------------------------------------------------------------


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def http_error(error):
    code = getattr(error, "code", 400)
    messages = {
        400: "Requête invalide.",
        403: "Action non autorisée.",
        404: "Page ou cas introuvable.",
        413: "Image trop volumineuse (20 Mo maximum).",
    }
    message = messages.get(code, getattr(error, "description", "Erreur."))
    return render_template("error.html", code=code, message=message), code


@app.errorhandler(500)
def server_error(_error):
    return (
        render_template(
            "error.html",
            code=500,
            message="Erreur interne. Consultez le terminal pour le détail.",
        ),
        500,
    )


# --- Lancement --------------------------------------------------------------


def find_free_port(start: int) -> int:
    for port in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return start


def local_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except OSError:
        return "127.0.0.1"


def main() -> None:
    init_db()
    lan = "--lan" in sys.argv
    no_browser = "--no-browser" in sys.argv
    port = find_free_port(8000)
    host = "0.0.0.0" if lan else "127.0.0.1"
    url = f"http://127.0.0.1:{port}/"

    print()
    print("  RadCase — démonstration intranet")
    print(f"  {url}")
    if lan:
        print(f"  Réseau local : http://{local_ip()}:{port}/")
    print("  Ctrl+C pour arrêter.")
    print()

    if not no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)


init_db()

if __name__ == "__main__":
    main()
