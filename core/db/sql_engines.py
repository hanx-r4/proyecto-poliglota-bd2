"""Capa de acceso a motores relacionales (PostgreSQL y MySQL) en Docker."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple
from uuid import UUID

import mysql.connector
import psycopg2

from core.config import Dialecto, SQL_CONFIG
from core.sql_utils import (
    dividir_sentencias_sql,
    es_comando_bd_global,
    es_consulta_o_llamada,
    es_control_transaccion_suelta,
)

LogFn = Callable[[str], None]


def serializar_valor(valor: Any) -> Any:
    """Convierte tipos nativos de SQL (Decimal, date, datetime, UUID, bytes) a tipos JSON."""
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, (datetime, date, time)):
        return valor.isoformat()
    if isinstance(valor, UUID):
        return str(valor)
    if isinstance(valor, (bytes, bytearray, memoryview)):
        return bytes(valor).hex()
    return valor


def conectar_sql(dialecto: Dialecto, database_override: Optional[str] = None):
    """Abre una conexión real al contenedor PostgreSQL o MySQL configurado."""
    cfg = dict(SQL_CONFIG[dialecto])
    if database_override:
        key = "dbname" if dialecto == "postgres" else "database"
        cfg[key] = database_override
    if dialecto == "postgres":
        return psycopg2.connect(connect_timeout=5, **cfg)
    return mysql.connector.connect(connection_timeout=5, **cfg)


def limpiar_sandbox_sql(dialecto: Dialecto) -> None:
    """Reinicia la base de datos sandbox del motor relacional antes de materializar DDL."""
    conn = conectar_sql(dialecto)
    try:
        conn.autocommit = True
        cur = conn.cursor()
        if dialecto == "postgres":
            cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        else:
            db = SQL_CONFIG["mysql"]["database"]
            cur.execute(f"DROP DATABASE IF EXISTS `{db}`;")
            cur.execute(f"CREATE DATABASE `{db}`;")
            cur.execute(f"USE `{db}`;")
        cur.close()
    finally:
        conn.close()


def validar_en_docker(sql: str, dialecto: Dialecto) -> Tuple[bool, Optional[str]]:
    """
    Valida DDL, procedimientos almacenados, DML y consultas directamente contra
    el contenedor Docker real sin dejar efectos persistentes:
    - PostgreSQL: transacción con ROLLBACK garantizado.
    - MySQL: base de datos temporal `sandbox_check` (porque DDL hace commit implícito).
    """
    sentencias = dividir_sentencias_sql(sql, dialecto)
    if not sentencias:
        return False, "No se encontraron sentencias SQL ejecutables."

    if dialecto == "postgres":
        conn = None
        try:
            conn = conectar_sql("postgres")
            conn.autocommit = False
            with conn.cursor() as cur:
                cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
                for stmt in sentencias:
                    if es_comando_bd_global(stmt) or es_control_transaccion_suelta(stmt):
                        continue
                    cur.execute(stmt)
            conn.rollback()
            return True, None
        except Exception as exc:
            if conn:
                conn.rollback()
            return False, f"[PostgreSQL Docker] {exc}"
        finally:
            if conn:
                conn.close()

    # MySQL
    conn = None
    try:
        conn = conectar_sql("mysql")
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute("DROP DATABASE IF EXISTS `sandbox_check`;")
        cur.execute("CREATE DATABASE `sandbox_check`;")
        cur.execute("USE `sandbox_check`;")
        for stmt in sentencias:
            if es_comando_bd_global(stmt) or es_control_transaccion_suelta(stmt):
                continue
            cur.execute(stmt)
            if cur.with_rows:
                cur.fetchall()
            # Consumir posibles conjuntos de resultados secundarios (p. ej. CALL)
            while cur.nextset():
                if cur.with_rows:
                    cur.fetchall()
        cur.execute("DROP DATABASE IF EXISTS `sandbox_check`;")
        cur.close()
        return True, None
    except Exception as exc:
        try:
            if conn and conn.is_connected():
                c2 = conn.cursor()
                c2.execute("DROP DATABASE IF EXISTS `sandbox_check`;")
                c2.close()
        except Exception:
            pass
        return False, f"[MySQL Docker] {exc}"
    finally:
        if conn and conn.is_connected():
            conn.close()


def materializar_ddl_y_rutinas(
    sql_corregido: str,
    dialecto: Dialecto,
    log: LogFn,
) -> List[str]:
    """
    Aplica las sentencias DDL y procedimientos almacenados sobre el sandbox limpio.
    Separa las consultas SELECT/WITH/CALL/SHOW para ejecutarlas tras poblar los datos.
    """
    limpiar_sandbox_sql(dialecto)
    sentencias = dividir_sentencias_sql(sql_corregido, dialecto)
    consultas_usuario: List[str] = []

    conn = conectar_sql(dialecto)
    try:
        if dialecto == "postgres":
            conn.autocommit = False
        cur = conn.cursor()
        aplicadas = 0
        for stmt in sentencias:
            if es_comando_bd_global(stmt) or es_control_transaccion_suelta(stmt):
                continue
            if es_consulta_o_llamada(stmt):
                consultas_usuario.append(stmt)
                continue
            cur.execute(stmt)
            if getattr(cur, "with_rows", False):
                cur.fetchall()
            aplicadas += 1
        conn.commit()
        cur.close()
        log(f"[Fase 2] Materializadas {aplicadas} sentencias DDL/Rutinas en {dialecto.upper()}.")
        log(f"[Fase 2] Consultas SELECT/CALL detectadas en el script: {len(consultas_usuario)}.")
    except Exception as exc:
        conn.rollback()
        raise RuntimeError(f"Error al materializar DDL/Rutinas en {dialecto.upper()}: {exc}") from exc
    finally:
        conn.close()

    return consultas_usuario


def calcular_orden_topologico(
    tablas: List[str],
    relaciones: List[Dict[str, str]],
) -> List[str]:
    """
    Ordena las tablas padre antes que las tablas hijo (algoritmo de Kahn)
    para garantizar integridad referencial en la inserción sintética.
    """
    in_degree: Dict[str, int] = {t: 0 for t in tablas}
    hijos_de: Dict[str, List[str]] = defaultdict(list)

    aristas_vistas = set()
    for rel in relaciones:
        padre = rel["hacia_tabla"]
        hijo = rel["desde_tabla"]
        if padre == hijo or padre not in in_degree or hijo not in in_degree:
            continue
        if (padre, hijo) not in aristas_vistas:
            aristas_vistas.add((padre, hijo))
            hijos_de[padre].append(hijo)
            in_degree[hijo] += 1

    cola = deque(sorted(t for t, deg in in_degree.items() if deg == 0))
    orden: List[str] = []
    while cola:
        actual = cola.popleft()
        orden.append(actual)
        for hijo in sorted(hijos_de[actual]):
            in_degree[hijo] -= 1
            if in_degree[hijo] == 0:
                cola.append(hijo)

    # Si existiera un ciclo de FKs, anexar las tablas restantes sin perder ninguna
    for t in sorted(tablas):
        if t not in orden:
            orden.append(t)
    return orden


def inspeccionar_esquema(dialecto: Dialecto, log: LogFn) -> Dict[str, Any]:
    """
    Consulta information_schema en el contenedor real para extraer tablas, columnas,
    tipos, restricciones (PK, FK, UNIQUE, CHECK), procedimientos/funciones y orden topológico.
    """
    conn = conectar_sql(dialecto)
    esquema: Dict[str, Any] = {
        "dialecto": dialecto,
        "tablas": {},
        "vistas": [],
        "relaciones": [],
        "procedimientos": [],
        "orden_topologico": [],
    }
    try:
        cur = conn.cursor()
        if dialecto == "postgres":
            # Solo tablas base (excluye vistas para no romper TRUNCATE/INSERT en Fase 3)
            cur.execute(
                """
                SELECT c.table_name, c.column_name, c.data_type, c.is_nullable, c.column_default
                FROM information_schema.columns c
                JOIN information_schema.tables t
                  ON c.table_schema = t.table_schema
                 AND c.table_name = t.table_name
                WHERE c.table_schema = 'public'
                  AND t.table_type = 'BASE TABLE'
                ORDER BY c.table_name, c.ordinal_position;
                """
            )
            for tabla, col, tipo, nulo, default in cur.fetchall():
                esquema["tablas"].setdefault(
                    tabla, {"columnas": [], "pk": [], "unique": [], "checks": []}
                )
                esquema["tablas"][tabla]["columnas"].append(
                    {
                        "nombre": col,
                        "tipo": tipo,
                        "nullable": nulo == "YES",
                        "default": default,
                    }
                )

            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'VIEW'
                ORDER BY table_name;
                """
            )
            esquema["vistas"] = [r[0] for r in cur.fetchall()]

            # Primary keys
            cur.execute(
                """
                SELECT tc.table_name, kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                WHERE tc.constraint_type = 'PRIMARY KEY'
                  AND tc.table_schema = 'public'
                ORDER BY tc.table_name, kcu.ordinal_position;
                """
            )
            for tabla, col in cur.fetchall():
                if tabla in esquema["tablas"] and col not in esquema["tablas"][tabla]["pk"]:
                    esquema["tablas"][tabla]["pk"].append(col)

            # Unique constraints
            cur.execute(
                """
                SELECT tc.table_name, kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                WHERE tc.constraint_type = 'UNIQUE'
                  AND tc.table_schema = 'public';
                """
            )
            for tabla, col in cur.fetchall():
                if tabla in esquema["tablas"] and col not in esquema["tablas"][tabla]["unique"]:
                    esquema["tablas"][tabla]["unique"].append(col)

            # Check constraints
            cur.execute(
                """
                SELECT tc.table_name, cc.check_clause
                FROM information_schema.table_constraints tc
                JOIN information_schema.check_constraints cc
                  ON tc.constraint_name = cc.constraint_name
                 AND tc.constraint_schema = cc.constraint_schema
                WHERE tc.constraint_type = 'CHECK'
                  AND tc.table_schema = 'public'
                  AND tc.constraint_name NOT LIKE '%_not_null';
                """
            )
            for tabla, clause in cur.fetchall():
                if tabla in esquema["tablas"] and "IS NOT NULL" not in str(clause):
                    esquema["tablas"][tabla]["checks"].append(str(clause))

            # Foreign keys exactas vía pg_constraint (evita producto cartesiano en FKs compuestas)
            cur.execute(
                """
                SELECT
                    src_tbl.relname AS desde_tabla,
                    src_col.attname AS desde_columna,
                    dst_tbl.relname AS hacia_tabla,
                    dst_col.attname AS hacia_columna
                FROM pg_constraint con
                JOIN pg_namespace ns ON ns.oid = con.connamespace
                JOIN pg_class src_tbl ON src_tbl.oid = con.conrelid
                JOIN pg_class dst_tbl ON dst_tbl.oid = con.confrelid
                JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS src_k(attnum, ord) ON true
                JOIN LATERAL unnest(con.confkey) WITH ORDINALITY AS dst_k(attnum, ord)
                  ON dst_k.ord = src_k.ord
                JOIN pg_attribute src_col
                  ON src_col.attrelid = con.conrelid AND src_col.attnum = src_k.attnum
                JOIN pg_attribute dst_col
                  ON dst_col.attrelid = con.confrelid AND dst_col.attnum = dst_k.attnum
                WHERE con.contype = 'f'
                  AND ns.nspname = 'public'
                ORDER BY src_tbl.relname, con.conname, src_k.ord;
                """
            )
            for t_o, c_o, t_d, c_d in cur.fetchall():
                esquema["relaciones"].append(
                    {
                        "desde_tabla": t_o,
                        "desde_columna": c_o,
                        "hacia_tabla": t_d,
                        "hacia_columna": c_d,
                    }
                )

            # Procedures & Functions
            cur.execute(
                """
                SELECT routine_name, routine_type
                FROM information_schema.routines
                WHERE specific_schema = 'public'
                ORDER BY routine_name;
                """
            )
            for nom, tipo in cur.fetchall():
                esquema["procedimientos"].append({"nombre": nom, "tipo": tipo})

        else:
            db = SQL_CONFIG["mysql"]["database"]
            # Solo tablas base (excluye vistas)
            cur.execute(
                """
                SELECT c.TABLE_NAME, c.COLUMN_NAME, c.COLUMN_TYPE, c.IS_NULLABLE, c.COLUMN_KEY, c.COLUMN_DEFAULT
                FROM information_schema.COLUMNS c
                JOIN information_schema.TABLES t
                  ON c.TABLE_SCHEMA = t.TABLE_SCHEMA
                 AND c.TABLE_NAME = t.TABLE_NAME
                WHERE c.TABLE_SCHEMA = %s
                  AND t.TABLE_TYPE = 'BASE TABLE'
                ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION;
                """,
                (db,),
            )
            for tabla, col, tipo, nulo, key, default in cur.fetchall():
                esquema["tablas"].setdefault(
                    tabla, {"columnas": [], "pk": [], "unique": [], "checks": []}
                )
                esquema["tablas"][tabla]["columnas"].append(
                    {
                        "nombre": col,
                        "tipo": str(tipo),
                        "nullable": nulo == "YES",
                        "default": serializar_valor(default),
                    }
                )
                if key == "PRI" and col not in esquema["tablas"][tabla]["pk"]:
                    esquema["tablas"][tabla]["pk"].append(col)
                elif key == "UNI" and col not in esquema["tablas"][tabla]["unique"]:
                    esquema["tablas"][tabla]["unique"].append(col)

            cur.execute(
                """
                SELECT TABLE_NAME
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = %s
                  AND TABLE_TYPE = 'VIEW'
                ORDER BY TABLE_NAME;
                """,
                (db,),
            )
            esquema["vistas"] = [r[0] for r in cur.fetchall()]

            # Check constraints (MySQL 8.0)
            try:
                cur.execute(
                    """
                    SELECT tc.TABLE_NAME, cc.CHECK_CLAUSE
                    FROM information_schema.TABLE_CONSTRAINTS tc
                    JOIN information_schema.CHECK_CONSTRAINTS cc
                      ON tc.CONSTRAINT_NAME = cc.CONSTRAINT_NAME
                     AND tc.CONSTRAINT_SCHEMA = cc.CONSTRAINT_SCHEMA
                    WHERE tc.TABLE_SCHEMA = %s
                      AND tc.CONSTRAINT_TYPE = 'CHECK';
                    """,
                    (db,),
                )
                for tabla, clause in cur.fetchall():
                    if tabla in esquema["tablas"]:
                        esquema["tablas"][tabla]["checks"].append(str(clause))
            except Exception:
                pass

            # Foreign keys
            cur.execute(
                """
                SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
                FROM information_schema.KEY_COLUMN_USAGE
                WHERE TABLE_SCHEMA = %s
                  AND REFERENCED_TABLE_NAME IS NOT NULL;
                """,
                (db,),
            )
            for t_o, c_o, t_d, c_d in cur.fetchall():
                esquema["relaciones"].append(
                    {
                        "desde_tabla": t_o,
                        "desde_columna": c_o,
                        "hacia_tabla": t_d,
                        "hacia_columna": c_d,
                    }
                )

            # Routines
            cur.execute(
                """
                SELECT ROUTINE_NAME, ROUTINE_TYPE
                FROM information_schema.ROUTINES
                WHERE ROUTINE_SCHEMA = %s
                ORDER BY ROUTINE_NAME;
                """,
                (db,),
            )
            for nom, tipo in cur.fetchall():
                esquema["procedimientos"].append({"nombre": nom, "tipo": tipo})

        cur.close()
    finally:
        conn.close()

    esquema["orden_topologico"] = calcular_orden_topologico(
        list(esquema["tablas"].keys()),
        esquema["relaciones"],
    )

    log(
        f"[Fase 2] Inspección real (information_schema): "
        f"{len(esquema['tablas'])} tablas | {len(esquema['relaciones'])} FKs | "
        f"{len(esquema['procedimientos'])} rutinas | "
        f"Orden topológico: {' -> '.join(esquema['orden_topologico'])}"
    )
    return esquema


