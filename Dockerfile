FROM python:3.13-slim
WORKDIR /opt/desk
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=8080 DATA_DIR=/data
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt
COPY app/ ./
EXPOSE 8080
HEALTHCHECK --interval=45s --timeout=8s --start-period=15s --retries=3 CMD ["python","-B","-c","import urllib.request as u;u.urlopen('http://127.0.0.1:8080/healthz',timeout=4).read()"]
CMD ["python","-B","server.py"]
