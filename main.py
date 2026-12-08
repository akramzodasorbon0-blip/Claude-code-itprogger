import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import database as db

BASE_DIR = Path(__file__).parent

SESSION_COOKIE = "session"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def get_current_user(request: Request):
    """Пользователь по cookie сессии; результат кэшируется на время запроса."""
    if not hasattr(request.state, "user"):
        request.state.user = db.get_user_by_session(request.cookies.get(SESSION_COOKIE, ""))
    return request.state.user


def user_context(request: Request):
    return {"current_user": get_current_user(request)}


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Книжный блог", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(
    directory=BASE_DIR / "templates", context_processors=[user_context]
)


def parse_year(value: str):
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


def normalize_email(value: str) -> str:
    return (value or "").strip().lower()


def safe_next(value: str) -> str:
    """Адрес для возврата после входа: только локальный путь, иначе — кабинет."""
    value = (value or "").strip()
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/account"


def redirect_to_login(next_path: str) -> RedirectResponse:
    return RedirectResponse(f"/login?next={quote(next_path)}", status_code=303)


def login_response(user_id: int, next_path: str = "/account") -> RedirectResponse:
    response = RedirectResponse(safe_next(next_path), status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        db.create_session(user_id),
        max_age=db.SESSION_DAYS * 24 * 60 * 60,
        httponly=True,
        samesite="lax",
    )
    return response


