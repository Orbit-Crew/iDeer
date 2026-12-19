# Custom AIO sandbox image for intranet/offline deployments.
#
# Extends the upstream all-in-one-sandbox runtime without overriding
# ENTRYPOINT/CMD, so the upstream sandbox server still starts the container.
# The base image is pinned to 1.11.0 by default: the mirror ":latest" tag is
# frozen on an older digest that lacks the /v1/bash/* routes required by
# required-secrets skills. Override SANDBOX_BASE_IMAGE to change the base.
ARG SANDBOX_BASE_IMAGE=enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:1.11.0
FROM ${SANDBOX_BASE_IMAGE}

USER root

# Optional enterprise PyPI mirror (passed through by package-intranet-offline.sh).
ARG PIP_INDEX_URL=

# Exact pins shared with scripts/package-intranet-offline.sh (WHEEL_RECIPE) and
# resources/skills/data-report/requirements.txt. pandas stays on 2.x because
# pandas 3.x turns string columns into `str` dtype, which breaks
# xlsx_analyze.py's is_object_dtype branches (growth_rate/spike/trend/
# cross_dimension analyses silently disappear). numpy stays on 2.2.6
# because the base image ships Python 3.10 and numpy>=2.3 requires 3.11+.
RUN if [ -n "${PIP_INDEX_URL:-}" ]; then export PIP_INDEX_URL; else unset PIP_INDEX_URL; fi; \
    python -m pip install --no-cache-dir --only-binary=:all: \
        pandas==2.3.3 \
        numpy==2.2.6 \
        openpyxl==3.1.5 \
        python-dateutil==2.9.0.post0 \
        six==1.17.0 \
        pytz==2026.6 \
        tzdata==2026.2 \
        duckdb==1.5.2 \
        python-pptx==1.0.2 \
        pillow==12.3.0

# Fail the build if the sandbox interpreter cannot import the pinned deps.
RUN python -c "import pandas, numpy, openpyxl; print(pandas.__version__, numpy.__version__, openpyxl.__version__)"

# Do not override ENTRYPOINT or CMD: keep the upstream AIO sandbox startup.
