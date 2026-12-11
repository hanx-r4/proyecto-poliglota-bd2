"""Agentes IA de migración NoSQL: Fase 4 (MongoDB), Fase 5 (Cassandra) y Fase 6 (Neo4j)."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List

from core.agents.gemini_client import GeminiAgentClient
from core.db.cassandra_repo import aplicar_plan_cassandra
from core.db.mongo_repo import aplicar_plan_mongodb
from core.db.neo4j_repo import aplicar_plan_neo4j

LogFn = Callable[[str], None]


def agente_migrar_mongodb(
    client: GeminiAgentClient,
    esquema: Dict[str, Any],
    datos_sql: Dict[str, List[Dict[str, Any]]],
    consultas_sql: List[str],
    log: LogFn,
    max_reintentos: int = 3,
    codigo_origen: str = "",
) -> Dict[str, Any]:
    """Fase 4: Modelado documental en MongoDB (embebido 1:N vs referencia N:M) + DML + pipelines equivalentes."""
    ultimo_error = ""
    bloque_origen = (
        f"\nScript origen completo (traduce también sus UPDATE/DELETE y consultas reales):\n```\n{codigo_origen}\n```\n"
        if codigo_origen
        else ""
    )
    for intento in range(1, max_reintentos + 1):
        prompt = f"""Eres un arquitecto senior experto en MongoDB (modelado documental, CRUD y pipelines de agregación).

TAREAS:
1. Analiza el esquema verificado, los registros reales y el script origen completo.
2. Diseña colecciones óptimas para MongoDB:
   - Embebe relaciones 1:N fuertes como arreglos de subdocumentos dentro del documento padre cuando tenga sentido semántico.
   - Referencia por identificador (y usa $lookup en consultas si hace falta) para relaciones N:M o entidades principales independientes.
   - Conserva TODOS los registros reales sin omitir datos.
3. Si el script origen incluye operaciones de actualización o eliminación (`UPDATE`, `DELETE`, `updateMany`, `deleteMany`, `SET`, `DETACH DELETE`), tradúcelas TODAS a sentencias válidas de `mongosh` en el arreglo `operaciones_dml`.
4. Traduce CADA consulta real del script origen (`consultas_sql`) a un pipeline de agregación válido de MongoDB (`aggregate([...])`).
5. Redacta una `justificacion_modelado` técnica, clara y detallada.

Devuelve ÚNICAMENTE un objeto JSON válido con esta estructura exacta:
{{
  "justificacion_modelado": "Explicación técnica detallada de qué se embebió, qué se referenció y por qué.",
  "colecciones": {{
    "nombre_coleccion_1": [ {{ "...campos..." }} ]
  }},
  "operaciones_dml": [
    {{
      "origen": "UPDATE / DELETE original...",
      "operacion_mongo": "db.nombre_coleccion_1.updateMany({{ ... }}, {{ $set: {{ ... }} }});",
      "nota": "Breve explicación de la actualización/eliminación equivalente."
    }}
  ],
  "consultas_equivalentes": [
    {{
      "sql_original": "Consulta original...",
      "coleccion": "nombre_coleccion_1",
      "pipeline": [ {{ "$match": {{}} }}, {{ "$limit": 10 }} ]
    }}
  ]
}}

Esquema verificado:
{json.dumps(esquema, indent=2, ensure_ascii=False)}

Datos reales extraídos del motor origen:
{json.dumps(datos_sql, indent=2, ensure_ascii=False)}

