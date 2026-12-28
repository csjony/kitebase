FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . uvicorn && useradd --create-home kitebase
USER kitebase
ENTRYPOINT ["kitebase"]
CMD ["serve", "--transport", "streamable-http", "--host", "0.0.0.0"]
