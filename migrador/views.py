"""Controladores / Vistas Django (HTML y API JSON) para la aplicación políglota."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST

from core.config import (
    DEFAULT_REGISTROS_POR_TABLA,
    MAX_REGISTROS_POR_TABLA,
    MIN_REGISTROS_POR_TABLA,
    NEO4J_URI,
)
from core.db.health import verificar_estado_servicios
from core.sql_utils import detectar_lenguaje
from migrador.models import PipelineRun
from migrador.services import (
    iniciar_fase_individual,
    iniciar_pipeline_completo,
    leer_script_ejemplo,
    listar_scripts_ejemplos,
)

_EXT_POR_LENGUAJE = {
    "mysql": ".sql",
    "postgres": ".sql",
    "mongodb": ".js",
    "cassandra": ".cql",
    "neo4j": ".cypher",
}

_TARGET_SCRIPT_MAP = {
    "mongodb": ("resultado_mongodb", ".js"),
    "cassandra": ("resultado_cassandra", ".cql"),
    "neo4j": ("resultado_neo4j", ".cypher"),
}


def _leer_body_json(request: HttpRequest) -> Dict[str, Any]:
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError as exc:
        raise ValueError(f"Cuerpo JSON inválido: {exc}") from exc


@require_GET
def index(request: HttpRequest) -> HttpResponse:
    """Renderiza el panel principal de orquestación y auditoría políglota."""
    historial = [r.to_summary() for r in PipelineRun.objects.all()[:15]]
    ejemplos = listar_scripts_ejemplos()
    contexto = {
        "min_registros": MIN_REGISTROS_POR_TABLA,
        "max_registros": MAX_REGISTROS_POR_TABLA,
        "default_registros": DEFAULT_REGISTROS_POR_TABLA,
        "ejemplos_sql": ejemplos,
        "historial": historial,
        "neo4j_browser_url": "http://127.0.0.1:7474/browser/",
        "neo4j_uri": NEO4J_URI,
    }
    return render(request, "migrador/index.html", contexto)


@require_GET
def api_health(request: HttpRequest) -> JsonResponse:
    """Retorna el estado en tiempo real de los 5 contenedores Docker y GEMINI_API_KEY."""
    return JsonResponse({"servicios": verificar_estado_servicios()})


@require_POST
def api_detect_language(request: HttpRequest) -> JsonResponse:
    """Previsualización rápida en tiempo real del lenguaje detectado (MySQL/Postgres/Mongo/Cassandra/Neo4j)."""
    try:
        payload = _leer_body_json(request)
        codigo = str(payload.get("codigo", "")).strip()
        if not codigo:
            return JsonResponse({"lenguaje": "", "categoria": "", "detalles": {}})
        lenguaje, detalles = detectar_lenguaje(codigo)
        return JsonResponse(
            {
                "lenguaje": lenguaje,
                "categoria": detalles["categoria"],
                "detalles": detalles,
            }
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@require_GET
def api_examples_list(request: HttpRequest) -> JsonResponse:
    """Lista los scripts presentes en ejemplos_sql/."""
    return JsonResponse({"ejemplos": listar_scripts_ejemplos()})


@require_GET
def api_example_detail(request: HttpRequest, filename: str) -> JsonResponse:
    """Devuelve el contenido de un script almacenado en ejemplos_sql/."""
    try:
        contenido = leer_script_ejemplo(filename)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, status=404)
    return JsonResponse({"nombre": filename, "contenido": contenido})


@require_GET
def api_runs_list(request: HttpRequest) -> JsonResponse:
    """Lista el historial reciente de ejecuciones almacenadas en SQLite."""
    runs = [r.to_summary() for r in PipelineRun.objects.all()[:20]]
    return JsonResponse({"runs": runs})


@require_POST
def api_run_start(request: HttpRequest) -> JsonResponse:
    """Lanza el pipeline con Fase 1 (obligatoria) + las fases seleccionadas por el usuario."""
    try:
        payload = _leer_body_json(request)
        sql_original = str(payload.get("sql_original", ""))
        registros = payload.get("registros_por_tabla", DEFAULT_REGISTROS_POR_TABLA)
        nombre_script = str(payload.get("nombre_script", "script_manual.sql"))
        fases_sel = payload.get("fases_seleccionadas")
        destino_sql = str(payload.get("destino_sql", "")).strip().lower()
        run = iniciar_pipeline_completo(
            sql_original=sql_original,
            registros_por_tabla=registros,
            nombre_script=nombre_script,
            fases_seleccionadas=fases_sel,
            destino_sql=destino_sql,
        )
        return JsonResponse({"run": run.to_dict()}, status=202)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except RuntimeError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)


@require_POST
def api_run_phase(request: HttpRequest, fase: int) -> JsonResponse:
    """Compatibilidad: ejecuta una sola fase (1..6) sobre una corrida existente."""
    try:
        payload = _leer_body_json(request)
        run_id = payload.get("run_id")
        sql_original = payload.get("sql_original")
        registros = payload.get("registros_por_tabla")
        nombre_script = str(payload.get("nombre_script", "script_manual.sql"))
        run = iniciar_fase_individual(
            fase=fase,
            run_id=int(run_id) if run_id else None,
            sql_original=str(sql_original) if sql_original is not None else None,
            registros_por_tabla=registros,
            nombre_script=nombre_script,
        )
        return JsonResponse({"run": run.to_dict()}, status=202)
    except PipelineRun.DoesNotExist:
        return JsonResponse({"error": "Ejecución no encontrada."}, status=404)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except RuntimeError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)


@require_GET
def api_run_detail(request: HttpRequest, run_id: int) -> JsonResponse:
    """Consulta el estado actual, logs en vivo y resultados de auditoría de una corrida."""
    run = get_object_or_404(PipelineRun, pk=run_id)
    return JsonResponse({"run": run.to_dict()})


@require_GET
def download_corrected_sql(request: HttpRequest, run_id: int) -> HttpResponse:
    """Descarga el script corregido con la extensión correspondiente a su lenguaje detectado."""
    run = get_object_or_404(PipelineRun, pk=run_id)
    contenido = run.sql_corregido or run.sql_original
    stem = Path(run.nombre_script).stem or f"run_{run.pk}"
    ext = _EXT_POR_LENGUAJE.get(run.dialecto, ".sql")
    filename = f"corregido_{stem}{ext}"
    resp = HttpResponse(contenido, content_type="text/plain; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@require_GET
def download_target_script(request: HttpRequest, run_id: int, motor: str) -> HttpResponse:
    """Descarga el script completo traducido (.js / .cql / .cypher) de un motor destino."""
    motor_key = motor.strip().lower()
    if motor_key not in _TARGET_SCRIPT_MAP:
        return HttpResponse("Motor destino no soportado.", status=404, content_type="text/plain; charset=utf-8")
    run = get_object_or_404(PipelineRun, pk=run_id)
    campo, ext = _TARGET_SCRIPT_MAP[motor_key]
    data = getattr(run, campo, None) or {}
    contenido = str(data.get("script_completo") or "").strip()
    if not contenido:
        return HttpResponse(
            f"La ejecución #{run.pk} aún no tiene script completo generado para {motor_key}.",
            status=404,
            content_type="text/plain; charset=utf-8",
        )
    stem = Path(run.nombre_script).stem or f"run_{run.pk}"
    filename = f"migracion_{motor_key}_{stem}{ext}"
    resp = HttpResponse(contenido + "\n", content_type="text/plain; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@require_GET
def export_audit_json(request: HttpRequest, run_id: int) -> HttpResponse:
    """Descarga el reporte completo de auditoría de la ejecución en formato JSON."""
    run = get_object_or_404(PipelineRun, pk=run_id)
    payload = json.dumps(run.to_dict(), indent=2, ensure_ascii=False)
    filename = f"auditoria_poliglota_run_{run.pk}.json"
    resp = HttpResponse(payload, content_type="application/json; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp
