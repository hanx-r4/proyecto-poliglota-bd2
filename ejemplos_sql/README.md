# Batería de Scripts de Prueba (`ejemplos_sql/`)

Esta carpeta contiene los scripts SQL de validación incluidos en el proyecto. La interfaz web de Django detecta y lista automáticamente cualquier archivo `*.sql` ubicado aquí para cargarlo directamente en el editor.

## Scripts incluidos

| Archivo | Motor | Estructura Relacional (PK / FK / Rutinas) | Errores Intencionales para Validación de Fase 1 |
| :--- | :--- | :--- | :--- |
| `01_ecommerce_mysql_errores.sql` | **MySQL 8.0** | 5 tablas (`categorias`, `clientes`, `productos`, `pedidos`, `detalle_pedidos`), 4 llaves foráneas, restricciones `UNIQUE`/`CHECK`/`ENUM` y procedimiento almacenado `resumen_pedidos_cliente` (`DELIMITER //`) + 2 consultas `SELECT ... INNER JOIN`. | Coma faltante en `clientes`, referencia FK a columna inexistente `productos(id_prod)` en `detalle_pedidos` y columna inexistente `p.fecha_creacion` en `ORDER BY`. |
| `02_clinica_postgres_errores.sql` | **PostgreSQL 16** | 5 tablas (`especialidades`, `medicos`, `pacientes`, `citas`, `recetas`), 4 llaves foráneas, tipos `SERIAL`/`TIMESTAMPTZ`/`NUMERIC`, restricciones `UNIQUE`/`CHECK` y función `total_citas_por_especialidad` (`LANGUAGE plpgsql`, `$$ ... $$`) + 2 consultas `SELECT ... JOIN`. | Coma faltante en `medicos`, tipo de dato inválido `VARCAR(20)` en `pacientes` y referencia FK a columna inexistente `medicos(medico_id)` en `citas`. |
