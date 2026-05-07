# Инструкция по развёртыванию LawLegends на новом сервере

> Актуально для: Django 4.2 + Next.js 15 + Postgres 16 + Redis 7 + Celery + unstructured-api + nginx + Let's Encrypt

---

## Требования к серверу

| Ресурс | Минимум | Рекомендуется |
|--------|---------|---------------|
| RAM | 3 GB + 2 GB swap | 6 GB |
| CPU | 2 vCPU | 4 vCPU |
| Диск | 20 GB | 40 GB |
| ОС | Ubuntu 22.04 / Debian 12 | Ubuntu 22.04 LTS |

---

## 1. Подготовка сервера

### 1.1 Подключение и обновление

```bash
ssh root@<IP_НОВОГО_СЕРВЕРА>

apt update && apt upgrade -y
apt install -y git curl wget htop nano ufw
```

### 1.2 Firewall

```bash
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
ufw status
```

### 1.3 Swap (обязательно — нужен для unstructured-api)

```bash
fallocate -l 2G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
echo 'vm.swappiness=10' >> /etc/sysctl.conf
sysctl -p

free -h   # убеждаемся что Swap ~2G
```

### 1.4 Docker

```bash
curl -fsSL https://get.docker.com | sh
systemctl enable docker && systemctl start docker
apt install -y docker-compose-plugin

docker --version
docker compose version
```

---

## 2. Получение кода

```bash
cd /opt
git clone https://github.com/gugkaev/YU-RI.git lawlegends
cd /opt/lawlegends
```

Если репозиторий приватный:
```bash
# Через токен (GitHub → Settings → Developer settings → Personal access tokens)
git clone https://<TOKEN>@github.com/gugkaev/YU-RI.git lawlegends
```

---

## 3. Переменные окружения

### 3.1 Генерация SECRET_KEY

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
# Скопируйте вывод — это и есть SECRET_KEY
```

### 3.2 Файл `django_backend/.env`

Создайте файл:
```bash
nano /opt/lawlegends/django_backend/.env
```

Содержимое (заполните все `<...>`):
```env
# ── Django ─────────────────────────────────────────────────────────────
SECRET_KEY=<ВСТАВЬТЕ_СГЕНЕРИРОВАННЫЙ_КЛЮЧ>
DEBUG=False
DJANGO_SETTINGS_MODULE=config.settings

# ── База данных ─────────────────────────────────────────────────────────
# Имя хоста = "db" (так называется контейнер postgres в docker-compose)
DATABASE_URL=postgres://postgres:<ПРИДУМАЙТЕ_ПАРОЛЬ>@db:5432/law_project

# ── Redis / Celery ──────────────────────────────────────────────────────
REDIS_URL=redis://lawlegends-redis:6379/0
CELERY_BROKER_URL=redis://lawlegends-redis:6379/0
CHANNELS_REDIS_URL=redis://lawlegends-redis:6379/1

# ── Email (Resend) ──────────────────────────────────────────────────────
# Получите API-ключ на https://resend.com → API Keys
RESEND_API_KEY=re_xxxxxxxxxxxxxxxxxxxxxxxxxxxx
MAIL_FROM=noreply@yu-ri.ru

# ── AI-сервис ───────────────────────────────────────────────────────────
AI_API_URL=http://<ХОСТ_AI>:<ПОРТ>
```

> ✅ `POSTGRES_PASSWORD` берётся автоматически из `django_backend/.env` — отдельный корневой `.env` больше не нужен.

---

## 4. Обновление IP и домена в конфигах

```bash
NEW_IP="<IP_НОВОГО_СЕРВЕРА>"
OLD_IP="80.249.148.58"

sed -i "s/$OLD_IP/$NEW_IP/g" /opt/lawlegends/docker-compose.yml
sed -i "s/$OLD_IP/$NEW_IP/g" /opt/lawlegends/nginx/default.conf

