"""Utilidades de análisis léxico/sintáctico SQL, splitter de procedimientos y diff."""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Tuple

import sqlglot
from sqlglot import ErrorLevel, exp
from sqlglot.errors import ParseError

from core.config import (
    Dialecto,
    LENGUAJES_SQL,
    Lenguaje,
    PATRONES_CASSANDRA,
    PATRONES_MONGODB,
    PATRONES_MYSQL,
    PATRONES_NEO4J,
    PATRONES_POSTGRES,
)


def limpiar_bloques_codigo(texto: str) -> str:
    """Extrae el contenido interno de un bloque Markdown ```...``` si existe."""
    if not texto:
        return ""
    match = re.search(r"```(?:\w+)?\s*(.*?)```", texto, re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else texto.strip()


def limpiar_sql_para_deteccion(sql: str) -> str:
    """
    Elimina comentarios (/* */, --, #) y literales de texto ('...') antes de evaluar
    patrones ponderados de dialecto, evitando falsos positivos por texto en comentarios o datos.
    """
    resultado: List[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        # Comentario de bloque /* ... */
        if sql[i : i + 2] == "/*":
            fin = sql.find("*/", i + 2)
            i = n if fin == -1 else fin + 2
            resultado.append(" ")
            continue
        # Comentario de línea -- ...
        if sql[i : i + 2] == "--":
            fin = sql.find("\n", i + 2)
            i = n if fin == -1 else fin + 1
            resultado.append("\n")
            continue
        # Comentario de línea MySQL # ...
        if ch == "#":
            fin = sql.find("\n", i + 1)
            i = n if fin == -1 else fin + 1
            resultado.append("\n")
            continue
        # Literal de texto con comilla simple '...'
        if ch == "'":
            i += 1
            while i < n:
                if sql[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            resultado.append("''")
            continue
        resultado.append(ch)
        i += 1
    return "".join(resultado)


def _dividir_mysql(sql: str) -> List[str]:
    """Divide sentencias MySQL respetando directivas DELIMITER, comentarios y comillas."""
    sentencias: List[str] = []
    delimitador = ";"
    actual: List[str] = []

    lineas = sql.splitlines(keepends=True)
    buffer_texto = []
    bloques: List[Tuple[str, str]] = []

    # Agrupar segmentos por delimitador activo (tolera comentarios al final de la línea)
    for linea in lineas:
        m = re.match(
            r"^\s*DELIMITER\s+(\S+)(?:\s*(?:--.*|#.*|/\*.*\*/))?\s*$",
            linea,
            re.IGNORECASE,
        )
        if m:
            if buffer_texto:
                bloques.append((delimitador, "".join(buffer_texto)))
                buffer_texto = []
            delimitador = m.group(1)
            continue
        buffer_texto.append(linea)
    if buffer_texto:
        bloques.append((delimitador, "".join(buffer_texto)))

    for delim, texto in bloques:
        i = 0
        n = len(texto)
        dlen = len(delim)
        en_simple = False
        en_doble = False
        en_backtick = False
        actual = []
        while i < n:
            ch = texto[i]
            if not (en_simple or en_doble or en_backtick):
                if texto[i : i + 2] == "--" and (
                    i + 2 == n or texto[i + 2].isspace() or texto[i + 2] == "-"
                ):
                    fin = texto.find("\n", i + 2)
                    i = n if fin == -1 else fin + 1
                    continue
                if ch == "#":
                    fin = texto.find("\n", i + 1)
                    i = n if fin == -1 else fin + 1
                    continue
                if texto[i : i + 2] == "/*":
                    fin = texto.find("*/", i + 2)
                    i = n if fin == -1 else fin + 2
                    continue
                if texto[i : i + dlen] == delim:
                    stmt = "".join(actual).strip()
                    if stmt:
                        sentencias.append(stmt)
                    actual = []
                    i += dlen
                    continue

            if ch == "'" and not (en_doble or en_backtick):
                if en_simple and i + 1 < n and texto[i + 1] == "'":
                    actual.append("''")
                    i += 2
                    continue
                en_simple = not en_simple
                actual.append(ch)
                i += 1
                continue
            if ch == '"' and not (en_simple or en_backtick):
                en_doble = not en_doble
                actual.append(ch)
                i += 1
                continue
            if ch == "`" and not (en_simple or en_doble):
                en_backtick = not en_backtick
                actual.append(ch)
                i += 1
                continue
            if ch == "\\" and (en_simple or en_doble) and i + 1 < n:
                actual.append(texto[i : i + 2])
                i += 2
                continue

            actual.append(ch)
            i += 1

        resto = "".join(actual).strip()
        if resto:
            sentencias.append(resto)

    return sentencias


def _dividir_postgres(sql: str) -> List[str]:
    """Divide sentencias PostgreSQL respetando comillas, comentarios y bloques $tag$...$tag$."""
    sentencias: List[str] = []
    actual: List[str] = []
    i = 0
    n = len(sql)
    en_simple = False
    en_doble = False
    tag_dolar: Optional[str] = None

    while i < n:
        ch = sql[i]
        # Comentarios fuera de literales y bloques dollar-quoted
        if not en_simple and not en_doble and not tag_dolar:
            if sql[i : i + 2] == "--":
                fin = sql.find("\n", i + 2)
                i = n if fin == -1 else fin + 1
                continue
            if sql[i : i + 2] == "/*":
                fin = sql.find("*/", i + 2)
                i = n if fin == -1 else fin + 2
                continue

        # Comilla simple
        if not tag_dolar and not en_doble and ch == "'":
            if en_simple and i + 1 < n and sql[i + 1] == "'":
                actual.append("''")
                i += 2
                continue
            en_simple = not en_simple
            actual.append(ch)
            i += 1
            continue

        # Comilla doble (identificadores)
        if not tag_dolar and not en_simple and ch == '"':
            en_doble = not en_doble
            actual.append(ch)
            i += 1
            continue

        # Bloques dollar-quoted ($$ o $tag$)
        if not en_simple and not en_doble and ch == "$":
            m = re.match(r"\$[a-zA-Z_][a-zA-Z0-9_]*\$|\$\$", sql[i:])
            if m:
                etiqueta = m.group(0)
                if tag_dolar is None:
                    tag_dolar = etiqueta
                elif tag_dolar == etiqueta:
                    tag_dolar = None
                actual.append(etiqueta)
                i += len(etiqueta)
                continue

        # Fin de sentencia
        if not en_simple and not en_doble and not tag_dolar and ch == ";":
            stmt = "".join(actual).strip()
            if stmt:
                sentencias.append(stmt)
            actual = []
            i += 1
            continue

        actual.append(ch)
        i += 1

    resto = "".join(actual).strip()
    if resto:
        sentencias.append(resto)
    return sentencias


def dividir_sentencias_sql(sql: str, dialecto: Dialecto) -> List[str]:
    """Divide un script SQL en sentencias ejecutables según su dialecto."""
    if dialecto == "mysql":
        return _dividir_mysql(sql)
    return _dividir_postgres(sql)


def es_procedimiento_o_funcion(stmt: str) -> bool:
    """Detecta si una sentencia define un procedimiento almacenado, función o trigger."""
    return bool(
        re.match(
            r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:DEFINER\s*=\s*\S+\s+)?(?:PROCEDURE|FUNCTION|TRIGGER)\b",
            stmt,
            re.IGNORECASE,
        )
    )


def es_consulta_o_llamada(stmt: str) -> bool:
    """Detecta si una sentencia es una consulta o llamada a rutina (SELECT, WITH, CALL, SHOW)."""
    return bool(re.match(r"^\s*(?:SELECT|WITH|CALL|SHOW)\b", stmt, re.IGNORECASE))


def es_comando_bd_global(stmt: str) -> bool:
    """Detecta CREATE DATABASE / DROP DATABASE / USE para aislar el sandbox sin romper la prueba."""
    return bool(
        re.match(
            r"^\s*(?:CREATE\s+DATABASE|DROP\s+DATABASE|USE)\b",
            stmt,
            re.IGNORECASE,
        )
    )


def es_control_transaccion_suelta(stmt: str) -> bool:
    """Detecta BEGIN / START TRANSACTION / COMMIT / ROLLBACK sueltos (no dentro de rutinas)."""
    return bool(
        re.match(
            r"^\s*(?:BEGIN(?:\s+WORK|\s+TRANSACTION)?|START\s+TRANSACTION|COMMIT(?:\s+WORK|\s+TRANSACTION)?|ROLLBACK(?:\s+WORK|\s+TRANSACTION)?)\s*$",
            stmt,
            re.IGNORECASE,
        )
    )


def validar_sintaxis_estatica(sql: str, dialecto: Dialecto) -> Tuple[bool, Optional[str]]:
    """Valida sintaxis SQL con sqlglot (rutinas y CALL/SHOW se validan en el motor Docker)."""
    sentencias = dividir_sentencias_sql(sql, dialecto)
    if not sentencias:
        return False, "El script SQL está vacío o solo contiene comentarios."

    for idx, stmt in enumerate(sentencias, start=1):
        if es_procedimiento_o_funcion(stmt):
            continue
        if re.match(r"^\s*(?:CALL|SHOW|SET|USE)\b", stmt, re.IGNORECASE):
            continue
        try:
            parsed = sqlglot.parse(stmt, read=dialecto, error_level=ErrorLevel.RAISE)
            if not parsed or all(expr is None for expr in parsed):
                return False, f"[Sintaxis sentencia #{idx}] No se pudo interpretar la sentencia."
            if any(isinstance(expr, exp.Command) for expr in parsed):
                return (
                    False,
                    f"[Sintaxis sentencia #{idx}] Sintaxis no soportada para dialecto {dialecto.upper()}.",
                )
        except ParseError as exc:
            return False, f"[Sintaxis sentencia #{idx}] {exc}"
    return True, None


def limpiar_comentarios_codigo(texto: str) -> str:
    """
    Elimina comentarios de bloque (/* */) y de línea (-- y //) preservando strings/JSON,
    útil para detectar operadores MongoDB ("$match") o Cypher sin falsos positivos en comentarios.
    """
    resultado: List[str] = []
    i = 0
    n = len(texto)
    en_simple = False
    en_doble = False
    while i < n:
        ch = texto[i]
        if not en_simple and not en_doble:
            if texto[i : i + 2] == "/*":
                fin = texto.find("*/", i + 2)
                i = n if fin == -1 else fin + 2
                resultado.append(" ")
                continue
            if texto[i : i + 2] in ("--", "//"):
                fin = texto.find("\n", i + 2)
                i = n if fin == -1 else fin + 1
                resultado.append("\n")
                continue
        if ch == "\\" and (en_simple or en_doble) and i + 1 < n:
            resultado.append(texto[i : i + 2])
            i += 2
            continue
        if ch == "'" and not en_doble:
            en_simple = not en_simple
        elif ch == '"' and not en_simple:
            en_doble = not en_doble
        resultado.append(ch)
        i += 1
    return "".join(resultado)


def detectar_lenguaje(codigo: str) -> Tuple[Lenguaje, Dict[str, Any]]:
    """
    Detecta de forma estricta el lenguaje de base de datos entre los 5 motores soportados:
    - SQL Relacional: MySQL, PostgreSQL
    - NoSQL: MongoDB (mongosh/JSON), Apache Cassandra (CQL 3), Neo4j (Cypher)
    """
    limpio_sql = limpiar_sql_para_deteccion(codigo)
    limpio_nosql = limpiar_comentarios_codigo(codigo)

    puntajes: Dict[str, int] = {
        "mysql": 0,
        "postgres": 0,
        "mongodb": 0,
        "cassandra": 0,
        "neo4j": 0,
    }
    hallazgos: Dict[str, List[Dict[str, Any]]] = {k: [] for k in puntajes}

    def _evaluar(nombre: str, patrones: List[Tuple[str, int, str]], texto: str) -> None:
        for patron, peso, etiqueta in patrones:
            if re.search(patron, texto, re.IGNORECASE | re.DOTALL):
                puntajes[nombre] += peso
                hallazgos[nombre].append({"patron": etiqueta, "peso": peso})

    _evaluar("mysql", PATRONES_MYSQL, limpio_sql)
    _evaluar("postgres", PATRONES_POSTGRES, limpio_sql)
    _evaluar("mongodb", PATRONES_MONGODB, limpio_nosql)
    _evaluar("cassandra", PATRONES_CASSANDRA, limpio_sql)
    _evaluar("neo4j", PATRONES_NEO4J, limpio_nosql)

    # Detección adicional de documento JSON puro orientado a colecciones MongoDB
    texto_strip = limpio_nosql.strip()
    if texto_strip.startswith(("{", "[")) and puntajes["mongodb"] == 0:
        try:
            import json as _json

            parsed_json = _json.loads(texto_strip)
            if isinstance(parsed_json, (dict, list)) and parsed_json:
                puntajes["mongodb"] += 6
                hallazgos["mongodb"].append({"patron": "estructura JSON documental", "peso": 6})
        except Exception:
            pass

    val_my, err_my = validar_sintaxis_estatica(codigo, "mysql")
    val_pg, err_pg = validar_sintaxis_estatica(codigo, "postgres")

    # Solo dar bonificación sqlglot cuando ningún motor NoSQL obtuvo puntaje fuerte
    max_nosql = max(puntajes["mongodb"], puntajes["cassandra"], puntajes["neo4j"])
    if max_nosql == 0:
        if val_my and not val_pg:
            puntajes["mysql"] += 4
            hallazgos["mysql"].append({"patron": "parseo exclusivo sqlglot", "peso": 4})
        elif val_pg and not val_my:
            puntajes["postgres"] += 4
            hallazgos["postgres"].append({"patron": "parseo exclusivo sqlglot", "peso": 4})

    # Seleccionar ganador con prioridad clara (NoSQL gana en empate contra default SQL si tiene puntos)
    mejor_puntaje = max(puntajes.values())
    if mejor_puntaje > 0:
        prioridad: List[Lenguaje] = ["mongodb", "neo4j", "cassandra", "postgres", "mysql"]
        lenguaje: Lenguaje = max(prioridad, key=lambda k: puntajes[k])
    else:
        lenguaje = "postgres" if (val_pg and not val_my) else "mysql"

    categoria = "sql" if lenguaje in LENGUAJES_SQL else "nosql"

    return lenguaje, {
        "lenguaje": lenguaje,
        "dialecto": lenguaje,
        "categoria": categoria,
        "puntajes": puntajes,
        "hallazgos": hallazgos,
        # Compatibilidad con claves previas
        "puntos_mysql": puntajes["mysql"],
        "puntos_postgres": puntajes["postgres"],
        "puntos_mongodb": puntajes["mongodb"],
        "puntos_cassandra": puntajes["cassandra"],
        "puntos_neo4j": puntajes["neo4j"],
        "hallazgos_mysql": hallazgos["mysql"],
        "hallazgos_postgres": hallazgos["postgres"],
        "hallazgos_mongodb": hallazgos["mongodb"],
        "hallazgos_cassandra": hallazgos["cassandra"],
        "hallazgos_neo4j": hallazgos["neo4j"],
        "sqlglot_valido_mysql": val_my,
        "sqlglot_valido_postgres": val_pg,
        "sqlglot_error_mysql": err_my,
        "sqlglot_error_postgres": err_pg,
    }


def detectar_dialecto(sql: str) -> Tuple[Dialecto, Dict[str, Any]]:
    """Wrapper de compatibilidad enfocado en dialectos SQL (mysql/postgres)."""
    lenguaje, detalles = detectar_lenguaje(sql)
    if lenguaje in ("mysql", "postgres"):
        return lenguaje, detalles
    dialecto: Dialecto = "postgres" if detalles["puntos_postgres"] > detalles["puntos_mysql"] else "mysql"
    detalles["dialecto"] = dialecto
    return dialecto, detalles


def generar_diff_sql(sql_original: str, sql_corregido: str) -> Dict[str, Any]:
    """Genera diff unificado y filas estructuradas para visualización lado a lado en la UI."""
    orig_lines = sql_original.strip().splitlines()
    corr_lines = sql_corregido.strip().splitlines()

    unified = "\n".join(
        difflib.unified_diff(
            orig_lines,
            corr_lines,
            fromfile="original.sql",
            tofile="corregido.sql",
            lineterm="",
        )
    )

    matcher = difflib.SequenceMatcher(None, orig_lines, corr_lines)
    filas: List[Dict[str, Any]] = []
    cambios = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                filas.append(
                    {
                        "tipo": "equal",
                        "orig_num": i1 + k + 1,
                        "orig_txt": orig_lines[i1 + k],
                        "corr_num": j1 + k + 1,
                        "corr_txt": corr_lines[j1 + k],
                    }
                )
        elif tag == "replace":
            cambios += max(i2 - i1, j2 - j1)
            max_len = max(i2 - i1, j2 - j1)
            for k in range(max_len):
                filas.append(
                    {
                        "tipo": "replace",
                        "orig_num": (i1 + k + 1) if (i1 + k) < i2 else None,
                        "orig_txt": orig_lines[i1 + k] if (i1 + k) < i2 else "",
                        "corr_num": (j1 + k + 1) if (j1 + k) < j2 else None,
                        "corr_txt": corr_lines[j1 + k] if (j1 + k) < j2 else "",
                    }
                )
        elif tag == "delete":
            cambios += i2 - i1
            for k in range(i2 - i1):
                filas.append(
                    {
                        "tipo": "delete",
                        "orig_num": i1 + k + 1,
                        "orig_txt": orig_lines[i1 + k],
                        "corr_num": None,
                        "corr_txt": "",
                    }
                )
        elif tag == "insert":
            cambios += j2 - j1
            for k in range(j2 - j1):
                filas.append(
                    {
                        "tipo": "insert",
                        "orig_num": None,
                        "orig_txt": "",
                        "corr_num": j1 + k + 1,
                        "corr_txt": corr_lines[j1 + k],
                    }
                )

    return {
        "hubo_cambios": orig_lines != corr_lines,
        "lineas_modificadas": cambios,
        "unified": unified,
        "filas": filas,
    }


def autocorregir_sql_determinista(sql: str, dialecto: Dialecto) -> Tuple[str, List[str]]:
    """
    Nivel 1 (sin LLM): intenta corregir errores sintácticos simples de forma determinista
    mediante reglas léxicas y transpilación AST con sqlglot antes de escalar a Gemini.
    Retorna `(sql_resultante, lista_de_correcciones_aplicadas)`.
    """
    cambios: List[str] = []
    actual = sql.strip()

    # 1. Reemplazar comillas tipográficas copiadas desde PDF/Word
    reemplazos_comillas = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
    }
    nuevo = actual
    for orig_c, rep_c in reemplazos_comillas.items():
        nuevo = nuevo.replace(orig_c, rep_c)
    if nuevo != actual:
        cambios.append("Normalizadas comillas tipográficas (PDF/Word) a comillas ASCII.")
        actual = nuevo

    # 2. Eliminar comas sobrantes inmediatamente antes de ')' (ej. ",\n);")
    nuevo = re.sub(r",(\s*\))", r"\1", actual)
    if nuevo != actual:
        cambios.append("Eliminada(s) coma(s) sobrante(s) antes de paréntesis de cierre ')'.")
        actual = nuevo

    # 3. Insertar coma faltante entre definiciones consecutivas dentro de CREATE TABLE (...)
    def _reparar_comas_create_table(match: re.Match[str]) -> str:
        cuerpo = match.group(1)
        lineas = cuerpo.splitlines(keepends=True)
        salida: List[str] = []
        agrego_coma = False
        inicio_def = re.compile(
            r"^\s*(?:FOREIGN\s+KEY|PRIMARY\s+KEY|CONSTRAINT|UNIQUE|CHECK|[`\"a-zA-Z_][`\"a-zA-Z0-9_]*\s+[a-zA-Z]+)",
            re.IGNORECASE,
        )
        for idx, linea in enumerate(lineas):
            stripped = linea.strip()
            if (
                stripped
                and not stripped.startswith("--")
                and not stripped.startswith("/*")
                and not stripped.endswith(",")
                and not stripped.endswith("(")
                and idx + 1 < len(lineas)
            ):
                j = idx + 1
                while j < len(lineas) and (
                    not lineas[j].strip()
                    or lineas[j].strip().startswith("--")
                    or lineas[j].strip().startswith("/*")
                ):
                    j += 1
                if j < len(lineas) and inicio_def.match(lineas[j]):
                    eol = "\n" if linea.endswith("\n") else ""
                    linea = linea.rstrip("\r\n").rstrip() + "," + eol
                    agrego_coma = True
            salida.append(linea)
        if not agrego_coma:
            return match.group(0)
        return "CREATE TABLE" + match.group(0)[len("CREATE TABLE") :].replace(cuerpo, "".join(salida), 1)

    nuevo = re.sub(
        r"CREATE\s+TABLE\s+[^\(\;]+\((.*?)\)\s*(?:ENGINE\s*=[^;]+)?;",
        _reparar_comas_create_table,
        actual,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if nuevo != actual:
        cambios.append("Insertada(s) coma(s) faltante(s) entre definiciones de columnas/restricciones en CREATE TABLE.")
        actual = nuevo

    # 4. Quitar comillas simples en comparaciones numéricas simples (ej. precio > '100000')
    nuevo = re.sub(
        r"(\b(?:precio|total|subtotal|stock|cantidad|edad|monto|salario|valor)\s*(?:>=|<=|<>|!=|=|>|<)\s*)'(\d+(?:\.\d+)?)'",
        r"\1\2",
        actual,
        flags=re.IGNORECASE,
    )
    if nuevo != actual:
        cambios.append("Convertido(s) literal(es) numérico(s) entre comillas a número en cláusula de comparación.")
        actual = nuevo

    # 5. Si aún falla sqlglot en el dialecto elegido pero parsea en el opuesto, transpilar con sqlglot
    ok_actual, _ = validar_sintaxis_estatica(actual, dialecto)
    if not ok_actual:
        otro: Dialecto = "mysql" if dialecto == "postgres" else "postgres"
        sentencias = dividir_sentencias_sql(actual, otro)
        if sentencias and not any(es_procedimiento_o_funcion(s) for s in sentencias):
            transpiladas: List[str] = []
            exito_transpile = True
            for stmt in sentencias:
                try:
                    out = sqlglot.transpile(stmt, read=otro, write=dialecto, pretty=True)
                    if out:
                        transpiladas.append(out[0].rstrip(";") + ";")
                    else:
                        exito_transpile = False
                        break
                except ParseError:
                    exito_transpile = False
                    break
            if exito_transpile and transpiladas:
                candidato = "\n\n".join(transpiladas)
                ok_t, _ = validar_sintaxis_estatica(candidato, dialecto)
                if ok_t:
                    actual = candidato
                    cambios.append(
                        f"Transpilación automática AST con sqlglot ({otro.upper()} -> {dialecto.upper()})."
                    )

    return actual, cambios


def clasificar_error_sql(error_msg: str) -> str:
    """Clasifica el error reportado por sqlglot o Docker para seleccionar el prompt especializado."""
    msg = (error_msg or "").lower()
    if any(k in msg for k in ("delimiter", "plpgsql", "procedure", "function", "trigger", "$$")):
        return "procedimiento_almacenado"
    if any(
        k in msg
        for k in (
            "incorrect integer",
            "incorrect decimal",
            "incorrect date",
            "invalid input syntax for type",
            "data truncated",
            "out of range",
            "1366",
            "1292",
            "type mismatch",
        )
    ):
        return "tipo_dato"
    if any(
        k in msg
        for k in (
            "foreign key",
            "cannot add or update a child row",
            "violates foreign key",
            "duplicate entry",
            "duplicate key",
            "unique constraint",
            "check constraint",
            "not-null",
            "cannot be null",
            "1452",
            "1062",
        )
    ):
        return "integridad_referencial"
    if any(
        k in msg
        for k in (
            "unknown column",
            "unknown table",
            "does not exist",
            "doesn't exist",
            "1054",
            "1146",
        )
    ):
        return "objeto_inexistente"
    if any(k in msg for k in ("[sintaxis", "parseerror", "syntax error", "1064", "expecting")):
        return "sintaxis"
    return "general"
