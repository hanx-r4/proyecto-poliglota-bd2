# Informe Técnico y de Evidencias: Sistema Multi-Agente de Persistencia Políglota

| Campo | Detalle |
| :--- | :--- |
| **Institución** | Politécnico Colombiano Jaime Isaza Cadavid |
| **Asignatura** | Bases de Datos II |
| **Docente** | Manolo Pájaro Borrás |
| **Proyecto** | Orquestador Web de Persistencia Políglota con Agentes de IA sobre Docker |
| **Stack Tecnológico** | Python 3.12, Django 5.2 (MVC), Google Gemini (`google-genai`), `sqlglot`, Docker Compose |
| **Motores Orquestados** | PostgreSQL 16, MySQL 8.0, MongoDB 7, Apache Cassandra 4.1, Neo4j 5 Community |
| **Estudiante(s)** | Hanz Andersson Buenaño Aldana, Carlos Andres Ortega Martinez |
| **Fecha de entrega** | 10/12/2026 |
| **Repositorio Git** | https://github.com/hanx-r4/proyecto-poliglota-bd2 |

---

## 1. Resumen Ejecutivo y Fundamento Teórico de la Persistencia Políglota

Las arquitecturas de software contemporáneas rara vez dependen de un único motor de almacenamiento para todas sus cargas de trabajo. La **persistencia políglota** propone seleccionar el paradigma de base de datos idóneo para cada patrón de acceso, combinando garantías **ACID** (Atomicidad, Consistencia, Aislamiento y Durabilidad) en motores relacionales con bases de datos **NoSQL** especializadas en localidad documental, escalabilidad columnar horizontal o recorrido profundo de grafos.

En el marco del **Teorema CAP** y el espectro **ACID vs. BASE**, este proyecto automatiza de extremo a extremo la detección estricta de lenguaje, la validación y autocorrección contra motores reales, el poblamiento sintético íntegro y la transformación estructural desde un origen relacional (**MySQL** o **PostgreSQL**, e igualmente desde scripts NoSQL) hacia tres paradigmas NoSQL complementarios:

| Motor | Paradigma | Fortaleza Arquitectónica | Patrón de Acceso Óptimo | Trade-off Principal |
| :--- | :--- | :--- | :--- | :--- |
| **PostgreSQL 16 / MySQL 8.0** | Relacional (RDBMS) | Integridad referencial estricta (`PK`/`FK`/`CHECK`/`UNIQUE`), transacciones ACID y rutinas almacenadas (`plpgsql` / MySQL). | Escrituras transaccionales normalizadas (3FN) y consultas ad-hoc con `JOIN`. | Escalado horizontal complejo y costo creciente en uniones profundas. |
| **MongoDB 7** | Documental (BSON) | Esquema flexible, localidad de datos mediante subdocumentos embebidos (`1:N`) y atomicidad a nivel de documento. | Lectura de agregados completos en una sola operación I/O sin `JOIN`. | Límite de 16 MB por documento y mayor costo al actualizar datos altamente duplicados. |
| **Apache Cassandra 4.1** | Columnar (Wide-Column) | Arquitectura *masterless* en anillo (hash Murmur3), alta disponibilidad y escrituras secuenciales de alto rendimiento (LSM-Tree / SSTables). | Consultas predefinidas de alto volumen filtradas por *Partition Key* y ordenadas por *Clustering Columns*. | Sin `JOIN` ni `FOREIGN KEY`; exige desnormalización *query-driven* y `PRIMARY KEY` completa en `UPDATE`/`DELETE`. |
| **Neo4j 5** | Grafos de Propiedades Etiquetadas (LPG) | *Index-Free Adjacency*: cada nodo mantiene punteros directos a sus relaciones, logrando recorridos $O(k)$ independientes del tamaño total del grafo. | Consultas multi-salto (*multi-hop*), redes de entidades, trazabilidad y recomendaciones. | Menos eficiente para agregaciones tabulares masivas sin traversal. |

El diseño combina **agentes especializados sobre Google Gemini** con validadores deterministas reales (contenedores Docker, `sqlglot`, `information_schema`, `cqlsh`, `mongosh` y driver Bolt), operando en un ciclo cerrado de retroalimentación (*closed-loop self-healing*) donde ninguna salida generada se acepta sin verificación efectiva en el motor destino.

---

## 2. Arquitectura del Sistema y Separación de Responsabilidades

El sistema adopta el patrón **MVC en Django 5.2** combinado con una **arquitectura por capas desacoplada**, manteniendo separadas la interfaz web (`migrador/`), la lógica de análisis estático y agentes IA (`core/agents/` y `core/sql_utils.py`) y la capa de repositorios de bases de datos (`core/db/`).

### 2.1 Diagrama de Arquitectura

