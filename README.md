<div align="center">

# LawLegends
</div>

## Содержание

1. Архитектура
2. Быстрый старт (TL;DR)
3. Переменные окружения (.env)
4. Запуск Backend (Dev / Docker)
5. Запуск Frontend
6. Парсинг PDF (Tesseract, PyMuPDF)
7. Аутентификация (Access + Refresh JWT)
8. Верификация Email
9. API Документация (Swagger / ReDoc)
10. Обновление зависимостей


---

## 1. Архитектура

```
LawProject/
├── app/                # Backend (FastAPI)
│   ├── main.py         # Точка входа (lifespan + routers)
│   ├── database.py     # SQLAlchemy engine/session/base
│   ├── models.py       # ORM модели User / Chat / Message
│   ├── schemas.py      # Pydantic схемы
│   ├── auth.py         # Хеширование паролей / decode JWT
│   ├── utils/token_generator.py  # Создание access/refresh/email токенов
│   ├── routers/        # Маршруты (auth, chat, parse, email)
│   ├── services/       # Бизнес-логика (auth_service, email_service)
│   └── parsing/        # Извлечение текста из PDF + очистка
├── settings/           # Глобальные настройки (SECRET_KEY, времена жизни токенов)
├── LawSite/            # Frontend (Next.js 14, TS, Tailwind)
├── docker-compose.yml  # Postgres + Adminer
├── requirements.txt    # Python зависимости
└── README.md
```

## 2. Быстрый старт (TL;DR)

```bash
# 1. Запуск Postgres через Docker (порт 5433 -> 5432 контейнера)
docker compose up -d postgres

# 2. Создать/заполнить .env (см. раздел 3)
copy .env.example .env  # Windows PowerShell / вручную

# 3. Создать виртуальное окружение и установить зависимости
python -m venv .venv
. .venv/Scripts/activate  # Windows bash/Git Bash
pip install -U pip
pip install -r requirements.txt

# 4. Запустить backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 5. Запустить frontend
cd LawSite
npm install
npm run dev

# 6. Открыть
# Backend docs: http://127.0.0.1:8000/docs
# Frontend:     http://127.0.0.1:3000
```

## 3. Переменные окружения (.env)

Создайте `.env` в корне `LawProject/` (рядом с `docker-compose.yml`). Пример:

```
DATABASE_URL=postgresql://postgres:127827@localhost:5433/law_project
SECRET_KEY=CHANGE_ME_SUPER_SECRET
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=14
MAIL_USERNAME=your_email@example.com
MAIL_PASSWORD=app_specific_password
MAIL_FROM=your_email@example.com
MAIL_PORT=587
MAIL_SERVER=smtp.gmail.com
MAIL_STARTTLS=True
MAIL_SSL=False
MAIL_FROM_NAME=LawLegends
TESSERACT_CMD=C:\\Program Files\\Tesseract-OCR\\tesseract.exe
```

Минимально для локальной разработки без email верификации можно поставить заглушки (но тогда придётся вручную подтверждать пользователя в БД).

## 4. Запуск Backend

### 4.1 Dev без Docker
Использует локально установленный Python + Docker только для БД.

### 4.2 Docker для БД
`docker-compose.yml` поднимает:
* Postgres (порт наружу 5433)
* Adminer (порт 8080) — веб UI

```bash
docker compose up -d
```

Adminer: http://127.0.0.1:8080 (Server: `postgres`, User: `postgres`, Pass: `127827`, DB: `law_project`).

### 4.3 Миграции
Сейчас миграции не настроены (таблицы создаются автоматически в `lifespan`).

### 4.4 Запуск приложения
```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

## 5. Запуск Frontend

```bash
cd LawSite
npm install
npm run dev
```

Production:
```bash
npm run build
npm start
```

## 6. Парсинг PDF

Используется связка:
* PyMuPDF (`fitz`) — извлекает встроенный текст
* OCR fallback — `pytesseract` + `Pillow` (если на странице только изображение)

Установите Tesseract:
* Windows: https://github.com/UB-Mannheim/tesseract/wiki
* Linux: `sudo apt install tesseract-ocr`

И укажите путь в `.env` через `TESSERACT_CMD`.

Эндпоинт: `POST /parse/pdf` — form-data: `file` (pdf), `lang` (напр. `rus+eng`).

## 7. Аутентификация

JWT токены:
* Access: короткая жизнь (минуты)
* Refresh: длительная (дни)

Refresh эндпоинт возвращает новый access токен, если refresh валиден.

Основные маршруты:
* `POST /auth/register`
* `POST /auth/login` -> access + refresh
* `POST /auth/refresh` -> новый access

Требуется заголовок `Authorization: Bearer <access_token>` для защищённых роутов (`/chat/*`).

## 8. Верификация Email

При регистрации генерируется email token и отправляется письмо (через fastapi-mail). Пользователь не активен (`is_verified=False`) пока не откроет ссылку:

`GET /email/verify?token=...`

Для локального тестирования можно вручную в БД:
```sql
UPDATE users SET is_verified = true WHERE email='user@example.com';
```

## 9. API Документация

* Swagger UI: http://127.0.0.1:8000/docs
* ReDoc: http://127.0.0.1:8000/redoc


## 10. Обновление зависимостей

Используйте осторожно массовое обновление. Критичные пакеты: FastAPI, SQLAlchemy, PyMuPDF, pytesseract. Для крупных обновлений фиксируйте версии.
