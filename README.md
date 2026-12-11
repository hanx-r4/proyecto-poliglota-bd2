# Orquestador de Persistencia Políglota con Agentes de IA

Proyecto Final — **Bases de Datos II** (Politécnico Colombiano Jaime Isaza Cadavid).

Aplicación web construida en **Django (patrón MVC + arquitectura por capas)** que orquesta un flujo **multi-agente con Google Gemini** sobre **5 motores de bases de datos contenedorizados en Docker**. Recibe un script SQL (**PostgreSQL** o **MySQL**, incluyendo DDL, restricciones PK/FK, procedimientos almacenados `$$...$$` / `DELIMITER` y consultas), detecta su dialecto de forma estricta, valida y autocorrige errores contra el motor real, puebla las tablas con la cantidad exacta de registros sintéticos solicitada por el usuario y migra automáticamente el esquema, los datos y consultas equivalentes hacia **MongoDB**, **Apache Cassandra** y **Neo4j**.

---

## Arquitectura del Proyecto

```text
proyecto_poliglota/
├── docker-compose.yml              # Los 5 motores: PostgreSQL, MySQL, MongoDB, Cassandra, Neo4j
├── .env.example                    # Plantilla de variables de entorno (sin claves reales)
├── .gitignore                      # Excluye .venv/, __pycache__/, .env, db.sqlite3 y temporales
├── requirements.txt                # Dependencias Python (Django, google-genai, sqlglot, drivers)
├── manage.py                       # Punto de entrada CLI de Django
├── core/                           # Capa de negocio desacoplada de la interfaz web
│   ├── config.py                   # Configuración .env y patrones ponderados estrictos SQL
│   ├── sql_utils.py                # Limpieza léxica, splitter DELIMITER/$$, detector de dialecto, diff
│   ├── db/                         # Capa de conexión y acceso a los 5 motores Docker
│   │   ├── sql_engines.py          # PostgreSQL/MySQL: ROLLBACK, sandbox_check, information_schema, Kahn
│   │   ├── mongo_repo.py           # MongoDB: colecciones, insert_many y aggregation pipelines
│   │   ├── cassandra_repo.py       # Cassandra: ejecución CQL vía `docker exec -i ... cqlsh`
│   │   ├── neo4j_repo.py           # Neo4j: nodos, relaciones dirigidas y consultas Cypher
│   │   └── health.py               # Verificador en vivo de conectividad de los 5 motores y Gemini
│   └── agents/                     # Capa de Agentes IA (Gemini) y orquestación
│       ├── gemini_client.py        # Cliente google-genai con backoff exponencial ante cuota 429
│       ├── sql_agents.py           # Agente Fase 1 (Corrector SQL) y Fase 3 (Poblador sintético)
│       ├── nosql_agents.py         # Agentes Fase 4 (MongoDB), Fase 5 (Cassandra) y Fase 6 (Neo4j)
│       └── orchestrator.py         # Orquestador completo (6 fases) y ejecución individual por fase
├── poliglota_web/                  # Configuración del proyecto Django
├── migrador/                       # App Django MVC (models, views, services, templates, static)
├── ejemplos_sql/                   # Carpeta de scripts de prueba (MySQL y PostgreSQL con errores)
├── docs/
│   ├── INFORME_EVIDENCIAS.md       # Informe técnico detallado de arquitectura y evidencias
│   ├── GUIA_EXPLICATIVA_INFORME_Y_SUSTENTACION.md  # Explicación del informe y guion de sustentación
│   └── capturas/                   # Capturas de pantalla para el informe
└── tests/                          # Pruebas unitarias y de integración MVC
```

---

## Requisitos Previos

- **Docker** y **Docker Compose** (v2+).
- **Python 3.11 o 3.12** (recomendado gestionar con `uv` o `venv`).
- Una clave gratuita **GEMINI_API_KEY** de Google AI Studio: https://aistudio.google.com/apikey.
- Mínimo ~4 GB de RAM libre para ejecutar simultáneamente los 5 contenedores (especialmente Cassandra y Neo4j).

---

## Instalación y Puesta en Marcha Paso a Paso

### 1. Clonar el repositorio y entrar al proyecto

```bash
git clone <URL_DE_TU_REPOSITORIO>
cd proyecto_poliglota
```

### 2. Configurar variables de entorno (`.env`)

Copia la plantilla `.env.example` a `.env` y coloca tu clave real gratuita de Google AI Studio:

```bash
cp .env.example .env
```

Edita `.env` y asigna tu clave:

```dotenv
GEMINI_API_KEY=AIzaSy_TU_CLAVE_REAL_DE_GOOGLE_AI_STUDIO
GEMINI_MODEL=gemini-3.5-flash
GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
```

> **Seguridad:** El archivo `.env` está incluido en `.gitignore` y nunca debe subirse al repositorio Git.