Consultas a traducir:
{json.dumps(consultas_sql, indent=2, ensure_ascii=False)}
{bloque_origen}
{f"ERROR ANTERIOR A CORREGIR: {ultimo_error}" if ultimo_error else ""}
"""
        log(f"[Fase 4 - MongoDB] Diseñando colecciones, DML y pipelines con Gemini (intento {intento}/{max_reintentos})...")
        try:
            plan = client.generar_json(prompt, log=log)
            return aplicar_plan_mongodb(
                plan,
                log=log,
                estricto_consultas=(intento < max_reintentos),
            )
        except Exception as exc:
            ultimo_error = str(exc)
            log(f"[Fase 4 - MongoDB] Reintento {intento}/{max_reintentos} falló: {ultimo_error}")
            if intento == max_reintentos:
                raise RuntimeError(
                    f"Error al migrar a MongoDB tras {max_reintentos} intentos: {ultimo_error}"
                ) from exc

    raise RuntimeError("Error inesperado en agente_migrar_mongodb.")


def agente_migrar_cassandra(
    client: GeminiAgentClient,
    esquema: Dict[str, Any],
    datos_sql: Dict[str, List[Dict[str, Any]]],
    consultas_sql: List[str],
    log: LogFn,
    max_reintentos: int = 3,
    codigo_origen: str = "",
) -> Dict[str, Any]:
    """Fase 5: Modelado columnar desnormalizado (query-driven) + DML UPDATE/DELETE + consultas CQL 3."""
    ultimo_error = ""
    bloque_origen = (
        f"\nScript origen completo (traduce TODAS sus operaciones: tablas, inserts, UPDATE/DELETE y consultas reales):\n```\n{codigo_origen}\n```\n"
        if codigo_origen
        else ""
    )
    for intento in range(1, max_reintentos + 1):
        prompt = f"""Eres un arquitecto senior experto en Apache Cassandra (CQL 3, modelado query-driven).

TAREAS:
1. Diseña tablas CQL desnormalizadas orientadas a consultas (SIN JOINs ni FOREIGN KEYs), pensadas para responder las consultas reales del script origen (p. ej. si el script filtra por categoría, país, stock, edad o ordena por precio, modela tablas/clustering keys adecuadas o usa `ALLOW FILTERING` solo cuando sea inevitable).
2. Define claves primarias válidas de Cassandra (`PRIMARY KEY ((partition_key), clustering_col)` o `PRIMARY KEY (partition_key, clustering_col)`) que eviten sobreescribir registros.
3. Usa ÚNICAMENTE tipos de datos CQL 3 válidos: `int`, `bigint`, `text`, `decimal`, `double`, `boolean`, `timestamp`, `date`, `uuid`.
   - Para `timestamp`, usa formato ISO `'YYYY-MM-DD HH:MM:SS'` o `'YYYY-MM-DDTHH:MM:SSZ'`.
   - Para `date`, usa `'YYYY-MM-DD'`.
   - Escapa comillas simples dentro de strings duplicándolas `''`.
   - NO incluyas `CREATE KEYSPACE` ni `USE` en `create_tables`, `inserts` ni `operaciones_dml`.
4. Genera las sentencias `CREATE TABLE IF NOT EXISTS ...;` y TODOS los `INSERT INTO ... VALUES (...);` con los datos reales.
5. **ACTUALIZACIONES Y ELIMINACIONES (`operaciones_dml`):** Si el script origen contiene `UPDATE`, `DELETE`, `updateOne`, `updateMany`, `deleteOne`, `deleteMany` o `SET`/`DETACH DELETE`, tradúcelas TODAS a sentencias CQL 3 válidas y ejecutables en `cqlsh`:
   - REGLA CQL 3 CRÍTICA: En Cassandra, `UPDATE` y `DELETE` EXIGEN especificar la `PRIMARY KEY` completa con `=` en la cláusula `WHERE` (NO se permite `WHERE campo_no_pk > 0`, NO se puede modificar una columna que forme parte de la `PRIMARY KEY`, y NO se permite `SET stock = stock + 10` sobre columnas `int`, porque los incrementos solo aplican a columnas `counter`). Usa asignaciones explícitas filtrando por PK completa (ej. `UPDATE videojuegos SET stock = 30 WHERE id = 101;`), explicando brevemente en `nota` la adaptación a CQL 3.
   - NO borres registros válidos: si un `DELETE`/`deleteMany` original eliminaba registros inválidos que ya fueron purgados en la Fase 2 (p. ej. `total < 0`), apunta el `DELETE` CQL al ID del registro inválido original (ej. `DELETE FROM compras WHERE usuario_id = 5 AND id = 'compra_invalida';`), que es 100% válido e idempotente en Cassandra sin destruir filas válidas antes de las consultas.
