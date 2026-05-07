"""Serializers для проектов"""

from rest_framework import serializers 
from .models import Project ,ProjectDocument 


class ProjectDocumentSerializer (serializers .ModelSerializer ):
    """Сериализатор для документов проекта"""
    file_size_display =serializers .CharField (source ='get_file_size_display',read_only =True )
    has_extracted_text =serializers .SerializerMethodField ()

    class Meta :
        model =ProjectDocument 
        fields =[
        'id','file_name','file_path','file_size','file_size_display',
        'mime_type','uploaded_at','has_extracted_text',
        'pages_count','processing_time'
        ]
        read_only_fields =['id','uploaded_at','file_path']

    def get_has_extracted_text (self ,obj )->bool :
        """Индикатор что из файла был извлечен текст"""
        return bool (obj .extracted_text )


class ProjectSerializer (serializers .ModelSerializer ):
    """Сериализатор для проектов"""
    documents =ProjectDocumentSerializer (many =True ,read_only =True )
    chats_count =serializers .SerializerMethodField ()
    documents_count =serializers .SerializerMethodField ()
    owner_name =serializers .CharField (source ='owner.username',read_only =True )

    class Meta :
        model =Project 
        fields =[
        'id','name','description','owner','owner_name',
        'created_at','updated_at',
        'documents','chats_count','documents_count'
        ]
        read_only_fields =['id','owner','created_at','updated_at']

    def get_chats_count (self ,obj )->int :
        """Количество чатов в проекте"""
        return obj .chats .count ()

    def get_documents_count (self ,obj )->int :
        """Количество документов в проекте"""
        return obj .documents .count ()


class ProjectCreateSerializer (serializers .ModelSerializer ):
    """Сериализатор для создания проекта"""

    class Meta :
        model =Project 
        fields =['name','description']


class ProjectDocumentUploadSerializer (serializers .Serializer ):
    """Сериализатор для загрузки документа в проект"""
    file =serializers .FileField (required =True )

    def validate_file (self ,value ):
        """Валидация файла"""

        if value .size >100 *1024 *1024 :
            raise serializers .ValidationError ("Файл слишком большой. Максимум 100 МБ.")
        return value 
