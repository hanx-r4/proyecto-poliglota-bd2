"""Registro en el panel de administración de Django."""

from django.contrib import admin

from migrador.models import PipelineRun


@admin.register(PipelineRun)
class PipelineRunAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "nombre_script",
        "dialecto",
        "registros_por_tabla",
        "estado",
        "fase_actual",
        "creado_en",
    )
    list_filter = ("estado", "dialecto")
    search_fields = ("nombre_script", "sql_original")
    readonly_fields = ("creado_en", "actualizado_en")