6. Traduce CADA consulta real del script origen (`consultas_sql`) a una sentencia `SELECT` válida y ejecutable en CQL 3 (NOTA: en Cassandra `ORDER BY` solo aplica a Clustering Columns cuando se filtra por Partition Key con `=`; si no aplica, omite `ORDER BY` o modela la tabla para esa consulta y explica en `justificacion_modelado`).
7. Redacta una `justificacion_modelado` técnica explicando desnormalización, Partition Keys, Clustering Columns y cómo se adaptaron las actualizaciones/eliminaciones y consultas.

Devuelve ÚNICAMENTE un objeto JSON válido con esta estructura exacta:
{{
  "justificacion_modelado": "Explicación técnica de desnormalización, Partition Keys, Clustering Columns y adaptación DML.",
  "create_tables": [
    "CREATE TABLE IF NOT EXISTS ejemplo (... PRIMARY KEY ((clave), orden));"
  ],
  "inserts": [
    "INSERT INTO ejemplo (...) VALUES (...);"
  ],
  "operaciones_dml": [
    {{
      "origen": "updateMany / deleteMany / UPDATE / DELETE original...",
      "cql": "UPDATE ejemplo SET campo = 'valor' WHERE clave = 1 AND orden = 1;",
      "nota": "Adaptado a CQL 3 especificando PRIMARY KEY completa."
    }}
  ],
  "consultas_cql": [
    {{
      "sql_original": "Consulta original...",
      "cql": "SELECT * FROM ejemplo LIMIT 10;"
    }}
  ]
}}

Esquema verificado:
{json.dumps(esquema, indent=2, ensure_ascii=False)}

Datos reales extraídos del motor origen:
{json.dumps(datos_sql, indent=2, ensure_ascii=False)}

Consultas reales a traducir:
{json.dumps(consultas_sql, indent=2, ensure_ascii=False)}
{bloque_origen}
{f"ERROR CQL ANTERIOR (corrígelo completamente): {ultimo_error}" if ultimo_error else ""}
"""
        log(f"[Fase 5 - Cassandra] Diseñando tablas CQL, DML y consultas con Gemini (intento {intento}/{max_reintentos})...")
        try:
            plan = client.generar_json(prompt, log=log)
            return aplicar_plan_cassandra(
                plan,
                log=log,
                estricto_consultas=(intento < max_reintentos),
            )
        except Exception as exc:
            ultimo_error = str(exc)
            log(f"[Fase 5 - Cassandra] Reintento {intento}/{max_reintentos} falló: {ultimo_error}")
            if intento == max_reintentos:
                raise RuntimeError(
                    f"Error al migrar a Apache Cassandra tras {max_reintentos} intentos: {ultimo_error}"
                ) from exc

    raise RuntimeError("Error inesperado en agente_migrar_cassandra.")


def agente_migrar_neo4j(
    client: GeminiAgentClient,
    esquema: Dict[str, Any],
    datos_sql: Dict[str, List[Dict[str, Any]]],
    consultas_sql: List[str],
    log: LogFn,
    max_reintentos: int = 3,
    codigo_origen: str = "",
) -> Dict[str, Any]:
    """Fase 6: Modelado de grafo de propiedades en Neo4j (nodos, relaciones, DML y consultas Cypher)."""
    ultimo_error = ""
    bloque_origen = (
        f"\nScript origen completo (traduce también sus UPDATE/DELETE y consultas reales):\n```\n{codigo_origen}\n```\n"
        if codigo_origen
        else ""
    )
    for intento in range(1, max_reintentos + 1):
        prompt = f"""Eres un arquitecto senior experto en bases de datos de grafos Neo4j (Cypher).

