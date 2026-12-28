import sys

from .core import ask
from .solar import SolarError


def main() -> int:
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        print('사용법: python -m agent "질문"')
        return 2
    sys.stdout.reconfigure(errors="replace")  # Korean Windows consoles use cp949
    try:
        result = ask(question)
    except SolarError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(result["answer"])
    print("\n[model]", result["model"])
    for tool in result["tools"]:
        print("[tool]", tool["name"], tool["arguments"])
    check = result["verification"]
    matched = len(check["checked"]) - len(check["unsupported"])
    print(f"[numbers] {len(check['checked'])}개 중 {matched}개가 도구 결과와 일치",
          f"/ 불일치: {', '.join(check['unsupported'])}" if check["unsupported"] else "",
          "/ 한 번 다시 답함" if check["retried"] else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
