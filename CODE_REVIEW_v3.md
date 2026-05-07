# Code Review v3 — LawProject (YU-RI)

> Дата ревью: апрель 2026  
> Основной фокус: парсер документов + продолжение предыдущего ревью

---

## Что исправлено с v2 ✅

Хорошая работа — большинство критических замечаний из предыдущего ревью закрыты:

- ✅ Двойной `TokenSerializer`/`TokenPairSerializer` — убран
- ✅ `auth_utils.py` (bcrypt + PyJWT) — удалён
- ✅ `UserRegistrationView` — удалён (дублировал `register`)
- ✅ `CELERY_ENABLE_UTC = True` — исправлен
- ✅ `storages` добавлен в `INSTALLED_APPS` нормально, без `append()`
- ✅ `SUPPORTED_EXTENSIONS` — вынесен в `constants.py` как `frozenset`
- ✅ `FileSizeDisplayMixin` — создан в `apps/common/mixins.py`
- ✅ N+1 в `ChatSerializer.messages_count` — исправлен через `annotate(Count('messages'))`
- ✅ `UserViewSet.get_queryset` — теперь через `super().get_queryset()`
- ✅ Adminer — `127.0.0.1:8080:8080`
- ✅ Nginx `rewrite ... permanent` → `last`
- ✅ Версии образов зафиксированы: `nginx:1.27-alpine`, `postgres:16-alpine`
- ✅ uvicorn запускается с `--workers 2`
- ✅ `worker_documents` теперь зависит от `unstructured-api`
- ✅ WebSocket разделён на два `useEffect` (подключение отдельно, подписки отдельно)
- ✅ `createChat` возвращает полный `Chat` с `id`
- ✅ Race condition в `sendMessage` — исправлен (берём `newChat.id` напрямую)
- ✅ Откат оптимистичного сообщения — теперь по `m.id`, а не по `content`
- ✅ `deleteChat` — переведён на `apiRequest`
- ✅ `parsePdf` URL — исправлен на `/api/files/parse/`
- ✅ `projects/views.py` — теперь содержит комментарий вместо пустого файла

---

## Оглавление

