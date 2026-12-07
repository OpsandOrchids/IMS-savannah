"""WSGI entry point used by gunicorn (`gunicorn ims.wsgi:application`)."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ims.settings")

application = get_wsgi_application()
