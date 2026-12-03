FROM python:3.10-slim

# Instal FFmpeg dan dependensi sistem yang dibutuhkan oleh Chromium/Playwright
RUN apt-get update && apt-get install -y ffmpeg age && rm -rf /var/lib/apt/lists/*

WORKDIR /code

# Copy requirements dan instal modul Python langsung saat build time
COPY ./requirements.txt /code/requirements.txt
RUN pip install --no-cache-dir --upgrade -r /code/requirements.txt

# Install Playwright Chromium browser & sistem dependensinya
RUN playwright install chromium --with-deps

COPY . .

# Jalankan aplikasi
CMD ["python", "app.py"]