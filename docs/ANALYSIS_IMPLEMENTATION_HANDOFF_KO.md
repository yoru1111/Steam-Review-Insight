# A 담당 분석·백엔드 구현 최종 검토 및 인수인계

검토 기준일은 2026-11-29이며 대상 브랜치는 `feat/analysis-enhancements`이다. 이 문서는 A-1부터
A-4-2까지의 구현을 다시 설계하거나 확장하지 않고, 현재 구현의 정확성·안정성·호환성, 실제 검증
범위, 통합 위험과 팀원별 연동 방법을 한곳에 정리한다.

## 1. Git 및 구현 상태

`git fetch --all --prune` 실행 후 상태는 다음과 같다.

| 구분 | 커밋 | 상태 |
| --- | --- | --- |
| 최초 기준 | `12b49b3` (`origin/integration/full-stack`) | 원격 기준과 동일 |
| A-2 | `a00bfb0` | 군집 대표 라벨 및 F1 설명 완료 |
| A-1 | `adb01fe` | 표본 크기 평활화 우선순위 완료 |
| A-3 | `c9b705a` | 기간별 불만 비교 분석 완료 |
| A-4-1 | `36da791` | 완료 분석 결과 캐시 완료 |
| A-4-2 | `a85f144` | 비동기 Job 및 활성 요청 중복 방지 완료 |

현재 HEAD는 `a85f144babb70a67a741ddb01afbd98a16bbb3ff`이며 `origin/integration/full-stack`보다
5개 커밋 앞이다. 검토 시작 시 작업 트리는 깨끗했고 `12b49b3..HEAD`에는 24개 파일,
2,516 insertions, 33 deletions가 있다. fetch 외에 merge, rebase, push, PR 생성은 수행하지 않았다.

원격 팀원 브랜치 중 `origin/feat/data-pipeline-extension`은 `679fa46`까지 갱신되어 있고,
`origin/feat/review-web-ui`, `origin/feat/data-preprocessing`, `origin/feat/analysis-backend`,
`origin/integration/analysis-data-preprocessing`은 현재 A 변경과 독립된 기존 조상 또는 변경 집합이다.

### 데이터 확장 브랜치와의 충돌 가능성

`git merge-tree` 읽기 전용 조사 결과, 데이터 확장 브랜치와 다음 파일이 겹친다.

| 파일 | 위험 | 통합 방법 |
| --- | --- | --- |
| `backend/main.py` | 높음: 실제 conflict marker 예상 | A의 Job/cache/lifespan 경로와 데이터 측의 details/popular/reviews-compare 라우트를 모두 보존한다. `data_operation()`도 유지한다. |
| `backend/schemas.py` | 높음: `PeriodAnalysisRequest`와 `CompareRequest`가 같은 위치에서 충돌 | 두 모델을 제거하지 말고 공통 필드는 향후 별도 리팩터링한다. A 분석 API는 `PeriodAnalysisRequest`, 데이터 요약 API는 `CompareRequest`를 사용한다. |
| `docs/API_CONTRACT.md` | 높음: 동일 API 영역에서 실제 충돌 예상 | 두 API 집합과 A-4 Job 계약을 섹션 단위로 수동 병합한다. |
| `src/analysis/pipeline.py` | 중간: 양쪽 수정 | A의 `priority_prior_strength` 및 positive evidence 인자와 데이터 측 `json_safe`, 전체 metadata/warnings 전달을 모두 보존한다. |
| `.gitignore`, `README.md` | 낮음~중간 | 양쪽 추가 항목을 합친다. |

데이터 확장 브랜치는 `requirements*.txt`의 `tzdata`, 신규 data-pipeline 모듈 및 테스트도 추가하므로
통합 시 누락하면 안 된다. 현재는 병합하지 않았으므로 실제 통합 전체 테스트가 통과했다고 주장할
수 없다.

## 2. 구현별 정확성 검토

### A-1 우선순위 평활화

현재 공식은 다음과 같다.

```text
adjusted_ratio = (negative_count + 20 * sample_negative_ratio) / (issue_count + 20)
adjusted_severity = (issue_count * raw_severity + 20 * sample_severity) / (issue_count + 20)
priority_score = 0.4 * frequency
               + 0.3 * adjusted_ratio
               + 0.3 * adjusted_severity
```

- `m=20`, 가중치 `0.4/0.3/0.3`, 최소 근거 3건 정책은 유지된다.
- `review_count`, `review_ratio`, `negative_ratio`, `negative_sentiment_severity`는 원본 관측값이다.
- `score_basis.negative_review_ratio`와 `negative_sentiment_severity`도 하위 호환을 위해 원본 의미를
  유지하고, 실제 점수 입력은 `adjusted_*`로 분리했다.
