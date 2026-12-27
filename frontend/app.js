// Steam Review Insight UI. Talks to the FastAPI backend on the same origin (see docs/API_CONTRACT.md).
// All server/review text is inserted as text nodes, never as HTML.

const $ = (selector) => document.querySelector(selector);

const OTHER = "Other / Unclassified";
const ISSUES = {
  "Bugs / Crashes": ["버그·크래시", "bug", "🐞"],
  "Performance / Optimization": ["성능·최적화", "perf", "🐢"],
  "Game Balance": ["밸런스", "balance", "⚖️"],
  "Gameplay": ["게임플레이", "gameplay", "🎮"],
  "UI / Usability": ["UI·사용성", "ui", "🧭"],
  "Monetization": ["과금", "money", "💰"],
  "Story / Narrative": ["스토리", "story", "📖"],
  "Story / Dialogue Length": ["대사 길이", "dialogue", "💬"],
  "Content / Open World": ["콘텐츠·오픈월드", "content", "🗺️"],
  "Customization": ["커스터마이징", "custom", "🎨"],
  "Developer Support": ["개발사 지원", "devsupport", "🛠️"],
  "Quest / Progression Design": ["퀘스트·진행", "quest", "🎯"],
  [OTHER]: ["기타 불만", "other", "📝"],
};

const POSITIVES = {
  "Gameplay": ["게임플레이", "🎮"],
  "Graphics / Visuals": ["그래픽·비주얼", "🖼️"],
  "Sound / Music": ["사운드·음악", "🎵"],
  "Story / Narrative": ["스토리", "📖"],
  "Content / Exploration": ["콘텐츠·탐험", "🗺️"],
};

const MODE_KEY = "sri-view-mode";

// Steam store genres come back in English.
const GENRES = {
  "Action": "액션", "Adventure": "어드벤처", "Casual": "캐주얼", "Indie": "인디", "RPG": "RPG",
  "Strategy": "전략", "Simulation": "시뮬레이션", "Sports": "스포츠", "Racing": "레이싱",
  "Massively Multiplayer": "대규모 멀티플레이", "Free To Play": "무료 플레이", "Early Access": "앞서 해보기",
  "Utilities": "유틸리티", "Education": "교육", "Game Development": "게임 개발", "Photo Editing": "사진 편집",
  "Animation & Modeling": "애니메이션·모델링", "Design & Illustration": "디자인·일러스트",
  "Audio Production": "오디오 제작", "Video Production": "영상 제작",
};

const CHARTS = {
  top_sellers: ["매출 순위", "전 세계 매출 순위예요"],
  most_played: ["접속자 순위", "전 세계 동시 접속자 순위예요"],
};

const SCORE_PARTS = { frequency: "언급 빈도", negative_ratio: "비추천 비율", negative_severity: "부정 강도" };

const EXCLUSION_REASONS = {
  missing_text: "본문 없음",
  empty_after_normalization: "정리하면 남는 글자 없음",
  invalid_text_type: "본문 형식 오류",
  duplicate_id: "중복 리뷰",
  other_language: "다른 언어",
  unknown_language: "언어 확인 불가",
  missing_label: "추천 여부 없음",
  invalid_label: "추천 여부 형식 오류",
  invalid_app_id: "App ID 오류",
  invalid_review_id: "리뷰 ID 오류",
  invalid_timestamp_for_period: "작성 시각 확인 불가",
  outside_requested_period: "요청 기간 밖",
};

const SHORTAGE_REASONS = {
  "Fewer processed reviews than requested": "요청한 수보다 분석할 수 있는 리뷰가 적어요",
  "Comparison window has not ended": "비교 기간이 아직 끝나지 않았어요",
  "Below the project's minimum required review count": "비교에 필요한 최소 리뷰 수에 못 미쳐요",
  "Conflicting review IDs were excluded from both windows": "두 기간에 겹친 리뷰를 뺐어요",
  insufficient_data: "목표 리뷰 수보다 적게 모였어요",
  partial: "수집이 끝까지 되지 않았거나 조건에 맞지 않는 리뷰가 있어요",
  empty: "이 기간에 쓸 수 있는 리뷰가 없어요",
  failed: "리뷰를 가져오지 못했어요",
};

const PERIOD_STATUS = {
  complete: "충분히 수집",
  insufficient_data: "리뷰 부족",
  partial: "일부만 수집",
  period_incomplete: "기간 진행 중",
  empty: "리뷰 없음",
  failed: "수집 실패",
};

// Request messages: status -> [title, detail]. A given detail replaces the server's English text.
const ERROR_MESSAGES = {
  422: ["입력값을 확인해 주세요"],
  500: ["서버 오류가 났어요"],
  502: ["Steam에서 데이터를 가져오지 못했어요"],
  503: ["지금은 이용할 수 없어요"],
};
const SEARCH_MESSAGES = { 502: ["게임 검색에 실패했어요"], 503: ["게임 검색을 이용할 수 없어요"] };
const SUBMIT_MESSAGES = { 503: ["분석 요청이 많아요", "잠시 뒤에 다시 시도해 주세요."] };
const POLL_MESSAGES = {
  404: ["분석 작업을 찾을 수 없어요", "작업이 만료됐거나 서버가 다시 시작됐어요. 다시 시도해 주세요."],
};
const COMPARE_MESSAGES = {
  502: ["비교할 리뷰를 가져오지 못했어요"],
  503: ["기간 비교를 이용할 수 없어요"],
};
const JOB_ERRORS = {
  data_unavailable: ["리뷰 데이터를 가져올 수 없어요", "리뷰 수집 기능이 연결되지 않았어요."],
  invalid_input: ["분석할 수 없는 설정이에요", "리뷰 수와 군집 수를 확인해 주세요."],
  internal_error: ["분석 중 서버 오류가 났어요", "Steam에서 리뷰를 받지 못했거나 없는 App ID일 수 있어요. 다시 시도해도 같으면 서버 기록을 확인해 주세요."],
};

const POLL_INTERVAL_MS = 500;
const MAX_FAILED_POLLS = 2;
const STALE_AFTER_MS = 24 * 60 * 60 * 1000;

// Shown under the sample-mode select so the user knows how each option picks reviews and what it is for.
const SAMPLE_MODE_HELP = {
  recent: "최신 리뷰: Steam에 최근 올라온 리뷰를 순서대로 가져와요. 요즘 반응을 볼 때 좋아요. 최근 리뷰만 모은 표본이라 추천 비율은 Steam 전체와 다를 수 있고, 호평이 많은 게임은 불만 리뷰가 적게 모일 수 있어요.",
  balanced: "추천·비추천 반반: 최근 추천 리뷰와 최근 비추천 리뷰를 같은 수만큼 따로 가져와요. 호평이 많은 게임에서도 불만 리뷰가 충분히 모여 개선점을 찾을 때 좋아요. 표본의 추천 비율은 일부러 50%로 맞춘 값이라, 전체 평가는 Steam 집계로 따로 보여드려요.",
};

const BALANCED_NOTE ="추천·비추천 리뷰를 반반씩 골라 분석했어요. 표본의 추천 비율은 일부러 맞춘 값이라 Steam 전체 비율이 아니에요.";

const WARNINGS = [
  [/^Silhouette score is very low/, () => "군집 분리도가 매우 낮아요. 묶음 사이 경계가 약할 수 있어요."],
  [/^Silhouette score is unavailable/, () => "군집이 제대로 나뉘지 않아 분리도를 계산하지 못했어요."],
  [/^Requested (\d+) clusters, but only (\d+)/, (m) => `군집 ${m[1]}개를 요청했지만 ${m[2]}개만 만들어졌어요. 거의 같은 리뷰가 많을 수 있어요.`],
  [/^VADER may misread/, () => "글 감성(VADER)은 반어법, 게임 용어, 맥락을 잘못 읽을 수 있어요."],
  [/^Issue labels and priority scores/, () => "이슈 유형과 우선순위 점수는 키워드 규칙으로 낸 참고값이에요. 실제 결함의 심각도와는 달라요."],
  [/^Label totals were observed in separate/, () => "추천·비추천 전체 수를 따로 조회해서 그 사이에 값이 달라졌을 수 있어요."],
  [/^One or both filtered population counts/, () => "Steam 전체 추천·비추천 수가 없거나 서로 맞지 않아요."],
  [/^Steam score summary does not match/, () => "Steam 집계가 조건에 맞는 리뷰 수와 달라 전체 추천 비율을 확인하지 못했어요."],
  [/^Both filtered population observations/, () => "추천·비추천 전체 수를 모두 조회해야 전체 비율을 알 수 있어요."],
  [/^Original CSV sampling conditions/, () => "CSV로 가져온 리뷰라 원래 수집 조건과 전체 비율을 알 수 없어요."],
  [/^Preprocessing retained an earlier/, () => "이번 정제에 실패해서 이전에 저장한 리뷰를 사용했어요."],
  [/^Fewer than 100 analysis-ready/, () => "분석할 수 있는 리뷰가 100건보다 적어요."],
  [/^One recommendation label accounts/, () => "추천이나 비추천 한쪽이 리뷰의 90% 이상이에요."],
  [/^Some rows were excluded/, () => "정제하면서 일부 리뷰를 뺐어요. 사유는 ‘데이터 품질’에서 볼 수 있어요."],
  [/^Review source diagnostics/, () => "원본 리뷰에 빠진 값이나 이상한 값이 있어요."],
  [/^Latest collection attempt did not complete/, () => "최근 수집이 끝까지 되지 않았어요."],
  [/^Latest collection or refresh reported/, () => "최근 수집이나 갱신에서 오류가 났어요."],
  [/^The timezone transition gives/, () => "시간대 변경(서머타임) 때문에 두 기간의 실제 길이가 달라요."],
  [/^The same review ID was returned/, () => "같은 리뷰가 두 기간에 모두 들어 있어 비교할 수 없어요."],
  [/^The period data source marked/, () => "두 기간의 수집 조건이 달라 비교할 수 없어요."],
  [/^Period collection conditions differ: (.+)\.$/, (m) => `두 기간의 수집 조건이 달라요: ${m[1]}`],
  [/^The before-period end does not match/, () => "이전 기간의 끝과 이후 기간의 시작이 이어지지 않아요."],
  [/^The before and after periods have different/, () => "두 기간의 길이가 달라요."],
  [/^Period boundaries are not valid/, () => "기간 경계의 시각 형식이 올바르지 않아요."],
  [/^(\d+) review IDs occur in both/, (m) => `리뷰 ${m[1]}건이 두 기간에 모두 들어 있어요.`],
  [/^A non-ready comparison must not/, () => "비교 준비가 안 된 결과라, 불만이 줄었다고 해석하면 안 돼요."],
  [/^Observed changes are associations/, () => "기간 사이의 차이일 뿐이에요. 업데이트 때문에 바뀌었다고 단정할 수 없어요."],
];

