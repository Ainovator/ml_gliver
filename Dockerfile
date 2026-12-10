FROM public.ecr.aws/docker/library/python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MPLCONFIGDIR=/tmp/matplotlib
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-production.txt ./
RUN pip install --no-cache-dir -r requirements-production.txt
RUN groupadd -g 10001 gliver && useradd -u 10001 -g gliver -M gliver
COPY monitor ./monitor
COPY scripts ./scripts
COPY deploy ./deploy
RUN mkdir -p /app/data /app/outputs && chown -R gliver:gliver /app
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","api:app","--app-dir","monitor","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