- `legacy_priority_score`와 `legacy_rank`로 보정 전 비교가 가능하다.
- `ranking_reason.score`, `rank`, `weighted_contributions`는 실제 `priority_score`, `priority_rank`,
  기여분 합과 테스트로 일치한다. 근거 부족 및 `Other / Unclassified`는 제외 사유와 null rank를
  반환한다.
- 다중 라벨 리뷰는 유형마다 한 번씩 기여하며 기존 불만 건수를 삭제하거나 단일 라벨로 바꾸지 않는다.

검토 결과 계산 오류는 발견되지 않았다. m=20은 측정 grid에서 선택한 보수적 프로젝트 기본값이지
통계적 최적값이 아니다. 드물지만 실제로 심각한 이슈가 기준값 쪽으로 과도하게 당겨질 수 있다.

### A-2 군집 대표 라벨과 F1 기록

- 공식 표시는 `label_kind`와 `dominant_issue_type`이며, `representative_label`은 두 필드에서 해석한
  즉시 표시 가능한 이름이다.
- `issue_type`은 centroid keyword 기반 legacy hint로 남아 하위 호환성을 지킨다.
- 개별 리뷰의 `issue_types`와 군집의 `issue_review_counts/ratios`는 계속 다중 라벨이며 대표 제목과
  혼동하지 않는다.
- `general`, `mixed`, `issue`, `other`, 동점 및 API 필드 회귀 테스트가 있다.

F1 기록도 수치상 일치한다. 기존 평가는 TP=35, FP=8, FN=9, Precision=0.8140,
Recall=0.7955, Micro-F1=0.8046이고 2026-11-17 재평가는 TP=35, FP=9, FN=9,
Precision/Recall/Micro-F1=0.7955이다. 차이는 “Calling it dlc is unfair tho”에 Monetization이
추가된 false-positive label 1개이다. 두 평가는 같은 70건 개발 Gold를 사용한 불만 유형 분류기의
multi-label Micro-F1이며 K-means 대표 라벨 성능이 아니다. 2026-11-17 이후 분류 규칙 변경은 없지만
Gold 원본·평가 스크립트가 Git에 없으므로 현재 HEAD에서 재측정한 수치라고 표현해서는 안 된다.

### A-3 기간별 불만 비교

- 각 기간 `review_count`가 유형별 비율의 분모이다.
- 추천 리뷰도 실제 불만 문맥과 유형이 있으면 집계한다.
- 다중 라벨은 리뷰당 유형별 한 번, 같은 기간의 동일 `review_id`는 한 번만 집계한다.
- 한쪽에만 있는 유형도 반대편 0건으로 결과에 포함한다.
- 리뷰는 있으나 유형이 없으면 0/0.0, 리뷰 자체가 없으면 비율 null이다.
- 이전 비율 0이면 상대 변화율은 null이다.
- 실패, partial, 미래 기간, 표본 부족, 조건·경계·기간 길이 불일치, 기간 간 중복 ID는
  `comparison_ready=false`로 만든다. 결과는 인과관계를 주장하지 않는다.

원격 데이터 확장 브랜치의 `ComparisonReviews`는 현재 소비 계약과 구조적으로 호환된다.

```text
get_comparison_reviews(**PeriodAnalysisRequest.model_dump())
  -> before.frame / before.metadata
  -> after.frame / after.metadata
  -> conditions, status, comparison_ready, comparable_conditions, warnings
```

다만 해당 브랜치가 아직 병합되지 않아 기본 `ReviewPipeline`에는 이 메서드가 없고 실제
`POST /api/analysis/compare-periods`는 현재 503을 반환한다. 계약 호환은 코드 대조와 test adapter로
검증했지만 실제 Steam 기간 수집부터 분석까지의 통합 검증은 대기 상태이다.

### A-4 캐시, Job 및 동시성

- 최종 키는 app ID, limit, sample mode, 언어, k, 기간/수집 조건, 전체 `AnalysisConfig`, 입력 순서를 반영한 실제
  입력 review fingerprint, 알고리즘 및 결과 스키마 버전을 포함한다.
- 생략 기본값과 명시 기본값은 같은 조건이고, `refresh=true`는 결과 캐시를 우회해 성공 결과를
  교체한다.
- JSON 결과는 임시 파일, fsync, `os.replace`로 원자 게시하고 checksum·구조·조건·버전·TTL을
  검증한다. 기본 30일, 256개, 512 MiB 정책이다.
