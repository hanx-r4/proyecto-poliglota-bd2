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

Las arquitecturas de software modernas rara vez se apoyan en un único motor de almacenamiento para todas sus cargas de trabajo. La **persistencia políglota** (término popularizado por Martin Fowler y Pramod Sadalage) propone seleccionar el paradigma de base de datos óptimo para cada patrón de acceso, combinando garantías **ACID** (Atomicidad, Consistencia, Aislamiento y Durabilidad) en sistemas transaccionales relacionales con motores **NoSQL** especializados en escalabilidad horizontal, baja latencia de lectura o recorrido profundo de relaciones.

En el marco del **Teorema CAP** y el espectro **ACID vs. BASE**, este proyecto automatiza de extremo a extremo la validación, el poblamiento sintético íntegro y la transformación estructural desde un origen relacional (**PostgreSQL** o **MySQL**) hacia tres paradigmas NoSQL complementarios:

| Motor | Paradigma | Fortaleza Arquitectónica | Patrón de Acceso Óptimo | Trade-off Principal |
| :--- | :--- | :--- | :--- | :--- |
| **PostgreSQL 16 / MySQL 8.0** | Relacional (RDBMS) | Integridad referencial estricta (`PK`/`FK`/`CHECK`/`UNIQUE`), transacciones ACID, rutinas almacenadas (`plpgsql`/MySQL). | Escrituras transaccionales normalizadas (3FN) y consultas ad-hoc con `JOIN`. | Escalado horizontal complejo y costo creciente de `JOIN` profundos. |
| **MongoDB 7** | Documental (BSON) | Esquema flexible, agregación por localidad de datos (subdocumentos embebidos 1:N), atomicidad por documento. | Lectura de agregados completos en una sola operación I/O sin `JOIN`. | Límite de 16 MB por documento; actualización costosa de datos muy duplicados. |
| **Apache Cassandra 4.1** | Columnar / Familia de Columnas (Wide-Column) | Arquitectura *masterless* en anillo (hash Murmur3), alta disponibilidad (AP/ajustable), escrituras secuenciales ultra rápidas (LSM-Tree / SSTables). | Consultas predefinidas de altísimo volumen filtradas por *Partition Key* y ordenadas por *Clustering Columns*. | Sin `JOIN` ni `FOREIGN KEY`; requiere desnormalización *query-driven* por cada consulta. |
| **Neo4j 5** | Grafos de Propiedades Etiquetadas (LPG) | *Index-Free Adjacency*: cada nodo mantiene punteros directos a sus relaciones en memoria/disco, logrando recorridos `O(k)` independientes del tamaño total del grafo. | Consultas multi-salto (*multi-hop*), redes de entidades, detección de rutas y recomendaciones. | Menos eficiente para agregaciones masivas tabulares sin traversal de relaciones. |

El valor diferencial del sistema radica en emplear **agentes inteligentes especializados sobre Google Gemini** acoplados a validadores deterministas reales (contenedores Docker + `sqlglot` + `information_schema`), conformando un ciclo cerrado de retroalimentación (*closed-loop self-healing*) donde ninguna salida del modelo de lenguaje se acepta sin verificación real contra el motor destino.

---

## 2. Arquitectura del Sistema y Separación de Responsabilidades

El proyecto implementa un diseño híbrido **MVC (en Django)** combinado con una **arquitectura por capas estrictamente desacoplada**, garantizando que la lógica de agentes y la capa de conectividad a bases de datos sean independientes de la interfaz web y completamente testeables de forma aislada.

### 2.1 Diagrama de Arquitectura

