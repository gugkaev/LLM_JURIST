'use client'
import { createContext, useContext, useState, ReactNode, useCallback, useEffect, useRef } from 'react';
import chatService from '@/services/chat.service';
import websocketService from '@/services/websocket.service';
import { Chat, ChatWithMessages, Message, InteractType } from '@/types/chat.types';
import { handleApiError } from '@/utils/error.utils';

interface ChatContextType {
    chats: Chat[];
    currentChat: ChatWithMessages | null;
    isLoading: boolean;
    isSending: boolean;
    isParsing: boolean;
    isLoadingMore: boolean;
    hasMoreMessages: boolean;
    isSendingInChat: (chatId: number) => boolean;
    error: string | null;
    createNewChat: (title: string) => Promise<Chat | null>;
    loadChats: () => Promise<void>;
    selectChat: (chatId: number) => Promise<void>;
    deleteChat: (chatId: number) => Promise<void>;
    pinChat: (chatId: number) => Promise<void>;
    sendMessage: (content: string, files?: File[], preUploadedDocIds?: number[]) => Promise<void>;
    regenerateAiResponse: (messageId?: number) => Promise<void>;
    loadMoreMessages: () => Promise<void>;
    interactType: InteractType;
    setInteractType: (type: InteractType) => void;
    parsePdf: (file: File) => Promise<string | null>;
    setCurrentChat: (chat: ChatWithMessages | null) => void;
    clearError: () => void;
}

const ChatContext = createContext<ChatContextType | undefined>(undefined);

