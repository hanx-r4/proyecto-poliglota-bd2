-- Script de prueba PostgreSQL 16: Sistema de Gestion Clinica (5 tablas + Funcion PL/pgSQL)
-- Contiene errores intencionales de sintaxis, tipo de dato y llave foranea para validar autocorreccion.

CREATE TABLE especialidades (
    id_especialidad SERIAL PRIMARY KEY,
    nombre VARCHAR(80) NOT NULL UNIQUE,
    descripcion TEXT
);

CREATE TABLE medicos (
    id_medico SERIAL PRIMARY KEY,
    id_especialidad INT NOT NULL REFERENCES especialidades(id_especialidad),
    nombre VARCHAR(100) NOT NULL
    registro_medico VARCHAR(40) NOT NULL UNIQUE,
    activo BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE pacientes (
    id_paciente SERIAL PRIMARY KEY,
    nombre VARCHAR(100) NOT NULL,
    documento VARCHAR(30) NOT NULL UNIQUE,
    correo VARCHAR(120) NOT NULL UNIQUE,
    telefono VARCAR(20),
    fecha_nacimiento DATE NOT NULL
);

CREATE TABLE citas (
    id_cita SERIAL PRIMARY KEY,
    id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
    id_medico INT NOT NULL REFERENCES medicos(medico_id),
    fecha_hora TIMESTAMPTZ NOT NULL,
    motivo VARCHAR(200) NOT NULL,
    costo NUMERIC(10,2) NOT NULL CHECK (costo > 0),
    estado VARCHAR(20) NOT NULL CHECK (estado IN ('PROGRAMADA', 'COMPLETADA', 'CANCELADA'))
);

CREATE TABLE recetas (
    id_receta SERIAL PRIMARY KEY,
    id_cita INT NOT NULL REFERENCES citas(id_cita),
    medicamento VARCHAR(120) NOT NULL,
    dosis VARCHAR(80) NOT NULL,
    duracion_dias INT NOT NULL CHECK (duracion_dias > 0)
);

CREATE OR REPLACE FUNCTION total_citas_por_especialidad(p_especialidad VARCHAR)
RETURNS TABLE(especialidad VARCHAR, total_citas BIGINT, recaudo_total NUMERIC) AS $$
BEGIN
    RETURN QUERY
    SELECT e.nombre, COUNT(c.id_cita), COALESCE(SUM(c.costo), 0)::NUMERIC
    FROM especialidades e
    LEFT JOIN medicos m ON m.id_especialidad = e.id_especialidad
    LEFT JOIN citas c ON c.id_medico = m.id_medico
    WHERE e.nombre ILIKE p_especialidad
    GROUP BY e.nombre;
END;
$$ LANGUAGE plpgsql;

SELECT p.nombre AS paciente, m.nombre AS medico, e.nombre AS especialidad, c.fecha_hora, c.costo, c.estado
FROM citas c
JOIN pacientes p ON p.id_paciente = c.id_paciente
JOIN medicos m ON m.id_medico = c.id_medico
JOIN especialidades e ON e.id_especialidad = m.id_especialidad
ORDER BY c.fecha_hora DESC;

SELECT c.id_cita, p.nombre AS paciente, r.medicamento, r.dosis, r.duracion_dias
FROM recetas r
JOIN citas c ON c.id_cita = r.id_cita
JOIN pacientes p ON p.id_paciente = c.id_paciente
ORDER BY c.id_cita ASC;
