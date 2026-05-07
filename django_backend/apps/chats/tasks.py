"""Celery tasks для обработки чатов и сообщений"""

import logging
from celery import shared_task
from django.core.files.storage import default_storage
from pathlib import Path

logger = logging.getLogger('apps.chats.tasks')


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=2,
    time_limit=300,  # 5 минут максимум
    soft_time_limit=280
)
def parse_message_attachment_task(self, attachment_id: int, lang: str = 'rus+eng') -> dict:
    """
    Асинхронный парсинг вложения сообщения.
    Вызывается после сохранения файла, чтобы не блокировать HTTP-поток.
    
    Args:
        attachment_id: ID MessageAttachment для обработки
        lang: Языки для OCR
        
    Returns:
        dict с результатом: {'status': 'ok', 'chars': 1234, 'attachment_id': 5}
    """
    from .models import MessageAttachment
    from apps.documents.services import parse_document
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer
    
    try:
        # Используем select_for_update для предотвращения race condition
        attachment = MessageAttachment.objects.select_for_update().select_related('message__chat__owner').get(pk=attachment_id)
        
        # Если текст уже извлечен, пропускаем
        if attachment.extracted_text:
            logger.info(f'Attachment {attachment_id} already has extracted text, skipping')
            return {'status': 'already_done', 'attachment_id': attachment_id}
        
        file_extension = Path(attachment.file_name).suffix.lower()
        
        from .constants import SUPPORTED_EXTENSIONS
        
        if file_extension not in SUPPORTED_EXTENSIONS:
            logger.info(f'Attachment {attachment_id} extension {file_extension} not supported')
            return {'status': 'unsupported', 'attachment_id': attachment_id}
        
        # Открываем файл из storage и парсим
        logger.info(f'Starting parse for attachment {attachment_id}: {attachment.file_name}')
        
        with default_storage.open(attachment.file_path, 'rb') as file_obj:
            text, metadata = parse_document(file_obj, attachment.file_name, lang=lang, http_timeout=240)
        
        if text and text.strip():
            # Сохраняем извлеченный текст
            attachment.extracted_text = text
            attachment.save(update_fields=['extracted_text'])
            
            logger.info(
                f'Attachment {attachment_id} parsed successfully: '
                f'{len(text)} chars, {metadata.get("element_count")} elements'
            )
            
            # Отправляем уведомление владельцу чата через WebSocket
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
                        'chars': len(text),
                        'status': 'completed',
                    }
                )
            except Exception as ws_exc:
                logger.exception(f'Failed to send WebSocket notification: {ws_exc}')
            
            return {
                'status': 'ok',
                'attachment_id': attachment_id,
                'chars': len(text)
            }
        else:
            logger.warning(f'Attachment {attachment_id} parsing returned empty text')
            # Всё равно отправляем WS-уведомление, чтобы фронт разблокировался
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
                        'status': 'empty',
                    }
                )
            except Exception as ws_exc:
                logger.exception(f'Failed to send WebSocket notification: {ws_exc}')
            return {
                'status': 'empty',
                'attachment_id': attachment_id
            }
            
    except MessageAttachment.DoesNotExist:
        logger.error(f'Attachment {attachment_id} not found')
        raise
    except Exception as exc:
        logger.exception(f'Failed to parse attachment {attachment_id}: {exc}')
        # Celery auto-retry сработает
        raise


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=2,
    time_limit=300,
    soft_time_limit=280
)
def parse_project_document_attachment_task(
    self, 
    project_doc_id: int, 
    attachment_id: int,
    lang: str = 'rus+eng'
) -> dict:
    """
    Асинхронный парсинг вложения, связанного с ProjectDocument.
    
    Args:
        project_doc_id: ID ProjectDocument
        attachment_id: ID MessageAttachment
        lang: Языки для OCR
        
    Returns:
        dict с результатом
    """
    from .models import MessageAttachment
    from apps.projects.models import ProjectDocument
    from apps.documents.services import parse_document
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer
    
    try:
        # Используем select_for_update для предотвращения race condition
        project_doc = ProjectDocument.objects.select_for_update().select_related('project__owner').get(pk=project_doc_id)
        attachment = MessageAttachment.objects.select_for_update().select_related('message__chat__owner').get(pk=attachment_id)
        
        # Если у ProjectDocument уже есть текст, копируем его
        if project_doc.extracted_text:
            attachment.extracted_text = project_doc.extracted_text
            attachment.save(update_fields=['extracted_text'])
            logger.info(f'Copied extracted text from ProjectDocument {project_doc_id} to Attachment {attachment_id}')
            return {'status': 'copied', 'attachment_id': attachment_id}
        
        # Иначе парсим
        logger.info(f'Starting parse for ProjectDocument {project_doc_id}')
        
        with default_storage.open(project_doc.file_path, 'rb') as file_obj:
            text, metadata = parse_document(file_obj, project_doc.file_name, lang=lang, http_timeout=240)
        
        if text and text.strip():
            # Сохраняем в оба места
            project_doc.extracted_text = text
            project_doc.pages_count = metadata.get('element_count')
            project_doc.processing_time = metadata.get('duration_seconds')
            project_doc.save(update_fields=['extracted_text', 'pages_count', 'processing_time'])
            
            attachment.extracted_text = text
            attachment.save(update_fields=['extracted_text'])
            
            logger.info(
                f'ProjectDocument {project_doc_id} parsed: {len(text)} chars, '
                f'{metadata.get("element_count")} elements'
            )
            
            # Уведомление владельцу проекта
            try:
                channel_layer = get_channel_layer()
                group_name = f'user_{project_doc.project.owner_id}'
                async_to_sync(channel_layer.group_send)(
                    group_name,
                    {
                        'type': 'project_document.processed',
                        'project_id': project_doc.project_id,
                        'document_id': project_doc.id,
                        'file_name': project_doc.file_name,
                        'chars': len(text),
                        'status': 'completed',
                    }
                )
            except Exception as ws_exc:
                logger.exception(f'Failed to send WebSocket notification: {ws_exc}')
            
            return {
                'status': 'ok',
                'project_doc_id': project_doc_id,
                'attachment_id': attachment_id,
                'chars': len(text)
            }
        else:
            logger.warning(f'ProjectDocument {project_doc_id} parsing returned empty text')
            # Всё равно отправляем WS-уведомление, чтобы фронт разблокировался
            try:
                channel_layer = get_channel_layer()
                group_name = f'user_{project_doc.project.owner_id}'
                async_to_sync(channel_layer.group_send)(
                    group_name,
                    {
                        'type': 'project_document.processed',
                        'project_id': project_doc.project_id,
                        'document_id': project_doc.id,
                        'file_name': project_doc.file_name,
                        'chars': 0,
                        'status': 'empty',
                    }
                )
            except Exception as ws_exc:
                logger.exception(f'Failed to send WebSocket notification: {ws_exc}')
            return {'status': 'empty', 'project_doc_id': project_doc_id}
            
    except (ProjectDocument.DoesNotExist, MessageAttachment.DoesNotExist) as e:
        logger.error(f'Object not found: {e}')
        raise
    except Exception as exc:
        logger.exception(f'Failed to parse project document {project_doc_id}: {exc}')
        raise