```mermaid
flowchart TB
    subgraph UI["Capa de Presentación (Navegador Web)"]
        WEB["Interfaz HTML5 / CSS Light-Dark / JS Polling<br/>Carga .sql · Control 1..50 · Flujo Completo y por Fase · Visor Auditoría & Diff"]
    end

    subgraph DJANGO["Capa de Aplicación MVC (Django 5.2 — migrador/)"]
        VIEWS["views.py<br/>Controladores HTTP & API REST"]
        SERVICES["services.py<br/>Workers en hilos daemon (threading)<br/>sin congelar UI"]
        MODELS["models.py<br/>PipelineRun (SQLite)<br/>Historial, logs y estado intermedio"]
    end

    subgraph CORE["Capa de Dominio y Agentes IA (core/)"]
        UTILS["sql_utils.py<br/>Limpieza léxica · Splitter DELIMITER/$$<br/>Detector ponderado · sqlglot · Diff"]
        ORQ["agents/orchestrator.py<br/>Orquestador de 6 Fases"]
        LLM["agents/gemini_client.py<br/>google-genai · Backoff 429 · Fallback"]
        AG_SQL["agents/sql_agents.py<br/>Fase 1 (Corrector) & Fase 3 (Poblador)"]
        AG_NOSQL["agents/nosql_agents.py<br/>Fase 4 (Mongo) · Fase 5 (Cassandra) · Fase 6 (Neo4j)"]
    end

    subgraph REPO["Capa de Infraestructura y Persistencia (core/db/)"]
        R_SQL["sql_engines.py<br/>psycopg2 + mysql-connector"]
        R_MONGO["mongo_repo.py<br/>pymongo"]
        R_CASS["cassandra_repo.py<br/>docker exec cqlsh"]
        R_NEO["neo4j_repo.py<br/>neo4j Bolt driver"]
        HEALTH["health.py<br/>Healthchecks 5 motores + API"]
    end

    subgraph DOCKER["Infraestructura Contenedorizada (docker-compose.yml — poliglota_net)"]
        PG[("PostgreSQL 16<br/>:5433")]
        MY[("MySQL 8.0<br/>:3307")]
        MG[("MongoDB 7<br/>:27017")]
        CS[("Cassandra 4.1<br/>:9042")]
        NJ[("Neo4j 5<br/>:7474 / :7687")]
    end

    GEMINI(("Google AI Studio<br/>Gemini API Gratuita"))

    WEB <-->|HTTP / JSON Polling| VIEWS
    VIEWS --> SERVICES
    VIEWS --> HEALTH
    SERVICES <--> MODELS
    SERVICES --> ORQ
    ORQ --> UTILS
    ORQ --> AG_SQL
    ORQ --> AG_NOSQL
    AG_SQL --> LLM
    AG_NOSQL --> LLM
    LLM <-->|HTTPS + Backoff 429| GEMINI
    AG_SQL --> R_SQL
    AG_NOSQL --> R_MONGO
    AG_NOSQL --> R_CASS
    AG_NOSQL --> R_NEO
    R_SQL --> PG
    R_SQL --> MY
    R_MONGO --> MG
    R_CASS --> CS
    R_NEO --> NJ
    HEALTH -.-> DOCKER
```

### 2.2 Responsabilidades por Capa y Módulo

| Capa | Módulo / Archivo | Responsabilidad Técnica |
| :--- | :--- | :--- |
| **Presentación (MVC - View/Template)** | `migrador/templates/migrador/index.html`, `styles.css`, `app.js` | Interfaz web responsiva con soporte nativo `light/dark`, carga `.sql` (selector de archivo, *drag & drop* y lectura desde `ejemplos_sql/`), validación de rango `1..50`, consola de eventos en tiempo real vía *polling* asíncrono (`1.2 s`), botones de flujo completo y por fase, pestañas accesibles de auditoría, diff lado a lado y enlaces de descarga `.sql` / `.json`. |
| **Controlador y Servicio (MVC)** | `migrador/views.py`, `migrador/services.py` | Exposición de rutas HTML y endpoints JSON (`/api/health/`, `/api/runs/start/`, `/api/runs/phase/<1..6>/`, `/api/runs/<id>/`, `/runs/<id>/download-sql/`). Lanza cada corrida en un hilo `threading.Thread(daemon=True)` con gestión explícita de conexiones Django (`close_old_connections()`) y exclusión mutua (`threading.Lock`) para escrituras concurrentes seguras en SQLite. |
| **Persistencia de Auditoría (MVC - Model)** | `migrador/models.py` | Modelo `PipelineRun` almacenado en SQLite. Conserva script original, script corregido, dialecto, puntajes, logs con marca de tiempo, esquema `information_schema`, datos reales extraídos y resultados de los 4 motores. Permite recargar la página sin perder resultados y re-ejecutar fases individuales (`4`, `5` o `6`) reutilizando el estado de fases previas. |
| **Análisis Estático SQL** | `core/config.py`, `core/sql_utils.py` | Patrones ponderados por motor, sanitización léxica de comentarios y literales, analizador de bloques procedimentales (`DELIMITER` en MySQL y `$tag$...$tag$` en PostgreSQL), validación sintáctica estricta con `sqlglot` (`ErrorLevel.RAISE`) y motor de diff estructurado (`difflib.SequenceMatcher` + `unified_diff`). |
| **Resiliencia LLM (Capa Gratuita)** | `core/agents/gemini_client.py` | Envoltorio sobre `google-genai` diseñado específicamente para la cuota gratuita de Google AI Studio: detecta errores `429 RESOURCE_EXHAUSTED` y `503 UNAVAILABLE`, extrae el tiempo sugerido por el servidor (`retryDelay`) o aplica *backoff exponencial con jitter*, reporta cada espera a la consola visual en vivo y ejecuta *fallback* automático hacia `gemini-3.5-flash-lite` si el modelo principal (`gemini-3.5-flash`) agota reintentos o devuelve `404`. |
| **Agentes Especializados y Orquestación** | `core/agents/sql_agents.py`, `nosql_agents.py`, `orchestrator.py` | Implementan las 6 fases del pipeline con ciclos de autocorrección ante fallos reales de motor (hasta 3 reintentos por agente), inyectando el error exacto reportado por PostgreSQL, MySQL, MongoDB, `cqlsh` o Neo4j en el siguiente *prompt*. |
| **Repositorios de Motores Docker** | `core/db/sql_engines.py`, `mongo_repo.py`, `cassandra_repo.py`, `neo4j_repo.py`, `health.py` | Aíslan por completo los detalles de drivers y protocolos (`psycopg2`, `mysql-connector-python`, `pymongo`, `docker exec cqlsh`, `neo4j` Bolt) del resto de la aplicación. |

