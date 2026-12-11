"""Validación, materialización e inspección real en Docker para scripts origen NoSQL (MongoDB, Cassandra, Neo4j)."""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any, Callable, Dict, List, Optional, Tuple

from neo4j import GraphDatabase
from pymongo import MongoClient

from core.config import (
    CASSANDRA_KEYSPACE,
    MONGO_DB,
    MONGO_URI,
    NEO4J_AUTH,
    NEO4J_URI,
)
from core.db.cassandra_repo import ejecutar_cql_docker

LogFn = Callable[[str], None]

MONGO_CONTAINER = "poliglota_mongo"

_MONGOSH_ERROR_RE = re.compile(
    r"(?:SyntaxError|ReferenceError|TypeError|MongoServerError|MongoBulkWriteError|"
    r"MongoParseError|MongoInvalidArgumentError|BSONError|Uncaught\s+\w+Error)\s*:",
    re.IGNORECASE,
)


def _sanitizar_script_mongosh(script: str) -> str:
    """Elimina directivas de cambio de BD (`use`, `getSiblingDB`) y `show ...` para aislar el sandbox."""
    lineas_limpias: List[str] = []
    for linea in script.splitlines():
        if re.match(r"^\s*use\s+[a-zA-Z0-9_-]+\s*;?\s*$", linea, re.IGNORECASE):
            continue
        if re.match(r"^\s*(?:(?:const|let|var)\s+)?db\s*=\s*db\.getSiblingDB\s*\([^)]*\)\s*;?\s*$", linea, re.IGNORECASE):
            continue
        if re.match(r"^\s*show\s+(?:dbs|databases|collections)\s*;?\s*$", linea, re.IGNORECASE):
            continue
        lineas_limpias.append(linea)
    return "\n".join(lineas_limpias).strip()


def _ejecutar_mongosh_docker(script: str, db_name: str, timeout: int = 30) -> str:
    """Ejecuta un script JS en mongosh dentro del contenedor MongoDB detectando errores reales."""
    res = subprocess.run(
        ["docker", "exec", "-i", MONGO_CONTAINER, "mongosh", "--quiet", db_name],
        input=script + "\n",
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    salida_combinada = "\n".join(part for part in (res.stderr.strip(), res.stdout.strip()) if part)
    if res.returncode != 0 or _MONGOSH_ERROR_RE.search(salida_combinada):
        raise RuntimeError(salida_combinada or "Error ejecutando script en mongosh.")
    return res.stdout.strip()


def validar_mongodb_en_docker(script: str) -> Tuple[bool, Optional[str]]:
    """Valida un script MongoDB (mongosh o JSON de colecciones) en una BD efímera `sandbox_check`."""
    texto = script.strip()
    if not texto:
        return False, "El script de MongoDB está vacío."

    # Caso 1: JSON puro de colecciones
    if texto.startswith(("{", "[")):
        try:
            data = json.loads(texto)
            if not isinstance(data, (dict, list)) or not data:
                return False, "[MongoDB JSON] El JSON debe contener al menos una colección o documento."
            return True, None
        except json.JSONDecodeError as exc:
            return False, f"[MongoDB JSON] Error de sintaxis JSON: {exc}"

    # Caso 2: Script mongosh real en contenedor Docker
    limpio = _sanitizar_script_mongosh(texto)
    if not limpio:
        return False, "[MongoDB Docker] El script no contiene operaciones ejecutables."

    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=4000)
    try:
        client.drop_database("sandbox_check")
        try:
            _ejecutar_mongosh_docker(limpio, "sandbox_check")
            return True, None
        except Exception as exc:
            return False, f"[MongoDB Docker] {exc}"
        finally:
            client.drop_database("sandbox_check")
    finally:
        client.close()


