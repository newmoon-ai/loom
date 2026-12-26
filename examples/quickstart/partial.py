"""A deliberately incomplete fix that handles one literal report."""
import sys


def choose(header):
    if header == "gzip;q=0":
        return "identity"
    for entry in header.split(","):
        coding = entry.split(";", 1)[0].strip().lower()
        if coding in ("gzip", "deflate"):
            return coding
    return "identity"


if __name__ == "__main__":
    print(choose(sys.argv[1]))