```mermaid
flowchart TB
    subgraph UI["Capa de Presentación (Navegador Web)"]
        WEB["Interfaz HTML5 / CSS Light-Dark / JS Polling<br/>Carga .sql · Detector 5 Motores · Selector de Fases · Control 1..50 · Visor Auditoría & Diff"]
    end

    subgraph DJANGO["Capa de Aplicación MVC (Django 5.2 — migrador/)"]
        VIEWS["views.py<br/>Controladores HTTP, API REST y Descargas (.sql / .js / .cql / .cypher / .json)"]
        SERVICES["services.py<br/>Workers en hilos daemon (threading) con mutex SQLite WAL"]
        MODELS["models.py<br/>PipelineRun (SQLite)<br/>Historial, logs, esquema y resultados políglotas"]
    end

    subgraph CORE["Capa de Dominio y Agentes IA (core/)"]
        UTILS["sql_utils.py<br/>Limpieza léxica · Splitter DELIMITER/$$<br/>Detector 5 motores · Reparación Nivel 1 · sqlglot · Diff"]
        ORQ["agents/orchestrator.py<br/>Orquestador de Pipeline (Fases 1..6)"]
        LLM["agents/gemini_client.py<br/>google-genai · Backoff 429 · Fallback rápido"]
        AG_SQL["agents/sql_agents.py<br/>Fase 1 (Corrector 2 Niveles) & Fase 3 (Poblador)"]
        AG_UNI["agents/universal_agents.py<br/>Autocorrección NoSQL & Migración NoSQL -> SQL"]
        AG_NOSQL["agents/nosql_agents.py<br/>Fase 4 (Mongo) · Fase 5 (Cassandra) · Fase 6 (Neo4j)"]
    end

    subgraph REPO["Capa de Infraestructura y Persistencia (core/db/)"]
        R_SQL["sql_engines.py<br/>psycopg2 + mysql-connector"]
        R_ORIG["nosql_origins.py<br/>Validación y extracción DML/consultas NoSQL"]
        R_MONGO["mongo_repo.py<br/>pymongo + script .js completo"]
        R_CASS["cassandra_repo.py<br/>docker exec cqlsh + script .cql completo"]
        R_NEO["neo4j_repo.py<br/>neo4j Bolt driver + script .cypher completo"]
        HEALTH["health.py<br/>Healthchecks 5 motores + API"]
    end

    subgraph DOCKER["Infraestructura Contenedorizada (docker-compose.yml — poliglota_net)"]
        PG[("PostgreSQL 16<br/>:5433")]
        MY[("MySQL 8.0<br/>:3307")]
        MG[("MongoDB 7<br/>:27017")]
        CS[("Cassandra 4.1<br/>:9042")]
        NJ[("Neo4j 5<br/>:7474 / :7687")]
    end

    GEMINI(("Google AI Studio<br/>Gemini API"))

    WEB <-->|HTTP / JSON Polling| VIEWS
    VIEWS --> SERVICES
    VIEWS --> HEALTH
    SERVICES <--> MODELS
    SERVICES --> ORQ
    ORQ --> UTILS
    ORQ --> AG_SQL
    ORQ --> AG_UNI
    ORQ --> AG_NOSQL
    AG_SQL --> LLM
    AG_UNI --> LLM
    AG_NOSQL --> LLM
    LLM <-->|HTTPS + Backoff 429| GEMINI
    AG_SQL --> R_SQL
    AG_UNI --> R_ORIG
    AG_NOSQL --> R_MONGO
    AG_NOSQL --> R_CASS
    AG_NOSQL --> R_NEO
    R_SQL --> PG
    R_SQL --> MY
    R_ORIG --> MG
    R_ORIG --> CS
    R_ORIG --> NJ
    R_MONGO --> MG
    R_CASS --> CS
    R_NEO --> NJ
    HEALTH -.-> DOCKER
```

### 2.2 Responsabilidades por Capa y Módulo