def get_book_or_404(book_id: int):
    book = db.get_book(book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Книга не найдена")
    return book


@app.get("/")
def index(request: Request, q: str = ""):
    books = db.list_books(q.strip())
    return templates.TemplateResponse(
        request, "index.html", {"books": books, "q": q}
    )


@app.get("/about")
def about(request: Request):
    return templates.TemplateResponse(request, "about.html", {"stats": db.get_stats()})


def book_form_data(title, author, year, genre, description) -> dict:
    return {
        "title": (title or "").strip(),
        "author": (author or "").strip(),
        "year": (year or "").strip(),
        "genre": (genre or "").strip(),
        "description": (description or "").strip(),
    }


def validate_book_form(form: dict):
    if not form["title"]:
        return "Укажите название книги."
    if not form["author"]:
        return "Укажите автора книги."
    return None


def render_book_form(request: Request, book, form: dict, error: str):
    return templates.TemplateResponse(
        request, "edit.html", {"book": book, "form": form, "error": error}, status_code=400
    )


@app.get("/books/new")
def new_book_form(request: Request):
    if get_current_user(request) is None:
        return redirect_to_login("/books/new")
    return templates.TemplateResponse(request, "edit.html", {"book": None})


@app.post("/books/new")
def create_book(
    request: Request,
    title: str = Form(""),
    author: str = Form(""),
    year: str = Form(""),
    genre: str = Form(""),
    description: str = Form(""),
):
    if get_current_user(request) is None:
        return redirect_to_login("/books/new")
    form = book_form_data(title, author, year, genre, description)
    error = validate_book_form(form)
    if error:
        return render_book_form(request, None, form, error)
    book_id = db.create_book(
        form["title"], form["author"], parse_year(form["year"]), form["genre"], form["description"]
    )
    return RedirectResponse(f"/books/{book_id}", status_code=303)


@app.get("/books/{book_id}")
def view_book(request: Request, book_id: int):
    book = get_book_or_404(book_id)
    return templates.TemplateResponse(request, "book.html", {"book": book})


@app.get("/books/{book_id}/edit")
def edit_book_form(request: Request, book_id: int):
    if get_current_user(request) is None:
        return redirect_to_login(f"/books/{book_id}/edit")
    book = get_book_or_404(book_id)
    return templates.TemplateResponse(request, "edit.html", {"book": book})


@app.post("/books/{book_id}/edit")
def update_book(
    request: Request,
    book_id: int,
    title: str = Form(""),
    author: str = Form(""),
    year: str = Form(""),
    genre: str = Form(""),
    description: str = Form(""),
):
    if get_current_user(request) is None:
        return redirect_to_login(f"/books/{book_id}/edit")
    book = get_book_or_404(book_id)
    form = book_form_data(title, author, year, genre, description)
    error = validate_book_form(form)
    if error:
        return render_book_form(request, book, form, error)
    db.update_book(
        book_id, form["title"], form["author"], parse_year(form["year"]), form["genre"],
        form["description"],
    )
    return RedirectResponse(f"/books/{book_id}", status_code=303)


@app.post("/books/{book_id}/delete")
def delete_book(request: Request, book_id: int):
    if get_current_user(request) is None:
        return redirect_to_login(f"/books/{book_id}")
    get_book_or_404(book_id)
    db.delete_book(book_id)
    return RedirectResponse("/", status_code=303)


# ---------- Регистрация, вход, личный кабинет ----------

@app.get("/register")
def register_form(request: Request, next: str = ""):
    if get_current_user(request):
        return RedirectResponse(safe_next(next), status_code=303)
    return templates.TemplateResponse(
        request,
        "register.html",
        {"error": None, "email": "", "min_length": db.MIN_PASSWORD_LENGTH, "next": next},
    )


@app.post("/register")
def register(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
    next: str = Form(""),
):
    # Уже вошедший пользователь не должен незаметно создать второй аккаунт
    if get_current_user(request):
        return RedirectResponse("/account", status_code=303)
    email = normalize_email(email)
    error = None
    if not EMAIL_RE.match(email):
        error = "Введите корректный адрес электронной почты."
    elif len(password) < db.MIN_PASSWORD_LENGTH:
        error = f"Пароль слишком короткий — нужно не меньше {db.MIN_PASSWORD_LENGTH} символов."
    elif password != password_confirm:
        error = "Пароли не совпадают."
    else:
        user_id = db.create_user(email, password)
        if user_id is None:
            error = "Пользователь с такой почтой уже зарегистрирован."
        else:
            return login_response(user_id, next)

    return templates.TemplateResponse(
        request,
        "register.html",
        {"error": error, "email": email, "min_length": db.MIN_PASSWORD_LENGTH, "next": next},
        status_code=400,
    )


@app.get("/login")
def login_form(request: Request, next: str = ""):
    if get_current_user(request):
        return RedirectResponse(safe_next(next), status_code=303)
    return templates.TemplateResponse(
        request, "login.html", {"error": None, "email": "", "next": next}
    )


@app.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    next: str = Form(""),
):
    email = normalize_email(email)
    user = db.authenticate(email, password)
    if user is None:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Неверная почта или пароль.", "email": email, "next": next},
            status_code=400,
        )
    return login_response(user["id"], next)


@app.post("/logout")
def logout(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.delete_session(token)
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response


def render_account(request: Request, user, error=None, success=None, new_email="", status_code=200):
    return templates.TemplateResponse(
        request,
        "account.html",
        {"user": user, "error": error, "success": success, "new_email": new_email},
        status_code=status_code,
    )


@app.get("/account")
def account(request: Request, updated: int = 0):
    user = get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    success = "Почта успешно изменена." if updated else None
    return render_account(request, user, success=success)


@app.post("/account/email")
def change_email(
    request: Request,
    new_email: str = Form(...),
    password: str = Form(...),
):
    user = get_current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    new_email = normalize_email(new_email)
    error = None
    if not EMAIL_RE.match(new_email):
        error = "Введите корректный адрес электронной почты."
    elif new_email == user["email"].lower():
        error = "Это ваша текущая почта."
    elif db.authenticate(user["email"], password) is None:
        error = "Неверный текущий пароль."
    elif not db.update_user_email(user["id"], new_email):
        error = "Эта почта уже занята другим пользователем."

    if error:
        return render_account(request, user, error=error, new_email=new_email, status_code=400)
    return RedirectResponse("/account?updated=1", status_code=303)
