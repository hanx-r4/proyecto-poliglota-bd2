# Guía Explicativa del Informe Técnico, Toma de Evidencias y Sustentación en Vivo

Este documento alterno acompaña a [INFORME_EVIDENCIAS.md](INFORME_EVIDENCIAS.md) y está diseñado **para ti como autor del proyecto**. Aquí te explico en detalle:
1. Por qué está redactada cada sección técnica del informe y qué debes dominar de cada una.
2. Cómo completar los espacios de evidencias con tus scripts propios paso a paso.
3. Qué capturas exactas tomar y qué comandos ejecutar en DBeaver, MongoDB Compass/`mongosh`, `cqlsh` y Neo4j Browser.
4. Cómo exportar el informe a PDF profesional si el docente prefiere PDF.
5. Un guion cronometrado (3 a 5 minutos) para grabar el **video demostrativo**.
6. Un banco de preguntas difíciles que suele hacer un docente en la **sustentación en vivo**, con respuestas técnicas sólidas.

---

## 1. Anatomía de `INFORME_EVIDENCIAS.md`: Qué explica cada sección y por qué importa

### Sección 1 — Resumen Ejecutivo y Fundamento Teórico
- **Por qué existe:** En Bases de Datos II no basta con "correr scripts"; el docente evalúa que comprendas **por qué** existe la persistencia políglota y cuándo elegir cada motor.
- **Conceptos clave que respalda:**
  - **ACID vs. BASE** y **Teorema CAP**: PostgreSQL/MySQL priorizan consistencia e integridad referencial; MongoDB optimiza localidad de lectura mediante agregados embebidos; Cassandra prioriza disponibilidad y escrituras masivas con arquitectura *masterless* en anillo (hash Murmur3 + LSM-Tree/SSTables); Neo4j prioriza recorridos profundos con *Index-Free Adjacency*.
  - **Closed-loop self-healing**: El concepto más importante de la arquitectura con agentes IA es que **no confiamos ciegamente en el LLM**; cada salida pasa por un validador real (Docker + `sqlglot` + `cqlsh` + Bolt) y el error exacto se devuelve al agente para autocorregirse.

### Sección 2 — Arquitectura y Separación de Responsabilidades
- **Por qué existe:** La Sección 3 de la Guía exige explícitamente *"patrón MVC o arquitectura por capas, manteniendo separada la interfaz gráfica/web, la lógica de los agentes de IA y la capa de conexión a las bases de datos"*.
- **Cómo defenderla en sustentación:**
  - `migrador/` es el **MVC de Django**: `models.py` (estado e historial en SQLite), `views.py` (endpoints HTTP/JSON), `templates/` y `static/` (UI web), y `services.py` (hilos en segundo plano para que el servidor web nunca se congele).
  - `core/agents/` contiene exclusivamente el cliente Gemini (con backoff 429) y los agentes de las 6 fases. No importa nada de Django.
  - `core/db/` contiene exclusivamente los repositorios de los 5 contenedores (`psycopg2`, `mysql-connector-python`, `pymongo`, `docker exec cqlsh`, `neo4j`). Si mañana cambiaras Django por PyQt6 o FastAPI, `core/` funcionaría sin cambiar una sola línea.

