// 업무 비서 '파일 넣기' 시안 — 실제 kafa 홈의 업무 비서 칸(aside.asst) 안에 그린다(가짜 자료)
window.MOCK = (() => {
  const b = (cls, text) => el("span", { class: "badge " + cls, text });
  const btn = (text, cls) => el("button", { class: "btn " + (cls || "btn-sec") + " btn-sm", type: "button", text });
  const me = (...kids) => el("div", { class: "me" }, ...kids);
  const ai = (...kids) => el("div", { class: "ai" }, ...kids);
  const prop = (...kids) => el("div", { class: "prop" }, ...kids);
  const row = (...kids) => el("div", { style: "display:flex;gap:6px;flex-wrap:wrap;align-items:center" }, ...kids);
  const note = (text) => el("div", { class: "note", style: "font-size:.82em", text });
  const fileChip = (name, kind) => el("div", { style: "display:flex;gap:6px;align-items:center" },
    el("span", { style: "font-size:1.1em", text: "📄" }), el("b", { text: name }), kind ? el("span", { class: "note", text: kind }) : null);
  const local = () => el("div", { class: "note", style: "font-size:.78em;color:var(--ok)", text: "✓ 이 PC 에서만 알아봤습니다 — AI 에게 보내지 않았습니다" });
  const mini = (heads, rows) => el("table", { class: "wgrid", style: "width:100%;font-size:.82em" },
    heads.some(Boolean) ? el("thead", {}, el("tr", {}, heads.map((h) => el("th", { text: h })))) : null,
    el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c) => el("td", { text: c }))))));
  function panel(...turns) {
    const asst = document.querySelector("aside.asst");
    const log = asst.querySelector(".asst-log");
    log.replaceChildren(...turns);
    const f = asst.querySelector(".asst-f form");
    const old = [...f.querySelectorAll("button")].find((x) => x.textContent === "사진");
    if (old) { old.textContent = "파일"; old.title = "엑셀 · CSV · PDF · 사진 — 이 PC 에서 먼저 알아봅니다"; }
    asst.style.width = "430px";
  }

  // ── 1. 알아본 파일 → 넣을 곳 제안 ──
  function recognized() {
    panel(
      me(fileChip("2026_신용카드_가나.xlsx")),
      ai(el("div", { text: "위하고 '신용카드' 다운로드본입니다." }),
        mini(["", ""], [["건수", "312건 (카드 2장)"], ["달", "2026년 1월 ~ 11월"], ["수임처", "가나상사 (파일 이름 · 사업자번호로 찾음)"]]),
        prop(el("b", { text: "자료 넣기 › 달별로 나눠 넣기" }),
          row(el("span", { class: "note", text: "수임처" }), el("select", {}, el("option", { text: "가나상사" }), el("option", { text: "다른 수임처…" }))),
          note("여러 달이 들어 있어 넣을 때 달을 고릅니다(기본: 처리할 달 11월). 1~9월은 신고 기간이 지나 넣지 않습니다."),
          row(btn("넣기", "btn-pri"), btn("다른 곳에 넣기"), btn("안 함"))),
        local()));
  }

  // ── 2. 넣은 뒤 다음 할 일 ──
  function nextStep() {
    panel(
      me(fileChip("자료요청서_다온인쇄_답.xlsx")),
      ai(el("div", { text: "다온인쇄에 보낸 자료요청서의 답입니다 — 7건 중 5건을 채워 보냈습니다." }),
        prop(el("b", { text: "대행사 조회 › 수임처 답 넣기" }), row(btn("답 넣기", "btn-pri"), btn("안 함"))), local()),
      ai(el("div", { style: "color:var(--ok);font-weight:600", text: "✓ 답 5건을 전표 검토의 같은 건에 붙였습니다." }),
        el("div", { text: "다음에 할 일 (다온인쇄 · 11월):" }),
        el("ol", { style: "margin:0;padding-left:18px" },
          el("li", { text: "전표 검토 — 답을 붙인 5건 확정 (계정 추천 있음)" }),
          el("li", { text: "아직 답이 없는 2건 — 다시 묻기 또는 업로드 제외" }),
          el("li", { text: "업로드본 만들기" })),
        row(btn("전표 검토 열기", "btn-pri"), btn("남은 2건 다시 묻기"))),
      me(el("span", { text: "남은 2건은 어떻게 하는 게 좋아?" })),
      ai(el("div", { text: "두 건 다 네이버페이 결제라 카드번호로는 조회되지 않습니다. 금액이 작으면(3만 원 미만) 품명 없이 소모품비로 두는 사무실이 많지만, 사무실 기준은 담당자께서 정하실 일입니다. 수임처에 한 번 더 물으려면 '다시 묻기'로 문자 글을 만들어 드립니다." }),
        note("AI 에게 보낸 것: 질문 · '결제수단 네이버페이 2건 · 금액대' (수임처 → 수임처1, 금액은 범위로)")));
  }

  // ── 3. 모르는 파일 → 보낼 것 먼저 보이기 ──
  function unknown() {
    panel(
      me(fileChip("거래내역_정리본.xlsx")),
      ai(el("div", { text: "알아보지 못한 엑셀입니다 — 시트 1개 · 칸 8개 · 48줄." }),
        prop(el("b", { text: "AI 에게 무엇인지 물어볼까요?" }),
          note("아래 내용만 보냅니다. 파일은 보내지 않습니다 — 보내기 전에 보고 지울 수 있습니다."),
          el("div", { style: "border:1px solid var(--line2);border-radius:6px;padding:6px 8px;background:var(--white);font-size:.8em;display:flex;flex-direction:column;gap:4px" },
            el("div", {}, el("b", { text: "칸 이름: " }), "이용일 · 이용시간 · 이용하신곳 · 이용금액 · 할부 · 승인번호 · 구분 · 비고"),
            el("div", {}, el("b", { text: "칸 모양: " }), "날짜 · 시각 · 글(평균 8자) · 금액(정수, 음수 2줄) · 글 · 번호 · 글(값 2가지: 승인 · 취소) · 빈칸 많음"),
            el("div", {}, el("b", { text: "가린 표본 3줄: " }),
              mini(["이용일", "이용하신곳", "이용금액", "구분"], [["2026-11-03", "(상호)", "#", "승인"], ["2026-11-03", "(상호)", "-#", "취소"], ["2026-11-05", "(상호)", "#", "승인"]]))),
          row(btn("보내고 묻기", "btn-pri"), btn("표본 빼고 보내기"), btn("안 함"))),
        local()),
      ai(el("div", { text: "카드사 이용내역으로 보입니다(승인 · 취소 구분, 할부 칸). 위하고 다운로드본 모양으로 바꾸면 '개인카드 넣기'로 넣을 수 있습니다." }),
        row(btn("양식 바꾸기", "btn-pri"), btn("그냥 두기")),
        note("AI 에게 보낸 것: 위 칸 이름 · 칸 모양 · 가린 표본 3줄")));
  }

  // ── 4. 양식 바꾸기 — 칸 대응표 확인 → 이 PC 에서 바꿈 ──
  function convert() {
    unknown();
    const sel = (opts, i) => el("select", {}, opts.map((o, j) => el("option", { text: o, selected: j === (i || 0) })));
    const src = ["이용일", "이용시간", "이용하신곳", "이용금액", "할부", "승인번호", "구분", "비고", "(비움)"];
    veil(el("h2", { text: "양식 바꾸기 — 거래내역_정리본.xlsx" }),
      el("p", { text: "AI 가 칸 대응을 정했습니다. 맞는지 보고 고친 뒤 '바꾸기'를 누르세요 — 바꾸는 일은 이 PC 에서 합니다(파일 내용은 보내지 않았습니다)." }),
      row(el("b", { text: "바꿀 양식" }), el("select", {}, el("option", { text: "위하고 신용카드 다운로드본 모양(개인카드 넣기)" }), el("option", { text: "카드사 이용내역 표준" }), el("option", { text: "칸만 골라 새 엑셀" }))),
      el("div", { class: "scroll", style: "max-height:40vh;overflow:auto;border:1px solid var(--line2);border-radius:8px;margin-top:8px" },
        el("table", { class: "wgrid", style: "width:100%" },
          el("thead", {}, el("tr", {}, ["위하고 칸", "← 원본 칸", "바꾸는 법", "AI 확신"].map((h) => el("th", { text: h })))),
          el("tbody", {}, [
            ["연도 · 일자", sel(src, 0), "YYYY-MM-DD → 연도 / MM-DD", b("b-ok", "높음")],
            ["거래처", sel(src, 2), "그대로", b("b-ok", "높음")],
            ["합계", sel(src, 3), "원 단위 정수", b("b-ok", "높음")],
            ["공급가액 · 세액", el("span", { class: "note", text: "(합계에서 계산)" }), "10/110 — 개인카드 넣기와 같게", b("b-hist", "규칙")],
            ["취소", sel(src, 6), "'취소' 이면 금액을 음수로", b("b-warn", "보통")],
            ["품명", sel(src, 8), "비움", b("b-mute", "—")],
          ].map((r) => el("tr", {}, r.map((c) => el("td", { style: "text-align:left" }, c))))))),
      el("div", { class: "card", style: "padding:10px 14px;margin-top:10px;display:flex;gap:18px;flex-wrap:wrap" },
        el("div", {}, el("div", { class: "note", text: "바꾼 결과(이 PC)" }), el("b", { text: "48건 · 합계 1,284,300원" })),
        el("div", {}, el("div", { class: "note", text: "취소" }), el("b", { text: "2건(음수)" })),
        el("div", {}, el("div", { class: "note", text: "달" }), el("b", { text: "2026년 11월" })),
        el("div", {}, el("div", { class: "note", text: "못 바꾼 줄" }), el("b", { style: "color:var(--bad)", text: "1줄 — 날짜 없음" }))),
      el("p", { class: "note", text: "같은 칸 모양의 파일은 이 대응표를 기억해 다음부터 AI 에게 묻지 않습니다(관리 › 설정에서 지울 수 있음)." }),
      el("div", { class: "row" }, el("button", { class: "btn btn-sec", type: "button", text: "취소" }),
        el("button", { class: "btn btn-sec", type: "button", text: "바꾼 파일 내려받기" }),
        el("button", { class: "btn btn-pri", type: "button", text: "개인카드로 넣기 — 가나상사" })));
  }
  return { recognized, nextStep, unknown, convert };
})();
