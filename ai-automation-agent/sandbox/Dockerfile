# ./sandbox/Dockerfile — use HTTPS apt sources and ensure CA certs before update
FROM python:3.11-slim-bookworm
ARG DEBIAN_FRONTEND=noninteractive

RUN useradd --create-home runner
WORKDIR /home/runner/app
COPY . /home/runner/app

# Use HTTPS mirrors (avoid flaky HTTP), install ca-certificates & gnupg first,
# then update and install build deps, finally clean up.
RUN set -eux; \
    printf '%s\n' \
      'deb https://deb.debian.org/debian bookworm main' \
      'deb https://deb.debian.org/debian bookworm-updates main' \
      'deb https://deb.debian.org/debian-security bookworm-security main' \
      > /etc/apt/sources.list; \
    rm -f /etc/apt/sources.list.d/debian.sources || true; \
    apt-get update --allow-releaseinfo-change || true; \
    apt-get install -y --no-install-recommends ca-certificates gnupg dirmngr; \
    # re-run update now that https & certs are ready
    apt-get update; \
    apt-get install -y --no-install-recommends gcc build-essential libffi-dev; \
    rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade pip setuptools

USER runner
ENTRYPOINT ["/bin/bash", "-lc"]