def extraer_operaciones_mongosh(script: str) -> Tuple[List[str], List[str]]:
    """
    Extrae las consultas reales (find, findOne, aggregate, countDocuments) y las
    operaciones DML (updateOne, updateMany, deleteOne, deleteMany, replaceOne)
    desde un script mongosh preservando cada sentencia completa (con o sin `;`).
    """
    consultas: List[str] = []
    operaciones_dml: List[str] = []
    # Dividir por ';' o por nueva sentencia top-level `db.` cuando profundidad ()/{}/[] == 0
    sentencias: List[str] = []
    actual: List[str] = []
    i = 0
    n = len(script)
    en_simple = False
    en_doble = False
    prof = 0
    while i < n:
        ch = script[i]
        if not en_simple and not en_doble:
            if script[i : i + 2] == "//":
                fin = script.find("\n", i + 2)
                i = n if fin == -1 else fin + 1
                continue
            if script[i : i + 2] == "/*":
                fin = script.find("*/", i + 2)
                i = n if fin == -1 else fin + 2
                continue
            if ch in "([{":
                prof += 1
            elif ch in ")]}" and prof > 0:
                prof -= 1
            elif ch == ";" and prof == 0:
                s = "".join(actual).strip()
                if s:
                    sentencias.append(s)
                actual = []
                i += 1
                continue
            elif (
                ch == "\n"
                and prof == 0
                and actual
                and re.match(r"^\s*db\.", script[i + 1 :], re.IGNORECASE)
            ):
                s = "".join(actual).strip()
                if s:
                    sentencias.append(s)
                actual = []
                i += 1
                continue
        if ch == "\\" and (en_simple or en_doble) and i + 1 < n:
            actual.append(script[i : i + 2])
            i += 2
            continue
        if ch == "'" and not en_doble:
            en_simple = not en_simple
        elif ch == '"' and not en_simple:
            en_doble = not en_doble
        actual.append(ch)
        i += 1
    resto = "".join(actual).strip()
    if resto:
        sentencias.append(resto)

    re_query = re.compile(r"\bdb\.[a-zA-Z0-9_]+\.(?:find|findOne|aggregate|countDocuments)\s*\(", re.IGNORECASE)
    re_dml = re.compile(r"\bdb\.[a-zA-Z0-9_]+\.(?:updateOne|updateMany|deleteOne|deleteMany|replaceOne)\s*\(", re.IGNORECASE)

    for s in sentencias:
        if re_query.search(s):
            consultas.append(s + ";")
        elif re_dml.search(s):
            operaciones_dml.append(s + ";")

    return consultas, operaciones_dml


def materializar_e_inspeccionar_mongodb(script: str, log: LogFn) -> Dict[str, Any]:
    """Aplica el script MongoDB validado en `migracion_poliglota` e inspecciona sus colecciones reales."""
    texto = script.strip()
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    try:
        client.drop_database(MONGO_DB)
        db = client[MONGO_DB]

        if texto.startswith(("{", "[")):
            data = json.loads(texto)
            if isinstance(data, list):
                docs = [dict(d) for d in data if isinstance(d, dict)]
                if docs:
                    db["documentos"].insert_many(docs)
            elif isinstance(data, dict):
                if all(isinstance(v, list) for v in data.values()):
                    for col_name, docs in data.items():
                        valid = [dict(d) for d in docs if isinstance(d, dict)]
                        if valid:
                            db[col_name].insert_many(valid)
                else:
                    db["documentos"].insert_one(dict(data))
        else:
            limpio = _sanitizar_script_mongosh(texto)
            _ejecutar_mongosh_docker(limpio, MONGO_DB)

        esquema: Dict[str, Any] = {
            "dialecto": "mongodb",
            "tablas": {},
            "vistas": [],
            "relaciones": [],
            "procedimientos": [],
            "orden_topologico": [],
        }
        datos: Dict[str, List[Dict[str, Any]]] = {}
        conteos: Dict[str, int] = {}

        colecciones = sorted(db.list_collection_names())
        for col_name in colecciones:
            docs = list(db[col_name].find({}))
            docs_json = json.loads(json.dumps(docs, default=str))
            datos[col_name] = docs_json
            conteos[col_name] = len(docs_json)

            campos_tipos: Dict[str, str] = {}
            for d in docs_json:
                for k, v in d.items():
                    if k not in campos_tipos:
                        campos_tipos[k] = type(v).__name__

            esquema["tablas"][col_name] = {
                "columnas": [
                    {"nombre": k, "tipo": t, "nullable": True, "default": None}
                    for k, t in campos_tipos.items()
                ],
                "pk": ["_id"] if "_id" in campos_tipos else [],
                "unique": [],
                "checks": [],
            }

        esquema["orden_topologico"] = colecciones
        consultas_reales, dml_reales = extraer_operaciones_mongosh(texto)
        consultas_finales = consultas_reales or [f"db.{c}.find().limit(5);" for c in colecciones]
        log(
            f"[Fase 2 - MongoDB] Materializadas {len(colecciones)} colecciones reales en '{MONGO_DB}': "
            f"{json.dumps(conteos, ensure_ascii=False)} | "
            f"Consultas detectadas: {len(consultas_reales)} | DML (update/delete): {len(dml_reales)}"
        )
        return {
            "esquema": esquema,
            "datos_origen": datos,
            "conteos": conteos,
            "consultas_usuario": consultas_finales,
            "operaciones_dml_origen": dml_reales,
        }
    finally:
        client.close()


