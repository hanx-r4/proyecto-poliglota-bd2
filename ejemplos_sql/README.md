# Carpeta de Scripts de Prueba (`ejemplos_sql/`)

Coloca aquí tus scripts `.sql` propios para cumplir con el entregable **Batería de scripts de prueba** de la Guía del Proyecto Final.

La interfaz web de Django detecta y lista automáticamente cualquier archivo `*.sql` guardado en esta carpeta (puedes recargar la lista con el botón `↻`).

## Requisitos mínimos de la Guía para tus scripts

1. **Cantidad mínima:** al menos **dos (2) scripts** (uno de **MySQL** y uno de **PostgreSQL**).
2. **Complejidad relacional:** mínimo **3 tablas relacionadas** mediante llaves primarias (`PK`) y llaves foráneas (`FK`) (idealmente incluyendo al menos una relación `1:N` fuerte para embeber en MongoDB y una relación `N:M` o tabla puente para destacar relaciones en Neo4j).
3. **Errores intencionales:** incluir errores deliberados de sintaxis o semántica (por ejemplo, coma faltante, tipo de dato inválido, referencia FK a columna inexistente o error en un procedimiento almacenado) para demostrar en vivo el ciclo de autocorrección de la Fase 1.
4. **Opcional recomendado (Taller 3):** incluir al menos un procedimiento almacenado (`DELIMITER //` en MySQL o `$$ ... $$` con `LANGUAGE plpgsql` en PostgreSQL) y 1–2 consultas `SELECT ... JOIN` / `CALL` para mostrar los resultados equivalentes en los cuatro motores.
