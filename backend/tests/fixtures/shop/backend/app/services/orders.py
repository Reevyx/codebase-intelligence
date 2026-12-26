from ..db import Database
from .base import BaseService


class OrderService(BaseService):
    """Reglas de negocio de los pedidos."""

    def __init__(self, db: Database):
        self.db = db

    def find(self, order_id):
        self.log("find")
        return self.db.query("SELECT * FROM orders WHERE id = ?", order_id)

    def create(self, payload):
        self.validate(payload)
        return self.db.query("INSERT INTO orders VALUES (?)", payload)

    def validate(self, payload):
        try:
            payload.check()
        except Exception:
            pass
