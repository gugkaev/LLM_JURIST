"""Сервис для работы с AI API"""

import httpx 
import os 
import time 
import logging 
from typing import Optional ,List ,Dict 
from threading import Semaphore 

logger =logging .getLogger ('apps.ai')


class AIAPIError (Exception ):
    """Ошибки взаимодействия с внешним AI API."""
    pass 


class AIService :
    """Сервис для взаимодействия с внешним AI API"""

    def __init__ (self ):
        self .base_url =os .getenv ("AI_API_URL","http://kurbanthedeveloper.ru:3000")
        self ._semaphore =Semaphore (3 )

    def generate_response (
    self ,
    prompt :str ,
    max_tokens :int =4000 ,
    temperature :float =0.7 
    )->Optional [str ]:
        with self ._semaphore :
            url =f"{self.base_url}/api/v1/generate"
            data ={
            "prompt":prompt ,
            "max_new_tokens":max_tokens ,
            "temperature":temperature 
            }

            try :
                timeout =httpx .Timeout (
                connect =30.0 ,
                read =90.0 ,
                write =30.0 ,
                pool =30.0 
                )

                with httpx .Client (timeout =timeout )as client :
                    response =client .post (url ,json =data )
                    response .raise_for_status ()
                    result =response .json ()

                if isinstance (result ,dict ):
                    generated_text =result .get ('generated_text')

                    if not generated_text :
                        generated_text =result .get ('text')

                    if not generated_text and isinstance (result .get ('choices'),list ):
                        choice =result ['choices'][0 ]if result ['choices']else None 
                        if isinstance (choice ,dict ):
                            generated_text =choice .get ('text')or choice .get ('message')

                    if not generated_text and isinstance (result .get ('data'),list ):
                        data_item =result ['data'][0 ]if result ['data']else None 
                        if isinstance (data_item ,dict ):
                            generated_text =data_item .get ('text')or data_item .get ('generated_text')

                    if generated_text :
                        return generated_text 
                    else :
                        raise AIAPIError ("AI response missing generated text")
                elif isinstance (result ,str ):
                    return result 
                else :
                    raise AIAPIError (f"Unexpected AI response format: {type(result)}")

            except httpx .HTTPStatusError as e :
                logger .error (f"HTTP error {e.response.status_code}: {e}")
                raise AIAPIError (f"AI HTTP error: {e}")from e 
            except httpx .RequestError as e :
                logger .error (f"Request error: {e}")
                raise AIAPIError (f"AI request error: {e}")from e 
            except Exception as e :
                logger .error (f"Unexpected error: {e}",exc_info =True )
                raise AIAPIError (f"Unexpected AI service error: {e}")from e 

    def create_legal_prompt (self ,user_message :str ,context :str ="")->str :
        system_prompt ="""Ты - опытный юрист-консультант. Твоя задача - помочь пользователю с анализом юридических документов и ответами на правовые вопросы.

Принципы работы:
1. Давай точные и обоснованные ответы
2. Ссылайся на конкретные статьи законов, если знаешь их
3. Указывай на возможные риски и рекомендации
4. Если не уверен в ответе, честно говори об этом
5. Структурируй ответ: основные моменты, риски, рекомендации

"""

        if context :
            prompt =f"{system_prompt}\n\nКонтекст:\n{context}\n\nВопрос пользователя: {user_message}\n\nОтвет:"
        else :
            prompt =f"{system_prompt}\n\nВопрос пользователя: {user_message}\n\nОтвет:"


        return prompt 

    def generate_chat_response (
    self ,
    messages :List [Dict [str ,str ]],
    max_tokens :int =4000 ,
    temperature :float =0.7 
    )->Optional [str ]:

        context_parts =[]
        for msg in messages [:-1 ]:
            role ="Пользователь"if msg ['role']=='user'else "Ассистент"
            context_parts .append (f"{role}: {msg['content']}")

        context ="\n\n".join (context_parts )if context_parts else ""


        current_message =messages [-1 ]['content']if messages else ""


        prompt =self .create_legal_prompt (current_message ,context )
        return self .generate_response (prompt ,max_tokens ,temperature )

    def interact (
    self ,
    session_id :str ,
    message :str ,
    chat_history :List [Dict [str ,str ]],
    attached_documents :Optional [List [str ]]=None ,
    interact_type :str ='analysis',
    max_tokens :int =2000 ,
    )->Dict :
        """Единая точка диалога с AI через POST /interact.

        Возвращает сырой ответ API:
          {type: "clarification", clarification: {questions: [...]}, answer: null}
        или
          {type: "answer", clarification: null, answer: {answer: str, sources: [...]}}
        """
        with self ._semaphore :
            url =f"{self.base_url}/interact"
            data ={
            "session_id":session_id ,
            "message":message ,
            "chat_history":chat_history ,
            "attached_documents":attached_documents or [],
            "interact_type":interact_type ,
            "max_tokens":max_tokens ,
            }

            try :
                timeout =httpx .Timeout (
                connect =30.0 ,
                read =90.0 ,
                write =30.0 ,
                pool =30.0 
                )

                with httpx .Client (timeout =timeout )as client :
                    response =client .post (url ,json =data )
                    response .raise_for_status ()
                    return response .json ()

            except httpx .HTTPStatusError as e :
                logger .error (f"HTTP error {e.response.status_code}: {e}")
                raise AIAPIError (f"AI HTTP error: {e}")from e 
            except httpx .RequestError as e :
                logger .error (f"Request error: {e}")
                raise AIAPIError (f"AI request error: {e}")from e 
            except Exception as e :
                logger .error (f"Unexpected error: {e}",exc_info =True )
                raise AIAPIError (f"Unexpected AI service error: {e}")from e 



ai_service =AIService ()