def _limpiar_script_cql_para_sandbox(script: str) -> List[str]:
    """Divide sentencias CQL eliminando CREATE/DROP KEYSPACE y USE para aislar el sandbox."""
    sentencias: List[str] = []
    for raw in script.split(";"):
        stmt = raw.strip()
        if not stmt:
            continue
        # Saltar comentarios puros
        lineas_utiles = [
            ln for ln in stmt.splitlines()
            if ln.strip() and not ln.strip().startswith("--") and not ln.strip().startswith("//")
        ]
        limpio = "\n".join(lineas_utiles).strip()
        if not limpio:
            continue
        if re.match(r"^\s*(?:CREATE\s+KEYSPACE|DROP\s+KEYSPACE|USE|DESCRIBE)\b", limpio, re.IGNORECASE):
            continue
        # Quitar prefijo de keyspace explícito si existía (ej. mi_ks.tabla -> tabla)
        sentencias.append(limpio + ";")
    return sentencias


def validar_cassandra_en_docker(script: str) -> Tuple[bool, Optional[str]]:
    """Valida un script CQL en un keyspace efímero `sandbox_check` dentro de Cassandra Docker."""
    sentencias = _limpiar_script_cql_para_sandbox(script)
    if not sentencias:
        return False, "[Cassandra Docker] No se encontraron sentencias CQL ejecutables."

    cql_prueba = (
        "DROP KEYSPACE IF EXISTS sandbox_check;\n"
        "CREATE KEYSPACE sandbox_check "
        "WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};\n"
        "USE sandbox_check;\n"
        + "\n".join(sentencias)
        + "\n"
    )
    try:
        ejecutar_cql_docker(cql_prueba)
        return True, None
    except Exception as exc:
        return False, f"[Cassandra Docker] {exc}"
    finally:
        try:
            ejecutar_cql_docker("DROP KEYSPACE IF EXISTS sandbox_check;\n")
        except Exception:
            pass


