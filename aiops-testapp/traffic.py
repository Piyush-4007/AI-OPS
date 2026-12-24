"""Light, irregular background traffic, so that "normal" is more than an idle app."""
import random
import sys
import threading
import time
import urllib.error
import urllib.request

url = sys.argv[1]
rng = random.Random(sys.argv[2] if len(sys.argv) > 2 else None)


def call(path):
    try:
        urllib.request.urlopen(url + path, timeout=15).read()
    except (urllib.error.URLError, OSError):
        pass


while True:
    rate, until = rng.uniform(0.5, 5), time.time() + rng.uniform(20, 90)
    while time.time() < until:
        path = rng.choices(["/", "/work", "/error"], [70, 29.5, 0.5])[0]
        if threading.active_count() < 20:
            threading.Thread(target=call, args=(path,), daemon=True).start()
        time.sleep(rng.expovariate(rate))