### 3. Levantar los 5 contenedores de bases de datos en Docker

```bash
docker compose up -d
```

Verifica que los 5 servicios estén activos y saludables (`healthy`):

```bash
docker compose ps
```

> **Nota:** Apache Cassandra tarda entre 45 y 70 segundos en completar su arranque inicial antes de aceptar comandos `cqlsh`, y Neo4j tarda alrededor de 25 segundos.

| Servicio | Contenedor | Puerto Local | Credenciales por Defecto |
| :--- | :--- | :--- | :--- |
| PostgreSQL 16 | `poliglota_postgres` | `127.0.0.1:5433` | Usuario `admin` / Clave `secret` / BD `sandbox` |
| MySQL 8.0 | `poliglota_mysql` | `127.0.0.1:3307` | Usuario `root` / Clave `secret` / BD `sandbox` |
| MongoDB 7 | `poliglota_mongo` | `127.0.0.1:27017` | Sin auth (sandbox local) / BD `migracion_poliglota` |
| Apache Cassandra 4.1 | `poliglota_cassandra` | `127.0.0.1:9042` | Keyspace `migracion_poliglota` (vía `cqlsh`) |
| Neo4j 5 Community | `poliglota_neo4j` | `7474` (HTTP) / `7687` (Bolt) | Usuario `neo4j` / Clave `secret123` |

### 4. Crear el entorno virtual e instalar dependencias Python

Con `uv` (recomendado):

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
```

O con `python3 -m venv`:

```bash
python3 -m venv .venv
source .venv/bin/activate   # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 5. Aplicar migraciones de Django y ejecutar la interfaz web

```bash
python manage.py migrate
python manage.py runserver
```

Abre en tu navegador: **http://127.0.0.1:8000/**

---

## Uso de la Interfaz Web

1. **Verificar motores Docker:** En la barra superior comprueba que los 5 motores y `Gemini API` aparezcan en verde.
2. **Cargar script SQL:** Sube un archivo `.sql` con el botón **Cargar archivo .sql**, arrástralo al editor, pégalo directamente o selecciónalo desde la carpeta `ejemplos_sql/`.
3. **Configurar volumen de datos:** Selecciona cuántos registros sintéticos por tabla generar (validado entre **1 y 50**).
4. **Ejecutar el flujo multi-agente:**
   - Haz clic en **Ejecutar Pipeline Completo (6 Fases)** para correr todo de principio a fin en segundo plano sin congelar la interfaz.
   - O usa los **botones individuales de Fase 1 a Fase 6** si deseas depurar o re-ejecutar una fase puntual ahorrando cuota de API.
5. **Auditar resultados y descargar artefactos:**
   - **Pestaña 1 (Consola y Auditoría):** Logs en vivo con marca de tiempo, dialecto detectado con patrones/puntajes, tablas, PKs, FKs, rutinas y orden topológico.
   - **Pestaña 2 (Diff SQL):** Comparación lado a lado del script original vs. el script corregido + botón de descarga `.sql` y exportación completa `.json`.
   - **Pestaña 3 (SQL y Consultas):** Conteo exacto verificado por tabla y resultados de consultas `SELECT` / `CALL`.
   - **Pestañas 4, 5 y 6 (MongoDB, Cassandra y Neo4j):** Justificación de modelado de cada agente + consultas equivalentes ejecutadas con sus resultados reales.

---

## Verificación de Datos Migrados en Herramientas Externas

- **PostgreSQL / MySQL (DBeaver):** Conectar a `127.0.0.1:5433` (`admin`/`secret`/`sandbox`) o `127.0.0.1:3307` (`root`/`secret`/`sandbox`).
- **MongoDB (`mongosh` o MongoDB Compass):** Conectar a `mongodb://127.0.0.1:27017/` o ejecutar:
  ```bash
  docker exec -it poliglota_mongo mongosh migracion_poliglota --eval "show collections"
  ```
- **Apache Cassandra (`cqlsh`):**
  ```bash
  docker exec -it poliglota_cassandra cqlsh -e "USE migracion_poliglota; DESCRIBE TABLES;"
  ```
- **Neo4j Browser:** Abrir **http://127.0.0.1:7474/browser/** (`neo4j` / `secret123`) y ejecutar:
  ```cypher
  MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 50;
  ```

---

## Ejecutar Pruebas Automatizadas

```bash
python manage.py test tests -v 2
```

---

## Documentación Técnica

- Informe técnico de evidencias: [docs/INFORME_EVIDENCIAS.md](docs/INFORME_EVIDENCIAS.md)
- Guía explicativa del informe y guion de sustentación/video: [docs/GUIA_EXPLICATIVA_INFORME_Y_SUSTENTACION.md](docs/GUIA_EXPLICATIVA_INFORME_Y_SUSTENTACION.md)
