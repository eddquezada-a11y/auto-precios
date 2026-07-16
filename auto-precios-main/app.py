from __future__ import annotations

from dataclasses import replace
from datetime import datetime, date

import pandas as pd
import streamlit as st

from config.constants import (
    ACERO_CARBON_CATEGORIES,
    ACERO_PARAM_COL_TO_CATEGORY,
    APP_DESCRIPTION,
    APP_TITLE,
    CANONICAL_BRANCHES,
    DISPLAY_DATE_FORMAT,
)
from models.schemas import AceroManualInputs, UploadedTemplateRef, ValidationMessage
from services.acero_carbon import categorias_usadas_por_sucursal
from services.exporters import (
    build_branch_artifacts,
    build_global_txt,
    build_global_variaciones_excel,
    build_zip_for_artifacts,
)
from services.normalizers import infer_branch_from_filename
from services.parser import parse_master_data, parse_template_data
from services.pricing import run_branch_pricing
from services.validators import (
    validate_branch_warehouses,
    validate_manual_params,
    validate_master_workbook,
    validate_tc,
    validate_template_workbook,
    validate_unique_branch_assignments,
)

st.set_page_config(page_title=APP_TITLE, layout="wide")


@st.cache_data(show_spinner=False)
def cached_validate_master(file_bytes: bytes, file_name: str):
    return validate_master_workbook(file_bytes, file_name)


@st.cache_data(show_spinner=False)
def cached_validate_template(file_bytes: bytes, file_name: str):
    return validate_template_workbook(file_bytes, file_name)


@st.cache_data(show_spinner=False)
def cached_parse_master(file_bytes: bytes):
    return parse_master_data(file_bytes)


@st.cache_data(show_spinner=False)
def cached_parse_template(file_bytes: bytes, file_name: str, branch: str):
    return parse_template_data(file_bytes, file_name, branch)


def render_messages(messages: list[ValidationMessage]) -> None:
    for msg in messages:
        if msg.level == "error":
            st.error(msg.message)
        elif msg.level == "warning":
            st.warning(msg.message)
        else:
            st.info(msg.message)


def build_template_refs(uploaded_files) -> list[UploadedTemplateRef]:
    refs: list[UploadedTemplateRef] = []
    for item in uploaded_files:
        file_bytes = item.getvalue()
        sheet_names, messages = cached_validate_template(file_bytes, item.name)
        valid = not any(m.level == "error" for m in messages)
        refs.append(
            UploadedTemplateRef(
                file_name=item.name,
                file_bytes=file_bytes,
                detected_branch=infer_branch_from_filename(item.name),
                valid=valid,
                messages=messages,
                sheet_names=sheet_names,
            )
        )
    return refs


def messages_to_df(messages: list[ValidationMessage]) -> pd.DataFrame:
    if not messages:
        return pd.DataFrame(columns=["Nivel", "Sucursal", "Archivo", "Mensaje"])
    return pd.DataFrame(
        [
            {
                "Nivel": m.level,
                "Sucursal": m.branch or "",
                "Archivo": m.file_name or "",
                "Mensaje": m.message,
            }
            for m in messages
        ]
    )


def _manual_state_key(branch: str, kind: str, category: str) -> str:
    return f"manual::{branch}::{kind}::{category}"


def get_manual_params_from_state(selected_branches: list[str]) -> dict[str, AceroManualInputs]:
    params_by_branch: dict[str, AceroManualInputs] = {}
    for branch in selected_branches:
        if branch == "Cedis":
            continue
        mercado = {
            category: float(st.session_state.get(_manual_state_key(branch, "mercado", category), 0.0) or 0.0)
            for category in ACERO_CARBON_CATEGORIES
        }
        reposicion = {
            category: float(st.session_state.get(_manual_state_key(branch, "reposicion", category), 0.0) or 0.0)
            for category in ACERO_CARBON_CATEGORIES
        }
        params_by_branch[branch] = AceroManualInputs(mercado=mercado, reposicion=reposicion)
    return params_by_branch


