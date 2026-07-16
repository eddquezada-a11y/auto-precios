from services.parser import parse_costos_ws


class FakeWS:
    """Imita ws.iter_rows(min_row=2, values_only=True) con una lista de filas."""

    def __init__(self, rows):
        # rows representa filas a partir de la fila 2 (la cabecera real se descarta)
        self._rows = rows

    def iter_rows(self, min_row=1, values_only=False):
        # parse_costos_ws siempre pide min_row=2 → entregamos las filas tal cual.
        return iter(self._rows)


def _row(art=None, desc=None, wh=None, qty=None, val=None):
    """Construye una fila SAP con 11 columnas: A=art, B=desc, C=wh, J(9)=qty, K(10)=val."""
    return [art, desc, wh, None, None, None, None, None, None, qty, val]


def test_multi_block_distinct_data_no_se_suma():
    """Dos bloques DISTINTOS NO se suman: se conservan separados en _blocks_wh para
    que consolidate_branch elija el que coincide con existencia. El nivel raíz queda
    con el PRIMER bloque."""
    rows = [
        _row(art="SKU1", desc="X", qty=5, val=100),
        _row(wh="WH1", qty=5, val=100),
        _row(art="SKU1", desc="X", qty=3, val=60),
        _row(wh="WH2", qty=3, val=60),
    ]
    warnings = []
    data = parse_costos_ws(FakeWS(rows), warnings)

    # NO se suman: nivel raíz = primer bloque
    assert data["SKU1"]["WH1"]["qty"] == 5
    assert data["SKU1"]["_total"]["qty"] == 5
    assert len(data["SKU1"]["_blocks_wh"]) == 2
    assert data["SKU1"]["_blocks_wh"][0]["WH1"]["qty"] == 5
    assert data["SKU1"]["_blocks_wh"][1]["WH2"]["qty"] == 3
    assert any("múltiples bloques" in w or "multiples bloques" in w.lower() for w in warnings)
    assert not any("duplicados" in w.lower() for w in warnings)


def test_multi_block_identical_data_skips_duplicate():
    """Dos bloques con datos EXACTAMENTE iguales: contar solo el primero."""
    rows = [
        _row(art="TUBAI31640CC01220", desc="Tubo", qty=2, val=1709.12),
        _row(wh="LELEON", qty=2, val=1709.12),
        # Bloque duplicado de export (idéntico al anterior)
        _row(art="TUBAI31640CC01220", desc="Tubo", qty=2, val=1709.12),
        _row(wh="LELEON", qty=2, val=1709.12),
    ]
    warnings = []
    data = parse_costos_ws(FakeWS(rows), warnings)

    assert data["TUBAI31640CC01220"]["_total"]["qty"] == 2
    assert data["TUBAI31640CC01220"]["_total"]["val"] == 1709.12
    assert data["TUBAI31640CC01220"]["LELEON"]["qty"] == 2
    assert data["TUBAI31640CC01220"]["LELEON"]["val"] == 1709.12


def test_duplicate_block_emits_warning():
    """Cuando se omiten bloques duplicados se debe emitir un warning específico."""
    rows = [
        _row(art="SKU_DUP", desc="X", qty=10, val=500),
        _row(wh="WH1", qty=10, val=500),
        _row(art="SKU_DUP", desc="X", qty=10, val=500),  # duplicado
        _row(wh="WH1", qty=10, val=500),                 # también ignorada
    ]
    warnings = []
    data = parse_costos_ws(FakeWS(rows), warnings)

    assert data["SKU_DUP"]["_total"]["qty"] == 10
    assert data["SKU_DUP"]["_total"]["val"] == 500
    assert data["SKU_DUP"]["WH1"]["qty"] == 10
    assert any("duplicados" in w.lower() and "SKU_DUP" in w for w in warnings)


def test_claves_auxiliares_limpias():
    """Las claves temporales (_blocks, _block_headers) no deben quedar en el resultado.
    Un SKU de un solo bloque tampoco lleva _blocks_wh."""
    rows = [
        _row(art="SKU1", desc="X", qty=5, val=100),
        _row(wh="WH1", qty=5, val=100),
    ]
    data = parse_costos_ws(FakeWS(rows), [])
    assert "_blocks" not in data["SKU1"]
    assert "_block_headers" not in data["SKU1"]
    assert "_blocks_wh" not in data["SKU1"]


def test_mixed_distinct_and_duplicate_blocks():
    """SKU con 3 bloques: dos distintos y uno duplicado del primero.
    El duplicado se omite; los dos distintos se conservan separados (no se suman)."""
    rows = [
        _row(art="MIX", desc="X", qty=1, val=10),
        _row(wh="WH1", qty=1, val=10),
        _row(art="MIX", desc="X", qty=2, val=20),   # distinto → bloque separado
        _row(wh="WH2", qty=2, val=20),
        _row(art="MIX", desc="X", qty=1, val=10),   # duplicado del primero → omite
        _row(wh="WH3", qty=1, val=10),              # también omite
    ]
    warnings = []
    data = parse_costos_ws(FakeWS(rows), warnings)

    assert len(data["MIX"]["_blocks_wh"]) == 2
    assert data["MIX"]["_blocks_wh"][0] == {"WH1": {"qty": 1, "val": 10}}
    assert data["MIX"]["_blocks_wh"][1] == {"WH2": {"qty": 2, "val": 20}}
    assert "WH3" not in data["MIX"]
    assert any("duplicados" in w.lower() for w in warnings)


