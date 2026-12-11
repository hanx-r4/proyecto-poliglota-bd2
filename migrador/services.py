"""Capa de servicios de aplicación: ejecución en segundo plano y gestión de scripts de ejemplo."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from django.conf import settings
from django.db import close_old_connections

from core.agents.orchestrator import (
    NOMBRES_FASES,
    OrquestadorPoliglota,
    normalizar_fases_seleccionadas,
    validar_volumen_registros,
)
from core.config import LENGUAJES_SQL
from migrador.models import PipelineRun

_RUN_LOCK = threading.Lock()
_ACTIVE_WORKER_LOCK = threading.Lock()
_ACTIVE_THREAD: Optional[threading.Thread] = None


def _verificar_sin_ejecucion_activa() -> None:
    """Impide lanzar dos corridas simultáneas sobre el mismo sandbox Docker compartido."""
    global _ACTIVE_THREAD
    if _ACTIVE_THREAD is not None and _ACTIVE_THREAD.is_alive():
        raise RuntimeError(
            "Ya existe un pipeline en ejecución sobre los contenedores Docker. "
            "Espera a que finalice antes de iniciar otro."
        )
    PipelineRun.objects.filter(estado=PipelineRun.Estado.RUNNING).update(
        estado=PipelineRun.Estado.ERROR,
        error_mensaje="Ejecución interrumpida por reinicio previo del servidor.",
    )


def _hora_log() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _registrar_log(run_id: int, mensaje: str) -> None:
    with _RUN_LOCK:
        run = PipelineRun.objects.get(pk=run_id)
        logs = list(run.logs or [])
        logs.append(f"[{_hora_log()}] {mensaje}")
        run.logs = logs
        run.save(update_fields=["logs", "actualizado_en"])


def _marcar_fase_en_curso(run_id: int, fase: int, nombre: str) -> None:
    with _RUN_LOCK:
        run = PipelineRun.objects.get(pk=run_id)
        run.estado = PipelineRun.Estado.RUNNING
        run.fase_actual = fase
        run.fase_actual_nombre = nombre
        run.error_mensaje = ""
        run.save(
            update_fields=["estado", "fase_actual", "fase_actual_nombre", "error_mensaje", "actualizado_en"]
        )


def _marcar_fase_completada(run_id: int, fase: int, actualizaciones: Dict[str, Any]) -> None:
    with _RUN_LOCK:
        run = PipelineRun.objects.get(pk=run_id)
        completadas = sorted(set(list(run.fases_completadas or []) + [fase]))
        run.fases_completadas = completadas
        for campo, valor in actualizaciones.items():
            setattr(run, campo, valor)
        campos = list(actualizaciones.keys()) + ["fases_completadas", "actualizado_en"]
        run.save(update_fields=campos)


def _ejecutar_pipeline_en_hilo(run_id: int) -> None:
    """Worker en segundo plano que ejecuta Fase 1 (obligatoria) + fases elegidas por el usuario."""
    close_old_connections()
    log = lambda msg: _registrar_log(run_id, msg)
    try:
        run = PipelineRun.objects.get(pk=run_id)
        fases = normalizar_fases_seleccionadas(run.fases_planificadas)
        orq = OrquestadorPoliglota()

        # Fase 1 — SIEMPRE OBLIGATORIA
        _marcar_fase_en_curso(run_id, 1, NOMBRES_FASES[1])
        f1 = orq.fase_1_detectar_y_corregir(run.sql_original, log)
        lenguaje = f1["lenguaje"]
        _marcar_fase_completada(
            run_id,
            1,
            {
                "dialecto": lenguaje,
                "detalles_dialecto": f1["detalles_dialecto"],
                "sql_corregido": f1["sql_corregido"],
                "correccion_auditoria": f1["correccion"],
            },
        )

        esquema: Dict[str, Any] = {}
        consultas_usuario: List[str] = []
        datos_activos: Dict[str, List[Dict[str, Any]]] = {}
        consultas_efectivas: List[str] = []

        # Fase 2 — Materializar e inspeccionar esquema
        if 2 in fases:
            _marcar_fase_en_curso(run_id, 2, NOMBRES_FASES[2])
            f2 = orq.fase_2_materializar_e_inspeccionar(f1["sql_corregido"], lenguaje, log)
            esquema = f2["esquema"]
            consultas_usuario = f2["consultas_usuario"]
            datos_activos = f2.get("datos_origen", {})
            consultas_efectivas = consultas_usuario
            _marcar_fase_completada(
                run_id,
                2,
                {
                    "consultas_usuario": consultas_usuario,
                    "esquema": esquema,
                    "datos_sql": datos_activos,
                    "conteos_sql": f2.get("conteos", {}),
                    "consultas_efectivas": consultas_efectivas,
                },
            )

        # Fase 3 — Poblar datos sintéticos y ejecutar consultas
        if 3 in fases:
            _marcar_fase_en_curso(run_id, 3, NOMBRES_FASES[3])
            f3 = orq.fase_3_poblar_y_consultar(
                esquema=esquema,
                dialecto=lenguaje,
                registros_por_tabla=run.registros_por_tabla,
                consultas_usuario=consultas_usuario,
                log=log,
                datos_iniciales=datos_activos,
            )
            datos_activos = f3["datos_sql"]
            consultas_efectivas = f3["consultas_efectivas"]
            _marcar_fase_completada(
                run_id,
                3,
                {
                    "conteos_sql": f3["conteos_sql"],
                    "datos_sql": datos_activos,
                    "resultados_sql": f3["resultados_sql"],
                    "consultas_efectivas": consultas_efectivas,
                },
            )

        # Migración opcional NoSQL -> SQL destino si el usuario lo solicitó
        if lenguaje not in LENGUAJES_SQL and run.destino_sql in LENGUAJES_SQL and esquema:
            sql_mig = orq.migrar_hacia_sql_desde_nosql(
                esquema=esquema,
                datos_origen=datos_activos,
                dialecto_destino=run.destino_sql,  # type: ignore[arg-type]
                log=log,
            )
            with _RUN_LOCK:
                r_tmp = PipelineRun.objects.get(pk=run_id)
                r_tmp.conteos_sql = sql_mig["conteos"]
                r_tmp.resultados_sql = sql_mig["resultados"]
                r_tmp.save(update_fields=["conteos_sql", "resultados_sql", "actualizado_en"])

        # Fase 4 — MongoDB
        if 4 in fases:
            _marcar_fase_en_curso(run_id, 4, NOMBRES_FASES[4])
            f4 = orq.fase_4_migrar_mongodb(
                esquema=esquema,
                datos_sql=datos_activos,
                consultas_efectivas=consultas_efectivas,
                log=log,
                codigo_origen=f1["sql_corregido"],
            )
            _marcar_fase_completada(run_id, 4, {"resultado_mongodb": f4})

        # Fase 5 — Apache Cassandra
        if 5 in fases:
            _marcar_fase_en_curso(run_id, 5, NOMBRES_FASES[5])
            f5 = orq.fase_5_migrar_cassandra(
                esquema=esquema,
                datos_sql=datos_activos,
                consultas_efectivas=consultas_efectivas,
                log=log,
                codigo_origen=f1["sql_corregido"],
            )
            _marcar_fase_completada(run_id, 5, {"resultado_cassandra": f5})

        # Fase 6 — Neo4j
        if 6 in fases:
            _marcar_fase_en_curso(run_id, 6, NOMBRES_FASES[6])
            f6 = orq.fase_6_migrar_neo4j(
                esquema=esquema,
                datos_sql=datos_activos,
                consultas_efectivas=consultas_efectivas,
                log=log,
                codigo_origen=f1["sql_corregido"],
            )
            _marcar_fase_completada(run_id, 6, {"resultado_neo4j": f6})

        total = len(fases)
        log(f"=== PIPELINE COMPLETADO CON ÉXITO ({total}/{total} fases seleccionadas) ===")
        with _RUN_LOCK:
            run_fin = PipelineRun.objects.get(pk=run_id)
            run_fin.estado = PipelineRun.Estado.COMPLETED
            run_fin.fase_actual_nombre = f"Completado ({total}/{total} fases)"
            run_fin.save(update_fields=["estado", "fase_actual_nombre", "actualizado_en"])

    except Exception as exc:
        _registrar_log(run_id, f"[ERROR CRÍTICO] {exc}")
        with _RUN_LOCK:
            run_err = PipelineRun.objects.get(pk=run_id)
            run_err.estado = PipelineRun.Estado.ERROR
            run_err.error_mensaje = str(exc)
            run_err.save(update_fields=["estado", "error_mensaje", "actualizado_en"])
    finally:
        close_old_connections()


def _ejecutar_fase_en_hilo(run_id: int, fase: int) -> None:
    """Worker de compatibilidad para ejecutar una sola fase puntual sobre una corrida previa."""
    close_old_connections()
    log = lambda msg: _registrar_log(run_id, msg)
    try:
        run = PipelineRun.objects.get(pk=run_id)
        orq = OrquestadorPoliglota()
        _marcar_fase_en_curso(run_id, fase, NOMBRES_FASES[fase])

        if fase == 1:
            res = orq.fase_1_detectar_y_corregir(run.sql_original, log)
            _marcar_fase_completada(
                run_id,
                1,
                {
                    "dialecto": res["lenguaje"],
                    "detalles_dialecto": res["detalles_dialecto"],
                    "sql_corregido": res["sql_corregido"],
                    "correccion_auditoria": res["correccion"],
                },
            )
        elif fase == 2:
            if not run.sql_corregido or not run.dialecto:
                raise RuntimeError("Primero debes ejecutar la Fase 1 (Detección y corrección).")
            res = orq.fase_2_materializar_e_inspeccionar(run.sql_corregido, run.dialecto, log)  # type: ignore[arg-type]
            _marcar_fase_completada(
                run_id,
                2,
                {
                    "consultas_usuario": res["consultas_usuario"],
                    "esquema": res["esquema"],
                    "datos_sql": res.get("datos_origen", {}),
                    "conteos_sql": res.get("conteos", {}),
                },
            )
        elif fase == 3:
            if not run.esquema or not run.dialecto:
                raise RuntimeError("Primero debes ejecutar la Fase 2 (Materialización e inspección).")
            res = orq.fase_3_poblar_y_consultar(
                esquema=run.esquema,
                dialecto=run.dialecto,  # type: ignore[arg-type]
                registros_por_tabla=run.registros_por_tabla,
                consultas_usuario=run.consultas_usuario or [],
                log=log,
                datos_iniciales=run.datos_sql or {},
            )
            _marcar_fase_completada(
                run_id,
                3,
                {
                    "conteos_sql": res["conteos_sql"],
                    "datos_sql": res["datos_sql"],
                    "resultados_sql": res["resultados_sql"],
                    "consultas_efectivas": res["consultas_efectivas"],
                },
            )
        elif fase == 4:
            if not run.esquema:
                raise RuntimeError("Primero debes ejecutar la Fase 2/3.")
            res = orq.fase_4_migrar_mongodb(
                esquema=run.esquema,
                datos_sql=run.datos_sql or {},
                consultas_efectivas=run.consultas_efectivas or [],
                log=log,
                codigo_origen=run.sql_corregido or run.sql_original,
            )
            _marcar_fase_completada(run_id, 4, {"resultado_mongodb": res})
        elif fase == 5:
            if not run.esquema:
                raise RuntimeError("Primero debes ejecutar la Fase 2/3.")
            res = orq.fase_5_migrar_cassandra(
                esquema=run.esquema,
                datos_sql=run.datos_sql or {},
                consultas_efectivas=run.consultas_efectivas or [],
                log=log,
                codigo_origen=run.sql_corregido or run.sql_original,
            )
            _marcar_fase_completada(run_id, 5, {"resultado_cassandra": res})
        elif fase == 6:
            if not run.esquema:
                raise RuntimeError("Primero debes ejecutar la Fase 2/3.")
            res = orq.fase_6_migrar_neo4j(
                esquema=run.esquema,
                datos_sql=run.datos_sql or {},
                consultas_efectivas=run.consultas_efectivas or [],
                log=log,
                codigo_origen=run.sql_corregido or run.sql_original,
            )
            _marcar_fase_completada(run_id, 6, {"resultado_neo4j": res})
        else:
            raise ValueError(f"Número de fase inválido: {fase}")

        log(f"--- {NOMBRES_FASES[fase]} finalizada correctamente ---")
        with _RUN_LOCK:
            run_fin = PipelineRun.objects.get(pk=run_id)
            run_fin.estado = PipelineRun.Estado.COMPLETED
            run_fin.fase_actual_nombre = f"Completada: {NOMBRES_FASES[fase]}"
            run_fin.save(update_fields=["estado", "fase_actual_nombre", "actualizado_en"])

    except Exception as exc:
        _registrar_log(run_id, f"[ERROR Fase {fase}] {exc}")
        with _RUN_LOCK:
            run_err = PipelineRun.objects.get(pk=run_id)
            run_err.estado = PipelineRun.Estado.ERROR
            run_err.error_mensaje = str(exc)
            run_err.save(update_fields=["estado", "error_mensaje", "actualizado_en"])
    finally:
        close_old_connections()


def iniciar_pipeline_completo(
    sql_original: str,
    registros_por_tabla: int,
    nombre_script: str = "script_manual.sql",
    fases_seleccionadas: Optional[Iterable[int]] = None,
    destino_sql: str = "",
) -> PipelineRun:
    """Crea una ejecución y lanza en segundo plano las fases elegidas (Fase 1 siempre obligatoria)."""
    if not sql_original or not sql_original.strip():
        raise ValueError("Debes cargar o escribir un script antes de ejecutar.")
    cantidad = validar_volumen_registros(registros_por_tabla)
    fases = normalizar_fases_seleccionadas(fases_seleccionadas)
    destino_limpio = destino_sql if destino_sql in LENGUAJES_SQL else ""

    with _ACTIVE_WORKER_LOCK:
        _verificar_sin_ejecucion_activa()
        run = PipelineRun.objects.create(
            nombre_script=(nombre_script or "script_manual.sql").strip()[:255],
            sql_original=sql_original,
            registros_por_tabla=cantidad,
            destino_sql=destino_limpio,
            estado=PipelineRun.Estado.RUNNING,
            fase_actual=1,
            fase_actual_nombre=NOMBRES_FASES[1],
            fases_planificadas=fases,
            logs=[
                f"[{_hora_log()}] Iniciando Pipeline Políglota "
                f"(fases: {fases} | {cantidad} registros/entidad)..."
            ],
        )
        hilo = threading.Thread(target=_ejecutar_pipeline_en_hilo, args=(run.pk,), daemon=True)
        global _ACTIVE_THREAD
        _ACTIVE_THREAD = hilo
        hilo.start()
    return run


def iniciar_fase_individual(
    fase: int,
    run_id: Optional[int] = None,
    sql_original: Optional[str] = None,
    registros_por_tabla: Optional[int] = None,
    nombre_script: str = "script_manual.sql",
) -> PipelineRun:
    """Compatibilidad API: ejecuta una fase puntual sobre un PipelineRun existente."""
    if fase not in NOMBRES_FASES:
        raise ValueError("La fase debe ser un entero entre 1 y 6.")

    with _ACTIVE_WORKER_LOCK:
        _verificar_sin_ejecucion_activa()
        if fase == 1 and not run_id:
            if not sql_original or not sql_original.strip():
                raise ValueError("Debes cargar o escribir un script para ejecutar la Fase 1.")
            cantidad = validar_volumen_registros(registros_por_tabla or 5)
            run = PipelineRun.objects.create(
                nombre_script=(nombre_script or "script_manual.sql").strip()[:255],
                sql_original=sql_original,
                registros_por_tabla=cantidad,
                estado=PipelineRun.Estado.RUNNING,
                fase_actual=1,
                fase_actual_nombre=NOMBRES_FASES[1],
                fases_planificadas=[1],
                logs=[f"[{_hora_log()}] Iniciando ejecución individual: {NOMBRES_FASES[1]}..."],
            )
        else:
            if not run_id:
                raise ValueError(f"Para ejecutar la Fase {fase} debes iniciar antes la Fase 1.")
            run = PipelineRun.objects.get(pk=run_id)
            campos_upd = [
                "estado",
                "fase_actual",
                "fase_actual_nombre",
                "error_mensaje",
                "fases_planificadas",
                "actualizado_en",
            ]
            plan = sorted(set(list(run.fases_planificadas or [1]) + [fase]))
            run.fases_planificadas = plan
            if fase == 1 and sql_original and sql_original.strip():
                run.sql_original = sql_original
                campos_upd.append("sql_original")
            if registros_por_tabla is not None:
                run.registros_por_tabla = validar_volumen_registros(registros_por_tabla)
                campos_upd.append("registros_por_tabla")
            run.estado = PipelineRun.Estado.RUNNING
            run.fase_actual = fase
            run.fase_actual_nombre = NOMBRES_FASES[fase]
            run.error_mensaje = ""
            run.save(update_fields=campos_upd)
            _registrar_log(run.pk, f"Lanzando ejecución individual: {NOMBRES_FASES[fase]}...")

        hilo = threading.Thread(target=_ejecutar_fase_en_hilo, args=(run.pk, fase), daemon=True)
        global _ACTIVE_THREAD
        _ACTIVE_THREAD = hilo
        hilo.start()
    return run


def listar_scripts_ejemplos() -> List[Dict[str, Any]]:
    """Lista los scripts (.sql, .js, .cql, .cypher, .json) disponibles en `ejemplos_sql/`."""
    carpeta: Path = Path(settings.EJEMPLOS_SQL_DIR)
    carpeta.mkdir(parents=True, exist_ok=True)
    extensiones = {".sql", ".js", ".cql", ".cypher", ".json"}
    archivos: List[Dict[str, Any]] = []
    for ruta in sorted(carpeta.iterdir()):
        if ruta.is_file() and ruta.suffix.lower() in extensiones:
            archivos.append(
                {
                    "nombre": ruta.name,
                    "tamano_bytes": ruta.stat().st_size,
                }
            )
    return archivos


def leer_script_ejemplo(nombre_archivo: str) -> str:
    """Lee un script dentro de `ejemplos_sql/` validando contra path traversal."""
    extensiones = {".sql", ".js", ".cql", ".cypher", ".json"}
    carpeta = Path(settings.EJEMPLOS_SQL_DIR).resolve()
    objetivo = (carpeta / nombre_archivo).resolve()
    if (
        objetivo.parent != carpeta
        or objetivo.suffix.lower() not in extensiones
        or not objetivo.is_file()
    ):
        raise FileNotFoundError(f"Script de ejemplo no encontrado: {nombre_archivo}")
    return objetivo.read_text(encoding="utf-8")
