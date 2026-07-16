# AUTO PRECIOS

> **Arquitectura actual: FastAPI + React (Docker).** Ver
> [§ Migración a FastAPI + React](#migración-a-fastapi--react) más abajo para correr la app.
> La interfaz Streamlit (`app.py`) se conserva como **referencia** y para el test de paridad;
> toda la lógica de cálculo es idéntica (el núcleo se copió verbatim a `backend/`).

---

## (Referencia) AUTO PRECIOS — Streamlit

Aplicación interna en Streamlit para procesar un archivo maestro SAP y una o varias plantillas de sucursal, capturar parámetros manuales de **Acero al carbón** y generar:

- `Lista_{Sucursal}_{dd-mm-aa}.xlsx`
- `Costos_{Sucursal}_{dd-mm-aa}.xlsx`
- `Variaciones_{Sucursal}_{dd-mm-aa}.txt`
- ZIP con todos los archivos

## Ejecutar localmente

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Flujo de usuario

1. Subir archivo maestro SAP.
2. Subir plantillas vacías por sucursal.
3. Asignar cada archivo a su sucursal.
4. La app analiza las plantillas y muestra por sucursal:
   - Categorías de Acero al carbón realmente usadas.
   - Costo x kg REAL calculado desde la plantilla (referencia).
5. Capturar 8 valores por sucursal (4 categorías x 2: mercado + reposición).
6. Procesar y descargar.

## Arquitectura

- `app.py`: interfaz Streamlit, flujo de dos fases (pre-análisis + captura + proceso).
- `services/parser.py`: lectura de maestro y plantillas. Lee la fórmula real de col I
  de Acero al carbón para determinar la categoría de cada SKU sin heurísticas.
- `services/pricing.py`: consolidación por sucursal, prioridad Outokumpu → Solera →
  Acero → Costo Prom., reglas G6/Everhard, TXT SAP.
- `services/acero_carbon.py`: lookup de Acero al carbón usando parámetros manuales
  como fuente canónica del pricing.
- `services/exporters.py`: exportación de Excel (Lista, Costos, Detalle) y TXT.
- `services/validators.py`: validaciones fail-closed.
- `config/constants.py`: única verdad de negocio.

## Política de Acero al carbón (única verdad)

**Costo de pricing = `costo_reposicion_herinox_kg_categoria × peso_unitario_sku`.**

Esto replica la columna I de la plantilla manual y coincide con el sistema viejo
`actualizacion_listas_precio.py`.

Detalles:

- La **categoría** de cada fila (RC 3-4-5 / RC 6 / RF 3-4-5 / GALV) se determina
  leyendo la fórmula real de col I del template, que apunta a `$L$5`, `$M$5`,
  `$N$5` o `$O$5` respectivamente. Sin heurísticas sobre descripción/línea.
- `costo_reposicion_herinox_kg` es **input obligatorio del usuario** (fail-closed)
  para cada categoría que la sucursal realmente use.
- `peso_unitario` viene de Existencias del maestro SAP.
- **`Costo x kg mercado`** se captura solo como **referencia / auditoría** en el
  archivo Costos exportado (fila 4 col K..O). **NO** participa en pricing.
  Esta decisión está alineada con el sistema viejo.

## Consolidación por sucursal

Mapeo estricto de almacenes SAP, sin consolidación global:

| Sucursal          | Almacenes                       |
|-------------------|---------------------------------|
| Cedis             | CHCDIS                          |
| Chihuahua         | CHCDIS, CHMTZ, CHNNTE, CHTIK    |
| Hermosillo        | HEHMO                           |
| Juarez            | JUCJU                           |
| Leon              | LELEON                          |
| Monterrey         | MTYMTY                          |
| Mexicali          | MEMXL                           |
| Obregon Culiacan  | CUCLN, OBCOB                    |

Si el maestro trae almacenes distintos a los esperados para alguna sucursal, el
sistema aborta con error claro (fail-closed).

## Prioridad de pricing (preservada del sistema viejo)

1. Outokumpu (si hay stock)
2. Soleras laminadas
3. Acero al carbón (si hay stock)
4. Costo Prom. (si existe)

Sin existencia → sin precio. Reglas especiales para G6 y Everhard mantenidas.

## Validación automática

Ver `validate_vs_viejo.py` — compara salida app vs salida viejo por sucursal,
SKU y hoja (Costos, Acero, Soleras, Existencias, Lista).

---

# Migración a FastAPI + React

La app se migró de Streamlit a **backend FastAPI + frontend React (Vite, JavaScript,
Mantine)**, empaquetada en Docker. Es una migración **1:1 funcional**: misma lógica de
cálculo, mismos archivos de salida, mismo flujo de usuario.

## Estructura

```
backend/                # FastAPI
├── config/ models/ services/ utils/   # núcleo copiado VERBATIM del repo (no se edita)
├── tests/              # tests originales + integridad + paridad
├── api/                # capa HTTP: main, routes (4 endpoints), orchestration, sessions, dto
├── requirements.txt
└── Dockerfile
frontend/               # React + Vite + Mantine (wizard de 4 pasos)
├── src/{App.jsx, api.js, steps/Step1..4}
├── nginx.conf  Dockerfile  package.json  vite.config.js
docker-compose.yml
```

El backend **no reimplementa** la lógica de negocio: llama a las mismas funciones del
núcleo (`parse_master_data`, `run_branch_pricing`, `build_branch_artifacts`, …) en el
mismo orden que hacía `app.py.main()`.

## Endpoints

| Método | Ruta | Equivale en app.py a |
|--------|------|----------------------|
| POST | `/api/sessions` (multipart) | carga + validación de archivos |
| POST | `/api/sessions/{id}/analyze` | asignación + almacenes + pre-parseo (FASE 1) |
| POST | `/api/sessions/{id}/process` | parámetros + procesar + generación (FASE 2) |
| GET  | `/api/sessions/{id}/download?file=` | descarga de un artefacto de la sesión |
| GET  | `/api/acero-params` | lee los parámetros manuales guardados (predeterminados) |
| PUT  | `/api/acero-params` | guarda los parámetros manuales como predeterminados |

Las sesiones (bytes subidos + artefactos generados) viven **en memoria** con TTL de 2 h.
Por eso el backend corre con **un solo worker** (`--workers 1`).

### Parámetros manuales persistidos (Acero al carbón)

Los valores manuales de Acero al carbón por sucursal (`mercado`/`reposicion` × 4 categorías)
cambian ~1 vez al mes. Para no recapturarlos cada corrida se **persisten en un archivo JSON**
(sin base de datos):

- `GET /api/acero-params` → `{"updated_at": "..."|null, "params": {...}}`.
- `PUT /api/acero-params` con body `{"params": {...}}` → guarda y devuelve el objeto con `updated_at`.
- Ruta configurable por la variable de entorno `ACERO_PARAMS_PATH`
  (default `data/acero_params.json` relativo al working dir del backend; en Docker
  `/data/acero_params.json` sobre un volumen nombrado). La escritura es atómica
  (`.tmp` + `os.replace`); single worker → last-write-wins.

En el frontend, el Paso 3 **pre-llena** los campos desde estos valores guardados, muestra
"Última actualización" y ofrece el botón **"Guardar como predeterminados"**. Esto es
puramente de captura: **no** cambia el pricing ni los archivos de salida.

> La **tabla de referencia** del Paso 3 ("Costo x kg REAL") muestra el costo por **tipo de
> material real** (la sección de la plantilla: RC 3-4-5 / RC 6 / RF 3-4-5 / GALV), no por la
> fórmula de col I. Es **solo display/auditoría**: no participa en pricing ni en la validación
> (los campos obligatorios siguen determinándose por `categorias_usadas`, basado en la fórmula).

## Correr en desarrollo

Backend (desde `backend/`):

```bash
cd backend
pip install -r requirements.txt
uvicorn api.main:app --reload          # http://localhost:8000  (docs en /docs)
```

Frontend (desde `frontend/`):

```bash
cd frontend
npm install
npm run dev                            # http://localhost:5173
```

En dev el SPA pega al backend en `http://localhost:8000` (vía `VITE_API_BASE` en
`.env.development`); el backend habilita CORS para `http://localhost:5173`.

## Correr con Docker

```bash
docker compose up --build
```

- `web` (nginx) queda en **http://localhost** (puerto 80) y sirve el SPA.
- nginx proxya `/api` → `api:8000` (mismo origen, sin CORS en producción).
- El servicio `api` monta el volumen nombrado **`acero_data`** en `/data`, donde se
  guardan los parámetros manuales persistidos (`ACERO_PARAMS_PATH=/data/acero_params.json`).
  Los valores **sobreviven** a `docker compose up`/`down` y a reinicios del contenedor.

> ⚠️ `docker compose down -v` **SÍ borra** el volumen `acero_data` (y con él los parámetros
> guardados). Usa `docker compose down` (sin `-v`) para conservarlos.

## Tests

Desde `backend/`:

```bash
pytest
```

- Tests originales del núcleo (incluye `test_parse_costos_ws.py`) — pasan sin cambios.
- `test_core_integrity.py` — confirma que `backend/{config,models,services,utils}` son
  copia byte-idéntica de los originales del repo (skip en Docker, donde no hay originales).
- `test_parity.py` — paridad end-to-end: la orquestación produce artefactos idénticos a
  la pipeline del núcleo. Hace **skip** si no hay fixtures; para validar con datos reales,
  coloca un maestro + plantillas en `backend/tests/fixtures/` (ver el README de esa carpeta).