### Sección 3 — Especificación de las 6 Fases (Detalles técnicos que te harán destacar)
1. **Fase 1 (Sanitización + `sqlglot` + ROLLBACK vs. `sandbox_check`):**
   - ¿Por qué limpiamos comentarios y strings `'...'` antes de las regex? Para evitar **falsos positivos**. Si un script PostgreSQL tiene un comentario `-- nota: no usar AUTO_INCREMENT` o un `DEFAULT 'ENGINE=InnoDB'`, sin sanitización el detector sumaría puntos erróneos a MySQL.
   - ¿Por qué PostgreSQL usa `ROLLBACK` y MySQL usa la base temporal `sandbox_check`? **Esta es pregunta clásica de DBA:** en PostgreSQL el DDL (`CREATE TABLE`, `ALTER TABLE`) es **transaccional**, así que puedes ejecutar todo el script y hacer `ROLLBACK` dejando la BD intacta. En MySQL, las sentencias DDL provocan un **commit implícito**, por lo que un `ROLLBACK` no deshace un `CREATE TABLE`; por eso validamos en una BD efímera `sandbox_check` que luego eliminamos.
   - ¿Por qué implementamos un *splitter* propio (`dividir_sentencias_sql`) en vez de hacer `sql.split(";")`? Porque los procedimientos almacenados tienen `;` dentro de su cuerpo (`BEGIN ... END;`), delimitados por `DELIMITER //` en MySQL o por bloques *dollar-quoted* `$$ ... $$` en PostgreSQL. Un `.split(";")` ingenuo rompería cualquier procedimiento almacenado.
2. **Fase 2 (`information_schema` + Algoritmo de Kahn):**
   - No le pedimos al LLM que "adivine" las tablas leyendo el texto SQL: materializamos el DDL en el motor real y leemos `information_schema` (`columns`, `table_constraints`, `key_column_usage`, `constraint_column_usage`, `check_constraints`, `routines`).
   - Con las FKs reales construimos un grafo dirigido de dependencias y aplicamos el **algoritmo de Kahn** ($O(V + E)$) para obtener el **orden topológico** exacto (padres antes que hijos).
3. **Fase 3 (Poblado transaccional con cardinalidad exacta):**
   - Se exige que cada tabla quede con **exactamente $N$ registros** (validado en $[1, 50]$). Tras insertar en una transacción atómica, `contar_filas_por_tabla` ejecuta `SELECT COUNT(*)` en cada tabla; si alguna tiene $N-1$ o $N+1$ filas (o falla un `UNIQUE`/`CHECK`/`FK`), hace `ROLLBACK` y reenvía el error exacto a Gemini.
4. **Fase 4 (MongoDB — Embebido vs. Referenciado):**
   - Relaciones **1:N fuertes** (ej. ítems de un pedido, notas de una matrícula): se **embeben** como arreglo de subdocumentos dentro del padre, evitando `$lookup` y ganando atomicidad de escritura en un solo documento.
   - Relaciones **N:M** o entidades principales consultadas de forma independiente (ej. clientes, productos, cursos): se **referencian** por ID para evitar duplicación descontrolada y el límite BSON de 16 MB.
5. **Fase 5 (Cassandra — *Query-Driven* + `cqlsh` vía Docker):**
   - En Cassandra se modela **a partir de las consultas** (*query-driven*), no desde el diagrama ER normalizado. No existen `JOIN` ni `FOREIGN KEY`.
   - La **Partition Key** (primer componente de `PRIMARY KEY`) decide en qué nodo del anillo cae el registro mediante hash (Murmur3); las **Clustering Columns** ordenan las filas físicamente en disco dentro de esa partición y garantizan unicidad para que un `INSERT` no sobreescriba otro.
   - Usamos `docker exec -i poliglota_cassandra cqlsh` porque el driver Python `cassandra-driver` falla con frecuencia al compilar extensiones C/Cython en Python 3.12+ y Windows; `cqlsh` dentro del contenedor es 100% reproducible y está explícitamente permitido en la Fase 5 de la Guía.
6. **Fase 6 (Neo4j — Grafo de Propiedades Etiquetadas):**
   - Las tablas de entidades pasan a **nodos** con etiqueta (`:Cliente`, `:Pedido`), las FKs 1:N pasan a **aristas dirigidas** (`[:REALIZO]`), y las tablas puente N:M (que en SQL existen solo por una limitación del modelo relacional) desaparecen como tabla intermedia y se convierten en **relaciones dirigidas con propiedades** (`[:CONTIENE {cantidad: 3}]`).