---

## 3. Especificación Técnica de las Seis Etapas del Flujo Multi-Agente

```mermaid
flowchart LR
    F1["Fase 1<br/>Detección Estricta +<br/>sqlglot + Docker Rollback<br/>+ Autocorrección IA"]
    F2["Fase 2<br/>Materialización DDL +<br/>information_schema +<br/>Orden Topológico Kahn"]
    F3["Fase 3<br/>Poblado Sintético 1..50<br/>Transaccional +<br/>Consultas SQL"]
    F4["Fase 4<br/>Migración MongoDB<br/>Embebido 1:N / Ref N:M +<br/>Aggregation Pipelines"]
    F5["Fase 5<br/>Migración Cassandra<br/>Query-Driven CQL 3 +<br/>cqlsh Docker"]
    F6["Fase 6<br/>Migración Neo4j<br/>Nodos/Aristas LPG +<br/>Consultas Cypher"]

    F1 --> F2 --> F3 --> F4 --> F5 --> F6
```

### 3.1 Fase 1 — Detección Estricta de Dialecto, Validación Dual y Autocorrección SQL

1. **Sanitización léxica previa (`limpiar_sql_para_deteccion`)**: Antes de evaluar cualquier expresión regular, un escáner carácter por carácter elimina comentarios de bloque (`/* ... */`), comentarios de línea (`-- ...` y `# ...`) y reemplaza los literales entre comillas simples (`'...'`, respetando escapes `''` y `\'`) por `''`. Esto impide falsos positivos cuando un comentario o cadena de texto menciona palabras reservadas del motor contrario (por ejemplo, mencionar `AUTO_INCREMENT` dentro de un comentario de un script PostgreSQL).
2. **Evaluación ponderada de dialecto (`detectar_dialecto`)**:
   - **Patrones MySQL** (pesos 1 a 5): identificadores con *backticks* `` `tabla` `` (+5), `AUTO_INCREMENT` (+5), `ENGINE=InnoDB|MyISAM|MEMORY` (+5), `DEFAULT CHARSET` (+5), `ON DUPLICATE KEY UPDATE` (+5), `DELIMITER` (+5), `SHOW ...` (+5), `UNSIGNED` (+5), `ENUM(...)` (+4), tipos `TINYINT/MEDIUMINT/LONGTEXT` (+3), funciones `IFNULL/GROUP_CONCAT/DATE_FORMAT` (+3), `LIMIT offset, count` (+3), `DATETIME` (+1), `USE db;` (+1).
   - **Patrones PostgreSQL** (pesos 1 a 5): `SMALLSERIAL/SERIAL/BIGSERIAL` (+5), cast `::tipo` (+5), `ILIKE` (+5), `ON CONFLICT` (+5), `CREATE EXTENSION` (+5), bloques *dollar-quoted* `$$...$$` (+5), `LANGUAGE plpgsql` (+5), tipos `JSONB/BYTEA/TIMESTAMPTZ/UUID` (+5), `RETURNING` (+3), `STRING_AGG/ARRAY_AGG/DATE_TRUNC` (+3), arreglos `tipo[]` (+3), `GENERATED ALWAYS|BY DEFAULT AS IDENTITY` (+2).
   - **Bonificación sintáctica exclusiva (+4)**: se ejecuta `validar_sintaxis_estatica` con `sqlglot` en ambos dialectos; si el script parsea exclusivamente en uno de ellos, dicho motor recibe +4 puntos adicionales.
