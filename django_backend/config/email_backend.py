"""SMTP backend принудительно использующий IPv4."""
import socket
from django.core.mail.backends.smtp import EmailBackend


class IPv4SMTPEmailBackend(EmailBackend):
    """
    Стандартный Django SMTP backend с принудительным использованием IPv4.
    Нужен на VPS где Docker-сеть направляет DNS-резолюцию через IPv6,
    но провайдер блокирует исходящий IPv6-трафик на SMTP-порты.
    """

    def open(self):
        # Резолвим хост явно через IPv4 перед подключением
        if not self.host:
            return False
        try:
            # Получаем IPv4-адрес
            infos = socket.getaddrinfo(
                self.host, self.port,
                socket.AF_INET,       # только IPv4
                socket.SOCK_STREAM,
            )
            if infos:
                # Подменяем хост на конкретный IPv4 адрес
                self.host = infos[0][4][0]
        except socket.gaierror:
            pass  # если резолюция не удалась — пусть стандартный код выдаст ошибку
        return super().open()
