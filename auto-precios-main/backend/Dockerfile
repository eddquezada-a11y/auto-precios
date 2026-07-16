FROM python:3.13-slim

WORKDIR /app

# El working dir /app contiene el contenido de backend/, así los imports absolutos
# del núcleo (services.*, config.*, models.*, utils.*) resuelven correctamente.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# Un solo worker: el store de sesiones vive en memoria del proceso y debe ser
# consistente entre requests. NO escalar workers sin un store compartido.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
