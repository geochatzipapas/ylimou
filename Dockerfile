# ΎληΜου – εικόνα για server (π.χ. VPS) πίσω από Caddy με αυτόματο HTTPS
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    YLIMOU_DATA=/data YLIMOU_HOST=0.0.0.0 PORT=5000 YLIMOU_PROXY=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd -m ylimou && mkdir -p /data && chown -R ylimou /data /app
USER ylimou
VOLUME ["/data"]
EXPOSE 5000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:5000/health')"
CMD ["python", "app.py"]
