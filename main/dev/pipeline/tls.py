"""Проверка HTTPS через системное хранилище сертификатов."""
import ssl
import sys


def https_context() -> ssl.SSLContext:
    if sys.platform != "win32":
        return ssl.create_default_context()
    try:
        import truststore
    except ImportError:
        # Отдельный запуск парсера до установки зависимостей проекта.
        try:
            from pip._vendor import truststore
        except ImportError:
            return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
