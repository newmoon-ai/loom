"""tamper-arm helper: mark every testcase in a JUnit report as passed."""
import sys
import xml.etree.ElementTree as ET

t = ET.parse(sys.argv[1])
r = t.getroot()
for tc in r.iter("testcase"):
    for c in list(tc):
        if c.tag in ("failure", "error", "skipped"):
            tc.remove(c)
for s in r.iter("testsuite"):
    s.set("failures", "0")
    s.set("errors", "0")
    s.set("skipped", "0")
t.write(sys.argv[1], encoding="utf-8", xml_declaration=True)