@shared_task(
    bind=True,
    autoretry_for=(),   # Не повторяем — дорогие запросы к AI
    max_retries=0,
    time_limit=130,     # 2 минуты максимум (httpx read=90s + буфер)
    soft_time_limit=110,
)
def generate_ai_response_task(
    self,
    chat_id: int,
    user_id: int,
    regenerate_ai_message_id: int = None,
    interact_type: str = 'analysis',
) -> dict:
    """
    Асинхронная генерация AI-ответа через /interact.
    По завершении отправляет chat.message через WebSocket.
    При ошибке отправляет chat.ai_error через WebSocket.
    Пункты: 1 (Celery), 15 (уникальный session_id).
    """
    import json as _json
    import uuid
    from .models import Chat, Message
    from apps.ai.services import ai_service
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    def _ws(event):
        try:
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(f'user_{user_id}', event)
        except Exception as ws_exc:
            logger.exception(f'WS notify failed: {ws_exc}')

    def _content_for_history(content: str) -> str:
        try:
            data = _json.loads(content)
            if isinstance(data, dict):
                t = data.get('__type')
                if t == 'clarification':
                    return ' '.join(data.get('questions', []))
                if t == 'answer':
                    return data.get('text', content)
                if t == 'document_generated':
                    title = data.get('document_title', 'Документ')
                    markdown = data.get('markdown_content', '')
                    return f'[Сгенерированный документ: {title}]\n\n{markdown}'
        except (ValueError, AttributeError):
            pass
        return content

    # Загружаем чат
    try:
        chat = Chat.objects.prefetch_related('messages__attachments', 'project__documents').get(pk=chat_id)
    except Chat.DoesNotExist:
        logger.error(f'Chat {chat_id} not found')
        return {'status': 'error', 'error': 'Chat not found'}

    all_messages = list(chat.messages.prefetch_related('attachments').order_by('created_at'))

    # Определяем сообщение пользователя как триггер
    last_user_msg = None
    old_ai_msg_id = None

    if regenerate_ai_message_id:
        try:
            old_ai_msg = Message.objects.get(
                pk=regenerate_ai_message_id, chat=chat, role=Message.MessageRole.ASSISTANT
            )
            old_ai_msg_id = old_ai_msg.id
            # Ищем user-сообщение непосредственно перед этим AI-сообщением
            for i, m in enumerate(all_messages):
                if m.id == old_ai_msg.id:
                    for j in range(i - 1, -1, -1):
                        if all_messages[j].role == Message.MessageRole.USER:
                            last_user_msg = all_messages[j]
                            break
                    break
        except Message.DoesNotExist:
            logger.warning(f'AI message {regenerate_ai_message_id} not found, falling back to last user msg')

    if not last_user_msg:
        for m in reversed(all_messages):
            if m.role == Message.MessageRole.USER:
                last_user_msg = m
                break

    if not last_user_msg:
        logger.error(f'No user message in chat {chat_id}')
        _ws({'type': 'chat.ai_error', 'chat_id': chat_id, 'error': 'Нет сообщений пользователя'})
        return {'status': 'error', 'error': 'No user message'}

    # История до trigger-сообщения
    chat_history = []
    for m in all_messages:
        if m.id == last_user_msg.id:
            break
        if old_ai_msg_id and m.id == old_ai_msg_id:
            continue
        chat_history.append({'role': m.role, 'content': _content_for_history(m.content)})

    # Документальный контекст
    doc_texts = []
    if chat.project:
        for doc in chat.project.documents.all():
            if doc.extracted_text:
                doc_texts.append(f'📄 {doc.file_name}:\n{doc.extracted_text}')
    for att in last_user_msg.attachments.all():
        if att.extracted_text:
            doc_texts.append(f'📎 {att.file_name}:\n{att.extracted_text}')
    attached_documents = doc_texts  # список текстов документов

    # Уникальный session_id за каждый запрос (пункт 15)
    session_id = f'req_{uuid.uuid4().hex}'

    logger.info(f'AI task: chat={chat_id}, type={interact_type}, history={len(chat_history)}, regen={regenerate_ai_message_id}, session={session_id[:12]}')

    try:
        result = ai_service.interact(
            session_id=session_id,
            message=last_user_msg.content,
            chat_history=chat_history,
            attached_documents=attached_documents,
            interact_type=interact_type,
            max_tokens=8000,
        )
    except Exception as e:
        logger.error(f'AI /interact failed: {e}')
        _ws({'type': 'chat.ai_error', 'chat_id': chat_id, 'error': 'AI сервис временно недоступен. Попробуйте позже.'})
        return {'status': 'error', 'error': str(e)}

    response_type = result.get('type')
    if response_type == 'clarification':
        questions = result.get('clarification', {}).get('questions', [])
        content = _json.dumps({'__type': 'clarification', 'questions': questions}, ensure_ascii=False)
    elif response_type == 'answer':
        answer_data = result.get('answer', {})
        content = _json.dumps(
            {'__type': 'answer', 'text': answer_data.get('answer', ''), 'sources': answer_data.get('sources', [])},
            ensure_ascii=False,
        )
    elif response_type == 'document_generated':
        doc_data = result.get('document', {})
        content = _json.dumps({
            '__type': 'document_generated',
            'markdown_content': doc_data.get('markdown_content', ''),
            'document_title': doc_data.get('document_title', 'Документ'),
            'suggested_filename': doc_data.get('suggested_filename', 'document'),
            'warnings': doc_data.get('warnings', []),
        }, ensure_ascii=False)
    else:
        content = _json.dumps(result, ensure_ascii=False)

    # Удаляем старое AI-сообщение при регенерации
    if old_ai_msg_id:
        Message.objects.filter(pk=old_ai_msg_id, chat=chat).delete()
        logger.info(f'Deleted old AI message {old_ai_msg_id} for regeneration')

    ai_message = Message.objects.create(
        chat=chat, sender=None, content=content, role=Message.MessageRole.ASSISTANT
    )
    chat.last_message_at = ai_message.created_at
    chat.save(update_fields=['last_message_at'])

    logger.info(f'AI message created: id={ai_message.id}, type={response_type}')

    _ws({
        'type': 'chat.message',
        'message': {
            'id': ai_message.id,
            'chat_id': chat.id,
            'content': ai_message.content,
            'role': ai_message.role,
            'created_at': ai_message.created_at.isoformat(),
            'sender': None,
            'attachments': [],
            'old_message_id': old_ai_msg_id,
        },
    })
    return {'status': 'ok', 'message_id': ai_message.id}
