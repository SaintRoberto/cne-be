from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from flask import current_app, g, jsonify, request
from sqlalchemy import (
    Date,
    DateTime,
    Integer,
    Numeric,
    Table,
    Time,
    and_,
    case,
    func,
    inspect,
    literal,
    or_,
    select,
    text,
    true,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from auth import jwt_required
from extensions import db
from generic_resources import generic_resources_bp
from models import utc_now


RESOURCES = [
    ("provincias", "provincias", "Provincias"),
    ("cantones", "cantones", "Cantones"),
    ("parroquias", "parroquias", "Parroquias"),
    ("zonas", "zonas", "Zonas"),
    ("evento-atencion-estados", "evento_atencion_estados", "Estados de atencion de evento"),
    ("evento-categorias", "evento_categorias", "Categorias de evento"),
    ("evento-causas", "evento_causas", "Causas de evento"),
    ("evento-clases", "evento_clases", "Clases de evento"),
    ("evento-estados", "evento_estados", "Estados de evento"),
    ("evento-fenomenos", "evento_fenomenos", "Fenomenos de evento"),
    ("evento-origenes", "evento_origenes", "Origenes de evento"),
    ("evento-subtipos", "evento_subtipos", "Subtipos de evento"),
    ("evento-tipos", "evento_tipos", "Tipos de evento"),
    ("emergencias", "emergencias", "Emergencias"),
    ("eventos", "eventos", "Eventos"),
    ("infraestructura-tipos", "infraestructura_tipos", "Tipos de infraestructura"),
    ("infraestructuras", "infraestructuras", "Infraestructuras"),
    (
        "afectacion-variable-registros",
        "afectacion_variable_registros",
        "Registros de variable de afectacion",
    ),
    (
        "afectacion-variable-registro-detalles",
        "afectacion_variable_registro_detalles",
        "Detalles de registro de variable de afectacion",
    ),
]

AUDIT_COLUMNS = {"creador", "creacion", "modificador", "modificacion"}
ADMIN_USER_ALIASES = {"admin", "administrador"}
DPA_TABLES = {"provincias", "cantones", "parroquias", "zonas"}
ADMIN_MANAGED_TABLES = DPA_TABLES | {"evento_tipos"}
DPA_WIDTHS = {
    "provincias": 2,
    "cantones": 5,
    "parroquias": 9,
    "zonas": 11,
    "infraestructuras": 15,
}

EVENT_LOOKUPS = (
    ("provincias", "provincia_id", "provincia"),
    ("cantones", "canton_id", "canton"),
    ("parroquias", "parroquia_id", "parroquia"),
    ("infraestructuras", "infraestructura_id", "infraestructura"),
    ("afectacion_variables", "afectacion_variable_id", "afectacion_variable"),
    ("evento_tipos", "evento_tipo_id", "evento_tipo"),
    ("evento_subtipos", "evento_subtipo_id", "evento_subtipo"),
    ("evento_causas", "evento_causa_id", "evento_causa"),
    ("evento_origenes", "evento_origen_id", "evento_origen"),
    (
        "evento_atencion_estados",
        "evento_atencion_estado_id",
        "evento_atencion_estado",
    ),
)

AFFECTATION_SUMMARY_COLUMNS = (
    (
        "personas_fallecidas",
        "Personas Fallecidas",
        ("persona", "fallecid"),
    ),
    (
        "personas_heridas",
        "Personas Heridas",
        ("persona", "herid"),
    ),
    (
        "personas_afectadas",
        "Personas Afectadas",
        ("persona", "afectad"),
    ),
    (
        "familias_afectadas",
        "Familias afectadas",
        ("familia", "afectad"),
    ),
    (
        "viviendas_afectadas",
        "Viviendas Afectadas",
        ("vivienda", "afectad"),
    ),
    (
        "viviendas_destruidas",
        "Viviendas Destruidas",
        ("vivienda", "destruid"),
    ),
    (
        "recintos_electorales_afectados",
        "Recintos electorales Afectados",
        ("recinto", "afectad"),
    ),
    (
        "recintos_electorales_destruidos",
        "Recintos electorales Destruidos",
        ("recinto", "destruid"),
    ),
    (
        "bien_publico_afectado",
        "Bien publico afectado",
        ("bien", "public", "afectad"),
    ),
    (
        "bien_publico_destruido",
        "Bien publico destruido",
        ("bien", "public", "destruid"),
    ),
    (
        "bien_privado_afectado",
        "Bien privado afectado",
        ("bien", "privad", "afectad"),
    ),
    (
        "bien_privado_destruido",
        "Bien privado destruido",
        ("bien", "privad", "destruid"),
    ),
    (
        "puentes_afectados",
        "Puentes Afectados",
        ("puente", "afectad"),
    ),
    (
        "puentes_destruidos",
        "Puentes Destruidos",
        ("puente", "destruid"),
    ),
    (
        "vias_primer_orden",
        "Vias de primer orden (m)",
        ("via", "primer"),
    ),
    (
        "vias_segundo_orden",
        "Vias de segundo orden (m)",
        ("via", "segund"),
    ),
    (
        "vias_tercer_orden",
        "Vias de tercer orden (m)",
        ("via", "tercer"),
    ),
    (
        "metros_lineales_vias_afectadas",
        "Metros lineales de vias Afectadas",
        ("metro", "lineal", "via", "afectad"),
    ),
    (
        "hectareas_cultivos_afectados",
        "Ha Cultivos afectados",
        ("cultivo", "afectad"),
    ),
    (
        "hectareas_cultivos_perdidos",
        "Ha Cultivos perdidos",
        ("cultivo", "perdid"),
    ),
    (
        "animales_afectados",
        "Animales afectados",
        ("animal", "afectad"),
    ),
    (
        "animales_muertos",
        "Animales muertos",
        ("animal", "muert"),
    ),
)

# Orden funcional de las variables que se presentan como columnas en la
# matriz de afectaciones. Los alias admiten las variantes singular/plural que
# existen actualmente en los catalogos.
AFFECTATION_MATRIX_ORDER = (
    (
        "recinto afectado",
        "recintos afectados",
        "recinto electoral afectado",
        "recintos electorales afectados",
    ),
    (
        "recinto destruido",
        "recintos destruidos",
        "recinto electoral destruido",
        "recintos electorales destruidos",
    ),
    ("personas fallecidas",),
    ("personas heridas",),
    ("personas evacuadas",),
    (
        "personas afectadas directamente",
        "personas afectadas directamente incluir heridos",
    ),
    ("familias afectadas",),
    ("personas afectadas indirectamente",),
    ("viviendas afectadas",),
    ("viviendas destruidas",),
    ("centros de salud afectados",),
    ("centros de salud destruidos",),
    ("bien publico afectado",),
    ("bien publico destruido",),
    ("bien privado afectado",),
    ("bien privado destruido",),
    ("puentes afectados",),
    ("puentes destruidos",),
    ("metros lineales de vias afectadas",),
    ("ha cultivos afectados", "hectareas de cultivos afectados"),
    ("ha cultivos perdidos", "hectareas de cultivos perdidos"),
    (
        "ha de cobertura vegetal quemada",
        "ha de cobertura vegetal quemada incluir cultivos",
        "hectareas de cobertura vegetal quemada",
    ),
    ("animales afectados",),
    ("animales muertos",),
)


def _table_cache() -> dict[str, Table]:
    return current_app.extensions.setdefault("reflected_tables", {})


def _get_table(table_name: str) -> Table:
    cache = _table_cache()
    if table_name not in cache:
        cache[table_name] = Table(
            table_name,
            db.metadata,
            autoload_with=db.engine,
            extend_existing=True,
        )
    return cache[table_name]


def _get_first_existing_table(*table_names: str) -> Table | None:
    inspector = inspect(db.engine)
    for table_name in table_names:
        if inspector.has_table(table_name):
            return _get_table(table_name)
    return None


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _row_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {key: _json_value(value) for key, value in row.items()}


def _date_and_time_values(
    value: Any, *, basic_date: bool = False
) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, datetime):
        date_value = value.strftime("%Y%m%d") if basic_date else value.date().isoformat()
        return date_value, value.timetz().isoformat()
    if isinstance(value, date):
        date_value = value.strftime("%Y%m%d") if basic_date else value.isoformat()
        return date_value, None

    parsed_value = datetime.fromisoformat(str(value))
    date_value = (
        parsed_value.strftime("%Y%m%d")
        if basic_date
        else parsed_value.date().isoformat()
    )
    return date_value, parsed_value.timetz().isoformat()


def _coordinate_value(latitude: Any, longitude: Any) -> str | None:
    if latitude is None or longitude is None:
        return None

    def coordinate_component(value: Any) -> str:
        if isinstance(value, Decimal):
            return format(value, "f").rstrip("0").rstrip(".") or "0"
        return str(value)

    return f"{coordinate_component(latitude)},{coordinate_component(longitude)}"


