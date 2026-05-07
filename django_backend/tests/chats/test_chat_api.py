"""
Тесты для API чатов.
GET/POST /api/chat/
GET/PUT/PATCH/DELETE /api/chat/{id}/
POST /api/chat/{id}/send_message/
"""

import pytest
from django.contrib.auth import get_user_model

from apps.chats.models import Chat, Message, MessageAttachment
from apps.projects.models import Project, ProjectDocument

CHAT_URL = "/api/chat/"


# ── фикстуры ──────────────────────────────────────────────────────────────────

@pytest.fixture
def other_user(db):
    User = get_user_model()
    return User.objects.create_user(
        email="other@example.com",
        username="otheruser",
        password="password123",
        is_verified=True,
    )


@pytest.fixture
def other_chat(other_user):
    return Chat.objects.create(owner=other_user, title="Other Chat")


# ── список и изоляция ─────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_list_chats_returns_only_own(auth_client, chat, other_chat):
    """Пользователь видит только свои чаты."""
    response = auth_client.get(CHAT_URL)

    assert response.status_code == 200
    ids = [c["id"] for c in response.data]
    assert chat.id in ids
    assert other_chat.id not in ids


@pytest.mark.django_db
def test_list_chats_unauthenticated_returns_401(api_client):
    """Без авторизации — 401."""
    assert api_client.get(CHAT_URL).status_code == 401


# ── создание ──────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_create_chat_returns_owner(auth_client, user):
    """Создание чата привязывает его к текущему пользователю."""
    payload = {"title": "My first chat"}

    response = auth_client.post(CHAT_URL, payload, format="json")

    assert response.status_code == 201
    assert response.data["title"] == payload["title"]
    assert response.data["owner"] == user.id


@pytest.mark.django_db
def test_create_chat_without_title(auth_client):
    """Можно создать чат без заголовка."""
    response = auth_client.post(CHAT_URL, {}, format="json")
    assert response.status_code == 201



# ── получение ─────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_retrieve_chat_includes_messages(auth_client, user, chat):
    """Детальный запрос возвращает чат с сообщениями."""
    Message.objects.create(chat=chat, sender=user, content="Hello", role="user")

    response = auth_client.get(f"{CHAT_URL}{chat.id}/")

    assert response.status_code == 200
    assert response.data["id"] == chat.id
    assert len(response.data["messages"]) == 1
    assert response.data["messages"][0]["content"] == "Hello"


@pytest.mark.django_db
def test_retrieve_other_user_chat_returns_404(auth_client, other_chat):
    """Чужой чат недоступен — 404."""
    response = auth_client.get(f"{CHAT_URL}{other_chat.id}/")
    assert response.status_code == 404


# ── обновление / удаление ─────────────────────────────────────────────────────

@pytest.mark.django_db
def test_update_chat_title(auth_client, chat):
    """PATCH обновляет заголовок чата."""
    response = auth_client.patch(
        f"{CHAT_URL}{chat.id}/", {"title": "Renamed"}, format="json"
    )
    assert response.status_code == 200
    chat.refresh_from_db()
    assert chat.title == "Renamed"


@pytest.mark.django_db
def test_delete_chat(auth_client, chat):
    """DELETE удаляет чат и все сообщения."""
    response = auth_client.delete(f"{CHAT_URL}{chat.id}/")
    assert response.status_code == 204
    assert not Chat.objects.filter(id=chat.id).exists()


@pytest.mark.django_db
def test_delete_other_user_chat_returns_404(auth_client, other_chat):
    """Нельзя удалить чужой чат."""
    response = auth_client.delete(f"{CHAT_URL}{other_chat.id}/")
    assert response.status_code == 404
    assert Chat.objects.filter(id=other_chat.id).exists()


# ── отправка сообщений ────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_send_text_message(auth_client, chat):
    """Отправка текстового сообщения создаёт запись в БД."""
    response = auth_client.post(
        f"{CHAT_URL}{chat.id}/send_message/",
        {"content": "Hello world"},
        format="json",
    )

    assert response.status_code == 201
    assert response.data["content"] == "Hello world"
    assert Message.objects.filter(chat=chat, content="Hello world").exists()


@pytest.mark.django_db
def test_send_message_creates_user_role(auth_client, user, chat):
    """Отправленное пользователем сообщение имеет роль 'user'."""
    auth_client.post(
        f"{CHAT_URL}{chat.id}/send_message/",
        {"content": "Check role"},
        format="json",
    )

    msg = Message.objects.get(chat=chat)
    assert msg.role == Message.MessageRole.USER
    assert msg.sender == user


@pytest.mark.django_db
def test_send_message_to_other_chat_returns_404(auth_client, other_chat):
    """Нельзя отправить сообщение в чужой чат."""
    response = auth_client.post(
        f"{CHAT_URL}{other_chat.id}/send_message/",
        {"content": "Hack"},
        format="json",
    )
    assert response.status_code == 404


@pytest.mark.django_db
def test_send_message_with_project_attachment_creates_documents(
    auth_client,
    user,
    project,
    sample_pdf,
    media_root,
    monkeypatch,
):
    """Вложение в чате проекта сохраняется как ProjectDocument."""
    chat = Chat.objects.create(owner=user, project=project, title="Case chat")

    # Viewset отправляет вложение в очередь Celery — подавляем, чтобы не нужен брокер
    monkeypatch.setattr(
        "apps.chats.viewsets.parse_project_document_attachment_task.delay",
        lambda *a, **kw: None,
    )

    response = auth_client.post(
        f"{CHAT_URL}{chat.id}/send_message/",
        {"content": "see attachment", "files": [sample_pdf("memo.pdf")]},
        format="multipart",
    )

    assert response.status_code == 201
    assert response.data["content"] == "see attachment"

    assert MessageAttachment.objects.filter(message__chat=chat).exists()
    assert ProjectDocument.objects.filter(project=project, file_name="memo.pdf").exists()


@pytest.mark.django_db
def test_send_message_without_project_creates_attachment(auth_client, chat, sample_pdf, media_root, monkeypatch):
    """Вложение в обычном чате (без проекта) создаёт MessageAttachment."""
    monkeypatch.setattr(
        "apps.chats.viewsets.parse_message_attachment_task.delay",
        lambda *a, **kw: None,
    )

    response = auth_client.post(
        f"{CHAT_URL}{chat.id}/send_message/",
        {"content": "regular file", "files": [sample_pdf("report.pdf")]},
        format="multipart",
    )

    assert response.status_code == 201
    attachment = MessageAttachment.objects.filter(message__chat=chat).first()
    assert attachment is not None
    assert attachment.file_name == "report.pdf"


@pytest.mark.django_db
def test_messages_endpoint_returns_paginated_history(auth_client, user, chat):
    """GET /api/chat/{id}/messages/ возвращает хронологический список сообщений."""
    Message.objects.create(chat=chat, sender=user, content="first", role="user")
    Message.objects.create(chat=chat, sender=user, content="second", role="user")

    response = auth_client.get(f"{CHAT_URL}{chat.id}/messages/")

    assert response.status_code == 200
    # Ответ может быть списком или {results: []}, обрабатываем оба варианта
    items = response.data if isinstance(response.data, list) else response.data.get("results", [])
    assert len(items) == 2
    assert items[0]["content"] == "first"


@pytest.mark.django_db
def test_send_message_without_content_returns_400(auth_client, chat):
    """Пустое сообщение без вложений возвращает 400."""
    response = auth_client.post(
        f"{CHAT_URL}{chat.id}/send_message/",
        {},
        format="json",
    )
    assert response.status_code == 400