def _compute_real_cost_per_kg(branch_costos, branch_exist, acero_rows) -> dict[str, float | None]:
    """
    Calcula el costo x kg REAL por categoria leyendo la hoja Costos del maestro
    filtrado por sucursal. Para cada categoria, promedia val_acumulado / peso_total
    sobre los SKUs de esa categoria. Solo para referencia al usuario.
    """
    by_cat: dict[str, tuple[float, float]] = {c: (0.0, 0.0) for c in ACERO_CARBON_CATEGORIES}
    for row in acero_rows:
        sku = row.get("sku")
        if not sku:
            continue
        category = ACERO_PARAM_COL_TO_CATEGORY.get(row.get("param_col") or "")
        if not category:
            continue
        peso = 0.0
        try:
            peso = float(branch_exist.get(sku, {}).get("meta", {}).get("peso") or 0)
        except (TypeError, ValueError):
            peso = 0.0
        c = branch_costos.get(sku, {})
        qty = float(c.get("qty") or 0)
        val = float(c.get("val") or 0)
        if qty > 0 and peso > 0 and val > 0:
            v_ac, p_ac = by_cat[category]
            by_cat[category] = (v_ac + val, p_ac + qty * peso)
    out: dict[str, float | None] = {}
    for cat, (v_ac, p_ac) in by_cat.items():
        out[cat] = round(v_ac / p_ac, 4) if p_ac > 0 else None
    return out


def render_manual_params_inputs(
    selected_branches: list[str],
    contexto_por_sucursal: dict[str, dict] | None = None,
) -> None:
    """
    Captura los 8 valores de Acero al carbon por sucursal (mercado + reposicion x 4 cat).
    Si `contexto_por_sucursal` trae 'categorias_usadas' y 'costo_kg_real_por_categoria',
    se muestran al usuario como referencia y se marcan como obligatorios los campos
    de categorias que realmente usa esa sucursal.
    """
    non_cedis = [branch for branch in selected_branches if branch != "Cedis"]
    if not non_cedis:
        return

    st.subheader("Parámetros manuales — Acero al carbón")
    st.caption(
        "Se muestra el Costo x kg REAL calculado desde la plantilla (referencia). "
        "Captura los 8 valores por sucursal. El pricing usa 'Costo reposición Herinox'. "
        "'Costo x kg mercado' se guarda como referencia/auditoría en el archivo exportado."
    )

    for branch in non_cedis:
        ctx = (contexto_por_sucursal or {}).get(branch, {})
        categorias_usadas = ctx.get("categorias_usadas", set(ACERO_CARBON_CATEGORIES))
        costo_real = ctx.get("costo_kg_real_por_categoria", {})

        with st.expander(f"{branch}", expanded=bool(categorias_usadas)):
            if costo_real:
                ref_df = pd.DataFrame(
                    [
                        {
                            "Categoría": cat,
                            "Usada en esta sucursal": "Sí" if cat in categorias_usadas else "No",
                            "Costo x kg REAL (referencia)": costo_real.get(cat),
                        }
                        for cat in ACERO_CARBON_CATEGORIES
                    ]
                )
                st.dataframe(ref_df, use_container_width=True)
            col1, col2 = st.columns(2)
            with col1:
                st.markdown("**Costo x kg mercado** _(referencia / auditoría)_")
                for category in ACERO_CARBON_CATEGORIES:
                    label = f"{category}{' *' if category in categorias_usadas else ''}"
                    st.number_input(
                        label,
                        min_value=0.0, step=0.01, format="%.4f",
                        key=_manual_state_key(branch, "mercado", category),
                    )
            with col2:
                st.markdown("**Costo reposición Herinox** _(usado en pricing)_")
                for category in ACERO_CARBON_CATEGORIES:
                    label = f"{category}{' *' if category in categorias_usadas else ''}"
                    st.number_input(
                        label,
                        min_value=0.0, step=0.01, format="%.4f",
                        key=_manual_state_key(branch, "reposicion", category),
                    )
            if categorias_usadas:
                st.caption(f"Obligatorios (*): {', '.join(sorted(categorias_usadas))}")