// ---------- helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "style") node.style.cssText = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false || child === "") continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

const num = (x) => Number(x).toLocaleString("ko-KR");
const pct = (x, digits = 0) => `${(x * 100).toFixed(digits)}%`;
const width = (x) => `width:${Math.min(100, Math.max(0, x * 100))}%`;
const signed = (x) => `${x > 0 ? "+" : ""}${x.toFixed(2)}`;
const issueLabel = (type) => (ISSUES[type] || [type])[0];
const genreLabels = (genres) => (genres || []).map((name) => GENRES[name] || name).join(" · ");
const countOrUnknown = (x) => (x == null ? "확인 불가" : `${num(x)}건`);
const dateTime = (iso) => new Date(iso).toLocaleString("ko-KR", { dateStyle: "medium", timeStyle: "short" });
const shortageLabel = (reason) => SHORTAGE_REASONS[reason] || reason;
const isBalanced = (metadata) => metadata?.sample_mode === "balanced" || metadata?.sampling?.mode === "balanced";

// Steam's own recommendation split for reviews matching the collection filters; null when Steam's totals disagree.
function steamPopulation(metadata) {
  const population = metadata?.sampling?.matching_population;
  return population?.positive_ratio != null && population.total ? population : null;
}

// A cached analysis keeps the age measured when it was stored, so the age is recomputed here.
function staleDays(metadata) {
  if (!metadata.collection_finished_at_utc) return null;
  const age = Date.now() - new Date(metadata.collection_finished_at_utc).getTime();
  return age >= STALE_AFTER_MS ? Math.floor(age / STALE_AFTER_MS) : null;
}

function freshnessNote(metadata) {
  const days = staleDays(metadata);
  if (days == null) return null;
  return el("p", { class: "sample-note" },
    `${dateTime(metadata.collection_finished_at_utc)}에 수집한 ${days}일 전 리뷰예요. 최신 리뷰로 보려면 ‘새로 수집’을 켜고 다시 분석해 주세요.`);
}

// Real Steam reviews can run to thousands of characters; show 4 lines and expand on click/Enter.
function quoteBlock(text, extra = null) {
  const toggle = (event) => event.currentTarget.classList.toggle("expanded");
  return el("blockquote", {
    class: "quote",
    tabindex: "0",
    title: "눌러서 전체 보기 / 접기",
    onclick: toggle,
    onkeydown: (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(event); } },
  }, el("p", {}, text), extra);
}

function issueChip(type) {
  const [label, key] = ISSUES[type] || [type, "other"];
  return el("span", { class: `chip chip-${key}`, title: type }, label);
}

function clusterChip(cluster) {
  if (cluster.label_kind === "general") {
    return el("span", { class: "chip", style: "--chip:var(--neutral)" }, "일반 리뷰 중심");
  }
  if (cluster.label_kind === "mixed") {
    return el("span", { class: "chip chip-other" }, "혼합·유형 미분류");
  }
  if (cluster.label_kind === "other") {
    return el("span", { class: "chip chip-other" }, "기타 불만 중심");
  }
  if (cluster.label_kind === "issue" && cluster.dominant_issue_type) {
    const [label, key] = ISSUES[cluster.dominant_issue_type] || [cluster.dominant_issue_type, "other"];
    return el("span", { class: `chip chip-${key}`, title: cluster.dominant_issue_type }, `${label} 중심`);
  }
  // Backward compatibility for responses produced before cluster profiles existed.
  return issueChip(cluster.issue_type);
}

function separation(score) {
  if (score == null) return "계산 불가";
  if (score < 0.05) return "약함";
  if (score < 0.2) return "보통";
  return "좋음";
}

function translateWarning(text) {
  for (const [pattern, toKorean] of WARNINGS) {
    const match = text.match(pattern);
    if (match) return toKorean(match);
  }
  return text;
}

// ---------- API ----------

class ApiError extends Error {
  constructor(title, detail = "", status = 0) {
    super(title);
    this.detail = detail;
    this.status = status;
  }
}

function formatDetail(detail) {
  if (Array.isArray(detail)) return detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("\n");
  return detail ? String(detail) : "";
}

async function request(path, options, messages = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ApiError("서버에 연결할 수 없어요", "분석 서버(uvicorn)가 실행 중인지 확인해 주세요.");
  }
  const body = await response.json().catch(() => ({}));
  if (response.ok) return body;
  const [title, detail] = messages[response.status] || ERROR_MESSAGES[response.status] || [`요청 실패 (${response.status})`];
  throw new ApiError(title, detail ?? formatDetail(body.detail), response.status);
}

function postJson(path, payload, messages) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, messages);
}

async function checkHealth() {
  const pill = $("#server-status");
  const setStatus = (state, text) => {
    pill.className = `status ${state}`;
    pill.title = text;
    pill.querySelector(".status-text").textContent = text;
  };
  try {
    await request("/api/health");
    setStatus("ok", "서버 연결됨");
  } catch {
    setStatus("down", "서버 응답 없음");
  }
}

// ---------- screens and catalog ----------

let catalog = [];
let catalogUpdatedAt = "";
let catalogFailed = false;
const knownGames = new Map();
const gameDetails = new Map();
const chartStates = {};
let chartQueue = Promise.resolve();
let catalogTab = "popular";
let genre = "전체";
let activeAppId = null;
let requestVersion = 0;
let searchVersion = 0;

function headerImageUrl(game) {
  try {
    const url = new URL(game.header_image);
    if (url.protocol === "https:" && url.hostname.endsWith(".steamstatic.com")) return url.href;
  } catch { /* no usable image URL: fall back to the fixed CDN path */ }
  return `https://cdn.akamai.steamstatic.com/steam/apps/${game.app_id}/header.jpg`;
}

function gameImage(game) {
  const name = game.name || `App ID ${game.app_id}`;
  const placeholder = el("span", { class: "game-image-placeholder", "aria-hidden": "true" }, name);
  return el("div", { class: "game-image" }, placeholder,
    el("img", {
      src: headerImageUrl(game),
      loading: "lazy", alt: `${name} 게임 이미지`,
      onerror: (event) => { event.currentTarget.hidden = true; },
    }));
}

function buildScreens() {
  $("#app").append(
    el("div", { id: "selection-screen", class: "screen" },
      el("div", { class: "selection-intro" },
        el("h2", {}, "어떤 게임의 리뷰가 궁금하세요?"),
        el("p", { class: "muted" }, "게임을 고르면 리뷰 속 개선할 문제와 유지할 강점을 살펴볼 수 있어요.")),
      el("section", { class: "card panel", "aria-label": "게임 검색과 App ID 입력" },
        el("form", { id: "search-form", class: "search", role: "search", onsubmit: searchGames },
          el("input", { id: "query", type: "search", placeholder: "게임 이름으로 검색 (예: Cyberpunk)",
            maxlength: "100", autocomplete: "off", "aria-label": "게임 이름" }),
          el("button", { type: "submit", class: "btn" }, "검색")),
        el("ul", { id: "search-results", class: "search-results", hidden: true, "aria-live": "polite" }),
        el("form", { id: "app-id-form", class: "direct-entry", onsubmit: (event) => {
          event.preventDefault();
          const appId = Number($("#app-id").value);
          if (Number.isSafeInteger(appId) && appId > 0) location.hash = `/game/${appId}`;
        } },
          el("label", { class: "field", for: "app-id" }, "App ID로 바로 열어요",
            el("input", { id: "app-id", type: "number", min: "1", max: String(Number.MAX_SAFE_INTEGER),
              required: true, placeholder: "1091500" })),
          el("button", { type: "submit", class: "btn" }, "분석하러 가기"))),
      el("section", { class: "section", "aria-label": "게임 목록" },
        el("nav", { class: "catalog-tabs", "aria-label": "게임 목록 분류" },
          [["popular", "추천 게임"], ["top_sellers", CHARTS.top_sellers[0]], ["most_played", CHARTS.most_played[0]],
            ["recent", "최근 출시"], ["genre", "장르별"]].map(([key, label]) =>
            el("button", { type: "button", class: "btn", "data-tab": key,
              "aria-pressed": String(key === catalogTab), onclick: () => {
                catalogTab = key;
                if (CHARTS[key] && !chartStates[key]) loadChart(key);
                renderCatalog();
              } }, label))),
        el("p", { id: "catalog-note", class: "muted small", hidden: true }),
        el("div", { id: "genre-filters", class: "genre-filters", hidden: true, "aria-label": "장르 선택" }),
        el("div", { id: "game-grid", class: "game-grid" }))),
    el("div", { id: "analysis-screen", class: "screen", hidden: true },
      el("div", { id: "game-header" }),
      el("nav", { class: "catalog-tabs", "aria-label": "분석 종류" },
        el("a", { id: "analysis-link", class: "btn" }, "리뷰 분석"),
        el("a", { id: "compare-link", class: "btn" }, "기간 비교")),
      el("section", { id: "analysis-panel", class: "card panel", "aria-labelledby": "settings-title" },
        el("h2", { id: "settings-title", class: "panel-title" }, "분석 설정"),
        el("form", { id: "analyze-form", class: "analyze", onsubmit: analyze },
          el("label", { class: "field" }, "리뷰 수",
            el("input", { id: "limit", type: "number", min: "2", max: "10000", value: "1000", required: true })),
          el("label", { class: "field detail-only" }, "군집 수 (k)",
            el("select", { id: "k" }, el("option", { value: "auto" }, "자동 탐색"),
              Array.from({ length: 49 }, (_, index) => el("option", { value: index + 2 }, index + 2)))),
          el("label", { class: "field field-wide" }, "리뷰 고르는 방식",
            el("select", { id: "sample-mode", "aria-describedby": "sample-mode-help", onchange: showSampleModeHelp },
              sampleModeOptions())),
          el("label", { class: "check" }, el("input", { id: "refresh", type: "checkbox" }), " 새로 수집"),
          el("button", { id: "analyze-btn", type: "submit", class: "btn btn-primary" }, "다시 분석")),
        el("p", { id: "sample-mode-help", class: "muted small" })),
      comparePanel(),
      el("div", { id: "output", "aria-live": "polite" })));
  showSampleModeHelp();
  limitReferenceDate();
}

