"""Serializers для Chat & Messages (портировано из backend/chat/serializers.py)"""

import os 
from rest_framework import serializers 
from .models import Chat ,Message ,MessageAttachment 


class MessageAttachmentSerializer (serializers .ModelSerializer ):
    """Сериализатор для прикрепленных файлов"""
    file_size_display =serializers .CharField (source ='get_file_size_display',read_only =True )
    file_url =serializers .SerializerMethodField ()
    has_extracted_text =serializers .SerializerMethodField ()

    def get_file_url (self ,obj )->str :
        """Возвращает защищённый URL до файла (/api/media/...)"""
        import posixpath
        path =getattr (obj ,'file_path',None )
        if not path :
            return None 
        # Возвращаем путь через защищённый эндпоинт (требует JWT).
        # Используем относительный URL чтобы избежать http/https mixed content.
        return '/api/media/' + path.lstrip('/')

    def get_has_extracted_text (self ,obj )->bool :
        """Индикатор что из файла был извлечен текст (для UI)"""
        return bool (obj .extracted_text )

    class Meta :
        model =MessageAttachment 
        fields =[
        'id','file_name','file_path','file_url','file_size','file_size_display',
        'mime_type','uploaded_at','has_extracted_text'
        ]
        read_only_fields =['id','file_size','uploaded_at','file_path']



class MessageSerializer (serializers .ModelSerializer ):
    """Сериализатор для сообщений"""
    attachments =MessageAttachmentSerializer (many =True ,read_only =True )
    sender_name =serializers .CharField (source ='sender.username',read_only =True )

    class Meta :
        model =Message 
        fields =[
        'id','content','role','sender','sender_name',
        'created_at','attachments'
        ]
        read_only_fields =['id','sender','created_at']


class MessageCreateSerializer (serializers .ModelSerializer ):
    """Сериализатор для создания сообщений"""

    class Meta :
        model =Message 
        fields =['content']

    def validate_content (self ,value ):
        """Валидация содержимого сообщения"""
        if not value or not value .strip ():
            raise serializers .ValidationError ("Сообщение не может быть пустым")
        return value .strip ()


class ChatCreateSerializer (serializers .ModelSerializer ):
    """Сериализатор для создания чатов"""
    class Meta :
        model =Chat 
        fields =['title']

    def validate_title (self ,value ):
        """Валидация названия чата"""
        if not value or not value .strip ():
            raise serializers .ValidationError ("Название чата не может быть пустым")
        return value .strip ()


class ChatSerializer (serializers .ModelSerializer ):
    """Сериализатор для чатов"""
    owner_name =serializers .CharField (source ='owner.username',read_only =True )
    messages_count =serializers .IntegerField (read_only =True )

    class Meta :
        model =Chat 
        fields =[
        'id','title','owner','owner_name',
        'created_at','updated_at','last_message_at','messages_count','is_pinned'
        ]
        read_only_fields =['id','owner','created_at','updated_at','last_message_at']


class ChatWithMessagesSerializer(ChatSerializer):
    """Сериализатор для чата с сообщениями (последние 50)"""
    messages = serializers.SerializerMethodField()
    has_more_messages = serializers.SerializerMethodField()

    _PAGE_SIZE = 50

    def get_messages(self, obj):
        msgs = list(obj.messages.order_by('-created_at')[:self._PAGE_SIZE])
        msgs.reverse()
        return MessageSerializer(msgs, many=True, context=self.context).data

    def get_has_more_messages(self, obj):
        return obj.messages.count() > self._PAGE_SIZE

    class Meta(ChatSerializer.Meta):
        fields = ChatSerializer.Meta.fields + ['messages', 'has_more_messages']


class SendMessageSerializer (serializers .Serializer ):
    """Сериализатор для отправки сообщения"""
    content =serializers .CharField (help_text ="Текст сообщения")
    files =serializers .ListField (
    child =serializers .FileField (),
    required =False ,
    help_text ="Прикрепленные файлы"
    )
