FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

COPY server ./server
COPY public ./public

# Location database for rough, anonymous totals (DB-IP Lite, CC BY 4.0): fixed version, checksum checked.
RUN python3 server/geo_fetch.py

EXPOSE 8080
CMD ["python3", "server/app.py"]
