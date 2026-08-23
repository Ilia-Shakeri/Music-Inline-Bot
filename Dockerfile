# syntax=docker/dockerfile:1
# =============================================================================
#  Music Inline Bot
#
#  Built so that NO C OR RUST COMPILATION happens on linux/amd64. Verified by
#  resolving the full graph (29 packages) against cp312 + manylinux tags:
#    * shazamio-core 1.1.2 ships a cp312 manylinux_2_28 wheel, and bookworm's
#      glibc 2.36 satisfies it -- so no Rust toolchain is ever fetched
#    * aiogram / aiohttp / numpy / pydantic-core all resolve to manylinux wheels
#    * pydantic 2.13.4 and aiofiles 23.2.1 satisfy aiogram and shazamio at once
#
#  One exception: `pyaes` (a Telethon dependency) is published as an sdist only.
#  It is pure Python, so it builds in about a second with no compiler -- but it
#  does need setuptools/wheel, which are installed below so pip does not have to
#  create an isolated build environment and re-download them.
#
#  There is deliberately no build-essential, no gcc and no cargo in this image.
# =============================================================================
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

# ffmpeg is a hard requirement, not an extra: Telegram voice notes are
# Opus-in-OGG and shazamio's Rust decoder cannot read Opus.
# --no-install-recommends keeps this to the codecs and nothing else.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies before source: editing a handler then rebuilds in seconds
# instead of re-resolving and re-downloading every wheel.
COPY requirements.txt .
RUN pip install --no-cache-dir setuptools wheel \
 && pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

# SQLite and the relay session live here; docker-compose mounts a volume over it.
RUN mkdir -p /app/data

# Run unprivileged. Created after the mkdir so the data dir is writable.
RUN useradd --create-home --uid 10001 botuser \
 && chown -R botuser:botuser /app
USER botuser

# Long polling: no inbound ports, so no EXPOSE and no healthcheck endpoint.
# A crash exits the process and compose's restart policy handles it.
CMD ["python", "-m", "app"]