- `metadata.cache_used`는 현재 리뷰 데이터 캐시, `analysis_cache_hit`는 완료 분석 캐시 의미로
  분리되어 있다.
- 활성 Job 등록은 정규화 요청 키를 이용해 프로세스 잠금 안에서 조회·생성한다. queued/running만
  중복 제거하고 terminal/failed는 이후 요청을 막지 않는다.
- 동기 API도 같은 manager를 사용하므로 단일 프로세스 내 동기·비동기 중복 실행을 막는다.
- 기본 분석 worker 2개, 최대 활성 Job 100개, terminal 기록 1시간/1,000개/compact JSON 총 64 MiB 정책이다.
- Job 오류는 code와 일반 메시지만 반환하며 traceback과 내부 exception을 노출하지 않는다.

동일 프로세스의 cache get/put/prune는 같은 `RLock`을 사용하며 쓰기는 원자적이므로 확인된 파일
손상 race는 없다. 다만 다중 uvicorn worker/서버는 Job lock을 공유하지 않고 cache prune에도
프로세스 간 lock이 없다. 동일 분석이 중복 실행되거나 캐시 hit가 miss로 바뀔 수는 있으며 이 구성은
지원 범위로 주장하지 않는다.

## 3. 발견 사항과 위험

| 중요도 | 발견 사항 | 재현 조건과 영향 | 권장 조치 |
| --- | --- | --- | --- |
| 높음(통합) | 데이터 확장 브랜치와 3개 파일의 실제 텍스트 충돌 | 해당 브랜치를 단순 병합하면 `main.py`, `schemas.py`, `API_CONTRACT.md` 충돌 | 위 병합 표에 따라 수동 통합 후 양쪽 전체 테스트 실행 |
| 중간(구조적 한계) | Job 실행 및 기존 동기 요청에 전체 deadline/cancel 정책이 없음 | Steam transport는 요청당 15초/최대 3회 재시도이지만 전체 수집은 여러 요청이며 CPU thread는 안전하게 강제 종료할 수 없다. graceful shutdown도 실제 완료를 기다린다. | 단순 timeout을 취소로 오인하지 않는다. 필요 시 cooperative process/job architecture와 상태 계약을 별도 설계한다. |
| 보완 완료 | terminal 결과 메모리 총량 | 기존 1시간/1,000개만으로는 byte 위험이 있었다. | compact JSON 64 MiB 총량 제한을 추가했다. 동기 waiter는 정리에서 보호하며, 제거된 terminal ID는 404이고 디스크 cache는 독립 유지된다. |
| 보완 완료(보안) | 동기 `/api/analyze` generic 500 오류 문자열 | 예상 밖 예외 문자열이 응답에 노출될 수 있었다. | 고정 안전 메시지로 변경하고 상세 예외는 서버 로그에만 남긴다. 경로·환경 변수·token 비노출 회귀 테스트를 추가했다. |
| 낮음 | Job registry와 중복 방지가 메모리·단일 프로세스 전용 | hard restart 후 job ID는 404, 다중 worker에서는 동일 요청 중복 가능 | 단일 worker 운영 유지. 확장 시 외부 queue/공유 lock 사용 |
| 보완 완료(문서) | `observation.md` synchronous-only 설명 | A-4-2 이후 문장과 불일치했다. | 동기 호환 API와 비동기 Job API 지원 상태로 갱신했다. |

timeout/cancel은 thread 강제 종료의 안전성 문제 때문에 문서화만 했고, 오류 노출과 terminal 결과 총량은
기존 계약을 유지하는 범위에서 최소 보완했다.

## 4. 최종 검증 결과

### 자동 테스트

- 전체 pytest: **205 passed**, 기존 Starlette/anyio `DeprecationWarning` 1건
- `git diff --check`: 통과
- 테스트 fixture/합성 데이터가 검증하는 범위: A-1 경계·역전·수렴·동점, A-2 대표 라벨,
  A-3 빈 기간·중복·조건 불일치, A-4 cache/refresh/손상/실패/동시 요청/worker 제한/정리 정책

### 로컬 실제 리뷰 검증

현재 로컬 Cyberpunk 정제 snapshot 996건을 동일 요청으로 분석했다.

- 동기 API 최초 결과와 비동기 API의 cache-hit 결과에서 `game`, `summary`, `sentiment`,
  `clustering`, `clusters`, `priorities`, `positive_aspects`, `warnings`가 모두 동일했다.
- 두 결과의 snapshot ID는 모두
  `sha256:4fa3c25aa5ebe22934ea6b76c4a61c49e201cc920bfbb483aa92c9c35ad8de7f`였다.
- 비동기 Job은 `completed`, `analysis_cache_hit=true`였다.

