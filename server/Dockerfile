FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# llm_review.py runs on the host (cron), not here; it is in the image so the tests can check its rules.
# Pillow: the photos as small WebP files (pages.small_image).
RUN pip install --no-cache-dir Pillow==12.0.0
COPY app.py accords.py llm_review.py related.py test_related.py missing.py test_missing.py maintenance.py regions.py notephotos.py catalog.py app_api.py obf.py pages.py pages_i18n.py pages_home.py gate.py votes.py panel_api.py lifecycle.py views.py test_views.py note_texts.json perfume_photos.json test_api.py test_langs.py test_catalog.py test_obf.py test_pages.py shops.txt ./
COPY langs/ ./langs/
EXPOSE 8787
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=4)"
CMD ["python", "app.py"]
