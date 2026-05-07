"""
Тесты для API проектов.
GET/POST /api/projects/
GET/PUT/PATCH/DELETE /api/projects/{id}/
POST /api/projects/{id}/upload_document/
"""

import pytest
from django.contrib.auth import get_user_model

from apps.projects.models import Project, ProjectDocument

PROJECTS_URL = "/api/projects/"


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
def other_auth_client(other_user):
    from rest_framework.test import APIClient
    client = APIClient()
    client.force_authenticate(user=other_user)
    return client


@pytest.fixture
def other_project(other_user):
    return Project.objects.create(owner=other_user, name="Other Project")


# ── список и изоляция ─────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_list_projects_returns_only_own(auth_client, user, project, other_project):
    """Пользователь видит только свои проекты."""
    response = auth_client.get(PROJECTS_URL)

    assert response.status_code == 200
    ids = [p["id"] for p in response.data]
    assert project.id in ids
    assert other_project.id not in ids


@pytest.mark.django_db
def test_list_projects_unauthenticated_returns_401(api_client):
    """Неавторизованный запрос возвращает 401."""
    response = api_client.get(PROJECTS_URL)
    assert response.status_code == 401


# ── создание ──────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_create_project_returns_owner(auth_client, user):
    """Создание проекта привязывает его к текущему пользователю."""
    payload = {"name": "Case A", "description": "New case"}

    response = auth_client.post(PROJECTS_URL, payload, format="json")

    assert response.status_code == 201
    assert response.data["name"] == payload["name"]
    assert response.data["owner"] == user.id


@pytest.mark.django_db
def test_create_project_without_description(auth_client):
    """Описание не обязательно."""
    response = auth_client.post(PROJECTS_URL, {"name": "Minimal"}, format="json")
    assert response.status_code == 201


@pytest.mark.django_db
def test_create_project_missing_name_returns_400(auth_client):
    """Без имени — 400."""
    response = auth_client.post(PROJECTS_URL, {}, format="json")
    assert response.status_code == 400


# ── получение ─────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_retrieve_own_project(auth_client, project):
    """Можно получить свой проект."""
    response = auth_client.get(f"{PROJECTS_URL}{project.id}/")
    assert response.status_code == 200
    assert response.data["id"] == project.id


@pytest.mark.django_db
def test_retrieve_other_user_project_returns_404(auth_client, other_project):
    """Чужой проект недоступен — 404."""
    response = auth_client.get(f"{PROJECTS_URL}{other_project.id}/")
    assert response.status_code == 404


# ── обновление ────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_update_project_name(auth_client, project):
    """PATCH обновляет имя проекта."""
    response = auth_client.patch(
        f"{PROJECTS_URL}{project.id}/",
        {"name": "Renamed"},
        format="json",
    )
    assert response.status_code == 200
    project.refresh_from_db()
    assert project.name == "Renamed"


@pytest.mark.django_db
def test_update_other_user_project_returns_404(auth_client, other_project):
    """Нельзя обновить чужой проект."""
    response = auth_client.patch(
        f"{PROJECTS_URL}{other_project.id}/",
        {"name": "Hacked"},
        format="json",
    )
    assert response.status_code == 404


# ── удаление ──────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_delete_project(auth_client, project):
    """DELETE удаляет проект."""
    response = auth_client.delete(f"{PROJECTS_URL}{project.id}/")
    assert response.status_code == 204
    assert not Project.objects.filter(id=project.id).exists()


@pytest.mark.django_db
def test_delete_other_user_project_returns_404(auth_client, other_project):
    """Нельзя удалить чужой проект."""
    response = auth_client.delete(f"{PROJECTS_URL}{other_project.id}/")
    assert response.status_code == 404
    assert Project.objects.filter(id=other_project.id).exists()


# ── загрузка документа ────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_upload_document_parses_and_persists_metadata(
    auth_client, project, sample_pdf, media_root, monkeypatch
):
    """Загруженный документ парсится и сохраняется в проекте."""
    def fake_parse(file_obj, filename, lang="rus+eng"):
        return ("parsed body", {"element_count": 2, "duration_seconds": 0.3})

    monkeypatch.setattr("apps.documents.services.parse_document", fake_parse)

    response = auth_client.post(
        f"{PROJECTS_URL}{project.id}/upload_document/",
        {"file": sample_pdf("case.pdf")},
        format="multipart",
    )

    assert response.status_code == 201

    project_doc = ProjectDocument.objects.get(project=project)
    assert project_doc.extracted_text == "parsed body"
    assert project_doc.pages_count == 2
    assert project_doc.processing_time == 0.3


@pytest.mark.django_db
def test_upload_document_to_other_project_returns_404(
    auth_client, other_project, sample_pdf, media_root
):
    """Нельзя загрузить документ в чужой проект."""
    response = auth_client.post(
        f"{PROJECTS_URL}{other_project.id}/upload_document/",
        {"file": sample_pdf()},
        format="multipart",
    )
    assert response.status_code == 404


@pytest.mark.django_db
def test_upload_document_without_file_returns_400(auth_client, project):
    """Запрос без файла возвращает 400."""
    response = auth_client.post(
        f"{PROJECTS_URL}{project.id}/upload_document/",
        {},
        format="multipart",
    )
    assert response.status_code == 400