보존된 Cyberpunk Recent 9,956건 snapshot도 현재 HEAD로 다시 분석했다.

| 유형 | 건수 | 보정 전 | 보정 후 | 보정 후 순위 |
| --- | ---: | ---: | ---: | ---: |
| UI / Usability | 12 | 0.312112 | 0.137419 | 3 |
| Bugs / Crashes | 704 | 0.168508 | 0.165522 | 2 |
| Gameplay | 155 | - | 0.204694 | 1 |

따라서 실제 저장 snapshot의 UI/Bugs 역전 개선은 유지된다. 별도 9건 대 717건 수치는 명시적
합성 1,000건 시나리오이며 실제 Cyberpunk 측정값으로 발표하면 안 된다.

기존 A-4 측정 중 ELDEN RING 로컬 997건에서 최초 분석+저장 0.747672초, cache read 0.006687초
(해당 1회 111.8배), Cyberpunk 계열 로컬 997건 동시 HTTP 검증에서 최초 polling 0.902292초와
cache-hit polling 0.018738초가 기록되어 있다. 모두 단일 개발 환경·네트워크 수집 제외 측정이며
운영 SLA나 일반적인 속도 향상률이 아니다.

Job 메모리 검토를 위해 실제 완료 응답을 별도로 측정했다. Cyberpunk 996건 결과는 compact JSON
86,755 B, 재귀적 `sys.getsizeof` 추정 132,596 B였고, 9,956건 결과는 각각 198,358 B와
229,172 B였다. 재귀 추정도 실제 프로세스 메모리와 동일하지 않다. 1,000개 단순 보관 시 JSON만
약 86.8~198.4 MB가 될 수 있어 기본 총량을 64 MiB로 제한했다.

## 5. 데이터 수집·전처리 담당자 연동 가이드

1. `get_comparison_reviews()`가 위 `ComparisonReviews` 구조를 반환하도록 현재 원격 구현을 보존한다.
2. 각 DataFrame에는 최소 `review_clean`과 실제 bool dtype의 `voted_up`이 필요하다. `review_id`를
   제공해야 기간 내·기간 간 중복을 검증할 수 있고 `review_text` 등 기존 정제 스키마도 유지한다.
3. 각 metadata에는 `status`, `comparison_ready`, `conditions_verified`,
   `minimum_required_count`, `shortage_reason`, 요청 기간의 UTC half-open 경계, `query`, `sampling`,
   `data_quality`를 제공한다.
4. 두 기간은 같은 언어, sample mode, requested count, review type, purchase/off-topic/sort 및 전처리
   정책을 사용해야 한다. refresh와 query hash가 기간/조건별 캐시를 잘못 공유하지 않도록 한다.
5. `backend/main.py`에는 데이터 요약용 `/api/reviews/compare`와 분석용
   `/api/analysis/compare-periods`를 모두 유지한다. 두 응답은 용도가 다르다.
6. 통합 후 데이터 브랜치 자체 테스트와 전체 pytest를 실행하고, 최소 한 게임에서 before/after
   수집 → 정제 → 분석을 end-to-end로 확인한다. `comparison_ready=false`, 미래 기간, 부족 표본,
   cross-period duplicate도 실제 adapter로 확인한다.

## 6. UI 담당자 연동 가이드

### 우선순위와 군집

- 기존 `negative_ratio`는 원본 관측 비추천 비율이다. 실제 점수 입력은
  `score_basis.adjusted_negative_review_ratio`이며 둘을 같은 이름으로 표시하지 않는다.
- `negative_sentiment_severity`도 원본이고 보정값은
  `adjusted_negative_sentiment_severity`이다.
- 행동 가능한 순위는 `priority_rank`; `legacy_rank`는 비교용이다. `ranking_reason.status`, `summary`,
  `weighted_contributions`, 앞뒤 score margin을 상세 설명에 사용할 수 있다. null rank는 근거 부족
  또는 unclassified로 따로 표시한다.
- 군집 제목은 `representative_label`을 우선 사용한다. 규칙을 직접 재구현한다면
  `label_kind`/`dominant_issue_type`이 공식 기준이고 legacy `issue_type`은 제목으로 사용하지 않는다.

### 기간 비교

- `POST /api/analysis/compare-periods`에 app ID, reference date, window, timezone, language,
  per-period limit, sample mode, minimum count, refresh를 보낸다.
- 유형별 `review_count`, `review_ratio`, 추천/비추천 count, count change, percentage-point change,
  relative change를 표시한다. 비율 null과 0을 구분한다.
