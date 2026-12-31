# CLAUDE.md — kafa 프로젝트 가이드

위하고 T 신용카드 **매입** 전표 분류·생성 도구. 엑셀 라운드트립.
입력 = 위하고 '신용카드' 다운로드본(.xlsx, 위하고 1차 분류 결과),
출력 = '신용카드 매입 엑셀 업로드' 양식(.xls).

## 핵심 가치
1. **미추천 해소** — `전표상태=미추천`(차변계정 미정) 행에 계정 추천.
2. **일괄 코드 변환** — 계정명(한글)→코드, 유형 라벨→코드.
위하고가 이미 채운 행은 **매핑만** 한다.

## 보안 제0원칙 (절대 위반 금지)
원천 세무데이터(사업자번호·카드번호·거래처 실명 = PII)는 **어떤 LLM/서브에이전트
컨텍스트에도 올리지 않는다.** 로컬에 머무는 건 파이썬 코드 실행뿐.
- raw 엑셀은 코드가 로컬 처리. 에이전트로는 컬럼명·dtype·통계·**마스킹 샘플**만.
- 노출 시 `kafa/security.py`의 `mask_name`/`mask_bizno`/`hash_id` 사용.

## 아키텍처
```
kafa/
  service.py          서비스 파사드: run_batch / analyze(미추천 비-PII 특징) / convert(picks 적용) / preview
  mcp_server.py       MCP 서버(Claude Desktop/Code) — preview/analyze/convert, 마스킹·비-PII만
  cli.py              입력폴더→출력폴더 파이프라인(service.run_batch 위의 출력기)
  config_loader.py    YAML 로더(규칙/계정코드 외부화) + 전표상태 설정(status_settings · desk_marks · as_shown_statuses — rules 가 store 를 부르지 않게)
  security.py         PII 마스킹/해시 + 보내기 전 가림(mask_numbers 번호 덩어리 · mask_names 알려진 상호)
  validate.py         사업자번호 체크섬 / 부가율 이상 (순수 검증, Phase 4용)
  eval.py             정확도 검증 하니스(수작업 정답 대조, 자동처리율·불일치 사유별)
  dup_guard.py        1.8 중복 2차 안전장치(해시 키 로컬 보존, 파일 안 순번 포함 — 수임처 dup.json 이라 다른 파일의 같은 거래도 뺀다).
                      저장은 대사 · 리포트(파이프라인은 보관함 이동)까지 끝난 뒤에만
  integrity.py        행 수·금액 대사(하단 총계·분류·업로드 재확인·DB 적재) — 안 맞으면 실패·업로드본 보류.
                      업로드본 필수값(거래일자·합계)이 비면 쓰지 않는다(writer strict), 쓴 뒤 리포트가 실패해도 보류
  rules/              Phase 1 결정론적 룰 엔진(순수 함수 + 단위테스트)
    models.py         InputRow / ClassifiedRow / Verdict / Deduct
    vat_type.py       1.1 유형 라벨↔코드, 도출
    deductibility.py  1.3 불공제 — 계정(접대비→불공제) > 담당자가 정한 유형(카과/일반) > 국세청 / 자동 / 검토
                      세액 없는 카과 행 → 불공제·일반(간이과세자 등, DED-008 apply_no_vat_rule — 처리 마지막에)
                      직원 없는 곳의 복리후생비(위하고가 채운 것도) → 확인 · 불공제(DED-009), 음식점 과세·면세 섞임 표시(VAT-MIX) ·
                      카면 의제는 수임처 속성으로(apply_restaurant_checks) — 2026-12-20 담당자
    type_policy.py    유형 기준표(계정 × 수임처 속성 × 세액) — 담당자 확인 전이라 config 에서 꺼 둠
    accounts.py       1.7 계정명→코드 ((제)/(판) 접두 정규화)
    counterparty.py   1.2 대변(법인 미지급비용 262 / 개인 인출금 338 — 2026-11 확정)
    deemed_credit.py  1.6 의제 플래그만(율/한도 계산 안 함)
    negative.py       1.9 환불/취소 방향 반전
    vendor_match.py   거래처 정확→후보→미매칭
    engine.py         오케스트레이션 classify_row
  io_wehago/          엑셀 입출력(원천 데이터 로컬 전용)
    reader.py         .xlsx 읽기(pandas), 요약행 제외
    writer.py         .xls 쓰기(xlwt, CP949, 2MB 분할·필수값 검증)
    account_sheet.py  '계정과목(참고용)' 시트 파서 — 구조(헤더) 기반 자동 매핑
    schema.py         입출력 컬럼 상수
  recommend/          Phase 2 미추천 해소 (핵심: AI 대차변 추정 + 근거 생성)
    features.py       비-PII 특징(업태/종목/품명/유형) 추출 + 서명(PII 차단)
    llm.py            Claude API 차변계정 추정(구조화 출력·계정명 enum·결정 캐시)
    recommender.py    Recommender(LLM 우선/시드 폴백), build_recommender, 자가 시딩
    type_seed.py      처리 전 전표의 유형(카과/일반) 추천 — 같은 수임처·같은 가맹점 처리 이력만
    host_picks.py     운영용 Claude 추천 — 특징 서명 단위 질문지↔답지(_ai/), 이력 다음 순위, 시험·채점
                      수임처 지시(clients.yaml prompt)가 있으면 그 수임처 몫으로 따로 묻고(id@범위, note=가린 지시) 그 수임처에만 적용
    claude_auto.py    프로그램 처리하기의 클로드 자동 묻기(API) — 질문지의 정한 칸만(outgoing, 번호 다시 가림) 보내 구조화 출력으로 답,
                      같은 검증(merge_answers). AI 답 기준(gate_ai — 대행사 제외 · 확신 0.5 · 상한 0.7)은 MCP picks · llm 에도 같다.
                      키는 ~/.kafa/claude_api_key(이 PC 에만), 설정 rules.yaml recommend.auto
    office_prior.py   사무실 전체 이력(다른 수임처가 같은 업종을 처리한 계정) — 기본 off, kafa-ask prior 로 측정 후 켬
    explain.py        규칙ID+맥락 → 한국어 근거 문장
  report/             Phase 4 검토 리포트(담당자 전용) + 세무대리인 서비스 확장
    review.py         요약·부가율 이상·미등록 의심·추천내역 + 중간산출물 CSV(근거 포함)
    vat_summary.py    부가세 신고 보조 집계(과세공제/불공제/면세/의제/검토 합산)
  agent/              세무대리인 보조(신고전점검·사업자번호검증·원천징수·자료수취·대사)
  fetch/              감독형 수집(RPA) — 사람이 로그인한 창을 이어받아 클릭만. kafa-fetch CLI 는 운영에서 뺌(2026-11-26 이메일 인증).
                      자동화 창은 쓰지 않음(개발용 KAFA_AUTOMATION 만 — browser_mode.py, 화면에 켜는 칸 · 안내 없음 2026-12-19). 자동화 표시는 숨기지 않는다(2026-12-18)
                      2026-12-14 부터 프로그램 화면의 '위하고 자동 받기'(collect.py)가 이 부품(수임처 열기 · 화면 확인)과 flow.py(기록 · 다시 하기)를 쓴다
  clients.py          수임처 속성 조사표(엑셀 .xlsx/.xls) ↔ ~/.kafa/clients.yaml(레포 밖, 실명) + CLI(kafa-clients)
  client_accounts.py  수임처별 계정과목 — ~/.kafa/accounts/<수임처>.yaml(SmartA 추출본 · 업로드 양식 가져오기 · 직접 추가).
                      config_loader.using_client(수임처) 안에서 load_account_codes · load_credit_side_codes 가 기본표에 겹친다
                      (표 안 같은 이름 여러 코드는 코드마다 — '(제)외주가공비(534)', split_same_names)
  client_basics.py    위하고 기초정보 가져오기 — 회계 › 기초정보 엑셀(거래처등록 일반 · 금융 · 카드, 회사등록, 계정과목)을 수임처마다 한꺼번에.
                      시트마다 알아봄(칸 이름 config/fetch/wehago_basics.yaml + 카드번호 · 사업자번호 값 모양). ~/.kafa/wehago_basics.json(0600 · 파일이 그대로면 다시 읽지 않음 — 옛 yaml 은 옮기고 .bak).
                      수임처 계정표가 바뀌면 그 수임처 전표 검토를 다시 맞춘다(actions.rematch_after_chart — 고친 칸은 그대로, 새 자료가 있으면 알리기만)
                      카드 → cards.yaml(신용 · 체크 — 대행사 조회가 결제 쪽에 맞는 카드부터), 일반 → 이름 없는 건의 이름, 회사등록 → 기본 정보 빈 칸
  collect.py          위하고 자동 받기(자료 넣기 화면 버튼, 자동화 창 기본 끔 — 끄면 엑셀 직접 넣기) — 위하고 창은 WehagoWindow 하나(왼쪽 막대 '위하고' · 자동 받기 · 기록이 함께, 떠 있으면 이어서) — 사람이 로그인(이메일 인증까지), 프로그램은 수임처마다 '회계'를 열고(cno) 화면 확인 뒤
                      fetch/basics_script.py 순서(기초정보관리 › 거래처등록 일반 · 금융 · 카드 우클릭 '엑셀변환' · 계정과목및적요등록 표 읽기,
                      글자는 config/fetch/wehago_basics_flow.yaml)로 받아 6_기초정보/<수임처>/ 에 남기고 등록. 실패하면 가린 화면 구조를
                      _내부/collect_debug 에. 2026-12-14 사용자 결정으로 11-26 의 '자동 수집 안 함'을 바꿈. 다듬기: docs/cowork_collect_tune.md
                      fetch/console.py: 콘솔 통로 — Claude 가 로그인된 창에 스크립트를 보내고 **가린 결과**만 받는다(save 는 값을 로컬 엑셀에만).
                      입력도(click · keys · --data 로 값은 이 PC 파일에서) — **저장 · 전송은 사람만**(human_only_buttons 를 스크립트 클릭이 못 누르게 막음)
                      신용카드 매입도(fetch/card_script.py — 예전 수집기로 한 해 치 → io_wehago/month_split.py 로 고른 달의 새 건만 1_받은자료/<수임처>/)
                      위하고 반영 S1(읽기만): fetch/wehago_read.js — 신용카드 목록 표를 읽어 이 PC 에 json(칸 이름은 wehago_fix.yaml grid.list) → 대조표 고친 뒤
                      kafa 가 켜져 있으면 내려받기 폴더의 그 json 을 저절로 가져감(screen/grid_inbox.py — 사업자번호로 수임처, 복사한 곳에 따라 대조표 · 결제 카드)
                      읽는 길 셋(엔진 하나): 콘솔 · 즐겨찾기 단추 'kafa 표 읽기'(설정에서 만듦, 어디에 넣을지는 kafa 에서 누른 '위하고 표 읽기' 요청) ·
                      kafa 도우미(Edge 확장 kafa/extension — storage 권한만, 네트워크 없음, kafa 창을 거쳐 /api/grid-push, 엔진 파일은 fetch 와 같게)
                      도우미 0.2.0 '위하고에서 열기'(wehago_nav.js): 평소 Edge 위하고 탭 안에서 목록 › 그 수임처 '회계' › 신용카드 화면까지(설정 wehago.yaml helper_open)
                      도우미 0.3.0: 수임처관리 목록 읽기(엔진 screen/wehago_export.js = extension/wehago_clients_read.js) · 기초정보 읽기(goal basics —
                      거래처등록 일반 · 금융 · 카드 · 계정과목 표, extension/wehago_basics_read.js, 설정 wehago_basics_flow.yaml helper) → /api/basics-push(화면 회사 확인 뒤 등록)
                      화면: '기초정보 수집' 창(고른 곳 · 고른 것) → 진행 창(단계 · 표 누르기 안내 · 곳마다 건수) → 보는 화면 바로 새로 그림. 계정과목은 탭 주소 화면번호 SABC0108 로
                      도우미 0.3.3: 표 하나 읽을 때마다 넘기고 ✓, 칸 색(새 파랑 · 그대로 검정 · 줄면 빨강), 계정 목록 표는 머리글로 찾고 트리는 자손까지.
                      도우미 0.3.4: 표 줄 수가 멈출 때까지 기다렸다 읽고 못 읽으면 다시(설정 helper.settle_ms · read_retries), 위하고 목록 이름 앞 번호를 떼고 맞추고
                      수임처관리 가져오기 때 남긴 위하고 이름(wehago_links.yaml name)으로 찾음(합친 수임처)
                      도우미 0.4.0: 위하고 화면 안내 · 손 편집 기록(extension/wehago_guide.js — 위하고 자료를 바꾸지 않음, 고치는 것은 사람). 대조표 [위하고에서 안내] →
                      방금 읽은 표에서 고칠 줄만 골라(actions.wehago_guide — 업로드본을 만든 달만, 위하고 번호 · 코드만 넘김) 화면에 하나씩, F5 뒤 다시 읽어 '확인됨'.
                      기록은 누른 칸 · 위하고 처리 이름 · 요청 경로 순서만(거래처 · 금액 없음), 사람이 [기록 복사]. 쓰는 법 docs/위하고_안내와_손편집기록.md
                      진단 콘솔 스크립트 fetch/wehago_grid_probe.js(값 없이 칸 이름 · 줄 수 — 수임처 상세 › 계정과목 '표 점검 글 복사')
                      위하고 반영 0단계 시험: fetch/grid_try.py — `collect try-type` 신용카드 화면 첫째 줄 유형을 읽고 바꿔 보고 되돌림
                      (사람처럼 번호+Tab / 표 기능, 다른 칸은 지문으로만 비교, 설정 config/fetch/wehago_fix.yaml, 안내 docs/위하고_반영_0단계_시험.md)
  client_info.py      수임처 기본 정보(사업자번호 · 대표자 · 주민번호 · 주소 · 연락처 · 세무서 · 수임 여부) — ~/.kafa/client_info.yaml(0600).
                      화면만 읽는다(처리 · 추천 · 클로드는 안 읽음 — 예외: host_picks.person_and_vendor_names 가 보내기 전 가릴 이름으로만). 주민번호는 상세에서 가림
                      위하고 수임처관리에서 한꺼번에: screen/wehago_export.js(위하고 화면 콘솔에서 목록을 눌러 읽고 파일로) →
                      screen/wehago_clients.py(맞춰 보고 채움, 칸 이름 config/fetch/wehago_clients.yaml)
  payroll/            급여(계획 docs/proposals/급여_일반전표_자동화_계획.md) — AI 를 쓰지 않음, 저장은 ~/.kafa/payroll/<수임처>.yaml(0600, 사원 이름).
                      people.py: 사원별 급여 계정표(사원코드 → 그 수임처 계정표에 있는 계정만, 판관/제조/도급) · find_code(이름+구분 완전일치).
                      employer.py: 4대보험 회사분 월말 전표(G5) — 보험마다 전표 하나(대변 미지급금 = 고지액 / 차변 예수금 + 보험료 · 세금과공과,
                      판관 몫은 (판) 계정) → 확인용 엑셀 7_급여전표/<수임처>/(넣는 것은 사람). 급여 맞추기 창에서 여러 달 한꺼번에.
                      reconcile.py: 급여 맞추기 — 그달 합계를 급여자료 · 4대보험 고지 · 원천세 신고 · 통장에서 넣고 맞춰 봄(항목 · 맞출 것은
                      config/payroll.yaml), 반기 납부는 기간 합계. 수임처 상세 › 급여 칸. 이름 바꾸기 · 합치기 · 삭제 · 휴지통을 따라감
  personal_card.py    대표자 개인카드(홈택스에 안 뜸) — 카드사 이용내역(엑셀 · CSV · PDF · 스캔 · 사진)을 위하고 다운로드본 모양으로 바꿔
                      받은자료에(자료 넣기 '개인카드 넣기'). 세액은 합계 10/110 · 유형 카과, 전표 검토에 확인 표시. 법인 대변은 [보류]
  ocr.py              스캔 · 사진의 글자 읽기 — 이 PC 안에서만(Windows 내장 Windows.Media.Ocr 를 PowerShell 로, 개발은 tesseract).
                      단어 상자를 같은 높이끼리 한 줄로 다시 묶고 숫자 오독만 고친다. 읽은 건은 관리 칸 '(글자 읽기)' · 전표 검토에 '원본과 맞춰 보세요'
  office.py           사무실 이름(보내는 사람) — ~/.kafa/office.yaml(레포 밖). 수임처에 보내는 글 · 자료요청서에만 쓴다
  assistant.py        업무 비서(홈 오른쪽 칸) — 이 PC 의 Claude Code CLI(구독, `claude -p`)가 답한다. 도구는 웹 검색 · 웹 읽기
                      (law.go.kr · nts.go.kr 만)과 assistant_mcp.py(일정 · 예약 보기 · 진행 · 처리 건수 · 바꾸는 일은 '제안'만)뿐.
                      보내는 글: 수임처 → 수임처N(되돌림), 거래처 → (상호), 번호 → #(날짜 · 시각은 남김). 제안은 화면 단추로만 적용
                      사진 넣기: 사진 · 스캔은 이 PC 에서 글자 읽기(ocr.py) → 같은 가림 → 화면에 먼저 보이고 보내기를 눌러야 그 글만(사진은 안 보냄)
                      3단계 이름 정확도: 수임처N 은 대화 동안 고정(이름 바꾸기를 따라감 · 옛 이름도 가림), 두 글자 이름은 조사가 붙어도 가림,
                      보내기 전 이름 되묻기 칩(줄임말 · 한 글자 틀림 — 이 PC 에서만), '기억'한 별칭 ~/.kafa/assistant_aliases.yaml, 카드에 실명 · 사업자 끝 4자리(화면만)
  assistant_mcp.py    업무 비서 전용 MCP 서버(stdio, 의존 패키지 없음) — 질문마다 작업 폴더(_내부/업무비서/<질문>/, 끝나면 지움)
  assistant_ops.py    업무 비서가 할 수 있는 일의 등록부 — 바닥 등급(now · open · confirm · danger · human) · 단추 · 실행 자리.
                      config/assistant_actions.yaml 은 끄기 · 올리기만. 읽기 look · 화면 열기 propose_open(화면 허락표 DIRECTIVES). 설계 docs/proposals/업무비서_전체지시_설계.md
  assistant_tasks.py  업무 비서 2단계 — 가벼운 제안(서버 실행): 계정 넣기 · 지우기, 자료요청서, 휴지통 되살리기(휴지N), 4대보험 전표 엑셀, 예약 지금 하기, AI 키 시험.
                      화면 단추와 같은 함수를 부른다. 카드 유효 시간(rules.yaml assistant.proposal_minutes) · 지문(바뀌면 카드를 새로 고쳐 다시 묻기) ·
                      두 번 눌러도 한 번 · 화면이 잠그는 일은 잠금 비차단 · 적용 기록 _내부/업무비서_기록.jsonl
                      4단계 화면 실행 카드(처리하기 · AI 자동 묻기 · 기초정보 수집 창 · 위하고 표 읽기 · 업로드본 확인 창) — 서버는 허락만,
                      화면 허락표(app.html DIRECTIVES)가 기존 단추 기능을 부르고 결과 한 줄을 대화에('화면:' — 다음 질문에서 비서가 안다)
  schedule.py         사무실 일정 · 자동 실행 예약(_내부/schedule.json). screen/scheduler.py 가 켜져 있는 동안 30초마다 실행
                      (처리하기는 사람 없이, 위하고 자동 받기는 창이 열려 있을 때만 — 아니면 홈 '지금 하기'). 7일 안 따라잡기
  winapp.py           Windows — kafa 창(Edge 앱 창)을 작업 표시줄에서 kafa 로 묶기(AppUserModelID · 다시 열기 명령 — 우클릭에 Edge 가 안 보이게)
  winfocus.py         Windows — 연 탐색기 창을 kafa 창 앞으로(Alt 눌렀다 뗀 것으로 치고 SetForegroundWindow) · 일반 브라우저에 켜진 위하고 창 찾기 · 닫기
  progress.py         홈의 수임처 진행표(그 달 단계 · '위하고 올림' 표시 _내부/progress.json, 업로드본마다의 '올렸음'은
                      _내부/<수임처>/_state/upload_marks.json — 새 자료로 달 표시가 풀려도 올린 파일은 그대로) · 다가오는 신고(config/calendar.yaml)
  run_cli.py          kafa-run — 수집→속성→처리를 한 명령으로(설정은 ~/.kafa/run.json)
  desk.py, desk_cli.py  아버님 PC(Windows)용 kafa-desk — 처리하기(엑셀 전표 검토·AI 질문 파일 2_AI/) /
                      업로드본 만들기(전표 검토 → 업로드본, 답은 처리 이력으로 학습). 쓰는 법 docs/desk.md
                      화면이 '확정' 누른 건(reviewed)을 보내면 손대지 않은 추천은 '추천그대로'(이력 '추천'), 비운 칸은 '담당자비움'(재추천 없음)
  update.py           자동 업데이트(CD) — CI 가 테스트 통과 커밋을 stable 로 올리면, 프로그램이 켜질 때 받아 적용(앞으로 감기 ·
                      바뀐 패키지만 설치). 고친 파일 · 개발 브랜치 · 오프라인이면 건드리지 않음. 설정 config/update.yaml
  browser_mode.py     자동화 창(Playwright 로 연 Edge) 쓰지 않음(2026-12-18 · 12-19 사용자 — 모든 작업, 화면에 켜는 칸 · '켤 수 있다' 안내 없음).
                      개발용 KAFA_AUTOMATION=1(또는 예전에 켠 ~/.kafa/browser.yaml — 그때만 설정에 끄는 칸). 문지기 둘: fetch/session.browser_page · lookup/pg_auto.BrowserSession — 꺼져 있으면 AutomationOff
  tray.py             알림 영역 kafa 아이콘(pystray, Windows) — 창을 닫아도 남고 우클릭 열기 · 다시 시작 · 끝내기(아이콘이 없으면 창을 닫으면 꺼짐)
  quiet.py            명령 프로그램(git · pip · powershell)을 창 없이 — Windows 에서 검은 cmd 창이 깜박이지 않게(subprocess 에 **hidden())
  app.py              kafa 프로그램 실행기(kafa-app — Windows 에선 콘솔 없는 kafa-app.exe, 바탕화면 'kafa 세무').
                      Edge 앱 창으로 열고, 이미 떠 있으면 창만 다시, 창을 닫으면 스스로 끔. 배치 파일 없음.
                      바탕화면 아이콘은 kafa-desk setup 이 만든다(아이콘 kafa/screen/kafa.ico ← tools/make_icon.py)
  screen/             프로그램 화면(표준 http.server, 127.0.0.1 전용). 2026-12-16 틀: 왼쪽 막대(K 홈 · W 위하고 · 관리 · 글자 크기 · 업데이트 — 누르면 옆 작은 창) + 위 한 줄(지금 위치 · 제목 · 단추) ·
                      홈(먼저 할 것 · 한꺼번에 할 일 · 수임처 보드 — 카드마다 다음 할 일) · 수임처 작업(그 달 4칸) · 전표 검토(수임처 안에서 한 건씩 /
                      표로 보기, 간편결제 건은 그 자리에서 수임처에 묻기) · 관리 탭(수임처 · 설정 · 휴지통 — 기본 계정과목 · AI 설정은 설정 안, 수임처 계정표는 수임처 상세, 화면에는 '클로드' 대신 'AI', 폴더 2_AI) · 자료 넣기 · 대행사 조회 · 업로드본(actions.py).
                      처리하기 · 업로드본 만들기는 수임처 하나씩도(desk.prepare/finish clients — 다른 수임처 행은 전표 검토에 그대로). 전표 검토 저장소는 그 엑셀(3_전표검토/전표검토.xlsx) 그대로 — 옛 이름 3_답지 는 켜질 때 옮긴다. 글꼴 Pretendard(OFL)는 screen/fonts 에 함께
                      file_kinds.py: 업무 비서 '파일'(1단계) — 넣은 파일이 무엇인지 이 PC 에서 알아봄(AI 없음, 기존 읽기 기능을 엄격한 것부터 —
                      위하고 신용카드 · 자료요청서 답 · 조사표(머리줄) · 카드사 이용내역 · 위하고 기초정보 · 수임처관리 · 업로드본).
                      화면은 넣을 곳 카드(수임처 고르기)를 보이고 누르면 기존 넣기 기능 그대로. 설계 docs/proposals/업무비서_파일넣기_설계.md
                      file_ai.py: 3단계 — 모르는 표의 가린 요약(칸 이름 · 모양 · 가린 표본, 구분 값은 안전한 낱말만) · 양식 바꾸기
                      (칸 대응은 기억 · 별칭 짐작 · AI(JSON 만, 정해진 칸만) — 바꾸기는 이 PC: 카드사 이용내역 표준 / 칸만 골라 새 엑셀)
  lookup/             대행사 건 원본 결제내역 되찾기(의뢰서·이용내역 파싱·로컬 대조·수임처 자료요청서)
                      자동 조회(pg_auto)는 자동화 창 기본 끔 — 끄면 건마다 '조회 화면 열기 ↗'(평소 브라우저)로 사람이
                      + CLI(kafa-lookup) — 프롬프트는 docs/cowork_lookup.md
                      pg_auto.py: 프로그램 '대행사 조회' — 카드번호+날짜+금액으로 PG 소비자 조회 화면(Playwright·Edge).
                      토스·다날 자동, 이니시스·나이스는 사람이 보안문자. 결과는 전표 검토 메모에. cards.py: 카드번호
                      ~/.kafa/cards.yaml(레포 밖, 가려서만 보임). pg_try.py: kafa-lookup try — 한 건 시험(본인 카드),
                      kafa-lookup probe — 조회 화면의 칸 구조만 저장(개발 환경에서 막힌 대행사의 조회기를 만들 때).
                      조회기: 토스 · 다날 · 스마트로 · KOCES(자동), 이니시스 · 나이스 · 페이레터 · 빌게이트(보안문자는 사람이)
                      pg_file.py: 파일로 한꺼번에(위하고 파일 · 카드사 이용내역 → 5_대행사조회/결과 엑셀)
                      approvals.py: 승인번호(KCP · KSNET 조회에 필요 — 위하고 자료엔 없음) _내부/approvals.json, 전표 검토 상세에서 적거나 개인카드 넣기가 남김.
                      상세 대행사 칸: 넣을 값 · 승인번호 · '찾은 가게 적기'(메모 '[직접 찾음 …]' · 계정 추천). 조사 docs/proposals/대행사조회_확장_조사.md
                      ask.py: 카드번호로 조회할 수 없는 간편결제(네이버페이 · 카카오페이 · 쿠팡 …) — 수임처마다 보낼 글 ·
                      자료요청서(대행사 조회 › 수임처에 확인 요청, 5_대행사조회/자료요청). 수임처마다 따로.
                      채워 보낸 요청서는 [채운 요청서 파일 넣기]로 되받아 전표 검토의 같은 건에(_내부/client_answers.json)
                      orders.py: 앱 주문내역(엑셀 · CSV · 화면 캡처 · 복사한 글) → 날짜 · 금액으로 간편결제 건에 맞춤, 이 PC 안에서만
                      (칸 이름 config/lookup/orders.yaml · 같은 날 먼저 ±2일 · 후보가 하나뿐일 때만 — 여럿이면 담당자가 고름 · 받은 파일은 남기지 않음).
                      화면 '주문내역 넣기' → 맞춰 보기 → 적기(수임처 답 · 메모만, 계정은 그대로)
  learn/              처리 이력 → 보류 규칙 추정(infer, 자동적용 금지·근거 제시) + CLI(kafa-learn)
                      type_check.py: 유형 기준표를 담당자가 정한 행과 맞춰 보기(건수만)
  store/              베이스 데이터 SQLite 누적(VoucherStore, 멱등 upsert) — 로컬 단일 원본.
                      행마다 확정출처(담당자 전표 검토/전표확정/위하고 자동/추천) — 받은 자료는 대부분 위하고 자동 분류.
                      받은 자료의 '전표확정' 행은 참고 행(REF-001) — 업로드본 · 전표 검토에서 빠지고 이력에는 정상 행으로 쌓인다
                      backfill.py: 보관함 원본으로 기존 행의 전표상태·확정출처 되살리기
  pipeline/           inbox 일괄 처리(runner)·폴더 감시(watch)·알림(notify)·진행 보드(summary) + CLI(kafa-pipeline/kafa-watch/kafa-board)
                      ask.py: 처리 전 '물을 것' 정리(처리와 같은 준비로 분류만) → 질문지
  ask_cli.py          kafa-ask — prepare/apply/show/exam/score (프롬프트는 docs/cowork_ask.md)
  loop/               루프 엔지니어링(Actor↔Evaluator 생성→평가→재생성)
    models.py         LoopSpec(스펙)/Iteration/LoopResult
    prompts.py        Actor/Evaluator 표준 프롬프트(스펙으로 렌더링)
    clients.py        주입형 Completion(공급자 비종속)·AnthropicCompletion·parse_evaluation
    orchestrator.py   run_loop — 통과/최고점 폴백 + JSONL 추적성
    config_loader.py  config/loops/*.yaml → LoopSpec 로더
config/
  rules.yaml          모든 규칙·코드·키워드 외부화
  account_codes.yaml  검증된 계정명→코드(시트 파싱분과 머지 예정)
  industry.yaml       업태·종목 표기 통일 바구니(완전일치만 — 모르는 표기는 그대로)
  loops/example.yaml  루프 스펙 예시(비-PII 근거 문장 다듬기)
  lookup/statements.yaml  카드사 이용내역 헤더 문구 별칭(카드사마다 다름)
  lookup/pg_sites.yaml    대행사별 되찾기 경로·관문(PG API 불가 — 소비자 조회 페이지)
  calendar.yaml       신고 · 납부 기한(일반 기한 — 주말 · 공휴일이면 다음 날)
  links.yaml          프로그램 화면의 바로가기(위하고 — 브라우저로 열기만, 로그인은 사람이)
  update.yaml         자동 업데이트(배포본 브랜치 stable · 켜기 전에 확인)
  clients.yaml        수임처 속성 기본값만 — 실제 수임처별 값은 레포 밖 ~/.kafa/clients.yaml(kafa-clients)
  fetch/wehago.yaml   감독형 수집 화면 selector(실화면 보고 보정 필요 — 추측 금지)
tests/                단위·통합 테스트(합성 데이터만) — 룰·추천·입출력·파이프라인·대사
```

