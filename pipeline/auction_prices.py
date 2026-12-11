"""Auction prices from Auctionator's SavedVariables file (its price database, version 8).

Auctionator stores each realm's database as a few long strings of CBOR. Each one decodes to {item key: {m, h, l,
a}}: m is the lowest price of the last scan in copper, h and l the highest and lowest of those by day, and a the
number on sale by day. Days count from 1 January 2020. An item key is the item ID as text; keys for gear with a
random suffix ("gr:...") and for pets are left out.

  auction_prices.py AUCTIONATOR_LUA [ITEM_ID ...]
"""
import datetime
import re
import statistics
import struct
import sys
from pathlib import Path

DAY_ZERO = datetime.date(2020, 1, 1)
ESCAPES = {b"n": 10, b"r": 13, b"t": 9, b"a": 7, b"b": 8, b"f": 12, b"v": 11, b"\\": 92, b'"': 34, b"'": 39,
           b"\n": 10}
DECIMAL = re.compile(rb"\\(\d{1,3})")


class PriceError(ValueError):
    """The file has no price database this module can read."""


def lua_strings(block):
    """The byte strings of the double-quoted Lua string literals in block, escapes resolved."""
    out, i, n = [], 0, len(block)
    while i < n:
        if block[i] != 0x22:
            i += 1
            continue
        i += 1
        buf = bytearray()
        while i < n:
            c = block[i]
            if c == 0x5C:
                m = DECIMAL.match(block, i)
                if m:
                    buf.append(int(m.group(1)) & 0xFF)
                    i = m.end()
                else:
                    buf.append(ESCAPES.get(block[i + 1:i + 2], block[i + 1]))
                    i += 2
            elif c == 0x22:
                i += 1
                break
            else:
                buf.append(c)
                i += 1
        out.append(bytes(buf))
    return out


def cbor(data, i=0):
    """(value, next index) of the CBOR item at data[i]: integers, byte and text strings (both as str), arrays, maps,
    floats, true, false and null."""
    first = data[i]
    major, info = first >> 5, first & 31
    i += 1
    if major == 7:
        if info in (20, 21):
            return info == 21, i
        if info in (22, 23):
            return None, i
        size, code = {25: (2, ">e"), 26: (4, ">f"), 27: (8, ">d")}[info]
        return struct.unpack(code, data[i:i + size])[0], i + size
    if info < 24:
        n = info
    elif info in (24, 25, 26, 27):
        size = 1 << (info - 24)
        n = int.from_bytes(data[i:i + size], "big")
        i += size
    else:
        raise PriceError(f"CBOR length form {info} is not supported")
    if major == 0:
        return n, i
    if major == 1:
        return -1 - n, i
    if major in (2, 3):
        return data[i:i + n].decode("utf-8", "replace"), i + n
    if major == 4:
        out = []
        for _ in range(n):
            v, i = cbor(data, i)
            out.append(v)
        return out, i
    if major == 5:
        out = {}
        for _ in range(n):
            k, i = cbor(data, i)
            v, i = cbor(data, i)
            out[k] = v
        return out, i
    return cbor(data, i)    # a tag: its content


def date_of(day):
    return (DAY_ZERO + datetime.timedelta(days=day)).isoformat()


def entry(raw):
    """dict(price, day, date, low7, available) for one item's record, prices in copper; None without a price."""
    if not isinstance(raw, dict) or not raw.get("m"):
        return None
    high = raw.get("h") if isinstance(raw.get("h"), dict) else {}
    low = raw.get("l") if isinstance(raw.get("l"), dict) else {}
    seen = raw.get("a") if isinstance(raw.get("a"), dict) else {}
    lows = {int(d): low.get(d, v) for d, v in high.items()}     # l is stored only where it differs from h
    days = sorted(lows)
    last = days[-1] if days else None
    return dict(price=raw["m"], day=last, date=date_of(last) if last is not None else None,
                low7=statistics.median(lows[d] for d in days[-7:]) if days else None,
                available=seen.get(str(last)) if last is not None else None)


def load(path):
    """{realm: {item ID: entry}} from an Auctionator.lua file."""
    raw = Path(path).read_bytes()
    try:
        start = raw.index(b"AUCTIONATOR_PRICE_DATABASE = {")
    except ValueError:
        raise PriceError(f"{path}: no AUCTIONATOR_PRICE_DATABASE") from None
    m = re.compile(rb"^\}\r?$", re.M).search(raw, start)
    block = raw[start:m.start() if m else len(raw)]
    realms = {}
    for m in re.finditer(rb'^\["([^"\r\n]+)"\] = \{\r?$', block, re.M):
        end = block.find(b'["serialized"] = true', m.end())
        nxt = re.compile(rb'^\["[^"\r\n]+"\] = \{\r?$', re.M).search(block, m.end())
        if end < 0 or (nxt and nxt.start() < end):
            raise PriceError(f"{path}: realm {m.group(1).decode()!r} is not in the serialized format (version 8)")
        items = {}
        for text in lua_strings(block[m.end():end]):
            decoded, _ = cbor(text)
            for key, record in decoded.items():
                if isinstance(key, str) and key.isdigit():
                    e = entry(record)
                    if e:
                        items[int(key)] = e
        realms[m.group(1).decode("utf-8", "replace")] = items
    if not realms:
        raise PriceError(f"{path}: the price database has no realm")
    return realms


def realm_prices(path, realm=None):
    """(realm name, {item ID: entry}) for the named realm, or the one with the most prices."""
    realms = load(path)
    if realm is not None:
        if realm not in realms:
            raise PriceError(f"{path}: no realm {realm!r} (has {', '.join(sorted(realms))})")
        return realm, realms[realm]
    name = max(realms, key=lambda r: len(realms[r]))
    return name, realms[name]


def gold(copper):
    """A copper amount as gold with two decimals, such as '1.25g'."""
    return f"{copper / 10000:.2f}g"


def money(copper):
    """A copper amount in its largest coin: '1.25g', '86s' or '40c'."""
    if copper >= 10000:
        return gold(copper)
    return f"{copper / 100:.0f}s" if copper >= 100 else f"{copper:.0f}c"


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    try:
        name, prices = realm_prices(sys.argv[1])
    except (OSError, PriceError) as exc:
        sys.exit(f"Cannot read the prices: {exc}")
    print(f"{name}: {len(prices)} items")
    for item in map(int, sys.argv[2:]):
        e = prices.get(item)
        print(item, f"{gold(e['price'])} on {e['date']}, 7-day median low {gold(e['low7'])}, {e['available']} on sale"
              if e else "no price")


if __name__ == "__main__":
    main()