function sampleModeOptions() {
  return [
    el("option", { value: "recent" }, "최신 리뷰 — 요즘 반응 보기"),
    el("option", { value: "balanced" }, "추천·비추천 반반 — 불만 찾기"),
  ];
}

async function loadCatalog() {
  try {
    const data = await request("games.json");
    catalog = data.games;
    catalogUpdatedAt = data.updated_at;
    catalogFailed = false;
    for (const game of catalog) {
      if (!knownGames.has(game.app_id)) knownGames.set(game.app_id, game);
    }
    if (activeAppId != null) renderGameHeader();
  } catch {
    catalogFailed = true;
  }
  renderCatalog();
}

// The server holds one file lock while it reads a chart, so charts are requested one at a time.
function loadChart(type) {
  chartStates[type] = { loading: true };
  chartQueue = chartQueue.then(async () => {
    try {
      const data = await request(`/api/games/popular?type=${type}&limit=20`);
      chartStates[type] = data.status === "unavailable" ? { failed: true } : { data };
      for (const game of data.games) {
        if (!knownGames.has(game.app_id)) knownGames.set(game.app_id, game);
      }
    } catch {
      chartStates[type] = { failed: true };
    }
    if (catalogTab === type) renderCatalog();
  });
}

function showCatalogNote(...content) {
  $("#catalog-note").replaceChildren(...content);
  $("#catalog-note").hidden = !content.length;
}

function retryButton(label, onclick) {
  return el("button", { type: "button", class: "btn", onclick }, label);
}

function renderCatalog() {
  for (const button of document.querySelectorAll(".catalog-tabs button")) {
    button.setAttribute("aria-pressed", String(button.dataset.tab === catalogTab));
  }
  const filters = $("#genre-filters");
  filters.hidden = catalogTab !== "genre";
  if (CHARTS[catalogTab]) {
    renderChart(catalogTab);
    return;
  }
  if (catalogFailed) {
    showCatalogNote("게임 목록을 불러오지 못했어요. 이름 검색이나 App ID로 게임을 열 수 있어요.");
    $("#game-grid").replaceChildren(retryButton("목록 다시 불러오기", loadCatalog));
    return;
  }
  showCatalogNote(...(catalogUpdatedAt ? [`직접 고른 게임 목록이에요 · ${catalogUpdatedAt} 기준`] : []));
  const genres = ["전체", ...new Set(catalog.flatMap((game) => game.genres))];
  filters.replaceChildren(...genres.map((label) => el("button", {
    type: "button", class: "btn genre-chip", "aria-pressed": String(label === genre),
    onclick: () => { genre = label; renderCatalog(); },
  }, label)));
  const games = catalogTab === "popular" ? catalog.filter((game) => game.popular)
    : catalogTab === "recent" ? [...catalog].sort((a, b) => b.release_date.localeCompare(a.release_date))
      : catalog.filter((game) => genre === "전체" || game.genres.includes(genre));
  $("#game-grid").replaceChildren(...games.map((game) =>
    gameCard(game, el("p", { class: "muted small" }, `${game.genres.join(" · ")} · ${game.release_date.slice(0, 4)}년`))));
}

function gameCard(game, ...body) {
  return el("a", { class: "card game-card", href: `#/game/${game.app_id}` },
    gameImage(game),
    el("div", { class: "game-card-body" }, el("h3", {}, game.name), body));
}

function renderChart(type) {
  const { loading, failed, data } = chartStates[type];
  if (loading) {
    showCatalogNote("Steam 순위를 불러오고 있어요. 처음에는 1분쯤 걸릴 수 있어요. 그동안 다른 목록을 봐도 돼요.");
    $("#game-grid").replaceChildren(el("div", { class: "spinner", role: "status", "aria-label": "순위 불러오는 중" }));
    return;
  }
  if (failed) {
    showCatalogNote("Steam 순위를 불러오지 못했어요.");
    $("#game-grid").replaceChildren(retryButton("순위 다시 불러오기", () => { loadChart(type); renderCatalog(); }));
    return;
  }
  showCatalogNote(`${CHARTS[type][1]} · 출처 ${data.source} · ${dateTime(data.fetched_at_utc)} 기준`,
    ...(data.status === "stale" ? [" · 갱신에 실패해서 이전 순위를 보여드려요 ",
      retryButton("다시 불러오기", () => { loadChart(type); renderCatalog(); })] : []));
  $("#game-grid").replaceChildren(...data.games.map((game) => chartCard(game)));
}

function chartCard(game) {
  return gameCard(game,
    el("p", { class: "chart-line" },
      el("b", { class: "chart-rank" }, `${game.rank}위`),
      game.game_type === "dlc" && el("span", { class: "tag" }, "DLC")),
    el("p", { class: "muted small" }, [
      genreLabels(game.genres),
      game.release_date ? `${game.release_date.slice(0, 4)}년` : "출시일 정보 없음",
    ].filter(Boolean).join(" · ")),
    game.current_players != null && el("p", { class: "small" },
      "현재 ", el("b", {}, `${num(game.current_players)}명`),
      game.peak_today_players != null && ` · 오늘 최고 ${num(game.peak_today_players)}명`));
}

function currentGame() {
  const details = gameDetails.get(activeAppId);
  return knownGames.get(activeAppId) || { app_id: activeAppId, name: details?.name || `App ID ${activeAppId}` };
}

// Details only decorate the header, so a failure leaves the basic header in place.
async function loadGameDetails(appId) {
  if (gameDetails.has(appId)) return;
  try {
    const details = await request(`/api/games/details/${appId}`);
    if (details.metadata_status === "unavailable") return;
    gameDetails.set(appId, details);
    if (appId === activeAppId) renderGameHeader();
  } catch { /* optional data */ }
}

function releaseText(details) {
  const when = details.release_date || details.release_date_raw;
  if (details.coming_soon) return when ? `출시 예정 ${when}` : "출시 예정";
  return when ? `${when} 출시` : null;
}

function gameDetailLines(details) {
  if (!details) return null;
  const facts = [genreLabels(details.genres), releaseText(details), (details.developers || []).join(", ")]
    .filter(Boolean).join(" · ");
  return [
    facts && el("p", { class: "muted" }, facts),
    details.store_url?.startsWith("https://store.steampowered.com/") && el("p", { class: "small" },
      el("a", { class: "store-link", href: details.store_url, target: "_blank", rel: "noopener noreferrer" }, "Steam 상점에서 보기")),
  ];
}

function renderGameHeader() {
  const game = currentGame();
  const details = gameDetails.get(activeAppId);
  $("#game-header").replaceChildren(
    el("a", { class: "back-link", href: "#/" }, "← 게임 목록으로"),
    el("div", { class: "game-heading" }, gameImage({ ...game, header_image: details?.header_image || game.header_image }),
      el("div", {}, el("h2", {}, game.name), el("p", { class: "muted small" }, `App ID ${game.app_id}`),
        gameDetailLines(details))));
  if ($("#loading-game")) $("#loading-game").textContent = game.name;
  document.title = `${game.name} · Steam Review Insight`;
}