## 규칙/코드표는 코드에 하드코딩하지 않는다
모두 `config/*.yaml` 로 외부화. 변경은 YAML에서. 결정 이력은 `docs/decisions.md`.
**실무 도메인 지식(담당자 확인 내용)은 코드 주석/독스트링이 아니라 `docs/domain_notes.md`** 에
적고, 코드는 config 를 읽고 문서를 가리키기만 한다.

## 자율 개발 (개발→검수→재개발 루프)
무인 자동(`.github/workflows/claude-autonomous.yml`, cron)·대화형(`@claude`, `claude.yml`)으로
작은 개선을 반복. 플레이북 `.github/AUTONOMOUS_DEV.md`, 방법론 `docs/methodology.md`.
가드레일: PII 금지·합성데이터만·보류 추측 금지·PR-only·근거는 decisions.md.

## 실행
```bash
pip install -e .            # 또는 pip install pandas openpyxl xlwt xlrd PyYAML pytest
pip install -e ".[mcp]"     # Claude Desktop(MCP) 연동까지
python -m pytest -q         # 단위테스트
python -m pytest -q tests/test_screen_ui.py   # 화면 시험(Chromium 이 있을 때 — CI 'screen' 작업이 돌린다)
python -m kafa.cli <입력폴더|파일.xlsx> <출력폴더> \
    [--client-type corporate|individual] [--dup-store dup.json] [--truth 정답.csv]
python -m kafa.mcp_server   # MCP 서버(콘솔 스크립트 kafa-mcp). 담당자 사용법: docs/usage.md

kafa-run --master 수임처마스터.xlsx   # 수집→수임처속성→분류·업로드본, 한 명령(경로 기억)
kafa-run                              # 그다음부터는 이것만(사람은 로그인 한 번)
#   새 질문이 있으면 분류 전에 멈춘다(종료코드 3) → Claude 가 ~/kafa-out/_ai/answers.json 작성
kafa-run --skip-fetch                 # 답을 받은 뒤 이어서(--no-ask 면 묻지 않고 진행)
kafa-ask exam && kafa-ask score       # 처리 이력으로 Claude 정답률부터(정답은 로컬에만)
kafa-ask prior                        # 사무실 전체 이력 추천 정답률(한 수임처씩 빼고) — 켤지 판단
kafa-ask exam --father-only           # 담당자가 정한 행(전표 검토·전표확정)만 정답으로 — 기본은 위하고 자동 분류 일치율
python -m kafa.store.backfill         # 보관함 원본으로 처리 이력의 '전표확정' 되살리기(한 번)
python -m kafa.learn.type_check       # 유형 기준표(꺼 둠)가 담당자 판단과 맞는 비율
kafa-desk setup                       # 아버님 PC 에 한 번(Claude Code 프롬프트: docs/install_windows.md)
kafa-app [--base 폴더]                # 프로그램 창 — 자료 넣기·처리하기·클로드·전표 검토·업로드본을 모두 그 안에서 (docs/desk.md)
kafa-app --make-shortcut              # 바탕화면 'kafa 세무' 아이콘(Windows)
python tools/make_demo.py <폴더>      # 개발용 가짜 자료 → kafa-app --base <폴더> (docs/dev_windows.md)
```
Claude Desktop: `claude_desktop_config.json` 에 `{"mcpServers":{"kafa":{"command":"kafa-mcp"}}}`.
도구 `convert`/`preview` 는 raw PII 없이 **마스킹 요약만** 반환(데이터 변환은 결정론적 코드).
서비스 운영(배치): 파일별 에러 격리(형식 오류는 건너뛰고 계속), 출력 폴더에
`<파일>_upload.xls`(2MB 초과 시 `_partNN`), `_review.txt`/`_review.csv`(담당자),
`--truth` 지정 시 `_accuracy.txt`(자동처리율·필드별 정확도·불일치 사유별), `_manifest.json`(배치 요약).
부분 실패 시 종료코드 1.

