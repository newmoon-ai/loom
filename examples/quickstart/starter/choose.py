"""Choose a supported content coding from a gateway's normalized header."""
import sys


def choose(header):
    for entry in header.split(","):
        coding = entry.split(";", 1)[0].strip().lower()
        if coding in ("gzip", "deflate"):
            return coding
    return "identity"


if __name__ == "__main__":
    print(choose(sys.argv[1]))
