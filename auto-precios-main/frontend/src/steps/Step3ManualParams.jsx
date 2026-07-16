import { useState } from "react";
import {
  Stack,
  Accordion,
  Table,
  NumberInput,
  Group,
  Button,
  Alert,
  Text,
  Title,
  Grid,
  Badge,
} from "@mantine/core";

import { processLists, saveAceroParams } from "../api.js";
import { ACERO_CARBON_CATEGORIES } from "../constants.js";

function toIsoDate(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatUpdatedAt(iso) {
  if (!iso) return "nunca";
  // ISO local "2026-06-22T18:00:00" → "22/06/2026 18:00".
  const [datePart, timePart = ""] = String(iso).split("T");
  const [y, m, d] = datePart.split("-");
  const hhmm = timePart.slice(0, 5);
  if (!y || !m || !d) return iso;
  return `${d}/${m}/${y}${hhmm ? ` ${hhmm}` : ""}`;
}

export default function Step3ManualParams({
  sessionId,
  fecha,
  assignments,
  analyzeResult,
  manualParams,
  setManualParams,
  paramsUpdatedAt,
  onParamsSaved,
  onBack,
  onProcessed,
}) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [validationMessages, setValidationMessages] = useState([]);
  const [savingDefaults, setSavingDefaults] = useState(false);
  const [savedNotice, setSavedNotice] = useState(null);

  async function handleSaveDefaults() {
    setError(null);
    setSavedNotice(null);
    setSavingDefaults(true);
    try {
      const result = await saveAceroParams(manualParams);
      onParamsSaved?.(result);
      setSavedNotice("Valores guardados como predeterminados.");
    } catch (e) {
      setError(e.message);
    } finally {
      setSavingDefaults(false);
    }
  }

  const branches = (analyzeResult?.branches || []).filter((b) => !b.is_cedis);

  function setValue(branch, kind, category, value) {
    setManualParams((prev) => ({
      ...prev,
      [branch]: {
        ...prev[branch],
        [kind]: { ...prev[branch][kind], [category]: value || 0 },
      },
    }));
  }

  async function handleProcess() {
    setError(null);
    setValidationMessages([]);
    const payload = {
      fecha: toIsoDate(fecha),
      assignments: Object.entries(assignments)
        .filter(([, branch]) => branch)
        .map(([file_name, branch]) => ({ file_name, branch })),
      manual_params: manualParams,
    };
    setLoading(true);
    try {
      const result = await processLists(sessionId, payload);
      if (result.blocked) {
        setValidationMessages(result.validation || []);
        return;
      }
      onProcessed(result);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  if (branches.length === 0) {
    return (
      <Stack>
        <Alert color="blue" variant="light">
          Ninguna sucursal requiere parámetros manuales (solo Cedis o sin categorías de
          Acero al carbón). Puedes procesar directamente.
        </Alert>
        {error && (
          <Alert color="red" variant="light">
            {error}
          </Alert>
        )}
        <Group justify="space-between">
          <Button variant="default" onClick={onBack}>
            Atrás
          </Button>
          <Button onClick={handleProcess} loading={loading}>
            Procesar listas
          </Button>
        </Group>
      </Stack>
    );
  }

  return (
    <Stack>
      <Title order={5}>Parámetros manuales — Acero al carbón</Title>
      <Text size="sm" c="dimmed">
        Se muestra el Costo x kg REAL calculado desde la plantilla (referencia). El
        pricing usa "Costo reposición Herinox". "Costo x kg mercado" se guarda como
        referencia/auditoría.
      </Text>

      <Accordion multiple defaultValue={branches.map((b) => b.branch)}>
        {branches.map((b) => {
          const usadas = new Set(b.categorias_usadas || []);
          // Mejora #2: tabla de referencia por TIPO DE MATERIAL real (solo display).
          // Independiente de `usadas` (formula col I), que sigue mandando los obligatorios.
          const ref = b.referencia || {};
          const mp = manualParams[b.branch] || {
            mercado: {},
            reposicion: {},
          };
          return (
            <Accordion.Item key={b.branch} value={b.branch}>
              <Accordion.Control>{b.branch}</Accordion.Control>
              <Accordion.Panel>
                <Table withTableBorder mb="md">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Categoría</Table.Th>
                      <Table.Th>Usada en esta sucursal</Table.Th>
                      <Table.Th>Costo x kg REAL (referencia)</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {ACERO_CARBON_CATEGORIES.map((cat) => (
                      <Table.Tr key={cat}>
                        <Table.Td>{cat}</Table.Td>
                        <Table.Td>
                          {ref[cat]?.usada ? (
                            <Badge color="green">Sí</Badge>
                          ) : (
                            <Badge color="gray">NO</Badge>
                          )}
                        </Table.Td>
                        <Table.Td>
                          {ref[cat]?.costo_kg_real != null ? ref[cat].costo_kg_real : "—"}
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>

                <Grid>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Text fw={600} mb="xs">
                      Costo x kg mercado{" "}
                      <Text span c="dimmed" fz="sm">
                        (referencia / auditoría)
                      </Text>
                    </Text>
                    {ACERO_CARBON_CATEGORIES.map((cat) => (
                      <NumberInput
                        key={cat}
                        label={`${cat}${usadas.has(cat) ? " *" : ""}`}
                        min={0}
                        decimalScale={4}
                        step={0.01}
                        value={mp.mercado[cat] ?? 0}
                        onChange={(v) => setValue(b.branch, "mercado", cat, Number(v))}
                        mb="xs"
                      />
                    ))}
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Text fw={600} mb="xs">
                      Costo reposición Herinox{" "}
                      <Text span c="dimmed" fz="sm">
                        (usado en pricing)
                      </Text>
                    </Text>
                    {ACERO_CARBON_CATEGORIES.map((cat) => (
                      <NumberInput
                        key={cat}
                        label={`${cat}${usadas.has(cat) ? " *" : ""}`}
                        min={0}
                        decimalScale={4}
                        step={0.01}
                        value={mp.reposicion[cat] ?? 0}
                        onChange={(v) => setValue(b.branch, "reposicion", cat, Number(v))}
                        mb="xs"
                      />
                    ))}
                  </Grid.Col>
                </Grid>

                {usadas.size > 0 && (
                  <Text size="sm" c="dimmed" mt="sm">
                    Obligatorios (*): {[...usadas].sort().join(", ")}
                  </Text>
                )}
              </Accordion.Panel>
            </Accordion.Item>
          );
        })}
      </Accordion>

      {validationMessages.length > 0 && (
        <Alert color="orange" variant="light" title="Validación de parámetros manuales">
          {validationMessages.map((m, i) => (
            <Text key={i} size="sm" c={m.level === "error" ? "red" : undefined}>
              {m.branch ? `${m.branch}: ` : ""}
              {m.message}
            </Text>
          ))}
        </Alert>
      )}

      {savedNotice && (
        <Alert color="green" variant="light">
          {savedNotice}
        </Alert>
      )}

      {error && (
        <Alert color="red" variant="light">
          {error}
        </Alert>
      )}

      <Group justify="space-between" align="center">
        <Button variant="light" onClick={handleSaveDefaults} loading={savingDefaults}>
          Guardar como predeterminados
        </Button>
        <Text size="sm" c="dimmed">
          Última actualización: {formatUpdatedAt(paramsUpdatedAt)}
        </Text>
      </Group>

      <Group justify="space-between">
        <Button variant="default" onClick={onBack}>
          Atrás
        </Button>
        <Button onClick={handleProcess} loading={loading}>
          Procesar listas
        </Button>
      </Group>
    </Stack>
  );
}
