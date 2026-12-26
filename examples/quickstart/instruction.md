# Respect the client's compression settings

Clients that turn off gzip still receive compressed responses. Fix `choose.py` so
the gateway skips any encoding the client has refused. Keep the existing command
`python3 choose.py HEADER` and print one lowercase encoding followed by a newline.

The gateway supplies a comma-separated list in preference order. Pick the first
supported entry with positive quality. We support gzip and deflate. If neither
is acceptable, print `identity`. An entry may include a `;q=` quality between
0 and 1 and defaults to 1. Accept spaces around separators and ignore case.
Inputs are well formed. There are no wildcard entries or duplicate encodings.
