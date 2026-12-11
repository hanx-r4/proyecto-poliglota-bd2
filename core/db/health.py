"""Verificación de salud (healthcheck) en tiempo real para los 5 motores Docker y Gemini."""

from __future__ import annotations

import subprocess
from typing import Any, Dict

from neo4j import GraphDatabase
from pymongo import MongoClient

from core.config import (
    CASSANDRA_CONTAINER,
    GEMINI_MODEL,
    MONGO_URI,
    NEO4J_AUTH,
    NEO4J_URI,
    obtener_api_key,
)
from core.db.sql_engines import conectar_sql


def verificar_estado_servicios() -> Dict[str, Dict[str, Any]]:
    """Comprueba conectividad real con PostgreSQL, MySQL, MongoDB, Cassandra, Neo4j y API Key."""
    estado: Dict[str, Dict[str, Any]] = {}

    # PostgreSQL
    try:
        conn = conectar_sql("postgres")
        with conn.cursor() as cur:
            cur.execute("SELECT version();")
            ver = str(cur.fetchone()[0]).split(" on ")[0]
        conn.close()
        estado["postgres"] = {"ok": True, "detalle": ver}
    except Exception as exc:
        estado["postgres"] = {"ok": False, "detalle": str(exc)}

    # MySQL
    try:
        conn = conectar_sql("mysql")
        cur = conn.cursor()
        cur.execute("SELECT VERSION();")
        ver = f"MySQL {cur.fetchone()[0]}"
        cur.close()
        conn.close()
        estado["mysql"] = {"ok": True, "detalle": ver}
    except Exception as exc:
        estado["mysql"] = {"ok": False, "detalle": str(exc)}

    # MongoDB
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2500)
        info = client.server_info()
        client.close()
        estado["mongodb"] = {"ok": True, "detalle": f"MongoDB {info.get('version', '?')}"}
    except Exception as exc:
        estado["mongodb"] = {"ok": False, "detalle": str(exc)}

    # Apache Cassandra (cqlsh via Docker)
    try:
        res = subprocess.run(
            ["docker", "exec", CASSANDRA_CONTAINER, "cqlsh", "-e", "SELECT release_version FROM system.local;"],
            text=True,
            capture_output=True,
            timeout=8,
        )
        if res.returncode == 0:
            estado["cassandra"] = {"ok": True, "detalle": f"Cassandra ({CASSANDRA_CONTAINER})"}
        else:
            estado["cassandra"] = {"ok": False, "detalle": (res.stderr or res.stdout).strip()[:160]}
    except Exception as exc:
        estado["cassandra"] = {"ok": False, "detalle": str(exc)}

    # Neo4j
    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
        driver.verify_connectivity()
        driver.close()
        estado["neo4j"] = {"ok": True, "detalle": "Neo4j Bolt activo"}
    except Exception as exc:
        estado["neo4j"] = {"ok": False, "detalle": str(exc)}

    # Gemini API Key
    key = obtener_api_key()
    estado["gemini"] = {
        "ok": bool(key),
        "detalle": f"Configurada ({GEMINI_MODEL})" if key else "Falta GEMINI_API_KEY en .env",
    }

    return estado
