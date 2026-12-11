"""Modelos ORM (MVC) para persistir ejecuciones, fases planificadas, auditoría y resultados."""

from __future__ import annotations

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.config import (
    DEFAULT_REGISTROS_POR_TABLA,
    MAX_REGISTROS_POR_TABLA,
    MIN_REGISTROS_POR_TABLA,
)


class PipelineRun(models.Model):
    """Representa una ejecución del pipeline multi-agente (con fases seleccionadas por el usuario)."""

    class Estado(models.TextChoices):
        IDLE = "idle", "En espera"
        RUNNING = "running", "En ejecución"
        COMPLETED = "completed", "Completado"
        ERROR = "error", "Error"

    nombre_script = models.CharField(max_length=255, default="script_manual.sql")
    sql_original = models.TextField()
    sql_corregido = models.TextField(blank=True, default="")
    registros_por_tabla = models.PositiveSmallIntegerField(
        default=DEFAULT_REGISTROS_POR_TABLA,
        validators=[
            MinValueValidator(MIN_REGISTROS_POR_TABLA),
            MaxValueValidator(MAX_REGISTROS_POR_TABLA),
        ],
    )
    dialecto = models.CharField(max_length=20, blank=True, default="")
    destino_sql = models.CharField(max_length=20, blank=True, default="")

    estado = models.CharField(
        max_length=20,
        choices=Estado.choices,
        default=Estado.IDLE,
    )
    fase_actual = models.PositiveSmallIntegerField(default=0)
    fase_actual_nombre = models.CharField(max_length=150, blank=True, default="")
    fases_planificadas = models.JSONField(default=list, blank=True)
    fases_completadas = models.JSONField(default=list, blank=True)

    logs = models.JSONField(default=list, blank=True)
    detalles_dialecto = models.JSONField(default=dict, blank=True)
    correccion_auditoria = models.JSONField(default=dict, blank=True)
    esquema = models.JSONField(default=dict, blank=True)
    consultas_usuario = models.JSONField(default=list, blank=True)
    conteos_sql = models.JSONField(default=dict, blank=True)
    datos_sql = models.JSONField(default=dict, blank=True)
    resultados_sql = models.JSONField(default=list, blank=True)
    consultas_efectivas = models.JSONField(default=list, blank=True)

    resultado_mongodb = models.JSONField(default=dict, blank=True)
    resultado_cassandra = models.JSONField(default=dict, blank=True)
    resultado_neo4j = models.JSONField(default=dict, blank=True)

    error_mensaje = models.TextField(blank=True, default="")
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-creado_en"]
        verbose_name = "Ejecución de Pipeline"
        verbose_name_plural = "Ejecuciones de Pipeline"

    def __str__(self) -> str:
        return f"Run #{self.pk} - {self.nombre_script} ({self.estado})"

    @property
    def total_fases_objetivo(self) -> int:
        plan = self.fases_planificadas or [1, 2, 3, 4, 5, 6]
        return max(1, len(set(plan)))

    @property
    def progreso_pct(self) -> int:
        total = self.total_fases_objetivo
        completadas = len(set(self.fases_completadas or []))
        if self.estado == self.Estado.COMPLETED and completadas >= total:
            return 100
        if self.estado == self.Estado.RUNNING:
            base = int((completadas / total) * 100)
            return min(95, max(base + 8, 5))
        return min(100, int((completadas / total) * 100))

    def to_summary(self) -> dict:
        return {
            "id": self.pk,
            "nombre_script": self.nombre_script,
            "dialecto": self.dialecto,
            "destino_sql": self.destino_sql,
            "registros_por_tabla": self.registros_por_tabla,
            "estado": self.estado,
            "fases_planificadas": sorted(set(self.fases_planificadas or [1, 2, 3, 4, 5, 6])),
            "fases_completadas": sorted(set(self.fases_completadas or [])),
            "progreso_pct": self.progreso_pct,
            "creado_en": self.creado_en.isoformat() if self.creado_en else "",
        }

    def to_dict(self) -> dict:
        return {
            "id": self.pk,
            "nombre_script": self.nombre_script,
            "sql_original": self.sql_original,
            "sql_corregido": self.sql_corregido,
            "registros_por_tabla": self.registros_por_tabla,
            "dialecto": self.dialecto,
            "destino_sql": self.destino_sql,
            "estado": self.estado,
            "fase_actual": self.fase_actual,
            "fase_actual_nombre": self.fase_actual_nombre,
            "fases_planificadas": sorted(set(self.fases_planificadas or [1, 2, 3, 4, 5, 6])),
            "fases_completadas": sorted(set(self.fases_completadas or [])),
            "progreso_pct": self.progreso_pct,
            "logs": self.logs or [],
            "detalles_dialecto": self.detalles_dialecto or {},
            "correccion_auditoria": self.correccion_auditoria or {},
            "esquema": self.esquema or {},
            "consultas_usuario": self.consultas_usuario or [],
            "conteos_sql": self.conteos_sql or {},
            "resultados_sql": self.resultados_sql or [],
            "consultas_efectivas": self.consultas_efectivas or [],
            "mongodb": self.resultado_mongodb or {},
            "cassandra": self.resultado_cassandra or {},
            "neo4j": self.resultado_neo4j or {},
            "error_mensaje": self.error_mensaje,
            "creado_en": self.creado_en.isoformat() if self.creado_en else "",
            "actualizado_en": self.actualizado_en.isoformat() if self.actualizado_en else "",
        }
