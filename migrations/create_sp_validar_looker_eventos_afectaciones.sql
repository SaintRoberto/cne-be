BEGIN;

CREATE OR REPLACE PROCEDURE sp_validar_looker_eventos_afectaciones(
    p_provincia_id INTEGER DEFAULT NULL
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_columnas TEXT;
    v_sql TEXT;
BEGIN
    SELECT string_agg(
        format(
            'COALESCE(SUM(avr.cantidad) FILTER '
            '(WHERE avr.afectacion_variable_id = %s), 0)::BIGINT AS %I',
            av.id,
            replace(
                replace(
                    regexp_replace(
                        translate(
                            av.nombre,
                            chr(225) || chr(233) || chr(237) || chr(243)
                                || chr(250) || chr(252) || chr(241)
                                || chr(193) || chr(201) || chr(205) || chr(211)
                                || chr(218) || chr(220) || chr(209),
                            'aeiouunAEIOUUN'
                        ),
                        '[[:space:]]+',
                        '_',
                        'g'
                    ),
                    '(',
                    ''
                ),
                ')',
                ''
            )
        ),
        E',\n            '
        ORDER BY av.id
    )
    INTO v_columnas
    FROM afectacion_variables AS av;

    IF v_columnas IS NULL THEN
        RAISE EXCEPTION 'No existen registros en afectacion_variables';
    END IF;

    DROP TABLE IF EXISTS tmp_looker_eventos_afectaciones;

    v_sql := format(
        $query$
        CREATE TEMP TABLE tmp_looker_eventos_afectaciones
        ON COMMIT PRESERVE ROWS
        AS
        SELECT
            e.*,
            p.nombre AS provincia_nombre,
            c.nombre AS canton_nombre,
            pa.nombre AS parroquia_nombre,
            i.nombre AS infraestructura_nombre,
            i.nombre AS recinto_nombre,
            et.nombre AS evento_tipo_nombre,
            eae.nombre AS evento_atencion_estado_nombre,
            %s
        FROM eventos AS e
        LEFT JOIN provincias AS p
            ON p.id = e.provincia_id
        LEFT JOIN cantones AS c
            ON c.id = e.canton_id
        LEFT JOIN parroquias AS pa
            ON pa.id = e.parroquia_id
        LEFT JOIN infraestructuras AS i
            ON i.id = e.infraestructura_id
        LEFT JOIN evento_tipos AS et
            ON et.id = e.evento_tipo_id
        LEFT JOIN evento_atencion_estados AS eae
            ON eae.id = e.evento_atencion_estado_id
        LEFT JOIN afectacion_variable_registros AS avr
            ON avr.evento_id = e.id
            AND avr.activo IS TRUE
        WHERE e.activo IS TRUE
            AND ($1 IS NULL OR e.provincia_id = $1)
        GROUP BY
            e.id,
            p.nombre,
            c.nombre,
            pa.nombre,
            i.nombre,
            et.nombre,
            eae.nombre
        $query$,
        v_columnas
    );

    EXECUTE v_sql USING p_provincia_id;
END;
$$;

COMMIT;
