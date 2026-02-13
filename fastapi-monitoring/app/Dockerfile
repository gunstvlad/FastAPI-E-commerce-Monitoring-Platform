FROM python:3.12-slim

WORKDIR /app

# Копируем все файлы приложения
COPY . .

# Устанавливаем Python зависимости (исправлена опечатка!)
RUN pip install --no-cache-dir -r requirements.txt

# Настройка для многопроцессного режима Prometheus
ENV PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus_multiproc_dir
RUN mkdir -p $PROMETHEUS_MULTIPROC_DIR

EXPOSE 8007

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8007", "--workers", "2"]