def materializar_e_inspeccionar_cassandra(script: str, log: LogFn) -> Dict[str, Any]:
    """Materializa el script CQL en `migracion_poliglota` e inspecciona system_schema.columns."""
    sentencias = _limpiar_script_cql_para_sandbox(script)
    script_carga = (
        f"DROP KEYSPACE IF EXISTS {CASSANDRA_KEYSPACE};\n"
        f"CREATE KEYSPACE {CASSANDRA_KEYSPACE} "
        "WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};\n"
        f"USE {CASSANDRA_KEYSPACE};\n"
        + "\n".join(sentencias)
        + "\n"
    )
    ejecutar_cql_docker(script_carga)

    meta_raw = ejecutar_cql_docker(
        f"SELECT table_name, column_name, type, kind FROM system_schema.columns "
        f"WHERE keyspace_name = '{CASSANDRA_KEYSPACE}';\n"
    )
    esquema: Dict[str, Any] = {
        "dialecto": "cassandra",
        "tablas": {},
        "vistas": [],
        "relaciones": [],
        "procedimientos": [],
        "orden_topologico": [],
    }
    for linea in meta_raw.splitlines():
        if "|" not in linea or linea.strip().startswith("table_name") or set(linea.strip()) <= set("-+ "):
            continue
        partes = [p.strip() for p in linea.split("|")]
        if len(partes) >= 4:
            tabla, col, tipo, kind = partes[0], partes[1], partes[2], partes[3]
            esquema["tablas"].setdefault(tabla, {"columnas": [], "pk": [], "unique": [], "checks": []})
            esquema["tablas"][tabla]["columnas"].append(
                {"nombre": col, "tipo": tipo, "nullable": kind == "regular", "default": None}
            )
            if kind in ("partition_key", "clustering") and col not in esquema["tablas"][tabla]["pk"]:
                esquema["tablas"][tabla]["pk"].append(col)

    tablas = sorted(esquema["tablas"].keys())
    esquema["orden_topologico"] = tablas

    datos: Dict[str, List[Dict[str, Any]]] = {}
    conteos: Dict[str, int] = {}
    for tabla in tablas:
        salida_json = ejecutar_cql_docker(f"USE {CASSANDRA_KEYSPACE};\nSELECT JSON * FROM {tabla};\n")
        filas: List[Dict[str, Any]] = []
        for ln in salida_json.splitlines():
            s = ln.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    filas.append(json.loads(s))
                except json.JSONDecodeError:
                    pass
        datos[tabla] = filas
        conteos[tabla] = len(filas)

    consultas_reales = [s for s in sentencias if re.match(r"^\s*SELECT\b", s, re.IGNORECASE)]
    dml_reales = [s for s in sentencias if re.match(r"^\s*(?:UPDATE|DELETE)\b", s, re.IGNORECASE)]

    log(
        f"[Fase 2 - Cassandra] Keyspace '{CASSANDRA_KEYSPACE}': "
        f"{len(tablas)} tablas CQL inspeccionadas ({json.dumps(conteos, ensure_ascii=False)}) | "
        f"Consultas: {len(consultas_reales)} | DML: {len(dml_reales)}."
    )
    return {
        "esquema": esquema,
        "datos_origen": datos,
        "conteos": conteos,
        "consultas_usuario": consultas_reales or [f"SELECT * FROM {t} LIMIT 5;" for t in tablas],
        "operaciones_dml_origen": dml_reales,
    }


def _dividir_sentencias_cypher(script: str) -> List[str]:
    """Divide sentencias Cypher por ';' respetando comillas y comentarios // y /* */."""
    sentencias: List[str] = []
    actual: List[str] = []
    i = 0
    n = len(script)
    en_simple = False
    en_doble = False
    while i < n:
        ch = script[i]
        if not en_simple and not en_doble:
            if script[i : i + 2] == "//":
                fin = script.find("\n", i + 2)
                i = n if fin == -1 else fin + 1
                continue
            if script[i : i + 2] == "/*":
                fin = script.find("*/", i + 2)
                i = n if fin == -1 else fin + 2
                continue
            if ch == ";":
                stmt = "".join(actual).strip()
                if stmt:
                    sentencias.append(stmt)
                actual = []
                i += 1
                continue
        if ch == "\\" and (en_simple or en_doble) and i + 1 < n:
            actual.append(script[i : i + 2])
            i += 2
            continue
        if ch == "'" and not en_doble:
            en_simple = not en_simple
        elif ch == '"' and not en_simple:
            en_doble = not en_doble
        actual.append(ch)
        i += 1
    resto = "".join(actual).strip()
    if resto:
        sentencias.append(resto)
    return sentencias


