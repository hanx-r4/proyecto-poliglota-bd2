"""Configuración centralizada de conexiones, modelos Gemini y patrones SQL estrictos."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Literal, Tuple

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

Dialecto = Literal["mysql", "postgres"]
Lenguaje = Literal["mysql", "postgres", "mongodb", "cassandra", "neo4j"]
LENGUAJES_SQL = ("mysql", "postgres")
LENGUAJES_NOSQL = ("mongodb", "cassandra", "neo4j")

# --- Límites de validación para generación sintética ---
MIN_REGISTROS_POR_TABLA = 1
MAX_REGISTROS_POR_TABLA = 50
DEFAULT_REGISTROS_POR_TABLA = 5

# --- Configuración de Google Gemini (API gratuita) ---
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
GEMINI_FALLBACK_MODEL: str = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
GEMINI_MAX_RETRIES: int = int(os.getenv("GEMINI_MAX_RETRIES", "5"))

# --- Configuración de Motores Relacionales (Docker Sandbox) ---
SQL_CONFIG: Dict[str, Dict[str, object]] = {
    "postgres": {
        "host": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "port": int(os.getenv("POSTGRES_PORT", "5433")),
        "user": os.getenv("POSTGRES_USER", "admin"),
        "password": os.getenv("POSTGRES_PASSWORD", "secret"),
        "dbname": os.getenv("POSTGRES_DB", "sandbox"),
    },
    "mysql": {
        "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
        "port": int(os.getenv("MYSQL_PORT", "3307")),
        "user": os.getenv("MYSQL_USER", "root"),
        "password": os.getenv("MYSQL_PASSWORD", "secret"),
        "database": os.getenv("MYSQL_DB", "sandbox"),
    },
}

# --- Configuración de Motores NoSQL (Docker Destinos) ---
MONGO_URI: str = os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017/")
MONGO_DB: str = os.getenv("MONGO_DB", "migracion_poliglota")

CASSANDRA_CONTAINER: str = os.getenv("CASSANDRA_CONTAINER", "poliglota_cassandra")
CASSANDRA_KEYSPACE: str = os.getenv("CASSANDRA_KEYSPACE", "migracion_poliglota")

NEO4J_URI: str = os.getenv("NEO4J_URI", "bolt://127.0.0.1:7687")
NEO4J_AUTH: Tuple[str, str] = (
    os.getenv("NEO4J_USER", "neo4j"),
    os.getenv("NEO4J_PASSWORD", "secret123"),
)

# --- Patrones estrictos ponderados para detección de dialecto: (regex, peso, etiqueta) ---
PATRONES_MYSQL: List[Tuple[str, int, str]] = [
    (r"`[a-zA-Z_][a-zA-Z0-9_$]*`", 5, "identificador con backticks"),
    (r"\bAUTO_INCREMENT\b", 5, "AUTO_INCREMENT"),
    (r"\bENGINE\s*=\s*(?:InnoDB|MyISAM|MEMORY)\b", 5, "ENGINE=..."),
    (r"\b(?:DEFAULT\s+)?(?:CHARACTER\s+SET|CHARSET)\s*=\s*\w+", 5, "DEFAULT CHARSET"),
    (r"\bON\s+DUPLICATE\s+KEY\s+UPDATE\b", 5, "ON DUPLICATE KEY UPDATE"),
    (r"\bDELIMITER\s+\S+", 5, "DELIMITER (procedimientos)"),
    (r"\bSHOW\s+(?:TABLES|DATABASES|COLUMNS|CREATE\s+TABLE)\b", 5, "SHOW ..."),
    (r"\bUNSIGNED\b", 5, "UNSIGNED"),
    (r"\bENUM\s*\(", 4, "tipo ENUM(...)"),
    (r"\b(?:TINYINT|MEDIUMINT|LONGTEXT|MEDIUMTEXT)\b", 3, "tipos MySQL"),
    (r"\b(?:IFNULL|GROUP_CONCAT|DATE_FORMAT|LAST_INSERT_ID)\s*\(", 3, "funciones MySQL"),
    (r"\bLIMIT\s+\d+\s*,\s*\d+\b", 3, "LIMIT offset, count"),
    (r"\bDATETIME(?:\s*\(\d+\))?\b", 1, "DATETIME"),
    (r"\bUSE\s+[`'\"]?[a-zA-Z_]\w*[`'\"]?\s*;", 1, "USE db;"),
]

PATRONES_POSTGRES: List[Tuple[str, int, str]] = [
    (r"\b(?:SMALLSERIAL|SERIAL|BIGSERIAL)\b", 5, "SERIAL / BIGSERIAL"),
    (r"::[a-zA-Z_][a-zA-Z0-9_\[\]]*", 5, "cast ::tipo"),
    (r"\bILIKE\b", 5, "ILIKE"),
    (r"\bON\s+CONFLICT\b", 5, "ON CONFLICT"),
    (r"\bCREATE\s+EXTENSION\b", 5, "CREATE EXTENSION"),
    (r"\$[a-zA-Z_]*\$.*?\$[a-zA-Z_]*\$", 5, "bloque dollar-quoted $$...$$"),
    (r"\bLANGUAGE\s+plpgsql\b", 5, "LANGUAGE plpgsql"),
    (r"\b(?:JSONB|BYTEA|TIMESTAMPTZ|UUID)\b", 5, "tipos nativos Postgres"),
    (r"\bRETURNING\s+(?:\*|[a-zA-Z_]\w*)", 3, "RETURNING"),
    (r"\b(?:STRING_AGG|ARRAY_AGG|DATE_TRUNC)\s*\(", 3, "funciones Postgres"),
    (r"\b(?:VARCHAR\s*\(\d+\)|TEXT|INT(?:EGER)?)\s*\[\s*\]", 3, "arrays tipo[]"),
    (
        r"\bGENERATED\s+(?:ALWAYS|BY\s+DEFAULT)\s+AS\s+IDENTITY\b",
        2,
        "GENERATED AS IDENTITY",
    ),
]

PATRONES_MONGODB: List[Tuple[str, int, str]] = [
    (
        r"\bdb\.[a-zA-Z_][a-zA-Z0-9_]*\.(?:insertOne|insertMany|find|findOne|aggregate|updateOne|updateMany|deleteOne|deleteMany|replaceOne|createCollection|createIndex|drop|countDocuments|bulkWrite)\s*\(",
        9,
        "operación db.<coleccion>.<metodo>()",
    ),
    (r"\bdb\.getCollection\s*\(", 8, "db.getCollection(...)"),
    (r"\b(?:ObjectId|ISODate|NumberDecimal|NumberInt|NumberLong)\s*\(", 7, "tipos BSON (ObjectId/ISODate)"),
    (
        r'["\']?\$(?:match|group|lookup|unwind|project|sort|limit|skip|set|unset|push|pull|addToSet|inc|elemMatch|regex|expr|sum|avg|first|last|gte|lte|gt|lt|ne|in|nin|and|or)\b',
        5,
        "operador MongoDB ($...)",
    ),
    (r"\bshow\s+(?:collections|dbs|databases)\b", 7, "show collections / dbs"),
    (r'["\']?_id["\']?\s*:', 5, "campo documental _id"),
    (r"(?m)^\s*use\s+[a-zA-Z_][a-zA-Z0-9_-]*\s*$", 3, "use <db> (mongosh)"),
]

PATRONES_CASSANDRA: List[Tuple[str, int, str]] = [
    (r"\b(?:CREATE|DROP|ALTER)\s+KEYSPACE\b", 9, "KEYSPACE (Cassandra CQL)"),
    (r"\bWITH\s+replication\s*=\s*\{", 9, "WITH replication = {...}"),
    (r"\b(?:SimpleStrategy|NetworkTopologyStrategy)\b", 8, "estrategia replicación CQL"),
    (r"\bWITH\s+CLUSTERING\s+ORDER\s+BY\b", 8, "CLUSTERING ORDER BY"),
    (r"\bPRIMARY\s+KEY\s*\(\s*\([^)]+\)", 8, "Partition Key compuesta ((...))"),
    (r"\bALLOW\s+FILTERING\b", 7, "ALLOW FILTERING"),
    (r"\bUSING\s+TTL\b", 6, "USING TTL"),
    (r"\bDESCRIBE\s+(?:KEYSPACES|KEYSPACE|TABLES|TABLE)\b", 7, "DESCRIBE CQL"),
    (r"\b(?:timeuuid|frozen\s*<|map\s*<|set\s*<|list\s*<|tuple\s*<|varint)\b", 6, "tipos nativos CQL"),
]

PATRONES_NEO4J: List[Tuple[str, int, str]] = [
    (r"\b(?:OPTIONAL\s+)?MATCH\s*\(", 9, "MATCH (...) (Cypher)"),
    (r"\bDETACH\s+DELETE\b", 9, "DETACH DELETE (Cypher)"),
    (r"\bMERGE\s*\(", 8, "MERGE (...) (Cypher)"),
    (r"\bCREATE\s*\(\s*[a-zA-Z_]*\s*:[A-Za-z_][A-Za-z0-9_]*", 8, "CREATE (:Etiqueta) (Cypher)"),
    (
        r"-\s*\[\s*[a-zA-Z_]*\s*:[A-Za-z_][A-Za-z0-9_]*[^\]]*\]\s*->|<-\s*\[\s*[a-zA-Z_]*\s*:[A-Za-z_][A-Za-z0-9_]*[^\]]*\]\s*-",
        9,
        "relación dirigida Cypher -[:REL]->",
    ),
    (r"\bUNWIND\b", 6, "UNWIND (Cypher)"),
    (r"\bRETURN\b", 4, "RETURN (Cypher)"),
    (r"\bCREATE\s+CONSTRAINT\b.*?\bFOR\s*\(", 7, "CREATE CONSTRAINT ... FOR (...)"),
    (r"\bCALL\s+(?:apoc|db)\.", 7, "CALL apoc./db."),
]


def obtener_api_key() -> str:
    """Obtiene la GEMINI_API_KEY recargando el archivo .env por si cambió en tiempo de ejecución."""
    load_dotenv(BASE_DIR / ".env", override=False)
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or key.startswith("TU_CLAVE_"):
        return ""
    return key
