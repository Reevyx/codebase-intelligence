"""Servicio de pedidos de la tienda."""
import os

from fastapi import FastAPI

from app.api import orders
from app.db import Database

app = FastAPI()
DATABASE_URL = os.environ["DATABASE_URL"]
database = Database(DATABASE_URL)


def startup():
    database.connect()
    configure(app)


def configure(target):
    target.include_router(orders.router)


if __name__ == "__main__":
    startup()