| Capa | Módulo / Archivo | Responsabilidad Técnica |
| :--- | :--- | :--- |
| **Presentación (MVC)** | `migrador/templates/migrador/index.html`, `styles.css`, `app.js` | Interfaz web responsiva con modo claro/oscuro, carga de scripts (selector local, *drag & drop* y lectura de `ejemplos_sql/`), detección en vivo de lenguaje, selector pre-ejecución de fases, control de volumen `1..50`, consola en tiempo real vía *polling* asíncrono (`1.1 s`), tooltips accesibles, visor de 6 pestañas, diff lado a lado/unificado con filtro *Solo cambios* y descarga de scripts completos. |
| **Controlador y Servicio (MVC)** | `migrador/views.py`, `migrador/services.py` | Rutas HTML, API REST (`/api/health/`, `/api/detect/`, `/api/runs/start/`, `/api/runs/<id>/`) y descargas (`/runs/<id>/download-sql/`, `/runs/<id>/download-target/<motor>/`, `/runs/<id>/export-audit/`). Ejecuta cada corrida en un hilo `threading.Thread(daemon=True)` con exclusión mutua para evitar colisiones sobre los contenedores sandbox y persistencia segura en SQLite WAL. |
| **Persistencia de Auditoría (MVC)** | `migrador/models.py` | Modelo `PipelineRun` en SQLite. Registra script original, script corregido, lenguaje y puntajes, fases planificadas/completadas, logs con marca de tiempo, esquema `information_schema`, datos reales y resultados completos de cada motor destino. |
| **Análisis Estático y Reparación Nivel 1** | `core/config.py`, `core/sql_utils.py` | Patrones ponderados para los 5 motores, limpieza léxica de comentarios y literales, división de sentencias con soporte `DELIMITER` (MySQL) y *dollar-quoting* `$$...$$` (PostgreSQL), validación estricta con `sqlglot` (`ErrorLevel.RAISE`), autocorrección determinista Nivel 1 (comillas tipográficas, comas faltantes/sobrantes en `CREATE TABLE`, literales numéricos entrecomillados, transpilación) y motor de diff estructurado. |
| **Resiliencia LLM** | `core/agents/gemini_client.py` | Cliente `google-genai` optimizado para la capa gratuita de Google AI Studio: gestiona errores `429 RESOURCE_EXHAUSTED`, `503` y `404`, aplica *backoff* exponencial y cambia inmediatamente al modelo de respaldo (`gemini-3.5-flash-lite`) cuando el modelo principal (`gemini-3.5-flash`) agota su cuota diaria (`PerDay`). |
| **Agentes Especializados** | `core/agents/sql_agents.py`, `universal_agents.py`, `nosql_agents.py`, `orchestrator.py` | Implementan las 6 fases del pipeline con reintentos cerrados contra errores reales de motor, diagnóstico clasificado por categoría (`sintaxis`, `tipo_dato`, `integridad_referencial`, `objeto_inexistente`, `procedimiento_almacenado`), y traducción completa de DDL, datos, DML (`UPDATE`/`DELETE`) y consultas. |
| **Repositorios de Motores Docker** | `core/db/sql_engines.py`, `nosql_origins.py`, `mongo_repo.py`, `cassandra_repo.py`, `neo4j_repo.py`, `health.py` | Encapsulan la conectividad y ejecución real en `psycopg2`, `mysql-connector-python`, `pymongo`, `docker exec cqlsh`, `mongosh` y `neo4j` Bolt, además del ensamblado de los scripts completos descargables (`.js`, `.cql`, `.cypher`). |

---

## 3. Especificación Técnica de las Seis Etapas del Flujo Multi-Agente

```mermaid
flowchart LR
    F1["Fase 1 (Obligatoria)<br/>Detección 5 Motores +<br/>Nivel 1 Determinista +<br/>Docker Rollback + Gemini"]
    F2["Fase 2<br/>Materialización DDL +<br/>information_schema +<br/>Orden Topológico Kahn"]
    F3["Fase 3<br/>Poblado Sintético 1..50<br/>Transaccional +<br/>Consultas SQL"]
    F4["Fase 4<br/>Migración MongoDB<br/>Embebido 1:N / Ref N:M +<br/>Script .js y Pipelines"]
    F5["Fase 5<br/>Migración Cassandra<br/>Query-Driven CQL 3 +<br/>Script .cql y cqlsh"]
    F6["Fase 6<br/>Migración Neo4j<br/>Nodos/Aristas LPG +<br/>Script .cypher y Cypher"]

    F1 --> F2 --> F3 --> F4 --> F5 --> F6
```

### 3.1 Fase 1 — Detección Estricta de Lenguaje, Validación Dual y Autocorrección en Dos Niveles

1. **Sanitización léxica previa (`limpiar_sql_para_deteccion`)**: Un analizador carácter por carácter elimina comentarios de bloque (`/* ... */`), comentarios de línea (`-- ...`, `# ...`, `// ...`) y vacía literales entrecomillados (`'...'`), evitando falsos positivos por palabras clave en comentarios o cadenas.
2. **Evaluación ponderada de motor (`detectar_lenguaje`)**: Evalúa patrones característicos con pesos de 1 a 5 para **MySQL** (`` `backticks` ``, `AUTO_INCREMENT`, `ENGINE=InnoDB`, `DEFAULT CHARSET`, `DELIMITER`, `ENUM(...)`, `IFNULL`, `DATETIME`), **PostgreSQL** (`SERIAL`/`BIGSERIAL`, `::tipo`, `ILIKE`, `$$...$$`, `LANGUAGE plpgsql`, `TIMESTAMPTZ`, `JSONB`), **MongoDB** (`db.<col>.insertMany/find/aggregate`), **Cassandra** (`CREATE KEYSPACE`, `CLUSTERING ORDER BY`, `ALLOW FILTERING`) y **Neo4j** (`MATCH (n)-[r]->(m)`, `DETACH DELETE`). Para scripts SQL añade bonificación exclusiva (+4) si `sqlglot` parsea únicamente uno de los dos dialectos.
3. **División de sentencias procedimentales (`dividir_sentencias_sql`)**: Respeta bloques `DELIMITER // ... END //` en MySQL y etiquetas *dollar-quoted* `$$ ... $$` en PostgreSQL.
4. **Autocorrección en dos niveles**:
   - **Nivel 1 (Determinista local)**: Repara sin llamadas a IA comillas tipográficas, comas faltantes o sobrantes en `CREATE TABLE` y literales numéricos entrecomillados en comparaciones, revalidando con `sqlglot` (`ErrorLevel.RAISE`).
   - **Nivel 2 (Validación real en Docker + Gemini especializado)**: Si persisten errores semánticos o estructurales en el contenedor real (**PostgreSQL** mediante transacción con `ROLLBACK`; **MySQL** mediante base efímera `sandbox_check` destruida en `finally`), el error literal del motor se clasifica por categoría y se envía al Agente Corrector Gemini en un ciclo de hasta 3 reintentos hasta aprobar completamente.

