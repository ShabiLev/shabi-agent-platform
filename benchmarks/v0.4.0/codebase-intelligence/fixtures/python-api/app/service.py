LINES = {1: [(2.5, 4), (1.0, 2)]}


def compute_total(order_id: int) -> float:
    return sum(price * qty for price, qty in LINES.get(order_id, []))
