# Orquestador de Persistencia Políglota con Agentes de IA

Proyecto Final — **Bases de Datos II** (Politécnico Colombiano Jaime Isaza Cadavid).

Aplicación web desarrollada en **Django 5.2 (patrón MVC + arquitectura por capas)** que orquesta un flujo **multi-agente con Google Gemini** sobre **5 motores de bases de datos contenedorizados en Docker**. Recibe un script de base de datos (**PostgreSQL**, **MySQL**, **MongoDB**, **Apache Cassandra CQL** o **Neo4j Cypher**), detecta estrictamente su lenguaje, valida y autocorrige errores en dos niveles (determinista + IA contra el contenedor real), inspecciona el catálogo real (`information_schema` / colecciones / tablas / etiquetas), puebla las tablas respetando el orden topológico con integridad referencial estricta y migra automáticamente el esquema, los datos, operaciones DML (`UPDATE`/`DELETE`) y consultas equivalentes hacia **MongoDB**, **Apache Cassandra** y **Neo4j**.

---

## Arquitectura del Proyecto

```text
proyecto_poliglota/
├── docker-compose.yml              # 5 motores: PostgreSQL 16, MySQL 8.0, MongoDB 7, Cassandra 4.1, Neo4j 5
├── .env.example                    # Plantilla de variables de entorno (sin claves reales)
├── .gitignore                      # Excluye .venv/, __pycache__/, .env, db.sqlite3* y temporales
├── requirements.txt                # Dependencias Python (Django, google-genai, sqlglot, drivers)
├── manage.py                       # Punto de entrada CLI de Django
├── core/                           # Capa de negocio desacoplada de la interfaz web
│   ├── config.py                   # Configuración .env y patrones ponderados de los 5 motores
│   ├── sql_utils.py                # Limpieza léxica, splitter DELIMITER/$$, detector 5 motores, reparación Nivel 1 y diff
│   ├── db/                         # Capa de conexión y repositorios para los 5 motores Docker
│   │   ├── sql_engines.py          # PostgreSQL/MySQL: ROLLBACK, sandbox_check, information_schema, Kahn
│   │   ├── nosql_origins.py        # Validación, materialización y extracción de consultas/DML en orígenes NoSQL
│   │   ├── mongo_repo.py           # MongoDB: colecciones, insert_many, aggregation pipelines y script .js completo
│   │   ├── cassandra_repo.py       # Cassandra: ejecución CQL vía cqlsh en Docker, DML y script .cql completo
│   │   ├── neo4j_repo.py           # Neo4j: nodos, relaciones dirigidas, DML Cypher y script .cypher completo
│   │   └── health.py               # Verificador en vivo de conectividad de los 5 motores y Gemini API
│   └── agents/                     # Capa de Agentes IA (Gemini) y orquestación
│       ├── gemini_client.py        # Cliente google-genai con backoff 429 y fallback automático de modelo
│       ├── sql_agents.py           # Fase 1 (Corrector SQL en 2 niveles) y Fase 3 (Poblador sintético)
│       ├── universal_agents.py     # Autocorrección para orígenes NoSQL y migración opcional NoSQL -> SQL
│       ├── nosql_agents.py         # Fase 4 (MongoDB), Fase 5 (Cassandra) y Fase 6 (Neo4j)
│       └── orchestrator.py         # Orquestador del pipeline con fases configurables
├── poliglota_web/                  # Configuración del proyecto Django
├── migrador/                       # App Django MVC (models, views, services, templates, static)
├── ejemplos_sql/                   # Batería de scripts de prueba (MySQL y PostgreSQL con errores intencionales)
│   ├── 01_ecommerce_mysql_errores.sql
│   ├── 02_clinica_postgres_errores.sql
│   └── README.md
├── docs/
│   ├── INFORME_EVIDENCIAS.md       # Informe técnico completo de arquitectura, pruebas y evidencias
│   └── capturas/                   # Capturas reales de la interfaz web y verificación en Neo4j Browser
└── tests/                          # Suite de 28 pruebas unitarias y de integración MVC
```

---

## Requisitos Previos

- **Docker** y **Docker Compose** (v2+).
- **Python 3.11 o 3.12** (`uv` o `venv`).
- Clave de API **GEMINI_API_KEY** de Google AI Studio: https://aistudio.google.com/apikey.
- Mínimo 4 GB de RAM disponible para ejecutar simultáneamente los 5 contenedores.

---

## Instalación y Puesta en Marcha

### 1. Clonar el repositorio

```bash
git clone https://github.com/hanx-r4/proyecto-poliglota-bd2.git
cd proyecto-poliglota-bd2
```

### 2. Configurar variables de entorno (`.env`)

```bash
cp .env.example .env
```

Editar `.env` y asignar la clave de Google AI Studio:

```dotenv
GEMINI_API_KEY=AIzaSy_TU_CLAVE_REAL_DE_GOOGLE_AI_STUDIO
GEMINI_MODEL=gemini-3.5-flash
GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
```