def _event_row_for_looker_studio(row: dict[str, Any]) -> dict[str, Any]:
    event_date, event_time = _date_and_time_values(
        row.get("evento_fecha"), basic_date=True
    )
    end_date, end_time = _date_and_time_values(
        row.pop("fecha_fin_evento", None), basic_date=True
    )
    coordinate = _coordinate_value(row.pop("latitud", None), row.pop("longitud", None))

    row["evento_fecha"] = event_date
    row["hora_evento"] = event_time
    row["fecha_fin_evento"] = end_date
    row["hora_fin_evento"] = end_time
    row["coordenada"] = coordinate
    return _row_to_dict(row)


def _affectation_row_for_looker_studio(row: dict[str, Any]) -> dict[str, Any]:
    creation_date, creation_time = _date_and_time_values(
        row.get("creacion"), basic_date=True
    )
    row["creacion"] = creation_date
    row["hora_creacion"] = creation_time
    return _row_to_dict(row)


def _affectation_column_for_looker_studio(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    without_parentheses = ascii_text.replace("(", "").replace(")", "")
    return re.sub(r"\s+", "_", without_parentheses.strip())


def _summary_number(value: Any) -> int | float:
    if value is None:
        return 0
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _normalize_summary_text(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()


def _affectation_matrix_sort_key(
    variable_name: Any,
    variable_id: Any,
) -> tuple[int, int]:
    normalized_name = _normalize_summary_text(variable_name)
    for position, aliases in enumerate(AFFECTATION_MATRIX_ORDER):
        if normalized_name in aliases:
            return position, int(variable_id or 0)
    return len(AFFECTATION_MATRIX_ORDER), int(variable_id or 0)


def _affectation_summary_key(variable_name: Any) -> str | None:
    normalized_name = _normalize_summary_text(variable_name)
    for key, _label, tokens in AFFECTATION_SUMMARY_COLUMNS:
        if all(token in normalized_name for token in tokens):
            return key
    return None


def _missing_columns(table: Table, *column_names: str) -> list[str]:
    return [column_name for column_name in column_names if column_name not in table.c]


def _integer_query_arg(name: str) -> tuple[int | None, Any]:
    raw_value = request.args.get(name)
    if raw_value is None:
        return None, None
    try:
        return int(raw_value), None
    except (TypeError, ValueError):
        return None, (jsonify(error=f"{name} debe ser entero"), 400)


def _date_query_arg(name: str, *, end_of_day: bool = False) -> tuple[datetime | None, Any]:
    raw_value = request.args.get(name)
    if raw_value is None:
        return None, None
    try:
        if "T" in raw_value or " " in raw_value:
            return _parse_datetime(raw_value), None
        parsed_date = _parse_date(raw_value)
        boundary = datetime.max.time() if end_of_day else datetime.min.time()
        return datetime.combine(parsed_date, boundary), None
    except (TypeError, ValueError):
        return None, (jsonify(error=f"{name} debe ser fecha ISO 8601"), 400)


def _affectation_variable_scope_filters(
    variables: Table,
    *,
    coe_id: int,
    mesa_grupo_id: int,
) -> tuple[list[Any], dict[str, list[str]]]:
    requested_columns = []
    if coe_id != 0:
        requested_columns.append("coe_id")
    if mesa_grupo_id != 0:
        requested_columns.append("mesa_grupo_id")

    if not requested_columns:
        return [], {}

    missing_on_variables = _missing_columns(variables, *requested_columns)
    if not missing_on_variables:
        filters = []
        if coe_id != 0:
            filters.append(variables.c.coe_id == coe_id)
        if mesa_grupo_id != 0:
            filters.append(variables.c.mesa_grupo_id == mesa_grupo_id)
        return filters, {}

    if set(missing_on_variables) != set(requested_columns):
        return [], {"afectacion_variables": missing_on_variables}

    mesas = _get_first_existing_table("mesas")
    if mesas is None:
        return [], {
            "afectacion_variables": missing_on_variables,
            "mesas": ["Tabla no encontrada"],
        }

    missing_on_mesas = _missing_columns(mesas, *requested_columns)
    if missing_on_mesas:
        return [], {"mesas": missing_on_mesas}

    mesa_filters = []
    if coe_id != 0:
        mesa_filters.append(mesas.c.coe_id == coe_id)
    if mesa_grupo_id != 0:
        mesa_filters.append(mesas.c.mesa_grupo_id == mesa_grupo_id)

    return [select(mesas.c.id).where(*mesa_filters).exists()], {}


def _writable_columns(table: Table) -> set[str]:
    columns = set()
    for column in table.columns:
        if column.primary_key or column.name in AUDIT_COLUMNS:
            continue
        columns.add(column.name)
    return columns


def _required_columns(table: Table) -> set[str]:
    required = set()
    for column in table.columns:
        if column.primary_key or column.nullable or column.name in AUDIT_COLUMNS:
            continue
        if column.default is not None or column.server_default is not None:
            continue
        required.add(column.name)
    return required


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    raise ValueError("debe ser fecha/hora ISO 8601")


def _parse_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("debe ser fecha ISO 8601")


def _coerce_value(column, value: Any) -> Any:
    if value is None:
        return None

    column_type = column.type
    try:
        if isinstance(column_type, Integer):
            if isinstance(value, bool):
                raise ValueError
            return int(value)
        if isinstance(column_type, Numeric):
            return Decimal(str(value))
        if isinstance(column_type, DateTime):
            return _parse_datetime(value)
        if isinstance(column_type, Date):
            return _parse_date(value)
        if isinstance(column_type, Time):
            if hasattr(value, "isoformat"):
                return value
            if isinstance(value, str):
                return datetime.strptime(value, "%H:%M:%S").time()
            raise ValueError
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{column.name}: tipo invalido") from error

    return value


def _normalize_dpa(table: Table, data: dict[str, Any]) -> str | None:
    width = DPA_WIDTHS.get(table.name)
    if width is None or "dpa" not in data or data["dpa"] is None:
        return None

    code = str(data["dpa"]).strip()
    if not code.isdigit() or len(code) > width:
        return f"Debe ser numerico y tener hasta {width} digitos"
    data["dpa"] = code.zfill(width)
    return None


def _load_payload(table: Table, *, partial: bool) -> tuple[dict[str, Any] | None, Any]:
    if not request.is_json:
        return None, (jsonify(error="Content-Type debe ser application/json"), 415)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, (jsonify(error="El cuerpo debe ser un objeto JSON"), 400)

    writable = _writable_columns(table)
    unknown = sorted(set(payload) - writable)
    if unknown:
        return None, (
            jsonify(
                error="Error de validacion",
                detalles={field: ["Campo no permitido"] for field in unknown},
            ),
            400,
        )
    if partial and not payload:
        return None, (jsonify(error="Debe enviar al menos un campo"), 400)

    missing = sorted(_required_columns(table) - set(payload)) if not partial else []
    if missing:
        return None, (
            jsonify(
                error="Error de validacion",
                detalles={field: ["Campo requerido"] for field in missing},
            ),
            400,
        )

    data = {}
    errors = {}
    for field, value in payload.items():
        column = table.c[field]
        if value is None and not column.nullable:
            errors[field] = ["No puede ser nulo"]
            continue
        try:
            data[field] = _coerce_value(column, value)
        except ValueError as error:
            errors[field] = [str(error)]

    if errors:
        return None, (jsonify(error="Error de validacion", detalles=errors), 400)

    dpa_error = _normalize_dpa(table, data)
    if dpa_error:
        return None, (
            jsonify(error="Error de validacion", detalles={"dpa": [dpa_error]}),
            400,
        )
    return data, None


def _with_audit_fields(data: dict[str, Any], table: Table, *, creating: bool) -> dict[str, Any]:
    values = dict(data)
    if table.name in DPA_WIDTHS and "id" in table.c and "dpa" in values:
        values["id"] = int(values["dpa"])
    username = getattr(g.current_user, "usuario", None)
    now = utc_now()
    if creating:
        if "creador" in table.c:
            values["creador"] = username
        if "creacion" in table.c:
            values["creacion"] = now
    if "modificador" in table.c:
        values["modificador"] = username
    if "modificacion" in table.c:
        values["modificacion"] = now
    return values


def _is_admin_user() -> bool:
    username = str(getattr(g.current_user, "usuario", "") or "").strip().casefold()
    return username in ADMIN_USER_ALIASES


def _admin_managed_resource_error(table_name: str):
    """Protege los catalogos administrables aunque se invoque la API directamente."""
    if table_name not in ADMIN_MANAGED_TABLES or _is_admin_user():
        return None

    return jsonify(error="Solo el usuario administrador puede modificar este catalogo"), 403


def _validate_dpa_hierarchy(table: Table, data: dict[str, Any]):
    if table.name not in DPA_TABLES:
        return None

    dpa = str(data.get("dpa", ""))
    expected_width = DPA_WIDTHS[table.name]
    if len(dpa) != expected_width:
        return jsonify(error=f"El codigo DPA debe tener {expected_width} digitos"), 400

    parent_specs = {
        "cantones": ("provincias", "provincia_id"),
        "parroquias": ("cantones", "canton_id"),
        "zonas": ("parroquias", "parroquia_id"),
    }
    parent_spec = parent_specs.get(table.name)
    if parent_spec is None:
        return None

    parent_table_name, parent_field = parent_spec
    parent_table = _get_table(parent_table_name)
    parent_id = data.get(parent_field)
    parent = db.session.execute(
        select(parent_table).where(parent_table.c.id == parent_id)
    ).mappings().first()
    if parent is None:
        return jsonify(error="El registro DPA padre seleccionado no existe"), 400
    if not dpa.startswith(str(parent["dpa"])):
        return jsonify(error="El codigo DPA no corresponde al registro padre seleccionado"), 400

    if table.name in {"parroquias", "zonas"} and parent.get("provincia_id") != data.get("provincia_id"):
        return jsonify(error="La provincia no corresponde a la jerarquia seleccionada"), 400
    if table.name == "zonas" and parent.get("canton_id") != data.get("canton_id"):
        return jsonify(error="El canton no corresponde a la jerarquia seleccionada"), 400
    return None


def _handle_integrity_error() -> tuple[Any, int]:
    db.session.rollback()
    return jsonify(error="No se pudo completar la operacion: datos relacionados o duplicados"), 409


def _make_list(table_name: str, label: str):
    @jwt_required
    def list_items():
        table = _get_table(table_name)
        statement = select(table)
        if table_name == "emergencias":
            statement = statement.where(
                table.c.activo == true(),
                table.c.fecha_inicio <= func.now(),
                or_(
                    table.c.fecha_fin.is_(None),
                    table.c.fecha_fin >= func.now(),
                ),
            )
        elif (
            table_name in {"infraestructuras", "afectacion_variable_registros"}
            and "activo" in table.c
        ):
            statement = statement.where(table.c.activo == true())
        elif table_name in DPA_TABLES and "activo" in table.c:
            include_inactive = request.args.get("incluir_inactivos", "").strip().lower() in {
                "1",
                "true",
                "si",
            }
            if include_inactive and not _is_admin_user():
                return jsonify(error="Solo el usuario administrador puede consultar registros inactivos"), 403
            if not include_inactive:
                statement = statement.where(table.c.activo == true())
        filter_name = {"provincias": "provincia_id"}.get(table_name)
        if filter_name is not None:
            item_id, error_response = _integer_query_arg(filter_name)
            if error_response is not None:
                return error_response
            if item_id is not None:
                statement = statement.where(table.c.id == item_id)
        order_column = table.c.id if "id" in table.c else next(iter(table.c))
        rows = db.session.execute(statement.order_by(order_column)).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    parameters_doc = ""
    filter_name = {"provincias": "provincia_id"}.get(table_name)
    if filter_name is not None:
        parameters_doc = """    parameters:
      - in: query
        name: {filter_name}
        type: integer
        required: false
        description: Identificador para filtrar el listado
""".format(filter_name=filter_name)

    response_description = (
        "Lista de emergencias activas y vigentes"
        if table_name == "emergencias"
        else "Lista de registros"
    )
    list_items.__name__ = f"list_{table_name}"
    list_items.__doc__ = f"""Listar {label}
    ---
    tags: [{label}]
    security:
      - Bearer: []
{parameters_doc}    responses:
      200:
        description: {response_description}
    """
    return list_items


def _make_list_all_emergencies():
    @jwt_required
    def list_all_emergencies():
        table = _get_table("emergencias")
        order_column = table.c.id if "id" in table.c else next(iter(table.c))
        rows = db.session.execute(
            select(table).order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_all_emergencies.__name__ = "list_all_emergencies"
    list_all_emergencies.__doc__ = """Listar todas las emergencias sin filtro de vigencia
    ---
    tags: [Emergencias]
    security:
      - Bearer: []
    responses:
      200:
        description: Lista completa de emergencias
      401:
        description: Token ausente o invalido
    """
    return list_all_emergencies


def list_affectation_records_for_looker_studio():
    records = _get_table("afectacion_variable_registros")
    variables = _get_table("afectacion_variables")
    missing_columns = {
        "afectacion_variable_registros": _missing_columns(
            records, "evento_id", "creacion", "afectacion_variable_id"
        ),
        "afectacion_variables": _missing_columns(variables, "id", "nombre"),
    }
    missing_columns = {
        table_name: columns
        for table_name, columns in missing_columns.items()
        if columns
    }
    if missing_columns:
        current_app.logger.error(
            "No se puede generar el reporte de afectaciones para Looker Studio. "
            "Columnas faltantes: %s",
            missing_columns,
        )
        return jsonify(error="Fuente de datos no disponible"), 503

    order_column = records.c.id if "id" in records.c else next(iter(records.c))
    statement = (
        select(records)
        .outerjoin(
            variables,
            records.c.afectacion_variable_id == variables.c.id,
        )
        .add_columns(
            variables.c.nombre.label("afectacion_variable_nombre")
        )
        .order_by(order_column)
    )
    if "activo" in records.c:
        statement = statement.where(records.c.activo == true())
    rows = db.session.execute(statement).mappings().all()
    return jsonify([_affectation_row_for_looker_studio(dict(row)) for row in rows])


def _select_events_with_relations():
    events = _get_table("eventos")
    statement = select(events)
    if "activo" in events.c:
        statement = statement.where(events.c.activo == true())
    inspector = inspect(db.engine)

    for table_name, foreign_key_name, response_prefix in EVENT_LOOKUPS:
        if foreign_key_name not in events.c or not inspector.has_table(table_name):
            continue
        related_table = _get_table(table_name).alias(response_prefix)
        if "id" not in related_table.c or "nombre" not in related_table.c:
            continue
        statement = statement.outerjoin(
            related_table, events.c[foreign_key_name] == related_table.c.id
        ).add_columns(
            related_table.c.nombre.label(f"{response_prefix}_nombre")
        )
        if "descripcion" in related_table.c:
            statement = statement.add_columns(
                related_table.c.descripcion.label(f"{response_prefix}_descripcion")
            )

    return events, statement


def _looker_event_rows_from_stored_procedure(
    provincia_id: int | None,
) -> list[dict[str, Any]]:
    db.session.execute(
        text("CALL sp_validar_looker_eventos_afectaciones(:provincia_id)"),
        {"provincia_id": provincia_id},
    )
    rows = db.session.execute(
        text("SELECT * FROM tmp_looker_eventos_afectaciones ORDER BY id")
    ).mappings().all()

    event_columns = set(_get_table("eventos").c.keys()) | {
        "provincia_nombre",
        "canton_nombre",
        "parroquia_nombre",
        "infraestructura_nombre",
        "recinto_nombre",
        "evento_atencion_estado_nombre",
        "evento_tipo_nombre",
    }
    formatted_rows = []
    related_names_by_id = {
        "provincia_id": ("provincia_nombre",),
        "canton_id": ("canton_nombre",),
        "parroquia_id": ("parroquia_nombre",),
        "infraestructura_id": (
            "infraestructura_nombre",
            "recinto_nombre",
        ),
        "evento_atencion_estado_id": (
            "evento_atencion_estado_nombre",
        ),
        "evento_tipo_id": ("evento_tipo_nombre",),
    }
    related_name_columns = {
        column_name
        for column_names in related_names_by_id.values()
        for column_name in column_names
    }
    for stored_row in rows:
        row = dict(stored_row)
        affectation_columns = [
            column_name
            for column_name in row
            if column_name not in event_columns
        ]
        row["fecha_fin_evento"] = (
            row.get("modificacion")
            if row.get("evento_atencion_estado_id") == 3
            else None
        )
        formatted_row = _event_row_for_looker_studio(row)
        ordered_row = {"id": formatted_row["id"]}
        for column_name, value in formatted_row.items():
            if (
                column_name == "id"
                or column_name in affectation_columns
                or column_name in related_name_columns
            ):
                continue
            ordered_row[column_name] = value
            for related_name in related_names_by_id.get(column_name, ()):
                ordered_row[related_name] = formatted_row.get(related_name)
        ordered_row.update(
            (column_name, formatted_row[column_name])
            for column_name in affectation_columns
        )
        formatted_rows.append(ordered_row)

    return formatted_rows


def list_events_for_looker_studio():
    provincia_id, error_response = _integer_query_arg("provincia_id")
    if error_response is not None:
        return error_response

    if db.engine.dialect.name == "postgresql":
        try:
            event_rows = _looker_event_rows_from_stored_procedure(provincia_id)
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception(
                "No se pudo ejecutar el procedimiento de eventos para Looker Studio"
            )
            return jsonify(error="Fuente de datos no disponible"), 503
        return current_app.response_class(
            current_app.json.dumps(event_rows, sort_keys=False),
            mimetype=current_app.json.mimetype,
        )

    # SQLite no soporta procedimientos almacenados. Esta rama existe para la
    # suite automatizada; PostgreSQL siempre usa el SP anterior.
    events, statement = _select_events_with_relations()
    affectation_records = _get_table("afectacion_variable_registros")
    affectation_variables = _get_table("afectacion_variables")
    required_columns = _missing_columns(
        events,
        "id",
        "evento_atencion_estado_id",
        "evento_fecha",
        "latitud",
        "longitud",
        "modificacion",
    )
    affectation_required_columns = {
        "afectacion_variable_registros": _missing_columns(
            affectation_records,
            "evento_id",
            "afectacion_variable_id",
            "cantidad",
        ),
        "afectacion_variables": _missing_columns(
            affectation_variables,
            "id",
            "nombre",
        ),
    }
    affectation_required_columns = {
        table_name: columns
        for table_name, columns in affectation_required_columns.items()
        if columns
    }
    if required_columns or affectation_required_columns:
        current_app.logger.error(
            "No se puede generar el reporte de eventos para Looker Studio. "
            "Columnas faltantes en eventos: %s. "
            "Columnas faltantes en afectaciones: %s",
            required_columns,
            affectation_required_columns,
        )
        return jsonify(error="Fuente de datos no disponible"), 503

    if provincia_id is not None:
        provincia_column = events.c.get("provincia_id")
        if provincia_column is None:
            current_app.logger.error("eventos no tiene la columna provincia_id")
            return jsonify(error="Fuente de datos no disponible"), 503
        statement = statement.where(provincia_column == provincia_id)

    close_date = case(
        (
            events.c.evento_atencion_estado_id == 3,
            events.c.modificacion,
        ),
        else_=None,
    ).label("fecha_fin_evento")
    order_column = events.c.id if "id" in events.c else next(iter(events.c))
    rows = db.session.execute(
        statement.add_columns(close_date).order_by(order_column)
    ).mappings().all()
    event_rows = [_event_row_for_looker_studio(dict(row)) for row in rows]

    affectation_variables_rows = db.session.execute(
        select(
            affectation_variables.c.id,
            affectation_variables.c.nombre,
        ).order_by(affectation_variables.c.id)
    ).mappings().all()
    affectation_columns = {
        variable["id"]: _affectation_column_for_looker_studio(
            variable["nombre"]
        )
        for variable in affectation_variables_rows
    }

    affectations_by_event: dict[Any, dict[str, int | float]] = {}
    event_ids = [event["id"] for event in event_rows]
    if event_ids:
        affectation_statement = (
            select(
                affectation_records.c.evento_id,
                affectation_records.c.afectacion_variable_id,
                func.sum(affectation_records.c.cantidad).label("cantidad"),
            )
            .where(affectation_records.c.evento_id.in_(event_ids))
            .group_by(
                affectation_records.c.evento_id,
                affectation_records.c.afectacion_variable_id,
            )
        )
        if "activo" in affectation_records.c:
            affectation_statement = affectation_statement.where(
                affectation_records.c.activo == true()
            )
        affectation_rows = db.session.execute(affectation_statement).mappings().all()
        for affectation_row in affectation_rows:
            column_name = affectation_columns.get(
                affectation_row["afectacion_variable_id"]
            )
            if column_name is None:
                continue
            event_affectations = affectations_by_event.setdefault(
                affectation_row["evento_id"], {}
            )
            event_affectations[column_name] = (
                event_affectations.get(column_name, 0)
                + _summary_number(affectation_row["cantidad"])
            )

    ordered_event_rows = []
    for event in event_rows:
        event_affectations = affectations_by_event.get(event["id"], {})
        ordered_event = {"id": event["id"]}
        ordered_event.update(
            (field_name, value)
            for field_name, value in event.items()
            if field_name != "id"
        )
        for column_name in affectation_columns.values():
            quantity = event_affectations.get(column_name, 0)
            ordered_event[column_name] = quantity
        ordered_event_rows.append(ordered_event)

    return current_app.response_class(
        current_app.json.dumps(ordered_event_rows, sort_keys=False),
        mimetype=current_app.json.mimetype,
    )


def _make_list_events_with_relations():
    @jwt_required
    def list_events_with_relations():
        events, statement = _select_events_with_relations()
        provincia_id, error_response = _integer_query_arg("provincia_id")
        if error_response is not None:
            return error_response
        if provincia_id is not None:
            provincia_column = events.c.get("provincia_id")
            if provincia_column is None:
                current_app.logger.error("eventos no tiene la columna provincia_id")
                return jsonify(error="La tabla eventos no tiene la columna provincia_id"), 500
            statement = statement.where(provincia_column == provincia_id)
        order_column = events.c.id if "id" in events.c else next(iter(events.c))
        rows = db.session.execute(statement.order_by(order_column)).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_events_with_relations.__name__ = "list_events_with_relations"
    list_events_with_relations.__doc__ = """Listar eventos con datos relacionados
    ---
    tags: [Eventos]
    security:
      - Bearer: []
    parameters:
      - in: query
        name: provincia_id
        type: integer
        required: false
        description: Identificador de la provincia para filtrar el listado
    responses:
      200:
        description: Eventos con IDs, nombres y descripciones de sus catálogos relacionados
    """
    return list_events_with_relations


def _make_list_events_by_province():
    @jwt_required
    def list_events_by_province(provincia_id: int):
        events, statement = _select_events_with_relations()
        provincia_column = events.c.get("provincia_id")
        if provincia_column is None:
            current_app.logger.error("eventos no tiene la columna provincia_id")
            return jsonify(error="La tabla eventos no tiene la columna provincia_id"), 500

        order_column = events.c.id if "id" in events.c else next(iter(events.c))
        rows = db.session.execute(
            statement.where(provincia_column == provincia_id).order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_events_by_province.__name__ = "list_events_by_province"
    list_events_by_province.__doc__ = """Listar eventos por provincia
    ---
    tags: [Eventos]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: provincia_id
        type: integer
        required: true
        description: Identificador de la provincia
    responses:
      200:
        description: Eventos de la provincia con datos relacionados
      401:
        description: Token ausente o invalido
    """
    return list_events_by_province


def _make_list_events_by_province_and_user():
    @jwt_required
    def list_events_by_province_and_user(provincia_id: int, usuario: str):
        events, statement = _select_events_with_relations()
        provincia_column = events.c.get("provincia_id")
        creator_column = events.c.get("creador")
        missing_columns = [
            column_name
            for column_name, column in (
                ("provincia_id", provincia_column),
                ("creador", creator_column),
            )
            if column is None
        ]
        if missing_columns:
            current_app.logger.error(
                "eventos no tiene las columnas requeridas: %s",
                ", ".join(missing_columns),
            )
            return jsonify(
                error=(
                    "La tabla eventos no tiene las columnas requeridas: "
                    + ", ".join(missing_columns)
                )
            ), 500

        order_column = events.c.id if "id" in events.c else next(iter(events.c))
        rows = db.session.execute(
            statement.where(
                provincia_column == provincia_id,
                creator_column == usuario,
            ).order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_events_by_province_and_user.__name__ = (
        "list_events_by_province_and_user"
    )
    list_events_by_province_and_user.__doc__ = """Listar eventos por provincia y usuario creador
    ---
    tags: [Eventos]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: provincia_id
        type: integer
        required: true
        description: Identificador de la provincia
      - in: path
        name: usuario
        type: string
        required: true
        description: Nombre del usuario creador
    responses:
      200:
        description: Eventos creados por el usuario en la provincia indicada
      401:
        description: Token ausente o invalido
    """
    return list_events_by_province_and_user


def _make_list_provinces_by_id():
    @jwt_required
    def list_provinces_by_id(provincia_id: int):
        table = _get_table("provincias")
        provincia_column = table.c.get("id")
        if provincia_column is None:
            current_app.logger.error("provincias no tiene la columna id")
            return jsonify(error="La tabla provincias no tiene la columna id"), 500

        order_column = table.c.id if "id" in table.c else next(iter(table.c))
        rows = db.session.execute(
            select(table)
            .where(provincia_column == provincia_id)
            .order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_provinces_by_id.__name__ = "list_provinces_by_id"
    list_provinces_by_id.__doc__ = """Listar provincias por provincia_id
    ---
    tags: [Provincias]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: provincia_id
        type: integer
        required: true
        description: Identificador de la provincia
    responses:
      200:
        description: Lista con la provincia solicitada
      401:
        description: Token ausente o invalido
    """
    return list_provinces_by_id


def _make_list_current_emergencies_by_user():
    @jwt_required
    def list_current_emergencies_by_user(usuario: str):
        users = _get_table("usuarios")
        assignments = _get_table("usuario_perfil_coe_dpa_mesa")
        emergencies = _get_table("emergencias")

        scope = case(
            (
                and_(
                    assignments.c.provincia_id == 0,
                    assignments.c.canton_id == 0,
                ),
                "NACIONAL",
            ),
            (assignments.c.canton_id == 0, "PROVINCIAL"),
            else_="CANTONAL",
        ).label("ambito")

        statement = (
            select(
                emergencies.c.id.label("emergencia_id"),
                emergencies.c.nombre.label("emergencia"),
                users.c.usuario,
                users.c.descripcion,
                emergencies.c.dashboard,
                scope,
            )
            .select_from(
                users.outerjoin(
                    assignments,
                    assignments.c.usuario_id == users.c.id,
                ).join(emergencies, emergencies.c.id != 0)
            )
            .where(
                users.c.usuario == usuario,
                emergencies.c.activo == true(),
                emergencies.c.fecha_inicio <= func.now(),
                or_(
                    emergencies.c.fecha_fin.is_(None),
                    emergencies.c.fecha_fin >= func.now(),
                ),
            )
            .distinct()
            .order_by(emergencies.c.nombre, users.c.descripcion)
        )
        rows = db.session.execute(statement).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_current_emergencies_by_user.__name__ = (
        "list_current_emergencies_by_user"
    )
    list_current_emergencies_by_user.__doc__ = """Listar emergencias vigentes por usuario
    ---
    tags: [Emergencias]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: usuario
        type: string
        required: true
        description: Nombre de usuario
    responses:
      200:
        description: Emergencias activas y vigentes disponibles para el usuario
      401:
        description: Token ausente o invalido
    """
    return list_current_emergencies_by_user


def _make_list_event_affectations_summary_by_province():
    @jwt_required
    def list_event_affectations_summary_by_province():
        """Resumen de eventos y afectaciones por provincia
        ---
        tags: [Eventos]
        security:
          - Bearer: []
        parameters:
          - in: query
            name: emergencia_id
            type: integer
            required: false
            description: Identificador de emergencia para filtrar el resumen
          - in: query
            name: provincia_id
            type: integer
            required: false
            description: Identificador de provincia para devolver solo esa provincia
          - in: query
            name: canton_id
            type: integer
            required: false
            description: Identificador de canton para filtrar eventos y afectaciones
          - in: query
            name: fecha_inicio
            type: string
            format: date
            required: false
            description: Fecha inicial del evento en formato YYYY-MM-DD
          - in: query
            name: fecha_fin
            type: string
            format: date
            required: false
            description: Fecha final del evento en formato YYYY-MM-DD
        responses:
          200:
            description: Conteo de eventos y afectaciones agrupadas por provincia
          401:
            description: Token ausente o invalido
        """
        emergencia_id, error_response = _integer_query_arg("emergencia_id")
        if error_response is not None:
            return error_response

        provincia_id, error_response = _integer_query_arg("provincia_id")
        if error_response is not None:
            return error_response

        canton_id, error_response = _integer_query_arg("canton_id")
        if error_response is not None:
            return error_response

        fecha_inicio, error_response = _date_query_arg("fecha_inicio")
        if error_response is not None:
            return error_response

        fecha_fin, error_response = _date_query_arg("fecha_fin", end_of_day=True)
        if error_response is not None:
            return error_response

        provinces = _get_table("provincias")
        events = _get_table("eventos")
        variables = _get_first_existing_table("afectacion_variables")
        if variables is None:
            return jsonify(
                error="Esquema incompleto",
                detalles={"afectacion_variables": ["Tabla no encontrada"]},
            ), 500

        required = {
            "provincias": _missing_columns(provinces, "id", "nombre"),
            "eventos": _missing_columns(
                events, "id", "provincia_id", "afectacion_variable_id"
            ),
            "afectacion_variables": _missing_columns(variables, "id", "nombre"),
        }
        if emergencia_id is not None:
            required["eventos"].extend(_missing_columns(events, "emergencia_id"))
        if canton_id is not None:
            required["eventos"].extend(_missing_columns(events, "canton_id"))
        event_date_column = events.c.get("evento_fecha")
        if (fecha_inicio is not None or fecha_fin is not None) and event_date_column is None:
            required["eventos"].append("evento_fecha")

        missing = {
            table_name: columns
            for table_name, columns in required.items()
            if columns
        }
        if missing:
            return jsonify(error="Esquema incompleto", detalles=missing), 500

        event_join_conditions = [events.c.provincia_id == provinces.c.id]
        event_filters = []
        if "activo" in events.c:
            event_filters.append(events.c.activo == true())
        if emergencia_id is not None:
            event_filters.append(events.c.emergencia_id == emergencia_id)
        if provincia_id is not None:
            event_filters.append(events.c.provincia_id == provincia_id)
        if canton_id is not None:
            event_filters.append(events.c.canton_id == canton_id)
        if fecha_inicio is not None and event_date_column is not None:
            event_filters.append(event_date_column >= fecha_inicio)
        if fecha_fin is not None and event_date_column is not None:
            event_filters.append(event_date_column <= fecha_fin)
        event_join_conditions.extend(event_filters)

        event_count_statement = (
            select(
                provinces.c.id.label("provincia_id"),
                provinces.c.nombre.label("provincia"),
                db.func.count(events.c.id).label("evento"),
            )
            .select_from(provinces.outerjoin(events, and_(*event_join_conditions)))
            .group_by(provinces.c.id, provinces.c.nombre)
            .order_by(provinces.c.nombre)
        )
        if provincia_id is not None:
            event_count_statement = event_count_statement.where(
                provinces.c.id == provincia_id
            )

        event_counts = db.session.execute(event_count_statement).mappings().all()

        summary_by_province = {}
        for row in event_counts:
            summary = {
                "provincia_id": row["provincia_id"],
                "provincia": row["provincia"],
                "evento": _summary_number(row["evento"]),
            }
            for key, _label, _tokens in AFFECTATION_SUMMARY_COLUMNS:
                summary[key] = 0
            summary_by_province[row["provincia_id"]] = summary

        if variables is not None:
            affectation_totals = db.session.execute(
                select(
                    events.c.provincia_id.label("provincia_id"),
                    variables.c.nombre.label("variable_nombre"),
                    db.func.count(events.c.id).label("total"),
                )
                .select_from(
                    events.join(
                        variables,
                        events.c.afectacion_variable_id == variables.c.id,
                    )
                )
                .where(*event_filters)
                .group_by(events.c.provincia_id, variables.c.nombre)
            ).mappings().all()

            for row in affectation_totals:
                summary = summary_by_province.get(row["provincia_id"])
                if summary is None:
                    continue
                key = _affectation_summary_key(row["variable_nombre"])
                if key is not None:
                    summary[key] += _summary_number(row["total"])

        return jsonify(list(summary_by_province.values()))

    list_event_affectations_summary_by_province.__name__ = (
        "list_event_affectations_summary_by_province"
    )
    return list_event_affectations_summary_by_province


def _make_get_event_with_relations():
    @jwt_required
    def get_event_with_relations(item_id: int):
        events, statement = _select_events_with_relations()
        row = db.session.execute(
            statement.where(events.c.id == item_id)
        ).mappings().first()
        if row is None:
            return jsonify(error="Registro no encontrado"), 404
        return jsonify(_row_to_dict(dict(row)))

    get_event_with_relations.__name__ = "get_event_with_relations"
    get_event_with_relations.__doc__ = """Obtener un evento con datos relacionados
    ---
    tags: [Eventos]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: item_id
        type: integer
        required: true
    responses:
      200:
        description: Evento con IDs, nombres y descripciones de sus catálogos relacionados
      404:
        description: Evento no encontrado
    """
    return get_event_with_relations


def _make_list_by_foreign_key(
    table_name: str,
    label: str,
    foreign_key_column_name: str,
    path_parameter_name: str,
    parent_label: str,
):
    @jwt_required
    def list_items_by_parent(**path_parameters):
        """Listar registros relacionados
        ---
        tags: [Ubicacion geografica]
        security:
          - Bearer: []
        parameters:
          - in: path
            name: parent_id
            type: integer
            required: true
            description: Identificador del registro padre
        responses:
          200:
            description: Lista de registros relacionados
          401:
            description: Token ausente o invalido
        """
        table = _get_table(table_name)
        foreign_key_column = table.c.get(foreign_key_column_name)
        if foreign_key_column is None:
            current_app.logger.error(
                "%s no tiene la columna %s", table_name, foreign_key_column_name
            )
            return jsonify(
                error=f"La tabla {table_name} no tiene la columna {foreign_key_column_name}"
            ), 500

        parent_id = path_parameters[path_parameter_name]
        order_column = table.c.id if "id" in table.c else next(iter(table.c))
        conditions = [foreign_key_column == parent_id]
        if "activo" in table.c:
            conditions.append(table.c.activo == true())
        rows = db.session.execute(
            select(table).where(*conditions).order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_items_by_parent.__name__ = (
        f"list_{table_name}_by_{foreign_key_column_name}"
    )
    list_items_by_parent.__doc__ = (
        f"Listar {label} por {parent_label}\n"
        "---\n"
        "tags: [Ubicacion geografica]\n"
        "security:\n"
        "  - Bearer: []\n"
        "parameters:\n"
        "  - in: path\n"
        f"    name: {path_parameter_name}\n"
        "    type: integer\n"
        "    required: true\n"
        f"    description: Identificador de {parent_label}\n"
        "responses:\n"
        "  200:\n"
        f"    description: Lista de {label} relacionadas\n"
    )
    return list_items_by_parent


def _make_list_event_subtypes_by_type():
    @jwt_required
    def list_event_subtypes_by_type(tipo_evento_id: int):
        """Listar subtipos por tipo de evento
        ---
        tags: [Subtipos de evento]
        security:
          - Bearer: []
        parameters:
          - in: path
            name: tipo_evento_id
            type: integer
            required: true
            description: Identificador del tipo de evento seleccionado
        responses:
          200:
            description: Subtipos asociados al tipo de evento
          401:
            description: Token ausente o invalido
        """
        table = _get_table("evento_subtipos")

        # La base vigente usa evento_tipo_id. Se acepta tipo_evento_id para
        # mantener compatibilidad con esquemas que nombran la FK al revés.
        foreign_key_column = next(
            (
                table.c[column_name]
                for column_name in ("evento_tipo_id", "tipo_evento_id")
                if column_name in table.c
            ),
            None,
        )
        if foreign_key_column is None:
            current_app.logger.error(
                "evento_subtipos no tiene una FK de tipo de evento",
                extra={"columns": list(table.c.keys())},
            )
            return jsonify(error="La tabla evento_subtipos no tiene la columna de tipo de evento"), 500

        order_column = table.c.id if "id" in table.c else next(iter(table.c))
        rows = db.session.execute(
            select(table)
            .where(foreign_key_column == tipo_evento_id)
            .order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_event_subtypes_by_type.__name__ = "list_event_subtypes_by_type"
    return list_event_subtypes_by_type


def _make_list_event_types_by_institution():
    @jwt_required
    def list_event_types_by_institution(institucion_id: int):
        """Listar tipos de evento por institucion
        ---
        tags: [Tipos de evento]
        security:
          - Bearer: []
        parameters:
          - in: path
            name: institucion_id
            type: integer
            required: true
            description: Identificador de la institucion
        responses:
          200:
            description: Tipos de evento asociados a la institucion
          401:
            description: Token ausente o invalido
        """
        table = _get_table("evento_tipos")
        institution_column = table.c.get("institucion_id")
        if institution_column is None:
            current_app.logger.error(
                "evento_tipos no tiene la columna institucion_id",
                extra={"columns": list(table.c.keys())},
            )
            return jsonify(
                error="La tabla evento_tipos no tiene la columna institucion_id"
            ), 500

        order_column = table.c.id if "id" in table.c else next(iter(table.c))
        include_inactive = request.args.get("incluir_inactivos", "").strip().lower() in {
            "1",
            "true",
            "si",
        }
        if include_inactive and not _is_admin_user():
            return jsonify(error="Solo el usuario administrador puede consultar tipos inactivos"), 403

        conditions = [institution_column == institucion_id]
        active_column = table.c.get("activo")
        if active_column is not None and not include_inactive:
            conditions.append(active_column == true())

        rows = db.session.execute(
            select(table).where(*conditions).order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_event_types_by_institution.__name__ = "list_event_types_by_institution"
    return list_event_types_by_institution


def _make_list_affectation_records_for_variables():
    @jwt_required
    def list_affectation_records_for_variables(
        emergencia_id: int,
        provincia_id: int,
        canton_id: int,
        coe_id: int,
        mesa_grupo_id: int,
    ):
        """Listar variables de afectacion para eventos
        ---
        tags: [Afectaciones]
        security:
          - Bearer: []
        parameters:
          - in: path
            name: emergencia_id
            type: integer
            required: true
          - in: path
            name: provincia_id
            type: integer
            required: true
          - in: path
            name: canton_id
            type: integer
            required: true
          - in: path
            name: coe_id
            type: integer
            required: true
          - in: path
            name: mesa_grupo_id
            type: integer
            required: true
        responses:
          200:
            description: Variables con registro de afectacion existente o valores iniciales
          401:
            description: Token ausente o invalido
        """
        events = _get_table("eventos")
        parishes = _get_table("parroquias")
        event_types = _get_table("evento_tipos")
        event_subtypes = _get_table("evento_subtipos")
        variables = _get_table("afectacion_variables")
        records = _get_first_existing_table(
            "afectaciones_variable_registros",
            "afectacion_variable_registros",
            "afectaciones_registros",
        )
        if records is None:
            return jsonify(
                error="Esquema incompleto",
                detalles={
                    "afectaciones_variable_registros": [
                        "Tabla no encontrada",
                    ],
                },
            ), 500

        variable_scope_filters, variable_scope_missing = (
            _affectation_variable_scope_filters(
                variables,
                coe_id=coe_id,
                mesa_grupo_id=mesa_grupo_id,
            )
        )

        required = {
            "eventos": _missing_columns(
                events,
                "id",
                "emergencia_id",
                "provincia_id",
                "canton_id",
                "parroquia_id",
                "sector",
                "evento_tipo_id",
                "evento_subtipo_id",
            ),
            "parroquias": _missing_columns(parishes, "id", "nombre"),
            "evento_tipos": _missing_columns(event_types, "id", "nombre"),
            "evento_subtipos": _missing_columns(event_subtypes, "id", "nombre"),
            "afectacion_variables": _missing_columns(
                variables,
                "id",
                "nombre",
                "requiere_gis",
            ),
            records.name: _missing_columns(
                records,
                "id",
                "evento_id",
                "afectacion_variable_id",
                "cantidad",
                "costo",
            ),
        }
        missing = {
            table_name: columns
            for table_name, columns in required.items()
            if columns
        }
        for table_name, columns in variable_scope_missing.items():
            missing.setdefault(table_name, []).extend(columns)
        if missing:
            return jsonify(error="Esquema incompleto", detalles=missing), 500

        event_name = (
            event_types.c.nombre
            + literal("/")
            + event_subtypes.c.nombre
        ).label("evento_nombre")
        filters = [
            events.c.emergencia_id == emergencia_id,
            events.c.provincia_id == provincia_id,
            events.c.canton_id == canton_id,
        ]
        if "activo" in events.c:
            filters.append(events.c.activo == true())
        filters.extend(variable_scope_filters)

        statement = (
            select(
                variables.c.id.label("afectacion_variable_id"),
                db.func.coalesce(records.c.cantidad, 0).label("cantidad"),
                db.func.coalesce(records.c.costo, 0).label("costo"),
                events.c.id.label("evento_id"),
                event_name,
                events.c.sector.label("evento_sector"),
                records.c.id.label("id"),
                events.c.parroquia_id.label("parroquia_id"),
                parishes.c.nombre.label("parroquia_nombre"),
                variables.c.requiere_gis.label("requiere_gis"),
                variables.c.nombre.label("variable_nombre"),
            )
            .select_from(
                events.join(parishes, events.c.parroquia_id == parishes.c.id)
                .join(event_types, events.c.evento_tipo_id == event_types.c.id)
                .join(
                    event_subtypes,
                    events.c.evento_subtipo_id == event_subtypes.c.id,
                )
                .join(variables, true())
                .outerjoin(
                    records,
                    and_(
                        records.c.evento_id == events.c.id,
                        records.c.afectacion_variable_id == variables.c.id,
                        *(
                            (records.c.activo == true(),)
                            if "activo" in records.c
                            else ()
                        ),
                    ),
                )
            )
            .where(*filters)
            .order_by(events.c.id, variables.c.id)
        )
        rows = db.session.execute(statement).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_affectation_records_for_variables.__name__ = (
        "list_affectation_records_for_variables"
    )
    return list_affectation_records_for_variables


def _make_list_affectation_variables_by_group_and_coe():
    @jwt_required
    def list_affectation_variables_by_group_and_coe(
        mesa_grupo_id: int,
        coe_id: int,
    ):
        """Listar variables de afectacion por mesa/grupo y COE
        ---
        tags: [Afectaciones]
        security:
          - Bearer: []
        parameters:
          - in: path
            name: mesa_grupo_id
            type: integer
            required: true
          - in: path
            name: coe_id
            type: integer
            required: true
        responses:
          200:
            description: Variables de afectacion configuradas
          401:
            description: Token ausente o invalido
        """
        table = _get_table("afectacion_variables")
        filters, missing = _affectation_variable_scope_filters(
            table,
            coe_id=coe_id,
            mesa_grupo_id=mesa_grupo_id,
        )
        if missing:
            return jsonify(
                error="Esquema incompleto",
                detalles=missing,
            ), 500

        order_column = table.c.id if "id" in table.c else next(iter(table.c))

        statement = select(table)
        if filters:
            statement = statement.where(*filters)

        rows = db.session.execute(
            statement.order_by(order_column)
        ).mappings().all()
        items = [_row_to_dict(dict(row)) for row in rows]
        items.sort(
            key=lambda item: _affectation_matrix_sort_key(
                item.get("nombre"),
                item.get("id"),
            )
        )
        return jsonify(items)

    list_affectation_variables_by_group_and_coe.__name__ = (
        "list_affectation_variables_by_group_and_coe"
    )
    return list_affectation_variables_by_group_and_coe


def _make_list_affectation_records_by_event():
    @jwt_required
    def list_affectation_records_by_event(evento_id: int):
        """Listar registros de variable de afectacion por evento adverso
        ---
        tags: [Registros de variable de afectacion]
        security:
          - Bearer: []
        parameters:
          - in: path
            name: evento_id
            type: integer
            required: true
            description: ID del evento adverso seleccionado
        responses:
          200:
            description: Registros de variable de afectacion del evento adverso
          401:
            description: Token ausente o invalido
        """
        table = _get_table("afectacion_variable_registros")
        event_column = table.c.get("evento_id")
        if event_column is None:
            current_app.logger.error(
                "afectacion_variable_registros no tiene la columna evento_id",
                extra={"columns": list(table.c.keys())},
            )
            return jsonify(
                error="La tabla afectacion_variable_registros no tiene la columna evento_id"
            ), 500

        order_column = table.c.id if "id" in table.c else next(iter(table.c))
        filters = [event_column == evento_id]
        if "activo" in table.c:
            filters.append(table.c.activo == true())
        rows = db.session.execute(
            select(table).where(*filters).order_by(order_column)
        ).mappings().all()
        return jsonify([_row_to_dict(dict(row)) for row in rows])

    list_affectation_records_by_event.__name__ = (
        "list_affectation_records_by_event"
    )
    return list_affectation_records_by_event


def _request_schema_doc(table_name: str, *, partial: bool) -> str:
    if table_name == "emergencias":
        required = "" if partial else """          required:
            - nombre
"""
        return f"""          type: object
{required}          properties:
            nombre:
              type: string
              example: Proceso Electoral 2027
            antecedentes:
              type: string
            situacion_actual:
              type: string
            nivel_afectacion_id:
              type: integer
            nivel_alerta_id:
              type: integer
            fecha_inicio:
              type: string
              format: date-time
            fecha_fin:
              type: string
              format: date-time
            etapa_id:
              type: integer
            provincias_impactadas:
              type: integer
              default: 0
            cantones_impactados:
              type: integer
              default: 0
            parroquias_impactadas:
              type: integer
              default: 0
            eventos_adversos:
              type: integer
              default: 0
            declaratorias_emergencia:
              type: integer
              default: 0
            declaratorias_desastre:
              type: integer
              default: 0
            declaratorias_catastrofe:
              type: integer
              default: 0
            costo_estimado_danos:
              type: number
              format: double
            activo:
              type: boolean
              default: true
            evento_tipo_id:
              type: integer
            dashboard:
              type: string
            logo:
              type: string
              maxLength: 100
          example:
            nombre: Proceso Electoral 2027
            antecedentes: Antecedentes de la emergencia
            situacion_actual: En seguimiento
            fecha_inicio: "2026-10-15T08:30:00"
            provincias_impactadas: 0
            logo: emergencia-2027.png
            activo: true"""

    if table_name == "eventos":
        required = "" if partial else """          required:
            - emergencia_id
            - provincia_id
            - canton_id
            - parroquia_id
            - sector
            - evento_tipo_id
            - evento_causa_id
"""
        return f"""          type: object
{required}          properties:
            emergencia_id:
              type: integer
              example: 8
            provincia_id:
              type: integer
              example: 13
            canton_id:
              type: integer
              example: 1308
            parroquia_id:
              type: integer
              example: 130801
            infraestructura_id:
              type: integer
              format: int64
              example: 130801000100001
              description: ID de infraestructura afectada. Use 0 si no aplica.
            afectacion_variable_id:
              type: integer
              example: 2
              description: ID de variable de afectacion. Use 0 si no aplica.
            sector:
              type: string
              maxLength: 1000
              example: Norte
            evento_fecha:
              type: string
              format: date-time
              example: "2026-09-23T10:30:00-05:00"
            longitud:
              type: number
              format: double
              example: -79.889054321123
            latitud:
              type: number
              format: double
              example: -2.189412345678
            evento_tipo_id:
              type: integer
              example: 1
            evento_subtipo_id:
              type: integer
              example: 4
            evento_causa_id:
              type: integer
              example: 3
            evento_origen_id:
              type: integer
              nullable: true
              example: 2
            evento_atencion_estado_id:
              type: integer
              nullable: true
              example: 1
            alto_impacto:
              type: boolean
              example: false
            descripcion:
              type: string
              maxLength: 5000
              example: Desbordamiento reportado por la comunidad.
            situacion:
              type: string
              maxLength: 12000
              example: Se registra afectacion en viviendas cercanas al cauce.
            activo:
              type: boolean
              example: true
            evento_id_redm:
              type: integer
              example: 0
          example:
            emergencia_id: 8
            provincia_id: 13
            canton_id: 1308
            parroquia_id: 130801
            infraestructura_id: 130801000100001
            afectacion_variable_id: 2
            sector: Norte
            evento_fecha: "2026-09-23T10:30:00-05:00"
            longitud: -79.889054321123
            latitud: -2.189412345678
            evento_tipo_id: 1
            evento_subtipo_id: 4
            evento_causa_id: 3
            evento_origen_id: null
            evento_atencion_estado_id: 1
            alto_impacto: false
            descripcion: Desbordamiento reportado por la comunidad.
            situacion: Se registra afectacion en viviendas cercanas al cauce.
            activo: true
            evento_id_redm: 0"""

    if table_name == "afectacion_variable_registros":
        required = "" if partial else """          required:
            - emergencia_id
            - provincia_id
            - canton_id
            - parroquia_id
            - evento_id
            - afectacion_variable_id
            - cantidad
            - costo
"""
        return f"""          type: object
{required}          properties:
            emergencia_id:
              type: integer
              example: 8
            provincia_id:
              type: integer
              example: 13
            canton_id:
              type: integer
              example: 1308
            parroquia_id:
              type: integer
              example: 130801
            evento_id:
              type: integer
              example: 6962
            afectacion_variable_id:
              type: integer
              example: 2
            cantidad:
              type: integer
              example: 5
            costo:
              type: integer
              example: 100
            activo:
              type: boolean
              example: true
            evento_id_redm:
              type: integer
              example: 0
            afectacion_id_redm:
              type: integer
              example: 0
          example:
            emergencia_id: 8
            provincia_id: 13
            canton_id: 1308
            parroquia_id: 130801
            evento_id: 6962
            afectacion_variable_id: 2
            cantidad: 5
            costo: 100
            activo: true
            evento_id_redm: 0
            afectacion_id_redm: 0"""

    if table_name == "afectacion_variable_registro_detalles":
        required = "" if partial else """          required:
            - afectacion_variable_registro_id
            - infraestructura_id
            - costo
"""
        return f"""          type: object
{required}          properties:
            afectacion_variable_registro_id:
              type: integer
              example: 1
              description: ID del registro principal de variable de afectacion
            infraestructura_id:
              type: integer
              format: int64
              example: 170600030011402
              description: ID de la infraestructura afectada
            costo:
              type: integer
              example: 50
              description: Costo asociado a la infraestructura
            activo:
              type: boolean
              example: true
          example:
            afectacion_variable_registro_id: 1
            infraestructura_id: 170600030011402
            costo: 50
            activo: true"""

    return "          type: object"


def _make_create(table_name: str, label: str):
    @jwt_required
    def create_item():
        authorization_error = _admin_managed_resource_error(table_name)
        if authorization_error:
            return authorization_error

        table = _get_table(table_name)
        data, error = _load_payload(table, partial=False)
        if error:
            return error

        hierarchy_error = _validate_dpa_hierarchy(table, data)
        if hierarchy_error:
            return hierarchy_error

        values = _with_audit_fields(data, table, creating=True)
        try:
            row = db.session.execute(table.insert().values(**values).returning(table)).mappings().one()
            db.session.commit()
        except IntegrityError:
            return _handle_integrity_error()
        except SQLAlchemyError:
            db.session.rollback()
            raise

        return jsonify(_row_to_dict(dict(row))), 201

    create_item.__name__ = f"create_{table_name}"
    schema_doc = _request_schema_doc(table_name, partial=False)
    create_item.__doc__ = f"""Crear {label}
    ---
    tags: [{label}]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
{schema_doc}
    responses:
      201:
        description: Registro creado
      400:
        description: Datos invalidos
      409:
        description: Datos duplicados o relacionados invalidos
    """
    return create_item


def _make_get(table_name: str, label: str):
    @jwt_required
    def get_item(item_id: int):
        table = _get_table(table_name)
        row = db.session.execute(select(table).where(table.c.id == item_id)).mappings().first()
        if row is None:
            return jsonify(error="Registro no encontrado"), 404
        return jsonify(_row_to_dict(dict(row)))

    get_item.__name__ = f"get_{table_name}"
    get_item.__doc__ = f"""Obtener {label}
    ---
    tags: [{label}]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: item_id
        type: integer
        required: true
    responses:
      200:
        description: Registro encontrado
      404:
        description: Registro no encontrado
    """
    return get_item


def _make_update(table_name: str, label: str):
    @jwt_required
    def update_item(item_id: int):
        authorization_error = _admin_managed_resource_error(table_name)
        if authorization_error:
            return authorization_error

        table = _get_table(table_name)
        exists = db.session.execute(select(table.c.id).where(table.c.id == item_id)).first()
        if exists is None:
            return jsonify(error="Registro no encontrado"), 404

        data, error = _load_payload(table, partial=True)
        if error:
            return error

        values = _with_audit_fields(data, table, creating=False)
        try:
            row = db.session.execute(
                table.update().where(table.c.id == item_id).values(**values).returning(table)
            ).mappings().one()
            db.session.commit()
        except IntegrityError:
            return _handle_integrity_error()
        except SQLAlchemyError:
            db.session.rollback()
            raise

        return jsonify(_row_to_dict(dict(row)))

    update_item.__name__ = f"update_{table_name}"
    schema_doc = _request_schema_doc(table_name, partial=True)
    update_item.__doc__ = f"""Actualizar {label}
    ---
    tags: [{label}]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: item_id
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
{schema_doc}
    responses:
      200:
        description: Registro actualizado
      404:
        description: Registro no encontrado
    """
    return update_item


def _make_delete(table_name: str, label: str):
    @jwt_required
    def delete_item(item_id: int):
        authorization_error = _admin_managed_resource_error(table_name)
        if authorization_error:
            return authorization_error

        table = _get_table(table_name)
        exists = db.session.execute(select(table.c.id).where(table.c.id == item_id)).first()
        if exists is None:
            return jsonify(error="Registro no encontrado"), 404

        try:
            db.session.execute(table.delete().where(table.c.id == item_id))
            db.session.commit()
        except IntegrityError:
            return _handle_integrity_error()
        except SQLAlchemyError:
            db.session.rollback()
            raise

        return "", 204

    delete_item.__name__ = f"delete_{table_name}"
    delete_item.__doc__ = f"""Eliminar {label}
    ---
    tags: [{label}]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: item_id
        type: integer
        required: true
    responses:
      204:
        description: Registro eliminado
      404:
        description: Registro no encontrado
      409:
        description: Registro en uso
    """
    return delete_item


for slug, table_name, label in RESOURCES:
    generic_resources_bp.add_url_rule(
        f"/{slug}",
        endpoint=f"{table_name}_list",
        view_func=(
            _make_list_events_with_relations()
            if table_name == "eventos"
            else _make_list(table_name, label)
        ),
        methods=["GET"],
    )
    generic_resources_bp.add_url_rule(
        f"/{slug}",
        endpoint=f"{table_name}_create",
        view_func=_make_create(table_name, label),
        methods=["POST"],
    )
    if table_name == "provincias":
        generic_resources_bp.add_url_rule(
            f"/{slug}/provincia/<int:provincia_id>",
            endpoint="provincias_by_provincia",
            view_func=_make_list_provinces_by_id(),
            methods=["GET"],
        )
    if table_name == "eventos":
        generic_resources_bp.add_url_rule(
            f"/{slug}/provincia/<int:provincia_id>",
            endpoint="eventos_by_provincia",
            view_func=_make_list_events_by_province(),
            methods=["GET"],
        )
        generic_resources_bp.add_url_rule(
            f"/{slug}/provincia/<int:provincia_id>/usuario/<string:usuario>",
            endpoint="eventos_by_provincia_and_usuario",
            view_func=_make_list_events_by_province_and_user(),
            methods=["GET"],
        )
        generic_resources_bp.add_url_rule(
            f"/{slug}/afectaciones/provincias",
            endpoint="eventos_afectaciones_by_provincia",
            view_func=_make_list_event_affectations_summary_by_province(),
            methods=["GET"],
        )
    generic_resources_bp.add_url_rule(
        f"/{slug}/<int:item_id>",
        endpoint=f"{table_name}_get",
        view_func=(
            _make_get_event_with_relations()
            if table_name == "eventos"
            else _make_get(table_name, label)
        ),
        methods=["GET"],
    )
    generic_resources_bp.add_url_rule(
        f"/{slug}/<int:item_id>",
        endpoint=f"{table_name}_update",
        view_func=_make_update(table_name, label),
        methods=["PATCH", "PUT"],
    )
    generic_resources_bp.add_url_rule(
        f"/{slug}/<int:item_id>",
        endpoint=f"{table_name}_delete",
        view_func=_make_delete(table_name, label),
        methods=["DELETE"],
    )

generic_resources_bp.add_url_rule(
    "/emergencias/todas",
    endpoint="emergencias_todas",
    view_func=_make_list_all_emergencies(),
    methods=["GET"],
)

generic_resources_bp.add_url_rule(
    "/emergencias/usuario/<string:usuario>",
    endpoint="emergencias_vigentes_by_usuario",
    view_func=_make_list_current_emergencies_by_user(),
    methods=["GET"],
)

generic_resources_bp.add_url_rule(
    "/evento-subtipos/tipo-evento/<int:tipo_evento_id>",
    endpoint="evento_subtipos_by_tipo_evento",
    view_func=_make_list_event_subtypes_by_type(),
    methods=["GET"],
)

generic_resources_bp.add_url_rule(
    "/evento-tipos/institucion/<int:institucion_id>",
    endpoint="evento_tipos_by_institucion",
    view_func=_make_list_event_types_by_institution(),
    methods=["GET"],
)

generic_resources_bp.add_url_rule(
    "/afectacion-variable-registros/evento/<int:evento_id>",
    endpoint="afectacion_variable_registros_by_evento",
    view_func=_make_list_affectation_records_by_event(),
    methods=["GET"],
)

generic_resources_bp.add_url_rule(
    (
        "/afectaciones_registros/eventos/emergencia/<int:emergencia_id>"
        "/provincia/<int:provincia_id>/canton/<int:canton_id>"
        "/coe/<int:coe_id>/mesa_grupo/<int:mesa_grupo_id>/"
    ),
    endpoint="afectaciones_registros_eventos",
    view_func=_make_list_affectation_records_for_variables(),
    methods=["GET"],
    strict_slashes=False,
)

generic_resources_bp.add_url_rule(
    "/mesa_grupo/<int:mesa_grupo_id>/afectacion_varibles/coe/<int:coe_id>",
    endpoint="afectacion_variables_by_mesa_grupo_coe",
    view_func=_make_list_affectation_variables_by_group_and_coe(),
    methods=["GET"],
    strict_slashes=False,
)

generic_resources_bp.add_url_rule(
    "/cantones/provincia/<int:provincia_id>",
    endpoint="cantones_by_provincia",
    view_func=_make_list_by_foreign_key(
        "cantones", "Cantones", "provincia_id", "provincia_id", "provincia"
    ),
    methods=["GET"],
)
generic_resources_bp.add_url_rule(
    "/parroquias/canton/<int:canton_id>",
    endpoint="parroquias_by_canton",
    view_func=_make_list_by_foreign_key(
        "parroquias", "Parroquias", "canton_id", "canton_id", "canton"
    ),
    methods=["GET"],
)
generic_resources_bp.add_url_rule(
    "/zonas/parroquia/<int:parroquia_id>",
    endpoint="zonas_by_parroquia",
    view_func=_make_list_by_foreign_key(
        "zonas", "Zonas", "parroquia_id", "parroquia_id", "parroquia"
    ),
    methods=["GET"],
)
