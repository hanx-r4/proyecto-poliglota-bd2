"""Agentes IA de Fase 1 (Autocorrección en 2 niveles) y Fase 3 (Poblado sintético)."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List

from core.agents.gemini_client import GeminiAgentClient
from core.config import Dialecto
from core.db.sql_engines import (
    ejecutar_inserts_transaccional,
    extraer_datos_reales,
    validar_en_docker,
)
from core.sql_utils import (
    autocorregir_sql_determinista,
    clasificar_error_sql,
    generar_diff_sql,
    limpiar_bloques_codigo,
    validar_sintaxis_estatica,
)

LogFn = Callable[[str], None]

GUIAS_POR_CATEGORIA: Dict[str, str] = {
    "sintaxis": (
        "ENFOQUE DE CORRECCIÓN (ERROR DE SINTAXIS): Revisa comas faltantes o sobrantes, "
        "paréntesis desbalanceados, palabras clave mal escritas y tipos válidos del dialecto."
    ),
    "tipo_dato": (
        "ENFOQUE DE CORRECCIÓN (INCOMPATIBILIDAD DE TIPOS DE DATO): Revisa TODAS las columnas del DDL "
        "y los valores de INSERT/WHERE para asegurar coherencia semántica real (ej. correos como VARCHAR, "
        "cantidades/stock como INT, precios positivos como DECIMAL/NUMERIC sin comillas, fechas como DATE)."
    ),
    "integridad_referencial": (
        "ENFOQUE DE CORRECCIÓN (INTEGRIDAD REFERENCIAL Y RESTRICCIONES): Verifica que cada FOREIGN KEY "
        "apunte a la tabla y columna PK semánticamente correcta, que los INSERT padre ocurran antes que los hijos, "
        "y que los valores FK existan en la tabla referenciada sin violar UNIQUE/CHECK/NOT NULL."
    ),
    "objeto_inexistente": (
        "ENFOQUE DE CORRECCIÓN (TABLA O COLUMNA INEXISTENTE): Verifica nombres de tablas y columnas en "
        "SELECT, WHERE, JOIN y ORDER BY contra el DDL real; corrige referencias a columnas que pertenezcan "
        "a otra tabla o no existan."
    ),
    "procedimiento_almacenado": (
        "ENFOQUE DE CORRECCIÓN (PROCEDIMIENTOS/FUNCIONES/TRIGGERS): Asegura delimitadores correctos "
        "(DELIMITER // ... DELIMITER ; en MySQL o bloques $$ ... $$ con LANGUAGE plpgsql en PostgreSQL) "
        "y parámetros/variables válidas dentro del cuerpo."
    ),
    "general": (
        "ENFOQUE DE CORRECCIÓN (AUDITORÍA INTEGRAL): Revisa sintaxis, tipos de datos, relaciones PK/FK, "
        "consistencia de INSERTs de ejemplo y validez de consultas SELECT/CALL en una sola pasada."
    ),
}


def construir_prompt_corrector_sql(
    sql_actual: str,
    dialecto: Dialecto,
    ultimo_error: str,
    categoria: str,
) -> str:
    """Construye el prompt especializado del Agente Corrector según el tipo de fallo detectado."""
    guia = GUIAS_POR_CATEGORIA.get(categoria, GUIAS_POR_CATEGORIA["general"])
    return f"""Eres un DBA senior experto en {dialecto.upper()}.
Corrige el siguiente script SQL (incluyendo tablas, tipos de datos, restricciones PK/FK/UNIQUE/CHECK, procedimientos almacenados, funciones, triggers, INSERTs y consultas) para que ejecute SIN ERRORES en {dialecto.upper()}.

{guia}

REGLAS ESTRICTAS:
1. Conserva la intención de negocio, nombres de tablas, relaciones PK/FK, procedimientos almacenados y consultas del script original.
2. Aprovecha esta pasada para corregir también cualquier otro fallo semántico evidente en el script (tipos incoherentes con los datos, FKs apuntando a la tabla equivocada, precios negativos ilógicos, columnas inexistentes en WHERE/ORDER BY).
3. Si el dialecto es MySQL y hay procedimientos almacenados/triggers, usa DELIMITER // antes de CREATE PROCEDURE/FUNCTION/TRIGGER y DELIMITER ; al finalizar.
4. Si el dialecto es PostgreSQL y hay procedimientos/funciones, usa bloques $$ ... $$ y LANGUAGE plpgsql.
5. No incluyas CREATE DATABASE ni USE innecesarios; asume que la base de datos sandbox ya está seleccionada.
6. Devuelve ÚNICAMENTE el código SQL completo y corregido, sin explicaciones ni texto adicional.

Categoría de error diagnosticada: {categoria.upper()}
Error reportado por el validador:
{ultimo_error}

