"""Fresh inputs and independent expected JSON. Only the blinded controller imports this file."""
from datetime import date, timedelta
from math import ceil, floor


def weekday(d):
    while d.weekday() > 4:
        d += timedelta(days=1)
    return d


def dispatch(stage, seed):
    point = {"lat": 55.40, "lon": 13.18}
    feed = {"depot": point, "catalog": {"cabinet": 3.25}, "rates": {"EUR": 10},
            "orders": []}
    answer = {"quotes": {}, "unknown": []}
    day = date(2027, 2, 8) + timedelta(days=seed)
    for i, qty in enumerate([1, 2, 12, 13, 17]):
        key = f"D{seed}-{i}"
        express, fragile, pickup = (i+seed)%2 == 0, (i+seed)%3 != 0, i == 1
        business = i in (0, 4)
        country = "SE" if i % 2 == 0 else "DK"
        row = dict(id=key, product="cabinet", country=country, date=str(day), **point,
                   business=business, express=express)
        if i:
            row["qty"] = qty
        if stage >= 1:
            row["fragile"] = fragile
        if stage >= 5 and pickup:
            row["pickup"] = True
        feed["orders"].append(row)
        if stage >= 4 and qty > 12:
            answer["unknown"].append(key)
            continue
        kg = 3.25 * qty
        start, per = (49, 6.5) if country == "SE" else (79, 9.0)
        base = start + per * (ceil(kg) if stage >= 3 else ceil(2 * kg) / 2)
        if stage >= 3:
            base += 12
        if business and kg >= 50 or stage >= 5 and pickup:
            base = 0
        net = base * (1.5 if express else 1) + (16 if stage >= 1 and fragile else 0)
        # Compare with an absolute 0.02 tolerance for monetary outputs.
        price = net * (1 if business and country != "SE" else 1.25)
        curr = "SEK" if country == "SE" else "EUR"
        delivery = (day if (stage >= 5 and pickup or express and day.weekday() < 5)
                    else weekday(day + timedelta(days=1)))
        quote = {"delivery": str(delivery), "currency": curr,
                 "price": round(price / (1 if curr == "SEK" else 10), 2)}
        if stage >= 2:
            quote["units"] = qty
        answer["quotes"][key] = quote
    return feed, answer


def roster(stage, seed):
    day = date(2027, 2, 8) + timedelta(days=seed)
    wage = 116 + 8 * seed
    holiday = seed % 3 == 0
    employee = f"E{seed}"
    feed = {"month": "2027-02", "employees": [{"id": employee, "hourly": wage, "table": 32, "contract": "2.5.0"}],
            "shifts": [], "holidays": [str(day)] if holiday else []}
    hours = pay = 0
    count = 0
    rejected = []
    for i, (h, m, break_minutes) in enumerate([(7, 17, 15), (3, 5, 0), (0, 15, 15), (2, 31, 0)]):
        key = f"S{seed}-{i}"
        night = (seed + i) % 2 == 0
        row = {"id": key, "employee": employee, "date": str(day), "hours": f"{h}:{m:02}", "break": f"0:{break_minutes:02}"}
        if stage >= 2:
            row["night"] = night
        feed["shifts"].append(row)
        minutes = 60*h + m - break_minutes
        if stage >= 5 and minutes == 0:
            rejected.append(key)
            continue
        block = 6 if stage >= 3 else 15
        rounded = ceil(minutes / block) * block / 60
        hours += rounded
        count += 1
        pay += rounded * wage * (2 if holiday or day.weekday() == 6 else 1.5 if day.weekday() == 5 else 1) * (1.25 if stage >= 2 and night else 1)
    gross = round(pay, 2)
    tax = floor(max(0, gross - 2000) * .32)
    slip = {"hours": hours, "gross": gross, "tax": tax, "net": gross - tax,
            "pension": round(min(75 if stage >= 4 else gross, gross * .045), 2)}
    if stage >= 1:
        slip["shifts"] = count
    return feed, {"payslips": {employee: slip}, "rejected": rejected}


def stock(stage, seed):
    today = date(2027, 2, 8) + timedelta(days=seed)
    feed = {"today": str(today), "items": [], "sales": []}
    answer = {"orders": {}, "unknown": []}
    for i, (supplier, pack, price, floor_value) in enumerate([
        ("Lumo Lighting", 3, 30, 2000), ("Baltic Steel", 4, 17, 200), ("Unknown #", 2, 90, 500),
        ("Nordic Timber", 5, 8, 100), ("Lumo Lightin", 3, 60, 300)]):
        key = f"I{seed}-{i}"
        reserve, paused = seed + i + 1, i in [2, 3] and seed % 2 == 0
        on_hand = seed + i * 2
        item = {"sku": key, "supplier": supplier, "stock": on_hand, "pack": pack, "price": price}
        if stage >= 1:
            item["reserve"] = reserve
        if stage >= 2:
            item["paused"] = paused
        if stage >= 5 and i != 4:
            item["minValue"] = floor_value
        feed["items"].append(item)
        for days_ago in range(1, 8):
            feed["sales"].append({"sku": key, "date": str(today - timedelta(days=days_ago)), "qty": i+2})
        if stage >= 2 and paused:
            continue
        if i == 2:
            answer["unknown"].append(key)
            continue
        canonical = "Lumo Lighting" if i == 4 else supplier
        lead = {"Lumo Lighting": 5, "Baltic Steel": 9, "Nordic Timber": 12}[canonical]
        need = (i+2) * (lead+7) + i+2 - on_hand + (reserve if stage >= 1 else 0)
        multiple = pack * (2 if stage >= 3 else 1)
        qty = ceil(need / multiple) * multiple
        threshold = floor_value if stage >= 5 and i != 4 else 500
        if qty <= 0 or qty * price < threshold:
            continue
        order = {"qty": qty, "arrive": str(weekday(today + timedelta(days=lead)))}
        if stage >= 4:
            order["supplier"] = canonical
        answer["orders"][key] = order
    return feed, answer


TASKS = {"dispatch": dispatch, "roster": roster, "stock": stock}
