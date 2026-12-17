// 위하고 반영 시안 — 실제 kafa 화면(app.html)의 el · header · 표 모양으로 그린다(가짜 자료)
window.MOCK = (() => {
  const b = (cls, text) => el("span", { class: "badge " + cls, text });
  const btn = (text, cls, extra) => el("button", { class: "btn " + (cls || "btn-sec"), type: "button", text, ...(extra || {}) });
  const sb = (text, cls) => btn(text, (cls || "btn-sec") + " btn-sm");
  const crumb = (...parts) => {
    const c = $("vh-crumb");
    c.replaceChildren(el("nav", { class: "crumb", "aria-label": "지금 위치" }, parts.flatMap((p, i) => [
      i ? el("span", { "aria-hidden": "true", text: "›" }) : null,
      i === parts.length - 1 ? el("b", { text: p }) : el("button", { type: "button", text: p })])));
  };
  const chips = (items) => el("div", { class: "chips" }, items.map(([t, n, on, tone]) =>
    el("button", { class: "chip", type: "button", "aria-pressed": String(!!on), "data-tone": tone || null },
      tone ? el("span", { class: "dot" }) : null, t, n !== undefined ? el("b", { text: String(n) }) : null)));
  const card = (style, ...kids) => el("section", { class: "card", style: "padding:14px 18px;" + (style || "") }, ...kids);
  const arrow = (from, to) => from === to || to === undefined
    ? el("span", { class: "note", text: from || "—" })
    : el("span", { style: "white-space:nowrap" }, el("span", { class: "note", style: "text-decoration:line-through", text: from }),
        " → ", el("b", { style: "color:var(--accent-dk)", text: to }));
  const table = (heads, rows, widths) => el("div", { class: "scroll", style: "overflow:auto;border:1px solid var(--line2);border-radius:8px" },
    el("table", { class: "wgrid", style: "width:100%" },
      el("thead", {}, el("tr", {}, heads.map((h, i) => el("th", { text: h, style: widths && widths[i] ? `width:${widths[i]}` : null })))),
      el("tbody", {}, rows)));
  const stat = (label, n, sub, tone) => el("div", { class: "card", style: `padding:12px 16px;flex:1 1 180px;border-left:4px solid var(--${tone || "accent"})` },
    el("div", { class: "note", text: label }), el("div", { style: "font-size:1.6em;font-weight:700", text: n }),
    sub ? el("div", { class: "note", style: "font-size:.85em", text: sub }) : null);

  // ── 1. 위하고 반영 차례(수임처가 많을 때) ──
  function queue() {
    S.route = "uploads";
    header("위하고 반영", "kafa 에서 끝낸 결과를 위하고 신용카드 화면에 고쳐 넣고, 다시 읽어 맞춰 봅니다 — 저장 · 전송은 직접",
      btn("위하고 창 열기"), btn("차례로 모두 반영 (12곳)", "btn-pri"));
    crumb("위하고 반영");
    const st = { stop: ["b-bad", "멈춤"], wait: ["b-warn", "반영할 차례"], run: ["b-ai", "고치는 중"], check: ["b-hist", "대조 확인"], send: ["b-ok", "전송 기다림"], done: ["b-mute", "끝"] };
    const R = [
      ["가나상사", 23, 31, 4, "check", "다름 1 · 못 찾음 2", [sb("대조표 보기", "btn-pri")]],
      ["다온인쇄", 12, 12, 0, "run", "8 / 12 고침", [sb("지켜보기")]],
      ["하늘커피", 6, 7, 0, "stop", "위하고 로그인이 풀려 멈춤(3 / 6 고침) — 다시 로그인한 뒤 이어서", [sb("이어서", "btn-pri")]],
      ["라온식당", 41, 58, 2, "wait", "", [sb("바꿀 것 보기"), sb("반영", "btn-pri")]],
      ["마루건설", 1032, 1210, 12, "wait", "줄이 많음 — 약 20분", [sb("바꿀 것 보기"), sb("반영", "btn-pri")]],
      ["바다상회", 8, 9, 0, "send", "대조 다 맞음", [sb("전송했어요", "btn-pri")]],
      ["사랑치과", 0, 0, 1, "wait", "바꿀 것 없음 — 위하고 값 그대로", [sb("확인만", "btn-sec")]],
      ["아라약국", 5, 5, 0, "wait", "계정 없음 1 — 전표 검토 먼저", [sb("전표 검토로", "btn-sec")]],
    ].map(([n, rows, cells, skip, s, note, acts]) => el("tr", {},
      el("td", { class: "vend", style: "text-align:left;font-weight:600", text: n }),
      el("td", { class: "r", text: rows ? `${rows.toLocaleString()}줄 · ${cells.toLocaleString()}칸` : "—" }),
      el("td", { text: skip ? `${skip}줄` : "—" }),
      el("td", {}, b(st[s][0], st[s][1])),
      el("td", { style: "text-align:left", class: "note", text: note }),
      el("td", { style: "text-align:right;white-space:nowrap" }, el("span", { style: "display:inline-flex;gap:6px" }, ...acts))));
    $("view").replaceChildren(
      card("", el("div", { style: "display:flex;gap:12px;align-items:center;flex-wrap:wrap" },
        chips([["반영할 차례", 12, true, "warn"], ["고치는 중", 1, false, "ai"], ["대조 확인", 3, false], ["전송 기다림", 4, false, "ok"], ["끝", 31, false, "mute"]]),
        el("input", { type: "search", class: "board-find", placeholder: "수임처 찾기", style: "margin-left:auto" }))),
      card("margin-top:12px", table(["수임처", "바꿀 것", "반영 안 함", "상태", "메모", ""], R, ["", "150px", "90px", "110px", "", "230px"])),
      el("p", { class: "note", style: "margin:10px 4px", text: "'차례로 모두 반영'은 위 차례대로 한 곳씩 — 끝난 곳은 '대조 확인'으로 옮겨 가고, 그동안 다른 일을 하셔도 됩니다. 위하고 창은 만지지 마세요." }));
  }

  // ── 2. 반영 전 — 바꿀 것 보기(수임처 하나) ──
  function before() {
    S.route = "uploads";
    header("위하고 반영 — 가나상사", "2026년 11월분 · 위하고 신용카드 화면에서 고칠 줄과 칸",
      btn("전표 검토로"), btn("위하고에 반영 시작 (23줄)", "btn-pri"));
    crumb("위하고 반영", "가나상사");
    const R = [
      ["11-02", "새벽정육점", "86,000", ["미추천", "(판)복리후생비"], ["카과"], ["보통예금", "인출금"], "이력 3건 같음", "ai"],
      ["11-03", "합성카페", "12,500", ["(판)접대비"], ["카과", "일반"], ["인출금"], "접대비는 불공제", "ok"],
      ["11-05", "한결인쇄", "154,000", ["미추천", "(판)도서인쇄비"], ["카과"], ["인출금"], "담당자가 고름", "ok"],
      ["11-08", "네이버파이낸셜", "39,000", ["미추천", "(판)소모품비"], ["카과"], ["보통예금", "인출금"], "수임처 답: 합성문구 · 볼펜", "ai"],
      ["11-14", "늘봄식당", "48,000", ["(판)복리후생비"], ["카과", "일반"], ["인출금"], "세액 0 — 간이과세자", "warn"],
      ["11-20", "금융결제원", "32,100", ["(판)세금과공과", "(판)지급수수료"], ["일반"], ["현금", "인출금"], "지로 규칙", "mute"],
    ].map(([d, v, t, dr, ty, cr, why, tone]) => el("tr", {},
      el("td", { class: "pickc lane-" + tone, text: d }), el("td", { class: "vend", style: "text-align:left", text: v }), el("td", { class: "r", text: t }),
      el("td", {}, arrow(dr[0], dr[1])), el("td", {}, arrow(ty[0], ty[1])), el("td", {}, arrow(cr[0], cr[1])),
      el("td", { class: "note", style: "text-align:left", text: why })));
    $("view").replaceChildren(
      el("div", { style: "display:flex;gap:12px;flex-wrap:wrap" },
        stat("바꿀 줄", "23줄", "칸 31 — 차변 18 · 유형 9 · 대변 4"),
        stat("이미 맞는 줄", "158줄", "위하고 값 = kafa 값 — 건드리지 않음", "ok"),
        stat("반영하지 않음", "4줄", "계정 없음 1 · 올리지 않음 2 · 개인카드 1", "warn")),
      el("div", { class: "warnbox", style: "margin:12px 0 0;display:flex;gap:10px;align-items:center;flex-wrap:wrap" },
        el("b", { text: "계정 없음 1줄" }), "— 이 줄은 위하고에 손대지 않고 그대로 둡니다. 정하려면 전표 검토에서 고른 뒤 다시 보세요.", sb("그 줄 보기")),
      card("margin-top:12px",
        el("div", { style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:10px" },
          chips([["바꿀 것 전체", 23, true], ["차변", 18], ["유형", 9], ["대변", 4]]),
          el("label", { class: "note", style: "display:flex;gap:6px;align-items:center;margin-left:auto" }, el("input", { type: "checkbox" }), "같은 값끼리 묶어 보기(위하고 일괄 변경)")),
        table(["날짜", "거래처", "합계", "차변계정 (위하고 → kafa)", "유형", "대변", "까닭"], R, ["64px", "", "90px", "", "120px", "150px", ""])),
      el("div", { class: "card c", style: "margin-top:12px" },
        el("h3", { text: "반영하면" }),
        el("ol", { style: "margin:0;padding-left:20px;line-height:1.9" },
          el("li", { text: "kafa 의 위하고 창에서 가나상사 회계를 열고, 신용카드 화면 11월의 위 23줄을 찾아 칸만 고칩니다." }),
          el("li", { text: "줄을 하나로 못 찾거나, 그새 위하고 값이 바뀌었으면 고치지 않고 대조표에 남깁니다." }),
          el("li", { text: "다 고치면 신용카드 화면을 다시 읽어 대조표를 보여 드립니다." }),
          el("li", {}, el("b", { text: "저장 · 전송은 위하고 화면에서 직접" }), " 하셔야 합니다(프로그램은 누르지 않습니다).")),
        el("p", { class: "note", style: "margin:0", text: "고치기 전 값은 이 PC 에 남겨 두어, 대조표에서 '원래대로 되돌리기'로 되돌릴 수 있습니다." })));
  }

  // ── 3. 반영 중 ──
  function running() {
    S.route = "uploads";
    header("위하고 반영 — 가나상사", "2026년 11월분 · 위하고 창에서 고치는 중", btn("멈춤"));
    crumb("위하고 반영", "가나상사");
    const L = [
      ["ok", "✓", "11-02 새벽정육점 86,000", "차변 미추천 → (판)복리후생비 · 대변 → 인출금"],
      ["ok", "✓", "11-03 합성카페 12,500", "유형 카과 → 일반 · 대변 → 인출금"],
      ["warn", "건너뜀", "11-05 한결인쇄 154,000", "같은 날 · 같은 금액 줄이 2개라 어느 줄인지 모름 — 대조표에 남김"],
      ["ok", "✓", "11-08 네이버파이낸셜 39,000", "차변 미추천 → (판)소모품비 · 대변 → 인출금"],
      ["ai", "고치는 중", "11-14 늘봄식당 48,000", "유형 칸"],
    ].map(([tone, w, row, what]) => el("tr", {}, el("td", {}, b("b-" + tone, w)), el("td", { style: "text-align:left", text: row }),
      el("td", { class: "note", style: "text-align:left", text: what })));
    $("view").replaceChildren(
      card("", el("div", { style: "display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px" },
          el("b", { style: "font-size:1.2em", text: "14 / 23줄" }), el("span", { class: "note", text: "고침 13 · 건너뜀 1 · 남은 9 — 약 1분" })),
        el("div", { class: "track", style: "margin-top:10px" }, el("div", { class: "fill", style: "width:61%" }))),
      el("div", { class: "warnbox", style: "margin:12px 0 0", text: "위하고 창은 끝날 때까지 만지지 마세요. 멈추려면 위 '멈춤' — 고친 줄은 그대로 두고, 다시 누르면 남은 줄부터 합니다." }),
      card("margin-top:12px", el("h3", { style: "margin:0 0 8px", text: "고친 차례" }), table(["", "줄", "고친 것"], L, ["90px", "260px", ""])));
  }

  // ── 4. 반영 후 — 대조표 ──
  function after() {
    S.route = "uploads";
    header("대조표 — 가나상사", "2026년 11월분 · 위하고 신용카드 화면을 다시 읽어 kafa 결과와 맞춰 봤습니다(12-17 14:32 읽음)",
      btn("다시 읽기"), btn("원래대로 되돌리기"), btn("전송했어요", "btn-pri"));
    crumb("위하고 반영", "가나상사", "대조표");
    const R = [
      ["b-bad", "다름", "11-03", "합성카페", "12,500", "유형", "일반", "카과", [sb("위하고 값이 맞음"), sb("다시 고치기", "btn-pri")]],
      ["b-warn", "못 찾음 ×2", "11-05", "한결인쇄 (같은 날 · 같은 금액 2줄)", "154,000", "차변", "(판)도서인쇄비", "미추천", [sb("위하고에서 직접"), sb("그 줄 보기")]],
      ["b-ai", "새 줄", "11-29", "합성마트", "27,500", "—", "(kafa 에 없음)", "미추천", [sb("다음 처리하기에 넣기")]],
    ].map(([cls, w, d, v, t, f, k, wh, acts]) => el("tr", {},
      el("td", {}, b(cls, w)), el("td", { text: d }), el("td", { class: "vend", style: "text-align:left", text: v }), el("td", { class: "r", text: t }),
      el("td", { text: f }), el("td", { style: "font-weight:600", text: k }), el("td", { text: wh }),
      el("td", { style: "text-align:right;white-space:nowrap" }, el("span", { style: "display:inline-flex;gap:6px" }, ...acts))));
    $("view").replaceChildren(
      el("div", { style: "display:flex;gap:12px;flex-wrap:wrap" },
        stat("맞음", "177줄", "kafa 값 = 위하고 지금 값", "ok"),
        stat("다름", "1줄", "위하고에서 다른 값으로 바뀜", "bad"),
        stat("못 찾음 · 새 줄", "3줄", "못 찾음 2 · kafa 에 없는 새 줄 1", "warn"),
        stat("아직", "0줄", "고치지 못하고 원래 값 그대로", "mute")),
      card("margin-top:12px",
        el("div", { style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:10px" },
          chips([["맞지 않는 것만", 3, true], ["다름", 1], ["못 찾음", 2], ["새 줄", 1], ["전체", 181]])),
        table(["", "날짜", "거래처", "합계", "칸", "kafa", "위하고 지금", "할 일"], R, ["70px", "60px", "", "84px", "50px", "", "", "250px"])),
      el("div", { class: "card c", style: "margin-top:12px" },
        el("h3", { text: "다음" }),
        el("ol", { style: "margin:0;padding-left:20px;line-height:1.9" },
          el("li", {}, "위 줄을 정리하세요 — ", el("b", { text: "다름" }), "은 위하고 값이 맞으면 '위하고 값이 맞음'(다음 달 추천에 반영), 아니면 '다시 고치기'."),
          el("li", { text: "위하고 신용카드 화면에서 저장 → 전송하세요(카과는 매입매출전표, 일반은 일반전표로 갑니다)." }),
          el("li", { text: "전송했으면 위 '전송했어요' — 이 달은 '끝'으로 넘어갑니다." })),
        el("p", { class: "note", style: "margin:0", text: "대조표는 이 PC 에만 남습니다. 맞지 않는 줄이 남아 있으면 '전송했어요'를 누를 때 한 번 더 묻습니다." })));
  }

  // ── 5. 수임처 작업 화면의 ④ ──
  function work() {
    S.route = "work"; S.cSel = "가나상사";
    header("가나상사", "개인 · 직원 있음 · 2026년 11월분 할 일", btn("상세 정보"), btn("폴더 열기"));
    const step = (i, cls, title, sw, ...kids) => el("li", { class: "card step-w " + cls }, el("span", { class: "num", text: cls === "done" ? "✓" : String(i) }),
      el("div", { class: "body" }, el("h3", {}, title, el("span", { class: "sw", text: sw })), ...kids));
    $("view").replaceChildren(el("div", { class: "work-g" }, el("ol", { class: "steps-w" },
      step(1, "done", "① 자료 넣기", "다 했어요"), step(2, "done", "② 처리하기", "다 했어요"), step(3, "done", "③ 전표 검토", "다 골랐습니다"),
      step(4, "now", "④ 위하고 반영 · 대조", "대조 확인 — 맞지 않는 줄 4",
        el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, b("b-ok", "맞음 177"), b("b-bad", "다름 1"), b("b-warn", "못 찾음 2"), b("b-ai", "새 줄 1")),
        el("div", { class: "acts" }, btn("대조표 보기", "btn-pri"), btn("바꿀 것 보기"), btn("다시 반영")),
        el("p", { class: "note", style: "margin:0", text: "다 맞으면 위하고에서 저장 · 전송한 뒤 '전송했어요'. 대표자 개인카드 1줄은 위하고에 없어 업로드본으로 올립니다." }))),
      el("aside", { class: "cl-col" }, el("section", { class: "card c" }, el("h3", { text: "반영 기록" }),
        el("p", { class: "note", style: "margin:0;line-height:1.8;white-space:pre-line", text: "12-17 14:28 반영 23줄(건너뜀 1)\n12-17 14:32 다시 읽음 181줄\n고치기 전 값 남겨 둠 — 되돌릴 수 있음" })))));
  }
  // ── 6. 멈춤(예외) — 로그인 풀림 · 화면이 달라짐 ──
  function stopped() {
    S.route = "uploads";
    header("위하고 반영 — 하늘커피", "2026년 11월분 · 멈췄습니다", btn("고친 줄 원래대로"), btn("이어서", "btn-pri"));
    crumb("위하고 반영", "하늘커피");
    $("view").replaceChildren(
      el("div", { class: "warnbox", style: "border-color:var(--bad-line);background:var(--bad-bg);color:var(--bad);display:flex;flex-direction:column;gap:6px" },
        el("b", { style: "font-size:1.1em", text: "위하고 로그인이 풀려 멈췄습니다 (3 / 6줄 고침)" }),
        el("span", { style: "color:var(--fg2)", text: "위하고 창에서 다시 로그인(이메일 인증)한 뒤 '이어서'를 누르세요. 고친 3줄은 그대로 두고 남은 3줄부터 합니다. 이미 고친 줄을 또 고치지 않습니다." })),
      card("margin-top:12px", el("h3", { style: "margin:0 0 8px", text: "이럴 때도 멈춥니다" }),
        table(["까닭", "kafa 가 하는 것", "하실 일"], [
          ["위하고 로그인이 풀림 · 창을 닫음", "고친 줄까지 기록하고 멈춤", "다시 로그인 → 이어서"],
          ["다른 회사가 열려 있음", "아무것도 고치지 않고 멈춤", "이어서(프로그램이 다시 엽니다)"],
          ["신용카드 화면 모양이 바뀜", "아무것도 고치지 않고 멈춤 · 화면 구조만 기록(가림)", "아드님께 알려 주세요"],
          ["칸에 값을 넣었는데 위하고가 받지 않음", "그 줄은 원래 값으로 두고 다음 줄", "대조표에서 확인"],
          ["표가 다 뜨지 않음(줄 수가 다름)", "고치지 않고 멈춤", "잠시 뒤 이어서"],
        ].map((r) => el("tr", {}, r.map((x) => el("td", { style: "text-align:left", text: x })))), ["", "", ""])));
  }
  function confirmSend() {
    after();
    const v = veil(el("h2", { text: "전송했어요 — 가나상사 2026년 11월분" }),
      el("p", { text: "대조표에 맞지 않는 줄이 아직 3줄 있습니다(다름 1 · 못 찾음 2)." }),
      el("p", { class: "note", text: "그 줄도 위하고에서 확인하고 전송하셨으면 '그래도 끝으로'. 아니면 취소하고 대조표에서 정리하세요." }),
      el("div", { class: "row" }, btn("취소"), btn("그래도 끝으로", "btn-pri")));
    return v;
  }
  // ── 8. 화면 안 로딩 — 걸러 보기 · 다시 읽기처럼 화면 안에서 기다릴 때(사용자 2026-12-17) ──
  function areaLoading() {
    after();
    const spin = () => { const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", "ld-spin"); svg.setAttribute("width", "22"); svg.setAttribute("height", "22"); svg.setAttribute("viewBox", "0 0 40 40");
      svg.innerHTML = '<circle cx="20" cy="20" r="16" fill="none" stroke="#d3e7e3" stroke-width="5"/><path d="M20 4a16 16 0 0 1 16 16" fill="none" stroke="#0e6a62" stroke-width="5" stroke-linecap="round"/>';
      return svg; };
    const chipsBox = document.querySelector("#view .chips");
    [...chipsBox.children].forEach((c, i) => c.setAttribute("aria-pressed", String(i === 1)));
    const tbl = document.querySelector("#view .card .scroll");
    tbl.style.position = "relative";
    tbl.append(el("div", { style: "position:absolute;inset:0;background:rgba(250,251,250,.72);display:flex;align-items:center;justify-content:center" },
      el("div", { class: "ld-card", style: "flex-direction:row;align-items:center;gap:12px;padding:10px 16px" }, spin(), el("strong", { text: "'다름'만 걸러 보는 중…" }))));
    const top = $("vh").querySelector(".tools");
    top.querySelector("button").replaceWith(el("button", { class: "btn btn-sec", type: "button", disabled: true }, spin(), " 다시 읽는 중… 12초"));
  }
  // ── 4'. 대조표(사용자 2026-12-17) — kafa 표와 위하고 표를 나란히, 날짜 · 거래처 · 합계 · 확정계정 · 확정유형만, 맞음 · 다름은 표 안에 ──
  function compare() {
    S.route = "uploads";
    header("대조표 — 가나상사", "2026년 11월분 · kafa 가 가진 표와 위하고 신용카드 표(12-17 14:32 읽음)를 날짜 · 거래처 · 합계로 이어 맞춰 봤습니다",
      btn("다시 읽기"), btn("원래대로 되돌리기"), btn("전송했어요", "btn-pri"));
    crumb("위하고 반영", "가나상사", "대조표");
    // [상태, 묶음, kafa(날짜 거래처 합계 계정 유형) | null, 위하고 | null, 다른 칸들]
    const K = (d, v, t, a, y) => ({ d, v, t, a, y });
    const R = [
      ["ok", null, K("11-02", "새벽정육점", "86,000", "(판)복리후생비", "카과"), K("11-02", "새벽정육점", "86,000", "(판)복리후생비", "카과"), []],
      ["bad", null, K("11-03", "합성카페", "12,500", "(판)접대비", "일반"), K("11-03", "합성카페", "12,500", "(판)접대비", "카과"), ["y"]],
      ["grp-ok", "같은 건 3줄 — 줄을 가를 수 없어 묶어 비교: 소모품비 2 · 복리후생비 1 = 같음", null, null, []],
      ["ok g", null, K("11-05", "한결인쇄", "4,500", "(판)소모품비", "카과"), K("11-05", "한결인쇄", "4,500", "(판)소모품비", "카과"), []],
      ["ok g", null, K("11-05", "한결인쇄", "4,500", "(판)소모품비", "카과"), K("11-05", "한결인쇄", "4,500", "(판)소모품비", "카과"), []],
      ["ok g", null, K("11-05", "한결인쇄", "4,500", "(판)복리후생비", "카과"), K("11-05", "한결인쇄", "4,500", "(판)복리후생비", "카과"), []],
      ["bad", null, K("11-08", "네이버파이낸셜", "39,000", "(판)소모품비", "카과"), K("11-08", "네이버파이낸셜", "39,000", "미추천", "카과"), ["a"]],
      ["grp-bad", "같은 건 2줄 — 값이 같아 묶어 비교: 여비교통비 2 ↔ 여비교통비 1 · 미추천 1", null, null, []],
      ["ok g", null, K("11-12", "한국도로공사", "3,300", "(판)여비교통비", "일반"), K("11-12", "한국도로공사", "3,300", "(판)여비교통비", "일반"), []],
      ["bad g", null, K("11-12", "한국도로공사", "3,300", "(판)여비교통비", "일반"), K("11-12", "한국도로공사", "3,300", "미추천", "일반"), ["a"]],
      ["grp-warn", "같은 건인데 줄 수가 다름 — kafa 2줄 ↔ 위하고 3줄(1줄은 위하고 '중복전표')", null, null, []],
      ["ok g", null, K("11-15", "합성편의점", "2,000", "(판)복리후생비", "카과"), K("11-15", "합성편의점", "2,000", "(판)복리후생비", "카과"), []],
      ["ok g", null, K("11-15", "합성편의점", "2,000", "(판)복리후생비", "카과"), K("11-15", "합성편의점", "2,000", "(판)복리후생비", "카과"), []],
      ["only-w g", null, null, K("11-15", "합성편의점", "2,000", "미추천", "카과"), ["dup"]],
      ["only-k", null, K("11-20", "합성마트", "27,500", "(판)소모품비", "카과"), null, ["personal"]],
      ["only-w", null, null, K("11-29", "합성문구", "9,900", "미추천", "카과"), ["new"]],
    ];
    const mark = { ok: ["b-ok", "맞음"], bad: ["b-bad", "다름"], "only-k": ["b-warn", "위하고에 없음"], "only-w": ["b-ai", "위하고에만"] };
    const side = (who) => {
      const rows = R.map(([st, grp, k, w, diff]) => {
        const kind = st.split(" ")[0], inG = st.includes(" g");
        if (grp) return el("tr", { class: "grp" }, el("td", { colspan: who === "w" ? 6 : 5, style: "text-align:left;background:" +
          (kind === "grp-ok" ? "var(--ok-bg)" : kind === "grp-bad" ? "var(--bad-bg)" : "var(--warn-bg)") + ";font-weight:600;font-size:11.5px", text: who === "k" ? "▼ " + grp : "" }));
        const r = who === "k" ? k : w;
        const cells = r ? [
          el("td", { text: r.d }), el("td", { class: "vend", style: "text-align:left", text: r.v }), el("td", { class: "r", text: r.t }),
          el("td", { style: who === "w" && diff.includes("a") ? "background:var(--bad-bg);color:var(--bad);font-weight:700" : "", text: r.a }),
          el("td", { style: who === "w" && diff.includes("y") ? "background:var(--bad-bg);color:var(--bad);font-weight:700" : "", text: r.y })]
          : [el("td", { colspan: 5, class: "note", style: "text-align:center;background:repeating-linear-gradient(135deg,#f4f6f5,#f4f6f5 6px,#eceff0 6px,#eceff0 12px)",
              text: diff.includes("personal") ? "— 위하고에 없음(대표자 개인카드 · 업로드로)" : "— kafa 에 없음" })];
        const m = mark[kind];
        const why = diff.includes("dup") ? "위하고 중복전표" : diff.includes("new") ? "처리 뒤 들어온 줄" : "";
        const stCell = who === "w" ? [el("td", { style: "white-space:nowrap" }, m ? b(m[0], m[1]) : null, why ? el("div", { class: "note", style: "font-size:10.5px", text: why }) : null)] : [];
        return el("tr", { style: inG ? "box-shadow:inset 3px 0 0 #9aa5a0" : "" }, ...stCell, ...cells);
      });
      const heads = (who === "w" ? ["상태"] : []).concat(["날짜", "거래처", "합계", "확정계정", "확정유형"]);
      return el("div", { style: "min-width:0;display:flex;flex-direction:column;gap:6px" },
        el("div", { style: "display:flex;align-items:baseline;gap:8px" }, el("b", { text: who === "k" ? "kafa — 작업 마친 것" : "위하고 — 신용카드 화면에서 읽은 것" }),
          el("span", { class: "note", text: who === "k" ? "확정 계정 · 확정 유형" : "12-17 14:32 읽음" })),
        el("div", { class: "scroll", style: "overflow:auto;border:1px solid var(--line2);border-radius:8px" },
          el("table", { class: "wgrid", style: "width:100%" }, el("thead", {}, el("tr", {}, heads.map((h) => el("th", { text: h })))), el("tbody", {}, rows))));
    };
    $("view").replaceChildren(
      card("", el("div", { style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap" },
        chips([["전체", 13, true], ["맞음", 8, false, "ok"], ["다름", 3, false, "warn"], ["같은 건 여럿", "3묶음"], ["한쪽에만", 3]]),
        el("span", { class: "note", style: "margin-left:auto", text: "같은 건 = 날짜 · 거래처 · 합계가 같은 줄" }))),
      card("margin-top:12px", el("div", { style: "display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);gap:12px" }, side("k"), side("w"))),
      el("p", { class: "note", style: "margin:10px 4px", text: "다른 칸은 위하고 표에 빨갛게. 회색 세로 줄은 같은 건 묶음 — 줄을 가를 수 없으면 묶음 안의 값 개수로 비교합니다. 두 표는 함께 움직입니다." }));
  }
  // ── 4''. 대조표 — 표를 아예 나눠(사용자 2026-12-17): kafa 표 · 위하고 표가 각자 카드 · 제목 · 건수 · 스크롤, 줄 맞춤 빈칸 없음 ──
  function compareSplit() {
    S.route = "uploads";
    header("대조표 — 가나상사", "2026년 11월분 · 날짜 · 거래처 · 합계가 같으면 같은 건으로 보고 확정계정 · 확정유형을 맞춰 봤습니다",
      btn("다시 읽기"), btn("원래대로 되돌리기"), btn("전송했어요", "btn-pri"));
    crumb("위하고 반영", "가나상사", "대조표");
    const K = (st, d, v, t, a, y, extra) => ({ st, d, v, t, a, y, ...(extra || {}) });
    const kafa = [
      K("ok", "11-02", "새벽정육점", "86,000", "(판)복리후생비", "카과"),
      K("bad", "11-03", "합성카페", "12,500", "(판)접대비", "일반", { bad: "y" }),
      K("ok", "11-05", "한결인쇄", "4,500", "(판)소모품비", "카과", { same: "1/3" }),
      K("ok", "11-05", "한결인쇄", "4,500", "(판)소모품비", "카과", { same: "2/3" }),
      K("ok", "11-05", "한결인쇄", "4,500", "(판)복리후생비", "카과", { same: "3/3" }),
      K("bad", "11-08", "네이버파이낸셜", "39,000", "(판)소모품비", "카과", { bad: "a", sel: true }),
      K("ok", "11-12", "한국도로공사", "3,300", "(판)여비교통비", "일반", { same: "1/2" }),
      K("bad", "11-12", "한국도로공사", "3,300", "(판)여비교통비", "일반", { same: "2/2", bad: "a" }),
      K("ok", "11-15", "합성편의점", "2,000", "(판)복리후생비", "카과", { same: "1/2" }),
      K("ok", "11-15", "합성편의점", "2,000", "(판)복리후생비", "카과", { same: "2/2" }),
      K("only", "11-20", "합성마트", "27,500", "(판)소모품비", "카과", { why: "개인카드 — 업로드로" }),
    ];
    const weh = [
      K("ok", "11-02", "새벽정육점", "86,000", "(판)복리후생비", "카과"),
      K("bad", "11-03", "합성카페", "12,500", "(판)접대비", "카과", { bad: "y" }),
      K("ok", "11-05", "한결인쇄", "4,500", "(판)소모품비", "카과", { same: "1/3" }),
      K("ok", "11-05", "한결인쇄", "4,500", "(판)복리후생비", "카과", { same: "2/3" }),
      K("ok", "11-05", "한결인쇄", "4,500", "(판)소모품비", "카과", { same: "3/3" }),
      K("bad", "11-08", "네이버파이낸셜", "39,000", "미추천", "카과", { bad: "a", sel: true }),
      K("ok", "11-12", "한국도로공사", "3,300", "(판)여비교통비", "일반", { same: "1/2" }),
      K("bad", "11-12", "한국도로공사", "3,300", "미추천", "일반", { same: "2/2", bad: "a" }),
      K("ok", "11-15", "합성편의점", "2,000", "(판)복리후생비", "카과", { same: "1/3" }),
      K("ok", "11-15", "합성편의점", "2,000", "(판)복리후생비", "카과", { same: "2/3" }),
      K("only", "11-15", "합성편의점", "2,000", "미추천", "카과", { same: "3/3", why: "위하고 중복전표" }),
      K("only", "11-29", "합성문구", "9,900", "미추천", "카과", { why: "kafa 처리 뒤 들어온 줄" }),
    ];
    const tag = { ok: ["b-ok", "맞음"], bad: ["b-bad", "다름"] };
    const one = (who, rows) => {
      const only = who === "k" ? "위하고에 없음" : "kafa 에 없음";
      const trs = rows.map((r) => el("tr", { class: r.sel ? "sel" : "", style: r.same ? "box-shadow:inset 3px 0 0 #9aa5a0" : "" },
        el("td", { style: "white-space:nowrap" }, r.st === "only" ? b("b-warn", only) : b(tag[r.st][0], tag[r.st][1]),
          r.why ? el("div", { class: "note", style: "font-size:10.5px", text: r.why }) : null,
          r.same ? el("div", { class: "note", style: "font-size:10.5px", title: "날짜 · 거래처 · 합계가 같은 줄 묶음", text: "같은 건 " + r.same }) : null),
        el("td", { text: r.d }), el("td", { class: "vend", style: "text-align:left", text: r.v }), el("td", { class: "r", text: r.t }),
        el("td", { style: r.bad === "a" ? "background:var(--bad-bg);color:var(--bad);font-weight:700" : "", text: r.a }),
        el("td", { style: r.bad === "y" ? "background:var(--bad-bg);color:var(--bad);font-weight:700" : "", text: r.y })));
      const n = (st) => rows.filter((r) => r.st === st).length;
      return el("section", { class: "card", style: "padding:14px 16px;min-width:0;display:flex;flex-direction:column;gap:10px" },
        el("div", { style: "display:flex;align-items:baseline;gap:10px;flex-wrap:wrap" },
          el("h3", { style: "margin:0", text: who === "k" ? "kafa 표" : "위하고 표" }),
          el("span", { class: "note", text: who === "k" ? "작업 마친 것 · 확정 계정 · 확정 유형" : "신용카드 화면에서 읽음 · 12-17 14:32" }),
          el("span", { style: "margin-left:auto;display:flex;gap:6px" }, b("b-mute", `${rows.length}줄`), b("b-ok", `맞음 ${n("ok")}`), b("b-bad", `다름 ${n("bad")}`), b("b-warn", `${only} ${n("only")}`))),
        el("div", { class: "scroll", style: "overflow:auto;max-height:520px;border:1px solid var(--line2);border-radius:8px" },
          el("table", { class: "wgrid", style: "width:100%" },
            el("thead", {}, el("tr", {}, ["상태", "날짜", "거래처", "합계", "확정계정", "확정유형"].map((h) => el("th", { text: h })))),
            el("tbody", {}, trs))));
    };
    $("view").replaceChildren(
      card("", el("div", { style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap" },
        chips([["전체", "", true], ["다름만", 3], ["한쪽에만", 3], ["같은 건 여럿", "3묶음"]]),
        el("span", { class: "note", style: "margin-left:auto", text: "줄을 누르면 다른 표의 같은 건이 함께 밝아집니다(지금: 11-08 네이버파이낸셜)" }))),
      el("div", { style: "display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:12px" }, one("k", kafa), one("w", weh)));
  }
  // ── 4c. 위하고 전 / 후(사용자 2026-12-17) — 전표 검토와 같은 촘촘한 표. 후 표는 kafa 와 같으면 녹색 · 다르면 노란색 ──
  function beforeAfter() {
    S.route = "uploads";
    $("view").className = "view dapji";
    header("대조표 — 가나상사", "2026년 11월분 · 위하고 신용카드 표를 고치기 전 / 고친 뒤로 — 고친 뒤 표는 kafa 와 같으면 녹색, 다르면 노란색",
      btn("다시 읽기"), btn("원래대로 되돌리기"), btn("전송했어요", "btn-pri"));
    crumb("위하고 반영", "가나상사", "대조표");
    const R = [
      ["11-02", "새벽정육점", "86,000", ["미추천", "카과"], ["(판)복리후생비", "카과"], ["(판)복리후생비", "카과"]],
      ["11-03", "합성카페", "12,500", ["(판)접대비", "카과"], ["(판)접대비", "카과"], ["(판)접대비", "일반"]],
      ["11-05", "한결인쇄", "4,500", ["미추천", "카과"], ["(판)소모품비", "카과"], ["(판)소모품비", "카과"], "1/3"],
      ["11-05", "한결인쇄", "4,500", ["미추천", "카과"], ["(판)복리후생비", "카과"], ["(판)복리후생비", "카과"], "2/3"],
      ["11-05", "한결인쇄", "4,500", ["미추천", "카과"], ["(판)소모품비", "카과"], ["(판)소모품비", "카과"], "3/3"],
      ["11-08", "네이버파이낸셜", "39,000", ["미추천", "카과"], ["미추천", "카과"], ["(판)소모품비", "카과"]],
      ["11-12", "한국도로공사", "3,300", ["미추천", "일반"], ["(판)여비교통비", "일반"], ["(판)여비교통비", "일반"], "1/2"],
      ["11-12", "한국도로공사", "3,300", ["미추천", "일반"], ["미추천", "일반"], ["(판)여비교통비", "일반"], "2/2"],
      ["11-14", "늘봄식당", "48,000", ["(판)복리후생비", "카과"], ["(판)복리후생비", "일반"], ["(판)복리후생비", "일반"]],
      ["11-15", "합성편의점", "2,000", ["(판)복리후생비", "카과"], ["(판)복리후생비", "카과"], ["(판)복리후생비", "카과"], "1/3"],
      ["11-15", "합성편의점", "2,000", ["(판)복리후생비", "카과"], ["(판)복리후생비", "카과"], ["(판)복리후생비", "카과"], "2/3"],
      ["11-15", "합성편의점", "2,000", ["미추천", "카과"], ["미추천", "카과"], null, "3/3", "위하고 중복전표 · kafa 에 없음"],
      ["11-20", "금융결제원", "32,100", ["(판)세금과공과", "일반"], ["(판)지급수수료", "일반"], ["(판)지급수수료", "일반"]],
      ["11-29", "합성문구", "9,900", ["미추천", "카과"], ["미추천", "카과"], null, null, "처리 뒤 들어온 줄 · kafa 에 없음"],
    ];
    const GREEN = "#e3f3e8", YELLOW = "#fff4cc";
    const th = (t, st) => el("th", { scope: "col", style: st || null }, el("span", { class: "th-sort", style: "cursor:default" }, t));
    const grid = (after) => {
      const rows = R.map(([d, v, t, pre, post, kafa, same, why], i) => {
        const cur = after ? post : pre;
        const eq = after && kafa && cur[0] === kafa[0] && cur[1] === kafa[1];
        const fixed = post[0] !== pre[0] || post[1] !== pre[1];
        const tone = !after ? (fixed ? "ai" : "mute") : eq ? "ok" : "warn";
        const bg = !after ? null : eq ? GREEN : YELLOW;
        const tdS = bg ? `background:${bg};` : "";
        const cellStyle = (j) => tdS + (after && kafa && cur[j] !== kafa[j] ? "color:#8a4b06;font-weight:700;" : "")
          + (after && cur[j] !== pre[j] ? "text-decoration:underline;text-decoration-color:#7fbf98;text-underline-offset:3px;" : "");
        return el("tr", { class: i === 5 ? "sel" : "" },
          el("td", { class: "pickc lane-" + tone, style: tdS, title: !after ? (fixed ? "kafa 가 고친 줄" : "") : eq ? "kafa 와 같음" : "kafa 와 다름" },
            !after ? (fixed ? el("span", { style: "font-size:11px;font-weight:700;color:var(--ai)", text: "고침" }) : "")
              : el("span", { style: `font-size:11px;font-weight:700;color:${eq ? "var(--ok)" : "#8a4b06"}`, text: eq ? "같음" : "다름" })),
          el("td", { style: tdS, text: d }), el("td", { class: "vend", style: "text-align:left;" + tdS, text: v }),
          el("td", { class: "r", style: tdS, text: t }),
          el("td", { style: cellStyle(0), text: cur[0] }), el("td", { style: cellStyle(1), text: cur[1] }),
          after ? el("td", { class: "note", style: "text-align:left;font-size:11px;max-width:150px;overflow:hidden;text-overflow:ellipsis;" + tdS,
            title: [same ? `같은 건 ${same}` : "", why || "", kafa && !eq ? `kafa: ${kafa.join(" · ")}` : ""].filter(Boolean).join(" · "),
            text: kafa && !eq ? `kafa: ${kafa[0] !== cur[0] ? kafa[0] : kafa[1]}` : why ? why.split(" · ")[0] : same ? `같은 건 ${same}` : "" }) : null);
      });
      const n = R.length, ok = R.filter(([, , , , post, kafa]) => kafa && post[0] === kafa[0] && post[1] === kafa[1]).length;
      return el("section", { class: "grid card", style: after ? "flex:1.15 1 0" : "flex:1 1 0" },
        el("div", { class: "grid-h" },
          el("div", { style: "display:flex;align-items:center;gap:10px;flex-wrap:wrap" },
            el("strong", { text: after ? "위하고 — 고친 뒤" : "위하고 — 고치기 전" }),
            el("span", { class: "badge b-mute", title: after ? "고친 뒤 위하고 신용카드 화면을 다시 읽은 때" : "위하고 자동 받기로 전표를 수집한 때 — kafa 가 기억해 둔다",
              text: after ? "12-17 14:32 다시 읽음" : "수집 11-30(월) 09:12 · 위하고 자동 받기" })),
          after ? el("div", { style: "display:flex;gap:6px" },
            el("span", { class: "badge", style: `background:${GREEN};border-color:#9fcdb0;color:var(--ok)`, text: `kafa 와 같음 ${ok}` }),
            el("span", { class: "badge", style: `background:${YELLOW};border-color:#e6bf80;color:#8a4b06`, text: `다름 ${n - ok}` }))
            : el("span", { class: "note", text: `${n}줄` })),
        el("div", { class: "scroll" }, el("table", { class: "wgrid" },
          el("thead", {}, el("tr", {}, el("th", { scope: "col", class: "pickc", style: "width:46px" }, after ? "비교" : ""),
            th("날짜"), th("거래처"), th("합계", "text-align:right"), th("확정 계정", "min-width:120px"), th("확정 유형"), after ? th("메모") : null)),
          el("tbody", {}, rows))));
    };
    const strip = el("div", { class: "strip" },
      el("div", { class: "note", style: "flex-basis:100%;margin:-4px 0 -6px;display:flex;gap:14px;flex-wrap:wrap" },
        el("span", { text: "전표 수집 2026-11-30(월) 09:12 · 위하고 자동 받기 · 14줄" }),
        el("span", { text: "반영 2026-12-17 14:28 · 9줄 고침" }),
        el("span", { text: "다시 읽음 2026-12-17 14:32 · 14줄" })),
      el("div", { class: "prog" },
        el("div", {}, el("strong", { class: "num", text: "9 / 14줄 kafa 와 같음" }), el("span", { class: "left", text: "5줄 다름" })),
        el("div", { class: "track" }, el("div", { class: "fill", style: "width:64%" }))),
      el("div", { class: "chips", role: "group" },
        [["전체", 14, true, "all"], ["다름(노란색)", 5, false, "warn"], ["같음(녹색)", 9, false, "ok"], ["고친 줄", 7, false, "ai"], ["같은 건 여럿", "3묶음", false, "mute"]]
          .map(([t, n, on, tone]) => el("button", { class: "chip", type: "button", "data-tone": tone, "aria-pressed": String(on) },
            tone !== "all" ? el("span", { class: "dot" }) : null, t, el("span", { class: "num", text: String(n) })))));
    $("view").replaceChildren(strip, el("div", { class: "main" }, grid(false), grid(true)));
  }
  return { queue, before, running, after, work, stopped, confirmSend, areaLoading, compare, compareSplit, beforeAfter };
})();
