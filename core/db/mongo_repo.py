"""Capa de persistencia y consultas equivalentes en MongoDB (Docker)."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List

from pymongo import MongoClient

from core.config import MONGO_DB, MONGO_URI

LogFn = Callable[[str], None]


def _construir_script_mongo_completo(
    colecciones_plan: Dict[str, List[Dict[str, Any]]],
    operaciones_dml: List[Dict[str, Any]],
    consultas: List[Dict[str, Any]],
) -> str:
    """Ensambla el script mongosh completo (colecciones, insertMany, update/delete y consultas)."""
    bloques: List[str] = [
        f"use {MONGO_DB};",
        "",
        "// ============================================================================",
        f"// 1. CREACIÓN E INSERCIÓN DE COLECCIONES ({len(colecciones_plan)})",
        "// ============================================================================",
    ]
    for nombre_col, docs in colecciones_plan.items():
        bloques.append(f"db.{nombre_col}.drop();")
        if docs:
            docs_json = json.dumps(docs, indent=2, ensure_ascii=False, default=str)
            bloques.append(f"db.{nombre_col}.insertMany({docs_json});\n")

    if operaciones_dml:
        bloques.extend(
            [
                "// ============================================================================",
                f"// 2. ACTUALIZACIONES Y ELIMINACIONES EQUIVALENTES ({len(operaciones_dml)})",
                "// ============================================================================",
            ]
        )
        for idx, d in enumerate(operaciones_dml, start=1):
            nota = (d.get("nota") or "").strip()
            op = (d.get("operacion_mongo") or "").strip()
            bloques.append(f"// DML #{idx}" + (f": {nota}" if nota else "") + f"\n{op}\n")

    if consultas:
        bloques.extend(
            [
                "// ============================================================================",
                f"// 3. CONSULTAS Y PIPELINES DE AGREGACIÓN EQUIVALENTES ({len(consultas)})",
                "// ============================================================================",
            ]
        )
        for idx, q in enumerate(consultas, start=1):
            orig = (q.get("sql_original") or "").strip().replace("\n", " ")
            cmd = (q.get("consulta_mongo") or "").strip()
            bloques.append(f"// Consulta #{idx} | Origen: {orig[:140]}\n{cmd};\n")

    return "\n".join(bloques).strip() + "\n"


def aplicar_plan_mongodb(
    plan: Dict[str, Any],
    log: LogFn,
    estricto_consultas: bool = True,
) -> Dict[str, Any]:
    """
    Crea las colecciones en MongoDB, inserta los documentos del plan (sin mutar el plan),
    registra operaciones DML traducidas y ejecuta los pipelines de agregación equivalentes.
    """
    colecciones_plan = plan.get("colecciones")
    if not isinstance(colecciones_plan, dict) or not colecciones_plan:
        raise ValueError("El plan de MongoDB no contiene colecciones válidas.")

    mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    try:
        db = mongo_client[MONGO_DB]

        for col_existente in db.list_collection_names():
            db[col_existente].drop()

        resumen_cols: Dict[str, int] = {}
        muestras: Dict[str, List[Dict[str, Any]]] = {}
        colecciones_limpias: Dict[str, List[Dict[str, Any]]] = {}
        for nombre_col, docs in colecciones_plan.items():
            if not isinstance(docs, list):
                raise ValueError(f"La colección '{nombre_col}' debe contener una lista de documentos JSON.")
            col = db[nombre_col]
            if docs:
                if not all(isinstance(d, dict) for d in docs):
                    raise ValueError(
                        f"Todos los elementos de la colección '{nombre_col}' deben ser objetos JSON (dict)."
                    )
                colecciones_limpias[nombre_col] = [dict(d) for d in docs]
                copias = [dict(d) for d in docs]
                col.insert_many(copias)
                resumen_cols[nombre_col] = len(copias)
                sample = list(col.find({}, {"_id": 0}).limit(3))
                muestras[nombre_col] = json.loads(json.dumps(sample, default=str))
            else:
                colecciones_limpias[nombre_col] = []
                resumen_cols[nombre_col] = 0
                muestras[nombre_col] = []

        if sum(resumen_cols.values()) == 0:
            raise ValueError("El plan de MongoDB no insertó ningún documento en ninguna colección.")

        operaciones_dml: List[Dict[str, Any]] = []
        for item in plan.get("operaciones_dml", []):
            if isinstance(item, dict) and str(item.get("operacion_mongo", "")).strip():
                operaciones_dml.append(
                    {
                        "origen": str(item.get("origen", "")).strip(),
                        "operacion_mongo": str(item.get("operacion_mongo", "")).strip(),
                        "nota": str(item.get("nota", "")).strip(),
                    }
                )

        resultados_consultas: List[Dict[str, Any]] = []
        errores_consultas: List[str] = []
        for item in plan.get("consultas_equivalentes", []):
            col_name = item.get("coleccion", "")
            pipeline = item.get("pipeline", [])
            sql_original = item.get("sql_original", "")
            consulta_str = f"db.{col_name}.aggregate({json.dumps(pipeline, ensure_ascii=False)})"
            try:
                if col_name not in resumen_cols:
                    raise ValueError(f"La colección '{col_name}' referenciada en la consulta no existe.")
                if not isinstance(pipeline, list):
                    raise ValueError("El campo 'pipeline' debe ser una lista JSON de etapas de agregación.")
                docs_res = list(db[col_name].aggregate(pipeline))
                docs_res = json.loads(json.dumps(docs_res, default=str))
                resultados_consultas.append(
                    {
                        "sql_original": sql_original,
                        "consulta_mongo": consulta_str,
                        "resultados": docs_res,
                    }
                )
            except Exception as exc:
                errores_consultas.append(f"{consulta_str} -> {exc}")
                resultados_consultas.append(
                    {
                        "sql_original": sql_original,
                        "consulta_mongo": consulta_str,
                        "error": str(exc),
                        "resultados": [],
                    }
                )

        if estricto_consultas and errores_consultas:
            raise ValueError(
                "Error en consulta(s) equivalente(s) de MongoDB: " + " | ".join(errores_consultas)
            )

        script_completo = _construir_script_mongo_completo(
            colecciones_plan=colecciones_limpias,
            operaciones_dml=operaciones_dml,
            consultas=resultados_consultas,
        )

        log(
            f"[Fase 4 - MongoDB] Base '{MONGO_DB}': creadas {len(resumen_cols)} colecciones "
            f"({sum(resumen_cols.values())} documentos), {len(operaciones_dml)} DML y "
            f"{len(resultados_consultas)} consultas."
        )
        return {
            "base_datos": MONGO_DB,
            "justificacion": plan.get("justificacion_modelado", ""),
            "colecciones": resumen_cols,
            "muestras": muestras,
            "operaciones_dml": operaciones_dml,
            "consultas": resultados_consultas,
            "script_completo": script_completo,
        }
    finally:
        mongo_client.close()
