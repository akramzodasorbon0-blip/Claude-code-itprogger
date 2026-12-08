# Книжная полка — блог о книгах на FastAPI

## Запуск

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

Откройте http://127.0.0.1:8000

## Страницы

| Адрес | Что там |
|---|---|
| `/` | все книги + поиск |
| `/books/{id}` | просмотр книги |
| `/books/{id}/edit` | редактирование книги |
| `/books/new` | добавление книги |

База данных — файл `books.db` (SQLite), создаётся автоматически при первом запуске
и заполняется несколькими примерами книг.