1. [Парсер — главный фокус](#1-парсер--главный-фокус)
2. [Бэкенд — оставшиеся проблемы](#2-бэкенд--оставшиеся-проблемы)
3. [Фронтенд — оставшиеся проблемы](#3-фронтенд--оставшиеся-проблемы)
4. [DevOps — оставшиеся проблемы](#4-devops--оставшиеся-проблемы)
5. [Приоритизированный план](#5-приоритизированный-план)

---

## 1. Парсер — главный фокус

**Файл:** `apps/documents/services.py`

Архитектура парсера в целом разумная: проверка MIME-типа, стратегия на основе типа файла, fallback к `hi_res` для пустых PDF. Но в деталях есть несколько серьёзных ошибок, из-за которых он «криво работает».

---

### 🔴 Неправильный формат параметра `languages` — главная причина плохого OCR

**Файл:** `apps/documents/services.py`

```python
data = {
    'strategy': strategy,
    'languages': lang,  # ← lang = 'rus+eng' — это формат Tesseract, не Unstructured API!
    ...
}
```

Параметр `languages` в Unstructured API ожидает **список ISO 639-3 кодов через запятую** или несколько отдельных полей. Формат `rus+eng` — это синтаксис Tesseract (он используется внутри CLI), но не то, что принимает HTTP API Unstructured.

Когда API получает `languages=rus+eng`, он может либо не распознать язык вообще, либо попытаться искать языковой файл с именем `rus+eng` — которого не существует. В результате OCR работает без языковой модели и извлекает кириллицу как мусор или игнорирует её.

**Исправление:**

```python
def _lang_to_api_format(lang: str) -> str:
    """Конвертирует 'rus+eng' → 'rus,eng' для Unstructured API."""
    return lang.replace('+', ',')

# В parse_document:
data = {
    'strategy': strategy,
    'languages': _lang_to_api_format(lang),  # → 'rus,eng'
    ...
}
```

---

### 🔴 Дефолтный URL парсера указывает на `localhost` — не работает в Docker

**Файл:** `apps/documents/services.py`

```python
api_url = os.getenv('UNSTRUCTURED_API_URL', 'http://localhost:8000').rstrip('/')
```

В Docker Compose сервисы обращаются друг к другу по имени сервиса, а не `localhost`. `localhost` внутри контейнера `backend` — это сам контейнер `backend`, а не `unstructured-api`. Если переменная `UNSTRUCTURED_API_URL` не задана в `.env`, все запросы к парсеру молча падают с Connection Refused.

**Исправление:**

```python
api_url = os.getenv('UNSTRUCTURED_API_URL', 'http://unstructured-api:8000').rstrip('/')
```

И добавьте в `django_backend/.env`:
```
UNSTRUCTURED_API_URL=http://unstructured-api:8000
```

---

### 🔴 Пустой текст после парсинга — UI зависает навсегда

**Файлы:** `apps/chats/tasks.py` и `src/context/ChatContext.tsx`

Когда Celery-таск парсит файл и получает пустой текст, он возвращает `{'status': 'empty'}` без отправки WebSocket-уведомления:

```python
# chats/tasks.py — ветка когда текст пустой:
if text and text.strip():
    # ... отправляем WebSocket, всё хорошо
else:
    logger.warning(f'Attachment {attachment_id} parsing returned empty text')
    return {'status': 'empty', 'attachment_id': attachment_id}
    # ↑ WebSocket НЕ отправлен! Фронт никогда не узнает что парсинг завершён.
```

На фронте в этот момент стоит `isSending: true` и `isParsing: true` — они ждут события `attachment.processed` от WebSocket, которое никогда не придёт. UI намертво зависает: кнопка отправки заблокирована, спиннер крутится вечно.

**Исправление в `parse_message_attachment_task`:**

```python
else:
    logger.warning(f'Attachment {attachment_id} parsing returned empty text')
    # Всё равно отправляем уведомление, чтобы фронт разблокировался
    try:
        channel_layer = get_channel_layer()
        group_name = f'user_{attachment.message.chat.owner_id}'
        async_to_sync(channel_layer.group_send)(
            group_name,
            {
                'type': 'attachment.processed',
                'attachment_id': attachment.id,
                'message_id': attachment.message_id,
                'chat_id': attachment.message.chat_id,
                'file_name': attachment.file_name,
                'chars': 0,
                'status': 'empty',  # фронт должен обработать этот статус
            }
        )
    except Exception as ws_exc:
        logger.exception(f'Failed to send WebSocket notification: {ws_exc}')
    return {'status': 'empty', 'attachment_id': attachment_id}
```

То же самое нужно сделать для `parse_project_document_attachment_task`.

На фронте добавить обработку статуса `empty`:

```typescript
// ChatContext.tsx — в обработчике attachment.processed:
if (status === 'completed' && currentChat && chat_id === currentChat.id) {
    setIsParsing(false);
    setIsSending(true);
    chatService.generateAiResponse(chat_id).catch(...);
} else if (status === 'empty' || status === 'unsupported') {
    // Парсинг завершён но без текста — разблокируем UI, генерируем ответ без контекста файла
    setIsParsing(false);
    if (currentChat && chat_id === currentChat.id) {
        setIsSending(true);
        chatService.generateAiResponse(chat_id).catch(...);
    }
}
```

---

### 🔴 `project_document.processed` — WebSocket-событие не обрабатывается в consumer

**Файл:** `apps/chats/consumers.py` и `apps/chats/tasks.py`

Таск `parse_project_document_attachment_task` отправляет WS-событие с типом `project_document.processed`:

```python
# chats/tasks.py:
async_to_sync(channel_layer.group_send)(
    group_name,
    {
        'type': 'project_document.processed',  # ← этот тип
        ...
    }
)
```

Но в `consumers.py` нет метода-обработчика с таким именем:

```python
# consumers.py — все обработчики:
async def document_processed(self, event):    # ← 'document.processed'
async def chat_message(self, event):          # ← 'chat.message'
async def attachment_processed(self, event):  # ← 'attachment.processed'
# НЕТ: project_document_processed()          # ← 'project_document.processed' потерян!
```

Channels преобразует тип события `project_document.processed` в имя метода `project_document_processed`. Такого метода нет → событие тихо отбрасывается → фронт не получает уведомления о парсинге проектных документов.

**Исправление в `consumers.py`:**

```python
async def project_document_processed(self, event):
    """Обработка завершения парсинга документа проекта"""
    logger.debug('Sending project_document.processed event: %s', event)
    await self.send_json({
        'type': 'project_document.processed',
        'project_id': event.get('project_id'),
        'document_id': event.get('document_id'),
        'file_name': event.get('file_name', ''),
        'chars': event.get('chars', 0),
        'status': event.get('status', ''),
    })
```

---

### 🟡 `skip_infer_table_types` — JSON-строка в multipart form-data

**Файл:** `apps/documents/services.py`

```python
data = {
    'skip_infer_table_types': '[]' if strategy == 'hi_res' else '["pdf", "jpg", "png"]',
    ...
}
```

Unstructured API принимает `skip_infer_table_types` как **список отдельных form-полей**, а не как JSON-строку. При отправке через `requests` с `data={}` значение `'["pdf", "jpg", "png"]'` придёт как строка, а не как массив. API либо проигнорирует его, либо неправильно распарсит.

**Исправление:** Передавать список отдельными полями:

```python
# Вместо:
data = {'skip_infer_table_types': '["pdf", "jpg", "png"]'}

# Использовать:
files_to_skip = [] if strategy == 'hi_res' else ['pdf', 'jpg', 'png']

# При отправке:
response = session.post(
    f"{api_url}/general/v0/general",
    files=files_tuple,
    data=[
        ('strategy', strategy),
        ('languages', _lang_to_api_format(lang)),
        ('coordinates', 'false'),
        ('include_page_breaks', 'false'),
        ('encoding', 'utf-8'),
        *[('skip_infer_table_types', t) for t in files_to_skip],
    ],
    timeout=(10, 600)
)
```

---

### 🟡 Пустое имя файла теряет расширение — Unstructured не знает формат

**Файл:** `apps/documents/services.py`

```python
files = {
    'files': (Path(filename or 'document').name, file_obj, 'application/octet-stream')
}
```

Если `filename` пустая строка или `None`, файл отправляется с именем `document` — без расширения. Unstructured API определяет парсер по расширению файла, а не по содержимому. Файл `document` будет обработан как plain text — даже если это PDF.

**Исправление:**

```python
safe_name = Path(filename).name if filename else 'document.bin'
files = {
    'files': (safe_name, file_obj, 'application/octet-stream')
}
```

---

### 🟡 `coordinates` и `include_page_breaks` — строки вместо булевых значений

**Файл:** `apps/documents/services.py`

```python
data = {
    'coordinates': 'false',       # ← строка
    'include_page_breaks': 'false',  # ← строка
}
```

Unstructured API ожидает строки `'true'`/`'false'` в form-data (не Python bool), так что технически это может работать. Но убедитесь что API действительно принимает именно такой формат — в разных версиях это могло меняться. Если нет, замените на `'False'` (с заглавной) или на числовое `'0'`.

---

### 🟡 Таймаут Celery-таска меньше максимального таймаута HTTP-запроса

**Файлы:** `apps/chats/tasks.py` и `apps/documents/services.py`

```python
# В задаче parce_message_attachment_task:
@shared_task(time_limit=300, soft_time_limit=280)

# В parse_document (вызывается из задачи):
timeout=(10, 600)  # ← HTTP read timeout 600 секунд!
```

Celery убьёт задачу через 300 секунд, но HTTP-запрос настроен ждать 600 секунд. Если Unstructured API завис и молчит — задача будет убита Celery с необработанным исключением, а HTTP-соединение останется висеть. Для `parse_document_task` ситуация аналогична: `time_limit=600`, `soft_time_limit=560`, HTTP timeout 600 — они почти совпадают, что оставляет ноль времени на cleanup после таймаута.

**Исправление:** HTTP-таймаут должен быть строго меньше `soft_time_limit`:

```python
# Для chats tasks (soft_time_limit=280):
timeout=(10, 240)  # даём 40 секунд на cleanup

# Для documents tasks (soft_time_limit=560):
timeout=(10, 480)  # даём 80 секунд на cleanup
```

---

### 🟡 `FileSizeDisplayMixin` создан, но модели его не используют

**Файл:** `apps/common/mixins.py` и все три `models.py`

Миксин создан правильно, но ни одна модель его не применяет — `get_file_size_display` по-прежнему продублирован в трёх местах:

```python
# UploadedDocument.get_file_size_display — дублируется
# MessageAttachment.get_file_size_display — дублируется
# ProjectDocument.get_file_size_display — дублируется
```

**Исправление** (пример для `MessageAttachment`):

```python
from apps.common.mixins import FileSizeDisplayMixin

class MessageAttachment(FileSizeDisplayMixin, models.Model):
    ...
    # get_file_size_display — удалить, берётся из миксина
```

---

## 2. Бэкенд — оставшиеся проблемы

---

### 🔴 Python-код по-прежнему не отформатирован

Весь код бэкенда всё ещё выглядит как после минификатора:

```python
api_url =os .getenv ('UNSTRUCTURED_API_URL','http://localhost:8000').rstrip ('/')
_rewind_stream (file_obj )
files ={'files':(Path (filename or 'document').name ,file_obj ,'application/octet-stream')}
```

Это сильно замедляет понимание кода, включая ревью. `black` запускается за секунды и полностью решает проблему:

```bash
pip install black isort
black django_backend/ --line-length 100
isort django_backend/
```

Добавьте в CI проверку:
```yaml
# .github/workflows/lint.yml
- run: black --check django_backend/ --line-length 100
- run: isort --check-only django_backend/
```

---

### 🟡 `apps.common` не зарегистрирован в `INSTALLED_APPS`

**Файл:** `config/settings.py`

`apps/common/mixins.py` работает как обычный Python-модуль, поэтому отсутствие регистрации не ломает функционал. Но если в `common` когда-нибудь появятся модели или management commands, Django их не найдёт.

**Исправление:**

```python
INSTALLED_APPS = [
    ...
    'apps.common',
    'apps.users',
    ...
]
```

---

### 🟡 `chats/auth.py` — потенциально устаревший файл

**Файл:** `apps/chats/auth.py`

Функция `get_current_user_from_token` дублирует логику `token_auth_middleware.py`. Убедитесь что `chats/auth.py` нигде не импортируется и удалите его если он не используется.

```bash
grep -r "from apps.chats.auth" django_backend/
grep -r "from .auth import" django_backend/apps/chats/
```

---

### 🟡 `send_message` в `chats/viewsets.py` — дублирование `file_extension` вычисления

```python
# Два раза один и тот же код в одном методе:
# Ветка с project:
file_extension = Path(file.name).suffix.lower()
if file_extension in SUPPORTED_EXTENSIONS: ...

# Ветка без project (else):
file_extension = Path(file.name).suffix.lower()  # ← снова
if file_extension in SUPPORTED_EXTENSIONS: ...
```

Вынесите вычисление перед `if chat.project:`:

```python
for file in files:
    is_valid, actual_mime, error_msg = validate_file_mime_type(...)
    if not is_valid:
        continue
    
    file_extension = Path(file.name).suffix.lower()  # один раз
    should_parse = file_extension in SUPPORTED_EXTENSIONS
    
    if chat.project:
        ...
        if should_parse:
            parse_project_document_attachment_task.delay(...)
    else:
        ...
        if should_parse:
            parse_message_attachment_task.delay(...)
```

---

### 🟡 `register_user` — silent fail при отправке email

**Файл:** `apps/users/services.py`

```python
try:
    send_verification_code_email_task.delay(normalized_email, code)
except Exception:
    pass  # ← полностью игнорируем ошибку
```

Если Celery недоступен, email не отправится, а пользователь получит ответ `201 Created` с сообщением "код отправлен". Код создан в БД, но письмо не пришло — пользователь не может верифицироваться, но и не знает об ошибке.

**Исправление:**

```python
try:
    send_verification_code_email_task.delay(normalized_email, code)
except Exception:
    logger.error(
        'Failed to enqueue email verification for %s — Celery might be down',
        normalized_email,
        exc_info=True
    )
    # Не скрываем от пользователя:
    raise ValidationError({
        'detail': 'Не удалось отправить письмо с кодом. Попробуйте позже.'
    })
```

---

### 🟡 `UserViewSet.me` — нет возврата при PUT/PATCH (implicit None)

**Файл:** `apps/users/viewsets.py`

```python
def me(self, request):
    if request.method == 'GET':
        serializer = self.get_serializer(request.user)
        return Response(serializer.data)

    elif request.method in ['PUT', 'PATCH']:
        ...
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    # ↑ Если метод не GET и не PUT/PATCH — функция вернёт None
    # Это никогда не случится на практике, но это плохой стиль
```

Добавьте `else` ветку или перепишите без `elif`.

---

### 🟡 `validate_file_mime_type` — fail-open при ошибке MIME-проверки

**Файл:** `apps/documents/services.py`

```python
except Exception as e:
    logger.error(f'Failed to validate MIME type: {e}')
    # В случае ошибки разрешаем загрузку (fail-open)
    return (True, declared_mime or 'application/octet-stream', '')
```

Если `python-magic` падает с исключением (что бывает если libmagic не установлена в системе), любой файл считается валидным. Это security-проблема: злоумышленник может загрузить исполняемый файл, замаскированный под PDF.

**Исправление:** Изменить на fail-closed:

```python
except Exception as e:
    logger.error(f'Failed to validate MIME type: {e}')
    return (False, 'application/octet-stream', 'Не удалось проверить тип файла')
```

---

## 3. Фронтенд — оставшиеся проблемы

---

### 🔴 `parsePdf` в ChatContext — ожидает неправильную форму ответа

**Файлы:** `src/context/ChatContext.tsx` и `src/services/chat.service.ts`

`chatService.parsePdf()` вызывает `/api/files/parse/` — эндпоинт, который ставит файл в **очередь** и возвращает:

```json
{
    "id": 42,
    "file_name": "contract.pdf",
    "status": "pending",
    "message": "Файл поставлен в очередь на парсинг",
    "detail_url": "/api/files/42/"
}
```

Но ChatContext ждёт `result.text`:

```typescript
const parsePdf = async (file: File): Promise<string | null> => {
    const result = await chatService.parsePdf(file);
    return result.text || null;  // ← result.text всегда undefined!
};
```

Функция всегда возвращает `null`. Это означает что где бы ни вызывался `parsePdf` — он не работает.

Решение зависит от того, что вы хотите: либо переделать в синхронный парсинг (дождаться результата через polling `/api/files/{id}/`), либо убрать `parsePdf` из контекста и заменить на механизм через вложения в чат.

---

### 🔴 `sendMessage` с файлами — не перехватывает 401 (нет авто-refresh токена)

**Файл:** `src/services/chat.service.ts`

```typescript
sendMessage: async (chatId, content, files) => {
    const token = getToken();
    
    if (hasFiles) {
        response = await fetch(`/api/chat/${chatId}/send_message/`, {
            headers: {
                ...(token && { 'Authorization': `Bearer ${token}` }),
            },
            body: formData,
        });
    }
    // ↑ Прямой fetch — не проходит через apiRequest, нет retry при 401
```

Если access-токен истёк пока пользователь прикреплял файл — запрос вернёт 401, файл не отправится, и refresh не произойдёт. `apiRequest` умеет это обрабатывать, прямой `fetch` — нет.

Для multipart нельзя напрямую использовать `apiRequest` (он всегда добавляет `Content-Type: application/json`). Нужно либо добавить в `apiRequest` поддержку FormData, либо вынести логику refresh отдельно:

```typescript
// lib/api/client.ts — добавить вспомогательную функцию:
export async function fetchWithAuth(
    input: string,
    init: RequestInit = {}
): Promise<Response> {
    const token = getToken();
    const headers = new Headers(init.headers);
    if (token) headers.set('Authorization', `Bearer ${token}`);
    
    const response = await fetch(input, { ...init, headers });
    
    if (response.status === 401) {
        const newToken = await refreshAccessToken();
        headers.set('Authorization', `Bearer ${newToken}`);
        return fetch(input, { ...init, headers });
    }
    
    return response;
}
```

---

### 🟡 `createNewChat` — публичная заглушка с вводящим в заблуждение типом

**Файл:** `src/context/ChatContext.tsx`

```typescript
const createNewChat = async (_title: string): Promise<Chat | null> => {
    setCurrentChat(null);
    return null;  // всегда null
};
```

Функция объявлена в публичном интерфейсе `ChatContextType` как `Promise<Chat | null>`, но по контракту всегда возвращает `null`. Любой компонент, который её вызовет и попытается использовать результат, получит `null` и потенциально сломается.

Либо реализуйте функцию полноценно, либо уберите из интерфейса и замените на `clearChat: () => void`.

---

### 🟡 WebSocket handlers — closure на устаревший `currentChat`

**Файл:** `src/context/ChatContext.tsx`

```typescript
useEffect(() => {
    const unsubscribeChatMessage = websocketService.on('chat.message', (data) => {
        const { message } = data;
        if (currentChat && message.chat_id === currentChat.id) {  // ← замкнутый currentChat
```

Второй `useEffect` зависит от `currentChat?.id` и переподписывается при смене чата — это правильно. Но внутри обработчика `currentChat` берётся из замыкания, а не из актуального стейта. Если `currentChat` изменится между подпиской и получением сообщения (например, очень быстрое переключение), обработчик использует устаревшее значение.

**Исправление:** использовать `useRef` для актуальной ссылки на `currentChat`:

```typescript
const currentChatRef = useRef(currentChat);
useEffect(() => {
    currentChatRef.current = currentChat;
}, [currentChat]);

// В обработчике:
const chat = currentChatRef.current;
if (chat && message.chat_id === chat.id) { ... }
```

---

### 🟡 `processedAttachments` — Set растёт бесконечно, никогда не чистится

**Файл:** `src/context/ChatContext.tsx`

```typescript
const [processedAttachments, setProcessedAttachments] = useState<Set<number>>(new Set());

// В обработчике:
setProcessedAttachments(prev => new Set([...prev, attachment_id]));
```

Каждый обработанный attachment добавляется в Set и никогда не удаляется. За долгую сессию пользователя Set будет расти до тысяч элементов. Это утечка памяти.

**Исправление:** Ограничить размер Set или чистить при смене чата:

```typescript
// Чистим при смене чата:
useEffect(() => {
    setProcessedAttachments(new Set());
}, [currentChat?.id]);
```

---

## 4. DevOps — оставшиеся проблемы

---

### 🔴 Пароль Postgres — дефолтное значение по-прежнему захардкожено

**Файл:** `docker-compose.yml`

```yaml
POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-127827}
#                                      ↑ fallback-пароль в открытом виде!
```

Синтаксис `${VAR:-default}` означает «если VAR не задана, используй `127827`». Если `.env` не существует или переменная не задана — база запускается с захардкоженным паролем. Это безопаснее чем было, но всё равно не идеально.

**Исправление:**

```yaml
POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
# Без fallback — docker compose упадёт с ошибкой если переменная не задана,
# что лучше чем молча запуститься с дефолтным паролем.
```

И добавьте `.env.example` с документацией:
```
POSTGRES_PASSWORD=your_strong_password_here
SECRET_KEY=your_django_secret_key
```

---

### 🟡 `certbot` — нет команды, нет автообновления сертификатов

**Файл:** `docker-compose.yml`

```yaml
certbot:
  image: certbot/certbot
  # нет command — контейнер запустится и сразу остановится
  # нет restart: unless-stopped
```

Сертификаты Let's Encrypt живут 90 дней. Без автообновления сайт упадёт через 3 месяца.

**Исправление:** Добавить команду и cron-подобный перезапуск:

```yaml
certbot:
  image: certbot/certbot
  volumes:
    - certbot_conf:/etc/letsencrypt
    - certbot_www:/var/www/certbot
  entrypoint: "/bin/sh -c 'trap exit TERM; while :; do certbot renew; sleep 12h & wait $${!}; done;'"
  restart: unless-stopped
```

После обновления нужно перезагружать nginx:
```bash
# Добавить в cron на хосте:
0 0 * * * docker exec lawlegends-nginx nginx -s reload
```

---

### 🟡 `adminer:latest` и `unstructured-api:latest` — плавающие теги

```yaml
adminer:
  image: adminer:latest  # ← нефиксированная версия

unstructured-api:
  image: downloads.unstructured.io/unstructured-io/unstructured-api:latest  # ← тоже
```

**Исправление:** Зафиксировать версию. Для adminer:

```yaml
image: adminer:4.8.1
```

Для unstructured-api — посмотреть актуальный тег на их странице и зафиксировать, например:
```yaml
image: downloads.unstructured.io/unstructured-io/unstructured-api:0.0.75
```

---

### 🟡 Systemd + docker-compose — два деплоя одновременно

В репозитории по-прежнему есть `systemd/lawlegends-backend.service` и `systemd/lawlegends-frontend.service`. Это создаёт неопределённость: каким способом сервис реально запущен? Если используется docker-compose — systemd-файлы нужно удалить или перенести в `docs/legacy/`.

---

### 🟡 Нет health check для backend

Backend не имеет `healthcheck`. Если Django запустился, но не готов принимать запросы (например, ждёт миграций), nginx всё равно будет слать запросы.

**Исправление:**

```yaml
backend:
  ...
  healthcheck:
    test: ["CMD", "curl", "-f", "http://localhost:8000/api/health/"]
    interval: 30s
    timeout: 10s
    retries: 3
    start_period: 40s
```

И добавить простой health-endpoint в Django:

```python
# config/urls.py
from django.http import JsonResponse
urlpatterns += [
    path('api/health/', lambda r: JsonResponse({'status': 'ok'})),
]
```

---

## 5. Приоритизированный план

### Sprint 1 — Парсер (делать прямо сейчас)

| # | Задача | Файл |
|---|--------|------|
| 1 | Исправить `languages`: `'rus+eng'` → `'rus,eng'` | `documents/services.py` |
| 2 | Исправить дефолтный URL: `localhost` → `unstructured-api` | `documents/services.py` |
| 3 | Отправлять WS-уведомление даже при пустом тексте (`status: 'empty'`) | `chats/tasks.py` |
| 4 | Добавить обработчик `project_document_processed` в consumer | `chats/consumers.py` |
| 5 | Исправить `skip_infer_table_types` — отдельные form-поля вместо JSON-строки | `documents/services.py` |
| 6 | Обработать статус `empty` на фронте — разблокировать UI | `ChatContext.tsx` |
| 7 | Исправить таймауты: HTTP timeout < Celery soft_time_limit | `documents/services.py`, `tasks.py` |

### Sprint 2 — Стабилизация

| # | Задача | Файл |
|---|--------|------|
| 8 | Применить `FileSizeDisplayMixin` во всех трёх моделях | `models.py` × 3 |
| 9 | `parsePdf` в ChatContext — реализовать или удалить | `ChatContext.tsx` |
| 10 | `sendMessage` с файлами — добавить 401 retry | `chat.service.ts` |
| 11 | Исправить `validate_file_mime_type` — fail-closed при ошибке | `documents/services.py` |
| 12 | `register_user` — логировать и пробрасывать ошибку email | `users/services.py` |
| 13 | Прогнать `black` + `isort` по всему бэкенду | все `.py` файлы |
| 14 | Добавить `apps.common` в `INSTALLED_APPS` | `config/settings.py` |

### Sprint 3 — DevOps и долгосрочное

| # | Задача |
|---|--------|
| 15 | Убрать fallback-пароль Postgres из docker-compose |
| 16 | Настроить certbot для автообновления |
| 17 | Зафиксировать версии `adminer` и `unstructured-api` |
| 18 | Удалить systemd-файлы или перенести в docs/legacy |
| 19 | Добавить health check для backend |
| 20 | Исправить closure-проблему в WS-обработчиках (useRef) |
| 21 | Очищать `processedAttachments` при смене чата |
| 22 | Удалить `chats/auth.py` если он не используется |

---

*Документ сгенерирован в ходе ревью кода v3. Самые срочные задачи — пп. 1–4 парсера, они объясняют большинство симптомов "кривой работы".*
