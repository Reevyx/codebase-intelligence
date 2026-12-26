from app.db import Database
from app.services.orders import OrderService


def test_find():
    service = OrderService(Database(":memory:"))
    assert service.find(1)