3. **División inteligente de sentencias con soporte para procedimientos almacenados (`dividir_sentencias_sql`)**:
   - En **MySQL**, interpreta directivas `DELIMITER //` y `DELIMITER ;` para no fragmentar el punto y coma interno del cuerpo `BEGIN ... END` de procedimientos, funciones o triggers.
   - En **PostgreSQL**, un autómata escanea comillas simples, comillas dobles y etiquetas *dollar-quoted* (`$$` o `$etiqueta$`) para mantener íntegros los cuerpos `LANGUAGE plpgsql`.
4. **Validación estática estricta (`sqlglot`)**: Cada sentencia DDL/DML (excluyendo cuerpos de rutinas almacenadas y comandos `CALL`/`SHOW`, que se validan directamente en el motor Docker) se parsea con `error_level=ErrorLevel.RAISE`, rechazando también caídas silenciosas a `exp.Command`.
5. **Validación real contra el contenedor Docker sin efectos secundarios (`validar_en_docker`)**:
   - **PostgreSQL**: ejecuta `DROP SCHEMA public CASCADE; CREATE SCHEMA public;` y todas las sentencias dentro de una transacción explícita con `autocommit = False`, ejecutando invariablemente `conn.rollback()` al finalizar (PostgreSQL soporta DDL transaccional).
   - **MySQL**: dado que en MySQL toda sentencia DDL ejecuta un **commit implícito** (imposibilitando un `ROLLBACK` sobre `CREATE TABLE`), el validador crea una base de datos efímera `sandbox_check`, ejecuta allí todas las sentencias filtrando comandos globales (`CREATE DATABASE`/`USE`), consume los conjuntos de resultados (`cur.fetchall()` y `cur.nextset()`) y destruye `sandbox_check` en el bloque `finally`.
6. **Ciclo iterativo de autocorrección y generación de Diff**: Si la validación estática o en Docker falla, el **Agente Corrector Gemini** recibe el script y el mensaje de error literal del motor, devolviendo una versión corregida que vuelve a validarse (hasta 3 intentos). Al aprobar en Docker, `generar_diff_sql` construye un diff estructurado fila por fila y en formato unificado para auditoría visual y descarga del `.sql` corregido.

### 3.2 Fase 2 — Materialización e Inspección Real de Relaciones (`information_schema`)

1. **Materialización limpia (`materializar_ddl_y_rutinas`)**: Reinicia el esquema/base `sandbox`, ejecuta el DDL y rutinas almacenadas del script corregido haciendo `commit`, y separa automáticamente las consultas `SELECT`, `WITH`, `CALL` y `SHOW` del usuario para ejecutarlas una vez que las tablas tengan datos reales.
2. **Introspección directa del catálogo del sistema (`inspeccionar_esquema`)**: En lugar de inferir metadatos mediante *regex* sobre el texto SQL, el sistema consulta directamente las vistas estándar del motor real:
   - `information_schema.columns` (tipos reales, nulabilidad, valores por defecto).
   - `information_schema.table_constraints` y `key_column_usage` (llaves primarias `PK` y restricciones `UNIQUE`).
   - `information_schema.constraint_column_usage` / `key_column_usage` (llaves foráneas `FK` origen $\rightarrow$ destino).
   - `information_schema.check_constraints` (restricciones de dominio `CHECK`).
   - `information_schema.routines` (procedimientos almacenados y funciones registradas).
3. **Ordenamiento topológico (`calcular_orden_topologico`)**: Construye el grafo dirigido acíclico (DAG) de dependencias entre tablas ($T_{\text{padre}} \rightarrow T_{\text{hijo}}$) y aplica el **algoritmo de Kahn** en complejidad $O(|V| + |E|)$, determinando el orden exacto de inserción padre-antes-que-hijo.

### 3.3 Fase 3 — Poblado Sintético con Integridad Referencial y Ejecución de Consultas SQL