TAREAS:
1. Transforma las entidades principales en nodos con etiquetas en PascalCase (ej. `:Usuario`, `:Videojuego`, `:Compra`) y sus propiedades reales.
2. Transforma llaves foráneas y tablas/colecciones puente en relaciones dirigidas en MAYUSCULAS_CON_GUION_BAJO (ej. `[:REALIZO]`, `[:CONTIENE {{cantidad: 2}}]`), preservando atributos de intersección como propiedades de la relación.
3. Si el script origen incluye actualizaciones o eliminaciones (`UPDATE`, `DELETE`, `updateMany`, `deleteMany`), tradúcelas TODAS a sentencias Cypher válidas y ejecutables (`MATCH ... SET ...` o `MATCH ... DETACH DELETE ...`) dentro de `operaciones_dml` (que sean idempotentes sobre los datos cargados y NO eliminen nodos válidos cuando el `DELETE` original filtraba registros inválidos como `total < 0`).
4. Traduce CADA consulta real en `consultas_sql` a una consulta Cypher (`MATCH ... RETURN ...`) ejecutable en Neo4j 5.
5. Redacta una `justificacion_modelado` técnica detallando nodos, relaciones y traducciones.

REGLAS ESTRICTAS DE CYPHER:
- Cada elemento en `nodos`, `relaciones` y `operaciones_dml[].cypher` debe ser UNA sola sentencia Cypher ejecutable SIN punto y coma al final.
- Asegúrate de que los nombres de propiedad e IDs coincidan exactamente entre `nodos`, `relaciones` y `operaciones_dml`.
- No uses mapas anidados como valor de propiedad de un nodo o relación (solo primitivos o listas de primitivos).

Devuelve ÚNICAMENTE un objeto JSON válido con esta estructura exacta:
{{
  "justificacion_modelado": "Explicación técnica de nodos, etiquetas, relaciones dirigidas y DML.",
  "nodos": [
    "CREATE (:Cliente {{id: 1, nombre: 'Ana'}})"
  ],
  "relaciones": [
    "MATCH (a:Cliente {{id: 1}}), (b:Pedido {{id: 1}}) CREATE (a)-[:REALIZO]->(b)"
  ],
  "operaciones_dml": [
    {{
      "origen": "UPDATE / DELETE original...",
      "cypher": "MATCH (u:Usuario {{pais: 'Colombia'}}) SET u.nivel = 'Experto'",
      "nota": "Actualización equivalente en Cypher."
    }}
  ],
  "consultas_cypher": [
    {{
      "sql_original": "Consulta original...",
      "cypher": "MATCH (c:Cliente)-[:REALIZO]->(p:Pedido) RETURN c.nombre AS cliente, p.total AS total LIMIT 10"
    }}
  ]
}}

Esquema verificado:
{json.dumps(esquema, indent=2, ensure_ascii=False)}

Datos reales extraídos del motor origen:
{json.dumps(datos_sql, indent=2, ensure_ascii=False)}

Consultas reales a traducir:
{json.dumps(consultas_sql, indent=2, ensure_ascii=False)}
{bloque_origen}
{f"ERROR CYPHER ANTERIOR (corrígelo completamente): {ultimo_error}" if ultimo_error else ""}
"""
        log(f"[Fase 6 - Neo4j] Diseñando grafo, DML y consultas Cypher con Gemini (intento {intento}/{max_reintentos})...")
        try:
            plan = client.generar_json(prompt, log=log)
            return aplicar_plan_neo4j(
                plan,
                log=log,
                estricto_consultas=(intento < max_reintentos),
            )
        except Exception as exc:
            ultimo_error = str(exc)
            log(f"[Fase 6 - Neo4j] Reintento {intento}/{max_reintentos} falló: {ultimo_error}")
            if intento == max_reintentos:
                raise RuntimeError(
                    f"Error al migrar a Neo4j tras {max_reintentos} intentos: {ultimo_error}"
                ) from exc

    raise RuntimeError("Error inesperado en agente_migrar_neo4j.")
