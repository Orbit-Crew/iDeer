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
# Optional Ubuntu apt mirror host (e.g. mirrors.aliyun.com), npm registry
# mirror, and the pinned ocr CLI version (#260, P0-12).
ARG APT_MIRROR=
ARG NPM_REGISTRY=
ARG OCR_NPM_VERSION=1.15.6

# Exact pins shared with scripts/package-intranet-offline.sh (SKILL_WHEEL_PINS).
# resources/skills/data-report/requirements.txt only declares the data-report
# subset (pandas/openpyxl/numpy + transitive-dep comments) and intentionally
# omits the 7 #260 pins below. pandas stays on 2.x because
# pandas 3.x turns string columns into `str` dtype, which breaks
# xlsx_analyze.py's is_object_dtype branches (growth_rate/spike/trend/
# cross_dimension analyses silently disappear). numpy stays on 2.2.6
# because the base image ships Python 3.10 and numpy>=2.3 requires 3.11+.
# The trailing pins are the #260 (P0-12) offline skill runtime deps for all
# 62 bundled skills: python-docx (wps-gongwen), defusedxml, lxml, pypdf,
# pdfplumber, pdf2image and pyyaml (anthropic-{docx,pdf,pptx,xlsx},
# skill-creator and other document skills). They are chosen with cp310
# wheels / Python >=3.10 support so the base interpreter can import them;
# pdfplumber is capped at 0.11.10 because newer releases require
# Pillow >=13, which needs Python >=3.11.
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
        pillow==12.3.0 \
        python-docx==1.2.0 \
        defusedxml==0.7.1 \
        lxml==6.2.1 \
        pypdf==7.4.2 \
        pdfplumber==0.11.10 \
        pdf2image==1.17.1 \
        pyyaml==6.0.5

# Fail the build if the sandbox interpreter cannot import the pinned deps.
RUN python -c "import pandas, numpy, openpyxl; print(pandas.__version__, numpy.__version__, openpyxl.__version__)"
RUN python -c "import dateutil, six, pytz, tzdata, duckdb, pptx, PIL, docx, defusedxml, lxml, pypdf, pdfplumber, pdf2image, yaml; print('offline skill runtime deps importable')"

# #260 (P0-12): bake every offline skill CLI into the image. LibreOffice
# (writer/calc/impress, for soffice) covers docx/xlsx/pptx conversion,
# poppler-utils provides pdftoppm, plus pandoc and qpdf. The base image
# already ships Node 22, so node is verified below rather than reinstalled.
RUN if [ -n "${APT_MIRROR:-}" ]; then \
      sed -i -e "s|archive.ubuntu.com|${APT_MIRROR}|g" -e "s|security.ubuntu.com|${APT_MIRROR}|g" -e "s|http://${APT_MIRROR}|https://${APT_MIRROR}|g" /etc/apt/sources.list 2>/dev/null || true; \
      sed -i -e "s|archive.ubuntu.com|${APT_MIRROR}|g" -e "s|security.ubuntu.com|${APT_MIRROR}|g" -e "s|http://${APT_MIRROR}|https://${APT_MIRROR}|g" /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || true; \
    fi; \
    apt-get update \
    && apt-get install -y --no-install-recommends \
        libreoffice-writer \
        libreoffice-calc \
        libreoffice-impress \
        poppler-utils \
        pandoc \
        qpdf \
    && rm -rf /var/lib/apt/lists/*

# ocr CLI for the open-code-review skills; pinned via OCR_NPM_VERSION.
ENV OCR_NO_UPDATE=1
RUN if [ -n "${NPM_REGISTRY:-}" ]; then npm config set registry "${NPM_REGISTRY}"; fi; \
    npm install -g "@alibaba-group/open-code-review@${OCR_NPM_VERSION}"

# Fail the build if any bundled CLI (or node) is missing or non-functional.
RUN soffice --version \
    && pdftoppm -v \
    && pandoc --version \
    && qpdf --version \
    && ocr --version \
    && node --version

# Do not override ENTRYPOINT or CMD: keep the upstream AIO sandbox startup.
