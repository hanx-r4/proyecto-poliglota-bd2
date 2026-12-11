"""Pruebas unitarias para análisis SQL, detección estricta de dialecto, splitter y orden topológico."""

from django.test import SimpleTestCase

from core.db.sql_engines import calcular_orden_topologico
from core.sql_utils import (
    autocorregir_sql_determinista,
    clasificar_error_sql,
    detectar_dialecto,
    detectar_lenguaje,
    dividir_sentencias_sql,
    es_consulta_o_llamada,
    es_control_transaccion_suelta,
    es_procedimiento_o_funcion,
    generar_diff_sql,
    limpiar_sql_para_deteccion,
    validar_sintaxis_estatica,
)


class SqlUtilsTests(SimpleTestCase):
    def test_limpiar_comentarios_y_literales_evita_falsos_positivos(self):
        sql = """
        -- En MySQL usaríamos AUTO_INCREMENT y ENGINE=InnoDB
        /* `clientes` UNSIGNED DELIMITER // */
        CREATE TABLE clientes (
            id SERIAL PRIMARY KEY,
            nota VARCHAR(100) DEFAULT 'AUTO_INCREMENT ENGINE=InnoDB'
        );
        """
        limpio = limpiar_sql_para_deteccion(sql)
        self.assertNotIn("AUTO_INCREMENT", limpio)
        self.assertNotIn("ENGINE=InnoDB", limpio)

        dialecto, detalles = detectar_dialecto(sql)
        self.assertEqual(dialecto, "postgres")
        self.assertGreater(detalles["puntos_postgres"], detalles["puntos_mysql"])
        self.assertEqual(detalles["puntos_mysql"], 0)

    def test_deteccion_estricta_mysql_con_delimiter(self):
        sql = """
        CREATE TABLE `clientes` (
            `id` INT AUTO_INCREMENT PRIMARY KEY,
            `nombre` VARCHAR(100) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

        DELIMITER //
        CREATE PROCEDURE contar_clientes()
        BEGIN
            SELECT COUNT(*) FROM `clientes`;
        END //
        DELIMITER ;

        CALL contar_clientes();
        """
        dialecto, detalles = detectar_dialecto(sql)
        self.assertEqual(dialecto, "mysql")
        self.assertGreater(detalles["puntos_mysql"], detalles["puntos_postgres"])

        sentencias = dividir_sentencias_sql(sql, "mysql")
        self.assertEqual(len(sentencias), 3)
        self.assertTrue(es_procedimiento_o_funcion(sentencias[1]))
        self.assertTrue(es_consulta_o_llamada(sentencias[2]))

    def test_splitter_postgres_respeta_bloques_dollar_quoted(self):
        sql = """
        CREATE TABLE pedidos (
            id SERIAL PRIMARY KEY,
            estado VARCHAR(30) DEFAULT 'PENDIENTE'
        );

        CREATE OR REPLACE PROCEDURE aprobar_pedido(p_id INT)
        LANGUAGE plpgsql
        AS $$
        BEGIN
            UPDATE pedidos SET estado = 'APROBADO' WHERE id = p_id;
            RAISE NOTICE 'Pedido % aprobado;', p_id;
        END;
        $$;

        CALL aprobar_pedido(1);
        SELECT * FROM pedidos;
        """
        sentencias = dividir_sentencias_sql(sql, "postgres")
        self.assertEqual(len(sentencias), 4)
        self.assertTrue(es_procedimiento_o_funcion(sentencias[1]))
        self.assertIn("RAISE NOTICE", sentencias[1])
        self.assertTrue(es_consulta_o_llamada(sentencias[2]))
        self.assertTrue(es_consulta_o_llamada(sentencias[3]))

        ok, err = validar_sintaxis_estatica(sql, "postgres")
        self.assertTrue(ok, f"Debería validar sintaxis estática sin error: {err}")

    def test_validacion_estatica_detecta_error_sintaxis(self):
        sql_roto = """
        CREATE TABLE productos (
            id SERIAL PRIMARY KEY
            nombre VARCHAR(100) NOT NULL
        );
        """
        ok, err = validar_sintaxis_estatica(sql_roto, "postgres")
        self.assertFalse(ok)
        self.assertIsNotNone(err)

    def test_orden_topologico_padres_antes_que_hijos(self):
        tablas = ["detalle_pedido", "pedidos", "productos", "clientes"]
        relaciones = [
            {
                "desde_tabla": "pedidos",
                "desde_columna": "cliente_id",
                "hacia_tabla": "clientes",
                "hacia_columna": "id",
            },
            {
                "desde_tabla": "detalle_pedido",
                "desde_columna": "pedido_id",
                "hacia_tabla": "pedidos",
                "hacia_columna": "id",
            },
            {
                "desde_tabla": "detalle_pedido",
                "desde_columna": "producto_id",
                "hacia_tabla": "productos",
                "hacia_columna": "id",
            },
        ]
        orden = calcular_orden_topologico(tablas, relaciones)
        self.assertEqual(set(orden), set(tablas))
        self.assertLess(orden.index("clientes"), orden.index("pedidos"))
        self.assertLess(orden.index("pedidos"), orden.index("detalle_pedido"))
        self.assertLess(orden.index("productos"), orden.index("detalle_pedido"))

    def test_diff_sql_reporta_cambios(self):
        orig = "CREATE TABLE a (\n  id INT\n  nombre TEXT\n);"
        corr = "CREATE TABLE a (\n  id INT,\n  nombre TEXT\n);"
        diff = generar_diff_sql(orig, corr)
        self.assertTrue(diff["hubo_cambios"])
        self.assertGreaterEqual(diff["lineas_modificadas"], 1)
        self.assertIn("-  id INT", diff["unified"])
        self.assertIn("+  id INT,", diff["unified"])

    def test_autocorreccion_determinista_errores_simples(self):
        sql_roto = """
        CREATE TABLE clientes (
            id INT PRIMARY KEY
            nombre VARCHAR(80) NOT NULL,
        );
        SELECT * FROM clientes WHERE precio > ‘1000’;
        """
        reparado, cambios = autocorregir_sql_determinista(sql_roto, "mysql")
        self.assertTrue(len(cambios) >= 3)
        ok, err = validar_sintaxis_estatica(reparado, "mysql")
        self.assertTrue(ok, f"Debería validar tras autocorrección determinista: {err}")
        self.assertIn("WHERE precio > 1000;", reparado)

    def test_clasificar_error_sql(self):
        self.assertEqual(
            clasificar_error_sql("1366 (HY000): Incorrect integer value: 'a@b.com'"),
            "tipo_dato",
        )
        self.assertEqual(
            clasificar_error_sql("1452: Cannot add or update a child row: a foreign key constraint fails"),
            "integridad_referencial",
        )
        self.assertEqual(
            clasificar_error_sql("1054 (42S22): Unknown column 'fecha_registro' in 'order clause'"),
            "objeto_inexistente",
        )
        self.assertEqual(
            clasificar_error_sql("[Sintaxis sentencia #1] Expecting )"),
            "sintaxis",
        )

    def test_delimiter_con_comentario_y_control_transaccion(self):
        sql = """
        START TRANSACTION;
        DELIMITER // -- inicio rutina
        CREATE PROCEDURE hola()
        BEGIN
            SELECT 1;
        END //
        DELIMITER ; # fin rutina
        COMMIT;
        """
        stmts = dividir_sentencias_sql(sql, "mysql")
        self.assertEqual(len(stmts), 3)
        self.assertTrue(es_control_transaccion_suelta(stmts[0]))
        self.assertTrue(es_procedimiento_o_funcion(stmts[1]))
        self.assertTrue(es_control_transaccion_suelta(stmts[2]))

    def test_detectar_lenguaje_los_cinco_motores(self):
        mongo_script = """
        use tienda;
        db.clientes.insertMany([
          { _id: 1, nombre: "Ana", correo: "ana@mail.com" },
          { _id: 2, nombre: "Luis", correo: "luis@mail.com" }
        ]);
        db.clientes.aggregate([{ $match: { _id: { $gte: 1 } } }]);
        """
        lang_m, det_m = detectar_lenguaje(mongo_script)
        self.assertEqual(lang_m, "mongodb")
        self.assertEqual(det_m["categoria"], "nosql")

        cass_script = """
        CREATE KEYSPACE tienda WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};
        CREATE TABLE pedidos_por_cliente (
            cliente_id int,
            pedido_id timeuuid,
            total decimal,
            PRIMARY KEY ((cliente_id), pedido_id)
        ) WITH CLUSTERING ORDER BY (pedido_id DESC);
        """
        lang_c, det_c = detectar_lenguaje(cass_script)
        self.assertEqual(lang_c, "cassandra")
        self.assertEqual(det_c["categoria"], "nosql")

        neo_script = """
        CREATE (c:Cliente {id: 1, nombre: 'Ana'})
        CREATE (p:Pedido {id: 10, total: 500})
        CREATE (c)-[:REALIZO]->(p);
        MATCH (c:Cliente)-[:REALIZO]->(p:Pedido) RETURN c.nombre, p.total;
        """
        lang_n, det_n = detectar_lenguaje(neo_script)
        self.assertEqual(lang_n, "neo4j")
        self.assertEqual(det_n["categoria"], "nosql")
