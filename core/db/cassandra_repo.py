"""Capa de persistencia y consultas equivalentes en Apache Cassandra vía Docker cqlsh."""

from __future__ import annotations

import re
import subprocess
from typing import Any, Callable, Dict, List

from core.config import CASSANDRA_CONTAINER, CASSANDRA_KEYSPACE

LogFn = Callable[[str], None]


def ejecutar_cql_docker(script_cql: str, timeout: int = 45) -> str:
    """Ejecuta un script CQL contra el contenedor Cassandra mediante `docker exec -i ... cqlsh`."""
    res = subprocess.run(
        ["docker", "exec", "-i", CASSANDRA_CONTAINER, "cqlsh"],
        input=script_cql,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if res.returncode != 0:
        detalle = (res.stderr or res.stdout or "Error desconocido en cqlsh").strip()
        raise RuntimeError(detalle)
    return res.stdout.strip()


def _asegurar_punto_coma(stmt: str) -> str:
    s = stmt.strip()
    return s if s.endswith(";") else f"{s};"


def _es_comando_keyspace_prohibido(stmt: str) -> bool:
    return bool(re.match(r"^\s*(?:CREATE\s+KEYSPACE|DROP\s+KEYSPACE|USE)\b", stmt, re.IGNORECASE))


def _construir_script_cql_completo(
    create_tables: List[str],
    inserts: List[str],
    dml_items: List[Dict[str, Any]],
    consultas: List[Dict[str, Any]],
) -> str:
    """Ensambla el script CQL 3 completo y ejecutable en cqlsh."""
    secciones: List[str] = [
        "-- ============================================================================",
        f"-- 1. KEYSPACE ({CASSANDRA_KEYSPACE})",
        "-- ============================================================================",
        f"DROP KEYSPACE IF EXISTS {CASSANDRA_KEYSPACE};",
        (
            f"CREATE KEYSPACE {CASSANDRA_KEYSPACE} "
            "WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};"
        ),
        f"USE {CASSANDRA_KEYSPACE};",
        "",
        "-- ============================================================================",
        f"-- 2. CREACIÓN DE TABLAS CQL ({len(create_tables)})",
        "-- ============================================================================",
        "\n\n".join(create_tables),
        "",
        "-- ============================================================================",
        f"-- 3. INSERCIÓN DE REGISTROS ({len(inserts)})",
        "-- ============================================================================",
        "\n".join(inserts),
    ]

    if dml_items:
        bloques_dml: List[str] = []
        for idx, d in enumerate(dml_items, start=1):
            nota = (d.get("nota") or "").strip()
            origen = (d.get("origen") or "").strip().replace("\n", " ")
            cql_stmt = d.get("cql", "")
            enc = f"-- DML #{idx}" + (f": {nota}" if nota else "")
            if origen:
                enc += f"\n-- Origen: {origen[:140]}"
            bloques_dml.append(f"{enc}\n{cql_stmt}")
        secciones.extend(
            [
                "",
                "-- ============================================================================",
                f"-- 4. ACTUALIZACIONES Y ELIMINACIONES EQUIVALENTES ({len(dml_items)})",
                "-- ============================================================================",
                "\n\n".join(bloques_dml),
            ]
        )

    if consultas:
        bloques_q: List[str] = []
        for idx, q in enumerate(consultas, start=1):
            origen = (q.get("sql_original") or "").strip().replace("\n", " ")
            cql_q = q.get("cql", "")
            enc = f"-- Consulta #{idx}" + (f" | Origen: {origen[:140]}" if origen else "")
            bloques_q.append(f"{enc}\n{cql_q}")
        secciones.extend(
            [
                "",
                "-- ============================================================================",
                f"-- 5. CONSULTAS EQUIVALENTES ({len(consultas)})",
                "-- ============================================================================",
                "\n\n".join(bloques_q),
            ]
        )

    return "\n".join(secciones).strip() + "\n"


def aplicar_plan_cassandra(
    plan: Dict[str, Any],
    log: LogFn,
    estricto_consultas: bool = True,
) -> Dict[str, Any]:
    """
    Crea el keyspace, tablas CQL desnormalizadas, inserta los registros, ejecuta y valida
    las operaciones DML equivalentes (UPDATE/DELETE) y las consultas SELECT en Cassandra,
    devolviendo también el script CQL completo listo para copiar o descargar.
    """
    create_tables = [
        _asegurar_punto_coma(s)
        for s in plan.get("create_tables", [])
        if isinstance(s, str) and s.strip() and not _es_comando_keyspace_prohibido(s)
    ]
    inserts = [
        _asegurar_punto_coma(s)
        for s in plan.get("inserts", [])
        if isinstance(s, str) and s.strip() and not _es_comando_keyspace_prohibido(s)
    ]

    if not create_tables:
        raise ValueError("El plan de Cassandra no contiene sentencias CREATE TABLE válidas.")
    if not inserts:
        raise ValueError("El plan de Cassandra no contiene sentencias INSERT INTO para poblar los datos.")

    script_carga = (
        f"DROP KEYSPACE IF EXISTS {CASSANDRA_KEYSPACE};\n"
        f"CREATE KEYSPACE {CASSANDRA_KEYSPACE} "
        f"WITH replication = {{'class': 'SimpleStrategy', 'replication_factor': 1}};\n"
        f"USE {CASSANDRA_KEYSPACE};\n"
        + "\n".join(create_tables)
        + "\n"
        + "\n".join(inserts)
        + "\n"
    )

    ejecutar_cql_docker(script_carga)

    # Ejecutar y validar operaciones DML (UPDATE / DELETE) si existen
    resultados_dml: List[Dict[str, Any]] = []
    errores_dml: List[str] = []
    for item in plan.get("operaciones_dml", []):
        if not isinstance(item, dict):
            continue
        raw_cql = str(item.get("cql", "")).strip()
        if not raw_cql or _es_comando_keyspace_prohibido(raw_cql):
            continue
        cql_stmt = _asegurar_punto_coma(raw_cql)
        origen = str(item.get("origen", "")).strip()
        nota = str(item.get("nota", "")).strip()
        try:
            ejecutar_cql_docker(f"USE {CASSANDRA_KEYSPACE};\n{cql_stmt}\n")
            resultados_dml.append(
                {"origen": origen, "cql": cql_stmt, "nota": nota, "ok": True}
            )
        except Exception as exc:
            errores_dml.append(f"{cql_stmt} -> {exc}")
            resultados_dml.append(
                {"origen": origen, "cql": cql_stmt, "nota": nota, "ok": False, "error": str(exc)}
            )

    if estricto_consultas and errores_dml:
        raise ValueError(
            "Error en operación(es) DML (UPDATE/DELETE) de Cassandra: " + " | ".join(errores_dml)
        )

    resultados_cql: List[Dict[str, Any]] = []
    errores_cql: List[str] = []
    for item in plan.get("consultas_cql", []):
        cql_q = _asegurar_punto_coma(item.get("cql", ""))
        sql_original = item.get("sql_original", "")
        try:
            salida = ejecutar_cql_docker(f"USE {CASSANDRA_KEYSPACE};\n{cql_q}\n")
            resultados_cql.append(
                {
                    "sql_original": sql_original,
                    "cql": cql_q,
                    "salida_cqlsh": salida,
                }
            )
        except Exception as exc:
            errores_cql.append(f"{cql_q} -> {exc}")
            resultados_cql.append(
                {
                    "sql_original": sql_original,
                    "cql": cql_q,
                    "error": str(exc),
                    "salida_cqlsh": "",
                }
            )

    if estricto_consultas and errores_cql:
        raise ValueError(
            "Error en consulta(s) CQL equivalente(s) de Cassandra: " + " | ".join(errores_cql)
        )

    tablas_creadas_describe = ejecutar_cql_docker(
        f"USE {CASSANDRA_KEYSPACE};\nDESCRIBE TABLES;\n"
    )
    script_completo = _construir_script_cql_completo(
        create_tables=create_tables,
        inserts=inserts,
        dml_items=resultados_dml,
        consultas=resultados_cql,
    )

    log(
        f"[Fase 5 - Cassandra] Keyspace '{CASSANDRA_KEYSPACE}': "
        f"{len(create_tables)} tablas CQL, {len(inserts)} inserts, "
        f"{len(resultados_dml)} DML (UPDATE/DELETE) y {len(resultados_cql)} consultas ejecutadas."
    )
    return {
        "keyspace": CASSANDRA_KEYSPACE,
        "justificacion": plan.get("justificacion_modelado", ""),
        "tablas": create_tables,
        "inserts": inserts,
        "operaciones_dml": resultados_dml,
        "total_inserts": len(inserts),
        "describe_tables": tablas_creadas_describe,
        "consultas": resultados_cql,
        "script_completo": script_completo,
    }