def contar_filas_por_tabla(esquema: Dict[str, Any], dialecto: Dialecto) -> Dict[str, int]:
    """Devuelve el conteo actual de registros por tabla en el motor relacional."""
    conteos: Dict[str, int] = {}
    conn = conectar_sql(dialecto)
    try:
        cur = conn.cursor()
        q = '"' if dialecto == "postgres" else "`"
        for tabla in esquema["tablas"]:
            cur.execute(f"SELECT COUNT(*) FROM {q}{tabla}{q};")
            conteos[tabla] = int(cur.fetchone()[0])
        cur.close()
    finally:
        conn.close()
    return conteos


def vaciar_tablas_sql(esquema: Dict[str, Any], dialecto: Dialecto) -> None:
    """Elimina filas existentes respetando orden inverso de FKs antes de re-poblar exactamente N filas."""
    conn = conectar_sql(dialecto)
    try:
        cur = conn.cursor()
        q = '"' if dialecto == "postgres" else "`"
        orden_inverso = list(reversed(esquema.get("orden_topologico") or list(esquema["tablas"].keys())))
        if dialecto == "postgres":
            if orden_inverso:
                tablas_csv = ", ".join(f"{q}{t}{q}" for t in orden_inverso)
                cur.execute(f"TRUNCATE TABLE {tablas_csv} RESTART IDENTITY CASCADE;")
        else:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0;")
            for tabla in orden_inverso:
                cur.execute(f"TRUNCATE TABLE {q}{tabla}{q};")
            cur.execute("SET FOREIGN_KEY_CHECKS = 1;")
        conn.commit()
        cur.close()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ejecutar_inserts_transaccional(
    sql_inserts: str,
    esquema: Dict[str, Any],
    dialecto: Dialecto,
    registros_objetivo: int,
) -> Dict[str, int]:
    """
    Ejecuta las sentencias INSERT generadas dentro de una transacción y valida que
    cada tabla contenga exactamente `registros_objetivo` registros.
    """
    sentencias = dividir_sentencias_sql(sql_inserts, dialecto)
    if not sentencias:
        raise ValueError("El agente poblador no devolvió sentencias INSERT.")

    vaciar_tablas_sql(esquema, dialecto)

    conn = conectar_sql(dialecto)
    try:
        if dialecto == "postgres":
            conn.autocommit = False
        cur = conn.cursor()
        for stmt in sentencias:
            if es_comando_bd_global(stmt) or es_control_transaccion_suelta(stmt):
                continue
            cur.execute(stmt)

        # Sincronizar secuencias SERIAL/IDENTITY en PostgreSQL tras inserts con ID explícito
        if dialecto == "postgres":
            for tabla, meta in esquema["tablas"].items():
                for col_pk in meta.get("pk", []):
                    try:
                        cur.execute(
                            "SELECT pg_get_serial_sequence(%s, %s);",
                            (f'public."{tabla}"', col_pk),
                        )
                        row_seq = cur.fetchone()
                        if row_seq and row_seq[0]:
                            cur.execute(
                                f'SELECT setval(%s, COALESCE((SELECT MAX("{col_pk}") FROM "{tabla}"), 1), true);',
                                (row_seq[0],),
                            )
                    except Exception:
                        pass

        conn.commit()
        cur.close()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    conteos = contar_filas_por_tabla(esquema, dialecto)
    desajustes = {
        tabla: cnt for tabla, cnt in conteos.items() if cnt != registros_objetivo
    }
    if desajustes:
        raise ValueError(
            f"Cantidad de registros inexacta (se solicitaron exactamente {registros_objetivo} por tabla): "
            f"{json.dumps(desajustes, ensure_ascii=False)}"
        )
    return conteos