def render_results():
    artifacts = st.session_state.get("artifacts", [])
    warnings = st.session_state.get("warnings", [])
    errors = st.session_state.get("errors", [])
    zip_payload = st.session_state.get("zip_payload")
    zip_name = st.session_state.get("zip_name")
    global_txt_name = st.session_state.get("global_txt_name")
    global_txt_payload = st.session_state.get("global_txt_payload")
    global_xlsx_name = st.session_state.get("global_xlsx_name")
    global_xlsx_payload = st.session_state.get("global_xlsx_payload")

    if not artifacts and not warnings and not errors:
        return

    st.subheader("Resultado del procesamiento")

    if artifacts:
        summary_df = pd.DataFrame(
            [
                {
                    "Sucursal": a.branch,
                    "Total": a.stats.get("total"),
                    "Con precio": a.stats.get("con_precio"),
                    "Variaciones": a.stats.get("variaciones"),
                    "Nuevos": a.stats.get("nuevos"),
                    "Perdidos": a.stats.get("perdidos"),
                    "Sin stock": a.stats.get("sin_stock"),
                    "Sin costo": a.stats.get("sin_costo"),
                    "Tipo de cambio": next((r["Valor"] for r in a.summary_rows if r["Métrica"] == "Tipo de Cambio"), None),
                }
                for a in artifacts
            ]
        )
        st.dataframe(summary_df, use_container_width=True)

    if warnings:
        st.markdown("**Advertencias**")
        st.dataframe(pd.DataFrame(warnings), use_container_width=True)

    if errors:
        st.markdown("**Errores**")
        st.dataframe(pd.DataFrame(errors), use_container_width=True)

    if zip_payload and zip_name:
        st.download_button(
            "Descargar todos los archivos en ZIP",
            data=zip_payload,
            file_name=zip_name,
            mime="application/zip",
            use_container_width=True,
        )

    # Descargas globales adicionales (aditivas).
    if global_txt_payload and global_txt_name:
        st.download_button(
            "Descargar TXT GLOBAL de variaciones",
            data=global_txt_payload,
            file_name=global_txt_name,
            mime="text/plain",
            key="dl_global_txt",
            use_container_width=True,
        )
    if global_xlsx_payload and global_xlsx_name:
        st.download_button(
            "Descargar Excel GLOBAL de variaciones",
            data=global_xlsx_payload,
            file_name=global_xlsx_name,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="dl_global_xlsx",
            use_container_width=True,
        )

    for artifact in artifacts:
        with st.expander(f"Descargas — {artifact.branch}", expanded=False):
            c1, c2, c3 = st.columns(3)
            with c1:
                st.download_button(
                    f"Lista Excel — {artifact.branch}",
                    data=artifact.lista_excel_bytes,
                    file_name=artifact.lista_excel_name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"dl_lista_{artifact.branch}",
                    use_container_width=True,
                )
            with c2:
                st.download_button(
                    f"Costos Excel — {artifact.branch}",
                    data=artifact.costos_excel_bytes,
                    file_name=artifact.costos_excel_name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"dl_costos_{artifact.branch}",
                    use_container_width=True,
                )
            with c3:
                st.download_button(
                    f"Variaciones TXT — {artifact.branch}",
                    data=artifact.txt_bytes,
                    file_name=artifact.txt_name,
                    mime="text/plain",
                    key=f"dl_txt_{artifact.branch}",
                    use_container_width=True,
                )
            st.dataframe(pd.DataFrame(artifact.summary_rows), use_container_width=True)


