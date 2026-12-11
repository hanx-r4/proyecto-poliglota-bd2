"""Orquestador universal de 5 motores (SQL y NoSQL) con selección flexible de fases."""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

from core.agents.gemini_client import GeminiAgentClient
from core.agents.nosql_agents import (
    agente_migrar_cassandra,
    agente_migrar_mongodb,
    agente_migrar_neo4j,
)
from core.agents.sql_agents import agente_poblar_sql, agente_revisar_y_corregir
from core.agents.universal_agents import (
    agente_migrar_nosql_a_sql,
    agente_poblar_nosql,
    agente_revisar_y_corregir_nosql,
)
from core.config import (
    Dialecto,
    LENGUAJES_SQL,
    Lenguaje,
    MAX_REGISTROS_POR_TABLA,
    MIN_REGISTROS_POR_TABLA,
)
from core.db.nosql_origins import (
    materializar_e_inspeccionar_cassandra,
    materializar_e_inspeccionar_mongodb,
    materializar_e_inspeccionar_neo4j,
)
from core.db.sql_engines import (
    ejecutar_consultas_sql,
    extraer_datos_reales,
    inspeccionar_esquema,
    materializar_ddl_y_rutinas,
)
from core.sql_utils import detectar_lenguaje

LogFn = Callable[[str], None]
PhaseCallback = Callable[[int, str], None]

NOMBRES_FASES: Dict[int, str] = {
    1: "Fase 1: Detección de lenguaje y autocorrección (Obligatoria)",
    2: "Fase 2: Materialización e inspección de esquema",
    3: "Fase 3: Poblado sintético y ejecución de consultas",
    4: "Fase 4: Migración / auditoría documental en MongoDB",
    5: "Fase 5: Migración / auditoría columnar en Apache Cassandra",
    6: "Fase 6: Migración / auditoría de grafos en Neo4j",
}


def validar_volumen_registros(registros_por_tabla: int) -> int:
    """Valida que la cantidad solicitada de registros por tabla esté en el rango permitido."""
    try:
        valor = int(registros_por_tabla)
    except (TypeError, ValueError) as exc:
        raise ValueError("La cantidad de registros por tabla debe ser un número entero.") from exc
    if not (MIN_REGISTROS_POR_TABLA <= valor <= MAX_REGISTROS_POR_TABLA):
        raise ValueError(
            f"La cantidad de registros por tabla debe estar entre "
            f"{MIN_REGISTROS_POR_TABLA} y {MAX_REGISTROS_POR_TABLA}."
        )
    return valor


def normalizar_fases_seleccionadas(fases: Optional[Iterable[int]]) -> List[int]:
    """
    Normaliza las fases solicitadas por el usuario antes de ejecutar:
    - La Fase 1 (detección de lenguaje + validación/corrección) es SIEMPRE obligatoria.
    - Si se selecciona alguna migración (4, 5 o 6), asegura Fase 2 (esquema).
    - Si se selecciona Fase 3 (poblado), asegura Fase 2 (materialización).
    """
    if fases is None:
        return [1, 2, 3, 4, 5, 6]
    seleccion = {1}
    for f in fases:
        num = int(f)
        if num in NOMBRES_FASES:
            seleccion.add(num)
    if any(f in seleccion for f in (3, 4, 5, 6)):
        seleccion.add(2)
    return sorted(seleccion)


