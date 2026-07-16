# Fixtures para el test de paridad

`test_parity.py` valida que la capa de orquestación del backend produzca exactamente
los mismos artefactos que la pipeline del núcleo. Para ejecutarlo con datos reales,
coloca aquí:

```
tests/fixtures/
├── master.xlsx            # archivo maestro SAP (hojas: Listas, Costos, Existencias, Almacenes)
└── templates/
    ├── Plantilla Chihuahua.xlsx
    ├── Plantilla Hermosillo.xlsx
    └── ...                # una o más plantillas de sucursal
```

- El nombre de cada plantilla debe permitir inferir la sucursal
  (`infer_branch_from_filename`), p.ej. contener "Chihuahua", "Hermosillo", etc.
- Si esta carpeta no tiene `master.xlsx` o no hay plantillas, el test se marca `skip`
  (no falla el build). Estos archivos NO se versionan (son datos de producción).
