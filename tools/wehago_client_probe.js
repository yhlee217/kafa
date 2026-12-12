// 위하고 '수임처정보 : 수임처관리' 화면의 **구조만** 보는 조사용 조각(값은 가린다).
//
// 쓰는 법: 위하고에서 수임처관리 화면을 열고, 왼쪽 목록에서 수임처 하나를 눌러 가운데에 상세가 보이게 한 뒤
//   F12 → Console(콘솔) → 이 파일 내용을 붙여넣고 Enter. 결과가 클립보드에 복사된다(화면에도 나온다).
//   붙여넣기 전에 한 번 훑어보고, 실제 이름 · 번호 · 주소가 보이면 보내지 말 것.
//
// 보안(CLAUDE.md 보안 제0원칙): 수임처 이름 · 사업자번호 · 주민번호 · 주소는 Claude 로 보내지 않는다.
//   - 글자는 모두 가린다(한글 → 가, 영문 → a, 숫자 → 9). 미리 정한 칸 이름(아래 LABELS)과 **똑같은** 글자만 그대로 둔다.
//   - 값은 길이와 칸 종류(input · select …)만 적는다.
// 이 구조를 보고 kafa 가 이 PC 안에서 139곳을 차례로 눌러 읽어 ~/.kafa/client_info.yaml 에 담는 코드를 만든다.
(() => {
  const LABELS = new Set(("사업자등록번호 사업자번호 종사업장번호 법인등록번호 주민등록번호 주민번호 생년월일 업종코드 업태 종목 업종 " +
    "개업일 개업일자 개업연월일 폐업일 폐업일자 폐업연월일 대표자 대표자명 대표자성명 성명 대표자주소 주소 사업장주소 본점주소 소재지 " +
    "사업장소재지 우편번호 전화번호 전화 휴대전화 휴대폰 휴대폰번호 휴대전화번호 팩스 팩스번호 이메일 법정동 행정동 세무서 관할세무서 " +
    "담당세무서 세무서담당자 담당자 담당자명 담당자연락처 수임여부 수임일 수임일자 수임구분 해지일 해지일자 해지 수임기업명 수임처명 " +
    "회사명 상호 상호명 기업명 회사코드 코드 구분 사업자구분 회사구분 법인구분 과세유형 과세구분 결산월 회계기수 기수 기장여부 " +
    "비고 메모 기본정보 사업자정보 대표자정보 연락처 연락처정보 세무서정보 수임정보 추가정보 담당자정보 상세정보 조회 검색 저장 수정 삭제 " +
    "신규 등록 닫기 확인 취소 전체 법인 개인 일반 간이 면세 수임 사용 미사용").split(/\s+/));
  const clean = (t) => String(t || "").replace(/[\s*:：·]+/g, "");
  const mask = (t) => String(t || "").replace(/[가-힣]/g, "가").replace(/[A-Za-z]/g, "a").replace(/\d/g, "9").replace(/\s+/g, " ").trim();
  const show = (t) => { const c = clean(t); return c && LABELS.has(c) ? c : (c ? `[${mask(t).slice(0, 30)}]` : ""); };
  const cls = (e) => (typeof e.className === "string" ? e.className : (e.className && e.className.baseVal) || "").trim().split(/\s+/).filter(Boolean).slice(0, 4).join(".");
  const tag = (e) => e.tagName.toLowerCase() + (e.id && !/\d{3,}/.test(e.id) ? "#" + e.id : "") + (cls(e) ? "." + cls(e) : "");
  const path = (e) => { const p = []; for (let x = e; x && x.nodeType === 1 && p.length < 7; x = x.parentElement) p.unshift(tag(x)); return p.join(" > "); };
  const own = (e) => [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ").trim();
  const docs = [{ where: "page", doc: document }];
  document.querySelectorAll("iframe").forEach((f, i) => { try { if (f.contentDocument) docs.push({ where: "iframe" + i + (f.id ? "#" + f.id : ""), doc: f.contentDocument }); } catch (e) { docs.push({ where: "iframe" + i + " (막힘)", doc: null }); } });
  const out = { url: location.origin + location.pathname, hash: location.hash.replace(/\d+/g, "9").slice(0, 60), frames: docs.map((d) => d.where), list: [], labels: [], inputs: [] };
  for (const { where, doc } of docs) {
    if (!doc) continue;
    // 1) 왼쪽 목록 — '…건의 수임기업이 조회' 글과, 같은 모양으로 20개 이상 되풀이되는 줄
    for (const e of doc.querySelectorAll("body *")) {
      const t = own(e);
      if (/건.*조회/.test(t)) out.list.push({ where, kind: "count", path: path(e), text: mask(t) });
    }
    const seen = new Set();
    for (const e of doc.querySelectorAll("body *")) {
      const kids = [...e.children];
      if (kids.length < 20) continue;
      const sig = kids[0].tagName + "." + cls(kids[0]);
      const same = kids.filter((k) => k.tagName + "." + cls(k) === sig).length;
      if (same < 20 || seen.has(path(e))) continue;
      seen.add(path(e));
      const first = kids[0];
      out.list.push({ where, kind: "rows", container: path(e), item: tag(first), count: same, clickable: !!(first.onclick || first.querySelector("a,button") || getComputedStyle(first).cursor === "pointer"),
        inside: [...first.querySelectorAll("*")].slice(0, 12).map((x) => tag(x) + (own(x) ? " " + show(own(x)) : "")) });
    }
    // 2) 가운데 상세 — 칸 이름처럼 보이는 글(정한 이름과 같으면 그대로, 아니면 가림)과 그 옆 값 칸의 모양
    for (const e of doc.querySelectorAll("th, label, dt, span, div, td, p, strong, em, li")) {
      const t = own(e);
      const c = clean(t);
      if (!c || c.length > 16) continue;
      if (!LABELS.has(c)) {                 // 모르는 칸 이름 — th · label · dt 만, 가려서(무엇인지는 사람이 알려 준다)
        if (e.matches("th, label, dt") && !/\d/.test(t)) out.labels.push({ where, label: show(t), unknown: true, at: tag(e) });
        continue;
      }
      const row = e.closest("tr, li, dl, .row, [class*=row], [class*=item], [class*=field]") || e.parentElement;
      const val = row && [...row.querySelectorAll("input, select, textarea, td, dd, span, div")].find((x) => x !== e && !x.contains(e) && !e.contains(x) && (x.matches("input,select,textarea") || (own(x) && !LABELS.has(clean(own(x))))));
      out.labels.push({ where, label: c, at: tag(e), row: row ? tag(row) : "", value: val ? { at: tag(val), type: val.type || "", readonly: !!val.readOnly, length: String(val.value !== undefined && val.matches("input,select,textarea") ? val.value : own(val)).length } : null });
    }
    for (const x of doc.querySelectorAll("input:not([type=hidden]), select, textarea")) {
      const near = x.getAttribute("aria-label") || x.getAttribute("title") || x.getAttribute("placeholder") || x.name || "";
      out.inputs.push({ where, at: path(x).split(" > ").slice(-3).join(" > "), type: x.type || x.tagName.toLowerCase(), name: show(near), length: String(x.value || "").length, readonly: !!x.readOnly, disabled: !!x.disabled });
    }
  }
  out.labels = out.labels.slice(0, 120); out.inputs = out.inputs.slice(0, 150);
  const text = JSON.stringify(out, null, 1);
  try { copy(text); console.log("클립보드에 복사했습니다 — 훑어보고 실제 이름 · 번호가 없으면 Claude 에게 붙여넣으세요."); } catch (e) { console.log("복사 못 함 — 아래 글을 직접 복사하세요."); }
  console.log(text);
})();
