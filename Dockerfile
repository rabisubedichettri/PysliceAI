FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install packages first so Docker can reuse this layer when only the code changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as a normal user; /data holds the learner database
RUN useradd --create-home pyslice && mkdir /data && chown pyslice /data
USER pyslice
VOLUME /data

EXPOSE 5000

# 0.0.0.0 makes the app reachable from outside the container
CMD ["flask", "--app", "app:create_app('/data/pyslice.db')", "run", "--host=0.0.0.0", "--port=5000"]
