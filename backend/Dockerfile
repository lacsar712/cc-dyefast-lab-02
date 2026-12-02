FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . /app/backend
ENV PYTHONPATH=/app/backend
ENV DYEFAST_DATA=/data
ENV DYEFAST_PORT=13400
ENV DYEFAST_FRONTEND=/app/frontend
EXPOSE 13400
CMD ["python", "/app/backend/main.py"]
