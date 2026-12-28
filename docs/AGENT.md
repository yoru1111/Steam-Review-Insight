# Solar 에이전트

게임 이름이 들어간 질문을 받으면 Upstage Solar가 우리 분석 API를 골라 호출하고, 그 결과로 답합니다.
답변에 나온 숫자는 도구 결과와 대조합니다. 기존 분석 코드와 웹 화면은 바꾸지 않았습니다.

## 구조

1. 사용자가 질문합니다.
2. Solar가 아래 도구 중 필요한 것을 고릅니다.
3. 도구가 분석 API(8000번 포트)를 호출해 순위, 건수, 비율, 리뷰 원문을 가져옵니다.
4. Solar가 그 결과로 답을 씁니다.
5. `agent/verify.py`가 답변의 수치를 도구가 반환한 항목별 값과 대조합니다. 근거를 확인할 수 없으면 한 번 다시 답하게 하고, 그래도 남으면 화면에 주의로 표시합니다.

| 도구 | 하는 일 | 호출하는 API |
| --- | --- | --- |
| `search_games` | 게임 이름으로 App ID 찾기 | `GET /api/games/search` |
| `top_complaints` | 최신 영어 리뷰 최대 1,000건의 불만 순위 | `POST /api/analyze` |
| `issue_reviews` | 불만 유형별 실제 리뷰 최대 3건 | `POST /api/analyze` |
| `compare_periods` | 기준 날짜 전후의 불만 비율 비교 | `POST /api/analysis/compare-periods` |

순위 계산은 기존 규칙과 우선순위 점수가 맡습니다. Solar는 어떤 분석을 부를지 고르고 결과를 설명하는
일만 하므로, 같은 리뷰라면 Solar가 어떤 문장을 쓰든 순위는 바뀌지 않습니다.

## 준비

Upstage 콘솔(<https://console.upstage.ai/api-keys>)에서 키를 만들고 `UPSTAGE_API_KEY` 환경 변수에
넣습니다. 키는 코드, 문서, 저장소에 적지 않습니다. 의존성은 `requirements.txt` 그대로입니다.

기본 모델은 `solar-pro-4`이고 `UPSTAGE_MODEL` 환경 변수로 바꿀 수 있습니다. 주소는
`https://api.upstage.ai/v1`입니다. 같은 질문의 답이 덜 흔들리도록 temperature는 0으로 고정했습니다.

## 실행

Windows에서는 `run_agent.bat`이 서버 두 개를 켜고 화면을 엽니다. 직접 실행하려면 터미널 두 개를 씁니다.

```bash
uvicorn backend.main:app --port 8000
uvicorn agent.server:app --port 8001
```

화면은 <http://127.0.0.1:8001/>입니다. 명령줄에서는 분석 서버만 켜고 실행합니다.

```bash
python -m agent "Cyberpunk 2077에서 먼저 살펴볼 불만이 뭐야?"
```

마지막 `[numbers]` 줄이 숫자 검증 결과입니다.

## 테스트

```bash
python -m pytest -q tests/test_agent.py
```

Solar와 Steam에 접속하지 않고 가짜 응답으로 검사합니다.

## 한계

- 검증에는 도구가 반환한 수치만 사용합니다. 질문, 경고 문구, 리뷰 원문의 숫자는 통계의 근거에서 제외합니다.
- 불만 유형과 건수, 언급 비율, 비추천 비율, 기간별 비율, 변화량을 구분합니다. 변화량은 부호와 증가·감소 표현을 함께 확인합니다. 예를 들어 -3.2%p는 “3.2%p 감소”와 일치하고 “-3.2%p 증가”와 모순됩니다.
- 숫자 검증은 한국어 표현 규칙을 사용합니다. 생략된 유형명, 여러 게임에 걸친 같은 유형, 복잡한 인용문이나 반어법은 잘못 판정할 수 있습니다. 통과 표시는 원문 요약이나 인과관계의 정확성까지 보증하지 않습니다.
- 질문마다 새로 답하며 이전 대화를 기억하지 않습니다.
- 전체 게임을 이름으로 찾으려면 Steam Web API 키가 필요합니다. 없으면 `config/games.json`의 게임만 이름으로 찾습니다.
