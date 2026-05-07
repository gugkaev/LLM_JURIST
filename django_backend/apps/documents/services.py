"""
Сервисы для обработки документов

Использует Unstructured API через Docker для универсального парсинга всех форматов:
- PDF, DOCX, PPTX, XLSX, HTML, RTF, Images, и другие
- Автоматический выбор стратегии на основе типа файла
- Запускается в отдельном контейнере, не нагружает основное приложение
"""

import logging 
import time 
import os 
from pathlib import Path 
from typing import IO ,Tuple ,Dict 
import mimetypes

import requests 
try:
    import magic
    MAGIC_AVAILABLE = True
except ImportError:
    MAGIC_AVAILABLE = False
    logging.warning('python-magic not installed, MIME validation disabled')

from .models import UploadedDocument 

logger =logging .getLogger ('apps.documents')

# Разрешенные MIME типы для загрузки
ALLOWED_MIME_TYPES = {
    'application/pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',  # docx
    'application/msword',  # doc
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',  # xlsx
    'application/vnd.ms-excel',  # xls
    'application/vnd.openxmlformats-officedocument.presentationml.presentation',  # pptx
    'application/vnd.ms-powerpoint',  # ppt
    'application/rtf',
    'application/vnd.oasis.opendocument.text',  # odt
    'text/plain',
    'text/html',
    'text/csv',
    'image/jpeg',
    'image/png',
    'image/tiff',
    'image/bmp',
}

# Типы файлов, требующие полного анализа (таблицы, сложная структура)
COMPLEX_TYPES = {
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',  # xlsx
    'application/vnd.ms-excel',  # xls
    'application/vnd.openxmlformats-officedocument.presentationml.presentation',  # pptx
}

# Типы файлов, которые всегда требуют OCR
OCR_TYPES = {
    'image/jpeg',
    'image/png',
    'image/tiff',
    'image/bmp',
}

def _detect_strategy(filename: str, mime_type: str = None, force_strategy: str = None) -> str:
    """Определить оптимальную стратегию обработки на основе типа файла.
    
    Args:
        filename: имя файла для определения MIME
        mime_type: явно переданный MIME тип
        force_strategy: принудительная стратегия из env (fast|hi_res|ocr_only|auto)
    """
    # Если указана принудительная стратегия (кроме auto), используем её
    if force_strategy and force_strategy != 'auto':
        return force_strategy
    
    if not mime_type:
        mime_type, _ = mimetypes.guess_type(filename)
    
    # Для изображений всегда OCR
    if mime_type in OCR_TYPES:
        return 'ocr_only'
    
    # Для сложных документов с таблицами - полный анализ
    if mime_type in COMPLEX_TYPES:
        return 'hi_res'
    
    # Для остальных (PDF, DOCX, TXT и т.д.) - быстрая обработка
    return 'fast'

def validate_file_mime_type(file_obj: IO[bytes], declared_mime: str = None) -> Tuple[bool, str, str]:
    """Проверить реальный MIME тип файла по magic bytes.
    
    Args:
        file_obj: файловый объект для проверки
        declared_mime: MIME тип из HTTP заголовка (для сравнения)
    
    Returns:
        (is_valid, actual_mime, error_message)
    """
    if not MAGIC_AVAILABLE:
        logger.warning('MIME validation skipped: python-magic not available')
        return (True, declared_mime or 'application/octet-stream', '')
    
    try:
        # Читаем первые байты для определения типа
        _rewind_stream(file_obj)
        header = file_obj.read(8192)
        _rewind_stream(file_obj)
        
        # Определяем реальный MIME тип
        mime = magic.Magic(mime=True)
        actual_mime = mime.from_buffer(header)
        
        # Проверяем, что тип в белом списке
        if actual_mime not in ALLOWED_MIME_TYPES:
            return (False, actual_mime, f'Тип файла {actual_mime} не разрешен для загрузки')
        
        # Предупреждение если declared_mime не совпадает с реальным
        if declared_mime and declared_mime != actual_mime:
            logger.warning(
                f'MIME mismatch: declared={declared_mime}, actual={actual_mime}. '
                'Possible file extension spoofing attempt.'
            )
        
        return (True, actual_mime, '')
        
    except Exception as e:
        logger.error(f'Failed to validate MIME type: {e}')
        # Fail-closed: при ошибке проверки запрещаем загрузку
        return (False, 'application/octet-stream', 'Не удалось проверить тип файла')

def _rewind_stream (stream :IO [bytes ]):
    try :
        stream .seek (0 )
    except (AttributeError ,OSError ):
        pass 

def _lang_to_api_format(lang: str) -> str:
    """Конвертирует формат языка 'rus+eng' → 'rus,eng' для Unstructured API."""
    return lang.replace('+', ',') if lang else 'rus,eng'