> El archivo `.env` está excluido en `.gitignore` y no forma parte del control de versiones.

### 3. Levantar los 5 contenedores Docker

```bash
docker compose up -d
docker compose ps
```

> Apache Cassandra requiere entre 45 y 70 segundos en su arranque inicial para aceptar comandos `cqlsh`, y Neo4j alrededor de 25 segundos.

| Servicio | Contenedor | Puerto Local | Credenciales por Defecto |
| :--- | :--- | :--- | :--- |
| PostgreSQL 16 | `poliglota_postgres` | `127.0.0.1:5433` | Usuario `admin` / Clave `secret` / BD `sandbox` |
| MySQL 8.0 | `poliglota_mysql` | `127.0.0.1:3307` | Usuario `root` / Clave `secret` / BD `sandbox` |
| MongoDB 7 | `poliglota_mongo` | `127.0.0.1:27017` | Sin auth (sandbox local) / BD `migracion_poliglota` |
| Apache Cassandra 4.1 | `poliglota_cassandra` | `127.0.0.1:9042` | Keyspace `migracion_poliglota` (vía `cqlsh`) |
| Neo4j 5 Community | `poliglota_neo4j` | `7474` (HTTP) / `7687` (Bolt) | Usuario `neo4j` / Clave `secret123` |

### 4. Crear el entorno virtual e instalar dependencias

Con `uv`:

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
```

Con `venv`:

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 5. Aplicar migraciones y ejecutar Django

```bash
python manage.py migrate
python manage.py runserver
```

Acceder en el navegador a: **http://127.0.0.1:8000/**

---

## Uso de la Interfaz Web

1. **Verificación de infraestructura:** La barra superior comprueba en tiempo real el estado de los 5 contenedores Docker y la configuración de `GEMINI_API_KEY`.
2. **Carga del script:** Permite subir un archivo local, arrastrarlo al editor, pegarlo directamente o seleccionar uno de los scripts de `ejemplos_sql/`. El detector muestra en vivo el lenguaje identificado (`MYSQL`, `POSTGRES`, `MONGODB`, `CASSANDRA` o `NEO4J`).
3. **Configuración del flujo y volumen de datos:**
   - **Selector pre-ejecución de fases:** La Fase 1 (detección de lenguaje, validación en Docker y autocorrección) es obligatoria; las Fases 2 a 6 son seleccionables antes de ejecutar (con atajos *Todo (6)*, *Solo validar/corregir* y *Hasta poblar*).
   - **Volumen de registros:** Rango validado entre **1 y 50** registros sintéticos por tabla.
4. **Ejecución sin bloqueo y auditoría en 6 pestañas:**
   - **1. Consola y Auditoría:** Eventos en tiempo real, puntajes ponderados por motor y esquema verificado en `information_schema` con orden topológico.
   - **2. Diff de Código:** Comparación lado a lado y unificada (con filtro *Solo cambios*), resumen de correcciones deterministas/IA y descarga del script corregido y reporte `.json`.
   - **3. Datos y Consultas:** Conteo exacto verificado por tabla y resultados de consultas `SELECT` / `CALL`.
   - **4. MongoDB, 5. Cassandra y 6. Neo4j:** Justificación técnica de modelado, código completo traducido con botones de copiado y descarga (`.js`, `.cql`, `.cypher`), operaciones DML traducidas y resultados reales ejecutados en cada contenedor.

---

## Verificación Directa en los Contenedores

- **PostgreSQL (`psql` / DBeaver):** Host `127.0.0.1`, puerto `5433`, BD `sandbox`, usuario `admin`, clave `secret`.
- **MySQL (`mysql` / DBeaver):** Host `127.0.0.1`, puerto `3307`, BD `sandbox`, usuario `root`, clave `secret`.
- **MongoDB (`mongosh` / MongoDB Compass):**
  ```bash
  docker exec -it poliglota_mongo mongosh migracion_poliglota --eval "show collections"
  ```
- **Apache Cassandra (`cqlsh`):**
  ```bash
  docker exec -it poliglota_cassandra cqlsh -e "USE migracion_poliglota; DESCRIBE TABLES;"
  ```
- **Neo4j Browser:** Abrir **http://127.0.0.1:7474/browser/** (`neo4j` / `secret123`) y ejecutar:
  ```cypher
  MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 100;
  ```

---

## Pruebas Automatizadas

```bash
python manage.py test tests -v 2
```

La suite ejecuta **28 pruebas** (análisis léxico/estático, algoritmo de Kahn, autocorrección determinista, manejo de cuota 429 y fallback, constructores de scripts completos y endpoints MVC de Django).

---

## Documentación Técnica

- Informe técnico y evidencias de ejecución: [docs/INFORME_EVIDENCIAS.md](docs/INFORME_EVIDENCIAS.md)
- Batería de scripts de prueba: [ejemplos_sql/README.md](ejemplos_sql/README.md)