def test_seleccion_bloque_por_existencia():
    """consolidate_branch elige el bloque que coincide con la existencia física en vez
    de sumar. Replica el bug real de TUBOS: dos bloques con CHCDIS=9 y CHCDIS=76;
    si la existencia física de Cedis es 9, debe usarse el bloque de 9 (no 85)."""
    from services.parser import consolidate_branch

    costos = {
        "TUBO": {
            "_desc": "TUBO",
            "CHCDIS": {"qty": 9.0, "val": 13894.5},   # nivel raíz = primer bloque
            "_total": {"qty": 9.0, "val": 13894.5},
            "_blocks_wh": [
                {"CHCDIS": {"qty": 9.0, "val": 13894.5}},
                {"CHCDIS": {"qty": 76.0, "val": 124410.31}},
            ],
        }
    }
    exist = {"TUBO": {"meta": {}, "warehouses": {"Cedis": {"disp": 9.0, "max": 20.0}}, "full_row": []}}
    bc, _, _ = consolidate_branch("Cedis", ["CHCDIS"], costos, exist, {})
    assert abs(bc["TUBO"]["qty"] - 9.0) < 0.01
    assert abs(bc["TUBO"]["val"] - 13894.5) < 0.01
    assert abs(bc["TUBO"]["costo_prom"] - 1543.8333) < 0.01


def _row_doc(art=None, desc=None, wh=None, doc=None, cant=None, qty=None, val=None):
    """Fila SAP con Documento (col F, idx 5) y Cantidad (col G, idx 6).
    A=art(0), B=desc(1), C=wh(2), F=doc(5), G=cant(6), J=qty_acum(9), K=val_acum(10).
    """
    return [art, desc, wh, None, None, doc, cant, None, None, qty, val]


def test_saldo_final_cero_recupera_saldo_inicial():
    """BUG FIX: si el saldo final del almacén quedó en 0 por un movimiento de salida
    (ej. 'IM ...'), pero hubo 'Saldo inicial' > 0, se usa el saldo inicial.
    Replica el caso real BARRAI30403014 en CHCDIS (saldo final 0, inicial 55.815).
    """
    rows = [
        _row_doc(art="BARRAI30403014", desc="BARRA", wh=None, qty=0, val=0),
        _row_doc(wh="CHCDIS", qty=0, val=0),                          # encabezado almacén: saldo final 0
        _row_doc(doc="Saldo inicial", qty=55.815, val=5366.07),       # saldo inicial real
        _row_doc(doc="IM 21010339", cant=-55.815, qty=0, val=0),      # movimiento de salida
    ]
    warnings = []
    data = parse_costos_ws(FakeWS(rows), warnings)

    # CHCDIS debe recuperar el saldo inicial, no quedarse en 0
    assert data["BARRAI30403014"]["CHCDIS"]["qty"] == 55.815
    assert data["BARRAI30403014"]["CHCDIS"]["val"] == 5366.07


def test_saldo_final_positivo_no_se_toca():
    """Si el saldo final del almacén es > 0, NO debe sustituirse por el saldo inicial
    (que puede ser mayor por movimientos de salida). Replica LAMAC1400410 en CHCDIS:
    saldo inicial 241, movimiento -10, saldo final 231 → debe quedar 231.
    """
    rows = [
        _row_doc(art="LAMAC1400410", desc="LAMINA", wh=None, qty=0, val=0),
        _row_doc(wh="CHCDIS", qty=231, val=207756.39),               # saldo final correcto
        _row_doc(doc="Saldo inicial", qty=241, val=216750.17),       # inicial (mayor, NO usar)
        _row_doc(doc="IM 21010327", cant=-10, qty=231, val=207756.39),
    ]
    data = parse_costos_ws(FakeWS(rows), [])

    assert data["LAMAC1400410"]["CHCDIS"]["qty"] == 231
    assert data["LAMAC1400410"]["CHCDIS"]["val"] == 207756.39


def test_saldo_inicial_no_contamina_campos_auxiliares():
    """Los campos auxiliares (_ini_qty/_ini_val) deben limpiarse del resultado."""
    rows = [
        _row_doc(art="SKU_AUX", desc="X", wh="WH1", qty=0, val=0),
        _row_doc(doc="Saldo inicial", qty=10, val=100),
    ]
    data = parse_costos_ws(FakeWS(rows), [])
    assert "_ini_qty" not in data["SKU_AUX"]["WH1"]
    assert "_ini_val" not in data["SKU_AUX"]["WH1"]
    assert data["SKU_AUX"]["WH1"]["qty"] == 10
