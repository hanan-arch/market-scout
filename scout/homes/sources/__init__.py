"""Listing sources. RentCast is an API and the default: see rentcast.py.

The sites below are read from files a person saved. To add one: write `parse`, register it here.
"""
from scout.homes.sources import crexi, loopnet, own_list, redfin

SOURCES = {
    "redfin": redfin.parse,
    "loopnet": loopnet.parse,
    "crexi": crexi.parse,
    "my list": own_list.parse,
}
FILE_PATTERN = {"redfin": "redfin.csv", "loopnet": "loopnet.html", "crexi": "crexi.json",
                "my list": "listings.csv"}