def main():
    st.title(APP_TITLE)
    st.write(APP_DESCRIPTION)
    st.caption(
        f"Fecha actual del sistema: {datetime.now().strftime(DISPLAY_DATE_FORMAT)}. "
        "La fecha que llevarán los archivos se elige en el panel lateral. "
        "Los archivos se procesan completamente en memoria."
    )

    with st.sidebar:
        st.header("Carga de archivos")
        master_file = st.file_uploader(
            "Archivo maestro SAP",
            type=["xlsx", "xlsm", "xltx", "xltm"],
            accept_multiple_files=False,
        )
        template_files = st.file_uploader(
            "Plantillas por sucursal",
            type=["xlsx", "xlsm", "xltx", "xltm"],
            accept_multiple_files=True,
        )
        st.divider()
        st.subheader("Fecha de los datos")
        fecha_datos = st.date_input(
            "Fecha de la extracción SAP",
            value=date.today(),
            format="DD/MM/YYYY",
            help=(
                "Fecha que se usará para nombrar y fechar los archivos. "
                "Si extrajiste los datos ayer y corres hoy, selecciona la fecha "
                "de la extracción para que coincida con los datos."
            ),
        )
        st.divider()
        st.subheader("Mantenimiento")
        if st.button(
            "🧹 Limpiar caché",
            use_container_width=True,
            help=(
                "Borra los datos en memoria de archivos procesados antes. "
                "Úsalo si cambiaste el archivo maestro o las plantillas y quieres "
                "asegurarte de que se procesen los archivos recién subidos."
            ),
        ):
            st.cache_data.clear()
            for _k in (
                "artifacts", "warnings", "errors",
                "zip_name", "zip_payload",
                "global_txt_name", "global_txt_payload",
                "global_xlsx_name", "global_xlsx_payload",
            ):
                st.session_state.pop(_k, None)
            st.success("Caché limpiado. Vuelve a subir/procesar los archivos.")
            st.rerun()

    master_messages: list[ValidationMessage] = []
    master_valid = False
    master_bytes = None
    if master_file:
        master_bytes = master_file.getvalue()
        _, master_messages = cached_validate_master(master_bytes, master_file.name)
        master_valid = not any(m.level == "error" for m in master_messages)

    st.subheader("Validación de archivos")
    if master_file:
        st.markdown(f"**Archivo maestro:** `{master_file.name}`")
        render_messages(master_messages)
    else:
        st.info("Carga el archivo maestro SAP para comenzar.")

    template_refs = build_template_refs(template_files or [])
    if template_refs:
        validation_rows = []
        for ref in template_refs:
            validation_rows.append(
                {
                    "Archivo": ref.file_name,
                    "Válido": "Sí" if ref.valid else "No",
                    "Sucursal detectada": ref.detected_branch or "",
                    "Hojas": ", ".join(ref.sheet_names),
                    "Mensajes": " | ".join(m.message for m in ref.messages) or "OK",
                }
            )
        st.dataframe(pd.DataFrame(validation_rows), use_container_width=True)
    else:
        st.info("Carga una o varias plantillas de sucursal.")

    if not master_valid or not template_refs:
        return

    # ── FASE 1: asignar sucursales y pre-parsear para detectar categorias usadas ──
    st.subheader("Asignación de sucursales")
    selected_template_refs: list[UploadedTemplateRef] = []
    for idx, ref in enumerate(template_refs):
        if not ref.valid:
            continue
        options = [""] + CANONICAL_BRANCHES
        default = ref.detected_branch if ref.detected_branch in CANONICAL_BRANCHES else ""
        selected = st.selectbox(
            f"Sucursal para {ref.file_name}",
            options=options,
            index=options.index(default),
            key=f"branch_select_{idx}_{ref.file_name}",
        )
        ref.selected_branch = selected or None
        if ref.selected_branch:
            selected_template_refs.append(ref)

    selected_branches = [ref.selected_branch for ref in selected_template_refs if ref.selected_branch]
    assignment_messages = validate_unique_branch_assignments(selected_branches)
    if assignment_messages:
        render_messages(assignment_messages)
        return
    if not selected_branches:
        return

    # Pre-parseo: maestro + plantillas + categorias usadas por sucursal + costo real/kg
    try:
        master_data = cached_parse_master(master_bytes or b"")
    except Exception as exc:
        st.error(f"No se pudo leer el archivo maestro: {exc}")
        return

    # Fail-closed: validar que cada sucursal tenga los almacenes correctos en el maestro
    wh_messages: list[ValidationMessage] = []
    for branch in selected_branches:
        wh_messages.extend(validate_branch_warehouses(master_data, branch))
    if any(m.level == "error" for m in wh_messages):
        st.subheader("Validación de almacenes por sucursal")
        render_messages(wh_messages)
        return

    contexto_por_sucursal: dict[str, dict] = {}
    from services.parser import consolidate_branch
    for ref in selected_template_refs:
        branch = ref.selected_branch
        try:
            tmpl = cached_parse_template(ref.file_bytes, ref.file_name, branch)
        except Exception as exc:
            st.error(f"No se pudo leer la plantilla de {branch}: {exc}")
            return
        wh_codes = master_data.almacenes.get(branch, [])
        bc, be, _ = consolidate_branch(branch, wh_codes, master_data.costos,
                                        master_data.existencias, master_data.listas)
        if branch == "Cedis":
            continue
        cat_usadas = categorias_usadas_por_sucursal(tmpl.acero_rows, be)
        costo_real = _compute_real_cost_per_kg(bc, be, tmpl.acero_rows)
        contexto_por_sucursal[branch] = {
            "categorias_usadas": cat_usadas,
            "costo_kg_real_por_categoria": costo_real,
        }

    # ── FASE 2: capturar parametros manuales y procesar ──
    with st.form("pricing_inputs_form"):
        render_manual_params_inputs(selected_branches, contexto_por_sucursal)
        process_clicked = st.form_submit_button(
            "Procesar listas", type="primary", use_container_width=True,
        )

    if not process_clicked:
        render_results()
        return

    manual_params_by_branch = get_manual_params_from_state(selected_branches)

    # Fail-closed: parametros manuales obligatorios por categoria efectivamente usada
    manual_messages: list[ValidationMessage] = []
    for branch in selected_branches:
        cat_usadas = contexto_por_sucursal.get(branch, {}).get("categorias_usadas")
        manual_messages.extend(validate_manual_params(
            branch, manual_params_by_branch.get(branch), categorias_usadas=cat_usadas,
        ))
    if any(m.level == "error" for m in manual_messages):
        st.subheader("Validación de parámetros manuales")
        render_messages(manual_messages)
        return
    if manual_messages:
        st.subheader("Avisos de parámetros manuales")
        render_messages(manual_messages)

    # ── Procesamiento ──
    # Fecha elegida por el usuario en el sidebar (no necesariamente hoy).
    # Permite correr hoy con datos extraídos otro día y que los archivos
    # queden fechados con la fecha real de los datos.
    fecha = datetime.combine(fecha_datos, datetime.min.time())
    st.subheader("Procesamiento")
    if fecha_datos != date.today():
        st.warning(
            f"Los archivos se generarán con fecha **{fecha.strftime(DISPLAY_DATE_FORMAT)}** "
            f"(distinta a hoy). Cambia la fecha en el panel lateral si no es correcta."
        )
    else:
        st.info(f"Los archivos se generarán con fecha **{fecha.strftime(DISPLAY_DATE_FORMAT)}**.")

    artifacts = []
    warnings_rows = []
    error_rows = []
    progress = st.progress(0)
    status = st.empty()

    total = len(selected_template_refs)
    for index, ref in enumerate(selected_template_refs, start=1):
        branch = ref.selected_branch or ""
        status.info(f"Procesando {branch} ({index}/{total})…")
        try:
            template_data = cached_parse_template(ref.file_bytes, ref.file_name, branch)
            tc_messages = validate_tc(template_data.tc, branch)
            if any(m.level == "error" for m in tc_messages):
                for m in tc_messages:
                    error_rows.append({"Nivel": m.level, "Sucursal": branch,
                                        "Archivo": ref.file_name, "Mensaje": m.message})
                progress.progress(index / total)
                continue
            warnings_rows.extend(messages_to_df(tc_messages).to_dict("records"))

            results, stats, branch_warnings, summary_rows, lookups, branch_costos, branch_exist, branch_lista = run_branch_pricing(
                master_data=master_data,
                template_data=template_data,
                manual_params=manual_params_by_branch.get(branch),
            )

            artifact = build_branch_artifacts(
                branch=branch,
                template_data=template_data,
                results=results,
                lookups=lookups,
                stats=stats,
                summary_rows=summary_rows,
                branch_costos=branch_costos,
                branch_exist=branch_exist,
                branch_lista=branch_lista,
                warnings=branch_warnings,
                fecha=fecha,
                manual_params=manual_params_by_branch.get(branch),
            )
            artifacts.append(artifact)
            warnings_rows.extend(
                {"Nivel": "warning", "Sucursal": branch, "Archivo": ref.file_name, "Mensaje": w}
                for w in branch_warnings
            )
        except Exception as exc:
            error_rows.append({"Nivel": "error", "Sucursal": branch,
                                "Archivo": ref.file_name, "Mensaje": str(exc)})
        progress.progress(index / total)

    zip_name = None
    zip_payload = None
    global_txt_name = None
    global_txt_payload = None
    global_xlsx_name = None
    global_xlsx_payload = None
    if artifacts:
        zip_name, zip_payload = build_zip_for_artifacts(artifacts, fecha)
        global_txt_name, global_txt_payload = build_global_txt(artifacts, fecha)
        global_xlsx_name, global_xlsx_payload = build_global_variaciones_excel(artifacts, fecha)

    st.session_state["artifacts"] = artifacts
    st.session_state["warnings"] = warnings_rows
    st.session_state["errors"] = error_rows
    st.session_state["zip_name"] = zip_name
    st.session_state["zip_payload"] = zip_payload
    st.session_state["global_txt_name"] = global_txt_name
    st.session_state["global_txt_payload"] = global_txt_payload
    st.session_state["global_xlsx_name"] = global_xlsx_name
    st.session_state["global_xlsx_payload"] = global_xlsx_payload

    status.success("Proceso terminado.")
    render_results()


if __name__ == "__main__":
    main()
