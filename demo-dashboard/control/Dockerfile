FROM python:3.12-slim
RUN pip install --no-cache-dir pandas==2.3.3 pyarrow==25.0.1 kafka-python==3.0.13 docker \
 || pip install --no-cache-dir pandas pyarrow kafka-python docker
COPY server.py /control/server.py
CMD ["python", "-u", "/control/server.py"]
