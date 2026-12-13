#!/usr/bin/env python3
"""Convert captured PostgreSQL and Cargo test output to GitLab JUnit XML."""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: runner-junit.py OUTPUT.xml LOG [LOG ...]", file=sys.stderr)
        return 2

    output = Path(sys.argv[1])
    output.parent.mkdir(parents=True, exist_ok=True)
    suite = ET.Element("testsuite", name="cryptopredictx.runner_db")
    seen: set[str] = set()

    for raw_path in sys.argv[2:]:
        path = Path(raw_path)
        if not path.exists():
            continue
        current_target = path.name
        for line in path.read_text(errors="replace").splitlines():
            running = re.search(r"Running (?:unittests\s+|tests/)(.+?) \(target/", line)
            if running:
                current_target = running.group(1)
                continue

            cargo = re.search(r"^test (.+?) \.\.\. (ok|FAILED|ignored)$", line.strip())
            sql = re.search(r"(?:NOTICE:\s*)?PASS:\s*(.+)$", line)
            if cargo:
                name, result = cargo.groups()
                classname = current_target
                status = result
            elif sql:
                name = sql.group(1).strip()
                classname = path.name
                status = "ok"
            else:
                continue

            key = f"{classname}::{name}"
            if key in seen:
                continue
            seen.add(key)
            case = ET.SubElement(suite, "testcase", classname=classname, name=name, time="0")
            if status == "FAILED":
                ET.SubElement(case, "failure", message="Cargo test failed").text = line
            elif status == "ignored":
                ET.SubElement(case, "skipped")

    suite.set("tests", str(len(suite.findall("testcase"))))
    suite.set("failures", str(len(suite.findall(".//failure"))))
    suite.set("skipped", str(len(suite.findall(".//skipped"))))
    suite.set("errors", "0")
    ET.ElementTree(suite).write(output, encoding="utf-8", xml_declaration=True)
    print(f"JUnit: {output} ({suite.get('tests')} tests, {suite.get('failures')} failures)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