### Sección 4 — Infraestructura y Seguridad
- Explica por qué limitamos memoria JVM en Cassandra (`768M`) y Neo4j (`256m–512m`): sin esos límites, Cassandra + Neo4j juntos pueden consumir más de 4–6 GB de RAM y colapsar un portátil durante la sustentación.
- Explica la higiene Git: `.env` ignorado, `.env.example` limpio, cero llaves quemadas en código.

### Secciones 5, 6 y 7 — Evidencias, Pruebas y Matriz de Cumplimiento
- La **Sección 5** ya trae exactamente los espacios y comandos listos para pegar tus resultados reales y tus 10 capturas.
- La **Sección 6** demuestra rigor de ingeniería de software (13 pruebas automatizadas pasando).
- La **Sección 7** funciona como una lista de chequeo visual para que el docente verifique de un vistazo que cumpliste el 100% de la Guía.

---

## 2. Paso a Paso: Cómo Completar tus Evidencias Reales

Cuando tengas listos tus 2 scripts propios (uno de MySQL y uno de PostgreSQL):

1. **Guarda tus scripts en `ejemplos_sql/`**, por ejemplo:
   - `ejemplos_sql/01_postgres_mi_dominio.sql`
   - `ejemplos_sql/02_mysql_mi_dominio.sql`
   *(Asegúrate de que cada uno tenga mínimo 3 tablas con PK/FK y 1 o 2 errores intencionales de sintaxis o semántica, más al menos un procedimiento almacenado y 1–2 consultas `SELECT`.)*
2. **Levanta los 5 contenedores y verifica que todos estén `healthy`:**
   ```bash
   cd /mnt/HDDGOD/bd2/proyecto_poliglota
   docker compose up -d
   docker compose ps
   ```
3. **Inicia el servidor Django:**
   ```bash
   source .venv/bin/activate
   python manage.py runserver
   ```
4. **Ejecuta tu script en `http://127.0.0.1:8000/`**:
   - Selecciona tu script desde el desplegable `ejemplos_sql/`.
   - Elige la cantidad de registros (ej. `5` o `8` registros por tabla).
   - Haz clic en **Ejecutar Pipeline Completo (6 Fases)**.
   - Al terminar, haz clic en **Exportar Auditoría Completa (.json)** para tener a mano las justificaciones exactas de MongoDB, Cassandra y Neo4j para copiarlas en la Sección 5 de `docs/INFORME_EVIDENCIAS.md`.
5. **Toma las 10 capturas y guárdalas en `docs/capturas/`** con estos nombres exactos (ya están enlazados en `INFORME_EVIDENCIAS.md`):

| Archivo en `docs/capturas/` | Qué debe mostrar la captura |
| :--- | :--- |
| `01_interfaz_carga_y_salud.png` | Barra superior con los 6 indicadores en verde + script SQL con errores cargado en el editor + selector de registros. |
| `02_auditoria_dialecto_y_esquema.png` | Pestaña **1. Consola y Auditoría**: logs completos + puntaje de dialecto + tablas/PK/FK/orden topológico. |
| `03_diff_sql_corregido.png` | Pestaña **2. Diff SQL**: comparación lado a lado mostrando las líneas rojas/verdes donde Gemini corrigió tus errores. |
| `04_verificacion_dbeaver_sql.png` | **DBeaver** conectado al contenedor (`5433` Postgres o `3307` MySQL) mostrando las tablas creadas y filas pobladas. |
| `05_interfaz_mongodb.png` | Pestaña **4. MongoDB** en Django mostrando la justificación de embebido/referenciado y pipelines ejecutados. |
| `06_verificacion_mongodb_compass_mongosh.png` | **MongoDB Compass** (conectado a `mongodb://127.0.0.1:27017`) o salida de `mongosh` mostrando los documentos reales. |
| `07_interfaz_cassandra.png` | Pestaña **5. Cassandra** en Django mostrando la justificación de Partition Keys, DDL CQL y salida tabular. |
| `08_verificacion_cassandra_cqlsh.png` | Terminal ejecutando `docker exec -it poliglota_cassandra cqlsh` con `DESCRIBE TABLES;` y `SELECT * FROM ...`. |
| `09_interfaz_neo4j.png` | Pestaña **6. Neo4j** en Django mostrando la justificación, etiquetas, relaciones y consultas Cypher. |
| `10_verificacion_neo4j_browser.png` | **Neo4j Browser** (`http://127.0.0.1:7474/browser/`) mostrando el grafo visual interactivo de `MATCH (n)-[r]->(m) RETURN n, r, m`. |

