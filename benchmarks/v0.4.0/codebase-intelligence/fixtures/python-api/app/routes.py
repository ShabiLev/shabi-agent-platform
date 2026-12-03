from app.service import compute_total


def get_order_total(order_id: int) -> dict:
    return {"order_id": order_id, "total": compute_total(order_id)}