def validar_neo4j_en_docker(script: str) -> Tuple[bool, Optional[str]]:
    """Valida sentencias Cypher dentro de una transacción real con ROLLBACK en Neo4j Docker."""
    sentencias = _dividir_sentencias_cypher(script)
    if not sentencias:
        return False, "[Neo4j Docker] No se encontraron sentencias Cypher ejecutables."

    driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
    try:
        with driver.session() as session:
            tx = session.begin_transaction()
            try:
                for stmt in sentencias:
                    tx.run(stmt).consume()
                tx.rollback()
                return True, None
            except Exception as exc:
                tx.rollback()
                return False, f"[Neo4j Docker] {exc}"
    except Exception as exc:
        return False, f"[Neo4j Docker] {exc}"
    finally:
        driver.close()


def materializar_e_inspeccionar_neo4j(script: str, log: LogFn) -> Dict[str, Any]:
    """Ejecuta el script Cypher en Neo4j e inspecciona etiquetas, propiedades y relaciones reales."""
    sentencias = _dividir_sentencias_cypher(script)
    driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
    try:
        with driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
            for stmt in sentencias:
                session.run(stmt).consume()

            esquema: Dict[str, Any] = {
                "dialecto": "neo4j",
                "tablas": {},
                "vistas": [],
                "relaciones": [],
                "procedimientos": [],
                "orden_topologico": [],
            }
            datos: Dict[str, List[Dict[str, Any]]] = {}
            conteos: Dict[str, int] = {}

            etiquetas = [
                r["etiqueta"]
                for r in session.run(
                    "MATCH (n) UNWIND labels(n) AS etiqueta RETURN DISTINCT etiqueta ORDER BY etiqueta"
                )
            ]
            for etq in etiquetas:
                nodos = [
                    dict(r["props"])
                    for r in session.run(f"MATCH (n:`{etq}`) RETURN properties(n) AS props")
                ]
                nodos_json = json.loads(json.dumps(nodos, default=str))
                datos[etq] = nodos_json
                conteos[etq] = len(nodos_json)

                campos: Dict[str, str] = {}
                for d in nodos_json:
                    for k, v in d.items():
                        if k not in campos:
                            campos[k] = type(v).__name__
                esquema["tablas"][etq] = {
                    "columnas": [
                        {"nombre": k, "tipo": t, "nullable": True, "default": None}
                        for k, t in campos.items()
                    ],
                    "pk": ["id"] if "id" in campos else ([next(iter(campos))] if campos else []),
                    "unique": [],
                    "checks": [],
                }

            rels = session.run(
                """
                MATCH (a)-[r]->(b)
                RETURN DISTINCT labels(a)[0] AS desde, type(r) AS tipo, labels(b)[0] AS hacia
                """
            )
            for r in rels:
                esquema["relaciones"].append(
                    {
                        "desde_tabla": r["desde"] or "Nodo",
                        "desde_columna": r["tipo"],
                        "hacia_tabla": r["hacia"] or "Nodo",
                        "hacia_columna": "id",
                    }
                )

            esquema["orden_topologico"] = etiquetas
            consultas_reales = [
                s for s in sentencias
                if re.search(r"\bRETURN\b", s, re.IGNORECASE) and not re.search(r"\b(?:CREATE|MERGE|SET|DELETE)\b", s, re.IGNORECASE)
            ]
            dml_reales = [
                s for s in sentencias
                if re.search(r"\b(?:SET|DELETE|REMOVE)\b", s, re.IGNORECASE)
            ]
            log(
                f"[Fase 2 - Neo4j] Grafo materializado: {len(etiquetas)} etiquetas "
                f"({json.dumps(conteos, ensure_ascii=False)}) y {len(esquema['relaciones'])} tipos de relación."
            )
            return {
                "esquema": esquema,
                "datos_origen": datos,
                "conteos": conteos,
                "consultas_usuario": consultas_reales or ["MATCH (n)-[r]->(m) RETURN n, type(r) AS relacion, m LIMIT 10"],
                "operaciones_dml_origen": dml_reales,
            }
    finally:
        driver.close()
