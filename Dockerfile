# One image for every kind of building: docker run null-campus hotel | office | exchange | workshop
#
# The keeper's window is built in a first stage, so the image holds only its built files.
# A building keeps everything it keeps in /data: mount a volume there, one per building.

FROM node:22-slim AS window
WORKDIR /src/window
COPY window/package.json window/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY window/ ./
RUN npm run build

FROM python:3.12-slim
# In a container a building listens on every address inside it (compose.yaml publishes each port on the
# host's loopback only) and keeps its files in /data. Settings: its environment, or /data/colony.toml.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NULLCOLONY_CONTAINER=1 \
    NULLCOLONY_LISTEN=all \
    NULLCOLONY_DATA=/data \
    NULLCOLONY_CONFIG=/data/colony.toml
WORKDIR /colony
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY LICENSE.md backup.py colony.py serve.py ./
COPY engine/ ./engine/
COPY building/ ./building/
COPY connectors/ ./connectors/
COPY kinds/ ./kinds/
COPY buildings/ ./buildings/
COPY --from=window /src/window/dist ./window/dist
COPY docker/building.sh /usr/local/bin/building
RUN chmod 0755 /usr/local/bin/building \
    && useradd --system --uid 10001 --home-dir /data colony \
    && mkdir -p /data && chown colony /data
VOLUME /data
ENTRYPOINT ["building"]
CMD ["hotel"]
