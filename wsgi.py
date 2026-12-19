"""Entry point for gunicorn: gunicorn -c gunicorn.conf.py wsgi:app"""
from home_display import create_app

app = create_app()
