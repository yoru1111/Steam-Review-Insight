"""Match numeric claims to structured analysis fields, never to user-supplied numbers."""

import re

NUMBER = re.compile(r"(?<![A-Za-z\d])(?:[+\-−](?:[ \t]+(?=[\d,.]+[ \t]*(?:%[ \t]*p|퍼센트\s*포인트)))?)?\d+(?:,\d{3})*(?:\.\d+)?")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s+", re.MULTILINE)
COUNTER = re.compile(r"\d+\s*가지|상위\s*\d+\s*개")  # the answer's own list length, not data
UNIT = re.compile(r"\s*(%[ \t]*p|퍼센트\s*포인트|%|퍼센트|건|개|위|순위|점|일|번)", re.I)
DOWN = {"감소", "하락", "줄었", "줄어", "떨어졌", "내렸"}
DIRECTION = r"증가|상승|늘었|늘어|올랐|오른|감소|하락|줄었|줄어|떨어졌|내렸"
AFTER_CHANGE = re.compile(r"[\s,()]*(?:만큼|가량|정도|로|가|이)?\s*(" + DIRECTION + ")")
BEFORE_CHANGE = re.compile(r"(" + DIRECTION + r")(?:폭|량|율)?(?:은|는|이|가)?\s*[:=]?\s*$")
BOUNDARY = re.compile(r"[!?\n;]|(?<!\d)\.|\.(?!\d)")

ISSUES = {
    "Bugs / Crashes": "버그|크래시|충돌|오류",
    "Performance / Optimization": "성능|최적화|프레임",
    "Game Balance": "밸런스|균형",
    "Gameplay": "게임\\s*플레이|전투",
    "UI / Usability": "UI|인터페이스|사용성",
    "Monetization": "과금|가격|결제",
    "Story / Narrative": "스토리|서사",
    "Story / Dialogue Length": "대사|대화 길이",
    "Content / Open World": "콘텐츠|오픈월드",
    "Customization": "커스터마이징|커스터마이제이션",
    "Developer Support": "개발사 지원|개발자 지원",
    "Quest / Progression Design": "퀘스트|진행 설계",
    "Other / Unclassified": "기타 불만|미분류",
}
ISSUE_PATTERNS = {
    name: re.compile(re.escape(name) + "|" + aliases, re.I) for name, aliases in ISSUES.items()
}
COUNT = {"review_count", "count", "reviews"}
SHARE = {"share_of_reviews_pct", "pct"}
CHANGE = {"change_pct_point"}
TOTAL = {"analyzed_reviews", "reviews"}
TOTAL_COUNT = re.compile(
    r"(?:전체|총|분석한)\s*(?:리뷰|표본)(?:\s*(?:건수|개수|수))?"
    r"(?:는|은|가|이)?\s*[:：]?\s*$"
)
GLOBAL_FIELDS = TOTAL | {"window_days", "recommended_pct", "overall_not_recommended_pct", "app_id"}
FIELDS = COUNT | SHARE | CHANGE | GLOBAL_FIELDS | {
    "before_count", "after_count", "before_pct", "after_pct",
    "not_recommended_pct", "rank", "rank_before_smoothing",
    "priority_score", "review_no",
}


def _evidence(results):
    facts = []
    names = set()
    dates = set()

    def add(row, issue=None):
        if "error" in row:
            return
        issue = row.get("issue_type", issue)
        for key in FIELDS & row.keys():
            value = row[key]
            if type(value) in (float, int):
                facts.append((issue, key, value))
        if row.get("name"):
            names.add(row["name"])
        if row.get("reference_date"):
            dates.add(row["reference_date"])
        if row.get("game"):
            add(row["game"])
        for side in ("before", "after"):
            if side in row:
                period = row[side]
                add({side + "_count": period.get("review_count"), side + "_pct": period.get("complaint_pct")})
        for key in ("ranked", "insufficient_evidence", "games", "reviews", "largest_changes"):
            if key == "largest_changes" and row.get("comparison_ready") is False:
                continue
            if isinstance(row.get(key), list):
                for child in row[key]:
                    add(child, issue)

    for result in results:
        add(result)
    return facts, names | dates


