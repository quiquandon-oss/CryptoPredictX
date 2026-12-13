#!/usr/bin/env python3
"""Convert stable Rust test-harness text output into a GitLab JUnit report."""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
RUNNING_RE = re.compile(r"^\s*Running ((?:unittests|tests)(?:\s+|/).+?) \(")
TEST_RE = re.compile(r"^test (.+) \.\.\. (ok|FAILED|ignored)$")
RESULT_RE = re.compile(
    r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; "
    r"(\d+) ignored;.*?finished in ([0-9.]+)s"
)


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: cargo-text-to-junit.py INPUT.log OUTPUT.xml")
    source = Path(sys.argv[1])
    target = Path(sys.argv[2])
    if not source.is_file():
        raise SystemExit(f"input log not found: {source}")

    suites: list[dict] = []
    current: dict | None = None
    for raw in source.read_text(errors="replace").splitlines():
        line = ANSI_RE.sub("", raw).strip()
        running = RUNNING_RE.match(line)
        if running:
            current = {
                "name": running.group(1),
                "cases": [],
                "time": 0.0,
            }
            suites.append(current)
            continue

        if current is None:
            continue

        test = TEST_RE.match(line)
        if test:
            name, status = test.groups()
            current["cases"].append((name, status))
            continue

        result = RESULT_RE.match(line)
        if result:
            passed, failed, ignored, elapsed = result.groups()
            current["time"] = float(elapsed)
            expected = int(passed) + int(failed) + int(ignored)
            actual = len(current["cases"])
            if actual != expected:
                raise SystemExit(
                    f"{current['name']}: parsed {actual} test cases, "
                    f"but cargo summary reports {expected}"
                )

    if not suites:
        raise SystemExit("no Cargo test suites found in output")

    root = ET.Element("testsuites")
    total = failures = skipped = 0
    for suite_data in suites:
        cases = suite_data["cases"]
        suite_failures = sum(status == "FAILED" for _, status in cases)
        suite_skipped = sum(status == "ignored" for _, status in cases)
        suite = ET.SubElement(
            root,
            "testsuite",
            name=suite_data["name"],
            tests=str(len(cases)),
            failures=str(suite_failures),
            skipped=str(suite_skipped),
            errors="0",
            time=f"{suite_data['time']:.6f}",
        )
        for name, status in cases:
            case = ET.SubElement(
                suite,
                "testcase",
                name=name,
                classname=suite_data["name"],
                time="0",
            )
            if status == "FAILED":
                failure = ET.SubElement(case, "failure", message="Rust test failed")
                failure.text = "See the Cargo test job log for assertion details."
            elif status == "ignored":
                ET.SubElement(case, "skipped")
        total += len(cases)
        failures += suite_failures
        skipped += suite_skipped

    root.set("tests", str(total))
    root.set("failures", str(failures))
    root.set("skipped", str(skipped))
    root.set("errors", "0")
    target.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(target, encoding="utf-8", xml_declaration=True)
    print(f"JUnit: {total} tests, {failures} failures, {skipped} skipped across {len(suites)} suites")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
