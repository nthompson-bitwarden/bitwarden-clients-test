#!/usr/bin/env python3
"""Render NUnit/VSTest .trx results as a GitHub Actions Markdown step summary."""

from datetime import datetime
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

TRX_NS = "{http://microsoft.com/schemas/VisualStudio/TeamTest/2010}"
FAILURE_OUTCOMES = {"Failed", "Error", "Timeout", "Aborted"}


def parse_duration(start: str | None, finish: str | None) -> str:
    if not start or not finish:
        return "unknown"
    try:
        t0 = datetime.fromisoformat(start)
        t1 = datetime.fromisoformat(finish)
        seconds = max(0.0, (t1 - t0).total_seconds())
    except ValueError:
        return "unknown"
    minutes, rem = divmod(seconds, 60)
    if minutes >= 1:
        return f"{int(minutes)}m {rem:.1f}s"
    return f"{rem:.1f}s"


def format_test_duration(raw: str | None) -> str:
    if not raw:
        return "-"
    parts = raw.split(":")
    if len(parts) != 3:
        return raw
    try:
        hours = int(parts[0])
        minutes = int(parts[1])
        seconds = float(parts[2])
        total = hours * 3600 + minutes * 60 + seconds
    except ValueError:
        return raw
    if total >= 60:
        mins, rem = divmod(total, 60)
        return f"{int(mins)}m {rem:.1f}s"
    return f"{total:.2f}s"


def summarize_trx(trx_path: Path) -> str:
    if not trx_path.is_file():
        return f"## E2E Web Test Summary\n\n> [!WARNING]\n> No TRX results file found at `{trx_path}`.\n"

    root = ET.parse(trx_path).getroot()
    times = root.find(f"{TRX_NS}Times")
    duration = parse_duration(
        times.get("start") if times is not None else None,
        times.get("finish") if times is not None else None,
    )

    summary_el = root.find(f"{TRX_NS}ResultSummary")
    counters = summary_el.find(f"{TRX_NS}Counters") if summary_el is not None else None

    def counter(name: str) -> int:
        if counters is None:
            return 0
        try:
            return int(counters.get(name, "0"))
        except ValueError:
            return 0

    total = counter("total")
    passed = counter("passed")
    failed = counter("failed") + counter("error") + counter("timeout") + counter("aborted")
    skipped = counter("notExecuted") + counter("inconclusive")

    class_by_test_id: dict[str, str] = {}
    for unit_test in root.findall(f".//{TRX_NS}TestDefinitions/{TRX_NS}UnitTest"):
        test_id = unit_test.get("id")
        method = unit_test.find(f"{TRX_NS}TestMethod")
        if test_id and method is not None and method.get("className"):
            class_by_test_id[test_id] = method.get("className", "")

    results: list[dict[str, str]] = []
    for result in root.findall(f".//{TRX_NS}Results/{TRX_NS}UnitTestResult"):
        test_id = result.get("testId", "")
        class_name = class_by_test_id.get(test_id, "")
        short_class = class_name.removeprefix("e2e.Web.Tests.")
        name = result.get("testName", "unknown")
        full_name = f"{short_class}.{name}" if short_class else name
        outcome = result.get("outcome", "Unknown")
        test_duration = format_test_duration(result.get("duration"))
        error_msg = ""
        stack_trace = ""
        error_info = result.find(f"{TRX_NS}Output/{TRX_NS}ErrorInfo")
        if error_info is not None:
            msg_el = error_info.find(f"{TRX_NS}Message")
            trace_el = error_info.find(f"{TRX_NS}StackTrace")
            if msg_el is not None and msg_el.text:
                error_msg = msg_el.text.strip()
            if trace_el is not None and trace_el.text:
                stack_trace = trace_el.text.strip()
        results.append(
            {
                "name": full_name,
                "outcome": outcome,
                "duration": test_duration,
                "error": error_msg,
                "stack": stack_trace,
            }
        )

    status_icon = "✅" if failed == 0 and total > 0 else "❌"
    lines = [
        f"## {status_icon} E2E Web Test Summary",
        "",
        "| Total | Passed | Failed | Skipped | Duration |",
        "| :---: | :----: | :----: | :-----: | :------: |",
        f"| {total} | {passed} | {failed} | {skipped} | {duration} |",
        "",
    ]

    failures = [r for r in results if r["outcome"] in FAILURE_OUTCOMES]
    if failures:
        lines.append("### Failures")
        lines.append("")
        for item in failures:
            lines.append(f"#### ❌ `{item['name']}` ({item['duration']})")
            if item["error"]:
                lines.append("```text")
                lines.append(item["error"])
                lines.append("```")
            if item["stack"]:
                lines.append("<details><summary>Stack trace</summary>")
                lines.append("")
                lines.append("```text")
                lines.append(item["stack"][:4000])
                lines.append("```")
                lines.append("</details>")
            lines.append("")

    if results:
        lines.append("<details><summary>All test results</summary>")
        lines.append("")
        lines.append("| Test | Outcome | Duration |")
        lines.append("| ---- | :-----: | :------: |")
        for item in results:
            badge = "✅" if item["outcome"] == "Passed" else ("⏭️" if item["outcome"] in {"NotExecuted", "Inconclusive"} else "❌")
            lines.append(f"| `{item['name']}` | {badge} {item['outcome']} | {item['duration']} |")
        lines.append("")
        lines.append("</details>")
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: trx-summary.py <trx-file> [<trx-file> ...]", file=sys.stderr)
        return 2
    for arg in argv[1:]:
        print(summarize_trx(Path(arg)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