export const ChatProvider = ({ children }: { children: ReactNode }) => {
    const [chats, setChats] = useState<Chat[]>([]);
    const [currentChat, setCurrentChat] = useState<ChatWithMessages | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [isSending, setIsSending] = useState(false);
    const [isParsing, setIsParsing] = useState(false);
    const [isLoadingMore, setIsLoadingMore] = useState(false);
    const [hasMoreMessages, setHasMoreMessages] = useState(false);
    const [sendingChats, setSendingChats] = useState<Set<number>>(new Set());
    const [processedAttachments, setProcessedAttachments] = useState<Set<number>>(new Set());
    const [error, setError] = useState<string | null>(null);
    const [interactType, setInteractType] = useState<InteractType>('analysis');

    // Ref для WS-обработчиков (избегаем stale closure)
    const interactTypeRef = useRef<InteractType>('analysis');
    useEffect(() => { interactTypeRef.current = interactType; }, [interactType]);

    // Актуальная ссылка на currentChat для WS-обработчиков (избегаем stale closure)
    const currentChatRef = useRef(currentChat);
    useEffect(() => {
        currentChatRef.current = currentChat;
    }, [currentChat]);

    // Таймер fallback-ошибки: если AI не ответил за 120с — показываем ошибку
    const aiTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    const startAiTimeout = (chatId: number) => {
        if (aiTimeoutRef.current) clearTimeout(aiTimeoutRef.current);
        aiTimeoutRef.current = setTimeout(() => {
            const chat = currentChatRef.current;
            if (chat?.id === chatId) {
                setError('ИИ сервис не ответил вовремя. Попробуйте позже.');
                setIsSending(false);
                markChatSending(chatId, false);
            }
            aiTimeoutRef.current = null;
        }, 120_000);
    };

    const clearAiTimeout = () => {
        if (aiTimeoutRef.current) {
            clearTimeout(aiTimeoutRef.current);
            aiTimeoutRef.current = null;
        }
    };

    // Очищаем processedAttachments при смене чата (защита от утечки памяти)
    useEffect(() => {
        setProcessedAttachments(new Set());
    }, [currentChat?.id]);

    const isSendingInChat = (chatId: number) => sendingChats.has(chatId);

    const markChatSending = (chatId: number, sending: boolean) => {
        setSendingChats(prev => {
            const newSet = new Set(prev);
            if (sending) {
                newSet.add(chatId);
            } else {
                newSet.delete(chatId);
            }
            return newSet;
        });
    };

    // Загрузить список чатов
    const loadChats = useCallback(async () => {
        try {
            setIsLoading(true);
            const chatsList = await chatService.getChats();
            setChats(chatsList);
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
        } finally {
            setIsLoading(false);
        }
    }, []);

    // Создать новый чат (локально, без запроса к API)
    const createNewChat = async (_title: string): Promise<Chat | null> => {
        // Сбрасываем текущий чат, подготавливая интерфейс для нового диалога
        setCurrentChat(null);
        return null;
    };

    // Выбрать чат
    const selectChat = async (chatId: number) => {
        try {
            setIsLoading(true);
            const chat = await chatService.getChat(chatId);
            setCurrentChat(chat);
            setHasMoreMessages(chat.has_more_messages ?? false);
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
        } finally {
            setIsLoading(false);
        }
    };

    // Удалить чат
    const deleteChat = async (chatId: number) => {
        try {
            setIsLoading(true);
            await chatService.deleteChat(chatId);
            setChats(prev => prev.filter(chat => chat.id !== chatId));
            
            // Если удалили текущий чат, сбрасываем его
            if (currentChat?.id === chatId) {
                setCurrentChat(null);
            }
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
        } finally {
            setIsLoading(false);
        }
    };

    // Закрепить / открепить чат (toggle)
    const pinChat = async (chatId: number) => {
        try {
            const updated = await chatService.pinChat(chatId);
            setChats(prev => {
                const next = prev.map(c => c.id === chatId ? { ...c, is_pinned: updated.is_pinned } : c);
                // Сортируем: закреплённые первыми
                return [...next].sort((a, b) => {
                    if (a.is_pinned === b.is_pinned) return 0;
                    return a.is_pinned ? -1 : 1;
                });
            });
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
        }
    };

    // Отправить сообщение
    const sendMessage = async (content: string, files?: File[], preUploadedDocIds?: number[]) => {
        let targetChatId = currentChat?.id;
        let hasAttachments = false;
        let tempUserMessage: Message | null = null;

        try {
            setIsSending(true);
            setError(null);

            // Если нет активного чата, создаем его
            if (!targetChatId) {
                // Генерируем название чата из первых слов сообщения (до 30 символов)
                let title = content.trim();
                if (title) {
                    title = title.split(' ').slice(0, 5).join(' ').substring(0, 30) + (title.length > 30 ? '...' : '');
                } else {
                    title = 'Новый чат';
                }

                const newChat = await chatService.createChat(title);
                
                if (!newChat?.id) {
                    throw new Error('Не удалось создать чат');
                }
                
                targetChatId = newChat.id;
                
                // Добавляем новый чат в список
                setChats(prev => [newChat, ...prev]);
                
                // Загружаем этот чат как текущий
                const fullChat = await chatService.getChat(targetChatId);
                setCurrentChat(fullChat);
            }

            // Добавляем оптимистичное сообщение пользователя
            tempUserMessage = {
                id: Date.now(),
                content,
                role: 'user',
                sender: 0,
                sender_name: 'Вы',
                created_at: new Date().toISOString(),
                attachments: files ? files.map((f, index) => ({
                    id: Date.now() + index,
                    file_name: f.name,
                    file_path: '',
                    file_url: '',
                    file_size: f.size,
                    file_size_display: `${(f.size / 1024).toFixed(2)} KB`,
                    mime_type: f.type,
                    uploaded_at: new Date().toISOString(),
                    has_extracted_text: false
                })) : [],
            };
            
            setCurrentChat(prev => {
                if (!prev || prev.id !== targetChatId || !tempUserMessage) return prev;
                return {
                    ...prev,
                    messages: [...(prev.messages || []), tempUserMessage]
                };
            });
            
            // Отправляем сообщение на сервер
            const sentMessage = await chatService.sendMessage(targetChatId, content, files, preUploadedDocIds);

            // Обновляем сообщение реальными данными от сервера (включая ID и URL файлов)
            const tempId = tempUserMessage!.id;
            setCurrentChat(prev => {
                if (!prev || prev.id !== targetChatId) return prev;
                return {
                    ...prev,
                    messages: prev.messages.map(m => m.id === tempId ? sentMessage : m)
                };
            });

            // Сохраняем chatId для использования в колбэках (чтобы TypeScript знал что это number)
            const finalChatId = targetChatId;
            markChatSending(finalChatId, true);
            hasAttachments = sentMessage.attachments && sentMessage.attachments.length > 0;

            // Генерируем ответ ИИ
            // Теперь задача поставляется в Celery, ответ придёт через WS chat.message
            if (!hasAttachments) {
                chatService.generateAiResponse(finalChatId, undefined, interactType)
                    .then(() => {
                        startAiTimeout(finalChatId);
                    })
                    .catch(aiErr => {
                        console.warn('Ошибка при постановке AI-задачи:', aiErr);
                        const msg = aiErr?.detail || 'ИИ сервис временно недоступен. Попробуйте позже.';
                        setError(msg);
                        setIsSending(false);
                        markChatSending(finalChatId, false);
                    });
                // isSending сбрасывается методом chat.message через WS
            } else {
                // Устанавливаем флаг парсинга и НЕ сбрасываем isSending
                setIsParsing(true);
            }

            // Обновляем список чатов (для обновления last_message_at)
            loadChats();

        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
            setIsSending(false);
            if (targetChatId) markChatSending(targetChatId, false);
            
            // Удаляем оптимистичное сообщение при ошибке отправки
            // (только если чат уже существовал, если мы его только создали - он останется пустым)
            if (targetChatId && tempUserMessage) {
                 setCurrentChat(prev => {
                    if (!prev || prev.id !== targetChatId) return prev;
                    return {
                        ...prev,
                        messages: prev.messages?.filter(m => m.id !== tempUserMessage!.id) || []
                    };
                });
            }
        } finally {
            // isSending сбрасывается в .then()/.catch() generateAiResponse или при ошибке отправки
            // Здесь сбрасываем только если произошла ошибка (catch выше сбросит вручную)
            // При парсинге файлов сбрасывается через WebSocket attachment.processed
        }
    };

    // Регенерация ответа ИИ (пункт 2: по ID сообщения)
    const regenerateAiResponse = async (messageId?: number) => {
        if (!currentChat?.id) return;
        const chatId = currentChat.id;
        try {
            setIsSending(true);
            markChatSending(chatId, true);
            setError(null);
            await chatService.generateAiResponse(chatId, messageId, interactType);
            startAiTimeout(chatId);
            // Ответ придёт через WS chat.message
        } catch (err) {
            console.warn('Ошибка при регенерации ответа ИИ:', err);
            setError('ИИ сервис временно недоступен');
            setIsSending(false);
            markChatSending(chatId, false);
        }
    };

    // Загрузить более ранние сообщения (пункт 11)
    const loadMoreMessages = async () => {
        if (!currentChat?.id || isLoadingMore) return;
        const oldestId = currentChat.messages[0]?.id;
        if (!oldestId) return;
        try {
            setIsLoadingMore(true);
            const result = await chatService.loadMoreMessages(currentChat.id, oldestId);
            setCurrentChat(prev => {
                if (!prev) return prev;
                const existingIds = new Set(prev.messages.map(m => m.id));
                const newMsgs = result.messages.filter(m => !existingIds.has(m.id));
                return { ...prev, messages: [...newMsgs, ...prev.messages] };
            });
            setHasMoreMessages(result.has_more);
        } catch (err) {
            console.error('Ошибка загрузки старых сообщений:', err);
        } finally {
            setIsLoadingMore(false);
        }
    };

    // Парсинг PDF
    const parsePdf = async (file: File): Promise<string | null> => {
        try {
            setIsLoading(true);
            const result = await chatService.parsePdf(file);
            return result.text || null;
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
            return null;
        } finally {
            setIsLoading(false);
        }
    };

    const clearError = () => setError(null);

    // WebSocket подключаем один раз при монтировании
    useEffect(() => {
        websocketService.connect().catch(err => {
            console.error('Ошибка подключения WebSocket:', err);
        });
        return () => {
            websocketService.disconnect();
        };
    }, []); // пустые зависимости — подключаемся только один раз

    // Обработчики WebSocket обновляем при смене чата
    useEffect(() => {

        // Подписываемся на уведомления о новых сообщениях
        const unsubscribeChatMessage = websocketService.on('chat.message', (data) => {
            const { message } = data;
            const chat = currentChatRef.current;

            // Если сообщение относится к текущему открытому чату - добавляем его
            if (chat && message.chat_id === chat.id) {
                setCurrentChat(prev => {
                    if (!prev || prev.id !== message.chat_id) return prev;

                    // При регенерации — удаляем старое сообщение по old_message_id
                    let updatedMessages = prev.messages;
                    if (message.old_message_id) {
                        updatedMessages = updatedMessages.filter(m => m.id !== message.old_message_id);
                    }

                    // Проверяем, нет ли уже такого сообщения (избегаем дубликатов)
                    const messageExists = updatedMessages.some(m => m.id === message.id);
                    if (messageExists) return prev;

                    // Добавляем новое сообщение
                    return {
                        ...prev,
                        messages: [...updatedMessages, {
                            id: message.id,
                            content: message.content,
                            role: message.role,
                            sender: message.sender,
                            sender_name: message.sender ? 'Вы' : 'AI Ассистент',
                            created_at: message.created_at,
                            attachments: []
                        }]
                    };
                });

                // Останавливаем индикатор отправки, если это AI ответ
                if (message.role === 'assistant') {
                    clearAiTimeout();
                    setIsSending(false);
                    markChatSending(message.chat_id, false);
                }
            }
            // Обновляем список чатов для отражения нового сообщения
            loadChats();
        });

        // Подписываемся на ошибки AI (пункт 1: Celery задача упала)
        const unsubscribeAiError = websocketService.on('chat.ai_error', (data) => {
            const chat = currentChatRef.current;
            if (chat && data.chat_id === chat.id) {
                clearAiTimeout();
                setError(data.error || 'Ошибка генерации ответа AI');
                setIsSending(false);
                markChatSending(data.chat_id, false);
                setIsParsing(false);
            }
        });

        // Подписываемся на уведомления о завершении парсинга вложений
        const unsubscribeAttachment = websocketService.on('attachment.processed', (data) => {
            const { chat_id, status, attachment_id } = data;
            const chat = currentChatRef.current;
            
            // Проверяем что это вложение еще не обработано
            if (processedAttachments.has(attachment_id)) {
                return;
            }
            
            // Помечаем вложение как обработанное
            setProcessedAttachments(prev => new Set([...prev, attachment_id]));
            
            // Парсинг завершён (успешно ИЛИ пустой результат) — генерируем ответ ИИ
            if ((status === 'completed' || status === 'empty') && chat && chat_id === chat.id) {
                setIsParsing(false);
                setIsSending(true);
                markChatSending(chat_id, true);
                chatService.generateAiResponse(chat_id, undefined, interactTypeRef.current)
                    .then(() => startAiTimeout(chat_id))
                    .catch(aiErr => {
                        console.warn('Ошибка при генерации ответа ИИ после парсинга:', aiErr);
                        setIsSending(false);
                        markChatSending(chat_id, false);
                        setIsParsing(false);
                    });
            } else if (status === 'completed' || status === 'empty') {
                // Парсинг завершён но это не текущий чат — просто сбрасываем isParsing
                setIsParsing(false);
            }

            // Обновляем чат чтобы показать обновленные вложения
            if (chat && chat_id === chat.id) {
                chatService.getChat(chat_id).then(updatedChat => {
                    setCurrentChat(updatedChat);
                }).catch(err => {
                    console.error('Ошибка обновления чата после парсинга:', err);
                });
            }
        });

        return () => {
            unsubscribeChatMessage();
            unsubscribeAiError();
            unsubscribeAttachment();
        };
    }, [currentChat?.id, loadChats]);

    const value: ChatContextType = {
        chats,
        currentChat,
        isLoading,
        isSending,
        isParsing,
        isLoadingMore,
        hasMoreMessages,
        isSendingInChat,
        error,
        createNewChat,
        loadChats,
        selectChat,
        deleteChat,
        pinChat,
        sendMessage,
        regenerateAiResponse,
        loadMoreMessages,
        interactType,
        setInteractType,
        parsePdf,
        setCurrentChat,
        clearError,
    };

    return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
};

export const useChat = () => {
    const context = useContext(ChatContext);
    if (context === undefined) {
        throw new Error('useChat must be used within a ChatProvider');
    }
    return context;
};

