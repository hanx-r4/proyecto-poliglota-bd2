"""Pruebas unitarias con mocks para el cliente Gemini (backoff 429) y validación del orquestador."""

from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from core.agents.gemini_client import GeminiAgentClient
from core.agents.nosql_agents import agente_migrar_neo4j
from core.agents.orchestrator import OrquestadorPoliglota, validar_volumen_registros
from core.agents.sql_agents import agente_revisar_y_corregir
from core.db.cassandra_repo import _construir_script_cql_completo, _es_comando_keyspace_prohibido
from core.db.mongo_repo import _construir_script_mongo_completo
from core.db.neo4j_repo import _construir_script_cypher_completo, aplicar_plan_neo4j
from core.db.nosql_origins import extraer_operaciones_mongosh


class GeminiClientAndOrchestratorTests(SimpleTestCase):
    def test_validacion_rango_registros(self):
        self.assertEqual(validar_volumen_registros(1), 1)
        self.assertEqual(validar_volumen_registros(50), 50)
        self.assertEqual(validar_volumen_registros("12"), 12)
        with self.assertRaises(ValueError):
            validar_volumen_registros(0)
        with self.assertRaises(ValueError):
            validar_volumen_registros(51)
        with self.assertRaises(ValueError):
            validar_volumen_registros("no_numero")

    @patch("core.agents.gemini_client.time.sleep", return_value=None)
    @patch("core.agents.gemini_client.genai.Client")
    def test_backoff_429_y_fallback_de_modelo(self, mock_genai_cls, mock_sleep):
        mock_instance = MagicMock()
        mock_genai_cls.return_value = mock_instance

        respuesta_ok = MagicMock()
        respuesta_ok.text = '{"ok": true}'

        # Primeros 2 intentos fallan con 429 en modelo principal; 3er intento (en fallback) responde OK
        mock_instance.models.generate_content.side_effect = [
            RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded, retry in 2s"),
            RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded"),
            respuesta_ok,
        ]

        logs = []
        client = GeminiAgentClient(
            api_key="fake-test-key",
            model="gemini-3.5-flash",
            fallback_model="gemini-3.5-flash-lite",
            max_retries=2,
        )
        data = client.generar_json("Responde JSON", log=logs.append)

        self.assertEqual(data, {"ok": True})
        self.assertEqual(mock_instance.models.generate_content.call_count, 3)
        self.assertTrue(any("429" in line for line in logs))
        self.assertTrue(any("modelo de respaldo" in line for line in logs))
        mock_sleep.assert_called()

    @patch("core.agents.gemini_client.genai.Client")
    def test_fallback_automatico_ante_modelo_404(self, mock_genai_cls):
        mock_instance = MagicMock()
        mock_genai_cls.return_value = mock_instance

        respuesta_ok = MagicMock()
        respuesta_ok.text = "SELECT 1;"
        mock_instance.models.generate_content.side_effect = [
            RuntimeError("404 NOT_FOUND: This model is no longer available"),
            respuesta_ok,
        ]

        logs = []
        client = GeminiAgentClient(
            api_key="fake-test-key",
            model="gemini-2.5-flash",
            fallback_model="gemini-3.5-flash-lite",
            max_retries=2,
        )
        texto = client.generar_texto("Hola", log=logs.append)
        self.assertEqual(texto, "SELECT 1;")
        self.assertEqual(mock_instance.models.generate_content.call_count, 2)
        self.assertTrue(any("404" in line for line in logs))

    @patch("core.agents.sql_agents.validar_en_docker")
    def test_nivel_1_determinista_resuelve_sin_llamar_gemini(self, mock_docker):
        mock_docker.return_value = (True, None)
        fake_client = MagicMock()
        sql_coma_faltante = "CREATE TABLE t (\n  id INT PRIMARY KEY\n  nombre VARCHAR(50),\n);"
        logs = []
        res = agente_revisar_y_corregir(fake_client, sql_coma_faltante, "mysql", logs.append)
        self.assertTrue(res["resuelto_determinista"])
        self.assertEqual(res["intentos"], 0)
        self.assertGreaterEqual(len(res["correcciones_deterministas"]), 2)
        fake_client.generar_texto.assert_not_called()

    @patch("core.agents.nosql_agents.aplicar_plan_neo4j")
    def test_neo4j_prompt_sin_error_de_llaves(self, mock_aplicar):
        mock_aplicar.return_value = {"justificacion": "ok", "nodos": 2, "relaciones": 1, "consultas": []}
        fake_client = MagicMock()
        fake_client.generar_json.return_value = {
            "justificacion_modelado": "ok",
            "nodos": ["CREATE (:Cliente {id: 1})"],
            "relaciones": [],
            "consultas_cypher": [],
        }
        res = agente_migrar_neo4j(
            client=fake_client,
            esquema={"tablas": {"Clientes": {}}, "relaciones": []},
            datos_sql={"Clientes": [{"id": 1}]},
            consultas_sql=["SELECT * FROM Clientes;"],
            log=lambda _m: None,
        )
        self.assertEqual(res["nodos"], 2)
        fake_client.generar_json.assert_called_once()

    @patch("core.db.neo4j_repo.GraphDatabase.driver")
    def test_neo4j_detecta_fallo_silencioso_de_cero_relaciones(self, mock_driver_cls):
        mock_session = MagicMock()
        mock_driver = MagicMock()
        mock_driver.session.return_value.__enter__.return_value = mock_session
        mock_driver_cls.return_value = mock_driver

        # Simula 2 nodos creados pero 0 relaciones creadas pese a haber sentencias de relación
        def fake_run(cypher):
            res = MagicMock()
            if "count(n)" in cypher:
                res.single.return_value = {"total": 2}
            elif "count(r)" in cypher:
                res.single.return_value = {"total": 0}
            return res

        mock_session.run.side_effect = fake_run

        plan = {
            "justificacion_modelado": "test",
            "nodos": ["CREATE (:Cliente {id_cliente: 1})", "CREATE (:Pedido {id_pedido: 1})"],
            "relaciones": ["MATCH (a:Cliente {id: 1}), (b:Pedido {id: 1}) CREATE (a)-[:REALIZO]->(b)"],
            "consultas_cypher": [],
        }
        with self.assertRaises(ValueError) as ctx:
            aplicar_plan_neo4j(plan, log=lambda _m: None)
        self.assertIn("0 aristas reales", str(ctx.exception))

    def test_cassandra_filtra_comandos_keyspace_prohibidos(self):
        self.assertTrue(_es_comando_keyspace_prohibido("CREATE KEYSPACE otro WITH ...;"))
        self.assertTrue(_es_comando_keyspace_prohibido("USE otro_ks;"))
        self.assertFalse(_es_comando_keyspace_prohibido("CREATE TABLE pedidos_por_cliente (id int PRIMARY KEY);"))

    @patch("core.agents.orchestrator.extraer_datos_reales")
    @patch("core.agents.orchestrator.ejecutar_consultas_sql")
    @patch("core.agents.orchestrator.agente_poblar_sql")
    def test_fase_3_reextrae_datos_tras_procedimiento_call(
        self, mock_poblar, mock_consultas, mock_extraer
    ):
        mock_poblar.return_value = {
            "conteos": {"pedidos": 2},
            "datos_sql": {"pedidos": [{"id": 1, "estado": "PENDIENTE"}]},
            "sql_inserts": "INSERT ...",
        }
        mock_consultas.return_value = [
            {"consulta": "CALL aprobar_pedido(1);", "filas": [{"mensaje": "OK"}]}
        ]
        mock_extraer.return_value = {"pedidos": [{"id": 1, "estado": "APROBADO"}]}

        orq = OrquestadorPoliglota(client=MagicMock())
        res = orq.fase_3_poblar_y_consultar(
            esquema={"tablas": {"pedidos": {}}, "relaciones": []},
            dialecto="postgres",
            registros_por_tabla=2,
            consultas_usuario=["CALL aprobar_pedido(1);"],
            log=lambda _m: None,
        )
        mock_extraer.assert_called_once()
        self.assertEqual(res["datos_sql"]["pedidos"][0]["estado"], "APROBADO")

    def test_extraer_operaciones_mongosh_captura_consultas_y_dml(self):
        script = """
        db.usuarios.insertMany([{ _id: 1, nombre: "Ana", pais: "Colombia", edad: 22 }]);
        db.usuarios.find({ edad: { $gt: 18 } })
        db.usuarios.updateMany({ pais: "Colombia" }, { $set: { nivel: "Experto" } });
        db.compras.deleteMany({ precio: { $lt: 0 } })
        db.compras.aggregate([{ $group: { _id: "$usuario_id", total: { $sum: "$total" } } }]);
        """
        consultas, dml = extraer_operaciones_mongosh(script)
        self.assertEqual(len(consultas), 2)
        self.assertTrue(any("find(" in q for q in consultas))
        self.assertTrue(any("aggregate(" in q for q in consultas))
        self.assertEqual(len(dml), 2)
        self.assertTrue(any("updateMany(" in d for d in dml))
        self.assertTrue(any("deleteMany(" in d for d in dml))

    def test_constructores_script_completo_incluyen_ddl_inserts_dml_y_consultas(self):
        cql = _construir_script_cql_completo(
            create_tables=["CREATE TABLE usuarios (id int PRIMARY KEY, nivel text);"],
            inserts=["INSERT INTO usuarios (id, nivel) VALUES (1, 'Inicial');"],
            dml_items=[
                {
                    "origen": "db.usuarios.updateMany(...)",
                    "cql": "UPDATE usuarios SET nivel = 'Experto' WHERE id = 1;",
                    "nota": "Actualización por PK.",
                }
            ],
            consultas=[
                {"sql_original": "db.usuarios.find();", "cql": "SELECT * FROM usuarios;"}
            ],
        )
        self.assertIn("CREATE KEYSPACE", cql)
        self.assertIn("CREATE TABLE usuarios", cql)
        self.assertIn("INSERT INTO usuarios", cql)
        self.assertIn("UPDATE usuarios SET nivel = 'Experto'", cql)
        self.assertIn("SELECT * FROM usuarios;", cql)

        mongo_js = _construir_script_mongo_completo(
            colecciones_plan={"usuarios": [{"_id": 1, "nivel": "Experto"}]},
            operaciones_dml=[
                {
                    "origen": "UPDATE usuarios ...",
                    "operacion_mongo": 'db.usuarios.updateMany({ _id: 1 }, { $set: { nivel: "Experto" } });',
                }
            ],
            consultas=[{"sql_original": "SELECT * FROM usuarios;", "consulta_mongo": "db.usuarios.aggregate([])"}],
        )
        self.assertIn("db.usuarios.insertMany", mongo_js)
        self.assertIn("updateMany", mongo_js)
        self.assertIn("db.usuarios.aggregate([])", mongo_js)

        cypher = _construir_script_cypher_completo(
            nodos_stmts=["CREATE (:Usuario {id: 1, nivel: 'Inicial'})"],
            relaciones_stmts=[],
            dml_items=[
                {
                    "origen": "UPDATE usuarios ...",
                    "cypher": "MATCH (u:Usuario {id: 1}) SET u.nivel = 'Experto'",
                }
            ],
            consultas=[{"sql_original": "SELECT * FROM usuarios;", "cypher": "MATCH (u:Usuario) RETURN u"}],
        )
        self.assertIn("CREATE (:Usuario", cypher)
        self.assertIn("SET u.nivel = 'Experto'", cypher)
        self.assertIn("MATCH (u:Usuario) RETURN u;", cypher)
