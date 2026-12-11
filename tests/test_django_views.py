"""Pruebas de integración MVC para vistas, modelos y API JSON de Django."""

import json
from unittest.mock import patch

from django.test import TestCase

from migrador.models import PipelineRun


class DjangoMvcViewsTests(TestCase):
    def test_index_carga_correctamente(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Orquestador de Persistencia Políglota")
        self.assertContains(resp, "Ejecutar Pipeline")
        self.assertContains(resp, "Detectar lenguaje y corregir")

    def test_validacion_rechaza_sql_vacio_y_rango_invalido(self):
        resp_vacio = self.client.post(
            "/api/runs/start/",
            data=json.dumps({"sql_original": "   ", "registros_por_tabla": 5}),
            content_type="application/json",
        )
        self.assertEqual(resp_vacio.status_code, 400)

        resp_rango = self.client.post(
            "/api/runs/start/",
            data=json.dumps({"sql_original": "SELECT 1;", "registros_por_tabla": 99}),
            content_type="application/json",
        )
        self.assertEqual(resp_rango.status_code, 400)

    def test_descarga_sql_y_auditoria_json(self):
        run = PipelineRun.objects.create(
            nombre_script="demo_pg.sql",
            sql_original="CREATE TABLE x (id SERIAL PRIMARY KEY);",
            sql_corregido="CREATE TABLE x (id SERIAL PRIMARY KEY);",
            registros_por_tabla=5,
            dialecto="postgres",
            estado=PipelineRun.Estado.COMPLETED,
            fases_completadas=[1, 2, 3, 4, 5, 6],
        )

        resp_sql = self.client.get(f"/runs/{run.pk}/download-sql/")
        self.assertEqual(resp_sql.status_code, 200)
        self.assertIn("corregido_demo_pg.sql", resp_sql["Content-Disposition"])
        self.assertIn(b"CREATE TABLE x", resp_sql.content)

        resp_json = self.client.get(f"/runs/{run.pk}/export-audit/")
        self.assertEqual(resp_json.status_code, 200)
        payload = json.loads(resp_json.content.decode("utf-8"))
        self.assertEqual(payload["dialecto"], "postgres")
        self.assertEqual(payload["progreso_pct"], 100)

    def test_proteccion_path_traversal_en_ejemplos(self):
        resp = self.client.get("/api/examples/..%2F.env/")
        self.assertEqual(resp.status_code, 404)

    @patch("migrador.views.verificar_estado_servicios")
    def test_endpoint_health(self, mock_health):
        mock_health.return_value = {
            "postgres": {"ok": True, "detalle": "PG 16"},
            "mysql": {"ok": True, "detalle": "MySQL 8.0"},
            "mongodb": {"ok": True, "detalle": "Mongo 7"},
            "cassandra": {"ok": True, "detalle": "Cassandra 4.1"},
            "neo4j": {"ok": True, "detalle": "Neo4j 5"},
            "gemini": {"ok": True, "detalle": "Configurada"},
        }
        resp = self.client.get("/api/health/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["servicios"]["neo4j"]["ok"])

    def test_endpoint_detect_identifica_mongodb(self):
        resp = self.client.post(
            "/api/detect/",
            data=json.dumps(
                {"codigo": 'db.productos.insertOne({ nombre: "Teclado", precio: 150000 });'}
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["lenguaje"], "mongodb")
        self.assertEqual(data["categoria"], "nosql")

    def test_descarga_usa_extension_del_lenguaje_nosql(self):
        run = PipelineRun.objects.create(
            nombre_script="mi_grafo.txt",
            sql_original="CREATE (:A {id: 1});",
            sql_corregido="CREATE (:A {id: 1});",
            registros_por_tabla=5,
            dialecto="neo4j",
            fases_planificadas=[1],
            fases_completadas=[1],
            estado=PipelineRun.Estado.COMPLETED,
        )
        resp = self.client.get(f"/runs/{run.pk}/download-sql/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("corregido_mi_grafo.cypher", resp["Content-Disposition"])
        self.assertEqual(run.progreso_pct, 100)

    def test_descarga_script_completo_motor_destino(self):
        run = PipelineRun.objects.create(
            nombre_script="gamezone.js",
            sql_original="db.usuarios.find();",
            sql_corregido="db.usuarios.find();",
            registros_por_tabla=5,
            dialecto="mongodb",
            fases_planificadas=[1, 2, 5],
            fases_completadas=[1, 2, 5],
            estado=PipelineRun.Estado.COMPLETED,
            resultado_cassandra={
                "keyspace": "migracion_poliglota",
                "tablas": ["CREATE TABLE usuarios (id int PRIMARY KEY, nombre text);"],
                "operaciones_dml": [
                    {
                        "origen": "db.usuarios.updateMany(...)",
                        "cql": "UPDATE usuarios SET nivel = 'Experto' WHERE id = 1;",
                        "ok": True,
                    }
                ],
                "script_completo": (
                    "CREATE KEYSPACE IF NOT EXISTS migracion_poliglota;\n"
                    "UPDATE usuarios SET nivel = 'Experto' WHERE id = 1;\n"
                ),
            },
        )
        resp_ok = self.client.get(f"/runs/{run.pk}/download-target/cassandra/")
        self.assertEqual(resp_ok.status_code, 200)
        self.assertIn("migracion_cassandra_gamezone.cql", resp_ok["Content-Disposition"])
        self.assertIn(b"UPDATE usuarios SET nivel = 'Experto'", resp_ok.content)

        # Motor no ejecutado o inválido responde 404
        self.assertEqual(self.client.get(f"/runs/{run.pk}/download-target/neo4j/").status_code, 404)
        self.assertEqual(self.client.get(f"/runs/{run.pk}/download-target/oracle/").status_code, 404)
