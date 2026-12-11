"""Agentes IA universales para autocorrección, poblado y migración desde orígenes NoSQL."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List

from core.agents.gemini_client import GeminiAgentClient
from core.config import Dialecto, Lenguaje
from core.db.cassandra_repo import aplicar_plan_cassandra
from core.db.mongo_repo import aplicar_plan_mongodb
from core.db.neo4j_repo import aplicar_plan_neo4j
from core.db.nosql_origins import (
    materializar_e_inspeccionar_cassandra,
    materializar_e_inspeccionar_mongodb,
    materializar_e_inspeccionar_neo4j,
    validar_cassandra_en_docker,
    validar_mongodb_en_docker,
    validar_neo4j_en_docker,
)
from core.db.sql_engines import (
    ejecutar_consultas_sql,
    extraer_datos_reales,
    inspeccionar_esquema,
    materializar_ddl_y_rutinas,
    validar_en_docker,
)
from core.sql_utils import generar_diff_sql, limpiar_bloques_codigo

LogFn = Callable[[str], None]


def _validar_nosql_docker(codigo: str, lenguaje: Lenguaje):
    if lenguaje == "mongodb":
        return validar_mongodb_en_docker(codigo)
    if lenguaje == "cassandra":
        return validar_cassandra_en_docker(codigo)
    if lenguaje == "neo4j":
        return validar_neo4j_en_docker(codigo)
    raise ValueError(f"Lenguaje NoSQL no soportado: {lenguaje}")


def agente_revisar_y_corregir_nosql(
    client: GeminiAgentClient,
    codigo_original: str,
    lenguaje: Lenguaje,
    log: LogFn,
    max_reintentos: int = 3,
) -> Dict[str, Any]:
    """
    Fase 1 para scripts NoSQL (MongoDB, Cassandra CQL o Neo4j Cypher):
    Valida realmente contra el contenedor Docker correspondiente y autocorrige con Gemini si hay fallos.
    """
    errores_detectados: List[str] = []
    ok, error = _validar_nosql_docker(codigo_original, lenguaje)

    if ok:
        log(f"[Fase 1] Script {lenguaje.upper()} válido en el contenedor Docker sin necesidad de cambios.")
        limpio = codigo_original.strip()
        return {
            "sql_corregido": limpio,
            "hubo_errores": False,
            "resuelto_determinista": False,
            "correcciones_deterministas": [],
            "categoria_error": None,
            "intentos": 0,
            "errores_detectados": [],
            "diff": generar_diff_sql(codigo_original, limpio),
        }

    assert error is not None
    errores_detectados.append(error)
    log(f"[Fase 1] Error detectado en {lenguaje.upper()} Docker: {error}")

    actual = codigo_original
    ultimo_error = error
    etiquetas_motor = {
        "mongodb": "MongoDB 7 (mongosh / JavaScript BSON)",
        "cassandra": "Apache Cassandra 4.1 (CQL 3)",
        "neo4j": "Neo4j 5 (Cypher)",
    }
    motor_desc = etiquetas_motor.get(lenguaje, lenguaje.upper())

    for intento in range(1, max_reintentos + 1):
        log(f"[Fase 1 - Nivel 2 Gemini] Corrigiendo script {motor_desc} (intento {intento}/{max_reintentos})...")
        prompt = f"""Eres un arquitecto senior experto en {motor_desc}.
Corrige el siguiente script para que ejecute SIN ERRORES en {motor_desc}.

REGLAS ESTRICTAS:
1. Conserva la intención de negocio, nombres de colecciones/tablas/nodos, relaciones y consultas originales.
2. Corrige cualquier error de sintaxis, tipos de dato, operadores, paréntesis, comillas o referencias inválidas.
3. Si es MongoDB, devuelve código válido para `mongosh` asumiendo que la base de datos ya está seleccionada en `db` (NO incluyas `use <bd>` ni `db.getSiblingDB(...)`).
4. Si es Cassandra CQL, usa solo tipos CQL 3 válidos y claves primarias válidas (sin JOIN ni FOREIGN KEY).
5. Si es Neo4j Cypher, separa cada sentencia ejecutable con punto y coma `;`.
6. Devuelve ÚNICAMENTE el script corregido, sin explicaciones.