class OrquestadorPoliglota:
    """Coordina el flujo multi-agente universal (SQL y NoSQL) según las fases elegidas."""

    def __init__(self, client: Optional[GeminiAgentClient] = None) -> None:
        self._client = client

    @property
    def client(self) -> GeminiAgentClient:
        if self._client is None:
            self._client = GeminiAgentClient()
        return self._client

    def fase_1_detectar_y_corregir(
        self,
        codigo_original: str,
        log: LogFn,
    ) -> Dict[str, Any]:
        """Fase 1 (Obligatoria): detecta lenguaje (SQL o NoSQL), valida en Docker y autocorrige."""
        if not codigo_original or not codigo_original.strip():
            raise ValueError("El script de entrada no puede estar vacío.")

        lenguaje, detalles = detectar_lenguaje(codigo_original)
        resumen_pts = ", ".join(
            f"{k.upper()}={v}" for k, v in detalles["puntajes"].items() if v > 0
        ) or "SQL estándar"
        log(
            f"[Fase 1] Lenguaje detectado: {lenguaje.upper()} "
            f"({detalles['categoria'].upper()} | puntajes: {resumen_pts})"
        )

        if lenguaje in LENGUAJES_SQL:
            correccion = agente_revisar_y_corregir(
                client=self.client,
                sql_original=codigo_original,
                dialecto=lenguaje,  # type: ignore[arg-type]
                log=log,
            )
        else:
            correccion = agente_revisar_y_corregir_nosql(
                client=self.client,
                codigo_original=codigo_original,
                lenguaje=lenguaje,
                log=log,
            )

        return {
            "dialecto": lenguaje,
            "lenguaje": lenguaje,
            "detalles_dialecto": detalles,
            "sql_corregido": correccion["sql_corregido"],
            "correccion": correccion,
        }

    def fase_2_materializar_e_inspeccionar(
        self,
        codigo_corregido: str,
        lenguaje: Lenguaje,
        log: LogFn,
    ) -> Dict[str, Any]:
        """Fase 2: materializa el script validado en su motor Docker e inspecciona su esquema real."""
        if lenguaje in LENGUAJES_SQL:
            consultas_usuario = materializar_ddl_y_rutinas(codigo_corregido, lenguaje, log)  # type: ignore[arg-type]
            esquema = inspeccionar_esquema(lenguaje, log)  # type: ignore[arg-type]
            if not esquema["tablas"]:
                raise RuntimeError(
                    "No se detectaron tablas en information_schema tras materializar el script."
                )
            datos_iniciales = extraer_datos_reales(esquema, lenguaje)  # type: ignore[arg-type]
            return {
                "consultas_usuario": consultas_usuario,
                "esquema": esquema,
                "datos_origen": datos_iniciales,
                "conteos": {t: len(filas) for t, filas in datos_iniciales.items()},
            }

        if lenguaje == "mongodb":
            return materializar_e_inspeccionar_mongodb(codigo_corregido, log)
        if lenguaje == "cassandra":
            return materializar_e_inspeccionar_cassandra(codigo_corregido, log)
        if lenguaje == "neo4j":
            return materializar_e_inspeccionar_neo4j(codigo_corregido, log)

        raise ValueError(f"Lenguaje no soportado en Fase 2: {lenguaje}")

    def fase_3_poblar_y_consultar(
        self,
        esquema: Dict[str, Any],
        dialecto: Lenguaje,
        registros_por_tabla: int,
        consultas_usuario: List[str],
        log: LogFn,
        datos_iniciales: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        """Fase 3: poblado sintético exacto + ejecución de consultas en el motor origen."""
        cantidad = validar_volumen_registros(registros_por_tabla)

        if dialecto in LENGUAJES_SQL:
            poblado = agente_poblar_sql(
                client=self.client,
                esquema=esquema,
                dialecto=dialecto,  # type: ignore[arg-type]
                registros_por_tabla=cantidad,
                log=log,
            )
            resultados_sql = ejecutar_consultas_sql(
                consultas=consultas_usuario,
                esquema=esquema,
                dialecto=dialecto,  # type: ignore[arg-type]
                log=log,
            )
            datos_actualizados = poblado["datos_sql"]
            if any(q.strip().upper().startswith("CALL") for q in consultas_usuario):
                datos_actualizados = extraer_datos_reales(esquema, dialecto)  # type: ignore[arg-type]
                log(
                    f"[Fase 3] Estado sincronizado tras ejecutar procedimientos CALL en {dialecto.upper()} "
                    "antes de migrar a NoSQL."
                )

            lista_consultas_efectivas = [r["consulta"] for r in resultados_sql]
            return {
                "conteos_sql": poblado["conteos"],
                "datos_sql": datos_actualizados,
                "sql_inserts": poblado["sql_inserts"],
                "resultados_sql": resultados_sql,
                "consultas_efectivas": lista_consultas_efectivas,
            }

        return agente_poblar_nosql(
            client=self.client,
            esquema=esquema,
            datos_actuales=datos_iniciales or {},
            lenguaje=dialecto,
            registros_por_tabla=cantidad,
            log=log,
        )

    def fase_4_migrar_mongodb(
        self,
        esquema: Dict[str, Any],
        datos_sql: Dict[str, List[Dict[str, Any]]],
        consultas_efectivas: List[str],
        log: LogFn,
        codigo_origen: str = "",
    ) -> Dict[str, Any]:
        """Fase 4: migración documental + DML + pipelines de agregación en MongoDB."""
        return agente_migrar_mongodb(
            client=self.client,
            esquema=esquema,
            datos_sql=datos_sql,
            consultas_sql=consultas_efectivas,
            log=log,
            codigo_origen=codigo_origen,
        )

    def fase_5_migrar_cassandra(
        self,
        esquema: Dict[str, Any],
        datos_sql: Dict[str, List[Dict[str, Any]]],
        consultas_efectivas: List[str],
        log: LogFn,
        codigo_origen: str = "",
    ) -> Dict[str, Any]:
        """Fase 5: migración columnar desnormalizada + DML + consultas CQL en Cassandra."""
        return agente_migrar_cassandra(
            client=self.client,
            esquema=esquema,
            datos_sql=datos_sql,
            consultas_sql=consultas_efectivas,
            log=log,
            codigo_origen=codigo_origen,
        )

    def fase_6_migrar_neo4j(
        self,
        esquema: Dict[str, Any],
        datos_sql: Dict[str, List[Dict[str, Any]]],
        consultas_efectivas: List[str],
        log: LogFn,
        codigo_origen: str = "",
    ) -> Dict[str, Any]:
        """Fase 6: migración de grafo + DML + consultas Cypher en Neo4j."""
        return agente_migrar_neo4j(
            client=self.client,
            esquema=esquema,
            datos_sql=datos_sql,
            consultas_sql=consultas_efectivas,
            log=log,
            codigo_origen=codigo_origen,
        )

    def migrar_hacia_sql_desde_nosql(
        self,
        esquema: Dict[str, Any],
        datos_origen: Dict[str, List[Dict[str, Any]]],
        dialecto_destino: Dialecto,
        log: LogFn,
    ) -> Dict[str, Any]:
        """Migración inversa (NoSQL -> PostgreSQL/MySQL) cuando el script origen es NoSQL."""
        return agente_migrar_nosql_a_sql(
            client=self.client,
            esquema_origen=esquema,
            datos_origen=datos_origen,
            dialecto_destino=dialecto_destino,
            log=log,
        )

    def ejecutar_pipeline_completo(
        self,
        sql_original: str,
        registros_por_tabla: int,
        log: LogFn,
        on_phase_change: Optional[PhaseCallback] = None,
        fases_seleccionadas: Optional[Iterable[int]] = None,
        destino_sql: Optional[Dialecto] = None,
    ) -> Dict[str, Any]:
        """Ejecuta Fase 1 (obligatoria) y únicamente las fases adicionales solicitadas por el usuario."""
        fases = normalizar_fases_seleccionadas(fases_seleccionadas)
        cantidad = validar_volumen_registros(registros_por_tabla)
        notify = on_phase_change or (lambda _fase, _nombre: None)

        resultado: Dict[str, Any] = {
            "fases_planificadas": fases,
            "consultas_usuario": [],
            "esquema": {},
            "conteos_sql": {},
            "datos_sql": {},
            "resultados_sql": [],
            "consultas_efectivas": [],
            "mongodb": {},
            "cassandra": {},
            "neo4j": {},
        }

        # Fase 1 (SIEMPRE obligatoria)
        notify(1, NOMBRES_FASES[1])
        f1 = self.fase_1_detectar_y_corregir(sql_original, log)
        lenguaje: Lenguaje = f1["lenguaje"]
        resultado.update(
            {
                "dialecto": lenguaje,
                "lenguaje": lenguaje,
                "detalles_dialecto": f1["detalles_dialecto"],
                "sql_corregido": f1["sql_corregido"],
                "correccion": f1["correccion"],
            }
        )

        # Fase 2
        if 2 in fases:
            notify(2, NOMBRES_FASES[2])
            f2 = self.fase_2_materializar_e_inspeccionar(f1["sql_corregido"], lenguaje, log)
            resultado["consultas_usuario"] = f2["consultas_usuario"]
            resultado["esquema"] = f2["esquema"]
            resultado["datos_sql"] = f2.get("datos_origen", {})
            resultado["conteos_sql"] = f2.get("conteos", {})
            resultado["consultas_efectivas"] = f2["consultas_usuario"]

        # Fase 3
        if 3 in fases:
            notify(3, NOMBRES_FASES[3])
            f3 = self.fase_3_poblar_y_consultar(
                esquema=resultado["esquema"],
                dialecto=lenguaje,
                registros_por_tabla=cantidad,
                consultas_usuario=resultado["consultas_usuario"],
                log=log,
                datos_iniciales=resultado["datos_sql"],
            )
            resultado["conteos_sql"] = f3["conteos_sql"]
            resultado["datos_sql"] = f3["datos_sql"]
            resultado["resultados_sql"] = f3["resultados_sql"]
            resultado["consultas_efectivas"] = f3["consultas_efectivas"]

        # Si el origen era NoSQL y el usuario pidió migrar también a SQL (PostgreSQL / MySQL)
        if lenguaje not in LENGUAJES_SQL and destino_sql in LENGUAJES_SQL and resultado["esquema"]:
            sql_mig = self.migrar_hacia_sql_desde_nosql(
                esquema=resultado["esquema"],
                datos_origen=resultado["datos_sql"],
                dialecto_destino=destino_sql,
                log=log,
            )
            resultado["conteos_sql"] = sql_mig["conteos"]
            resultado["resultados_sql"] = sql_mig["resultados"]

        # Fase 4 - MongoDB
        if 4 in fases:
            notify(4, NOMBRES_FASES[4])
            resultado["mongodb"] = self.fase_4_migrar_mongodb(
                esquema=resultado["esquema"],
                datos_sql=resultado["datos_sql"],
                consultas_efectivas=resultado["consultas_efectivas"],
                log=log,
                codigo_origen=f1["sql_corregido"],
            )

        # Fase 5 - Cassandra
        if 5 in fases:
            notify(5, NOMBRES_FASES[5])
            resultado["cassandra"] = self.fase_5_migrar_cassandra(
                esquema=resultado["esquema"],
                datos_sql=resultado["datos_sql"],
                consultas_efectivas=resultado["consultas_efectivas"],
                log=log,
                codigo_origen=f1["sql_corregido"],
            )

        # Fase 6 - Neo4j
        if 6 in fases:
            notify(6, NOMBRES_FASES[6])
            resultado["neo4j"] = self.fase_6_migrar_neo4j(
                esquema=resultado["esquema"],
                datos_sql=resultado["datos_sql"],
                consultas_efectivas=resultado["consultas_efectivas"],
                log=log,
                codigo_origen=f1["sql_corregido"],
            )

        log(f"=== PIPELINE POLÍGLOTA COMPLETADO CON ÉXITO ({len(fases)}/{len(fases)} fases seleccionadas) ===")
        return resultado