- `comparison_ready=false`이면 정상 증감 차트처럼 단정하지 말고 `status`, 각 기간 상태,
  `limitations`, shortage reason을 우선 표시한다. 업데이트가 변화를 일으켰다는 문구를 쓰지 않는다.
- 현재 데이터 확장 브랜치 미병합 상태에서는 이 API가 503이므로 UI 완료로 표시하지 않는다.

### 비동기 분석과 오류

1. 기존 요청 JSON을 `POST /api/analyze/jobs`에 제출한다.
2. `job_id`를 저장하고 0.5~2초 간격으로 `GET /api/analyze/status/{job_id}`를 polling한다.
3. queued는 대기, running은 분석 중, completed는 `result`를 기존 동기 렌더러에 그대로 전달,
   failed는 안전한 `error.code/message`와 재시도를 표시한다.
4. 임의 percentage progress는 만들지 않는다. 버튼 비활성화는 UX 보조일 뿐 중복 방지는 backend가 한다.
5. `metadata.cache_used`는 리뷰 데이터 재사용, `analysis_cache_hit`는 완료 분석 재사용으로 별도 표시한다.
6. 404는 Job 만료/서버 재시작, 422는 요청 또는 분석 입력 오류, 503은 adapter 미연결·queue full 등
   일시적 이용 불가로 처리한다. 동기 API의 예상 밖 500 세부 문자열은 사용자에게 그대로 노출하지 않는다.

## 7. PPT·보고서 담당자 가이드

발표 가능한 사실은 다음과 같다.

- A-1: ratio와 VADER negative severity를 분석 표본 기준값으로 m=20 평활화했고 원본 통계와 기존
  0.4/0.3/0.3 가중치를 보존했다.
- A-2: 군집 대표 표시 계약을 통일했으며 분류기 개발 Gold 70건 재평가 결과는 Micro-F1 0.7955이다.
- A-3: 기간별 유형 건수·기간 전체 리뷰 대비 비율·증감을 계산하는 독립 분석과 adapter 계약을
  구현했다. 실제 수집 통합은 대기 중이다.
- A-4: content fingerprint 영속 캐시, 비동기 4상태 Job, 단일 프로세스 활성 요청 중복 방지를
  구현했다.
- 전체 자동 테스트는 205개 통과했다.

구분해서 발표해야 할 수치는 다음과 같다.

- 실제 snapshot: Cyberpunk Recent 9,956건의 UI 12/Bugs 704 결과와 위 점수·순위.
- 합성: UI 9/Bugs 717의 일관된 1,000건 fixture는 전체 baseline 0.2590/0.1515이며 raw 점수
  0.573600/0.451403, m=20 점수 0.265428/0.450278이다. 실제 게임 측정값이 아니다.
- 실제 개발 환경 timing: 997건의 0.747672초 대 0.006687초 등. 네트워크 제외 단일 측정이다.
- F1: 같은 개발 Gold를 규칙 개선에 사용했으므로 독립 test generalization 성능이 아니다. K-means
  라벨 F1도 아니다.

“m=20이 통계적으로 최적”, “캐시는 항상 111.8배 빠름”, “업데이트가 불만을 감소시킴”, “다중 worker
중복 방지 지원”, “A-3 실제 Steam 통합 완료”, “Micro-F1 0.7955가 현재 HEAD 신규 측정”이라고
발표하면 안 된다.

## 8. 인수 결론과 PR 준비 상태

A-1~A-4-2 구현 자체는 현재 브랜치에서 자동 테스트와 로컬 실데이터 핵심 대조를 통과했다. 점수,
대표 라벨, 기간 집계, 캐시 hit 전후 핵심 응답 일치에서 새 정확성 버그는 발견되지 않았다.

다만 최종 통합 전에는 다음이 남아 있다.

1. 데이터 확장 브랜치의 충돌 파일을 수동 병합하고 실제 기간 수집 end-to-end를 검증한다.
2. 전체 timeout/cancel은 cooperative process/job 구조 도입 여부와 함께 제품 운영 기준으로 결정한다.
3. UI가 비동기 polling, 새 우선순위/라벨/기간 필드를 연결한다.
4. 독립 Gold 데이터가 생기면 분류 성능을 별도로 재평가한다.

현재 5개 구현 커밋은 `origin/integration/full-stack` 기준 PR 후보이며, 이번 안정성·보안 보완 코드와
인수인계 문서는 아직 커밋되지 않은 작업 트리 변경이다. 이 변경을 검토·커밋한 뒤 push/PR을 준비할 수 있다. 데이터 확장 브랜치가
먼저 통합된다면 충돌 해결과 전체 재검증 후 PR을 생성해야 한다.
