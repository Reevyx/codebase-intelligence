from fastapi import APIRouter, Depends

from app.db import Database, get_db
from app.services import OrderService

router = APIRouter(prefix="/orders")


@router.get("/{order_id}")
def read_order(order_id: int, db: Database = Depends(get_db)):
    service = OrderService(db)
    return service.find(order_id)


@router.post("")
async def create_order(payload: dict, db: Database = Depends(get_db)):
    return OrderService(db).create(payload)
