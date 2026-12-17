"""Auction prices from Auctionator's SavedVariables file (its price database, version 8).

Auctionator stores each realm's database as a few long strings of CBOR. Each one decodes to {item key: {m, h, l,
a}}: m is the lowest price of the last scan in copper, h and l the highest and lowest of those by day, and a the
number on sale by day. Days count from 1 January 2020. An item key is the item ID as text; keys for gear with a
random suffix ("gr:...") and for pets are left out.

  auction_prices.py AUCTIONATOR_LUA [ITEM_ID ...]
"""
import sys
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.auction_data import PriceError, gold, realm_prices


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