## 진행 상태 (spec v4)
- ✅ Phase 0 (필드 매핑) — `docs/decisions.md`
- ✅ Phase 1 (결정론적 룰 엔진 + 단위테스트) — 완료
- ✅ Phase 2 (미추천 해소) — 동작. **AI(Claude) 차변계정 추정 + 근거 생성**이 1차.
  기본 방식 = **호스트 모델(Claude Desktop/Code)**이 추정(별도 API 키·추가 토큰 청구 없음):
  MCP `analyze`가 미추천 행의 비-PII 특징(업태/종목/품명/유형)만 모델에 주고, 모델이 정한
  계정을 `convert(recommendations=...)`로 받아 `PickRecommender`가 적용(허용 계정만 채택).
  거래처/사업자번호는 모델에 미전달. 추천이 없으면 **자가 시딩**(사업자번호→거래처→유사도)
  로컬 폴백. 별도 API 직접호출은 `recommend.llm.enabled`로 opt-in(기본 off, 추가 비용 시에만).
  **운영 연결(kafa-ask)**: 파이프라인은 특징 서명(업태/종목/품명/유형) 단위 질문지↔답지로 묻고
  답을 `_ai/picks.json` 에 쌓는다. 이력·시드 다음 순위, 확신 0.5 미만 미적용·신뢰도 상한 0.7,
  품명의 가맹점명·긴 숫자는 가린다. 기준선은 `kafa-ask exam/score`(처리 이력 대조).