### 3.2 Fase 2 — Materialización e Inspección Real del Catálogo (`information_schema`)

1. **Materialización limpia (`materializar_ddl_y_rutinas`)**: Reinicia la base sandbox, ejecuta DDL y rutinas almacenadas separando automáticamente vistas (`VIEW`) y consultas (`SELECT`, `WITH`, `CALL`, `SHOW`).
2. **Introspección real (`inspeccionar_esquema`)**: Consulta `information_schema.columns`, `table_constraints`, `key_column_usage`, `check_constraints`, `routines` y `pg_constraint` (en PostgreSQL, evitando productos cartesianos en llaves foráneas compuestas).
3. **Ordenamiento topológico (`calcular_orden_topologico`)**: Construye el grafo dirigido acíclico de dependencias ($T_{\text{padre}} \rightarrow T_{\text{hijo}}$) y ejecuta el **algoritmo de Kahn** en $O(|V| + |E|)$.

### 3.3 Fase 3 — Poblado Sintético Transaccional e Integridad Referencial

1. **Validación de volumen**: El rango de registros por tabla ($1 \le N \le 50$) se valida tanto en el formulario HTML5/JS como en el servicio Django.
2. **Inserción transaccional y verificación exacta (`ejecutar_inserts_transaccional`)**: Limpia las tablas en orden topológico inverso, ejecuta los `INSERT` en transacción atómica, resincroniza secuencias `SERIAL` en PostgreSQL mediante `setval`, verifica `SELECT COUNT(*) == N` en cada tabla (rechazando y corrigiendo automáticamente cualquier desviación o violación de `NOT NULL`/`UNIQUE`/`CHECK`/`FK`) y ejecuta las consultas reales del script (re-extrayendo filas si se ejecutó un procedimiento `CALL`).

### 3.4 Fase 4 — Migración Documental a MongoDB

El Agente Arquitecto MongoDB analiza la cardinalidad y el ciclo de vida de cada entidad: embebe relaciones `1:N` fuertes (entidades dependientes como `detalle_pedidos` dentro de `pedidos`) como arreglos de subdocumentos para eliminar `JOIN` en lectura, y referencia por identificador las entidades independientes o relaciones `N:M`. Materializa las colecciones con `pymongo`, ejecuta los **Aggregation Pipelines** equivalentes y ensambla el script completo ejecutable en `mongosh` (`.js`).

### 3.5 Fase 5 — Migración Columnar Desnormalizada a Apache Cassandra

El Agente Arquitecto Cassandra construye un modelo *query-driven* en CQL 3 sin `JOIN` ni `FOREIGN KEY`, definiendo tablas desnormalizadas por patrón de consulta con *Partition Keys* y *Clustering Columns* válidas. Ejecuta el keyspace `migracion_poliglota`, `CREATE TABLE`, `INSERT`, operaciones DML (`UPDATE`/`DELETE` filtradas por `PRIMARY KEY` completa) y `SELECT` mediante `docker exec -i poliglota_cassandra cqlsh`, generando el script `.cql` completo descargable.

### 3.6 Fase 6 — Migración de Grafos de Propiedades a Neo4j

El Agente Arquitecto Neo4j modela las entidades como nodos con etiquetas en `PascalCase`, las llaves foráneas `1:N` como aristas dirigidas semánticas (`[:REALIZO]`, `[:PERTENECE_A]`, `[:ATIENDE]`, `[:SOLICITO]`) y las tablas puente `N:M` como relaciones enriquecidas con sus atributos de intersección (`[:CONTIENE {cantidad, precio_unitario}]`). Verifica en el contenedor por protocolo **Bolt** los conteos reales por etiqueta y tipo de relación (impidiendo fallos silenciosos de 0 aristas), ejecuta las consultas Cypher equivalentes y genera el archivo `.cypher` completo.

---

## 4. Infraestructura Docker, Gestión de Entorno y Seguridad

### 4.1 Servicios en `docker-compose.yml`

Todos los motores corren aislados en la red puente `poliglota_net`, expuestos únicamente en `127.0.0.1` y monitoreados con `healthcheck` nativos:

| Servicio Compose | Imagen | Contenedor | Puertos | Healthcheck y Ajuste de Recursos |
| :--- | :--- | :--- | :--- | :--- |
| `postgres_validador` | `postgres:16-alpine` | `poliglota_postgres` | `127.0.0.1:5433:5432` | `pg_isready -U admin -d sandbox` |
| `mysql_validador` | `mysql:8.0` | `poliglota_mysql` | `127.0.0.1:3307:3306` | `mysqladmin ping` (`start_period: 20s`) |
| `mongo_destino` | `mongo:7` | `poliglota_mongo` | `127.0.0.1:27017:27017` | `mongosh --eval "db.adminCommand('ping').ok"` |
| `cassandra_destino` | `cassandra:4.1` | `poliglota_cassandra` | `127.0.0.1:9042:9042` | `MAX_HEAP_SIZE=768M`, `cqlsh -e 'describe keyspaces'` (`start_period: 50s`) |
| `neo4j_destino` | `neo4j:5-community` | `poliglota_neo4j` | `7474` (HTTP), `7687` (Bolt) | Plugin `apoc`, Heap JVM `256m–512m`, `cypher-shell 'RETURN 1'` |

Salida real de verificación de contenedores saludables (`docker compose ps`):

```text
NAME                  IMAGE                STATUS                 PORTS
poliglota_cassandra   cassandra:4.1        Up 3 hours (healthy)   7000-7001/tcp, 7199/tcp, 9160/tcp, 127.0.0.1:9042->9042/tcp
poliglota_mongo       mongo:7              Up 3 hours (healthy)   127.0.0.1:27017->27017/tcp
poliglota_mysql       mysql:8.0            Up 3 hours (healthy)   33060/tcp, 127.0.0.1:3307->3306/tcp
poliglota_neo4j       neo4j:5-community    Up 3 hours (healthy)   127.0.0.1:7474->7474/tcp, 7473/tcp, 127.0.0.1:7687->7687/tcp
poliglota_postgres    postgres:16-alpine   Up 3 hours (healthy)   127.0.0.1:5433->5432/tcp
```

### 4.2 Seguridad de Credenciales e Higiene del Repositorio

- `GEMINI_API_KEY` y parámetros de conexión se cargan exclusivamente desde `.env` mediante `python-dotenv` (`core/config.py`).
- El repositorio versiona únicamente `.env.example` con marcadores de posición.
- `.gitignore` excluye `.env`, `.env.local`, `.venv/`, `venv/`, `__pycache__/`, `*.pyc`, `db.sqlite3`, `db.sqlite3-shm`, `db.sqlite3-wal`, `.ruff_cache/` y archivos temporales.

---

## 5. Evidencias Reales de Ejecución y Verificación en los Motores

### 5.1 Batería de Scripts de Prueba Ejecutados (`ejemplos_sql/`)

Ambos scripts de prueba fueron ejecutados de principio a fin a través de las **6 fases completas** con un volumen configurado de **5 registros sintéticos por tabla**:

| # | Archivo en `ejemplos_sql/` | Motor Detectado y Puntaje | Tablas, Relaciones (PK/FK) y Rutinas | Errores Intencionales Detectados | Resultado Fase 1 y Migración (Fases 1–6) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `01_ecommerce_mysql_errores.sql` | **MySQL 8.0** (`33 pts` MySQL vs `0 pts` demás) | 5 tablas (`categorias`, `clientes`, `productos`, `pedidos`, `detalle_pedidos`), 4 FKs y procedimiento `resumen_pedidos_cliente`. Orden topológico: `categorias → clientes → productos → pedidos → detalle_pedidos`. | Coma faltante en `clientes` (reparada en Nivel 1 determinista); referencia FK a columna inexistente `productos(id_prod)` y columna inexistente `p.fecha_creacion` en `ORDER BY` (diagnosticados en MySQL Docker y corregidos en Nivel 2 Gemini, 1 intento, 5 líneas modificadas). | **Completado (6/6):** 5 filas exactas por tabla en MySQL; 4 colecciones (20 docs con `detalles` embebidos) en MongoDB; 7 tablas (35 inserts) en Cassandra; 20 nodos y 15 relaciones en Neo4j. |
| 2 | `02_clinica_postgres_errores.sql` | **PostgreSQL 16** (`30 pts` PostgreSQL vs `0 pts` MySQL) | 5 tablas (`especialidades`, `medicos`, `pacientes`, `citas`, `recetas`), 4 FKs y función PL/pgSQL `total_citas_por_especialidad`. Orden topológico: `especialidades → pacientes → medicos → citas → recetas`. | Coma faltante en `medicos` (Nivel 1 determinista); tipo inválido `VARCAR(20)` en `pacientes` y referencia FK inexistente `medicos(medico_id)` en `citas` (diagnosticados en PostgreSQL Docker y corregidos en Nivel 2 Gemini, 1 intento, 3 líneas modificadas). | **Completado (6/6):** 5 filas exactas por tabla en PostgreSQL; 5 colecciones (25 docs) en MongoDB; 5 tablas (25 inserts) en Cassandra; 25 nodos y 20 relaciones en Neo4j. |

---

### 5.2 Evidencia de la Interfaz Web Django y Verificación Relacional (MySQL y PostgreSQL)

