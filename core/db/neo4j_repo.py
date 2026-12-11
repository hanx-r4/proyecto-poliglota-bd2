"""Capa de persistencia y consultas equivalentes en Neo4j (Docker)."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List

from neo4j import GraphDatabase

from core.config import NEO4J_AUTH, NEO4J_URI

LogFn = Callable[[str], None]


def _construir_script_cypher_completo(
    nodos_stmts: List[str],
    relaciones_stmts: List[str],
    dml_items: List[Dict[str, Any]],
    consultas: List[Dict[str, Any]],
) -> str:
    """Ensambla el script Cypher completo y ejecutable en Neo4j Browser / cypher-shell."""
    bloques: List[str] = [
        "// ============================================================================",
        "// 1. LIMPIEZA Y CREACIÓN DE NODOS",
        "// ============================================================================",
        "MATCH (n) DETACH DELETE n;",
        "",
        "\n".join(f"{s};" for s in nodos_stmts),
    ]
    if relaciones_stmts:
        bloques.extend(
            [
                "",
                "// ============================================================================",
                f"// 2. CREACIÓN DE RELACIONES DIRIGIDAS ({len(relaciones_stmts)})",
                "// ============================================================================",
                "\n".join(f"{s};" for s in relaciones_stmts),
            ]
        )
    if dml_items:
        bloques.extend(
            [
                "",
                "// ============================================================================",
                f"// 3. ACTUALIZACIONES Y ELIMINACIONES EQUIVALENTES ({len(dml_items)})",
                "// ============================================================================",
            ]
        )
        for idx, d in enumerate(dml_items, start=1):
            nota = (d.get("nota") or "").strip()
            cypher_stmt = d.get("cypher", "").rstrip(";")
            bloques.append(f"// DML #{idx}" + (f": {nota}" if nota else "") + f"\n{cypher_stmt};")
    if consultas:
        bloques.extend(
            [
                "",
                "// ============================================================================",
                f"// 4. CONSULTAS CYPHER EQUIVALENTES ({len(consultas)})",
                "// ============================================================================",
            ]
        )
        for idx, q in enumerate(consultas, start=1):
            orig = (q.get("sql_original") or "").strip().replace("\n", " ")
            cypher_q = q.get("cypher", "").rstrip(";")
            bloques.append(f"// Consulta #{idx} | Origen: {orig[:140]}\n{cypher_q};")
    return "\n".join(bloques).strip() + "\n"


def aplicar_plan_neo4j(
    plan: Dict[str, Any],
    log: LogFn,
    estricto_consultas: bool = True,
) -> Dict[str, Any]:
    """
    Limpia el grafo sandbox, crea nodos y relaciones dirigidas, ejecuta operaciones DML
    (SET/DELETE) y consultas Cypher equivalentes, devolviendo el script Cypher completo.
    """
    nodos_stmts = [
        s.strip().rstrip(";")
        for s in plan.get("nodos", [])
        if isinstance(s, str) and s.strip()
    ]
    relaciones_stmts = [
        s.strip().rstrip(";")
        for s in plan.get("relaciones", [])
        if isinstance(s, str) and s.strip()
    ]

    if not nodos_stmts:
        raise ValueError("El plan de Neo4j no contiene sentencias de creación de nodos.")

    driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
    try:
        with driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
            for stmt in nodos_stmts:
                session.run(stmt)
            for stmt in relaciones_stmts:
                session.run(stmt)

            total_nodos_real = session.run("MATCH (n) RETURN count(n) AS total").single()["total"]
            total_rels_real = session.run(
                "MATCH ()-[r]->() RETURN count(r) AS total"
            ).single()["total"]

            if total_nodos_real == 0:
                raise ValueError(
                    "Se ejecutaron sentencias de nodos pero se crearon 0 nodos reales en Neo4j."
                )
            if relaciones_stmts and total_rels_real == 0:
                raise ValueError(
                    f"Fallo silencioso en Neo4j: se ejecutaron {len(relaciones_stmts)} sentencias de relaciones "
                    "pero se crearon 0 aristas reales. Verifica que las etiquetas, nombres de propiedades y tipos "
                    "de ID en MATCH coincidan EXACTAMENTE con los nodos creados en `nodos`."
                )

            # Operaciones DML (SET / DELETE / REMOVE)
            resultados_dml: List[Dict[str, Any]] = []
            errores_dml: List[str] = []
            for item in plan.get("operaciones_dml", []):
                if not isinstance(item, dict):
                    continue
                cypher_dml = str(item.get("cypher", "")).strip().rstrip(";")
                if not cypher_dml:
                    continue
                origen = str(item.get("origen", "")).strip()
                nota = str(item.get("nota", "")).strip()
                try:
                    session.run(cypher_dml).consume()
                    resultados_dml.append(
                        {"origen": origen, "cypher": cypher_dml, "nota": nota, "ok": True}
                    )
                except Exception as exc:
                    errores_dml.append(f"{cypher_dml} -> {exc}")
                    resultados_dml.append(
                        {"origen": origen, "cypher": cypher_dml, "nota": nota, "ok": False, "error": str(exc)}
                    )

            if estricto_consultas and errores_dml:
                raise ValueError(
                    "Error en operación(es) DML Cypher de Neo4j: " + " | ".join(errores_dml)
                )

            # Re-contar tras posibles DML
            total_nodos_real = session.run("MATCH (n) RETURN count(n) AS total").single()["total"]
            total_rels_real = session.run(
                "MATCH ()-[r]->() RETURN count(r) AS total"
            ).single()["total"]

            etiquetas_res = [
                {"etiqueta": r["etiqueta"], "cantidad": r["cantidad"]}
                for r in session.run(
                    "MATCH (n) UNWIND labels(n) AS etiqueta RETURN etiqueta, count(*) AS cantidad ORDER BY etiqueta"
                )
            ]
            tipos_rel_res = [
                {"tipo": r["tipo"], "cantidad": r["cantidad"]}
                for r in session.run(
                    "MATCH ()-[r]->() RETURN type(r) AS tipo, count(*) AS cantidad ORDER BY tipo"
                )
            ]

            resultados_cypher: List[Dict[str, Any]] = []
            errores_cypher: List[str] = []
            for item in plan.get("consultas_cypher", []):
                cypher_q = item.get("cypher", "").strip().rstrip(";")
                sql_original = item.get("sql_original", "")
                try:
                    records = [r.data() for r in session.run(cypher_q)]
                    records = json.loads(json.dumps(records, default=str))
                    resultados_cypher.append(
                        {
                            "sql_original": sql_original,
                            "cypher": cypher_q,
                            "resultados": records,
                        }
                    )
                except Exception as exc:
                    errores_cypher.append(f"{cypher_q} -> {exc}")
                    resultados_cypher.append(
                        {
                            "sql_original": sql_original,
                            "cypher": cypher_q,
                            "error": str(exc),
                            "resultados": [],
                        }
                    )

            if estricto_consultas and errores_cypher:
                raise ValueError(
                    "Error en consulta(s) Cypher equivalente(s) de Neo4j: " + " | ".join(errores_cypher)
                )

        script_completo = _construir_script_cypher_completo(
            nodos_stmts=nodos_stmts,
            relaciones_stmts=relaciones_stmts,
            dml_items=resultados_dml,
            consultas=resultados_cypher,
        )

        log(
            f"[Fase 6 - Neo4j] Verificados {total_nodos_real} nodos, {total_rels_real} relaciones, "
            f"{len(resultados_dml)} DML y {len(resultados_cypher)} consultas Cypher."
        )
        return {
            "justificacion": plan.get("justificacion_modelado", ""),
            "nodos": total_nodos_real,
            "relaciones": total_rels_real,
            "etiquetas": etiquetas_res,
            "tipos_relacion": tipos_rel_res,
            "sentencias_nodos": len(nodos_stmts),
            "sentencias_relaciones": len(relaciones_stmts),
            "operaciones_dml": resultados_dml,
            "consultas": resultados_cypher,
            "script_completo": script_completo,
        }
    finally:
        driver.close()