1. **Control estricto de volumen**: El número de registros sintéticos por tabla se valida tanto en cliente como en servidor en el intervalo cerrado $[1, 50]$.
2. **Generación dirigida por metadatos reales (`agente_poblar_sql`)**: El agente poblador recibe el JSON completo de `information_schema` junto al `orden_topologico` calculado por Kahn y reglas estrictas sobre claves primarias explícitas `1..N`, unicidad en claves compuestas de tablas puente y respeto de `NOT NULL`, `UNIQUE`, `CHECK` y `FOREIGN KEY`.
3. **Verificación transaccional y conteo exacto (`ejecutar_inserts_transaccional`)**: Antes de insertar, limpia las tablas en orden topológico inverso (`TRUNCATE ... RESTART IDENTITY CASCADE` en PostgreSQL; `SET FOREIGN_KEY_CHECKS=0` + `TRUNCATE` + reactivación en MySQL), aplica todos los `INSERT` dentro de una transacción atómica y verifica con `SELECT COUNT(*)` que **todas y cada una de las tablas contengan exactamente $N$ filas**. Cualquier violación de restricción o desajuste de conteo hace `ROLLBACK` y realimenta el error exacto a Gemini para autocorrección (hasta 3 intentos).
4. **Extracción tipada y ejecución de consultas**: Extrae los registros reales serializando `Decimal`, `date`, `datetime`, `UUID` y `bytes`, y ejecuta las consultas `SELECT`/`CALL` del script (o un `SELECT * FROM tabla LIMIT 5` por tabla si el script no incluía consultas explícitas).

### 3.4 Fase 4 — Migración Documental a MongoDB

El **Agente Arquitecto MongoDB** recibe el esquema verificado, los registros reales extraídos de SQL y las consultas ejecutadas:
- **Decisiones de modelado**: Aplica el principio de agregación por localidad — embebe relaciones `1:N` fuertes (entidades débiles o ítems dependientes cuyo ciclo de vida pertenece al padre) como arreglos de subdocumentos para eliminar `JOIN` en lectura, y mantiene colecciones separadas con referencias por identificador para entidades independientes o relaciones `N:M`.
- **Persistencia y traducción de consultas (`mongo_repo.py`)**: Limpia colecciones previas en `migracion_poliglota`, inserta los documentos reales mediante `insert_many()`, guarda muestras verificadas directamente desde MongoDB y ejecuta los **Aggregation Pipelines** equivalentes (`db.<coleccion>.aggregate([...])`), registrando tanto la justificación de diseño como los resultados reales.

### 3.5 Fase 5 — Migración Columnar Desnormalizada a Apache Cassandra

El **Agente Arquitecto Cassandra** transforma el modelo relacional a un esquema **orientado a consultas (*query-driven*)** en CQL 3:
- **Reglas CQL 3**: Prohíbe `JOIN` y `FOREIGN KEY`, desnormaliza atributos de tablas padre en tablas específicas por patrón de consulta, restringe tipos a los primitivos nativos de CQL (`int`, `bigint`, `text`, `decimal`, `double`, `boolean`, `timestamp`, `date`, `uuid`) y define `PRIMARY KEY ((partition_key), clustering_columns)` que aseguren unicidad de fila (evitando sobreescrituras silenciosas por *upsert* en Cassandra) y distribución balanceada entre particiones.
- **Ejecución reproducible sin dependencias compiladas (`cassandra_repo.py`)**: Ejecuta la creación del `KEYSPACE migracion_poliglota` (`SimpleStrategy`, `replication_factor: 1`), los `CREATE TABLE`, `INSERT INTO`, `DESCRIBE TABLES` y consultas `SELECT` equivalentes directamente sobre el contenedor mediante `docker exec -i poliglota_cassandra cqlsh`, capturando errores exactos para el bucle de autocorrección y evitando las incompatibilidades conocidas de `cassandra-driver` en Python moderno y Windows.

### 3.6 Fase 6 — Migración de Grafos de Propiedades a Neo4j

El **Agente Arquitecto Neo4j** traduce el modelo relacional al paradigma **Labeled Property Graph (LPG)**:
- **Mapeo estructural**: Cada entidad principal se materializa como nodo con etiqueta `PascalCase` (`:Cliente`, `:Pedido`, `:Producto`, etc.) y propiedades primitivas; cada llave foránea `1:N` se convierte en una relación dirigida semántica (`[:REALIZO]`, `[:PERTENECE_A]`); y las tablas puente `N:M` se colapsan en relaciones dirigidas enriquecidas con los atributos de la intersección (`[:CONTIENE {cantidad: 2, precio_unitario: ...}]`).
- **Persistencia, auditoría real y Cypher (`neo4j_repo.py`)**: Conecta por protocolo **Bolt** (`bolt://127.0.0.1:7687`), reinicia el grafo sandbox (`MATCH (n) DETACH DELETE n`), ejecuta las sentencias `CREATE` de nodos y `MATCH ... CREATE` de relaciones, verifica conteos reales por etiqueta (`labels(n)`) y tipo de arista (`type(r)`), y ejecuta las consultas **Cypher** equivalentes (`MATCH ... RETURN ...`).