Script SQL a corregir:
```sql
{sql_actual}
```"""


def agente_revisar_y_corregir(
    client: GeminiAgentClient,
    sql_original: str,
    dialecto: Dialecto,
    log: LogFn,
    max_reintentos: int = 3,
) -> Dict[str, Any]:
    """
    Fase 1 en dos niveles:
    - Nivel 1 (determinista, 0 llamadas LLM): valida con sqlglot + Docker y, si hay fallos simples,
      aplica autocorrección determinista (reglas léxicas + transpilación AST con sqlglot).
    - Nivel 2 (IA Gemini): solo si Nivel 1 no logra dejar el script válido en Docker, clasifica el
      error y escala a Gemini con un prompt especializado en un ciclo iterativo de reintentos.
    """
    errores_detectados: List[str] = []
    correcciones_deterministas: List[str] = []

    ok, error = validar_sintaxis_estatica(sql_original, dialecto)
    if ok:
        ok, error = validar_en_docker(sql_original, dialecto)

    if ok:
        log(f"[Fase 1] Script válido en sintaxis (sqlglot) y en {dialecto.upper()} Docker sin necesidad de cambios.")
        sql_final = sql_original.strip()
        return {
            "sql_corregido": sql_final,
            "hubo_errores": False,
            "resuelto_determinista": False,
            "correcciones_deterministas": [],
            "categoria_error": None,
            "intentos": 0,
            "errores_detectados": [],
            "diff": generar_diff_sql(sql_original, sql_final),
        }

    assert error is not None
    errores_detectados.append(error)
    log(f"[Fase 1] Error detectado en validación inicial: {error}")

    # --- NIVEL 1: Autocorrección determinista (Python + sqlglot, sin consumir API) ---
    sql_actual = sql_original
    ultimo_error = error
    sql_auto, cambios_locales = autocorregir_sql_determinista(sql_original, dialecto)
    if cambios_locales:
        correcciones_deterministas = cambios_locales
        log(
            f"[Fase 1 - Nivel 1 Determinista] Aplicadas {len(cambios_locales)} regla(s) locales: "
            + " | ".join(cambios_locales)
        )
        ok_auto, err_auto = validar_sintaxis_estatica(sql_auto, dialecto)
        if ok_auto:
            ok_auto, err_auto = validar_en_docker(sql_auto, dialecto)
        if ok_auto:
            log(
                f"[Fase 1 - Nivel 1 Determinista] Script corregido y verificado en {dialecto.upper()} Docker "
                "sin consumir llamadas a Gemini."
            )
            return {
                "sql_corregido": sql_auto,
                "hubo_errores": True,
                "resuelto_determinista": True,
                "correcciones_deterministas": correcciones_deterministas,
                "categoria_error": clasificar_error_sql(error),
                "intentos": 0,
                "errores_detectados": errores_detectados,
                "diff": generar_diff_sql(sql_original, sql_auto),
            }
        # Si mejoró parcialmente pero aún falla en Docker, partimos del script limpio hacia Nivel 2
        sql_actual = sql_auto
        if err_auto:
            ultimo_error = err_auto
            if err_auto not in errores_detectados:
                errores_detectados.append(f"Tras Nivel 1 determinista: {err_auto}")
        log(
            "[Fase 1 - Nivel 1 Determinista] El error requiere análisis semántico/estructural; "
            f"escalando a Nivel 2 (Gemini). Diagnóstico actual: {ultimo_error}"
        )
    else:
        log("[Fase 1 - Nivel 1 Determinista] Sin reglas simples aplicables; escalando a Nivel 2 (Gemini)...")

    # --- NIVEL 2: Escalamiento a Gemini con prompt especializado por categoría ---
    ultima_categoria = clasificar_error_sql(ultimo_error)
    for intento in range(1, max_reintentos + 1):
        ultima_categoria = clasificar_error_sql(ultimo_error)
        log(
            f"[Fase 1 - Nivel 2 Gemini] Intento {intento}/{max_reintentos} "
            f"(categoría diagnosticada: {ultima_categoria.upper()})..."
        )
        prompt = construir_prompt_corrector_sql(
            sql_actual=sql_actual,
            dialecto=dialecto,
            ultimo_error=ultimo_error,
            categoria=ultima_categoria,
        )

        respuesta = client.generar_texto(prompt, log=log)
        candidato = limpiar_bloques_codigo(respuesta)

        ok_sin, err_sin = validar_sintaxis_estatica(candidato, dialecto)
        if not ok_sin:
            sql_actual = candidato
            ultimo_error = err_sin or "Error de sintaxis desconocido."
            errores_detectados.append(f"Intento {intento} (sintaxis): {ultimo_error}")
            log(f"[Fase 1] Reintento {intento}/{max_reintentos} falló en sqlglot: {ultimo_error}")
            continue

        ok_doc, err_doc = validar_en_docker(candidato, dialecto)
        if ok_doc:
            log(
                f"[Fase 1] Script corregido y verificado exitosamente en {dialecto.upper()} Docker "
                f"(intento {intento}/{max_reintentos})."
            )
            return {
                "sql_corregido": candidato,
                "hubo_errores": True,
                "resuelto_determinista": False,
                "correcciones_deterministas": correcciones_deterministas,
                "categoria_error": ultima_categoria,
                "intentos": intento,
                "errores_detectados": errores_detectados,
                "diff": generar_diff_sql(sql_original, candidato),
            }

        sql_actual = candidato
        ultimo_error = err_doc or "Error de ejecución en Docker."
        errores_detectados.append(f"Intento {intento} (Docker): {ultimo_error}")
        log(f"[Fase 1] Reintento {intento}/{max_reintentos} falló en Docker: {ultimo_error}")

    raise RuntimeError(
        f"No se pudo corregir el script en {dialecto.upper()} tras {max_reintentos} intentos. "
        f"Último error: {ultimo_error}"
    )


def agente_poblar_sql(
    client: GeminiAgentClient,
    esquema: Dict[str, Any],
    dialecto: Dialecto,
    registros_por_tabla: int,
    log: LogFn,
    max_reintentos: int = 3,
) -> Dict[str, Any]:
    """
    Fase 3: Genera e inserta EXACTAMENTE `registros_por_tabla` registros realistas por cada tabla
    respetando orden topológico (padres antes que hijos) y todas las restricciones SQL.
    """
    ultimo_error = ""
    orden_topologico = esquema.get("orden_topologico") or list(esquema["tablas"].keys())

    for intento in range(1, max_reintentos + 1):
        prompt = f"""Eres un ingeniero de datos senior experto en {dialecto.upper()}.
