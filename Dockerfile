FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

COPY server ./server
COPY public ./public

EXPOSE 8080
CMD ["python3", "server/app.py"]
