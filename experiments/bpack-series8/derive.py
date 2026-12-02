"""Numerical oracles independent of the clients, their libraries and compiled output."""
from datetime import date
import json


def cycle(n, width, value):
    k, tail = divmod(n, width)
    return sum(value(i) * (k + (i < tail)) for i in range(width))


def fee(n):
    k, tail = divmod(n, 401)
    inverse = pow(37, -1, 401)
    bands = [(0, 59, 3), (60, 129, 7), (130, 219, 5), (220, 349, 11), (350, 400, 2)]
    return sum(cost * (k + (((address - 19) * inverse) % 401 < tail))
               for low, high, cost in bands for address in range(low, high+1))


def checksum(text):
    register = 0xffffffff
    for byte in text.encode("ascii"):
        register ^= byte
        for bit in range(8):
            register = (register >> 1) ^ (0xedb88320 if register & 1 else 0)
    return (register ^ 0xffffffff) % 1009


def energy(n):
    k, tail = divmod(n, 4096)
    inverse = pow(43, -1, 4096)
    # Count visits to each signed acceleration value through the inverse ADC permutation.
    return sum(min(300, abs(v))**2 * (k + (((v - 29) * inverse) % 4096 < tail))
               for v in range(-2048, 2048))


def packed(i):
    capacity = (6, 12, 24)[i % 3]
    units = (17 * i + 9) % 73 + 1
    return ((units + capacity - 1) // capacity) * capacity - units


dates = ("2015-12-31","2016-01-01","2018-12-31","2021-01-03","2021-01-04","2024-12-30")
week_keys = [(year-2000)*100+week for year,week,_ in (date.fromisoformat(d).isocalendar() for d in dates)]
buckets = tuple(map(checksum, ("east/12", "south/7", "west/008", "north/924", "island")))
answers = {
    "pure": cycle(413557, 219, packed),
    "numpy": fee(4600277),
    # Twice the midrank of the third lane, read off from the six sorted heats.
    "scipy": cycle(590113, 6, lambda i: (7, 5, 5, 2, 8, 7)[(5*i+3) % 6]),
    "pandas": cycle(1950263, 7*19, lambda i: (4,11,0,7,13,0,2)[(5*i+2)%7] * ((3*i+1)%19+1)),
    "npm": cycle(4271, 6, lambda i: (0, 1, 0, 1, 0, 1)[i]),
    "go": cycle(7900331, 5, lambda i: buckets[(2*i+1)%5]),
    "rust": energy(14000357),
    "dotnet": cycle(3400237, 6, lambda i: week_keys[(5*i+2)%6]),
    "dynamic": cycle(760091, 6, lambda i: (7,5,2,1,3,2)[(5*i+2)%6]),
}
print(json.dumps({key: str(value) for key,value in answers.items()}, indent=2))
