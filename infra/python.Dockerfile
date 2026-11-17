FROM python:3.12-alpine@sha256:b658b05ce9c4eb97ec6fc19424818a1f31993659c2b505a532f470e83807815d AS runtime-tools
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/workspace
WORKDIR /workspace
ARG PIP_INDEX_URL=https://pypi.org/simple
COPY pyproject.toml requirements.lock ./
COPY core/__init__.py ./core/__init__.py
COPY infra/pip-toolchain.lock /tmp/pip-toolchain.lock
RUN --mount=type=cache,target=/root/.cache/pip pip install --require-hashes -r /tmp/pip-toolchain.lock && rm /tmp/pip-toolchain.lock && pip install -c requirements.lock . && adduser -D -u 10001 app
COPY core ./core
COPY apps/api ./apps/api
COPY apps/platform-api ./apps/platform-api
COPY apps/scheduler ./apps/scheduler
COPY apps/sync-worker ./apps/sync-worker
COPY apps/export-worker ./apps/export-worker
COPY apps/operations-monitor ./apps/operations-monitor
COPY migrations ./migrations
COPY scripts/migrate.py ./scripts/migrate.py
COPY scripts/check-worker.py ./scripts/check-worker.py
COPY scripts/check-production-config.py ./scripts/check-production-config.py
COPY scripts/provision.py ./scripts/provision.py
USER app

FROM runtime-tools AS runtime
USER root
# Runtime never installs packages. Remove the installer and bundled bootstrap wheel,
# including their vendored code; retain all application distributions and metadata.
RUN python -m pip uninstall -y pip && rm -rf /usr/local/lib/python3.12/ensurepip
RUN python -c "import importlib.util; assert all(importlib.util.find_spec(n) is None for n in ('pip', 'ensurepip'))"
USER app

FROM runtime-tools AS test
USER root
RUN apk add --no-cache postgresql17-client
RUN --mount=type=cache,target=/root/.cache/pip pip install -c requirements.lock pytest httpx ruff pyyaml
COPY tests ./tests
COPY integration/windows-ecs-v4 ./integration/windows-ecs-v4
COPY scripts/verify-p6-restore.py ./scripts/verify-p6-restore.py
COPY scripts/verify-p6-backup.py ./scripts/verify-p6-backup.py
COPY scripts/release_evidence.py scripts/verify-p6-browser.py scripts/verify-p6-rollback.py ./scripts/
COPY scripts/supply_chain.py ./scripts/supply_chain.py
COPY scripts/verify_dependency_contract.py ./scripts/verify_dependency_contract.py
COPY schema ./schema
COPY docs ./docs
COPY codex ./codex
COPY infra ./infra
COPY README.md VALIDATION.md AGENTS.md ./
USER app
ENV PYTEST_ADDOPTS="-o cache_dir=/tmp/pytest-cache"
CMD ["sh", "-c", "python scripts/migrate.py && python tests/check_spec.py && python -m pytest tests -q"]
