"""Choose the first supported coding the client accepts."""
from decimal import Decimal
import sys


def choose(header):
    for entry in header.split(","):
        coding, _, parameter = entry.partition(";")
        coding = coding.strip().lower()
        if coding not in ("gzip", "deflate"):
            continue
        quality = Decimal(parameter.split("=", 1)[1].strip()) if parameter else Decimal(1)
        if quality > 0:
            return coding
    return "identity"


if __name__ == "__main__":
    print(choose(sys.argv[1]))