function route() {
  ++requestVersion;
  ++searchVersion;
  clearInterval(timer);
  lastRender = null;
  const dialog = $(".evidence-dialog");
  if (dialog) dialog.close();
  const match = location.hash.match(/^#\/game\/([1-9]\d*)(\/compare)?$/);
  activeAppId = match && Number.isSafeInteger(Number(match[1])) ? Number(match[1]) : null;
  $("#selection-screen").hidden = activeAppId != null;
  $("#analysis-screen").hidden = activeAppId == null;
  $("#analyze-btn").disabled = false;
  $("#compare-btn").disabled = false;
  $("#output").replaceChildren();
  if (activeAppId != null) {
    const comparing = Boolean(match[2]);
    showGameSection("analysis", !comparing, `#/game/${activeAppId}`);
    showGameSection("compare", comparing, `#/game/${activeAppId}/compare`);
    renderGameHeader();
    if (!comparing) analyze();
    loadGameDetails(activeAppId);
  } else {
    document.title = "Steam Review Insight";
    if (location.hash !== "#/") history.replaceState(null, "", "#/");
  }
}

function showGameSection(name, active, href) {
  $(`#${name}-panel`).hidden = !active;
  $(`#${name}-link`).setAttribute("href", href);
  $(`#${name}-link`).setAttribute("aria-current", active ? "page" : "false");
}

function showSampleModeHelp() {
  $("#sample-mode-help").textContent = SAMPLE_MODE_HELP[$("#sample-mode").value];
}

// ---------- search ----------

async function searchGames(event) {
  event.preventDefault();
  const query = $("#query").value.trim();
  if (!query) return;
  const version = ++searchVersion;
  const list = $("#search-results");
  list.hidden = false;
  list.replaceChildren(el("li", { class: "muted" }, "검색 중…"));
  try {
    const { games } = await request(`/api/games/search?query=${encodeURIComponent(query)}`, undefined, SEARCH_MESSAGES);
    if (version !== searchVersion) return;
    list.replaceChildren(...(games.length ? games.map(gameOption)
      : [el("li", { class: "muted" }, "등록된 게임 중에 없어요. Steam 상점 주소의 App ID를 아래에 직접 넣어도 돼요.")]));
  } catch (error) {
    if (version !== searchVersion) return;
    list.replaceChildren(el("li", { class: "error-text" }, error.message, error.detail && ` — ${error.detail}`));
  }
}

function gameOption(game) {
  return el("li", {},
    el("button", { type: "button", class: "game-option", onclick: () => selectGame(game) },
      el("span", {}, game.name ?? "이름 없음"),
      el("span", { class: "muted" }, `App ID ${game.app_id}`)));
}

function selectGame(game) {
  knownGames.set(Number(game.app_id), { ...game, app_id: Number(game.app_id) });
  $("#search-results").hidden = true;
  location.hash = `/game/${game.app_id}`;
}

// ---------- analyze ----------

let timer;
let lastRender = null;
let mode = loadMode();

// Runs one request flow at a time; a newer run or a route change makes the older one stale.
async function runTask(button, loading, task, retry) {
  const version = ++requestVersion;
  const hash = location.hash;
  const isCurrent = () => version === requestVersion && hash === location.hash;
  button.disabled = true;
  showLoading(...loading);
  try {
    const render = await task(isCurrent);
    if (isCurrent()) render();
  } catch (error) {
    if (isCurrent()) showError(error, retry);
  } finally {
    if (isCurrent()) {
      clearInterval(timer);
      button.disabled = false;
    }
  }
}

function analyze(event) {
  event?.preventDefault();
  if (activeAppId == null || !$("#analyze-form").reportValidity()) return;
  const payload = {
    app_id: activeAppId,
    limit: Number($("#limit").value),
    auto_k: $("#k").value === "auto",
    k: $("#k").value === "auto" ? 5 : Number($("#k").value),
    refresh: $("#refresh").checked,
    sample_mode: $("#sample-mode").value,
  };
  runTask($("#analyze-btn"), ["분석 요청 중", "분석을 요청하고 있어요.", "처음 받는 게임은 리뷰 1,000건에 20초쯤, 많으면 몇 분 걸려요"],
    async (isCurrent) => {
      const job = await followJob(payload, isCurrent);
      return () => (job.status === "failed" ? showJobFailure(job.error) : renderResult(job.result));
    }, analyze);
}

async function followJob(payload, isCurrent) {
  const submitted = await postJson("/api/analyze/jobs", payload, SUBMIT_MESSAGES);
  let job = submitted;
  let failures = 0;
  while (job.status !== "completed" && job.status !== "failed" && isCurrent()) {
    showJobStatus(job.status, submitted.deduplicated);
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
    if (!isCurrent()) break;
    try {
      job = await request(`/api/analyze/status/${submitted.job_id}`, undefined, POLL_MESSAGES);
      failures = 0;
    } catch (error) {
      const temporary = !error.status || error.status >= 500;
      if (!temporary || ++failures > MAX_FAILED_POLLS) throw error;
    }
  }
  return job;
}

function showJobStatus(status, deduplicated) {
  const running = status === "running";
  $("#loading-title").textContent = running ? "분석 중" : "분석 대기 중";
  $("#loading-text").textContent = [
    running ? "Steam 리뷰를 모아서 분석하고 있어요." : "앞선 분석이 끝나면 시작해요.",
    deduplicated && "이미 진행 중인 같은 분석을 이어서 보여드려요.",
  ].filter(Boolean).join(" ");
}

function showJobFailure(error) {
  if (error?.code === "analysis_error") {
    lastRender = null;
    $("#output").replaceChildren(shortageNotice("리뷰 수보다 군집 수(k)가 많아도 분석할 수 없어요. ‘자세히’에서 군집 수를 줄여 보세요."));
    return;
  }
  const [title, detail] = JOB_ERRORS[error?.code] || JOB_ERRORS.internal_error;
  showError(new ApiError(title, detail), analyze);
}

function showLoading(title, message, hint) {
  lastRender = null;
  const seconds = el("span", { "aria-live": "off" }, "0");
  const started = Date.now();
  clearInterval(timer);
  timer = setInterval(() => { seconds.textContent = Math.floor((Date.now() - started) / 1000); }, 1000);
  $("#output").replaceChildren(
    el("div", { class: "card state" },
      el("div", { class: "spinner", "aria-hidden": "true" }),
      el("h2", { id: "loading-title", class: "state-title" }, title),
      el("p", { id: "loading-game" }, currentGame().name),
      el("p", { id: "loading-text" }, message),
      el("p", { class: "muted" }, seconds, `초 경과 · ${hint}`)));
}

function showError(error, retry) {
  lastRender = null;
  $("#output").replaceChildren(
    el("div", { class: "card state callout danger", role: "alert" },
      el("h2", { class: "state-title" }, "요청 실패"),
      el("p", { class: "callout-title" }, error.message),
      error.detail && el("pre", { class: "callout-detail" }, error.detail),
      el("div", { class: "state-actions" },
        el("button", { type: "button", class: "btn btn-primary", onclick: () => retry() }, "다시 시도"),
        el("a", { class: "btn", href: "#/" }, "게임 목록으로"))));
}

function shortageNotice(detail = "") {
  return el("section", { class: "card callout warn shortage", role: "status" },
    el("h2", { class: "state-title" }, "데이터 부족"),
    el("p", {}, "문제나 강점을 판단할 만큼 분석에 쓸 리뷰가 모이지 않았어요. 리뷰가 적거나 분석할 수 있는 단어가 부족할 수 있어요."),
    el("p", { class: "muted small" }, "리뷰 수를 늘리거나 추천·비추천 반반 모드로 다시 분석해 보세요. 다른 게임을 골라도 좋아요."),
    detail && el("p", { class: "muted small" }, detail),
    el("div", { class: "state-actions" },
      el("button", { type: "button", class: "btn", disabled: Number($("#limit").value) >= 10000,
        onclick: () => {
          $("#limit").value = Math.min(10000, Math.max(1000, Number($("#limit").value) * 2));
          analyze();
        } }, "리뷰 수 늘려서 분석"),
      el("button", { type: "button", class: "btn", onclick: () => {
        $("#sample-mode").value = "balanced";
        showSampleModeHelp();
        analyze();
      } }, "추천·비추천 반반으로 분석"),
      el("a", { class: "btn", href: "#/" }, "다른 게임 고르기")));
}

// ---------- period comparison ----------

function comparePanel() {
  return el("section", { id: "compare-panel", class: "card panel", hidden: true, "aria-labelledby": "compare-title" },
    el("h2", { id: "compare-title", class: "panel-title" }, "기간 비교 설정"),
    el("p", { class: "muted small" }, "기준일 앞뒤로 같은 길이의 기간을 잡아 불만이 어떻게 달라졌는지 봐요. 기준일은 이후 기간에 들어가요."),
    el("form", { id: "compare-form", class: "compare-form", onsubmit: compare },
      el("label", { class: "field" }, "기준일 (한국 시간)",
        el("input", { id: "reference-date", type: "date", required: true })),
      el("label", { class: "field" }, "기간 길이",
        el("select", { id: "window-days", onchange: limitReferenceDate },
          [7, 14, 30].map((days) => el("option", { value: days }, `앞뒤 ${days}일씩`)))),
      el("label", { class: "field" }, "기간마다 리뷰 수",
        el("input", { id: "period-limit", type: "number", min: "2", max: "10000", value: "500", required: true })),
      el("label", { class: "field" }, "리뷰 고르는 방식", el("select", { id: "compare-mode" }, sampleModeOptions())),
      el("label", { class: "check" }, el("input", { id: "compare-refresh", type: "checkbox" }), " 새로 수집"),
      el("button", { id: "compare-btn", type: "submit", class: "btn btn-primary" }, "기간 비교")));
}

function seoulDate(date) {
  return date.toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" }); // sv-SE formats as YYYY-MM-DD
}

// The after period must have ended, so the latest usable reference date depends on the window length.
function limitReferenceDate() {
  const input = $("#reference-date");
  const latest = new Date(Date.now() - Number($("#window-days").value) * 24 * 60 * 60 * 1000);
  input.max = seoulDate(latest);
  if (!input.value || input.value > input.max) input.value = input.max;
}

function compare(event) {
  event?.preventDefault();
  if (activeAppId == null || !$("#compare-form").reportValidity()) return;
  const payload = {
    app_id: activeAppId,
    reference_date: $("#reference-date").value,
    window_days: Number($("#window-days").value),
    limit_per_period: Number($("#period-limit").value),
    sample_mode: $("#compare-mode").value,
    refresh: $("#compare-refresh").checked,
  };
  runTask($("#compare-btn"), ["기간 비교 중", "두 기간의 리뷰를 모아서 비교하고 있어요.", "처음 비교하는 기간은 수십 초 걸릴 수 있어요"],
    async () => {
      const result = await postJson("/api/analysis/compare-periods", payload, COMPARE_MESSAGES);
      return () => renderComparison(result);
    }, compare);
}

function comparisonVerdict({ status, comparison_ready: ready }) {
  if (ready && status === "complete") return ["비교할 수 있어요", "두 기간 모두 목표만큼 리뷰를 모았어요."];
  if (ready) return ["제한적으로 비교할 수 있어요", "목표보다 리뷰가 적지만 최소 기준은 넘었어요. 참고용으로 봐 주세요."];
  return {
    insufficient_data: ["비교할 수 없어요", "리뷰가 최소 기준보다 적어요."],
    partial: ["비교할 수 없어요", "수집이 끝까지 되지 않았거나 두 기간의 조건이 맞지 않아요."],
    period_incomplete: ["아직 비교할 수 없어요", "비교 기간이 끝나지 않았어요."],
    empty: ["비교할 수 없어요", "두 기간 모두 쓸 수 있는 리뷰가 없어요."],
    failed: ["비교할 수 없어요", "두 기간의 리뷰를 가져오지 못했어요."],
  }[status] || ["비교할 수 없어요", "비교 조건을 만족하지 못했어요."];
}

function renderComparison(result) {
  lastRender = () => renderComparison(result);
  const ready = result.comparison_ready;
  const [title, reason] = comparisonVerdict(result);
  const timeZone = result.conditions.timezone || "Asia/Seoul";
  $("#output").replaceChildren(...[
    el("section", { class: ready && result.status === "complete" ? "card" : "card callout warn", role: "status" },
      el("h2", { class: "state-title" }, title), el("p", {}, reason)),
    el("div", { class: "grid-2" },
      periodCard("이전 기간", result.before, timeZone, ready), periodCard("이후 기간", result.after, timeZone, ready)),
    issueChangeSection(result.issue_comparisons, ready),
    warningsSection(result.limitations),
  ].filter(Boolean));
}

function periodRange(period, timeZone) {
  const start = period.requested_period_start_utc;
  const end = period.requested_period_end_exclusive_utc;
  if (!start || !end) return "기간 확인 불가";
  const day = (time) => new Date(time).toLocaleDateString("ko-KR", { timeZone, dateStyle: "medium" });
  return `${day(start)} ~ ${day(new Date(end).getTime() - 1)}`;
}

function periodCard(title, period, timeZone, ready) {
  const complaints = `${num(period.complaint_review_count)}건`;
  return el("section", { class: "card period-card" },
    el("h3", {}, title),
    el("p", { class: "muted" }, periodRange(period, timeZone)),
    el("div", { class: "kpis" },
      kpi("분석한 리뷰", `${num(period.review_count)}건`, PERIOD_STATUS[period.status] || period.status),
      ready
        ? kpi("불만 리뷰", period.complaint_review_ratio == null ? "–" : pct(period.complaint_review_ratio, 1), complaints)
        : kpi("불만 리뷰", complaints)),
    period.shortage_reason && el("p", { class: "muted small" }, shortageLabel(period.shortage_reason)));
}

function issueChangeSection(items, ready) {
  return el("section", { class: "section" },
    sectionHead("불만 유형별 변화", ready
      ? "비율은 각 기간의 전체 분석 리뷰 기준이에요 · 한 리뷰에 여러 유형이 붙을 수 있어요"
      : "비교할 수 없는 상태라 건수만 참고용으로 보여드려요"),
    items.length
      ? el("div", { class: "card table-scroll" }, el("table", { class: "compare-table" },
        el("thead", {}, el("tr", {},
          ["불만 유형", "이전", "이후", ready && "변화"].filter(Boolean).map((label) => el("th", { scope: "col" }, label)))),
        el("tbody", {}, items.map((item) => issueChangeRow(item, ready)))))
      : el("p", { class: "card muted" }, "두 기간에서 찾은 불만 유형이 없어요."));
}

function issueChangeRow(item, ready) {
  return el("tr", {},
    el("th", { scope: "row" }, issueChip(item.issue_type)),
    periodCell(item.before, ready),
    periodCell(item.after, ready),
    ready && changeCell(item));
}

function periodCell(period, ready) {
  const count = `${num(period.review_count)}건`;
  return el("td", {},
    el("b", {}, ready ? (period.review_ratio == null ? "–" : pct(period.review_ratio, 1)) : count),
    ready && el("span", { class: "muted small" }, count),
    mode === "detail" && el("span", { class: "muted small" },
      `추천 ${num(period.recommended_review_count)} · 비추천 ${num(period.not_recommended_review_count)}`));
}

function changeCell(item) {
  const points = item.review_ratio_percentage_point_change;
  if (points == null) return el("td", {}, "–");
  if (points === 0) return el("td", {}, "변화 없음");
  const relative = item.relative_review_ratio_change;
  return el("td", {},
    el("b", { class: points > 0 ? "change-up" : "change-down" }, `${points > 0 ? "▲" : "▼"} ${Math.abs(points).toFixed(1)}%p`),
    el("span", { class: "muted small" }, relative == null ? "–" : `이전 대비 ${relative > 0 ? "+" : ""}${pct(relative)}`));
}

// ---------- view mode ----------

function loadMode() {
  try {
    return localStorage.getItem(MODE_KEY) === "detail" ? "detail" : "simple";
  } catch {
    return "simple";
  }
}

function setMode(next) {
  mode = next;
  try { localStorage.setItem(MODE_KEY, next); } catch { /* storage unavailable: keep in memory only */ }
  document.body.dataset.mode = next;
  for (const button of document.querySelectorAll(".mode-switch button")) {
    button.setAttribute("aria-checked", String(button.dataset.mode === next));
  }
  lastRender?.();
}

function renderResult(result) {
  lastRender = () => renderResult(result);
  if (result.game.name) knownGames.set(activeAppId, { ...currentGame(), name: result.game.name });
  renderGameHeader();
  const insufficient = !result.priorities.some((p) => p.issue_type !== OTHER && p.sufficient_evidence)
    && !result.positive_aspects.some((a) => a.sufficient_evidence);
  $("#output").replaceChildren(...[
    insufficient && shortageNotice(),
    ...(mode === "simple" ? simpleView(result) : detailView(result)),
  ].filter(Boolean));
}

// ---------- simple view: top issues and strengths with evidence ----------

function verdict(ratio) {
  if (ratio >= 0.7) return ["대체로 호평", "good"];
  if (ratio >= 0.4) return ["호불호가 갈려요", "mixed"];
  return ["대체로 혹평", "bad"];
}

function simpleView({ game, summary, priorities, positive_aspects, metadata }) {
  const total = summary.review_count;
  const minReviews = metadata.config.min_priority_reviews;
  // Both rankings use the backend's evidence threshold and ordering.
  const named = priorities.filter((p) => p.issue_type !== OTHER);
  const complaints = named.filter((p) => p.sufficient_evidence).slice(0, 3);
  const praised = positive_aspects.filter((a) => a.sufficient_evidence).slice(0, 3);
  return [
    isBalanced(metadata) ? balancedVerdictCard(game, summary, metadata) : verdictCard(game, summary, metadata),
    freshnessNote(metadata),
    complaintSection(complaints),
    praiseSection(praised),
    simpleThinEvidenceSection(named.filter((p) => !p.sufficient_evidence),
      positive_aspects.filter((a) => !a.sufficient_evidence), minReviews),
    el("p", { class: "muted small footnote" },
      `리뷰 ${num(total)}건을 자동으로 분석한 결과라 실제 의견과 다를 수 있어요. 더 자세한 분석은 ‘자세히’에서 볼 수 있어요.`),
  ].filter(Boolean);
}

function verdictCard(game, summary, metadata) {
  const total = summary.review_count;
  const population = steamPopulation(metadata);
  const sample = metadata.sampling?.sampling_method_known === false ? "저장된 리뷰" : "최근 리뷰";
  const up = Math.round(summary.positive_ratio * total);
  const [label, tone] = verdict(summary.positive_ratio);
  return el("section", { class: "card verdict" },
    el("div", { class: "verdict-head" },
      el("h2", {}, game.name ?? "이 게임"),
      el("span", { class: `badge badge-${tone}` }, label)),
    el("p", { class: "verdict-line" },
      `${sample} ${num(total)}건 중 `, el("b", {}, `${num(up)}건(${pct(summary.positive_ratio)})`), "이 이 게임을 추천했어요."),
    stackedBar([
      { label: "추천", value: up, tone: "good" },
      { label: "비추천", value: total - up, tone: "bad" },
    ]),
    el("p", { class: "muted small" }, population
      ? `같은 조건의 Steam 리뷰 ${num(population.total)}건 전체로는 ${pct(population.positive_ratio, 1)}가 추천했어요.`
      : `${sample}만 본 결과라 Steam 전체 추천 비율과 다를 수 있어요.`));
}

// In balanced mode the sample is 50:50 by design, so the verdict must come from Steam's own totals.
function balancedVerdictCard(game, summary, metadata) {
  const population = steamPopulation(metadata);
  const [label, tone] = population ? verdict(population.positive_ratio) : [];
  return el("section", { class: "card verdict" },
    el("div", { class: "verdict-head" },
      el("h2", {}, game.name ?? "이 게임"),
      label && el("span", { class: `badge badge-${tone}` }, label)),
    population
      ? [
        el("p", { class: "verdict-line", title: "Steam API 조건(언어 등)에 맞는 리뷰 기준" },
          `Steam 리뷰 ${num(population.total)}건 중 `, el("b", {}, pct(population.positive_ratio)), "가 이 게임을 추천했어요."),
        stackedBar([
          { label: "추천", value: population.positive, tone: "good" },
          { label: "비추천", value: population.negative, tone: "bad" },
        ]),
      ]
      : el("p", { class: "verdict-line" }, "이번에는 Steam 전체 추천 비율을 확인하지 못했어요."),
    el("p", { class: "sample-note" },
      `불만을 잘 찾으려고 추천·비추천 리뷰를 반반씩(${num(summary.review_count)}건) 골라 분석했어요. 아래 내용은 이 리뷰들 기준이에요.`));
}

function complaintSection(items) {
  return el("section", { class: "section" },
    sectionHead(items.length === 3 ? "개선할 문제 TOP 3" : "개선할 문제", "많이 나오고 평가도 나쁜 문제부터 보여드려요"),
    items.length
      ? el("ol", { class: "complaints" }, items.map((p) => complaintCard(p)))
      : el("p", { class: "card muted" }, "순위를 매길 만큼 리뷰가 모인 문제가 없어요."));
}

function marginText(margin) {
  return margin < 0.0005 ? "다음 순위와 점수가 거의 같아요." : `다음 순위보다 ${margin.toFixed(3)} 높아요.`;
}

// Explains the score the rank is based on; a high raw ratio from a few reviews is pulled toward the sample average.
function complaintReason(p) {
  const { leading_contribution: lead, next_ranked: next } = p.ranking_reason;
  const observed = pct(p.negative_ratio, 1);
  const adjusted = pct(p.score_basis.adjusted_negative_review_ratio, 1);
  return [
    `점수 ${p.priority_score.toFixed(3)} (가장 크게 작용한 요소: ${SCORE_PARTS[lead.component]}).`,
    next && marginText(next.score_margin),
    observed === adjusted ? `언급 리뷰의 비추천은 ${observed}예요.`
      : `언급 리뷰의 비추천은 ${observed}인데, 리뷰 ${num(p.review_count)}건이라는 표본 크기를 반영해 ${adjusted}로 계산했어요.`,
  ].filter(Boolean).join(" ");
}

function topReviewFacts(item) {
  return el("p", { class: "top-facts" },
    "관련 리뷰 수 ", el("b", {}, `${num(item.review_count)}건`),
    " · 비율 ", el("b", {}, pct(item.review_ratio)), " (분석 리뷰 기준)");
}

function complaintCard(p) {
  const [label, , icon] = ISSUES[p.issue_type] || [p.issue_type, "other", "📝"];
  return el("li", { class: "card complaint" },
    el("span", { class: "complaint-icon", "aria-hidden": "true" }, icon),
    el("h3", {}, el("span", { class: "complaint-rank" }, `${p.priority_rank}위`), label),
    topReviewFacts(p),
    el("p", { class: "selection-reason" }, "선정 이유 · ", complaintReason(p)),
    ACTIONS[p.issue_type] && el("p", { class: "small" }, "실험 제안 · ", ACTIONS[p.issue_type][0]),
    evidenceButton(label, p.representative_reviews));
}

function praiseSection(items) {
  return el("section", { class: "section" },
    sectionHead(items.length === 3 ? "유지할 강점 TOP 3" : "유지할 강점", "리뷰에서 구체적으로 칭찬한 요소를 많이 나온 순서로 보여드려요"),
    items.length
      ? el("ol", { class: "complaints praises" }, items.map((a, i) => praiseCard(a, i + 1)))
      : el("p", { class: "card muted" }, "순위를 매길 만큼 리뷰가 모인 강점이 없어요."));
}

function praiseCard(a, rank) {
  const [label, icon] = POSITIVES[a.aspect_type] || [a.aspect_type, "👍"];
  return el("li", { class: "card complaint" },
    el("span", { class: "complaint-icon", "aria-hidden": "true" }, icon),
    el("h3", {}, el("span", { class: "complaint-rank" }, `${rank}위`), label),
    topReviewFacts(a),
    el("p", { class: "selection-reason" },
      `선정 이유 · 칭찬 언급 수 ${rank}위이고, 이 강점을 언급한 리뷰의 ${pct(a.positive_ratio)}가 추천했어요.`),
    evidenceButton(label, a.representative_reviews));
}

function simpleThinEvidenceSection(complaints, strengths, minReviews) {
  if (!complaints.length && !strengths.length) return null;
  const row = (item, type, label) => el("li", { class: "card thin-evidence-item" },
    el("span", { class: "muted small" }, type),
    el("b", {}, label),
    el("span", { class: "muted" }, `관련 리뷰 ${num(item.review_count)}건`),
    evidenceButton(label, item.representative_reviews));
  return el("section", { class: "section" },
    sectionHead("근거 리뷰 부족", `최소 리뷰 수(${num(minReviews)}건)에 못 미치는 항목은 TOP 3에서 제외했어요.`),
    el("ul", { class: "thin-evidence-list" },
      complaints.map((p) => row(p, "문제", issueLabel(p.issue_type))),
      strengths.map((a) => row(a, "강점", (POSITIVES[a.aspect_type] || [a.aspect_type])[0]))));
}

function evidenceButton(label, reviews) {
  return el("button", {
    type: "button", class: "btn evidence-button", "aria-haspopup": "dialog", "aria-label": `${label} 근거 보기`,
    onclick: (event) => openEvidenceDialog(label, reviews, event.currentTarget),
  }, "근거 보기");
}

function openEvidenceDialog(label, reviews, trigger) {
  const dialog = el("dialog", {
    class: "card evidence-dialog", "aria-labelledby": "evidence-dialog-title",
    onclose: () => { dialog.remove(); trigger.focus(); },
  },
  el("div", { class: "evidence-dialog-head" },
    el("h2", { id: "evidence-dialog-title" }, label),
    el("button", { type: "button", class: "btn", autofocus: true, onclick: () => dialog.close() }, "닫기")),
  reviews?.length
    ? el("div", { class: "quotes" }, reviews.map((review) =>
      el("blockquote", {}, el("p", {}, review.text),
        review.review_id != null && el("cite", { class: "muted" }, `리뷰 #${review.review_id}`))))
    : el("p", { class: "muted" }, "표시할 대표 리뷰가 없어요."));
  document.body.append(dialog);
  dialog.showModal();
}

// ---------- detail view ----------

const ACTIONS = {
  "Bugs / Crashes": ["충돌 직전 동작과 실행 환경을 묶어 재현하고, 가장 잦은 경로에 회귀 테스트를 추가하세요.", "같은 경로의 충돌 재현율"],
  "Performance / Optimization": ["끊김이 나타난 장면을 고정하고 낮은 사양과 권장 사양에서 프레임 시간을 기록하세요.", "하위 1% FPS와 프레임 지연"],
  "Game Balance": ["언급된 무기·난이도별 승률을 실력 구간으로 나눠 조정안을 시험하세요.", "구간별 승률 격차"],
  "Gameplay": ["반복해서 지적된 플레이 구간을 관찰하고 조작이나 반복 횟수를 바꾼 버전을 비교하세요.", "해당 구간의 중도 이탈률"],
  "UI / Usability": ["불편을 겪은 메뉴에서 같은 과제를 수행하게 하고 탐색 단계를 줄여 보세요.", "과제 완료 시간과 오류율"],
  "Monetization": ["가격과 구성에 대한 불만을 나눠 보고 구매 전에 포함 항목과 추가 비용을 명시하세요.", "가격·구성 관련 문의 비율"],
  "Story / Narrative": ["지적된 장면에서 인과관계와 선택 결과를 다시 전달한 뒤 이해도를 확인하세요.", "장면별 이해도"],
  "Story / Dialogue Length": ["긴 대화에 요약과 건너뛰기를 제공하고 진행 흐름을 비교하세요.", "대화 도중 이탈률"],
  "Content / Open World": ["반복 지적이 많은 지역의 활동과 보상을 재배치한 뒤 탐험 경로를 비교하세요.", "지역별 활동 참여율"],
  "Customization": ["요청이 겹치는 외형 설정을 추려 미리보기로 시험하세요.", "외형 설정 완료율"],
  "Developer Support": ["반복 제보의 처리 상태와 다음 안내 일정을 공개하세요.", "최초 응답 시간과 중복 문의 수"],
  "Quest / Progression Design": ["진행이 막힌 단계의 목표와 조건을 명확히 표시한 뒤 다시 테스트하세요.", "해당 단계 완료율"],
};

function actionPanel(priorities) {
  const items = priorities.filter(p => p.sufficient_evidence && ACTIONS[p.issue_type]).slice(0, 3);
  if (!items.length) return null;
  const detail = el("div", { class: "action-detail", "aria-live": "polite" });
  const buttons = items.map(p => el("button", {
    type: "button", class: "action-choice", onclick: () => select(p),
  }, el("span", {}, issueLabel(p.issue_type)),
  el("span", { class: "action-track" }, el("span", { style: width(p.review_ratio) })),
  el("b", {}, pct(p.review_ratio, 1))));
  function select(item) {
    buttons.forEach((button, index) => button.setAttribute("aria-pressed", String(items[index] === item)));
    const [action, metric] = ACTIONS[item.issue_type];
    const label = issueLabel(item.issue_type);
    detail.replaceChildren(
      el("h3", {}, label, " · ", num(item.review_count), "건"),
      el("p", {}, action),
      el("p", { class: "small" }, "추가로 측정할 지표 · ", metric),
      evidenceButton(label, item.representative_reviews));
  }
  select(items[0]);
  return el("section", { class: "section actions" },
    sectionHead("개선 실험 제안", "우선순위 순으로 표시해요. 막대는 전체 표본에서 각 불만을 언급한 비율이에요."),
    el("div", { class: "card action-layout" },
      el("div", { class: "action-list" }, buttons), detail));
}

function clusterSearch({ auto_k, selected_k, candidates }) {
  if (!auto_k) return null;
  if (!candidates.length) return el("p", { class: "muted" }, "분리도를 비교할 수 없어 군집 2개로 시도했어요.");
  return el("section", { class: "section k-search" },
    sectionHead("군집 수별 분리도", "같은 표본에서 실루엣 점수가 가장 높은 군집 수를 선택했어요. 전체 리뷰로 다시 계산한 점수는 달라질 수 있어요."),
    el("div", { class: "card k-options" }, candidates.map(({ k, score }) =>
      el("div", { class: k === selected_k ? "chosen" : "" },
        el("span", {}, k + "개", k === selected_k && " 선택"), el("b", {}, score.toFixed(3))))));
}

function detailView(result) {
  const top = result.priorities.find((p) => p.issue_type !== OTHER && p.sufficient_evidence);
  const minReviews = result.metadata.config.min_priority_reviews;
  return [
    resultHeader(result),
    freshnessNote(result.metadata),
    kpis(result, top),
    actionPanel(result.priorities),
    el("div", { class: "grid-2" }, recommendCard(result), sentimentCard(result)),
    prioritySection(result.priorities.filter((p) => p.sufficient_evidence), minReviews),
    thinEvidenceSection(result.priorities.filter((p) => !p.sufficient_evidence), minReviews),
    positiveSection(result.positive_aspects, minReviews),
    clusterSearch(result.clustering),
    clusterSection(result.clusters, result.summary.review_count),
    dataQualitySection(result.metadata),
    warningsSection(isBalanced(result.metadata) ? [BALANCED_NOTE, ...result.warnings] : result.warnings),
    configSection(result.metadata.config),
  ].filter(Boolean);
}

function resultHeader({ game, metadata }) {
  const collected = metadata.collection_finished_at_utc;
  const meta = [
    game.app_id != null && `App ID ${game.app_id}`,
    `데이터 ${metadata.data_source}`,
    isBalanced(metadata) ? "표본 추천·비추천 반반" : "표본 최신 리뷰",
    `수집 ${collected ? dateTime(collected) : "시각 확인 불가"} (${metadata.cache_used ? "저장된 리뷰 사용" : "새로 수집"})`,
    `분석 ${dateTime(metadata.analyzed_at_utc)} (${metadata.analysis_cache_hit ? "저장된 결과 사용" : "새로 계산"})`,
  ].filter(Boolean).join(" · ");
  return el("div", { class: "result-head" }, el("h2", {}, game.name ?? "이름 없는 게임"), el("p", { class: "muted" }, meta));
}

function kpi(label, value, sub, tone) {
  return el("div", { class: tone ? `kpi kpi-${tone}` : "kpi" },
    el("span", { class: "kpi-label" }, label),
    el("b", {}, value),
    sub && el("span", { class: "kpi-sub" }, sub));
}

function kpis({ summary, sentiment, clustering, metadata }, top) {
  const silhouette = clustering.silhouette_score;
  const population = steamPopulation(metadata);
  return el("div", { class: "kpis" },
    kpi("분석한 리뷰", `${num(summary.review_count)}건`),
    isBalanced(metadata)
      ? kpi("Steam 전체 추천", population ? pct(population.positive_ratio, 1) : "-",
        `표본은 반반으로 맞춤 (${pct(summary.positive_ratio, 1)})`)
      : kpi("표본 추천", pct(summary.positive_ratio, 1),
        population ? `Steam 전체 ${pct(population.positive_ratio, 1)}` : `비추천 ${pct(summary.negative_ratio, 1)}`),
    kpi("글 감성 평균", signed(sentiment.average_compound), "-1 부정 ~ +1 긍정"),
    kpi("1순위 개선 과제", top ? issueLabel(top.issue_type) : "없음",
      top && `점수 ${top.priority_score.toFixed(3)} · 리뷰 ${num(top.review_count)}건`, "accent"),
    kpi("군집", `${clustering.formed_clusters}개`,
      `분리도 ${silhouette == null ? "-" : silhouette.toFixed(2)} · ${separation(silhouette)}`),
  );
}

function stackedBar(parts) {
  const total = parts.reduce((sum, part) => sum + part.value, 0) || 1;
  const share = (part) => pct(part.value / total);
  return [
    el("div", { class: "stack", role: "img", "aria-label": parts.map((p) => `${p.label} ${share(p)}`).join(", ") },
      parts.filter((p) => p.value > 0).map((p) =>
        el("span", { class: `seg seg-${p.tone}`, style: `flex-grow:${p.value}`, title: `${p.label} ${num(p.value)}건 (${share(p)})` }))),
    el("ul", { class: "legend" },
      parts.map((p) => el("li", {},
        el("i", { class: `dot seg-${p.tone}` }), `${p.label} `, el("b", {}, share(p)),
        el("span", { class: "muted" }, ` ${num(p.value)}건`)))),
  ];
}

function recommendCard({ summary, metadata }) {
  const n = summary.review_count;
  const sampleBar = stackedBar([
    { label: "추천", value: Math.round(summary.positive_ratio * n), tone: "good" },
    { label: "비추천", value: Math.round(summary.negative_ratio * n), tone: "bad" },
  ]);
  const population = steamPopulation(metadata);
  return el("section", { class: "card" },
    el("h3", {}, "Steam 추천 여부"),
    el("p", { class: "muted small" }, isBalanced(metadata)
      ? "분석 표본은 추천·비추천을 반반 골라 만든 값이에요"
      : "리뷰 작성자가 직접 고른 추천 / 비추천"),
    population && [
      el("p", { class: "bar-label" }, `Steam 전체 (${num(population.total)}건)`),
      stackedBar([
        { label: "추천", value: population.positive, tone: "good" },
        { label: "비추천", value: population.negative, tone: "bad" },
      ]),
    ],
    el("p", { class: "bar-label" }, `분석 표본 (${num(n)}건)`),
    sampleBar);
}

function sentimentCard({ sentiment }) {
  return el("section", { class: "card" },
    el("h3", {}, "리뷰 글의 감성"),
    el("p", { class: "muted small" }, "VADER가 글만 읽고 판단 · 추천 여부와 다를 수 있어요"),
    stackedBar([
      { label: "긍정", value: sentiment.positive, tone: "good" },
      { label: "중립", value: sentiment.neutral, tone: "neutral" },
      { label: "부정", value: sentiment.negative, tone: "bad" },
    ]));
}

function sectionHead(title, note) {
  return el("div", { class: "section-head" }, el("h2", {}, title), note && el("p", { class: "muted small" }, note));
}

function prioritySection(items, minReviews) {
  const weights = items[0]?.score_basis.weights;
  // Unclassified reviews are not actionable, so they always go last.
  const ordered = [...items.filter((p) => p.issue_type !== OTHER), ...items.filter((p) => p.issue_type === OTHER)];
  return el("section", { class: "section" },
    sectionHead("개선 우선순위", [
      weights && `점수 = ${weights.frequency} × 언급 빈도 + ${weights.negative_ratio} × 보정 비추천 비율 + ${weights.negative_severity} × 보정 부정 강도`,
      "리뷰가 적은 문제는 비추천 비율과 부정 강도를 전체 표본 평균 쪽으로 보정해요",
      `리뷰 ${minReviews}건 이상에서 나온 문제만 순위를 매겨요`,
    ].filter(Boolean).join(" · ")),
    ordered.length
      ? el("ol", { class: "priority-list" }, ordered.map((p) => priorityRow(p)))
      : el("p", { class: "muted" }, "순위를 매길 만큼 리뷰가 모인 문제가 없어요."));
}

// Issues with too few reviews keep their score for reference but stay out of the ranking above.
function thinEvidenceSection(items, minReviews) {
  if (!items.length) return null;
  return el("section", { class: "section" },
    sectionHead("근거 리뷰 부족", `리뷰 ${minReviews}건 미만에서만 나온 문제라 점수가 높아도 순위에서 뺐어요 · 참고용`),
    el("ol", { class: "priority-list" }, items.map((p) => priorityRow(p))));
}

function priorityRow(p) {
  const basis = p.score_basis;
  const unranked = p.priority_rank == null;
  return el("li", { class: unranked ? "priority card is-other" : "priority card" },
    el("details", {},
      el("summary", {},
        el("span", { class: "rank" }, unranked ? "–" : p.priority_rank),
        el("div", { class: "priority-main" },
          el("div", { class: "priority-title" },
            issueChip(p.issue_type),
            !unranked && p.legacy_rank !== p.priority_rank && el("span", { class: "muted small" }, `보정 전 ${p.legacy_rank}위`),
            p.issue_type === OTHER && el("span", { class: "muted small" }, "불만이지만 정해진 유형에 맞지 않는 리뷰 · 참고용")),
          el("div", { class: "meter" }, el("span", { class: "meter-fill", style: width(p.priority_score) }))),
        el("b", { class: "score" }, p.priority_score.toFixed(3)),
        el("ul", { class: "facts" },
          el("li", {}, "리뷰 ", el("b", {}, `${num(p.review_count)}건`), ` (${pct(p.review_ratio)})`),
          el("li", {}, "관측 비추천 ", el("b", {}, pct(p.negative_ratio))),
          el("li", {}, "관측 부정 강도 ", el("b", {}, p.negative_sentiment_severity.toFixed(2))),
          el("li", { class: "more" }, "점수 구성·리뷰"))),
      el("div", { class: "details-body" },
        el("div", {},
          el("h4", {}, "점수 구성"),
          el("div", { class: "breakdown" },
            scorePart("frequency", basis.frequency_score, basis),
            scorePart("negative_ratio", basis.adjusted_negative_review_ratio, basis,
              [pct(basis.raw_negative_review_ratio, 1), pct(basis.adjusted_negative_review_ratio, 1)]),
            scorePart("negative_severity", basis.adjusted_negative_sentiment_severity, basis,
              [basis.raw_negative_sentiment_severity.toFixed(3), basis.adjusted_negative_sentiment_severity.toFixed(3)]),
            el("div", { class: "part part-total" }, el("b", {}, "합계"),
              el("span", { class: "muted small" }, "반올림 때문에 끝자리가 다를 수 있어요"),
              el("span", { class: "part-calc" }, p.priority_score.toFixed(3)))),
          p.ranking_reason.next_ranked && el("p", { class: "muted small" }, marginText(p.ranking_reason.next_ranked.score_margin))),
        reviewQuotes("가장 부정적인 리뷰", p.representative_reviews))));
}

// Ranked by review count (backend order); aspects below the complaint evidence bar stay listed but unranked.
function positiveSection(items, minReviews) {
  const ordered = [...items.filter((a) => a.sufficient_evidence), ...items.filter((a) => !a.sufficient_evidence)];
  let rank = 0;
  return el("section", { class: "section" },
    sectionHead("좋게 본 점", [
      "리뷰 문장에 구체적인 대상과 칭찬 표현이 함께 나온 경우만 세요",
      "한 리뷰가 여러 요소에 들어갈 수 있어요",
      `리뷰 ${minReviews}건 이상에서 나온 요소만 순위를 매겨요`,
    ].join(" · ")),
    ordered.length
      ? el("ol", { class: "priority-list positive-list" },
        ordered.map((a) => positiveRow(a, a.sufficient_evidence ? ++rank : null)))
      : el("p", { class: "muted" }, "리뷰에서 구체적으로 칭찬한 요소를 찾지 못했어요."));
}

function positiveRow(a, rank) {
  const [label] = POSITIVES[a.aspect_type] || [a.aspect_type];
  const unranked = rank == null;
  return el("li", { class: unranked ? "priority card is-other" : "priority card" },
    el("details", {},
      el("summary", {},
        el("span", { class: "rank" }, unranked ? "–" : rank),
        el("div", { class: "priority-main" },
          el("div", { class: "priority-title" },
            el("span", { class: "chip", style: "--chip:var(--good)", title: a.aspect_type }, label),
            unranked && el("span", { class: "muted small" }, "근거 리뷰 부족 · 참고용"))),
        el("b", { class: "score", title: "전체 리뷰 중 이 요소를 칭찬한 비율" }, pct(a.review_ratio, 1)),
        el("ul", { class: "facts" },
          el("li", {}, "리뷰 ", el("b", {}, `${num(a.review_count)}건`)),
          el("li", {}, "그중 추천 ", el("b", {}, pct(a.positive_ratio))),
          el("li", { class: "more" }, "리뷰 보기"))),
      el("div", { class: "details-body" }, reviewQuotes("글 감성이 가장 긍정적인 리뷰", a.representative_reviews))));
}

function scorePart(component, value, basis, [observed, adjusted] = []) {
  return el("div", { class: "part" },
    el("span", {}, SCORE_PARTS[component]),
    el("div", { class: "meter thin" }, el("span", { class: "meter-fill", style: width(value) })),
    el("span", { class: "part-calc" },
      `${value.toFixed(3)} × ${basis.weights[component]} = ${basis.weighted_contributions[component].toFixed(3)}`),
    observed !== adjusted && el("span", { class: "part-note muted small" }, `관측 ${observed} → 보정 ${adjusted}`));
}

function reviewQuotes(title, reviews) {
  if (!reviews?.length) return null;
  return el("div", { class: "quotes" },
    title && el("h4", {}, title),
    reviews.map((review) => quoteBlock(review.text,
      review.review_id != null && el("cite", { class: "muted" }, `리뷰 #${review.review_id}`))));
}

function clusterSection(clusters, total) {
  const ordered = [...clusters].sort((a, b) => b.review_count - a.review_count);
  return el("section", { class: "section" },
    sectionHead("리뷰 군집", "군집 라벨은 군집 전체의 대표 성격이에요. 개별 리뷰의 불만 유형은 별도이며, 한 리뷰에 여러 유형이 붙을 수 있어요."),
    clusterChart(ordered, total),
    el("div", { class: "cluster-grid" }, ordered.map((c) => clusterCard(c, total))));
}

function clusterChart(clusters, total) {
  return el("div", { class: "card cluster-chart" },
    el("p", { class: "muted small" }, "막대 길이는 분석 리뷰에서 차지하는 비중이에요 · 초록: 추천 · 빨강: 비추천"),
    clusters.map((c) => {
      const description = `군집 ${c.cluster_id + 1} · ${clusterChip(c).textContent} · 리뷰 ${num(c.review_count)}건, 전체의 ${pct(c.review_count / total, 1)}, 추천 ${pct(c.positive_ratio, 1)}, 비추천 ${pct(c.negative_ratio, 1)}`;
      return el("div", { class: "cluster-chart-row", role: "img", "aria-label": description },
        el("div", { class: "cluster-chart-label", "aria-hidden": "true" },
          el("b", {}, `군집 ${c.cluster_id + 1}`), clusterChip(c),
          el("span", { class: "muted small" }, `${num(c.review_count)}건 · ${pct(c.review_count / total, 1)}`)),
        el("div", { class: "cluster-chart-track", "aria-hidden": "true" },
          el("div", { class: "cluster-chart-bar", style: width(c.review_count / total) },
            el("span", { class: "seg-good", style: width(c.positive_ratio) }),
            el("span", { class: "seg-bad", style: width(c.negative_ratio) }))),
        el("p", { class: "muted small", "aria-hidden": "true" }, `추천 ${pct(c.positive_ratio, 1)} · 비추천 ${pct(c.negative_ratio, 1)}`));
    }));
}

function clusterCard(c, total) {
  return el("article", { class: "card cluster" },
    el("header", { class: "cluster-head" },
      el("h3", {}, `군집 ${c.cluster_id + 1}`),
      clusterChip(c),
      el("span", { class: "muted small push" }, `${num(c.review_count)}건 · ${pct(c.review_count / total)}`)),
    el("div", { class: "tags" }, c.keywords.map((keyword) => el("span", { class: "tag" }, keyword))),
    el("div", { class: "cluster-stats" },
      el("div", {},
        el("span", { class: "muted small" }, "Steam 추천"),
        el("b", {}, pct(c.positive_ratio)),
        el("div", { class: "split" },
          el("span", { class: "seg-good", style: `flex-grow:${c.positive_ratio}` }),
          el("span", { class: "seg-bad", style: `flex-grow:${c.negative_ratio}` }))),
      el("div", {}, el("span", { class: "muted small" }, "글 감성 평균"), el("b", {}, signed(c.average_sentiment_score))),
      el("div", {}, el("span", { class: "muted small" }, "부정적인 글"), el("b", {}, pct(c.negative_sentiment_ratio))),
      c.complaint_ratio != null && el("div", {},
        el("span", { class: "muted small" }, "불만 탐지 리뷰"),
        el("b", {}, `${num(c.complaint_review_count)}건 · ${pct(c.complaint_ratio)}`))),
    clusterIssues(c.issue_review_counts),
    el("details", { class: "cluster-reviews" },
      el("summary", {}, `대표 리뷰 ${c.representative_reviews.length}개`),
      reviewQuotes(null, c.representative_reviews)));
}

function clusterIssues(counts) {
  const entries = Object.entries(counts || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) return null;
  return el("div", { class: "tags", "aria-label": "이 군집의 불만 유형" },
    entries.map(([type, count]) => el("span", { class: "tag" }, `${issueLabel(type)} ${num(count)}건`)));
}

function reviewPeriodText(period) {
  if (!period?.actual_start_utc || !period.actual_end_utc) return "확인하지 못했어요";
  return `${dateTime(period.actual_start_utc)} ~ ${dateTime(period.actual_end_utc)}`;
}

function dataQualitySection(metadata) {
  const quality = metadata.data_quality || {};
  const population = steamPopulation(metadata);
  const excluded = Object.entries(quality.preprocessing_excluded_by_reason || {});
  const row = (label, value) => el("li", {}, el("span", { class: "muted" }, label), el("span", {}, value));
  return el("section", { class: "section" },
    sectionHead("데이터 품질", "수집부터 분석까지 리뷰가 몇 건 남았는지 보여드려요"),
    el("div", { class: "kpis" },
      kpi("요청한 리뷰", countOrUnknown(quality.requested_review_count)),
      kpi("Steam에서 받은 리뷰", countOrUnknown(quality.raw_received_count)),
      kpi("제외한 리뷰", countOrUnknown(quality.excluded_total_count)),
      kpi("분석한 리뷰", countOrUnknown(quality.analyzed_review_count))),
    el("ul", { class: "card quality-list" },
      row("Steam 전체 추천", population
        ? `${pct(population.positive_ratio, 1)} (${num(population.positive)} / ${num(population.total)}건)` : "확인하지 못했어요"),
      row("리뷰 작성 기간", reviewPeriodText(metadata.review_period)),
      excluded.length > 0 && row("정제에서 제외", excluded.map(([reason, count]) =>
        `${EXCLUSION_REASONS[reason] || reason} ${num(count)}건`).join(" · ")),
      quality.filter_mismatch_count > 0 && row("추천 조건과 달라 제외", `${num(quality.filter_mismatch_count)}건`),
      quality.analysis_limit_excluded_count > 0 && row("요청 수를 넘어 제외", `${num(quality.analysis_limit_excluded_count)}건`),
      metadata.shortage_reason && row("부족 사유", shortageLabel(metadata.shortage_reason)),
      row("건수 검산", quality.accounting_verified ? "맞아요" : "확인하지 못했어요")));
}

function warningsSection(warnings) {
  if (!warnings?.length) return null;
  return el("section", { class: "card callout warn" },
    el("p", { class: "callout-title" }, "결과를 볼 때 주의할 점"),
    el("ul", {}, warnings.map((warning) => el("li", { title: warning }, translateWarning(warning)))));
}

function configSection(config) {
  return el("details", { class: "config" },
    el("summary", { class: "muted" }, "분석 설정 원본 보기"),
    el("pre", {}, JSON.stringify(config, null, 2)));
}

// ---------- wiring ----------

buildScreens();
for (const button of document.querySelectorAll(".mode-switch button")) {
  button.addEventListener("click", () => setMode(button.dataset.mode));
}
setMode(mode);
checkHealth();
window.addEventListener("hashchange", route);
route();
loadCatalog();
