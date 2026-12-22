FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home bba && mkdir /data && chown bba /data
COPY private_tip_service.py .
USER bba
EXPOSE 8000
CMD ["gunicorn","--bind","0.0.0.0:8000","--workers","1","--threads","4","--timeout","60","--limit-request-line","2048","private_tip_service:create_app_from_env()"]
