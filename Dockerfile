FROM python:3.10-slim

# Instal FFmpeg (dibutuhkan streamlink di latar belakang untuk menggabungkan stream)
RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /code

# Copy requirements dan instal modul Python langsung saat build time
COPY ./requirements.txt /code/requirements.txt
RUN pip install --no-cache-dir --upgrade -r /code/requirements.txt

COPY . .

# Jalankan aplikasi
CMD ["python", "app.py"]