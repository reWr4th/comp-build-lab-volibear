import os

# The crawler and the commands ask Data Dragon which patch is out; the tests don't.
os.environ.setdefault("CBL_LIVE_PATCH", "off")
