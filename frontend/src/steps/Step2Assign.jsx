import { useState } from "react";
import { Stack, Select, Group, Button, Alert, Paper, Title, Text } from "@mantine/core";

import { analyze } from "../api.js";
import { CANONICAL_BRANCHES } from "../constants.js";

function toIsoDate(d) {
  // 'YYYY-MM-DD' en hora local (sin desfase de zona horaria).
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export default function Step2Assign({
  sessionId,
  fecha,
  templatesInfo,
  assignments,
  setAssignments,
  onBack,
  onAnalyzed,
}) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [serverMessages, setServerMessages] = useState([]);

  const validTemplates = templatesInfo.filter((t) => t.valid);

  // Validación en cliente: no permitir la misma sucursal dos veces.
  const chosen = validTemplates
    .map((t) => assignments[t.file_name])
    .filter((b) => b);
  const dupes = chosen.filter((b, i) => chosen.indexOf(b) !== i);
  const hasDupes = dupes.length > 0;

  function setBranch(fileName, branch) {
    setAssignments({ ...assignments, [fileName]: branch || "" });
  }

  async function handleAnalyze() {
    setError(null);
    setServerMessages([]);
    const payload = {
      fecha: toIsoDate(fecha),
      assignments: validTemplates
        .filter((t) => assignments[t.file_name])
        .map((t) => ({ file_name: t.file_name, branch: assignments[t.file_name] })),
    };
    if (payload.assignments.length === 0) {
      setError("Asigna al menos una plantilla a una sucursal.");
      return;
    }
    setLoading(true);
    try {
      const result = await analyze(sessionId, payload);
      if (result.blocked) {
        setServerMessages(result.warehouse_validation || []);
        return;
      }
      // warehouse_validation puede traer warnings no bloqueantes.
      setServerMessages(result.warehouse_validation || []);
      onAnalyzed(result);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <Stack>
      <Paper withBorder p="md">
        <Title order={5} mb="sm">
          Asignación de sucursales
        </Title>
        <Stack>
          {validTemplates.map((t) => (
            <Select
              key={t.file_name}
              label={`Sucursal para ${t.file_name}`}
              placeholder="(sin asignar)"
              data={CANONICAL_BRANCHES}
              value={assignments[t.file_name] || null}
              onChange={(v) => setBranch(t.file_name, v)}
              clearable
              maw={420}
            />
          ))}
        </Stack>
      </Paper>

      {hasDupes && (
        <Alert color="red" variant="light">
          Cada sucursal puede asignarse una sola vez. Repetidas: {[...new Set(dupes)].join(", ")}
        </Alert>
      )}

      {serverMessages.length > 0 && (
        <Alert color="orange" variant="light" title="Validación de almacenes">
          {serverMessages.map((m, i) => (
            <Text key={i} size="sm" c={m.level === "error" ? "red" : undefined}>
              {m.branch ? `${m.branch}: ` : ""}
              {m.message}
            </Text>
          ))}
        </Alert>
      )}

      {error && (
        <Alert color="red" variant="light">
          {error}
        </Alert>
      )}

      <Group justify="space-between">
        <Button variant="default" onClick={onBack}>
          Atrás
        </Button>
        <Button onClick={handleAnalyze} loading={loading} disabled={hasDupes}>
          Continuar
        </Button>
      </Group>
    </Stack>
  );
}
