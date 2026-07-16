import { useEffect, useState } from "react";
import { Container, Stepper, Title, Text, Space } from "@mantine/core";

import Step1Upload from "./steps/Step1Upload.jsx";
import Step2Assign from "./steps/Step2Assign.jsx";
import Step3ManualParams from "./steps/Step3ManualParams.jsx";
import Step4Results from "./steps/Step4Results.jsx";
import { getAceroParams } from "./api.js";
import { ACERO_CARBON_CATEGORIES } from "./constants.js";

const today = () => new Date();

function initialManualParams(branches, savedParams) {
  // Inicializa los 8 valores (4 categorias x mercado/reposicion) por sucursal no-Cedis.
  // Mejora #1: pre-llena desde los parámetros guardados si existen; si no, 0.0.
  const saved = savedParams || {};
  const out = {};
  for (const b of branches) {
    if (b.is_cedis) continue;
    const branchSaved = saved[b.branch] || {};
    const savedMercado = branchSaved.mercado || {};
    const savedReposicion = branchSaved.reposicion || {};
    out[b.branch] = {
      mercado: Object.fromEntries(
        ACERO_CARBON_CATEGORIES.map((c) => [c, savedMercado[c] ?? 0])
      ),
      reposicion: Object.fromEntries(
        ACERO_CARBON_CATEGORIES.map((c) => [c, savedReposicion[c] ?? 0])
      ),
    };
  }
  return out;
}

export default function App() {
  const [active, setActive] = useState(0);

  const [sessionId, setSessionId] = useState(null);
  const [fecha, setFecha] = useState(today());
  const [masterInfo, setMasterInfo] = useState(null);
  const [templatesInfo, setTemplatesInfo] = useState([]);
  const [assignments, setAssignments] = useState({}); // { file_name: branch | "" }
  const [analyzeResult, setAnalyzeResult] = useState(null);
  const [manualParams, setManualParams] = useState({});
  const [processResult, setProcessResult] = useState(null);

  // Mejora #1: parámetros manuales guardados (predeterminados) cargados al montar.
  const [savedParams, setSavedParams] = useState({});
  const [paramsUpdatedAt, setParamsUpdatedAt] = useState(null);

  useEffect(() => {
    getAceroParams()
      .then((data) => {
        setSavedParams(data?.params || {});
        setParamsUpdatedAt(data?.updated_at || null);
      })
      .catch(() => {
        // Falla silenciosa: si no se pueden cargar, se arranca con campos en 0.
      });
  }, []);

  function resetAll() {
    setActive(0);
    setSessionId(null);
    setFecha(today());
    setMasterInfo(null);
    setTemplatesInfo([]);
    setAssignments({});
    setAnalyzeResult(null);
    setManualParams({});
    setProcessResult(null);
    // savedParams/paramsUpdatedAt NO se resetean: son predeterminados globales.
  }

  // Al terminar analyze: inicializa los parámetros manuales según las sucursales,
  // pre-llenando desde los predeterminados guardados (Mejora #1).
  function onAnalyzed(result) {
    setAnalyzeResult(result);
    setManualParams(initialManualParams(result.branches, savedParams));
    setActive(2);
  }

  return (
    <Container size="lg" py="xl">
      <Title order={1}>AUTO PRECIOS</Title>
      <Text c="dimmed">
        Procesa un archivo maestro SAP y plantillas de sucursal para generar listas de
        precios, respaldos de costos y TXT de variaciones SAP.
      </Text>
      <Space h="lg" />

      <Stepper active={active} onStepClick={undefined} allowNextStepsSelect={false}>
        <Stepper.Step label="Carga" description="Maestro y plantillas">
          <Space h="md" />
          <Step1Upload
            fecha={fecha}
            setFecha={setFecha}
            masterInfo={masterInfo}
            templatesInfo={templatesInfo}
            onUploaded={(sid, master, templates) => {
              setSessionId(sid);
              setMasterInfo(master);
              setTemplatesInfo(templates);
              // Pre-asignar sucursal detectada.
              const initial = {};
              for (const t of templates) {
                if (t.valid) initial[t.file_name] = t.detected_branch || "";
              }
              setAssignments(initial);
            }}
            onContinue={() => setActive(1)}
          />
        </Stepper.Step>

        <Stepper.Step label="Asignación" description="Sucursal por plantilla">
          <Space h="md" />
          <Step2Assign
            sessionId={sessionId}
            fecha={fecha}
            templatesInfo={templatesInfo}
            assignments={assignments}
            setAssignments={setAssignments}
            onBack={() => setActive(0)}
            onAnalyzed={onAnalyzed}
          />
        </Stepper.Step>

        <Stepper.Step label="Parámetros" description="Acero al carbón">
          <Space h="md" />
          <Step3ManualParams
            sessionId={sessionId}
            fecha={fecha}
            assignments={assignments}
            analyzeResult={analyzeResult}
            manualParams={manualParams}
            setManualParams={setManualParams}
            paramsUpdatedAt={paramsUpdatedAt}
            onParamsSaved={(data) => {
              setSavedParams(data?.params || {});
              setParamsUpdatedAt(data?.updated_at || null);
            }}
            onBack={() => setActive(1)}
            onProcessed={(result) => {
              setProcessResult(result);
              setActive(3);
            }}
          />
        </Stepper.Step>

        <Stepper.Step label="Resultado" description="Descargas">
          <Space h="md" />
          <Step4Results
            sessionId={sessionId}
            processResult={processResult}
            onReset={resetAll}
          />
        </Stepper.Step>
      </Stepper>
    </Container>
  );
}