# Проверяем
grep -n "$NEW_IP" /opt/lawlegends/docker-compose.yml
grep -n "$NEW_IP" /opt/lawlegends/nginx/default.conf
```

Если домен другой (не yu-ri.ru), дополнительно:
```bash
OLD_DOMAIN="yu-ri.ru"
NEW_DOMAIN="<ВАШ_ДОМЕН>"

sed -i "s/$OLD_DOMAIN/$NEW_DOMAIN/g" /opt/lawlegends/docker-compose.yml
sed -i "s/$OLD_DOMAIN/$NEW_DOMAIN/g" /opt/lawlegends/nginx/default.conf
```

---

## 5. Настройка DNS

В панели регистратора домена создайте A-записи:

```
<ВАШ_ДОМЕН>      A   <IP_НОВОГО_СЕРВЕРА>
www.<ВАШ_ДОМЕН>  A   <IP_НОВОГО_СЕРВЕРА>
```

Проверка (DNS может обновляться до часа):
```bash
nslookup yu-ri.ru 8.8.8.8
# или
dig yu-ri.ru +short
```

К шагу 7 переходите только когда nslookup отдаёт новый IP.

---

## 6. Первый запуск без SSL

```bash
cd /opt/lawlegends

# Собираем и запускаем всё кроме nginx и certbot
docker compose up -d --build postgres redis backend worker worker_documents unstructured-api frontend

# Следим за запуском backend (Ctrl+C чтобы выйти из лога)
docker compose logs -f backend
```

Ждём ~60 секунд, затем:

```bash
# Применяем миграции
docker compose exec backend python manage.py migrate

# Собираем статику
docker compose exec backend python manage.py collectstatic --noinput

# Создаём суперпользователя (логин в /admin)
docker compose exec backend python manage.py createsuperuser

# Проверяем что backend отвечает
curl http://localhost:8000/api/health/
```

---

## 7. Получение SSL-сертификата

```bash
cd /opt/lawlegends

# Запускаем nginx (нужен для ACME challenge по HTTP)
docker compose up -d nginx
sleep 5

# Получаем сертификат (замените email и домен)
docker compose run --rm certbot certonly \
  --webroot \
  --webroot-path=/var/www/certbot \
  --email <ВАШ_EMAIL> \
  --agree-tos \
  --no-eff-email \
  -d yu-ri.ru \
  -d www.yu-ri.ru

# Проверяем что сертификат получен
docker compose exec nginx ls /etc/letsencrypt/live/yu-ri.ru/
# Должны быть: fullchain.pem  privkey.pem
```

Если certbot упал с ошибкой "timeout" или "connection refused":
- DNS ещё не обновился → подождите и повторите
- nginx не запустился → `docker compose logs nginx`

---

## 8. Полный запуск

```bash
cd /opt/lawlegends

# Запускаем всё (включая certbot для автообновления сертификатов)
docker compose up -d

# Смотрим статус
docker compose ps
```

Ожидаемый вывод — все сервисы `running`:
```
NAME                         STATUS
db                           running (healthy)
lawlegends-backend           running (healthy)
lawlegends-nginx             running
lawlegends-frontend          running
lawlegends-redis             running (healthy)
lawlegends-celery-worker     running
lawlegends-celery-docs       running
unstructured-api             running
lawlegends-certbot           running
adminer                      running
```

---

## 9. Проверка работоспособности

```bash
# Проверяем HTTPS
curl -I https://yu-ri.ru

# Проверяем API
curl https://yu-ri.ru/api/health/

# Открываем в браузере
# https://yu-ri.ru          — фронтенд
# https://yu-ri.ru/admin/   — Django-admin (логин из createsuperuser)

