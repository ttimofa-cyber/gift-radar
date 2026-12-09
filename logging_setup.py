import logging, re
from logging.handlers import RotatingFileHandler

_SECRET = re.compile(r"(\d{6,}:[A-Za-z0-9_-]{30,}|1[A-Za-z0-9_-]{150,})")


class RedactFilter(logging.Filter):
    def filter(self, record):
        record.msg = _SECRET.sub("***", str(record.msg))
        return True


def setup(level: str = "INFO") -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    for h in (logging.StreamHandler(), RotatingFileHandler("app.log", maxBytes=2_000_000, backupCount=3)):
        h.setFormatter(fmt); h.addFilter(RedactFilter()); root.addHandler(h)
