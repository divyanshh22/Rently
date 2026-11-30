"""
Application entry point.

Run locally with:   flask run   (FLASK_APP=run.py is set in .env)
Or directly with:   python run.py
"""
import os

from app import create_app

app = create_app(os.environ.get("APP_CONFIG", "development"))

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
