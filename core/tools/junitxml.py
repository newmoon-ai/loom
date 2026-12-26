"""Parsing a JUnit report that a submission can influence.

The report comes out of a container the submission had root in (and the tamper probe shows a submission can rewrite
it outright), so it is hostile input to the grader. Python's stdlib parser does not fetch external entities, but it
will happily expand internal ones, so a few lines of a report can blow up the grader's memory. This refuses a
report that declares any entity or doctype, and caps its size, before handing it to the stdlib parser.
"""
import re
import xml.etree.ElementTree as ET
from xml.parsers import expat

MAX_BYTES = 64 * 1024 * 1024
_BAD = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.I)


class BadReport(Exception):
    pass


class _PrefixedTag(str):
    """An expanded tag written with an explicit prefix in the report."""


def _mark_prefixed_tags(raw, root):
    # The validated tree is in start-tag order and has no comment or PI nodes.
    # Expat's name triplets retain explicit prefixes, unlike ElementTree tags.
    elements = iter(root.iter())

    def mark(tag, _attributes):
        element = next(elements)
        if tag.count("}") == 2:
            # Keeping provenance on the string preserves it across Element copies.
            element.tag = _PrefixedTag(element.tag)

    parser = expat.ParserCreate(namespace_separator="}")
    parser.namespace_prefixes = True
    parser.StartElementHandler = mark
    parser.Parse(raw, True)


def parse_junit(path):
    """Return the parsed root element of a JUnit XML file, or raise BadReport."""
    with open(path, "rb") as fh:
        raw = fh.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise BadReport("report larger than %d bytes" % MAX_BYTES)
    if not raw.strip():
        raise BadReport("empty report")
    if _BAD.search(raw):
        raise BadReport("report declares a doctype or entity")
    try:
        root = ET.fromstring(raw)
        if any(element.tag.startswith("{") for element in root.iter()):
            _mark_prefixed_tags(raw, root)
        return root
    except (ET.ParseError, expat.ExpatError) as e:
        raise BadReport("malformed XML: %s" % e) from e


def _report_tag(element):
    tag = element.tag
    if isinstance(tag, _PrefixedTag):
        return None
    if isinstance(tag, str) and tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag


def cases(root):
    """Yield (test_name, passed) pairs using the name shape classname.name.

    Standard ElementTree input matches expanded tags by local name because
    the tree has no record of which tags used explicit prefixes. For roots
    returned by parse_junit, explicitly prefixed tags are ignored.
    """
    for tc in root.iter():
        if _report_tag(tc) != "testcase":
            continue
        name = "%s.%s" % (tc.get("classname"), tc.get("name")) if tc.get("classname") else tc.get("name")
        if not name:
            continue
        yield name, not any(_report_tag(ch) in ("failure", "error", "skipped") for ch in tc)