Genera sentencias SQL INSERT para poblar TODAS las tablas del siguiente esquema verificado con EXACTAMENTE {registros_por_tabla} registros realistas y coherentes por cada tabla.

ORDEN TOPOLÓGICO OBLIGATORIO (inserta exactamente en este orden, tablas padre antes que tablas hijo):
{json.dumps(orden_topologico, ensure_ascii=False)}

REGLAS ESTRICTAS:
1. Cada tabla listada en `tablas` DEBE quedar con EXACTAMENTE {registros_por_tabla} filas (ni más, ni menos).
2. Usa IDs explícitos 1..{registros_por_tabla} para las claves primarias enteras/seriales, de modo que todas las llaves foráneas (FOREIGN KEY) referencien valores existentes en sus tablas padre.
3. Si existe una tabla puente con PK compuesta (ej. (a_id, b_id)), asegúrate de que las {registros_por_tabla} combinaciones sean únicas (sin duplicar pares).
4. Respeta estrictamente tipos de datos, longitudes VARCHAR, restricciones NOT NULL, UNIQUE, CHECK y valores ENUM si existen.
5. Usa datos realistas en español (sin caracteres que rompan comillas; escapa comillas simples duplicándolas '' si aplica).
6. NO incluyas TRUNCATE, DELETE, CREATE TABLE ni explicaciones; devuelve ÚNICAMENTE las sentencias INSERT válidas para {dialecto.upper()}.

Esquema real extraído de information_schema:
{json.dumps(esquema, indent=2, ensure_ascii=False)}

{f"ERROR DEL INTENTO ANTERIOR (corrígelo completamente): {ultimo_error}" if ultimo_error else ""}
"""

        log(
            f"[Fase 3] Solicitando {registros_por_tabla} registros/tabla a Gemini "
            f"(intento {intento}/{max_reintentos})..."
        )
        respuesta = client.generar_texto(prompt, log=log)
        sql_inserts = limpiar_bloques_codigo(respuesta)

        try:
            conteos = ejecutar_inserts_transaccional(
                sql_inserts=sql_inserts,
                esquema=esquema,
                dialecto=dialecto,
                registros_objetivo=registros_por_tabla,
            )
            datos_sql = extraer_datos_reales(esquema, dialecto)
            log(
                f"[Fase 3] Poblado exitoso e integridad referencial verificada en {dialecto.upper()} "
                f"(intento {intento}): {json.dumps(conteos, ensure_ascii=False)}"
            )
            return {
                "conteos": conteos,
                "datos_sql": datos_sql,
                "intentos": intento,
                "sql_inserts": sql_inserts,
            }
        except Exception as exc:
            ultimo_error = str(exc)
            log(f"[Fase 3] Reintento {intento}/{max_reintentos} falló al insertar/verificar: {ultimo_error}")
            if intento == max_reintentos:
                raise RuntimeError(
                    f"Error al poblar {dialecto.upper()} tras {max_reintentos} intentos: {ultimo_error}"
                ) from exc

    raise RuntimeError("Error inesperado en agente_poblar_sql.")