Error reportado por Docker ({lenguaje.upper()}):
{ultimo_error}

Script a corregir:
```
{actual}
```"""
        resp = client.generar_texto(prompt, log=log)
        candidato = limpiar_bloques_codigo(resp)

        ok_doc, err_doc = _validar_nosql_docker(candidato, lenguaje)
        if ok_doc:
            log(f"[Fase 1] Script {lenguaje.upper()} corregido y verificado en Docker (intento {intento}/{max_reintentos}).")
            return {
                "sql_corregido": candidato,
                "hubo_errores": True,
                "resuelto_determinista": False,
                "correcciones_deterministas": [],
                "categoria_error": f"error_{lenguaje}",
                "intentos": intento,
                "errores_detectados": errores_detectados,
                "diff": generar_diff_sql(codigo_original, candidato),
            }

        actual = candidato
        ultimo_error = err_doc or "Error desconocido en Docker."
        errores_detectados.append(f"Intento {intento} ({lenguaje}): {ultimo_error}")
        log(f"[Fase 1] Reintento {intento}/{max_reintentos} falló en {lenguaje.upper()}: {ultimo_error}")

    raise RuntimeError(
        f"No se pudo corregir el script {lenguaje.upper()} tras {max_reintentos} intentos: {ultimo_error}"
    )


def agente_poblar_nosql(
    client: GeminiAgentClient,
    esquema: Dict[str, Any],
    datos_actuales: Dict[str, List[Dict[str, Any]]],
    lenguaje: Lenguaje,
    registros_por_tabla: int,
    log: LogFn,
    max_reintentos: int = 3,
) -> Dict[str, Any]:
    """
    Fase 3 para orígenes NoSQL: genera datos sintéticos realistas (N por entidad/colección)
    y los materializa en el contenedor origen para tener un dataset completo y consistente.
    """
    ultimo_error = ""
    for intento in range(1, max_reintentos + 1):
        log(
            f"[Fase 3 - {lenguaje.upper()}] Poblando {registros_por_tabla} registros sintéticos/entidad "
            f"(intento {intento}/{max_reintentos})..."
        )
        if lenguaje == "mongodb":
            prompt = f"""Eres un ingeniero de datos senior en MongoDB.
A partir del siguiente esquema y datos existentes, genera colecciones completas con EXACTAMENTE {registros_por_tabla} documentos realistas en español por cada colección.
Conserva coherencia de identificadores entre colecciones y mantén los campos/subdocumentos del esquema.
Devuelve ÚNICAMENTE JSON válido:
{{
  "justificacion_modelado": "Poblado sintético coherente en MongoDB origen.",
  "colecciones": {{ "coleccion": [ {{ ... }} ] }},
  "consultas_equivalentes": [
    {{ "sql_original": "db.<col>.find().limit(5)", "coleccion": "<col>", "pipeline": [ {{ "$limit": 5 }} ] }}
  ]
}}
Esquema: {json.dumps(esquema, indent=2, ensure_ascii=False)}
Datos actuales: {json.dumps(datos_actuales, indent=2, ensure_ascii=False)}
{f"ERROR ANTERIOR: {ultimo_error}" if ultimo_error else ""}"""
            try:
                plan = client.generar_json(prompt, log=log)
                res_mongo = aplicar_plan_mongodb(plan, log=log, estricto_consultas=(intento < max_reintentos))
                inspeccion = materializar_e_inspeccionar_mongodb(
                    json.dumps(plan["colecciones"], ensure_ascii=False), log=log
                )
                return {
                    "conteos_sql": inspeccion["conteos"],
                    "datos_sql": inspeccion["datos_origen"],
                    "resultados_sql": [
                        {
                            "consulta": q.get("consulta_mongo", ""),
                            "filas": q.get("resultados", []),
                            **({"error": q["error"]} if "error" in q else {}),
                        }
                        for q in res_mongo.get("consultas", [])
                    ],
                    "consultas_efectivas": inspeccion["consultas_usuario"],
                    "resumen_origen": res_mongo,
                }
            except Exception as exc:
                ultimo_error = str(exc)
                if intento == max_reintentos:
                    raise RuntimeError(f"Error poblando MongoDB: {ultimo_error}") from exc

        elif lenguaje == "cassandra":
            prompt = f"""Eres un ingeniero de datos senior en Apache Cassandra (CQL 3).