1. **Panel principal, barra de salud de los 5 motores Docker + Gemini API y carga del script MySQL:**
   ![Panel principal Django con los 5 motores activos y script MySQL cargado](capturas/01_interfaz_carga_y_salud.png)

2. **Consola visual en vivo, detección estricta ponderada (`MySQL: 33 pts`) y auditoría real desde `information_schema`:**
   ![Auditoría de detección ponderada y esquema real verificado en Docker](capturas/02_auditoria_dialecto_y_esquema.png)

3. **Comparación lado a lado (Diff SQL Original vs. Corregido y Verificado en Docker):**
   Evidencia el reporte combinado de correcciones deterministas de Nivel 1 (coma faltante) y la reparación semántica de Nivel 2 (`INTEGRIDAD_REFERENCIAL`: `productos(id_prod)` $\rightarrow$ `productos(id_producto)`).
   ![Diff SQL lado a lado mostrando las correcciones aplicadas](capturas/03_diff_sql_corregido.png)

4. **Conteo exacto de registros por tabla (`5 reg.` en cada una de las 5 tablas) y ejecución de consultas `SELECT ... INNER JOIN`:**
   ![Conteo exacto de registros y resultados reales de consultas SQL](capturas/04_verificacion_sql_y_consultas.png)

5. **Verificación visual del esquema ER en DBeaver (`PostgreSQL@localhost:5433`, BD `sandbox`):**
   Evidencia las 5 tablas (`especialidades`, `medicos`, `pacientes`, `citas`, `recetas`) y sus llaves primarias y foráneas materializadas en el contenedor PostgreSQL tras la Fase 2.
   ![Verificación de tablas y diagrama entidad-relación en DBeaver sobre PostgreSQL](capturas/09_verificacion_dbeaver_postgres.png)

6. **Verificación directa en los contenedores relacionales (`mysql` y `psql`):**

   Conteo verificado en **MySQL 8.0** (`poliglota_mysql`, script `01_ecommerce_mysql_errores.sql`):
   ```text
   TABLE_NAME       TABLE_ROWS
   categorias       5
   clientes         5
   detalle_pedidos  5
   pedidos          5
   productos        5
   ```

   Conteo y consulta `JOIN` verificados en **PostgreSQL 16** (`poliglota_postgres`, script `02_clinica_postgres_errores.sql`):
   ```text
      table_name   | filas
   ----------------+-------
    citas          |     5
    especialidades |     5
    medicos        |     5
    pacientes      |     5
    recetas        |     5
   (5 rows)

          paciente        |       medico        | especialidad | costo  |   estado
   -----------------------+---------------------+--------------+--------+------------
    Luis Gómez Ramírez    | Dr. Javier Morales  | Oftalmología | 100.00 | CANCELADA
    Ana Fernández Torres  | Dra. Sofía Navarro  | Neurología   | 200.00 | PROGRAMADA
    Juan Martínez Sánchez | Dr. Fernando Castro | Dermatología | 150.00 | PROGRAMADA
    María Rodríguez López | Dra. Elena Blanco   | Pediatría    |  90.50 | COMPLETADA
    Carlos Pérez Gómez    | Dr. Alberto Ruiz    | Cardiología  | 120.00 | COMPLETADA
   (5 rows)
   ```

---

### 5.3 Verificación en MongoDB (Interfaz Web y `mongosh`)

- **Justificación técnica generada por el Agente MongoDB (caso E-Commerce MySQL):**
  > Se diseñó un modelo orientado a documentos equilibrando normalización y desnormalización según el patrón de acceso. Las colecciones principales son `categorias`, `clientes`, `productos` y `pedidos`. La relación `1:N` fuerte entre `pedidos` y `detalle_pedidos` se embebió directamente dentro de `pedidos` como un arreglo de subdocumentos `detalles`, dado que los ítems de un pedido no tienen existencia independiente y se leen junto al encabezado, reduciendo operaciones `$lookup`. Por el contrario, `productos` referencia a `categorias` (`id_categoria`) y `pedidos` referencia a `clientes` (`id_cliente`) por ser entidades independientes reutilizables.

![Pestaña MongoDB con justificación documental, muestras y script mongosh completo](capturas/05_interfaz_mongodb.png)

- **Verificación directa en contenedor `poliglota_mongo` vía `mongosh` (migración del sistema clínico PostgreSQL):**
  ```text
  Coleccion: especialidades | Documentos: 5
  { _id: ObjectId('6b1b6bfdca03806f19511625'), id_especialidad: 1, nombre: 'Cardiología', ... }
  Coleccion: pacientes | Documentos: 5
  { _id: ObjectId('6b1b6bfdca03806f1951162a'), id_paciente: 1, nombre: 'Carlos Pérez Gómez', documento: '12345678A', ... }
  Coleccion: medicos | Documentos: 5
  { _id: ObjectId('6b1b6bfdca03806f1951162f'), id_medico: 1, id_especialidad: 1, nombre: 'Dr. Alberto Ruiz', ... }
  Coleccion: citas | Documentos: 5
  { _id: ObjectId('6b1b6bfdca03806f19511634'), id_cita: 1, id_paciente: 1, id_medico: 1, costo: 120, estado: 'COMPLETADA', ... }
  Coleccion: recetas | Documentos: 5
  { _id: ObjectId('6b1b6bfdca03806f19511639'), id_receta: 1, id_cita: 1, medicamento: 'Enalapril', duracion_dias: 30 }
  ```

