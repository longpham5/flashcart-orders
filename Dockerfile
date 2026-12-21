FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
ENV DATA_DIR=/data
RUN mkdir /data && chown 10001:10001 /data
COPY app.py store.py orders.py ./
USER 10001:10001
EXPOSE 8080
CMD ["python", "orders.py"]