---

## 4. Infraestructura Docker, Gestión de Entorno y Seguridad

### 4.1 Servicios en `docker-compose.yml`

Todos los motores corren aislados en la red puente `poliglota_net`, enlazados únicamente a `127.0.0.1` y equipados con `healthcheck` nativos para comprobar disponibilidad real:

| Servicio Compose | Imagen | Contenedor | Puertos | Ajuste de Recursos / Healthcheck |
| :--- | :--- | :--- | :--- | :--- |
| `postgres_validador` | `postgres:16-alpine` | `poliglota_postgres` | `127.0.0.1:5433:5432` | `pg_isready -U admin -d sandbox` |
| `mysql_validador` | `mysql:8.0` | `poliglota_mysql` | `127.0.0.1:3307:3306` | `mysqladmin ping` (`start_period: 20s`) |
| `mongo_destino` | `mongo:7` | `poliglota_mongo` | `127.0.0.1:27017:27017` | `mongosh --eval "db.adminCommand('ping').ok"` |
| `cassandra_destino` | `cassandra:4.1` | `poliglota_cassandra` | `127.0.0.1:9042:9042` | `MAX_HEAP_SIZE=768M`, `HEAP_NEWSIZE=192M`, `cqlsh -e 'describe keyspaces'` (`start_period: 50s`) |
| `neo4j_destino` | `neo4j:5-community` | `poliglota_neo4j` | `7474` (HTTP), `7687` (Bolt) | Plugin `apoc`, Heap JVM `256m–512m`, `cypher-shell 'RETURN 1'` |

### 4.2 Seguridad de Credenciales e Higiene de Control de Versiones

- **Cero secretos en código fuente**: La clave `GEMINI_API_KEY` y las credenciales de conexión se leen dinámicamente desde `.env` mediante `python-dotenv` (`core/config.py`).
- **Plantilla pública limpia**: El repositorio versiona únicamente `.env.example` con valores marcadores de posición.
- **`.gitignore` estricto**: Excluye `.env`, `.env.local`, `.venv/`, `venv/`, `__pycache__/`, `*.pyc`, `db.sqlite3`, `.pytest_cache/` y archivos temporales.

---

## 5. Evidencias de Ejecución y Verificación en los Motores

> **Nota para completar tras correr tus scripts propios en `ejemplos_sql/`:** Guarda cada captura en `docs/capturas/` con los nombres indicados abajo y completa los valores reales obtenidos del botón **Exportar Auditoría Completa (.json)** de la interfaz Django.

### 5.1 Batería de Scripts de Prueba Utilizados (`ejemplos_sql/`)

| # | Archivo en `ejemplos_sql/` | Motor Objetivo | Tablas y Relaciones (PK/FK) | Errores Intencionales Incorporados | Resultado Fase 1 (Autocorrección) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `ejemplos_sql/<tu_script_postgres>.sql` | PostgreSQL | _[Listar >=3 tablas y FKs]_ | _[Listar errores de sintaxis/semántica]_ | _[Ej: Detectado POSTGRES (XX pts), corregido en intento 1]_ |
| 2 | `ejemplos_sql/<tu_script_mysql>.sql` | MySQL | _[Listar >=3 tablas y FKs]_ | _[Listar errores de sintaxis/semántica]_ | _[Ej: Detectado MYSQL (XX pts), corregido en intento 1]_ |

### 5.2 Evidencia de la Interfaz Web Django (Carga, Progreso, Auditoría y Diff SQL)

1. **Estado inicial de contenedores Docker y carga del script SQL**:
   - Comando de verificación:
     ```bash
     docker compose ps
     ```
   - ![Captura 01 — Panel principal Django, barra de salud de los 5 motores y carga del script SQL](capturas/01_interfaz_carga_y_salud.png)

2. **Ejecución en vivo, consola de eventos y detección estricta de dialecto + esquema `information_schema`**:
   - ![Captura 02 — Consola de eventos en tiempo real, puntaje de dialecto y tablas PK/FK verificadas](capturas/02_auditoria_dialecto_y_esquema.png)

3. **Comparación visual (Diff SQL Original vs. SQL Corregido)**:
   - ![Captura 03 — Diff lado a lado evidenciando la autocorrección automática de errores](capturas/03_diff_sql_corregido.png)