def extraer_datos_reales(
    esquema: Dict[str, Any],
    dialecto: Dialecto,
) -> Dict[str, List[Dict[str, Any]]]:
    """Extrae todos los registros reales insertados en PostgreSQL/MySQL en formato JSON limpio."""
    datos: Dict[str, List[Dict[str, Any]]] = {}
    conn = conectar_sql(dialecto)
    try:
        cur = conn.cursor()
        q = '"' if dialecto == "postgres" else "`"
        tablas = esquema.get("orden_topologico") or list(esquema["tablas"].keys())
        for tabla in tablas:
            cur.execute(f"SELECT * FROM {q}{tabla}{q};")
            cols = [desc[0] for desc in cur.description]
            filas = [
                {col: serializar_valor(val) for col, val in zip(cols, fila)}
                for fila in cur.fetchall()
            ]
            datos[tabla] = filas
        cur.close()
    finally:
        conn.close()
    return datos


def ejecutar_consultas_sql(
    consultas: List[str],
    esquema: Dict[str, Any],
    dialecto: Dialecto,
    log: LogFn,
) -> List[Dict[str, Any]]:
    """
    Ejecuta las consultas SELECT / WITH / CALL / SHOW presentes en el script original.
    Si el script no incluía consultas explícitas, ejecuta SELECT * FROM tabla LIMIT 5 por tabla.
    """
    q = '"' if dialecto == "postgres" else "`"
    efectivas = list(consultas)
    if not efectivas:
        efectivas = [
            f"SELECT * FROM {q}{t}{q} LIMIT 5;"
            for t in (esquema.get("orden_topologico") or list(esquema["tablas"].keys()))
        ]

    resultados: List[Dict[str, Any]] = []
    conn = conectar_sql(dialecto)
    try:
        cur = conn.cursor()
        for query in efectivas:
            try:
                cur.execute(query)
                if cur.description:
                    cols = [desc[0] for desc in cur.description]
                    filas = [
                        {col: serializar_valor(val) for col, val in zip(cols, fila)}
                        for fila in cur.fetchall()
                    ]
                    # Limpiar resultados adicionales si fue CALL en MySQL
                    if dialecto == "mysql":
                        while cur.nextset():
                            if cur.with_rows:
                                cur.fetchall()
                    resultados.append({"consulta": query, "filas": filas})
                else:
                    conn.commit()
                    resultados.append(
                        {
                            "consulta": query,
                            "filas": [
                                {"mensaje": "Procedimiento/sentencia ejecutada correctamente (sin filas de retorno)."}
                            ],
                        }
                    )
            except Exception as exc:
                conn.rollback()
                resultados.append({"consulta": query, "error": str(exc), "filas": []})
        cur.close()
    finally:
        conn.close()

    log(f"[Fase 3] Ejecutadas {len(resultados)} consultas/procedimientos en {dialecto.upper()}.")
    return resultados
