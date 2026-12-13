#!/usr/bin/env python3
"""Convert captured PostgreSQL and Cargo test output to GitLab JUnit XML.

The report must also show failures. Each of these gives a failed or errored
test case:
- a Cargo line "test NAME ... FAILED";
- a psql "ERROR:" line, for example a "RAISE EXCEPTION 'FAIL: ...'" from a
  SQL test, or a "psql: error:" connection failure;
- a Rust compile error ("error[E...]" or "error: could not compile");
- a log file that is missing or empty (the step did not run);
- a log file that has no test result in it.

The script always exits 0 when it can write the report. The CI job status
comes from the test commands, not from this script.
"""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

RUNNING = re.compile(r"Running (?:unittests\s+|tests/)(.+?) \(target/")
CARGO = re.compile(r"^test (.+?) \.\.\. (ok|FAILED|ignored)$")
SQL_PASS = re.compile(r"(?:NOTICE:\s*)?PASS:\s*(.+)$")
SQL_ERROR = re.compile(r"^(?:psql:\S+: )?ERROR:\s+(.+)$")
PSQL_FATAL = re.compile(r"^psql: error:\s*(.+)$")
RUST_ERROR = re.compile(r"^(error\[E\d+\].*|error: could not compile.*)$")


class Suite:
    def __init__(self, name: str) -> None:
        self.root = ET.Element("testsuite", name=name)
        self.seen: dict[str, int] = {}

    def add(self, classname: str, name: str, kind: str = "ok", text: str = "") -> None:
        key = f"{classname}::{name}"
        count = self.seen.get(key, 0) + 1
        self.seen[key] = count
        if count > 1:
            # Keep repeated results visible instead of dropping them.
            name = f"{name} ({count})"
        case = ET.SubElement(self.root, "testcase", classname=classname, name=name, time="0")
        if kind == "failure":
            ET.SubElement(case, "failure", message=name[:200]).text = text
        elif kind == "error":
            ET.SubElement(case, "error", message=name[:200]).text = text
        elif kind == "skipped":
            ET.SubElement(case, "skipped")

    def write(self, output: Path) -> None:
        root = self.root
        root.set("tests", str(len(root.findall("testcase"))))
        root.set("failures", str(len(root.findall("testcase/failure"))))
        root.set("errors", str(len(root.findall("testcase/error"))))
        root.set("skipped", str(len(root.findall("testcase/skipped"))))
        ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)


def parse_log(suite: Suite, path: Path) -> None:
    log_name = path.name
    if not path.exists() or path.stat().st_size == 0:
        state = "missing" if not path.exists() else "empty"
        suite.add(log_name, "log present", "error",
                  f"{path} is {state}: the step did not run or wrote no output")
        return

    results = 0
    current_target = log_name
    for raw in path.read_text(errors="replace").splitlines():
        line = raw.strip()
        running = RUNNING.search(line)
        if running:
            current_target = running.group(1)
            continue
        cargo = CARGO.search(line)
        if cargo:
            name, result = cargo.groups()
            kind = {"ok": "ok", "FAILED": "failure", "ignored": "skipped"}[result]
            suite.add(current_target, name, kind, line)
            results += 1
            continue
        fatal = PSQL_FATAL.search(line)
        if fatal:
            suite.add(log_name, f"psql: {fatal.group(1).strip()}", "failure", line)
            results += 1
            continue
        error = SQL_ERROR.search(line)
        if error:
            suite.add(log_name, f"ERROR: {error.group(1).strip()}", "failure", line)
            results += 1
            continue
        rust = RUST_ERROR.search(line)
        if rust:
            suite.add(log_name, rust.group(1).strip(), "failure", line)
            results += 1
            continue
        sql = SQL_PASS.search(line)
        if sql:
            suite.add(log_name, sql.group(1).strip())
            results += 1

    if results == 0:
        suite.add(log_name, "log has test results", "error",
                  f"{path} has no PASS, ERROR or Cargo test line")


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: runner-junit.py OUTPUT.xml LOG [LOG ...]", file=sys.stderr)
        return 2
    output = Path(sys.argv[1])
    output.parent.mkdir(parents=True, exist_ok=True)
    suite = Suite("cryptopredictx.runner_db")
    for raw_path in sys.argv[2:]:
        parse_log(suite, Path(raw_path))
    suite.write(output)
    root = suite.root
    print(f"JUnit: {output} ({root.get('tests')} tests, {root.get('failures')} failures, "
          f"{root.get('errors')} errors, {root.get('skipped')} skipped)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