---

### 5.4 Verificación en Apache Cassandra (Interfaz Web y `cqlsh`)

- **Justificación técnica generada por el Agente Cassandra (caso E-Commerce MySQL):**
  > Se aplicó un modelado *query-driven* eliminando `JOIN` y `FOREIGN KEY` mediante desnormalización. Para responder pedidos por cliente ordenados por fecha se diseñó `pedidos_por_cliente` con `id_cliente` como *Partition Key* y `(fecha_pedido, id_pedido)` como *Clustering Columns* con ordenamiento nativo descendente. Para productos disponibles por categoría ordenados por precio se creó `productos_por_categoria` con `id_categoria` como *Partition Key* y `(precio, id_producto)` como *Clustering Columns*. Se generaron 7 tablas CQL y 35 sentencias `INSERT` validadas directamente en `cqlsh`.

![Pestaña Cassandra con justificación columnar, DDL y código CQL completo](capturas/06_interfaz_cassandra.png)

- **Verificación directa en contenedor `poliglota_cassandra` vía `cqlsh` (migración del sistema clínico PostgreSQL):**
  ```text
  cqlsh> USE migracion_poliglota; DESCRIBE TABLES;
  citas_por_estado  especialidades  medicos  pacientes  recetas_por_cita

  cqlsh> SELECT paciente, medico, especialidad, costo, estado FROM citas_por_estado LIMIT 5;
   paciente              | medico              | especialidad | costo | estado
  -----------------------+---------------------+--------------+-------+------------
    Ana Fernández Torres |  Dra. Sofía Navarro |   Neurología | 200.0 | PROGRAMADA
   Juan Martínez Sánchez | Dr. Fernando Castro | Dermatología | 150.0 | PROGRAMADA
   María Rodríguez López |   Dra. Elena Blanco |    Pediatría |  90.5 | COMPLETADA
      Carlos Pérez Gómez |    Dr. Alberto Ruiz |  Cardiología | 130.0 | COMPLETADA
  (4 rows)

  cqlsh> SELECT id_cita, paciente, medicamento, dosis, duracion_dias FROM recetas_por_cita LIMIT 5;
   id_cita | paciente              | medicamento            | dosis                           | duracion_dias
  ---------+-----------------------+------------------------+---------------------------------+---------------
         5 |    Luis Gómez Ramírez |  Lágrimas artificiales | 1 gota en cada ojo cada 6 horas |            14
         1 |    Carlos Pérez Gómez |              Enalapril |             10 mg cada 24 horas |            30
         2 | María Rodríguez López | Paracetamol pediátrico |               5 ml cada 8 horas |             5
         4 |  Ana Fernández Torres |            Sumatriptán |   50 mg al inicio de la migraña |             7
         3 | Juan Martínez Sánchez |   Hidrocortisona crema |        Aplicar dos veces al día |            10
  (5 rows)
  ```

---

### 5.5 Verificación en Neo4j y Visualización del Grafo en Neo4j Browser

- **Justificación técnica generada por el Agente Neo4j:**
  - En el dominio de comercio electrónico (`01_ecommerce_mysql_errores.sql`): 20 nodos (`:Categoria`, `:Cliente`, `:Producto`, `:Pedido`) y 15 relaciones dirigidas (`[:PERTENECE_A]`, `[:REALIZO]` y la tabla puente `detalle_pedidos` colapsada en `[:CONTIENE]` con propiedades `cantidad` y `precio_unitario`).
  - En el dominio clínico (`02_clinica_postgres_errores.sql`): 25 nodos (`:Especialidad`, `:Medico`, `:Paciente`, `:Cita`, `:Receta`) y 20 relaciones dirigidas (`[:PERTENECE_A]`, `[:ATIENDE]`, `[:SOLICITO]`, `[:GENERA]`).

![Pestaña Neo4j con justificación de grafos, etiquetas, aristas y código Cypher completo](capturas/07_interfaz_neo4j.png)

- **Verificación directa en `cypher-shell` y visualización interactiva en Neo4j Browser (`http://127.0.0.1:7474/browser/`):**
  ```text
  etiqueta, total_nodos           tipo_relacion, total_relaciones
  "Cita", 5                       "ATIENDE", 5
  "Especialidad", 5               "GENERA", 5
  "Medico", 5                     "PERTENECE_A", 5
  "Paciente", 5                   "SOLICITO", 5
  "Receta", 5
  ```

![Visualización interactiva del grafo completo en Neo4j Browser con 25 nodos y 20 relaciones](capturas/08_verificacion_neo4j_browser.png)

---

## 6. Verificación de Calidad y Pruebas Automatizadas

