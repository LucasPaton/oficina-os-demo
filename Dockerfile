FROM python:3.12-slim

# OCR é opcional: construa com --build-arg COM_OCR=1 para incluir o Tesseract em português.
ARG COM_OCR=0
RUN if [ "$COM_OCR" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-por \
      && rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

RUN useradd --create-home oficina && mkdir /data && chown oficina /data
USER oficina
ENV OFICINA_DB=/data/oficina.db
EXPOSE 8000
# seed.py só age com DEMO_MODE=1 e banco vazio; fora disso apenas avisa e segue.
CMD ["sh", "-c", "python seed.py; exec waitress-serve --listen=0.0.0.0:8000 --call app:criar_app"]
