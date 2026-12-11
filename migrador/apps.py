"""Configuración de la aplicación Django `migrador` (incluye SQLite WAL para concurrencia)."""

from django.apps import AppConfig
from django.db.backends.signals import connection_created


def _habilitar_sqlite_wal(sender, connection, **kwargs):
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")


class MigradorConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "migrador"
    verbose_name = "Orquestador de Persistencia Políglota"

    def ready(self) -> None:
        connection_created.connect(_habilitar_sqlite_wal, dispatch_uid="migrador_sqlite_wal")
