FROM python:3.13-slim
# A throwaway image for running this project's own backend tests on Linux (slice BB, task 2; docs/linux-tests.md): the Python image plus git,
# a non-root user (root would bypass file permissions and make some tests fail for the wrong reason), and the project's development requirements, held to the versions in backend/constraints.txt (the set the Windows gates run on; slice CQ).
# scripts/linux-tests.ps1 builds it (the two requirements files and the constraints file are copied next to this file first). No secret and no project code is baked in.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 tester
COPY requirements.txt requirements-dev.txt constraints.txt /tmp/req/
RUN pip install --no-cache-dir -r /tmp/req/requirements-dev.txt -c /tmp/req/constraints.txt
USER tester
ENV HOME=/home/tester PYTHONDONTWRITEBYTECODE=1
WORKDIR /home/tester