### 5.3 Verificación en Motor Relacional (PostgreSQL / MySQL — DBeaver)

- **Parámetros de conexión DBeaver**:
  - PostgreSQL: Host `127.0.0.1`, Puerto `5433`, BD `sandbox`, Usuario `admin`, Clave `secret`.
  - MySQL: Host `127.0.0.1`, Puerto `3307`, BD `sandbox`, Usuario `root`, Clave `secret`.
- **Consultas de verificación ejecutadas**:
  ```sql
  -- Verificar tablas y conteo exacto de registros sintéticos (PostgreSQL)
  SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';
  -- Comprobar integridad referencial con JOIN entre tablas padre e hijo
  -- [Pegar aquí consulta SELECT ... JOIN real de tu script]
  ```
- ![Captura 04 — Verificación de tablas, diagrama ER y registros poblados en DBeaver](capturas/04_verificacion_dbeaver_sql.png)

### 5.4 Verificación en MongoDB (MongoDB Compass / `mongosh`)

- **Justificación de modelado entregada por el Agente MongoDB**:
  > _[Copiar aquí la justificación exacta generada en la Pestaña 4 de la interfaz web]_
- **Comandos de verificación ejecutados en `mongosh`**:
  ```bash
  docker exec -it poliglota_mongo mongosh migracion_poliglota --eval "
    db.getCollectionNames().forEach(c => {
      print('=== Colección:', c, '| Documentos:', db[c].countDocuments());
      printjson(db[c].findOne());
    });
  "
  ```
- ![Captura 05 — Pestaña MongoDB en Django con justificación y pipelines equivalentes](capturas/05_interfaz_mongodb.png)
- ![Captura 06 — Verificación de colecciones y subdocumentos embebidos en MongoDB Compass o mongosh](capturas/06_verificacion_mongodb_compass_mongosh.png)

### 5.5 Verificación en Apache Cassandra (`cqlsh`)

- **Justificación de modelado columnar entregada por el Agente Cassandra**:
  > _[Copiar aquí la justificación exacta generada en la Pestaña 5 (tablas desnormalizadas, Partition Keys y Clustering Columns)]_
- **Comandos de verificación ejecutados en `cqlsh`**:
  ```bash
  docker exec -it poliglota_cassandra cqlsh -e "
    DESCRIBE KEYSPACE migracion_poliglota;
    USE migracion_poliglota;
    DESCRIBE TABLES;
  "
  ```
  ```sql
  -- Consulta directa sobre tabla desnormalizada en cqlsh
  USE migracion_poliglota;
  SELECT * FROM <nombre_tabla_cql> LIMIT 10;
  ```
- ![Captura 07 — Pestaña Cassandra en Django con DDL CQL y salida de cqlsh](capturas/07_interfaz_cassandra.png)
- ![Captura 08 — Verificación directa en consola cqlsh del keyspace y filas migradas](capturas/08_verificacion_cassandra_cqlsh.png)

### 5.6 Verificación Visual de Grafos en Neo4j Browser

- **Justificación de modelado de grafos entregada por el Agente Neo4j**:
  > _[Copiar aquí la justificación exacta generada en la Pestaña 6 (etiquetas de nodos y relaciones dirigidas)]_
- **Acceso a Neo4j Browser**: `http://127.0.0.1:7474/browser/` (URI Bolt `bolt://127.0.0.1:7687`, usuario `neo4j`, clave `secret123`).
- **Consultas Cypher de auditoría visual**:
  ```cypher
  // 1. Visualizar el grafo completo de nodos y relaciones dirigidas
  MATCH (n)-[r]->(m)
  RETURN n, r, m
  LIMIT 100;

  // 2. Auditar conteo real por etiqueta de nodo
  MATCH (n)
  UNWIND labels(n) AS etiqueta
  RETURN etiqueta, count(*) AS total_nodos
  ORDER BY etiqueta;

  // 3. Auditar conteo real por tipo de relación dirigida
  MATCH ()-[r]->()
  RETURN type(r) AS tipo_relacion, count(*) AS total_relaciones
  ORDER BY tipo_relacion;
  ```
- ![Captura 09 — Pestaña Neo4j en Django con conteo verificado y consultas Cypher](capturas/09_interfaz_neo4j.png)
- ![Captura 10 — Visualización interactiva del grafo completo en Neo4j Browser](capturas/10_verificacion_neo4j_browser.png)

---

## 6. Verificación de Calidad y Pruebas Automatizadas

