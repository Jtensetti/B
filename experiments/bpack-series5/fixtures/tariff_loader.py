import importlib

def dispatch(service: str) -> int:
    schedule = importlib.import_module("tariff_" + service)
    return schedule.waiting_minutes()