Genera las sentencias CREATE TABLE e INSERT INTO para poblar EXACTAMENTE {registros_por_tabla} filas realistas en español por tabla.
Devuelve ÚNICAMENTE JSON válido:
{{
  "justificacion_modelado": "Poblado sintético en Cassandra origen.",
  "create_tables": ["CREATE TABLE IF NOT EXISTS ...;"],
  "inserts": ["INSERT INTO ... VALUES (...);"],
  "consultas_cql": [{{ "sql_original": "SELECT * FROM ... LIMIT 5;", "cql": "SELECT * FROM ... LIMIT 5;" }}]
}}
Esquema: {json.dumps(esquema, indent=2, ensure_ascii=False)}
Datos actuales: {json.dumps(datos_actuales, indent=2, ensure_ascii=False)}
{f"ERROR ANTERIOR: {ultimo_error}" if ultimo_error else ""}"""
            try:
                plan = client.generar_json(prompt, log=log)
                res_cass = aplicar_plan_cassandra(plan, log=log, estricto_consultas=(intento < max_reintentos))
                script_total = "\n".join(plan.get("create_tables", []) + plan.get("inserts", []))
                inspeccion = materializar_e_inspeccionar_cassandra(script_total, log=log)
                return {
                    "conteos_sql": inspeccion["conteos"],
                    "datos_sql": inspeccion["datos_origen"],
                    "resultados_sql": [
                        {
                            "consulta": q.get("cql", ""),
                            "filas": [{"salida_cqlsh": q.get("salida_cqlsh", "")}],
                            **({"error": q["error"]} if "error" in q else {}),
                        }
                        for q in res_cass.get("consultas", [])
                    ],
                    "consultas_efectivas": inspeccion["consultas_usuario"],
                    "resumen_origen": res_cass,
                }
            except Exception as exc:
                ultimo_error = str(exc)
                if intento == max_reintentos:
                    raise RuntimeError(f"Error poblando Cassandra: {ultimo_error}") from exc

        elif lenguaje == "neo4j":
            prompt = f"""Eres un ingeniero de datos senior en Neo4j (Cypher).
