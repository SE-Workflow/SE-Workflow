FROM python:3.12-slim
WORKDIR /srv/taskplan
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/app backend/app
COPY source_gateway source_gateway
COPY 01idea2req_project/idea2req/__init__.py 01idea2req_project/idea2req/approval.py 01idea2req_project/idea2req/schemas.py 01idea2req_project/idea2req/
ENV PYTHONPATH=/srv/taskplan/backend PYTHONUNBUFFERED=1 STORAGE_DIR=/var/lib/taskplan
EXPOSE 8010
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
