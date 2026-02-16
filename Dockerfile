# Dockerfile - combined single-file build
FROM python:3.11-slim

# noninteractive for apt installs
ENV DEBIAN_FRONTEND=noninteractive
# small image: don't cache pip wheels
ENV PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY . /app

# install system dependencies required by various audio / build packages
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
    iputils-ping \
    curl \
    netcat-openbsd \
    build-essential \
    python3-dev \
    swig \
    git \
    libsndfile1-dev \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    numpy resampy soundfile \
    "livekit-agents[openai,silero,turn-detector]" \
    python-dotenv \
    redis \
    audiolab==0.3.2 \
    livekit-plugins-azure

RUN pip install --no-cache-dir livekit-plugins-ultravox
RUN pip install --upgrade livekit-plugins-openai

CMD ["sh", "-c", "python agent.py download-files && python agent.py dev"]
