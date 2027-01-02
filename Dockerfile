FROM python:3.12-slim
WORKDIR /app
# Exact versions with their hashes, so a build today and one next year install the same code.
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --no-deps . && useradd --create-home kitebase
USER kitebase
ENTRYPOINT ["kitebase"]
CMD ["serve", "--transport", "streamable-http", "--host", "0.0.0.0"]
