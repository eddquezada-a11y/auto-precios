import { useState } from "react";
import {
  Group,
  Text,
  Button,
  Stack,
  Table,
  Badge,
  Alert,
  Paper,
  Title,
} from "@mantine/core";
import { Dropzone } from "@mantine/dropzone";
import { DatePickerInput } from "@mantine/dates";

import { createSession } from "../api.js";

// Tipos MIME de Excel aceptados (el backend valida la estructura real de hojas).
const EXCEL_MIME = [
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", // .xlsx
  "application/vnd.ms-excel.sheet.macroEnabled.12", // .xlsm
  "application/vnd.openxmlformats-officedocument.spreadsheetml.template", // .xltx
  "application/vnd.ms-excel.template.macroEnabled.12", // .xltm
];

function isToday(d) {
  const t = new Date();
  return (
    d.getFullYear() === t.getFullYear() &&
    d.getMonth() === t.getMonth() &&
    d.getDate() === t.getDate()
  );
}

export default function Step1Upload({
  fecha,
  setFecha,
  masterInfo,
  templatesInfo,
  onUploaded,
  onContinue,
}) {
  const [masterFile, setMasterFile] = useState(null);
  const [templateFiles, setTemplateFiles] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  async function handleUpload() {
    setError(null);
    if (!masterFile) {
      setError("Selecciona el archivo maestro SAP.");
      return;
    }
    setLoading(true);
    try {
      const fd = new FormData();
      fd.append("master", masterFile);
      for (const f of templateFiles) fd.append("templates", f);
      const data = await createSession(fd);
      onUploaded(data.session_id, data.master, data.templates);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  const validTemplates = templatesInfo.filter((t) => t.valid).length;
  const canContinue = masterInfo?.valid && validTemplates >= 1;

  return (
    <Stack>
      <Group grow align="flex-start">
        <Paper withBorder p="md">
          <Title order={5} mb="xs">
            Archivo maestro SAP
          </Title>
          <Dropzone
            onDrop={(files) => setMasterFile(files[0])}
            accept={EXCEL_MIME}
            maxFiles={1}
            multiple={false}
          >
            <Text ta="center" py="md">
              {masterFile ? masterFile.name : "Arrastra o haz clic para subir el maestro"}
            </Text>
          </Dropzone>
        </Paper>

        <Paper withBorder p="md">
          <Title order={5} mb="xs">
            Plantillas por sucursal
          </Title>
          <Dropzone onDrop={(files) => setTemplateFiles(files)} accept={EXCEL_MIME} multiple>
            <Text ta="center" py="md">
              {templateFiles.length
                ? `${templateFiles.length} archivo(s) seleccionado(s)`
                : "Arrastra o haz clic para subir plantillas"}
            </Text>
          </Dropzone>
        </Paper>
      </Group>

      <DatePickerInput
        label="Fecha de la extracción SAP"
        value={fecha}
        onChange={(v) => v && setFecha(v)}
        valueFormat="DD/MM/YYYY"
        maw={320}
      />
      {!isToday(fecha) && (
        <Alert color="yellow" variant="light">
          Los archivos se generarán con la fecha seleccionada (distinta a hoy).
        </Alert>
      )}

      <Group>
        <Button onClick={handleUpload} loading={loading}>
          Validar archivos
        </Button>
      </Group>

      {error && (
        <Alert color="red" variant="light">
          {error}
        </Alert>
      )}

      {masterInfo && (
        <Paper withBorder p="md">
          <Title order={5} mb="xs">
            Validación de archivos
          </Title>
          <Table striped highlightOnHover withTableBorder>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Archivo</Table.Th>
                <Table.Th>Válido</Table.Th>
                <Table.Th>Sucursal detectada</Table.Th>
                <Table.Th>Hojas</Table.Th>
                <Table.Th>Mensajes</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              <Table.Tr>
                <Table.Td>
                  <b>{masterInfo.file_name}</b> (maestro)
                </Table.Td>
                <Table.Td>
                  <Badge color={masterInfo.valid ? "green" : "red"}>
                    {masterInfo.valid ? "Sí" : "No"}
                  </Badge>
                </Table.Td>
                <Table.Td>—</Table.Td>
                <Table.Td>{masterInfo.sheet_names.join(", ")}</Table.Td>
                <Table.Td>
                  {masterInfo.messages.map((m, i) => (
                    <Text key={i} size="sm" c={m.level === "error" ? "red" : undefined}>
                      {m.message}
                    </Text>
                  ))}
                </Table.Td>
              </Table.Tr>
              {templatesInfo.map((t) => (
                <Table.Tr key={t.file_name}>
                  <Table.Td>{t.file_name}</Table.Td>
                  <Table.Td>
                    <Badge color={t.valid ? "green" : "red"}>{t.valid ? "Sí" : "No"}</Badge>
                  </Table.Td>
                  <Table.Td>{t.detected_branch || ""}</Table.Td>
                  <Table.Td>{t.sheet_names.join(", ")}</Table.Td>
                  <Table.Td>
                    {t.messages.length
                      ? t.messages.map((m, i) => (
                          <Text key={i} size="sm" c={m.level === "error" ? "red" : undefined}>
                            {m.message}
                          </Text>
                        ))
                      : "OK"}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>

          <Group justify="flex-end" mt="md">
            <Button onClick={onContinue} disabled={!canContinue}>
              Continuar
            </Button>
          </Group>
        </Paper>
      )}
    </Stack>
  );
}
