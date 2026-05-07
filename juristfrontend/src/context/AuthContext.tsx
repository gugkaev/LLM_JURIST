'use client';

import React, { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import { User, UserLogin, UserRegisterForm } from '@/types/auth.types';
import authService from '@/services/auth.service';
import { getToken, getRefreshToken } from '@/utils/token.utils';
import { handleApiError } from '@/utils/error.utils';
import { useRouter } from 'next/navigation';

interface AuthContextType {
    user: User | null;
    isLoading: boolean;
    error: string | null;
    userEmail: string | null;
    login: (credentials: UserLogin) => Promise<void>;
    register: (userData: UserRegisterForm) => Promise<void>;
    verifyCode: (code: string) => Promise<void>;
    resendCode: () => Promise<void>;
    logout: () => void;
    clearError: () => void;
    refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
    const [user, setUser] = useState<User | null>(null);
    const [isLoading, setIsLoading] = useState<boolean>(true);
    const [error, setError] = useState<string | null>(null);
    const [userEmail, setUserEmail] = useState<string | null>(null);
    const router = useRouter();

    const refreshUser = async () => {
        try {
            const userData = await authService.getCurrentUser();
            setUser(userData);
        } catch (err) {
            console.error('Failed to refresh user:', err);
        }
    };

    useEffect(() => {
        const checkAuth = async () => {
            setIsLoading(true);
            const accessToken = getToken();
            const refreshToken = getRefreshToken();
            
            // Если есть refresh_token но нет access_token - обновляем
            if (!accessToken && refreshToken) {
                try {
                    await authService.refreshToken();
                } catch {
                    authService.logout();
                    setIsLoading(false);
                    return;
                }
            }
            
            // Если есть access токен (или мы его только что обновили) - загружаем данные пользователя
            // Проверяем снова getToken, так как refreshToken мог обновить его
            const currentToken = getToken();
            if (currentToken) {
                try {
                    const userData = await authService.getCurrentUser();
                    setUser(userData);
                } catch (err) {
                    console.error('Error loading user:', err);
                    // Если ошибка 401 - токен невалидный, выходим
                    if (err && typeof err === 'object' && 'status_code' in err && err.status_code === 401) {
                        authService.logout();
                    }
                }
            }
            setIsLoading(false);
        };
        checkAuth();
    }, []); // router стабилен — зависимость не нужна

    const login = async (credentials: UserLogin) => {
        try {
            setIsLoading(true);
            setError(null);
            
            await authService.login(credentials);
            
            // Получаем информацию о пользователе после логина
            try {
                const userData = await authService.getCurrentUser();
                setUser(userData);
            } catch {
                // Игнорируем ошибку, пользователь уже авторизован
            }
            
            // Очищаем ошибку перед редиректом
            setError(null);
            router.push('/chat');
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
            throw err;
        } finally {
            setIsLoading(false);
        }
    };

    // Функция регистрации (теперь только отправляет код на почту)
    const register = async (userData: UserRegisterForm) => {
        try {
            setIsLoading(true);
            setError(null);
            
            // Удаляем passwordConfirm перед отправкой на API
            // eslint-disable-next-line @typescript-eslint/no-unused-vars
            const { passwordConfirm: _, ...registerData } = userData;
            
            await authService.register(registerData);
            
            // Сохраняем email для отображения на странице верификации
            setUserEmail(userData.email);
            
            // Очищаем ошибку перед редиректом
            setError(null);
            router.push('/verify-email');
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
        } finally {
            setIsLoading(false);
        }
    };

    // Функция верификации кода
    const verifyCode = async (code: string) => {
        try {
            setIsLoading(true);
            setError(null);
            
            if (!userEmail) {
                setError('Email не найден. Пожалуйста, зарегистрируйтесь снова.');
                throw {
                    status_code: 400,
                    detail: 'Email не найден. Пожалуйста, зарегистрируйтесь снова.',
                };
            }
            
            // Верифицируем email с кодом
            const response = await authService.verifyEmailCode(userEmail, code);
            
            // Очищаем ошибку перед редиректом
            setError(null);
            
            // Если API вернул токены - загружаем данные пользователя
            if (response.access_token && response.refresh_token) {
                try {
                    const userData = await authService.getCurrentUser();
                    setUser(userData);
                } catch {
                    // Игнорируем ошибку, пользователь уже авторизован
                }
                // редирект не делаем — пользователь сам нажмёт кнопку в VerifyCard
            }
            // если токены не вернулись — статус 'success' всё равно покажет кнопку
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
            throw err; // Пробрасываем ошибку для обработки в компоненте
        } finally {
            setIsLoading(false);
        }
    };

    // Повторная отправка кода верификации
    const resendCode = async () => {
        try {
            setIsLoading(true);
            setError(null);
            if (!userEmail) {
                setError('Email не найден. Пожалуйста, зарегистрируйтесь снова.');
                throw new Error('Email не найден');
            }
            await authService.resendVerificationCode(userEmail);
        } catch (err) {
            const errorMessage = handleApiError(err);
            setError(errorMessage);
            throw err;
        } finally {
            setIsLoading(false);
        }
    };

    // Функция выхода
    const logout = () => {
        try {
            authService.logout();
            setUser(null);
            setUserEmail(null);
            setError(null);
            router.push('/login');
        } catch {
            // Все равно очищаем данные пользователя и перенаправляем
            setUser(null);
            setUserEmail(null);
            setError(null);
            router.push('/login');
        }
    };

    const clearError = () => {
        setError(null);
    };

    const value: AuthContextType = {
        user,
        isLoading,
        error,
        userEmail,
        login,
        register,
        verifyCode,
        resendCode,
        logout,
        clearError,
        refreshUser,
    };

    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => {
    const context = useContext(AuthContext);
    if (context === undefined) {
        throw new Error('useAuth должен использоваться внутри AuthProvider');
    }
    return context;
};