# Логи в реальном времени
docker compose logs -f --tail=30
```

---

## 10. Перенос данных (если нужно)

### Если старый сервер ещё доступен

На **старом** сервере:
```bash
cd /opt/lawlegends
docker compose exec postgres pg_dump -U postgres law_project > /tmp/db_backup.sql
scp /tmp/db_backup.sql root@<НОВЫЙ_IP>:/tmp/
scp -r ./media root@<НОВЫЙ_IP>:/opt/lawlegends/
```

На **новом** сервере:
```bash
cd /opt/lawlegends
cat /tmp/db_backup.sql | docker compose exec -T postgres psql -U postgres -d law_project
```

### Если старый сервер удалён

Данные БД и media-файлы безвозвратно утеряны. Начинайте с чистой базы (шаг 6: migrate + createsuperuser).

---

## 11. Обновление кода (следующие деплои)

```bash
cd /opt/lawlegends

git pull origin main

# Пересобираем только изменившиеся сервисы
docker compose up -d --build backend frontend

# Применяем новые миграции (если появились)
docker compose exec backend python manage.py migrate

# Обновляем статику (если изменился admin/etc.)
docker compose exec backend python manage.py collectstatic --noinput
```

---

## 12. Полезные команды

```bash
# Логи сервиса
docker compose logs -f backend
docker compose logs -f frontend
docker compose logs -f worker_documents
docker compose logs -f nginx

# Войти внутрь контейнера
docker compose exec backend bash
docker compose exec postgres psql -U postgres -d law_project

# Перезапустить один сервис
docker compose restart backend

# Мониторинг памяти и CPU
docker stats
free -h

# Место на диске
df -h
docker system df

# Очистка неиспользуемых образов (экономит место)
docker system prune -a -f
```

---

## Частые проблемы

| Симптом | Причина | Решение |
|---------|---------|---------|
| `backend` не запускается | Нет `django_backend/.env` или неверный `DATABASE_URL` | `docker compose logs backend` |
| `postgres` не healthy | Нет `POSTGRES_PASSWORD` в `django_backend/.env` | Добавить строку `POSTGRES_PASSWORD=...` в `django_backend/.env` |
| `502 Bad Gateway` | backend или frontend не поднялся | `docker compose ps` → смотреть статус |
| HTTPS не работает | DNS не обновился или нет сертификата | `nslookup yu-ri.ru`, затем повторить шаг 7 |
| `unstructured-api` падает (OOM) | Нет swap или мало RAM | Повторить шаг 1.3 |
| Celery не обрабатывает задачи | Неверный `REDIS_URL` или Redis не запущен | `docker compose logs worker` |
| Email не отправляется | Неверный `RESEND_API_KEY` | Проверить ключ на resend.com |
| `403 Forbidden` от Django | Хост не в `ALLOWED_HOSTS` | Добавить IP/домен в `.env` и перезапустить backend |
| AI не отвечает `503` | `AI_API_URL` недоступен | Проверить что AI-сервис запущен |
| Фронтенд не строится | Ошибка сборки Next.js | `docker compose logs frontend` |

---

## Структура важных файлов на сервере

```
/opt/lawlegends/
├── docker-compose.yml
├── nginx/
│   └── default.conf
├── django_backend/
│   └── .env                    ← все переменные Django/Celery/Redis/Email
├── media/                      ← загруженные пользователями файлы
│   └── documents/
└── django_backend/static/      ← статика (создаётся после collectstatic)
```

---

## Чеклист после развёртывания

- [ ] Все контейнеры `running` — `docker compose ps`
- [ ] HTTPS работает — `curl -I https://yu-ri.ru`
- [ ] SSL-сертификат без предупреждений в браузере
- [ ] Главная страница открывается
- [ ] Django-admin доступен — `https://yu-ri.ru/admin/`
- [ ] Регистрация работает, приходит OTP на email
- [ ] Загрузка документов работает
- [ ] Парсинг документа завершается — `docker compose logs -f worker_documents`
- [ ] WebSocket подключается — DevTools → Network → WS
- [ ] Память не перегружена — `free -h`, `docker stats`
