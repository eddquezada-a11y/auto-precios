import {
  Stack,
  Table,
  Group,
  Button,
  Alert,
  Title,
  Text,
  Accordion,
  Paper,
  Divider,
} from "@mantine/core";

import { downloadUrl } from "../api.js";

export default function Step4Results({ sessionId, processResult, onReset }) {
  if (!processResult) {
    return (
      <Stack>
        <Alert color="blue" variant="light">
          Aún no hay resultados. Vuelve a procesar.
        </Alert>
        <Button variant="default" onClick={onReset}>
          Empezar de nuevo
        </Button>
      </Stack>
    );
  }

  const { branches = [], global, errors = [] } = processResult;
  const warnings = branches.flatMap((b) =>
    (b.warnings || []).map((w) => ({ branch: b.branch, message: w }))
  );

  function dl(fileName) {
    if (!fileName) return;
    // Descarga directa vía URL del endpoint 4.
    window.location.href = downloadUrl(sessionId, fileName);
  }

  return (
    <Stack>
      <Title order={5}>Resultado del procesamiento</Title>

      {branches.length > 0 && (
        <Table striped highlightOnHover withTableBorder>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Sucursal</Table.Th>
              <Table.Th>Total</Table.Th>
              <Table.Th>Con precio</Table.Th>
              <Table.Th>Variaciones</Table.Th>
              <Table.Th>Nuevos</Table.Th>
              <Table.Th>Perdidos</Table.Th>
              <Table.Th>Sin stock</Table.Th>
              <Table.Th>Sin costo</Table.Th>
              <Table.Th>Tipo de cambio</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {branches.map((b) => (
              <Table.Tr key={b.branch}>
                <Table.Td>{b.branch}</Table.Td>
                <Table.Td>{b.stats.total}</Table.Td>
                <Table.Td>{b.stats.con_precio}</Table.Td>
                <Table.Td>{b.stats.variaciones}</Table.Td>
                <Table.Td>{b.stats.nuevos}</Table.Td>
                <Table.Td>{b.stats.perdidos}</Table.Td>
                <Table.Td>{b.stats.sin_stock}</Table.Td>
                <Table.Td>{b.stats.sin_costo}</Table.Td>
                <Table.Td>{b.tipo_cambio}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      {warnings.length > 0 && (
        <Alert color="yellow" variant="light" title="Advertencias">
          {warnings.map((w, i) => (
            <Text key={i} size="sm">
              {w.branch}: {w.message}
            </Text>
          ))}
        </Alert>
      )}

      {errors.length > 0 && (
        <Alert color="red" variant="light" title="Errores">
          {errors.map((e, i) => (
            <Text key={i} size="sm">
              {e.branch ? `${e.branch}: ` : ""}
              {e.message}
            </Text>
          ))}
        </Alert>
      )}

      {global && (
        <Paper withBorder p="md">
          <Title order={6} mb="sm">
            Descargas globales
          </Title>
          <Group>
            <Button onClick={() => dl(global.zip)}>Descargar todo (ZIP)</Button>
            <Button variant="light" onClick={() => dl(global.txt)}>
              TXT GLOBAL de variaciones
            </Button>
            <Button variant="light" onClick={() => dl(global.xlsx)}>
              Excel GLOBAL de variaciones
            </Button>
          </Group>
        </Paper>
      )}

      {branches.length > 0 && (
        <Accordion variant="separated">
          {branches.map((b) => (
            <Accordion.Item key={b.branch} value={b.branch}>
              <Accordion.Control>Descargas — {b.branch}</Accordion.Control>
              <Accordion.Panel>
                <Group mb="md">
                  <Button variant="light" onClick={() => dl(b.files.lista)}>
                    Lista Excel
                  </Button>
                  <Button variant="light" onClick={() => dl(b.files.costos)}>
                    Costos Excel
                  </Button>
                  <Button variant="light" onClick={() => dl(b.files.txt)}>
                    Variaciones TXT
                  </Button>
                </Group>
                <Divider mb="sm" />
                <Table withTableBorder>
                  <Table.Tbody>
                    {(b.summary_rows || []).map((row, i) => (
                      <Table.Tr key={i}>
                        <Table.Td>{row["Métrica"]}</Table.Td>
                        <Table.Td>{String(row["Valor"] ?? "")}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Accordion.Panel>
            </Accordion.Item>
          ))}
        </Accordion>
      )}

      <Group>
        <Button variant="default" onClick={onReset}>
          Empezar de nuevo
        </Button>
      </Group>
    </Stack>
  );
}