6. **Exportar `INFORME_EVIDENCIAS.md` a PDF (opcional si deseas entregar ambos):**
   - Puedes dejar `docs/INFORME_EVIDENCIAS.md` en Markdown (la Guía acepta **PDF o Markdown**) y, si quieres generar también el PDF con los diagramas Mermaid renderizados, abrir `INFORME_EVIDENCIAS.md` con la extensión *Markdown PDF* en VS Code o imprimir la vista previa renderizada desde el navegador.

---

## 3. Guion Sugerido para el Video Demostrativo (3 a 5 minutos)

La Guía pide una grabación de **3 a 5 minutos** mostrando el flujo completo de principio a fin:

- **0:00 – 0:30 | Presentación e Infraestructura Docker:**
  - Muestra en terminal `docker compose ps` con los 5 contenedores (`poliglota_postgres`, `poliglota_mysql`, `poliglota_mongo`, `poliglota_cassandra`, `poliglota_neo4j`) en estado `healthy`.
  - Menciona brevemente la separación modular del repositorio (`migrador/` Django MVC, `core/agents/`, `core/db/`, `.env` protegido por `.gitignore`).
- **0:30 – 1:15 | Carga del Script con Errores y Configuración:**
  - Abre `http://127.0.0.1:8000/`. Muestra los 6 indicadores de salud en verde.
  - Carga tu script `.sql` con errores deliberados y señala rápidamente 1 o 2 errores en el editor.
  - Selecciona el número de registros por tabla (ej. `5`) y haz clic en **Ejecutar Pipeline Completo (6 Fases)**.
- **1:15 – 2:30 | Ejecución en Vivo y Visor de Auditoría:**
  - Mientras corre la barra de progreso y la consola en vivo (sin congelar el navegador), explica qué hace cada fase.
  - Al finalizar, recorre las pestañas:
    1. **Consola y Auditoría**: muestra el dialecto detectado, los patrones/puntajes y las tablas/PK/FK reales con su orden topológico.
    2. **Diff SQL**: señala las líneas corregidas automáticamente y el botón de descarga del `.sql`.
    3. **SQL y Consultas**: muestra los conteos exactos por tabla y los resultados de `SELECT`/`CALL`.
    4. **MongoDB, Cassandra y Neo4j**: lee en 10 segundos la justificación de modelado de cada agente y las consultas equivalentes ejecutadas.
- **2:30 – 4:30 | Verificación Real en los Cuatro Destinos (Evidencia Irrefutable):**
  - **SQL (DBeaver):** ejecuta un `SELECT` rápido mostrando las filas exactas pobladas.
  - **MongoDB (Compass o `mongosh`):** abre `migracion_poliglota` y expande un documento mostrando el arreglo embebido.
  - **Cassandra (`cqlsh`):** ejecuta `USE migracion_poliglota; DESCRIBE TABLES; SELECT * FROM <tabla> LIMIT 5;`.
  - **Neo4j Browser (`http://127.0.0.1:7474`):** ejecuta `MATCH (n)-[r]->(m) RETURN n, r, m` y mueve un poco los nodos del grafo visual para demostrar que es real y en vivo.
- **4:30 – 5:00 | Cierre:**
  - Muestra brevemente los botones de ejecución por fase y el historial persistido en SQLite. Cierra agradeciendo.

---

## 4. Banco de Preguntas Frecuentes para la Sustentación en Vivo