Genera sentencias Cypher en `nodos` y `relaciones` para poblar EXACTAMENTE {registros_por_tabla} nodos realistas en español por cada etiqueta principal, con relaciones dirigidas coherentes entre ellos.
Devuelve ÚNICAMENTE JSON válido:
{{
  "justificacion_modelado": "Poblado sintético de grafo en Neo4j origen.",
  "nodos": ["CREATE (:Etiqueta {{id: 1, ...}})"],
  "relaciones": ["MATCH (a:Etiqueta {{id: 1}}), (b:Otra {{id: 1}}) CREATE (a)-[:REL]->(b)"],
  "consultas_cypher": [{{ "sql_original": "MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 10", "cypher": "MATCH (n)-[r]->(m) RETURN labels(n)[0] AS origen, type(r) AS rel, labels(m)[0] AS destino LIMIT 10" }}]
}}
Esquema: {json.dumps(esquema, indent=2, ensure_ascii=False)}
Datos actuales: {json.dumps(datos_actuales, indent=2, ensure_ascii=False)}
{f"ERROR ANTERIOR: {ultimo_error}" if ultimo_error else ""}"""
            try:
                plan = client.generar_json(prompt, log=log)
                res_neo = aplicar_plan_neo4j(plan, log=log, estricto_consultas=(intento < max_reintentos))
                script_total = ";\n".join(plan.get("nodos", []) + plan.get("relaciones", [])) + ";"
                inspeccion = materializar_e_inspeccionar_neo4j(script_total, log=log)
                return {
                    "conteos_sql": inspeccion["conteos"],
                    "datos_sql": inspeccion["datos_origen"],
                    "resultados_sql": [
                        {
                            "consulta": q.get("cypher", ""),
                            "filas": q.get("resultados", []),
                            **({"error": q["error"]} if "error" in q else {}),
                        }
                        for q in res_neo.get("consultas", [])
                    ],
                    "consultas_efectivas": inspeccion["consultas_usuario"],
                    "resumen_origen": res_neo,
                }
            except Exception as exc:
                ultimo_error = str(exc)
                if intento == max_reintentos:
                    raise RuntimeError(f"Error poblando Neo4j: {ultimo_error}") from exc

    raise RuntimeError(f"Lenguaje NoSQL no soportado para poblado: {lenguaje}")


def agente_migrar_nosql_a_sql(
    client: GeminiAgentClient,
    esquema_origen: Dict[str, Any],
    datos_origen: Dict[str, List[Dict[str, Any]]],
    dialecto_destino: Dialecto,
    log: LogFn,
    max_reintentos: int = 3,
) -> Dict[str, Any]:
    """Traduce un modelo y dataset NoSQL hacia tablas normalizadas 3FN en PostgreSQL o MySQL Docker."""
    ultimo_error = ""
    for intento in range(1, max_reintentos + 1):
        log(
            f"[Migración a SQL ({dialecto_destino.upper()})] Generando esquema 3FN + INSERTs "
            f"(intento {intento}/{max_reintentos})..."
        )
        prompt = f"""Eres un arquitecto DBA senior experto en {dialecto_destino.upper()}.
Transforma el siguiente modelo y datos NoSQL a un esquema relacional normalizado (3FN) en {dialecto_destino.upper()} con llaves primarias (PK), llaves foráneas (FK), sentencias INSERT con los datos reales y 1 consulta SELECT de verificación.

REGLAS:
1. Devuelve ÚNICAMENTE código SQL válido para {dialecto_destino.upper()}, sin explicaciones.
2. No uses CREATE DATABASE ni USE.
3. Inserta primero tablas padre y luego tablas hijo respetando todas las FKs.

Esquema origen NoSQL:
{json.dumps(esquema_origen, indent=2, ensure_ascii=False)}

Datos origen NoSQL:
{json.dumps(datos_origen, indent=2, ensure_ascii=False)}

{f"ERROR SQL ANTERIOR (corrígelo): {ultimo_error}" if ultimo_error else ""}"""

        sql_generado = limpiar_bloques_codigo(client.generar_texto(prompt, log=log))
        ok, err = validar_en_docker(sql_generado, dialecto_destino)
        if not ok:
            ultimo_error = err or "Error al validar SQL destino."
            log(f"[Migración a SQL] Intento {intento}/{max_reintentos} falló: {ultimo_error}")
            continue

        consultas = materializar_ddl_y_rutinas(sql_generado, dialecto_destino, log)
        esquema_sql = inspeccionar_esquema(dialecto_destino, log)
        resultados = ejecutar_consultas_sql(consultas, esquema_sql, dialecto_destino, log)
        datos_reales = extraer_datos_reales(esquema_sql, dialecto_destino)
        conteos = {t: len(filas) for t, filas in datos_reales.items()}
        log(f"[Migración a SQL ({dialecto_destino.upper()})] Verificadas {len(conteos)} tablas: {json.dumps(conteos)}")
        return {
            "dialecto": dialecto_destino,
            "sql_generado": sql_generado,
            "esquema": esquema_sql,
            "conteos": conteos,
            "resultados": resultados,
        }

    raise RuntimeError(
        f"No se pudo migrar a {dialecto_destino.upper()} tras {max_reintentos} intentos: {ultimo_error}"
    )