def _last_issue(prefix):
    matches = ((match.end(), issue) for issue, pattern in ISSUE_PATTERNS.items()
               for match in pattern.finditer(prefix))
    return max(matches, default=(0, None))[1]


def _fields(unit, prefix, issue):
    if unit in ("%p", "퍼센트포인트"):
        return CHANGE
    if unit in ("위", "순위"):
        return {"rank_before_smoothing"} if "보정 전" in prefix else {"rank"}
    if unit == "일":
        return {"window_days"}
    if unit == "번":
        return {"review_no"}
    if unit == "점":
        return {"priority_score"}
    percent = unit in ("%", "퍼센트")
    periods = re.findall(r"이전|이후|전기|후기|기준일 전|기준일 후", prefix)
    side = ("before" if periods[-1] in ("이전", "전기", "기준일 전") else "after") if periods else None
    if unit in ("", "건", "개") and TOTAL_COUNT.search(prefix):
        return {side + "_count"} if side else TOTAL
    if not unit:
        if re.search(r"app\s*id", prefix, re.I):
            return {"app_id"}
        if "점수" in prefix:
            return {"priority_score"}
        return COUNT | {"analyzed_reviews"}
    if side:
        return {side + ("_pct" if percent else "_count")}
    if percent:
        if "비추천" in prefix:
            if "전체" in prefix or issue is None:
                return {"overall_not_recommended_pct"}
            return {"not_recommended_pct"}
        if "추천" in prefix:
            return {"recommended_pct"}
        return SHARE
    if issue is None and re.search(r"(?:전체|총)\s*$", prefix):
        return TOTAL
    return COUNT if issue else COUNT | {"analyzed_reviews"}


def _matches(number, fields, issue, direction, facts):
    target = float(number)
    if fields == CHANGE and direction:
        decreasing = direction in DOWN
        if not number.startswith(("+", "-")) and decreasing:
            target = -target
        if not target or (target < 0) != decreasing:
            return False
    decimals = len(number.partition(".")[2])
    tolerance = 0.5 * 10 ** -decimals + 1e-9
    for label, key, value in facts:
        if key not in fields or (issue and label != issue):
            continue
        if fields == CHANGE and direction and value == 0:
            continue
        if (value < 0) == (target < 0) and abs(value - target) <= tolerance:
            return True
    return False


def verify(answer: str, question: str, tool_results: list[dict]) -> dict:
    # Keep the public question argument for callers. Only tool output supplies evidence.
    facts, identifiers = _evidence(tool_results)
    text = COUNTER.sub("", LIST_MARKER.sub("", answer))
    for identifier in sorted(identifiers, key=len, reverse=True):
        if any(char.isdigit() for char in identifier) and not identifier.isdigit():
            text = text.replace(identifier, " ")
    checked, unsupported = [], []
    for sentence in BOUNDARY.split(text):
        previous_end = 0
        for match in NUMBER.finditer(sentence):
            number = "".join(match.group().split()).replace(",", "").replace("−", "-")
            prefix = sentence[previous_end:match.start()]
            issue = _last_issue(sentence[:match.start()])
            suffix = sentence[match.end():]
            unit_match = UNIT.match(suffix)
            unit = "".join(unit_match[1].lower().split()) if unit_match else ""
            previous_end = match.end() + (unit_match.end() if unit_match else 0)
            fields = _fields(unit, prefix, issue)
            if fields <= GLOBAL_FIELDS:
                issue = None
            elif issue and not any(label for label, _, _ in facts):
                issue = None
            elif unit in ("위", "순위"):
                following = sentence[previous_end:]
                if following.startswith("보다"):
                    issue = None
                elif not _last_issue(re.split(r"[,，]", prefix)[-1]):
                    # In "1위 버그, 2위 성능", each rank precedes its own label.
                    phrase = re.split(r"[,，:：0-9]", following.lstrip(" :：-"), maxsplit=1)[0]
                    issue = _last_issue(phrase) or issue
            direction = AFTER_CHANGE.match(sentence[previous_end:]) or BEFORE_CHANGE.search(prefix)
            if number not in checked:
                checked.append(number)
            if not _matches(number, fields, issue, direction[1] if direction else None, facts):
                if number not in unsupported:
                    unsupported.append(number)
    return {"checked": checked, "unsupported": unsupported, "passed": not unsupported}
