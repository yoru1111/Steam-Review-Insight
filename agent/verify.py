"""Check that every number in an answer appears in the tool results or the question."""

import json
import re

NUMBER = re.compile(r"(?<![A-Za-z\d.,])\d+(?:,\d{3})*(?:\.\d+)?")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s+", re.MULTILINE)
COUNTER = re.compile(r"\d+\s*가지")  # "3가지" counts the answer's own items, not data


def _numbers(text: str) -> list[str]:
    return [match.replace(",", "") for match in NUMBER.findall(text)]


def verify(answer: str, question: str, tool_results: list[dict]) -> dict:
    # shortcut: checks presence only, so a real number attached to the wrong issue passes;
    # compare (issue, field, value) triples if answers start mixing issues up.
    source = question + "\n" + json.dumps(tool_results, ensure_ascii=False)
    known = {float(number) for number in _numbers(source)}
    checked, unsupported = [], []
    for number in dict.fromkeys(_numbers(COUNTER.sub("", LIST_MARKER.sub("", answer)))):
        decimals = len(number.partition(".")[2])
        checked.append(number)
        # Half a unit in the last shown digit: 7.73 may be written as 7.7 but not as 7.8.
        if not any(abs(value - float(number)) <= 0.5 * 10 ** -decimals + 1e-9 for value in known):
            unsupported.append(number)
    return {"checked": checked, "unsupported": unsupported, "passed": not unsupported}