def parse_document(file_obj: IO[bytes], filename: str, lang: str = "rus+eng", http_timeout: int = 480) -> Tuple[str, Dict]:
    """Отправляет файл в Unstructured API, используя поток вместо локального пути.
    
    Для PDF автоматически определяет наличие текстового слоя:
    - Если fast возвращает < 100 символов, повторяет с hi_res (OCR)
    
    Args:
        http_timeout: Таймаут HTTP-запроса в секундах (read). Должен быть строго меньше soft_time_limit задачи.
    """
    start_time = time.time()
    api_url = os.getenv('UNSTRUCTURED_API_URL', 'http://unstructured-api:8000').rstrip('/')

    _rewind_stream (file_obj )
    
    # Определяем оптимальную стратегию на основе типа файла
    force_strategy = os.getenv('DOCUMENT_PARSE_STRATEGY', 'auto')
    strategy = _detect_strategy(filename, force_strategy=force_strategy)
    
    safe_name = Path(filename).name if filename else 'document.bin'
    detected_mime, _ = mimetypes.guess_type(safe_name)
    file_mime = detected_mime or 'application/octet-stream'
    files = {
        'files': (safe_name, file_obj, file_mime)
    }
    files_to_skip = [] if strategy == 'hi_res' else ['pdf', 'jpg', 'png']
    data = [
        ('strategy', strategy),
        ('languages', _lang_to_api_format(lang)),
        ('coordinates', 'false'),
        ('include_page_breaks', 'false'),
        ('encoding', 'utf-8'),
        *[('skip_infer_table_types', t) for t in files_to_skip],
    ]

    try:
        with requests.Session() as session:
            logger.info("Отправка '%s' (strategy=%s)", filename, strategy)
            response = session.post(
                f"{api_url}/general/v0/general",
                files=files,
                data=data,
                timeout=(10, http_timeout)
            )
            logger.info("Ответ: %s", response.status_code)
            response.raise_for_status()

            elements = response.json()
            text = "\n\n".join(
                elem.get('text', '') for elem in elements
                if elem.get('text')
            )

            # Если fast вернул мало текста для PDF — возможно, это скан без текстового слоя
            is_pdf = filename.lower().endswith('.pdf')
            min_chars_threshold = int(os.getenv('DOCUMENT_MIN_CHARS_THRESHOLD', '100'))

            if strategy == 'fast' and is_pdf and len(text) < min_chars_threshold:
                logger.warning(
                    "PDF '%s' содержит только %d символов, повторяю с hi_res",
                    filename, len(text)
                )
                # Перематываем поток и повторяем запрос с hi_res
                _rewind_stream(file_obj)
                # Пересобираем data без skip_infer_table_types для hi_res
                data = [
                    ('strategy', 'hi_res'),
                    ('languages', _lang_to_api_format(lang)),
                    ('coordinates', 'false'),
                    ('include_page_breaks', 'false'),
                    ('encoding', 'utf-8'),
                ]
                response = session.post(
                    f"{api_url}/general/v0/general",
                    files={'files': (safe_name, file_obj, 'application/octet-stream')},
                    data=data,
                    timeout=(10, http_timeout)
                )
                response.raise_for_status()
                elements = response.json()
                text = "\n\n".join(
                    elem.get('text', '') for elem in elements
                    if elem.get('text')
                )
                strategy = 'hi_res'  # Обновляем для метаданных
                logger.info("После hi_res: %d символов", len(text))

            duration = time.time() - start_time
            metadata = {
                "strategy": strategy,
                "element_count": len(elements),
                "text_length": len(text),
                "duration_seconds": round(duration, 2),
                "lang": lang,
                "api_url": api_url,
            }

            logger.info("Успешно: %d символов за %.2fs", len(text), duration)
            return text, metadata

    except requests .Timeout as exc :
        logger .error ("Таймаут запроса: %s",exc )
        raise Exception ("Таймаут обработки документа")from exc 
    except requests .RequestException as exc :
        logger .error ("HTTP ошибка: %s",exc )
        raise Exception (f"Ошибка подключения к Unstructured API: {exc}")from exc 
    except ValueError as exc :
        logger .error ("Ошибка парсинга JSON ответа: %s",exc )
        raise Exception ("Некорректный ответ от Unstructured API")from exc 
    except Exception as exc :
        logger .error ("Сбой обработки '%s': %s",filename ,exc )
        raise Exception (f"Ошибка парсинга документа: {exc}")from exc 


def process_document (document :UploadedDocument ,lang :str ='rus+eng')->bool :
    """Обработать документ, читая его напрямую из storage."""
    try :
        document .mark_processing ()

        if not document .file :
            raise ValueError ("Файл недоступен")

        document .file .open ('rb')
        try :
            text ,metadata =parse_document (document .file ,document .file .name ,lang )
        finally :
            document .file .close ()

        document .mark_completed (
        extracted_text =text ,
        pages_count =metadata .get ('element_count',0 ),
        processing_time =metadata .get ('duration_seconds',0.0 )
        )
        logger .info (
        "Документ %s успешно обработан (%d символов)",
        document .id ,metadata .get ('text_length',0 )
        )
        return True 

    except Exception as exc :
        error_msg =f"Ошибка обработки: {exc}"
        document .mark_failed (error_msg )
        logger .error ("Ошибка обработки документа %s: %s",document .id ,exc )
        return False 
