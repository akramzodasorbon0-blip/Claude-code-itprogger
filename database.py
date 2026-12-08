import hashlib
import hmac
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent / "books.db"

MIN_PASSWORD_LENGTH = 8
SESSION_DAYS = 30
PBKDF2_ITERATIONS = 200_000


def _py_lower(value):
    return value.lower() if isinstance(value, str) else value


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # Встроенный LOWER/LIKE в SQLite понижает регистр только для ASCII,
    # поэтому для поиска по кириллице используем Python-версию.
    conn.create_function("py_lower", 1, _py_lower, deterministic=True)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


SEED_BOOKS = [
    ("Мастер и Маргарита", "Михаил Булгаков", 1967, "Роман",
     "Сатана со свитой приезжает в Москву 1930-х, и привычный мир столичных литераторов "
     "и чиновников рушится. Параллельно разворачивается история Понтия Пилата и "
     "трагическая любовь Мастера и Маргариты."),
    ("1984", "Джордж Оруэлл", 1949, "Антиутопия",
     "Уинстон Смит живёт в тоталитарном государстве, где Большой Брат следит за каждым. "
     "Он решается на маленький бунт — вести дневник и любить — и узнаёт, чем за это платят."),
    ("Преступление и наказание", "Фёдор Достоевский", 1866, "Роман",
     "Бедный студент Родион Раскольников совершает убийство, чтобы проверить свою теорию "
     "о «право имеющих». Дальше — мучительная борьба с собственной совестью."),
    ("Маленький принц", "Антуан де Сент-Экзюпери", 1943, "Сказка",
     "Лётчик, потерпевший аварию в пустыне, встречает мальчика с далёкой планеты. "
     "Короткая история о дружбе, любви и о том, что самого главного глазами не увидишь."),
    ("Дюна", "Фрэнк Герберт", 1965, "Фантастика",
     "Пустынная планета Арракис — единственный источник пряности, самого ценного "
     "вещества во вселенной. Юный Пол Атрейдес оказывается в центре борьбы за неё."),
    ("Сто лет одиночества", "Габриэль Гарсиа Маркес", 1967, "Магический реализм",
     "История семьи Буэндиа и городка Макондо на протяжении семи поколений: "
     "войны, любовь, чудеса и неизбежное одиночество."),
]


def init_db():
    with get_db() as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS books (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                title       TEXT    NOT NULL,
                author      TEXT    NOT NULL,
                year        INTEGER,
                genre       TEXT,
                description TEXT,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT    NOT NULL,
                created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token      TEXT    PRIMARY KEY,
                user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT    NOT NULL
            )
            """
        )
        count = db.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        if count == 0:
            db.executemany(
                "INSERT INTO books (title, author, year, genre, description) VALUES (?, ?, ?, ?, ?)",
                SEED_BOOKS,
            )


def list_books(query: str = ""):
    with get_db() as db:
        if query:
            like = f"%{query.lower()}%"
            return db.execute(
                "SELECT * FROM books WHERE py_lower(title) LIKE ? OR py_lower(author) LIKE ? "
                "OR py_lower(genre) LIKE ? "
                "ORDER BY id DESC",
                (like, like, like),
            ).fetchall()
        return db.execute("SELECT * FROM books ORDER BY id DESC").fetchall()


def get_stats():
    with get_db() as db:
        return db.execute(
            "SELECT COUNT(*) AS books, COUNT(DISTINCT author) AS authors, "
            "COUNT(DISTINCT NULLIF(genre, '')) AS genres FROM books"
        ).fetchone()


def get_book(book_id: int):
    with get_db() as db:
        return db.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()


def create_book(title, author, year, genre, description) -> int:
    with get_db() as db:
        cur = db.execute(
            "INSERT INTO books (title, author, year, genre, description) VALUES (?, ?, ?, ?, ?)",
            (title, author, year, genre, description),
        )
        return cur.lastrowid


def update_book(book_id, title, author, year, genre, description):
    with get_db() as db:
        db.execute(
            "UPDATE books SET title = ?, author = ?, year = ?, genre = ?, description = ? "
            "WHERE id = ?",
            (title, author, year, genre, description, book_id),
        )


def delete_book(book_id: int):
    with get_db() as db:
        db.execute("DELETE FROM books WHERE id = ?", (book_id,))


# ---------- Пользователи и сессии ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def create_user(email: str, password: str):
    """Возвращает id нового пользователя или None, если почта уже занята."""
    try:
        with get_db() as db:
            cur = db.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                (email, hash_password(password)),
            )
            return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def authenticate(email: str, password: str):
    with get_db() as db:
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if user is None or not verify_password(password, user["password_hash"]):
        return None
    return user


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with get_db() as db:
        db.execute("DELETE FROM sessions WHERE expires_at <= datetime('now')")
        db.execute(
            "INSERT INTO sessions (token, user_id, expires_at) "
            "VALUES (?, ?, datetime('now', ?))",
            (token, user_id, f"+{SESSION_DAYS} days"),
        )
    return token


def get_user_by_session(token: str):
    if not token:
        return None
    with get_db() as db:
        return db.execute(
            "SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id "
            "WHERE sessions.token = ? AND sessions.expires_at > datetime('now')",
            (token,),
        ).fetchone()


def delete_session(token: str):
    with get_db() as db:
        db.execute("DELETE FROM sessions WHERE token = ?", (token,))


def update_user_email(user_id: int, new_email: str) -> bool:
    """Возвращает False, если почта уже занята другим пользователем."""
    try:
        with get_db() as db:
            db.execute("UPDATE users SET email = ? WHERE id = ?", (new_email, user_id))
        return True
    except sqlite3.IntegrityError:
        return False
