from app.service import compute_total


def check_total():
    assert compute_total(1) == 12.0