- ✅ Phase 3 (업로드 .xls 생성) — 동작. 2MB 자동 분할·CP949 안전화·필수값 검증.
  거래구분 허용값만 [보류](config 기본 공란)
- ✅ Phase 4 (검토 리포트) — 동작. 한 화면 요약 + 체크포인트, 미해소/검토,
  추천내역(근거·신뢰도), 부가율 이상, 홈택스 미등록 의심(사업자번호 체크섬),
  중간 산출물 CSV(담당자 전용, 수작업 대조용). 외부 노출 요약은 마스킹

## 전달받은 자료 보고서
담당자 통화 · 받은 자료는 `docs/reports/`(목록 README)에 한 장씩 — 질문지 답 현황 · 반영한 것 · 확인할 것 · 다음 작업 후보.
새 작업 전에 가장 최근 보고서부터 읽는다(개인정보 · 녹취 원문은 두지 않는다).

## 보류 항목 (데이터 확보 시 확정)
1. ✅ 개인사업자 상대계정 — **인출금(338) 확정**(2026-11-23 담당자 통화). 검토 플래그 해제.
   법인 체크카드는 보통예금(103) — 다운로드본 대변 칸이 보통예금이면 그대로 둔다(위하고 카드 등록 때
   정해짐, 2026-11-26 담당자 통화). 개인 업무무관 건은 인출금·유형 일반으로 올린다(빼지 않는다).
2. ✅ 봉사료 — 담당자 확인: 접대성 경비 → 불공제(DED-005). 단 '비과세=봉사료' 동일성은
   미확인이라 검토 플래그 유지(`service_charge.confirmed_identity`).
3. ✅ 간이과세자 — '구분'은 법인/일반뿐이라 식별은 불가. 담당자: 간이과세자도 세액이 있으면 공제 가능,
   없으면 불가(2026-11-26) → **행의 세액으로 가른다**(DED-008: 세액 0 · 금액 맞는 카과 행 → 불공제 · 일반,
   담당자가 정한 행 · 카면 · 카영 제외, 음식점은 확인 표시)
4. ⏸️ 카면(58) 실제 처리·식당 의제 검증 — 실샘플에 면세 행 없음. 의제 율은 매출 규모별이라
   신고 단계 이관(설계 확인됨)
5. ✅ 계정과목 코드표 — 위하고 SmartA 추출본(정본)에서 **388종 + 차대구분** 확보
6. ✅ 대변거래처 양식 위치 — 양식은 13열이며 **카드사 칸 없음**(내부 산출로만 보관)
7. ⏸️ 거래구분 허용값 / .xlsx 업로드 허용 여부
자세한 내용·근거는 `docs/decisions.md`.