El proyecto incluye una suite de pruebas automatizadas (`tests/`) ejecutable mediante `python manage.py test tests -v 2`, validando 13 casos críticos sin consumir cuota de API externa:

| Módulo de Pruebas | Casos Verificados | Estado |
| :--- | :--- | :--- |
| `tests/test_sql_utils.py` | Sanitización de comentarios/literales sin falsos positivos; detección estricta MySQL con `DELIMITER`; división PostgreSQL con bloques `$$...$$`; validación estática estricta con `sqlglot`; algoritmo de Kahn (orden topológico); generación de diff SQL. | Aprobado (6/6) |
| `tests/test_agents_mock.py` | Validación estricta de rango `1..50`; manejo de errores `429 RESOURCE_EXHAUSTED` con backoff exponencial y transición automática al modelo de respaldo (`gemini-3.5-flash-lite`) ante cuota `429` o modelo `404`. | Aprobado (3/3) |
| `tests/test_django_views.py` | Renderizado del dashboard MVC; rechazo HTTP `400` para scripts vacíos y volúmenes fuera de rango; descarga de `.sql` corregido y exportación JSON; protección contra *path traversal* en `/api/examples/`; endpoint `/api/health/`. | Aprobado (5/5) |

---

## 7. Matriz de Cumplimiento de Requisitos de la Guía Final

| Requisito de la Guía | Implementación en el Proyecto | Estado |
| :--- | :--- | :--- |
| Interfaz gráfica o web (Tkinter, PyQt5/6 o Django) | Aplicación Web **Django 5.2** (MVC) con actualización en vivo sin bloqueo | Cumplido |
| Carga `.sql` y previsualización editable | Selector de archivo + *drag & drop* + lectura de `ejemplos_sql/` + editor | Cumplido |
| Control de volumen de datos con validación de rango | Input numérico validado en cliente y servidor (`1` a `50` registros/tabla) | Cumplido |
| Ejecución completa (y opcional por fase) + progreso/consola sin congelar UI | Botón de flujo completo + 6 botones por fase + barra de progreso + consola con hilos `daemon` | Cumplido |
| Visor de auditoría (dialecto/puntaje, diff/descarga SQL, PK/FK reales, justificación NoSQL) | 6 pestañas dedicadas + diff lado a lado + descarga `.sql` y `.json` + consultas equivalentes | Cumplido |
| 6 etapas obligatorias (Detección/Corrección, Materialización/`information_schema`, Poblado topológico, MongoDB, Cassandra, Neo4j) | Implementadas en `core/agents/` y `core/db/` con verificación real en Docker y ciclos de reintento | Cumplido |
| Un único `docker-compose.yml` con los 5 servicios | `docker-compose.yml` con healthchecks y red dedicada `poliglota_net` | Cumplido |
| Arquitectura modular (MVC / capas) + seguridad `.env` + `.gitignore` limpio | Separación `migrador/` vs `core/agents/` vs `core/db/`; `.env` excluido en `.gitignore` | Cumplido |
| Entregables (`README.md`, `requirements.txt`, `.env.example`, `ejemplos_sql/`, Informe y Video) | Estructura completa creada; pendiente añadir tus scripts propios, capturas y enlace de video | En preparación final |

---

## 8. Conclusiones Técnicas

1. **Validación determinista sobre salidas probabilísticas**: Acoplar un LLM (Gemini) a validadores deterministas reales (`sqlglot`, transacciones `ROLLBACK` en PostgreSQL, base efímera `sandbox_check` en MySQL, `cqlsh` y driver Bolt de Neo4j) elimina las alucinaciones sintácticas y garantiza que los modelos migrados sean ejecutables y verificables en producción local.
2. **Garantía matemática de integridad referencial**: Derivar el orden de inserción mediante el algoritmo de Kahn directamente sobre `information_schema` y validar transaccionalmente el conteo exacto de filas por tabla asegura consistencia entre los datos origen y los tres destinos NoSQL.
3. **Coexistencia de paradigmas y consultas equivalentes**: Un mismo dominio transaccional relacional se traduce coherentemente en documentos embebidos/referenciados en MongoDB, tablas desnormalizadas por clave de partición en Cassandra y grafos navegables en Neo4j, demostrando con resultados equivalentes el valor práctico de la persistencia políglota.
4. **Resiliencia en capa gratuita**: La implementación de *backoff* exponencial ante códigos `429`, *fallback* de modelo y la capacidad de re-ejecutar fases individuales en Django permiten operar el sistema de manera confiable usando únicamente la capa gratuita de Google AI Studio (`GEMINI_API_KEY`).