1. **¿Qué pasa si un script PostgreSQL menciona `AUTO_INCREMENT` dentro de un comentario? ¿Se confunde el detector?**
   - *Respuesta:* No. En `core/sql_utils.py`, la función `limpiar_sql_para_deteccion()` elimina comentarios (`--`, `#`, `/* */`) y vacía literales `'...'` antes de evaluar los patrones ponderados. Además, está cubierto por la prueba unitaria `test_limpiar_comentarios_y_literales_evita_falsos_positivos`.

2. **¿Cómo validan el script contra Docker sin dejar tablas basura si tiene errores o si es solo validación?**
   - *Respuesta:* En PostgreSQL usamos `autocommit = False` y ejecutamos `ROLLBACK` al terminar (DDL transaccional). En MySQL el DDL hace *commit* implícito, así que creamos una base temporal `sandbox_check`, probamos el script ahí y la eliminamos en el bloque `finally`.

3. **¿Cómo garantizan que no haya errores de llave foránea al insertar datos sintéticos?**
   - *Respuesta:* En la Fase 2 extraemos las FKs reales de `information_schema` y calculamos el orden topológico con el algoritmo de Kahn (tablas padre antes que tablas hijo). En la Fase 3 pasamos ese orden al agente poblador, ejecutamos los `INSERT` en transacción y validamos con `SELECT COUNT(*)` que cada tabla tenga exactamente $N$ registros; si viola cualquier restricción (`FK`, `UNIQUE`, `CHECK`, `NOT NULL`), hacemos `ROLLBACK` y reenviamos el error exacto a Gemini para autocorrección.

4. **¿Por qué MongoDB embebe unas tablas y referencia otras?**
   - *Respuesta:* Embebemos relaciones `1:N` fuertes (composiciones donde los hijos se consultan junto al padre) para leer todo en un único acceso sin `$lookup`. Referenciamos entidades independientes o relaciones `N:M` para evitar duplicación masiva y no acercarnos al límite BSON de 16 MB por documento.

5. **¿Por qué en Cassandra no tradujeron directamente las mismas tablas normalizadas con `FOREIGN KEY`?**
   - *Respuesta:* Cassandra no soporta `JOIN` ni `FOREIGN KEY` porque está diseñada para distribución en clúster sin nodo maestro. Modelamos *query-driven*: tablas desnormalizadas por patrón de consulta con *Partition Key* (ubicación en el anillo) y *Clustering Columns* (orden y unicidad dentro de la partición).

6. **¿Qué ventaja tiene Neo4j frente a SQL para relaciones complejas?**
   - *Respuesta:* Neo4j usa *Index-Free Adjacency*: atravesar una relación es seguir un puntero en memoria ($O(1)$ por arista), por lo que consultas de varios saltos (*multi-hop*) no se degradan exponencialmente como múltiples `JOIN` en tablas grandes, y las tablas puente `N:M` se representan de forma natural como aristas con propiedades.

7. **¿Por qué usan `docker exec ... cqlsh` en vez de `cassandra-driver`?**
   - *Respuesta:* Porque `cqlsh` vive dentro de la imagen oficial `cassandra:4.1` con su entorno Python/CQL ya compatible, evitando errores de compilación de `cassandra-driver` en Python 3.12+ o Windows, y garantizando portabilidad total en cualquier equipo con Docker.

8. **¿Qué ocurre si la API gratuita de Gemini devuelve error `429` (límite de cuota) en medio de una corrida?**
   - *Respuesta:* `GeminiAgentClient` detecta `429`/`RESOURCE_EXHAUSTED` (y también errores `404` de modelos retirados), aplica backoff exponencial (respetando el `retryDelay` si el servidor lo indica), informa el tiempo de espera en la consola web en vivo y, si el modelo principal (`gemini-3.5-flash`) agota reintentos, hace *fallback* automático a `gemini-3.5-flash-lite`. Además, la UI permite re-ejecutar únicamente la fase faltante (p. ej. Fase 5 o Fase 6) sin volver a gastar cuota en las fases 1 a 4.