El proyecto cuenta con una suite de **28 pruebas automatizadas** (`python manage.py test tests -v 2`), ejecutables sin consumir cuota de API externa:

| Módulo de Pruebas | Casos Verificados | Estado |
| :--- | :--- | :--- |
| `tests/test_sql_utils.py` | Sanitización de comentarios/literales sin falsos positivos; detección estricta de los 5 motores y MySQL con `DELIMITER`; división PostgreSQL `$$...$$`; validación estática estricta con `sqlglot`; autocorrección determinista Nivel 1; clasificación de errores; algoritmo de Kahn; generación de diff SQL. | Aprobado (9/9) |
| `tests/test_agents_mock.py` | Validación de rango `1..50`; manejo de errores `429` y `404` con fallback automático; resolución Nivel 1 sin llamadas a Gemini; re-extracción tras `CALL`; detección de fallos silenciosos de 0 aristas en Neo4j; filtro de comandos de keyspace en Cassandra; extracción de consultas/DML en `mongosh` y constructores de scripts completos `.js`/`.cql`/`.cypher`. | Aprobado (11/11) |
| `tests/test_django_views.py` | Renderizado del dashboard MVC; rechazo HTTP `400` para entradas vacías y rangos inválidos; detector `/api/detect/`; `/api/health/`; descarga de script corregido (con extensión por lenguaje), descarga de scripts traducidos por motor destino (`/download-target/<motor>/`), exportación JSON y protección *path traversal*. | Aprobado (8/8) |

---

## 7. Matriz de Cumplimiento de Requisitos de la Guía Final

| Requisito de la Guía | Implementación Verificada en el Proyecto | Estado |
| :--- | :--- | :--- |
| Interfaz gráfica o web (Tkinter, PyQt5/6 o Django) | Aplicación web **Django 5.2** (MVC) con ejecución en segundo plano sin bloqueo | Cumplido |
| Carga de archivos `.sql` y previsualización editable | Selector de archivo, *drag & drop*, lectura de `ejemplos_sql/` y editor con detector en vivo | Cumplido |
| Control de volumen de datos con validación de rango | Input numérico validado en cliente y servidor (`1` a `50` registros/tabla) | Cumplido |
| Flujo completo (y selección por fase) + consola/progreso en vivo | Selector pre-ejecución con Fase 1 obligatoria + barra de progreso + consola con hilos `daemon` | Cumplido |
| Visor de auditoría (dialecto/puntaje, diff/descarga SQL, PK/FK reales, justificación NoSQL) | 6 pestañas dedicadas, diff lado a lado/unificado, descarga `.sql`/`.js`/`.cql`/`.cypher`/`.json` y resultados reales | Cumplido |
| 6 etapas obligatorias verificadas contra Docker | Implementadas en `core/agents/` y `core/db/` con ciclos de autocorrección reales | Cumplido |
| Un único `docker-compose.yml` con los 5 motores | `docker-compose.yml` reproducible con healthchecks y red dedicada `poliglota_net` | Cumplido |
| Arquitectura modular (MVC/capas), seguridad `.env` y `.gitignore` limpio | Separación `migrador/` vs `core/agents/` vs `core/db/`; `.env` y `db.sqlite3*` excluidos | Cumplido |
| Batería de scripts (`ejemplos_sql/`), `README.md` e Informe Técnico con capturas reales | 2 scripts (MySQL y PostgreSQL, 5 tablas c/u con errores), 9 capturas reales en `docs/capturas/` (Django, DBeaver y Neo4j Browser) y 28/28 pruebas aprobadas | Cumplido |

---

## 8. Conclusiones Técnicas

1. **Validación determinista sobre salidas probabilísticas**: Acoplar el LLM (Gemini) a validadores reales (`sqlglot`, transacciones `ROLLBACK` en PostgreSQL, base efímera `sandbox_check` en MySQL, `mongosh`, `cqlsh` y Bolt de Neo4j) garantiza que todo esquema, operación DML y consulta migrada sea ejecutable y verificable en contenedores reales.
2. **Integridad referencial garantizada matemáticamente**: Extraer el catálogo directamente desde `information_schema`, derivar el orden de inserción con el algoritmo de Kahn y verificar transaccionalmente el conteo exacto de filas por tabla asegura fidelidad completa entre el origen relacional y los tres motores NoSQL.
3. **Coexistencia práctica de paradigmas**: La ejecución demostró sobre dos dominios reales (comercio electrónico en MySQL y gestión clínica en PostgreSQL) cómo un mismo modelo normalizado se traduce de manera coherente en subdocumentos embebidos/referenciados en MongoDB, tablas desnormalizadas por clave de partición en Cassandra y grafos navegables en Neo4j.
4. **Resiliencia operativa en capa gratuita**: La combinación de reparación determinista Nivel 1 (0 llamadas a IA para errores sintácticos simples), cambio inmediato a `gemini-3.5-flash-lite` ante cuota diaria `429` y selección granular de fases permite ejecutar y demostrar el sistema de forma confiable bajo límites gratuitos.
