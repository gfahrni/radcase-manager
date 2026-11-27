-- RadCase — schéma SQLite de la démonstration intranet.
-- Les cas sont des lignes (plus de dossiers), les images vivent sur disque.

PRAGMA user_version = 1;

CREATE TABLE IF NOT EXISTS persons (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    username     TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS units (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE,
    emoji    TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS cases (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    case_type      TEXT NOT NULL DEFAULT 'Standard',
    visibility     TEXT NOT NULL DEFAULT 'public'
                   CHECK (visibility IN ('public', 'private')),
    author_id      INTEGER NOT NULL REFERENCES persons(id),
    author_name    TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    request_number TEXT NOT NULL DEFAULT '',
    ocr_text       TEXT NOT NULL DEFAULT '',
    ocr_status     TEXT NOT NULL DEFAULT '',
    search_text    TEXT NOT NULL DEFAULT '',
    image_filename TEXT,
    image_mime     TEXT,
    image_width    INTEGER,
    image_height   INTEGER,
    deleted_at     TEXT
);

CREATE INDEX IF NOT EXISTS idx_cases_created ON cases(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_cases_author  ON cases(author_id);
CREATE INDEX IF NOT EXISTS idx_cases_active  ON cases(deleted_at);

CREATE TABLE IF NOT EXISTS case_units (
    case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
    PRIMARY KEY (case_id, unit_id)
);

CREATE INDEX IF NOT EXISTS idx_case_units_unit ON case_units(unit_id);

CREATE TABLE IF NOT EXISTS reactions (
    case_id    TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    person_id  INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    emoji      TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (case_id, person_id)
);

CREATE INDEX IF NOT EXISTS idx_reactions_case ON reactions(case_id);

CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL,
    person_id INTEGER REFERENCES persons(id) ON DELETE SET NULL,
    action    TEXT NOT NULL,
    case_id   TEXT,
    details   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at DESC);
