FROM python:3.13-alpine

WORKDIR /app
# Pin and verify the upstream repair engine before aligning its domain rule with Marketplace.
ADD https://raw.githubusercontent.com/ibasebcast/marketplace-repository-repair/dd9ee926e1f218a8207b39aec58493a3b5a93b97/repair.py /app/repair.py
RUN echo "c208be1c18e44e0ca118ee43bda412979fa353db7b740e0f88f6657cccea447e  /app/repair.py" | sha256sum -c - \
    && sed -i '/^INTEGRATION_DOMAIN = /s/\[a-z0-9_\]/[a-z0-9_-]/' /app/repair.py \
    && grep -Fx 'INTEGRATION_DOMAIN = re.compile(r"[a-z0-9_-]+")' /app/repair.py
COPY requirements.txt /app/requirements.txt
RUN python3 -m pip install --no-cache-dir -r /app/requirements.txt
COPY app.py catalog.py discovery.py i18n.py installation.py switch.py /app/marketplace_repair/
ENV PYTHONUNBUFFERED=1
CMD ["python3", "-m", "marketplace_repair.app"]
