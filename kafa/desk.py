"""아버님 PC(Windows)용 — 폴더에 파일을 넣고 더블클릭 두 번.

    처리하기          받은 자료 → 전표 검토(엑셀) + AI에게 보낼 파일. AI 답 파일이 있으면 먼저 반영한다.
    업로드본_만들기   전표 검토의 '확정 계정'을 넣어 업로드본(.xls)을 만들고, 그 답을 처리 이력에 쌓는다.

폴더(기본 ~/kafa — Windows 면 C:\\Users\\<이름>\\kafa):

    1_받은자료/<수임처>/       위하고 '신용카드' 다운로드본(.xlsx)을 수임처 폴더에 넣는다
    2_AI/                  AI에게_보낼_질문.json · AI에게_붙여넣을_말.txt
                               → AI가 준 답(.json 또는 .txt)을 여기에 넣는다
    3_전표검토/전표검토.xlsx   아버님이 '확정 계정' 칸을 확인·수정한다
    4_업로드본/<수임처>/<달>/  위하고에 올릴 .xls 와 검토 리포트
    _내부/                     처리 이력(kafa.db)·답 모음(_ai)·처리 끝난 원본(_archive) — 손대지 않는다

전표 검토의 답은 위하고가 채운 계정과 똑같이 다룬다(처리된 행) — 그래서 다음 달부터 같은 가맹점에
자동으로 쓰인다(수임처 이력). '올리지 않음'은 업로드본에서 빼고 스킵으로 집계한다(대사 그대로).

보안: 전표 검토·업로드본은 아버님 PC 안에서만 쓴다(실명). AI에게 가는 파일에는 업태·종목·품명·
유형과 건수만 있다(kafa/recommend/host_picks.py). 쓰는 법: docs/desk.md.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

INBOX = "1_받은자료"
CLAUDE = "2_AI"
OLD_CLAUDE = "2_클로드"            # 예전 이름(2026-12-16 사용자: 화면의 '클로드' 표시를 AI 로 — 모델은 바뀔 수 있다)
OLD_AI_FILES = ("클로드에게_보낼_질문.json", "클로드에게_붙여넣을_말.txt")   # 처리하기가 새로 만든다 — 옮기지 않는다
SHEETS = "3_전표검토"
OLD_SHEETS = "3_답지"            # 2026-12 이름 바꿈(답지 → 전표 검토) 전 — 켜질 때 옮긴다(_move_old_sheets)
UPLOADS = "4_업로드본"
INTERNAL = "_내부"
DONE = "_반영됨"

SHEET_FILE = "전표검토.xlsx"
OLD_SHEET_FILE = "답지.xlsx"
QUESTION_FILE = "AI에게_보낼_질문.json"
PROMPT_FILE = "AI에게_붙여넣을_말.txt"

SHEET = "전표검토"
ACCOUNT_SHEET = "계정목록"
HOWTO_SHEET = "작성방법"
COLUMNS = ["수임처", "거래일자", "거래처", "공급가액", "세액", "비과세", "합계", "업태", "종목", "품명",
           "추천 계정", "근거", "확신", "확정 계정", "추천 유형", "확정 유형", "올리지 않음", "메모",
           "파일", "행", "거래열쇠", "만든 세액", "세액 0 전 금액", "일반 전 유형"]
# 거래열쇠 — 중복 가드와 같은 열쇠(날짜 · 가맹점 · 사업자번호 · 합계 · 품명의 해시, 원문 없음). 줄 번호가 밀리거나 같은 거래가 다른 파일로
# 들어와도 고친 칸을 그 거래에 잇는다(2026-12-22 반박 검토 — 줄 번호 · 화면용 거래처 이름으로 맞추다 엉뚱한 거래에 붙었다). 숨김 칸
# 만든 세액 — 개인카드 건(세액을 kafa 가 합계에서 나눈 건)이면 '예'. 확정 유형을 카면으로 고르면 세액 0 · 공급가액 = 합계로 고쳐 적는다
# (여덟 번째 써 보기 높음 — personal_card.amounts_for). 숨김 칸. 예전 전표 검토에는 없어 근거의 개인카드 문구로 안다(generated_row)
GEN_MARK = "예"
# 세액 0 전 금액 — 위하고에서 받은 세액 있는 건을 담당자가 카면으로 고르고 [세액 0으로 올리기]를 누른 건의 원래 '공급가액/세액'(숨김 칸).
# 칸이 차 있으면 공급가액 = 합계 - 비과세 · 세액 0 으로 적고 업로드본에도 그렇게(아홉 번째 써 보기 높음). 카면이 아니게 되면 원래 금액으로 되돌리고 비운다
ZERO_COL = "세액 0 전 금액"
# 일반 전 유형 — 불공제 계정(접대비 …)을 골라 프로그램이 유형을 '일반'으로 바꾼 건의 바꾸기 전 유형(숨김 칸). 공제 계정으로 다시 고르면
# 이 유형으로 돌린다(아홉 번째 써 보기 높음). 담당자가 유형을 직접 고르면 TYPE_MINE — 돌릴 유형이 없고, 다시 처리해도 고른 유형이 남는다
# (반박 검토: 추천과 같은 유형을 직접 고르면 흔적이 없어, 다시 처리하면 새로 셈한 '일반 전 유형'이 담당자가 고른 일반을 카과로 돌렸다)
PREV_COL = "일반 전 유형"
TYPE_MINE = "담당자"
MINE = ("확정 계정", "확정 유형", "올리지 않음", "메모")   # 아버님이 고치는 칸
AMOUNTS = ("공급가액", "세액", "비과세", "합계")              # 숫자 칸(보이기만 — 금액은 원본 그대로 올라간다)
TYPE_CHOICES = ("카과", "일반", "카면")                     # 전표 검토 목록(그 밖의 유형 이름도 받는다)
EXCLUDE_MARK = "예"
_EXCLUDE_WORDS = {"예", "y", "yes", "o", "○", "v", "✓", "1", "true", "제외", "뺌"}
# 추천이 아닌데 전표 검토에 올라온 건(확인 표시 때문)의 근거 머리 — 화면이 출처를 '위하고' · '규칙'으로 나눈다
WEHAGO_BASIS = "위하고가 채운 계정"              # 위하고 자동 분류(전표상태 확정가능 등)
CONFIRMED_BASIS = "위하고에서 전표확정한 계정"     # 담당자가 위하고에서 확정(전표상태 — config confirm_source)
RULE_BASIS = "규칙으로 정한 계정"
EXCLUDED_STATUS = "담당자제외"      # config skip_status 에 같은 말이 있어야 한다

_HOWTO = [
    "전표 검토 작성 방법",
    "",
    "1. '확정 계정' 칸에 들어 있는 계정이 그대로 업로드본에 들어갑니다.",
    "   프로그램이나 AI가 추천한 계정이 미리 채워져 있습니다. 틀리면 목록에서 고르세요.",
    "2. 비어 있는 칸은 추천이 없는 건입니다. 계정을 고르거나, 비워 두면 계정 없이(미해소) 올라갑니다.",
    "3. '확정 유형'은 카과(공제)·일반(불공제)·카면(면세)입니다. 틀리면 목록에서 고르세요.",
    "   계정을 정한 행(확정 계정이 있는 행)에만 반영됩니다.",
    "4. 업로드하지 않을 건(업무무관 등)은 '올리지 않음' 칸에 '예'를 고르세요.",
    "5. 다 했으면 저장하고 엑셀을 닫은 뒤 '업로드본_만들기'를 누르세요.",
    "",
    "여기서 고른 계정과 유형은 다음 달부터 같은 가맹점에 자동으로 쓰입니다.",
    "정렬·필터는 마음대로 하셔도 됩니다(숨긴 '파일'·'행' 칸으로 원래 행을 찾습니다).",
    "이 파일에는 거래처 이름이 있으니 AI에게 올리지 마세요. AI에게는 2_AI 폴더의 파일만 올립니다.",
]


class DeskError(Exception):
    """아버님께 그대로 보여 줄 말(무엇이 잘못됐고 어떻게 하면 되는지).

    problems: 고칠 행 [{file, row, field, message}] — 화면이 그 행으로 옮겨 가 빨갛게 보여 준다."""

    def __init__(self, message: str, problems: list | None = None):
        super().__init__(message)
        self.problems = problems or []


@dataclass
class Paths:
    base: Path

    @property
    def inbox(self) -> Path:
        return self.base / INBOX

    @property
    def claude(self) -> Path:
        return self.base / CLAUDE

    @property
    def sheets(self) -> Path:
        return self.base / SHEETS

    @property
    def uploads(self) -> Path:
        return self.base / UPLOADS

    @property
    def internal(self) -> Path:
        return self.base / INTERNAL

    @property
    def sheet(self) -> Path:
        return self.sheets / SHEET_FILE

    def ensure(self) -> Paths:
        _move_old_sheets(self.base)
        _move_old_ai(self.base)
        for d in (self.inbox, self.claude, self.sheets, self.uploads, self.internal):
            d.mkdir(parents=True, exist_ok=True)
        return self


def _move_old_ai(base: Path) -> None:
    """옛 폴더 2_클로드 → 2_AI. 답 파일 · _반영됨 은 옮기고, 옛 질문 · 붙여넣을 말 파일은 버린다(처리하기가 새 이름으로 다시 만든다).
    못 옮긴 것(열려 있음)은 그대로 두고 다음에 켤 때 다시. 다 비면 옛 폴더를 지운다."""
    old = base / OLD_CLAUDE
    if not old.is_dir():
        return
    new = base / CLAUDE
    new.mkdir(parents=True, exist_ok=True)
    for src in sorted(old.iterdir()):
        try:
            if src.is_file() and src.name in OLD_AI_FILES:
                src.unlink()
                continue
            dst = new / src.name
            if src.is_dir() and dst.is_dir():          # _반영됨 — 안의 파일만 옮긴다
                for f in sorted(src.iterdir()):
                    if not (dst / f.name).exists():
                        shutil.move(str(f), str(dst / f.name))
                if not any(src.iterdir()):
                    src.rmdir()
                continue
            if not dst.exists():
                shutil.move(str(src), str(dst))
        except OSError:
            continue
    try:
        old.rmdir()
    except OSError:
        pass


def _move_old_sheets(base: Path) -> None:
    """옛 이름(3_답지/답지.xlsx) → 새 이름(3_전표검토/전표검토.xlsx). 파일 하나씩 옮기고, 못 옮긴 것(엑셀에서
    열려 있음)은 그대로 둔다 — find_sheet 가 옛 자리도 보고, 다음에 켤 때 다시 옮긴다. 옮긴 뒤 빈 옛 폴더는 지운다."""
    old = base / OLD_SHEETS
    if not old.is_dir():
        return
    new = base / SHEETS
    new.mkdir(parents=True, exist_ok=True)
    for src in sorted(old.iterdir()):
        if src.name.startswith("~$"):              # 엑셀이 열어 둔 표시 파일
            continue
        name = src.name
        if src.is_file() and src.stem == Path(OLD_SHEET_FILE).stem:
            name = Path(SHEET_FILE).stem + src.suffix
        dst = new / name
        if dst.exists():
            continue
        try:
            shutil.move(str(src), str(dst))
        except OSError:
            pass
    try:
        old.rmdir()
    except OSError:
        pass


def base_dir(arg=None) -> Path:
    return Path(arg).expanduser() if arg else Path.home() / "kafa"


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ── AI 답 받기 ──

def extract_answers(text: str):
    """AI가 준 답(파일 그대로, 또는 대화창에서 복사해 메모장에 붙인 글) → {"answers": [...]} 또는 None."""
    def _ok(obj):
        if isinstance(obj, dict) and isinstance(obj.get("answers"), list):
            return obj
        if isinstance(obj, list) and all(isinstance(a, dict) for a in obj):
            return {"answers": obj}
        return None

    text = (text or "").strip()
    try:
        got = _ok(json.loads(text))
        if got:
            return got
    except ValueError:
        pass
    for block in re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL):
        try:
            got = _ok(json.loads(block))
            if got:
                return got
        except ValueError:
            continue
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            return _ok(json.loads(text[start:end + 1]))
        except ValueError:
            return None
    return None


def ingest_claude_answers(paths: Paths, *, config_dir: str | None = None) -> list[str]:
    """2_AI 에 넣은 답 파일을 답 모음에 합친다. 반영한 파일은 _반영됨 으로 옮긴다."""
    from kafa.recommend.host_picks import ANSWERS, ai_dir, merge_answers

    notes: list[str] = []
    for f in sorted(p for p in paths.claude.iterdir() if p.is_file()):
        if f.name in (QUESTION_FILE, PROMPT_FILE) or f.suffix.lower() not in (".json", ".txt"):
            continue
        data = extract_answers(f.read_text(encoding="utf-8-sig", errors="replace"))
        if data is None:
            notes.append("넣어 둔 AI 답 하나에서 답을 찾지 못했습니다 — AI가 준 답을 처음부터 끝까지 다시 붙여넣어 주세요")
            continue
        d = ai_dir(paths.internal)
        d.mkdir(parents=True, exist_ok=True)
        (d / ANSWERS).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        res = merge_answers(paths.internal, config_dir=config_dir)
        # 파일 이름 · 'Claude' 없이 짧게 — 채운 것과 안 쓴 것만(열 번째 써 보기 중간)
        line = res.short() if res is not None else "AI 답 반영: 넣을 답 없음"
        if res is not None and res.rejected:
            line += " — 안 쓴 답은 질문에 없던 번호이거나 계정표에 없는 계정입니다"
        notes.append(line)
        done = paths.claude / DONE
        done.mkdir(exist_ok=True)
        shutil.move(str(f), str(done / f"{_stamp()}_{f.name}"))
    return notes


def write_prompt(paths: Paths) -> Path:
    """AI에게 함께 붙여넣을 말. 판단 기준은 docs/cowork_ask.md 의 것을 그대로 가져온다."""
    rules = ""
    doc = Path(__file__).resolve().parent.parent / "docs" / "cowork_ask.md"
    if doc.exists():
        m = re.search(r"## 판단 기준[^\n]*\n(.*?)(?:\n## |\Z)", doc.read_text(encoding="utf-8"), re.DOTALL)
        if m:
            rules = "판단 기준(담당자 확인):\n" + m.group(1).strip() + "\n\n"
    text = (
        "첨부한 'AI에게_보낼_질문.json' 은 카드 매입 전표 중 차변계정(어떤 비용인지)을 "
        "정하지 못한 건들의 업종 정보입니다. 거래처·사업자번호·금액은 일부러 뺐습니다.\n\n"
        "각 질문의 업태·종목·품명·유형만 보고 accounts 에서 계정 하나를 골라 주세요. "
        "판단이 서지 않으면 code 를 null(모름)로 두세요. 추측으로 채우지 마세요.\n"
        "질문에 note 가 있으면 담당자가 그 수임처에 대해 적은 지시이니 그 질문에 한해 따르세요.\n\n"
        + rules +
        "답은 아래 JSON 하나로만 주세요(설명 없이). 파일로 줄 수 있으면 'AI_답.json' 으로 주세요.\n"
        '{"answers": [{"id": "질문의 id 그대로", "code": 830, "confidence": 0.8, '
        '"why": "한 줄 근거"}]}\n'
        "confidence 는 0~1 로 솔직하게. 0.5 미만은 적용되지 않습니다.\n"
    )
    p = paths.claude / PROMPT_FILE
    p.write_text(text, encoding="utf-8")
    return p


# ── 전표 검토 ──

@dataclass
class SheetRow:
    client: str
    date: str
    vendor: str
    total: str
    업태: str
    종목: str
    품명: str
    유형: str            # 추천 유형(프로그램이 정한 것)
    suggested: str
    basis: str
    conf: str
    chosen: str
    exclude: str
    memo: str
    file: str
    row: int
    type_chosen: str = ""   # 확정 유형 — 처음엔 추천 유형과 같다
    supply: str = ""        # 공급가액 · 세액 · 비과세 — 공제 판단용으로 보이기만(담당자 2026-12-20). 고치지 않는다
    vat: str = ""
    service: str = ""
    tx: str = ""            # 거래열쇠(위 COLUMNS 설명) — 예전 전표 검토에는 없다
    gen: str = ""           # 만든 세액(위 COLUMNS 설명) — 개인카드 건이면 GEN_MARK
    zero: str = ""          # 세액 0 전 금액(위 ZERO_COL) — '공급가액/세액'
    type_prev: str = ""     # 일반 전 유형(위 PREV_COL)

    @property
    def key(self) -> tuple[str, int]:
        return (self.file, self.row)


def _names(config_dir) -> dict[int, str]:
    """전표 검토에 보일 차변 계정 {코드: 이름} — 추천 후보(account_names)에 담당자가 허용한 대변 쪽 코드(400 손익)를 더한다."""
    from kafa.config_loader import load_account_codes, load_debit_allowed_codes
    from kafa.recommend.host_picks import account_names
    names = dict(account_names(config_dir))
    extra = load_debit_allowed_codes(config_dir)
    if extra:
        for n, c in load_account_codes(config_dir).items():
            if c in extra:
                names.setdefault(c, n)
    return names


def sheet_row(client: str, file_rel: str, c, names: dict[int, str]) -> SheetRow | None:
    """아버님이 볼 행인가 — 계정을 못 정했거나(미해소), 프로그램이 추천했거나, 확인 표시가 있으면."""
    from kafa.recommend.explain import plain
    from kafa.rules.models import Verdict
    if c.skipped or c.source is None or c.source.raw_index is None:
        return None
    if not (c.판정유형 in (Verdict.UNRESOLVED, Verdict.RECOMMENDED) or c.needs_review):
        return None
    r = c.source
    # 환불 · 취소(음수)는 차 · 대변이 뒤바뀌어 비용 계정이 대변에 있다 — 아버님이 고르는 것은 비용 계정이다
    #  (업로드본 만들기가 그 계정을 차변에 넣고 다시 뒤집는다). 공제 판정도 같은 쪽을 본다(deductibility).
    code = c.대변계정코드 if c.reversal_applied else c.차변계정코드
    suggested = names.get(code, str(code)) if code else ""
    if not code and (r.차변계정 or "").strip():
        suggested = r.차변계정.strip()          # 위하고가 채웠는데 계정표에 없다 — 그대로 보여 주고 등록하게(화면 '고칠 곳')
    parts = [c.추천근거] if c.추천근거 else []
    if code and c.판정유형 != Verdict.RECOMMENDED:
        # 프로그램이 추정한 계정이 아니다 — 위하고가 이미 채웠거나 규칙(결제대행사 기본 계정 등)이 정했다. 확신은 없다.
        from kafa.config_loader import status_settings
        confirmed, desk_status = status_settings()
        from kafa.rules.engine import RULE_AGENT_AUTO
        if not (r.차변계정 or "").strip() or RULE_AGENT_AUTO in c.판정근거:
            head = RULE_BASIS               # 비어 있어 규칙이 채웠거나, 위하고가 잡은 대변 쪽 계정을 규칙이 바꿨다
        elif (r.전표상태 or "").strip() in confirmed | {desk_status}:
            head = CONFIRMED_BASIS          # 담당자가 확정한 값 — 위하고 자동 분류와 구분해 보인다
        else:
            head = WEHAGO_BASIS
        parts = [head + (f": {c.추천근거}" if c.추천근거 else "")]
    if c.review_reasons:
        parts.append("확인: " + "; ".join(c.review_reasons))
    if not parts and c.판정유형 == Verdict.UNRESOLVED:
        parts.append("추천 없음")
    conf = f"{c.신뢰도:.0%}" if c.신뢰도 is not None and c.판정유형 == Verdict.RECOMMENDED else ""
    vat = _type_labels().get(c.유형코드, r.유형 or "") if c.유형코드 is not None else (r.유형 or "")
    # 불공제 계정(접대비 …)이 유형을 '일반'으로 바꾼 건 — 바꾸기 전 유형을 남겨 공제 계정으로 다시 고르면 돌린다(아홉 번째 써 보기 높음)
    # 남기는 것은 계정 규칙이 없었으면 프로그램이 정했을 유형 — 세액 없는 카과는 DED-008 로 원래 '일반'이다(반박 검토: 위하고 유형을 그대로 두어
    # 공제 계정으로 돌리면 세액 없는 건이 카과 · 공제로 나갔다). 담당자가 위하고에서 정한 행(as_shown)은 그 규칙을 받지 않는다
    from kafa.config_loader import as_shown_statuses
    from kafa.rules.deductibility import RULE_BY_ACCOUNT, restore_type
    before = (r.유형 or "").strip()
    if before and (getattr(r, "전표상태", "") or "").strip() not in as_shown_statuses() and hasattr(r, "세액"):
        before = restore_type(before, amounts=(getattr(r, "공급가액", 0), r.세액, getattr(r, "비과세", 0), getattr(r, "합계", 0)))
    prev = before if (RULE_BY_ACCOUNT in c.판정근거 and vat == "일반" and before and before != "일반"
                      and before in set(_type_labels().values())) else ""
    # 거래처 이름이 없는 행(위하고에 등록 안 된 가맹점 등) — 사업자번호로 알아보게(이 PC 화면 · 엑셀에만, AI로는 가지 않는다)
    vendor = vendor_label(client, r)
    return SheetRow(
        client=client, date=f"{r.연도}-{r.일자}".strip("-"), vendor=vendor,
        total=str(r.합계), 업태=r.업태 or "", 종목=r.종목 or "", 품명=r.품명 or "",
        유형=vat, suggested=suggested, basis=plain(" / ".join(parts)), conf=conf,
        chosen=suggested, exclude="", memo="", file=file_rel, row=int(r.raw_index),
        type_chosen=vat, supply=str(getattr(r, "공급가액", "")), vat=str(getattr(r, "세액", "")),
        service=str(getattr(r, "비과세", "")), tx=tx_key(r),
        gen=GEN_MARK if _is_generated(r) else "", type_prev=prev)   # 순번은 처리하기가 파일 전체를 보고 다시 매긴다


def _is_generated(r) -> bool:
    from kafa.personal_card import is_generated
    return is_generated(getattr(r, "관리", ""))


def generated_row(gen, basis="", config_dir=None) -> bool:
    """전표 검토 줄이 개인카드 건(세액을 kafa 가 나눈 건)인가 — '만든 세액' 칸, 그 칸이 없는 예전 전표 검토는 근거의 개인카드 문구로."""
    if str(gen or "").strip() == GEN_MARK:
        return True
    from kafa.personal_card import markers
    return markers(config_dir)[0] in str(basis or "")


def settle_sheet_amounts(r: SheetRow, config_dir=None) -> bool:
    """개인카드 건이면 확정 유형에 맞춰 공급가액 · 세액을 다시 적는다(카면 → 세액 0, 카과 · 일반 → 10/110). 바꿨으면 True."""
    if not generated_row(r.gen, r.basis, config_dir) or not str(r.total or "").strip():
        return False
    from kafa.personal_card import amounts_for
    supply, tax = amounts_for(r.total, r.service or 0, r.type_chosen or r.유형, config_dir)
    new = (str(supply), str(tax))
    if (str(_amount(r.supply)), str(_amount(r.vat))) == new:
        return False
    r.supply, r.vat = new
    return True


def zero_amounts(zero: str) -> tuple[str, str] | None:
    """세액 0 전 금액 칸('공급가액/세액') → (공급가액, 세액). 비었거나 모양이 틀리면 None."""
    parts = str(zero or "").replace(",", "").split("/")
    if len(parts) != 2:
        return None
    try:
        return str(_amount(Decimal(parts[0].strip()))), str(_amount(Decimal(parts[1].strip())))
    except (InvalidOperation, ValueError):
        return None


def no_vat_type(vtype: str, config_dir=None) -> bool:
    """세액 없는 유형(카면 — config personal_card.no_vat_types)인가."""
    from kafa.personal_card import no_vat_types
    return str(vtype or "").strip() in no_vat_types(config_dir)


def settle_zero(r: SheetRow, config_dir=None) -> bool:
    """[세액 0으로 올리기]를 누른 건(세액 0 전 금액 칸) — 확정 유형이 카면이면 공급가액 = 합계 - 비과세 · 세액 0,
    카면이 아니게 됐으면 원래 금액으로 되돌리고 칸을 비운다. 바꿨으면 True."""
    orig = zero_amounts(r.zero)
    if orig is None or not str(r.total or "").strip():
        if r.zero and orig is None:
            r.zero = ""
        return False
    if no_vat_type(r.type_chosen or r.유형, config_dir):
        try:
            total = Decimal(str(r.total).replace(",", "")) - Decimal(str(r.service or 0).replace(",", "") or 0)
        except (InvalidOperation, ValueError):
            return False
        new = (str(_amount(total)), "0")
    else:
        new = orig
        r.zero = ""
    if (str(_amount(r.supply)), str(_amount(r.vat))) == new:
        return False
    r.supply, r.vat = new
    return True


def tx_key(r, occurrence: int = 0) -> str:
    """받은 파일의 한 줄 → 거래열쇠(dup_guard 와 같은 바탕). occurrence = 같은 파일 안에서 앞에 나온 똑같은 거래 수 —
    같은 날 같은 곳 같은 금액 두 번(커피 두 잔)을 따로 센다(반박 검토: 한 건에 고른 '올리지 않음'이 둘 다에 붙었다)."""
    from kafa.dup_guard import make_key
    return make_key(f"{r.연도}-{r.일자}", r.거래처, r.사업자등록번호, r.합계, r.품명, occurrence)


def tx_keys(rows) -> list[str]:
    """한 파일의 줄들(파일 순서) → 줄마다 거래열쇠(같은 거래 반복은 순번으로)."""
    seen: dict[str, int] = {}
    out = []
    for r in rows:
        base = tx_key(r)
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(tx_key(r, n))
    return out


def _type_labels(config_dir=None) -> dict[int, str]:
    """유형 코드 → 이름(카과·일반 …) — config vat_type_codes."""
    from kafa.config_loader import load_rules
    return {int(v): str(k) for k, v in (load_rules(config_dir).get("vat_type_codes") or {}).items()}


def find_sheet(paths: Paths) -> Path | None:
    """전표 검토 — 엑셀에서 옛 형식(.xls)으로 저장했을 수도 있다. 더 최근 것을 쓴다."""
    legacy = paths.base / OLD_SHEETS / OLD_SHEET_FILE           # 옮기지 못한 옛 이름(엑셀에서 열려 있었음)
    cands = [p for p in (paths.sheet, paths.sheet.with_suffix(".xls"), legacy, legacy.with_suffix(".xls"))
             if p.exists()]
    return max(cands, key=lambda p: p.stat().st_mtime) if cands else None


_CELLS_CACHE: dict = {}


def _cells(path: Path) -> list[list]:
    """전표 검토의 칸 값들. 파일이 바뀌지 않았으면(경로 · 고친 때 · 크기) 읽어 둔 것을 준다 — 화면이 한 번 그릴 때
    여러 번 읽어(진행표 · 할 일 · 대행사 조회) 버튼을 누른 뒤 늦게 떴다(2026-12-16). 돌려주는 줄 목록은 새로 만든 것(고쳐도 된다)."""
    path = Path(path)
    try:
        st = path.stat()
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    hit = _CELLS_CACHE.get(str(path))
    if key is not None and hit and hit[0] == key:
        return [list(r) for r in hit[1]]
    if path.suffix.lower() == ".xls":
        import xlrd
        wb = xlrd.open_workbook(str(path))
        sh = wb.sheet_by_name(SHEET) if SHEET in wb.sheet_names() else wb.sheet_by_index(0)
        rows = [tuple(sh.cell_value(r, c) for c in range(sh.ncols)) for r in range(sh.nrows)]
    else:
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)   # 읽기 전용이 훨씬 빠르다(값만 본다)
        try:
            ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
            rows = [tuple(r) for r in ws.iter_rows(values_only=True)]
        finally:
            wb.close()
    if key is not None:
        _CELLS_CACHE.clear()                                   # 전표 검토는 하나 — 예전 것은 버린다
        _CELLS_CACHE[str(path)] = (key, rows)
    return [list(r) for r in rows]


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def read_sheet(path: Path) -> list[dict]:
    """전표 검토 → 행 목록. 칸은 머리글 이름으로 찾는다(아버님이 칸을 옮겨도 된다)."""
    rows = _cells(path)
    if not rows:
        return []
    head = {_txt(h): i for i, h in enumerate(rows[0]) if _txt(h)}
    missing = [h for h in ("확정 계정", "올리지 않음", "파일", "행") if h not in head]
    if missing:
        raise DeskError(f"전표 검토의 칸 이름이 바뀌었습니다({', '.join(missing)}). "
                        "칸 이름은 그대로 두고 다시 저장해 주세요.")

    def get(row, name):
        i = head.get(name)
        return _txt(row[i]) if i is not None and i < len(row) else ""

    out = []
    for n, row in enumerate(rows[1:], start=2):
        f, r = get(row, "파일"), get(row, "행")
        if not f or not r:
            continue
        try:
            ri = int(float(r))
        except ValueError:
            continue
        out.append({"sheet_row": n, "file": f, "row": ri, "client": get(row, "수임처"), "date": get(row, "거래일자"), "vendor": get(row, "거래처"),
                    "total": get(row, "합계"), "suggested": get(row, "추천 계정"),
                    "chosen": get(row, "확정 계정"), "exclude": get(row, "올리지 않음"),
                    "memo": get(row, "메모"),
                    # 예전 전표 검토에는 이 두 칸이 없다 — 비어 있으면 유형은 손대지 않는다
                    "type_suggested": get(row, "추천 유형"), "type_chosen": get(row, "확정 유형"), "tx": get(row, "거래열쇠"),
                    "gen": get(row, "만든 세액"), "zero": get(row, ZERO_COL),
                    # 일반 전 유형 — 그 칸이 없는 예전 전표 검토면 None(다시 처리할 때 새로 셈한 값을 쓴다 — _carry_type)
                    "type_prev": get(row, PREV_COL) if PREV_COL in head else None,
                    "supply": get(row, "공급가액"), "vat": get(row, "세액"), "service": get(row, "비과세")})
    return out


def _day(v) -> str:
    """거래일자 칸 — 엑셀에서 날짜로 바뀌었어도 'YYYY-MM-DD' 글자로(옛 .xls 는 날짜 일련번호로 읽힌다)."""
    import datetime as _dt
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 20000 < v < 80000:
        return (_dt.date(1899, 12, 30) + _dt.timedelta(days=int(v))).isoformat()
    return _txt(v)


def _amount(v):
    """엑셀에 숫자로 — 정수면 int, 소수면 float, 빈칸 · 숫자 아님은 글자 그대로(옛 전표 검토에서 옮겨 온 빈 금액 칸)."""
    try:
        d = Decimal(str(v))
        if not d.is_finite():
            return v
        return int(d) if d == d.to_integral() else float(d)
    except (InvalidOperation, ValueError):
        return v


def read_sheet_rows(path: Path) -> list[SheetRow]:
    """전표 검토 → 칸을 모두 살린 SheetRow — 수임처 하나만 다시 쓸 때 다른 수임처 행을 그대로 옮겨 적으려고."""
    cells = _cells(path)
    if not cells:
        return []
    head = {_txt(h): i for i, h in enumerate(cells[0]) if _txt(h)}

    def get(row, name):
        i = head.get(name)
        if i is None or i >= len(row):
            return ""
        return _day(row[i]) if name == "거래일자" else _txt(row[i])

    out = []
    for row in cells[1:]:
        f, r = get(row, "파일"), get(row, "행")
        try:
            ri = int(float(r))
        except ValueError:
            continue
        if not f:
            continue
        out.append(SheetRow(client=get(row, "수임처"), date=get(row, "거래일자"), vendor=get(row, "거래처"),
                            total=get(row, "합계"), 업태=get(row, "업태"), 종목=get(row, "종목"), 품명=get(row, "품명"),
                            유형=get(row, "추천 유형"), suggested=get(row, "추천 계정"), basis=get(row, "근거"),
                            conf=get(row, "확신"), chosen=get(row, "확정 계정"), exclude=get(row, "올리지 않음"),
                            memo=get(row, "메모"), file=f, row=ri, type_chosen=get(row, "확정 유형"),
                            supply=get(row, "공급가액"), vat=get(row, "세액"), service=get(row, "비과세"), tx=get(row, "거래열쇠"),
                            gen=get(row, "만든 세액"), zero=get(row, ZERO_COL),
                            type_prev=get(row, PREV_COL) if PREV_COL in head else None))   # None — 그 칸이 없는 예전 전표 검토(_carry_type)
    return out


def _of(r, only: set) -> bool:
    """전표 검토 행이 그 수임처 것인가 — 수임처 칸(이름) 또는 파일 경로의 폴더(받은자료 폴더 이름)로."""
    client = r.client if isinstance(r, SheetRow) else r.get("client")
    file = r.file if isinstance(r, SheetRow) else r.get("file") or ""
    return client in only or str(file).split("/")[0] in only


def _usage(paths: Paths) -> dict:
    from kafa.store.db import VoucherStore
    db = VoucherStore(paths.internal / "kafa.db")
    try:
        return db.account_usage()
    finally:
        db.close()


def account_list(config_dir=None, usage: dict | None = None) -> list[str]:
    """전표 검토 목록에 넣을 계정 — 이 사무실이 많이 쓴 순서, 그다음 나머지(코드 순)."""
    names = _names(config_dir)
    used = [c for c, _ in sorted((usage or {}).items(), key=lambda kv: (-kv[1], kv[0]))
            if c in names]
    rest = [c for c in sorted(names) if c not in set(used)]
    return [names[c] for c in used + rest]


def sheet_accounts(config_dir=None, usage: dict | None = None, clients=()) -> list[str]:
    """엑셀 전표 검토의 계정 목록 — 기본 목록 뒤에 수임처 계정표에만 있는 이름을 붙인다(한 엑셀에 여러 수임처가 있다).
    수임처에 맞는지는 업로드본 만들기 · 화면 저장이 수임처마다 다시 본다."""
    from kafa import client_accounts
    from kafa.config_loader import using_client
    out = account_list(config_dir, usage)
    seen = set(out)
    for client in client_accounts.clients_with_charts(clients):
        with using_client(client):
            for n in account_list(config_dir, usage):
                if n not in seen:
                    seen.add(n)
                    out.append(n)
    return out


def _carry_type(r: SheetRow, chosen: str, suggested: str, prev) -> bool:
    """옛 건(또는 거래로 기억한 결정)의 확정 유형 · 일반 전 유형을 새로 만든 건에 잇는다. 담당자가 고친 유형을 이었으면 True.
    prev None = 그 칸이 없던 예전 전표 검토(새로 셈한 값을 쓴다). 담당자가 직접 고른 유형(TYPE_MINE)은 추천과 같아도 그대로 잇고,
    옛 건도 '일반'이었으면 그때의 일반 전 유형(빈 값도)이 새로 셈한 값을 이긴다(반박 검토 — 직접 고른 일반이 다시 처리하면 카과로 돌아갔다)."""
    if prev == TYPE_MINE:
        if chosen:
            r.type_chosen = chosen
        r.type_prev = TYPE_MINE
        return True
    changed = False
    if chosen and chosen != suggested:
        r.type_chosen = chosen
        changed = True
    if (r.type_chosen or r.유형) == "일반":
        if prev:
            r.type_prev = prev
        elif prev is not None and (chosen or suggested) == "일반":
            r.type_prev = ""
    return changed


def _keep_father_edits(new: list[SheetRow], existing: list[dict], used: set | None = None) -> int:
    """다시 만들 때 아버님이 이미 고친 칸은 살린다. 고치지 않은 추천은 새 추천으로 바꾼다."""
    old = {(e["file"], e["row"]): e for e in existing}
    # 같은 줄 번호라도 다른 거래면 고친 칸을 붙이지 않는다 — 같은 이름으로 다시 받아 넣은 파일은 줄이 밀릴 수 있다(반박 검토:
    # '올리지 않음'이 다른 거래로 옮겨 붙어 개인 사용 건이 올라갔다). 그 파일 안에서 같은 거래(날짜 · 합계)를 찾아 붙인다
    # 거래열쇠가 둘 다 있으면 그것으로(거래처 이름표 · 줄 번호가 바뀌어도), 한쪽이라도 없으면(예전 전표 검토) 날짜 · 합계 · 거래처로
    plain_id = lambda d, t, v: (str(d or "")[:10], str(t or "").replace(",", "").strip(), str(v or "").strip())
    def same_tx(e, r) -> bool:
        if e.get("tx") and r.tx:
            return e["tx"] == r.tx
        return plain_id(e["date"], e["total"], e.get("vendor")) == plain_id(r.date, r.total, r.vendor)
    by_file: dict[str, list] = {}
    for e in existing:
        by_file.setdefault(e["file"], []).append(e)
    taken: set = set()
    kept = 0
    for r in new:
        e = old.get(r.key)
        if e is not None and ((e["file"], e["row"]) in taken or not same_tx(e, r)):
            e = None                               # 같은 줄 번호라도 다른 거래 · 이미 다른 건에 이은 것은 붙이지 않는다
        if e is None:
            e = next((x for x in by_file.get(r.file) or [] if (x["file"], x["row"]) not in taken and same_tx(x, r)), None)
        if e is not None:
            taken.add((e["file"], e["row"]))
            if used is not None:
                used.add((e["file"], e["row"]))
        if not e:
            continue
        changed = False
        if e["chosen"] != e["suggested"]:          # 아버님이 바꿨거나 지웠다
            r.chosen = e["chosen"]
            changed = True
        changed |= _carry_type(r, e.get("type_chosen") or "", e.get("type_suggested") or "", e.get("type_prev"))
        if e.get("zero"):                          # [세액 0으로 올리기] — 유형이 그대로 카면일 때만 살아남는다(settle_zero)
            r.zero = e["zero"]
        if e["exclude"] or e["memo"]:
            r.exclude, r.memo = e["exclude"], e["memo"]
            changed = True
        kept += changed
    return kept


def write_sheet(path: Path, rows: list[SheetRow], accounts: list[str]) -> Path:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(COLUMNS)
    head = PatternFill("solid", fgColor="E4F0EE")
    mine = PatternFill("solid", fgColor="FBEFDC")
    for c in range(1, len(COLUMNS) + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True)
        cell.fill = mine if COLUMNS[c - 1] in MINE else head
        cell.alignment = Alignment(horizontal="center")
    for r in rows:
        settle_sheet_amounts(r)                    # 개인카드 건 — 확정 유형(카면이면 세액 0)에 맞춘 금액으로
        if not generated_row(r.gen, r.basis):
            settle_zero(r)                         # [세액 0으로 올리기]를 누른 카면 건 — 세액 0(카면이 아니게 됐으면 원래대로)
        ws.append([r.client, r.date, r.vendor, _amount(r.supply), _amount(r.vat), _amount(r.service),
                   _amount(r.total), r.업태, r.종목, r.품명,
                   r.suggested, r.basis, r.conf, r.chosen, r.유형, r.type_chosen or r.유형,
                   r.exclude, r.memo, r.file, r.row, r.tx, r.gen or None, r.zero or None, r.type_prev or None])
    last = max(len(rows) + 1, 2)
    col = {name: openpyxl.utils.get_column_letter(i + 1) for i, name in enumerate(COLUMNS)}
    for row in ws.iter_rows(min_row=2, max_row=last):
        for name in AMOUNTS:
            row[COLUMNS.index(name)].number_format = "#,##0"
        for name in MINE:
            row[COLUMNS.index(name)].fill = mine

    ws.column_dimensions[col["거래열쇠"]].hidden = True   # 사람이 볼 칸이 아니다
    ws.column_dimensions[col["만든 세액"]].hidden = True
    ws.column_dimensions[col[ZERO_COL]].hidden = True
    ws.column_dimensions[col[PREV_COL]].hidden = True
    lists = wb.create_sheet(ACCOUNT_SHEET)
    lists.append(["계정"])
    for a in accounts:
        lists.append([a])
    lists.column_dimensions["A"].width = 32
    dv = DataValidation(type="list", formula1=f"='{ACCOUNT_SHEET}'!$A$2:$A${len(accounts) + 1}",
                        allow_blank=True, showErrorMessage=True,
                        errorTitle="계정", error="목록에 있는 계정을 고르세요.")
    ex = DataValidation(type="list", formula1=f'"{EXCLUDE_MARK}"', allow_blank=True)
    tv = DataValidation(type="list", formula1='"' + ",".join(TYPE_CHOICES) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    ws.add_data_validation(ex)
    ws.add_data_validation(tv)
    dv.add(f"{col['확정 계정']}2:{col['확정 계정']}{last}")
    ex.add(f"{col['올리지 않음']}2:{col['올리지 않음']}{last}")
    tv.add(f"{col['확정 유형']}2:{col['확정 유형']}{last}")

    widths = {"수임처": 18, "거래일자": 11, "거래처": 24, "공급가액": 11, "세액": 9, "비과세": 8, "합계": 11,
              "업태": 14, "종목": 16,
              "품명": 14, "추천 계정": 22, "근거": 40, "확신": 6, "확정 계정": 26,
              "추천 유형": 8, "확정 유형": 8,
              "올리지 않음": 11, "메모": 20, "파일": 10, "행": 6}
    for name, w in widths.items():
        ws.column_dimensions[col[name]].width = w
    ws.column_dimensions[col["파일"]].hidden = True
    ws.column_dimensions[col["행"]].hidden = True
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:{col['행']}{last}"

    how = wb.create_sheet(HOWTO_SHEET)
    for line in _HOWTO:
        how.append([line])
    how.column_dimensions["A"].width = 100
    how["A1"].font = Font(bold=True, size=13)

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(path)
    except PermissionError as e:
        raise DeskError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 눌러 주세요.") from e
    return path


# ── 처리하기 ──

@dataclass
class PrepareReport:
    files: int = 0
    failures: dict = field(default_factory=dict)
    rows: int = 0
    unresolved: int = 0        # 확정 계정이 빈 행
    ai_filled: int = 0         # AI 답으로 채운 행
    kept: int = 0              # 아버님이 이미 고친 칸을 살린 행
    questions: int = 0         # AI에게 새로 물을 것(가지)
    own_questions: int = 0     # 그중 이번에 처리한 수임처 몫(수임처 하나 처리 — 2026-12-21 두 번째 써 보기)
    claude_notes: list = field(default_factory=list)
    sheet: Path | None = None
    dup_skipped: int = 0       # 이미 업로드본을 만들었거나 다른 파일과 겹쳐서 전표 검토에서 뺀 행
    dup_before: int = 0        # 그 가운데 이미 업로드본을 만든 거래(나머지는 다른 파일과 겹쳐 한 번만 넣은 거래)
    reference: int = 0         # 이미 위하고에서 전표확정한 행 — 참고로만 읽고 전표 검토 · 업로드본에서 뺐다
    settled: int = 0           # 위하고가 이미 계정을 정해 검토할 것이 없는 행 — 전표 검토에는 없고 업로드본에는 그대로 들어간다(다섯 번째 써 보기 중간)
    settled_by: dict = field(default_factory=dict)   # 수임처마다 그 수
    settled_months: dict = field(default_factory=dict)   # 수임처 → 거래 달(YYYY-MM) → 그 수 — 작업 화면이 그 달 것만 말하게(다섯 번째 써 보기 검토)
    held_rows: int = 0         # 받은 파일을 읽지 못한 수임처의 앞 전표 검토 건(지우지 않고 그대로 둔 것)
    held_clients: list = field(default_factory=list)   # 받은 파일을 하나라도 읽지 못한 수임처(그 파일 몫만 붙잡고 다른 파일은 처리했다)
    dup_of_held: int = 0       # 다른 파일에 새로 들어온 같은 거래(읽지 못한 파일의 옛 건이 있어 뺀 것)
    hidden_files: set = field(default_factory=set)   # 그렇게 뺀 건이 있는 파일 — 처리함으로 적지 않는다


REFERENCE_FILE = "reference_rows.json"   # _내부/ — 처리하기가 참고로만 읽은 위하고 '전표확정' 건(전표 검토 화면의 '전표확정 N건')


def vendor_label(client: str, r) -> str:
    """전표 검토 · 참고 행에 보일 거래처 — 이름이 비어 오면 위하고 거래처등록 › 일반(가져온 것)에서 사업자번호로 찾은 이름,
    그것도 없으면 '(이름 없음 · 사업자번호)'. 이 PC 화면 · 엑셀에만 쓴다(AI로는 가지 않는다)."""
    from kafa.io_wehago.reader import blank_word
    name = "" if blank_word(r.거래처) else r.거래처
    if not name and r.사업자등록번호:
        from kafa.client_basics import registered_name
        try:
            reg = registered_name(client, r.사업자등록번호)
        except Exception:  # noqa: BLE001 — 기초정보 파일이 깨져도 처리는 그대로
            reg = ""
        name = f"{reg} (거래처등록)" if reg else ""
    return name or (f"(이름 없음 · {r.사업자등록번호})" if r.사업자등록번호 else "(이름 없음)")


def reference_row(client: str, file_rel: str, c, names: dict[int, str]) -> dict:
    """참고 행(위하고 전표확정) 한 건 — 화면에서 따로 보는 데만 쓴다(이 PC 화면에만)."""
    r = c.source
    code = c.대변계정코드 if c.reversal_applied else c.차변계정코드
    return {"client": client, "file": file_rel, "row": int(r.raw_index) if r.raw_index is not None else -1,
            "date": f"{r.연도}-{r.일자}".strip("-"),
            "vendor": vendor_label(client, r),
            "total": str(r.합계), "업태": r.업태 or "", "종목": r.종목 or "", "품명": r.품명 or "",
            "account": names.get(code, str(code)) if code else (r.차변계정 or ""),
            "type": _type_labels().get(c.유형코드, r.유형 or "") if c.유형코드 is not None else (r.유형 or "")}


DECISIONS_FILE = "decisions.json"   # _내부/ — 거래열쇠 → 담당자가 정한 것(올리지 않음 · 계정 · 유형 · 메모). 파일과 떨어져 거래를 따라간다


def _decision_folder(r) -> str:
    f = str(r.file if isinstance(r, SheetRow) else r.get("file") or "").replace("\\", "/")
    return f.split("/")[0] if "/" in f else Path(f).stem


def remember_decisions(paths, rows) -> dict:
    """전표 검토에서 담당자가 고친 건을 거래열쇠로 기억한다(2026-12-22 반박 검토 — 파일을 지우거나 · 다시 받거나 · 달별로 나누면
    줄 번호로 붙어 있던 '올리지 않음'이 사라지거나 다른 건으로 옮겨 붙었다). 고친 것을 되돌린 건은 지운다. 400일 넘은 것은 정리."""
    from datetime import datetime, timedelta
    from kafa.jsonstore import load_json
    store = paths.internal / DECISIONS_FILE
    mem = load_json(store, {}) or {}
    now = datetime.now()
    for r in rows:
        tx = r.tx if isinstance(r, SheetRow) else r.get("tx")
        if not tx:
            continue
        get = (lambda k: getattr(r, k)) if isinstance(r, SheetRow) else (lambda k: r.get(k) or "")
        excl = str(get("exclude") or "").strip().lower() in _EXCLUDE_WORDS
        chosen, sug = str(get("chosen") or ""), str(get("suggested") or "")
        typ = str(get("type_chosen") or "")
        typ_sug = str((get("유형") if isinstance(r, SheetRow) else get("type_suggested")) or "")
        memo = str(get("memo") or "")
        zero = str(get("zero") or "")
        prev = getattr(r, "type_prev") if isinstance(r, SheetRow) else r.get("type_prev")   # None = 그 칸이 없는 예전 전표 검토
        mine = prev == TYPE_MINE                       # 담당자가 직접 고른 유형 — 추천과 같아도 기억한다(반박 검토)
        folder = _decision_folder(r)
        box = mem.setdefault(folder, {})
        if excl or memo or chosen != sug or (typ and typ != typ_sug) or zero or mine:
            box[tx] = {"exclude": "예" if excl else "", "chosen": chosen if chosen != sug else "", "blank": chosen == "" and sug != "",
                       "type": typ if typ and (typ != typ_sug or mine) else "", "memo": memo, "at": now.strftime("%Y-%m-%d"),
                       **({"zero": zero} if zero else {}),
                       # 일반 전 유형 — 다시 처리할 때 새로 셈한 값이 담당자 쪽 일반을 뒤집지 않게(_carry_type 과 같은 뜻)
                       **({"prev": str(prev or "")} if prev is not None and (mine or (typ or typ_sug) == "일반") else {})}
        else:
            box.pop(tx, None)                          # 되돌렸다
    cut = (now - timedelta(days=400)).strftime("%Y-%m-%d")
    mem = {f: {k: v for k, v in box.items() if str(v.get("at") or "") >= cut} for f, box in mem.items()}
    mem = {f: box for f, box in mem.items() if box}
    try:
        store.write_text(json.dumps(mem, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return mem


def decisions(paths) -> dict:
    from kafa.jsonstore import load_json
    return load_json(paths.internal / DECISIONS_FILE, {}) or {}


def prepare(base=None, *, config_dir: str | None = None, clients=None, keep=None) -> PrepareReport:
    """처리하기. clients 가 있으면 그 수임처의 받은 자료만 다시 처리하고, 다른 수임처의 전표 검토 행 · 참고 행은 그대로 둔다
    (수임처 하나씩 처리 — 2026-12-14). AI 질문 파일은 이번에 물을 것이 있으면 이번 수임처 것으로 바뀐다.
    keep: 손대지 않을 건 열쇠 {(파일, 줄)} — 같은 거래(날짜 · 합계)로 다시 오면 앞 전표 검토 줄 그대로 둔다
    (업로드본 만든 뒤 남은 달 다시 맞추기가 담당자가 확정한 건을 바꾸지 않게 — 열한 번째 중간 반박 검토)."""
    from kafa.pipeline.ask import prepare_questions
    from kafa.recommend.host_picks import is_ai_basis

    paths = Paths(base_dir(base)).ensure()
    from kafa.pipeline.runner import list_inbox
    only_c = set(clients) if clients else None
    read_now = list_inbox(paths.inbox, paths.internal, clients=only_c)   # 이번에 읽는 파일 — 끝에 처리함 · 읽지 못함 기록(화면 · 명령 같은 기준)
    old0 = find_sheet(paths)
    if old0 is not None:
        remember_decisions(paths, read_sheet(old0))   # 다시 만들기 전에 담당자가 고친 것을 거래로 기억
    rep = PrepareReport(claude_notes=ingest_claude_answers(paths, config_dir=config_dir))
    rows: list[SheetRow] = []
    refs: list[dict] = []
    names_of: dict[str, dict] = {}
    approvals_seen: dict[str, tuple[str, str]] = {}

    def on_file(file_rel, ctx, classified):
        from kafa.dup_guard import SKIP_REASON
        rep.dup_skipped += sum(1 for c in classified if c.skip_reason == SKIP_REASON)
        rep.dup_before += sum(1 for c in classified if c.skip_reason == SKIP_REASON and c.dup_before)
        rep.reference += sum(1 for c in classified if c.reference)
        # 계정 이름은 그 수임처 계정표로(처리하기가 그 수임처를 처리 중일 때 불린다)
        names = names_of.setdefault(ctx.client, _names(config_dir))
        try:                                       # 대조표의 '고치기 전 · kafa 값'(kafa/wehago_compare.py) — 실패해도 처리하기는 그대로
            from kafa.wehago_compare import save_snapshot
            save_snapshot(paths.internal, ctx.client, Path(file_rel).name, classified, "prepare")
        except Exception:  # noqa: BLE001
            pass
        srcs = sorted((c.source for c in classified if c.source is not None and c.source.raw_index is not None), key=lambda s: int(s.raw_index))
        occ = dict(zip((int(s.raw_index) for s in srcs), tx_keys(srcs)))   # 줄 번호 → 순번까지 넣은 거래열쇠
        for c in classified:
            src = c.source
            if src is not None and src.raw_index is not None and getattr(src, "승인번호", ""):
                from kafa.lookup.approvals import fingerprint
                approvals_seen[f"{file_rel}#{int(src.raw_index)}"] = (src.승인번호, fingerprint(f"{src.연도}-{src.일자}", src.합계))   # 개인카드 넣기(이용내역)가 붙인 승인번호 — 대행사 조회에
            if c.reference and c.source is not None:
                refs.append(reference_row(ctx.client, file_rel, c, names))
                continue
            r = sheet_row(ctx.client, file_rel, c, names)
            if r is not None:
                r.tx = occ.get(r.row, r.tx)
                rows.append(r)
            elif not c.skipped and c.source is not None:
                rep.settled += 1
                rep.settled_by[ctx.client] = rep.settled_by.get(ctx.client, 0) + 1
                ym_ = f"{getattr(src, '연도', '')}-{getattr(src, '일자', '')}"[:7]
                if re.fullmatch(r"\d{4}-\d{2}", ym_):
                    per = rep.settled_months.setdefault(ctx.client, {})
                    per[ym_] = per.get(ym_, 0) + 1

    only = set(clients) if clients else None
    res = prepare_questions(paths.inbox, paths.internal, config_dir=config_dir, on_file=on_file,
                            row_hook=_found_hook(paths, config_dir), clients=only)
    rep.files, rep.failures, rep.questions, rep.own_questions = res.files, res.failures, res.new, res.own
    if approvals_seen:                              # 담당자가 전표 검토에 적은 승인번호는 덮지 않는다
        from kafa.lookup import approvals
        approvals.put(paths.internal, approvals_seen, overwrite=False)

    qpath = paths.claude / QUESTION_FILE
    if res.new:
        shutil.copyfile(res.path, qpath)
        write_prompt(paths)
    elif not only:                                  # 수임처 하나만 처리했으면 다른 수임처 물을 것은 그대로 둔다
        for stale in (qpath, paths.claude / PROMPT_FILE):
            if stale.exists():
                stale.unlink()

    old = find_sheet(paths)
    if old is not None:
        used_old: set = set()                      # 이번 건에 이미 이어 붙인 옛 건 — 아래에서 또 넣지 않는다(줄이 줄어든 파일에서 두 번 보였다)
        rep.kept = _keep_father_edits(rows, read_sheet(old), used_old)
        # 이번에 다시 처리한 수임처의 행 중 담당자가 고친 것(올리지 않음 · 메모 · 바꾼 계정 · 유형)이 새로 만든 목록에서 빠졌으면 그대로 남긴다 —
        # 계정표가 바뀌어 더는 확인할 것이 없어진 건이라도 담당자의 결정이 말없이 사라지지 않게(반박 검토 2026-12-20, 업로드본 만들기가 그 결정을 쓴다)
        have = {r.key for r in rows}
        # 같은 거래 — 거래열쇠가 둘 다 있으면 그것, 아니면 수임처 · 날짜 · 거래처 · 합계 · 품명 · 업태 · 종목
        plain = lambda r: (r.client, r.date, r.vendor, r.total, r.품명, r.업태, r.종목)
        by_tx: dict[tuple, list] = {}
        for r in rows:
            by_tx.setdefault(plain(r), []).append(r)
            if r.tx:
                by_tx.setdefault((r.client, r.tx), []).append(r)
        same = lambda r: (r.client, r.tx) if r.tx else plain(r)   # 열쇠가 있으면 열쇠로만(다른 사업자번호의 같은 이름 · 금액에 붙지 않게 — 반박 검토)
        for r in read_sheet_rows(old):
            if r.key in have or r.key in used_old or (only and not _of(r, only)):
                continue
            gone = not (paths.inbox / r.file).exists()
            edited = r.exclude or r.memo or (r.chosen != r.suggested) or (r.type_chosen and r.type_chosen != r.유형) or r.type_prev == TYPE_MINE
            if gone and not (edited and by_tx.get(same(r))):
                continue                           # 지운 · 보관한 파일의 건 — 같은 거래가 다른 파일로 들어온 때만 고친 칸을 옮긴다(아래)
            if edited and (not only or _of(r, only)):
                # 같은 거래가 이번에 다른 파일 몫으로 들어왔으면(앞서 막던 파일이 다시 읽혀 이 파일 건이 겹쳐 빠짐) 고친 칸을 그 건으로 옮긴다 —
                # 옛 건을 또 넣으면 같은 거래가 두 번 보이고, 업로드본은 고치지 않은 쪽으로 나갔다(반박 검토)
                twin = next((n for n in by_tx.get(same(r), []) if n.file != r.file and n.chosen == n.suggested
                             and not n.exclude and not n.memo), None)
                if twin is not None:
                    twin.chosen, twin.exclude, twin.memo = r.chosen, r.exclude, r.memo
                    _carry_type(twin, r.type_chosen, r.유형, r.type_prev)
                    if r.zero:
                        twin.zero = r.zero
                    for lst in by_tx.values():
                        if twin in lst:
                            lst.remove(twin)
                    rep.kept += 1
                    continue
                if gone:
                    continue
                rows.append(r)
                rep.kept += 1
    # 받은 파일을 하나라도 읽지 못한 수임처는 전에 만든 전표 검토 그대로(고친 칸까지) — 그 파일을 빼고 다시 만들면 건이 사라지거나
    # (세 번째 써 보기: 고쳐 둔 6건이 다 지워졌다) 그 파일이 막던 겹친 건이 다른 파일 몫으로 두 번 들어온다(검토 후속)
    from kafa.pipeline.runner import resolve_client
    failed_clients = {resolve_client(paths.inbox, paths.inbox / str(k).replace("\\", "/")) for k in rep.failures}
    failed_files = {str(k).replace("\\", "/") for k in rep.failures}
    if failed_clients:
        # 파일 하나만 붙잡는다(다섯 번째 써 보기: 수임처를 통째로 붙잡아 잘 읽은 파일도 '처리 전'으로 남았다).
        # 읽지 못한 파일의 앞 전표 검토 건은 그 열쇠(파일 · 줄) 그대로 둔다 — 같은 이름으로 다시 받아 덮어 넣으면 고친 칸이 그대로 이어진다.
        # 다른 파일에 같은 거래가 새로 들어왔으면 그 새 건은 뺀다(두 번 들어오지 않게 — 그 파일이 막던 겹친 거래). 고친 칸을 다른 건으로
        # 옮기지는 않는다(검토 후속: 옮기면 확정 표시 · 승인번호 · 조회 결과가 떨어지고, 고친 파일을 다시 넣을 때 두 번 들어왔다)
        rep.held_clients = sorted(failed_clients)
        rows = [r for r in rows if r.file.replace("\\", "/") not in failed_files]   # 위 '고친 칸 살리기'가 넣은 그 파일 건은 아래에서 한 번만
        if old is not None:
            held = [r for r in read_sheet_rows(old) if r.file.replace("\\", "/") in failed_files and (paths.inbox / r.file).exists()]
            plain_h = lambda r: (r.client, r.date, r.vendor, r.total, r.품명, r.업태, r.종목)
            pool = list(held)                       # 아직 짝을 찾지 않은 옛 건
            def twin_of(r):
                for h in pool:
                    if (h.tx and r.tx and h.client == r.client and h.tx == r.tx) or ((not h.tx or not r.tx) and plain_h(h) == plain_h(r)):
                        return h
                return None
            kept = []
            for r in rows:
                h = twin_of(r) if _of(r, failed_clients) else None
                if h is not None:
                    pool.remove(h)
                    rep.dup_of_held += 1
                    rep.hidden_files.add(r.file.replace("\\", "/"))   # 그 파일은 '처리함'으로 적지 않는다(건이 전표 검토에 없다 — 반박 검토)
                    continue
                kept.append(r)
            rows = kept + held
            rep.held_rows = len(held)
        try:                                       # 읽지 못한 파일의 옛 참고 행(전표확정)도 그대로
            refs += [x for x in json.loads((paths.internal / REFERENCE_FILE).read_text(encoding="utf-8")).get("rows") or []
                     if str(x.get("file") or "").replace("\\", "/") in failed_files]
        except (OSError, ValueError):
            pass
    mine = len(rows)
    if only and old is not None:                    # 다른 수임처 행은 그대로(고친 칸까지)
        rows += [r for r in read_sheet_rows(old) if not _of(r, only)
                 and (paths.inbox / r.file).exists()]   # 받은 파일이 아직 있는 행만(업로드본을 만들어 보관한 것은 뺀다)
    held_keys: set = set()
    if keep and old is not None:
        olds = {r.key: r for r in read_sheet_rows(old) if r.key in keep}
        for i, r in enumerate(rows):
            o = olds.get(r.key)
            if o is not None and (o.date, o.total) == (r.date, r.total):
                rows[i] = o
                held_keys.add(r.key)
    mem = decisions(paths)                          # 기억한 결정 — 아직 손대지 않은 같은 거래에 잇는다(파일이 바뀌었어도)
    for r in rows:
        if r.key in held_keys:
            continue
        d = (mem.get(_decision_folder(r)) or {}).get(r.tx) if r.tx else None
        if not d or r.exclude or r.memo or r.chosen != r.suggested:
            continue
        if d.get("exclude"):
            r.exclude = EXCLUDE_MARK
        if d.get("chosen"):
            r.chosen = d["chosen"]
        elif d.get("blank"):
            r.chosen = ""
        if "prev" in d:
            _carry_type(r, d.get("type") or "", "" if d.get("type") else (r.type_chosen or r.유형), d["prev"])
        elif d.get("type"):
            r.type_chosen = d["type"]
        if d.get("zero") and not r.zero:
            r.zero = d["zero"]
        if d.get("memo"):
            r.memo = d["memo"]
        rep.kept += 1
    rows.sort(key=lambda r: (r.client, r.date, r.vendor, r.row))
    rep.sheet = write_sheet(paths.sheet, rows, sheet_accounts(config_dir, _usage(paths), {r.client for r in rows}))
    if old is not None and old != paths.sheet:
        try:
            old.unlink()                           # .xls · 옛 이름으로 있던 것 — 새 전표 검토로 대신한다
        except OSError:
            pass                                   # 엑셀에서 열려 있으면 남겨 둔다(새 파일이 더 최근이라 그것을 쓴다)
    ref_path = paths.internal / REFERENCE_FILE
    if only:
        try:
            refs += [x for x in json.loads(ref_path.read_text(encoding="utf-8")).get("rows") or []
                     if x.get("client") not in only and x.get("client") not in failed_clients]
        except (OSError, ValueError):
            pass
    refs.sort(key=lambda r: (r["client"], r["date"], r["vendor"]))
    ref_path.write_text(json.dumps({"rows": refs}, ensure_ascii=False), encoding="utf-8")
    counted = [r for r in rows if not only or _of(r, only)]   # 이번에 처리한 수임처 몫만 센다
    rep.rows = mine if only else len(rows)
    rep.unresolved = sum(1 for r in counted if not r.chosen and not r.exclude)
    rep.ai_filled = sum(1 for r in counted if is_ai_basis(r.basis))
    try:                                            # 처리함 · 읽지 못함 · 겹쳐 뺀 파일 기록 — 명령(kafa-desk) · 계정표 바뀜 다시 맞추기도 같게(반박 검토)
        from kafa.screen import actions as _A
        ok_read = [f for f in read_now if str(f.relative_to(paths.inbox)) not in rep.failures
                   and str(f.relative_to(paths.inbox)).replace("\\", "/") not in rep.hidden_files]
        _A.record_processed(paths, ok_read)
        _A.record_hidden(paths, read_now, rep.hidden_files)
        _A.record_failed(paths, ok_read, {k: str(v) for k, v in rep.failures.items()})
        from datetime import datetime as _dt
        from kafa.jsonstore import load_json as _lj
        pa_path = paths.internal / "prepared_at.json"      # 수임처를 처리한 때 — 업무 비서 카드가 '그 사이 바뀜'을 안다(다섯 번째 검토 후속)
        pa = _lj(pa_path, {}) or {}
        stamp = _dt.now().isoformat(timespec="seconds")
        for f in read_now:
            rel = str(f.relative_to(paths.inbox)).replace("\\", "/")
            pa[rel.split("/")[0] if "/" in rel else Path(rel).stem] = stamp
        pa_path.write_text(json.dumps(pa, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001 — 기록을 못 해도 처리하기는 끝났다
        pass
    return rep


# ── 업로드본 만들기 ──

@dataclass
class FinishReport:
    answered: int = 0
    excluded: int = 0
    kept: int = 0                  # 확정하지 않은 추천을 그대로 올린 건(처리 이력 '추천')
    # 결과 창이 나눠 보이는 셈(두 번째 써 보기 — '고친 계정 4건'이 담당자 확정 3건 · 추천 1건을 합친 수였다). 전표 검토 행만 센다
    decided: int = 0               # 담당자가 정한(고쳤거나 확정한) 계정으로 올린 건
    reco: int = 0                  # 손대지 않은 추천 계정 그대로 올린 건
    blank: int = 0                 # 계정 없이 올린 건(비워 두고 확정 · 추천 없음)
    wehago: int = 0                # 손대지 않은, 위하고가 채운 계정 그대로 올린 건
    found: int = 0                 # 찾은 가게 · 산 것이 있는 건(업로드본 품명에는 넣지 않고 리포트에만 — 결과 창이 알린다)
    result: object = None          # PipelineResult
    copied: list = field(default_factory=list)
    archived: Path | None = None
    empty: list = field(default_factory=list)   # 거래가 0건이라 업로드본을 쓰지 않은 받은 파일 {client, period, file, skipped, dup, ref}


def _found_hook(paths: Paths, config_dir):
    """처리하기 전 — 결제대행사 건에 찾아 둔 실제 가게 · 상품(대행사 조회 결과 · 파일로 찾아 이은 것 · 수임처 답)을 붙인다.
    상품이 있으면 그 상품으로 AI에게 묻는다(host_picks.question_features). 찾은 것이 없으면 아무것도 하지 않는다."""
    import json

    from kafa.lookup.ask import link_answers
    from kafa.lookup.pg_auto import FOUND, load_results
    from kafa.lookup.pg_file import link_file_results
    results = load_results(paths.base)
    try:
        answers = json.loads((paths.internal / "client_answers.json").read_text(encoding="utf-8")).get("answers") or []
    except (OSError, ValueError):
        answers = []
    if not results and not answers:
        return None

    def hook(file_rel: str, rows) -> None:
        client = file_rel.split("/")[0]
        # 거래열쇠도 — 요청서 숨은 칸으로 되받은 답이 같은 날 같은 금액 다른 건에 붙지 않게(아홉 번째 써 보기 중간 반박 검토)
        pseudo = [{"key": f"{file_rel}#{r.raw_index}", "client": client, "date": f"{r.연도}-{r.일자}",
                   "total": str(r.합계), "vendor": r.거래처 or "", "tx": tk}
                  for r, tk in zip(rows, tx_keys(rows)) if r.raw_index is not None]
        from kafa.lookup.pg_auto import _norm_date
        day = {p["key"]: _norm_date(p["date"]) for p in pseudo}
        found = {k: rec for k, rec in results.items() if k in day and rec.get("status") == FOUND and rec.get("date") == day[k]}
        for k, rec in link_file_results(pseudo, results, config_dir=config_dir).items():
            found.setdefault(k, rec)
        for k, a in link_answers(pseudo, [x for x in answers if x.get("client") == client], config_dir=config_dir).items():
            found.setdefault(k, a)
        for r in rows:
            rec = found.get(f"{file_rel}#{r.raw_index}")
            if rec and (rec.get("product") or rec.get("merchant")):
                r.실제가맹점 = str(rec.get("merchant") or "")
                r.실제품목 = str(rec.get("product") or "")

    return hook


def _answers_from_sheet(rows: list[dict], config_dir) -> dict:
    from kafa.clients import resolve_account_text
    from kafa.config_loader import using_client
    answers, errors, problems = {}, [], []
    labels = set(_type_labels(config_dir).values())
    for r in rows:
        exclude = r["exclude"].lower() in _EXCLUDE_WORDS
        name, code = "", None
        if r["chosen"] and not exclude:
            with using_client(r.get("client")):                 # 그 수임처 계정표로 본다
                code, got = resolve_account_text(r["chosen"], config_dir)
            if code is None:
                errors.append(f"{r['sheet_row']}행 확정 계정 '{r['chosen']}': {got}")
                problems.append({"file": r["file"], "row": r["row"], "field": "chosen",
                                 "message": f"'{r['chosen']}': {got}"})
                continue
            name = got
        vat = (r.get("type_chosen") or "").strip()
        if vat and vat not in labels:
            errors.append(f"{r['sheet_row']}행 확정 유형 '{vat}': "
                          f"{'·'.join(TYPE_CHOICES)} 중에서 고르세요")
            problems.append({"file": r["file"], "row": r["row"], "field": "type_chosen",
                             "message": f"'{vat}': {'·'.join(TYPE_CHOICES)} 중에서 고르세요"})
            continue
        # 불공제 계정(접대비 …) 때문에 프로그램이 '일반'으로 바꾼 유형이 계정을 공제 계정으로 바꾼 뒤에도 남았으면 바꾸기 전 유형으로
        # (아홉 번째 써 보기 높음 — 화면을 거치지 않은 옛 전표 검토 · 엑셀에서 고친 계정). 담당자가 일반을 직접 고르면 그 칸은 TYPE_MINE(또는 빈칸).
        # 계정을 비운 건은 돌리지 않는다 — 화면도 일반 그대로다(반박 검토: 화면 일반 · 업로드본 카과). 돌릴 때도 세액 없는 카과(DED-008) ·
        # 직원 없는 곳의 복리후생비(DED-009)면 '일반' 그대로(deductibility.restore_type — 화면 restoreType 과 같은 셈)
        prev = (r.get("type_prev") or "").strip()
        if vat == "일반" and prev and prev in labels and not exclude and name and not nondeduct_account(name, config_dir):
            from kafa.config_loader import client_profile
            from kafa.rules.deductibility import restore_type
            amounts = tuple(str(x or "").replace(",", "") for x in (r.get("supply"), r.get("vat"), r.get("service"), r["total"])) \
                if str(r.get("vat") or "").strip() else None      # 세액 칸이 없는 옛 전표 검토 — 세액으로 가르지 않는다
            vat = restore_type(prev, account_code=code, amounts=amounts, profile=client_profile(r.get("client"), config_dir),
                               config_dir=config_dir)
        # 손대지 않았나 — 처리하기가 미리 채운 계정 · 유형 그대로(화면의 '확정' 표시는 finish 의 reviewed 로 따로 본다)
        untouched = (r["chosen"] == r.get("suggested", "")
                     and (not vat or vat == (r.get("type_suggested") or "").strip()))
        # [세액 0으로 올리기]를 누른 카면 건 — 업로드본에도 공급가액 = 합계 - 비과세 · 세액 0(아홉 번째 써 보기 높음)
        zero = bool(zero_amounts(r.get("zero") or "")) and no_vat_type(vat or r.get("type_suggested"), config_dir) \
            and not generated_row(r.get("gen"), "", config_dir)
        answers[(r["file"], r["row"])] = {"name": name, "exclude": exclude, "blank": not (exclude or name),
                                          "untouched": untouched, "total": r["total"], "type": vat, "zero": zero,
                                          # 담당자가 추천과 다른 유형을 골랐나 — 검토 리포트 근거에 위하고 유형과 함께 적는다(열한 번째 써 보기 낮음)
                                          "type_user": bool(vat) and vat != (r.get("type_suggested") or "").strip(),
                                          "key": f"{r['file']}#{r['row']}", "tx": r.get("tx") or ""}
    if errors:
        raise DeskError("전표 검토에서 고칠 곳이 있습니다(업로드본을 만들지 않았습니다):\n  "
                        + "\n  ".join(errors[:15])
                        + (f"\n  … 외 {len(errors) - 15}건" if len(errors) > 15 else ""),
                        problems=problems)
    return answers


def nondeduct_account(name: str, config_dir=None) -> bool:
    """매입세액 불공제를 정하는 계정인가 — 이름에 config non_deductible.by_account 의 '불공제' 말(접대비 · 인출금 · 가수금)이 들어 있나.
    화면의 nondedAcct 와 같은 기준."""
    from kafa.config_loader import load_rules
    words = (load_rules(config_dir).get("non_deductible") or {}).get("by_account") or {}
    text = str(name or "")
    return bool(text) and any(str(w) in text for w, d in words.items() if str(d).strip() in ("불공제", "불공", "0"))


def _was_type(a: dict, row) -> str:
    """담당자가 유형을 바꾼 건이면 위하고 원래 유형(받은 파일 그대로), 아니면 빈칸."""
    if a.get("type_user") and a.get("type") and (row.유형 or "").strip() and a["type"] != (row.유형 or "").strip():
        return (row.유형 or "").strip()
    return ""


def _same_amount(a: str, b) -> bool:
    try:
        return Decimal(str(a).replace(",", "")) == Decimal(str(b))
    except (InvalidOperation, ValueError):
        return False


UPLOAD_SOURCES = "upload_sources.json"   # _내부/<수임처>/_state/ — 업로드본 묶음('<이름>_upload') → 만든 원본(보관함 이름 · 처리 때 이름)


def upload_sources_path(paths, folder: str) -> Path:
    return paths.internal / folder / "_state" / UPLOAD_SOURCES


def _upload_prefix(paths, o, taken: set) -> str:
    """업로드본(과 리포트) 이름의 앞부분 — 원본 이름 앞에 수임처 이름을 붙이되, 이미 수임처로 시작하면 다시 붙이지 않는다
    ('가나상사_가나상사_11월_추가_upload.xls' — 다섯 번째 써 보기 낮음).
    그 이름의 업로드본이 그 달 폴더에 이미 있거나(다른 원본이 만든 것 — 기록이 없으면 다른 원본으로 본다) 이번에 만든 이름과 겹치면
    덮어쓰지 않고 '_2' · '_3' …을 붙인다('가나상사_11월'과 '11월'을 함께 넣음 · 다섯 번째 써 보기 검토).
    어느 원본이 만들었는지는 upload_sources.json 에 남겨 '되돌리기'가 그 원본을 찾는다."""
    from kafa.jsonstore import load_json
    client, src = o.client, Path(o.file).stem
    pre = client + "_"
    dest = paths.uploads / client / o.period
    base = src if src.startswith(pre) else pre + src
    mine = getattr(o, "archived", "") or o.file
    known = load_json(upload_sources_path(paths, client), {}) or {}

    def free(p: str) -> bool:
        if (client, o.period, p) in taken:
            return False
        group = p + "_upload"
        here = [f for f in (dest.iterdir() if dest.is_dir() else []) if f.is_file() and f.name.startswith(group)]
        if not here:
            return True
        rec = known.get(f"{o.period}/{group}") or {}
        return rec.get("archived") == mine      # 같은 원본을 다시 만든 것만 새것으로 바꾼다

    cand, n = base, 2
    while not free(cand):
        cand = f"{base}_{n}"
        n += 1
    taken.add((client, o.period, cand))
    return cand


def _note_upload_source(paths, o, prefix: str) -> None:
    from kafa.jsonstore import load_json, save_json
    p = upload_sources_path(paths, o.client)
    data = load_json(p, {}) or {}
    data[f"{o.period}/{prefix}_upload"] = {"archived": getattr(o, "archived", "") or o.file, "file": o.file}
    save_json(p, data)


def finish(base=None, *, config_dir: str | None = None, clients=None, reviewed=None, files=None) -> FinishReport:
    """업로드본 만들기. clients 가 있으면 그 수임처만 — 그 수임처의 전표 검토 행만 보고(다른 수임처의 고칠 곳에 막히지 않는다),
    그 수임처의 받은 자료만 처리 · 보관하고, 전표 검토에서 그 수임처 행만 꺼내 _반영됨 에 따로 남긴다(2026-12-14).

    reviewed: 화면에서 '확정'을 누른 행의 키("파일#행") — 주면(화면) 손대지 않고 확정도 안 한 추천은 그대로 올리되 처리 이력에
    '추천'으로 남긴다(담당자 판단으로 배우지 않게). None 이면(kafa-desk 명령) 예전처럼 전부 담당자가 정한 것으로 본다.
    확정 계정 칸을 비운 행은 어느 쪽이든 계정 없이 올라간다(다시 추천하지 않는다 — 2026-12-15 설계 점검).

    files: 받은자료 기준 '수임처/파일' — 주면 그 파일만 업로드본을 만들고 그 행만 꺼낸다(고른 달만 — 2026-12-21 사용자:
    처리할 달을 11월로 놓았는데 10월 건이 섞였다). 다른 달 파일 · 행은 받은자료 · 전표 검토에 그대로."""
    from kafa.pipeline.runner import run_pipeline

    keep = None if files is None else {str(x).replace("\\", "/") for x in files}

    def picked(r) -> bool:
        if only and not _of(r, only):
            return False
        return keep is None or str(r.file if isinstance(r, SheetRow) else r.get("file") or "") in keep

    paths = Paths(base_dir(base)).ensure()
    sheet = find_sheet(paths)
    if sheet is None:
        raise DeskError("전표 검토가 없습니다. 먼저 '처리하기'를 눌러 만들어 주세요.")
    only = set(clients) if clients else None
    rows_now = read_sheet(sheet)
    if keep is not None and not keep:
        raise DeskError("그 달 받은 자료 파일이 없습니다 — 처리할 달을 확인해 주세요(다른 달 건은 그대로 두었습니다).")
    if only or keep is not None:
        from kafa.pipeline.runner import list_inbox
        rows_now = [r for r in rows_now if picked(r)]
        if not list_inbox(paths.inbox, paths.internal, only, keep):
            # 받은 파일이 없는데 전표 검토에 행이 있으면(이름이 폴더와 다르거나 파일을 옮겼다) — 행을 꺼내지 않고 멈춘다
            raise DeskError(f"{', '.join(sorted(only)) + ' 의 ' if only else '그 달 '}받은 자료 파일이 없습니다. '자료 넣기'에서 파일을 넣고 '처리하기'를 눌러 주세요."
                            + ((" (전표 검토의 그 수임처 건은 그대로 두었습니다.)" if only else " (전표 검토의 그 달 건은 그대로 두었습니다.)")
                               if rows_now else ""))
    remember_decisions(paths, read_sheet(sheet))     # 업로드본 직전의 결정도 거래로 기억(고른 달만 만들 때도 — 반박 검토)
    mem = decisions(paths)
    answers = _answers_from_sheet(rows_now, config_dir)
    seen = None if reviewed is None else {str(k) for k in reviewed}
    rep = FinishReport(answered=sum(1 for a in answers.values() if a["name"]),
                       excluded=sum(1 for a in answers.values() if a["exclude"]))

    from kafa.config_loader import desk_marks, status_settings
    _, desk_status = status_settings(config_dir)
    kept_status, blank_status = desk_marks(config_dir)

    # 같은 거래가 다른 파일 몫으로 올라갈 때도 담당자가 정한 것(올리지 않음 · 계정)을 쓴다 — 거래열쇠로(반박 검토: 읽지 못한 · 지운 파일의
    # 건에 고른 '올리지 않음'이 겹친 파일 몫으로 무시되고 올라갔다). 한 답은 한 번만 쓴다
    # 대신 쓰는 답은 그 줄의 파일이 이번에 읽히지 않는 것(지웠거나 · 읽지 못함)만 — 읽히는 파일의 답은 제 줄에만(반박 검토: 위하고 중복전표 ·
    # 전표확정 · 중복으로 빠질 줄이 먼저 답을 가져가 정작 그 줄은 답 없이 올라갔다)
    folder_of = lambda f: str(f).replace("\\", "/").split("/")[0] if "/" in str(f).replace("\\", "/") else Path(str(f)).stem
    from kafa.config_loader import load_rules, reference_statuses
    no_take = set(load_rules(config_dir).get("skip_status") or []) | set(reference_statuses(config_dir))
    from kafa.pipeline.runner import list_inbox
    live = {str(p.relative_to(paths.inbox)).replace("\\", "/") for p in list_inbox(paths.inbox, paths.internal, None, None)}
    try:
        from kafa.jsonstore import load_json
        live -= set(load_json(paths.internal / "failed_files.json", {}) or {})
    except Exception:  # noqa: BLE001
        pass
    by_tx: dict[tuple, list] = {}
    for (f, _r), a in answers.items():
        if a.get("tx") and str(f).replace("\\", "/") not in live:
            by_tx.setdefault((folder_of(f), a["tx"]), []).append(a)
    used_ans: set = set()
    found_hook = _found_hook(paths, config_dir)     # 찾은 실제 가게 — 리포트가 '실제 가맹점을 알 수 없습니다'로 남기지 않게(다섯 번째 써 보기 중간)

    def hook(file_rel, rows):
        if found_hook is not None:
            found_hook(file_rel, rows)
            rep.found += sum(1 for r in rows if (r.실제가맹점 or r.실제품목))
        keys_now = tx_keys(rows)
        for i, row in enumerate(rows):
            tk = keys_now[i]
            a = answers.get((file_rel, row.raw_index))
            if a is not None and a.get("tx") and a["tx"] not in (tk, tx_key(row)):   # 예전 열쇠(순번 없음)도 받는다
                raise DeskError(f"{file_rel}: 전표 검토와 파일 내용이 다릅니다(파일이 바뀐 것 같습니다). "
                                "'처리하기'를 다시 눌러 전표 검토를 새로 만들어 주세요.")   # 줄 번호가 같아도 다른 거래면 붙이지 않는다(반박 검토)
            if a is not None and a["key"] in used_ans:
                a = None
            if a is None and (row.전표상태 or "").strip() not in no_take:
                cands = [x for x in by_tx.get((folder_of(file_rel), tk)) or [] if x["key"] not in used_ans]
                a = cands[0] if cands else None
            if a is None:
                # 전표 검토에 답이 없는 줄 — 같은 거래를 담당자가 '올리지 않음'으로 정해 둔 적이 있으면 그대로 뺀다
                # (지운 · 다시 받은 · 나눈 파일의 건, 위하고가 계정을 채워 검토 줄이 아닌 같은 거래 — 반박 검토)
                d = (mem.get(folder_of(file_rel)) or {}).get(tk)
                if d and d.get("exclude") and (row.전표상태 or "").strip() not in no_take:
                    rows[i] = replace(row, 전표상태=EXCLUDED_STATUS)
                continue
            used_ans.add(a["key"])
            if a["total"] and not _same_amount(a["total"], row.합계):
                raise DeskError(f"{file_rel}: 전표 검토와 파일 내용이 다릅니다(파일이 바뀐 것 같습니다). "
                                "'처리하기'를 다시 눌러 전표 검토를 새로 만들어 주세요.")
            if a["exclude"]:
                rows[i] = replace(row, 전표상태=EXCLUDED_STATUS)
                continue
            if a["blank"]:
                # 담당자가 확정 계정을 비웠다 — 계정 없이 올린다(위하고가 채운 계정도 비운다). 업로드본 만들기 때 다시 추천하지 않는다.
                rows[i] = replace(row, 차변계정="", 전표상태=blank_status, 유형=a.get("type") or row.유형, 원래유형=_was_type(a, row))
            elif seen is not None and a["untouched"] and a["key"] not in seen:
                # 손대지도 확정하지도 않았다 — 보인 그대로 올리되(2026-12-06 결정) 담당자 판단으로 치지 않는다.
                # 위하고가 이미 채운 행은 그대로 둔다(처리 이력 '위하고'). 프로그램이 채운 계정은 '추천'으로 남는다.
                if (row.차변계정 or "").strip():
                    rows[i] = replace(row, 차변계정=a["name"], 유형=a.get("type") or row.유형, 원래유형=_was_type(a, row))   # 전표상태 그대로
                else:
                    rows[i] = replace(row, 차변계정=a["name"], 전표상태=kept_status,
                                      유형=a.get("type") or row.유형, 원래유형=_was_type(a, row))
                    rep.kept += 1
            else:
                # 담당자가 정한 행 표시(전표상태) — 처리 이력의 확정출처 '담당자'가 되어 다음 달
                # 같은 가맹점의 계정·유형을 정하는 데 쓰인다. 확정 유형이 있으면 그 유형으로.
                rows[i] = replace(row, 차변계정=a["name"], 전표상태=desk_status,
                                  유형=a.get("type") or row.유형, 원래유형=_was_type(a, row))
            if a.get("zero"):
                # 담당자가 [세액 0으로 올리기]를 누른 카면 건 — 원본 세액 대신 0(공급가액 = 합계 - 비과세)
                try:
                    rows[i] = replace(rows[i], 공급가액=Decimal(str(rows[i].합계)) - Decimal(str(rows[i].비과세 or 0)), 세액=Decimal(0))
                except (InvalidOperation, ValueError):
                    pass
            if not (rows[i].차변계정 or "").strip():
                rep.blank += 1
            elif seen is not None and a["untouched"] and a["key"] not in seen:
                if (row.차변계정 or "").strip():
                    rep.wehago += 1
                else:
                    rep.reco += 1
            else:
                rep.decided += 1

    rep.result = run_pipeline(paths.inbox, paths.internal, row_hook=hook, config_dir=config_dir, clients=only, files=keep)
    taken: set = set()                             # 이번에 만든 업로드본 이름(달마다) — 서로 덮어쓰지 않게
    for o in rep.result.outcomes:
        src = paths.internal / o.client / o.period
        dest = paths.uploads / o.client / o.period
        own = Path(o.file).stem
        stem = own + "_upload"
        outs = [f for f in sorted(src.glob(stem + "*"))
                if f.suffix.lower() == ".xls" or f.name.endswith(("_review.txt", "_review.csv", "_대사.txt"))]
        if not outs:
            continue
        if not o.written:
            # 거래가 0건(모두 다른 파일 · 앞 업로드본과 같음) — 머리줄만 있는 업로드본을 내놓지 않는다(열한 번째 써 보기 중간:
            # 빈 파일까지 '11월분 2개 — 모두 올리세요'라 했다). 받은 파일은 예전처럼 보관함으로 옮겨졌다
            # dup · ref: 뺀 건 중 겹친 건 · 전표확정 참고 건 — 나머지는 올리지 않음(담당자) · 위하고 중복전표(열한 번째 중간 반박 검토:
            # 모두 '올리지 않음'으로 뺀 파일을 '모두 다른 파일과 같아'라 했다)
            rep.empty.append({"client": o.client, "period": o.period, "file": Path(str(o.file)).name, "skipped": int(o.skipped or 0),
                              "dup": int(getattr(o, "dup", 0) or 0), "ref": int(getattr(o, "ref", 0) or 0)})
            continue
        # 업로드본 이름 앞에 수임처 — 위하고 올리기 창에서 파일 이름만 보여도 어느 수임처 것인지(2026-12-16 사용성 점검 6차).
        # 이미 수임처 이름으로 시작하면 다시 붙이지 않고, 다른 원본의 업로드본과 이름이 겹치면 '_2'(덮어쓰지 않는다 — _upload_prefix)
        prefix = _upload_prefix(paths, o, taken)
        dest.mkdir(parents=True, exist_ok=True)
        built = []
        for f in outs:
            name = prefix + f.name[len(own):]
            if not f.name.startswith(o.client + "_") and (dest / f.name).is_file() and f.name != name:
                (dest / f.name).unlink()      # 이름을 바꾸기 전(수임처를 붙이기 전)에 만든 같은 업로드본 — 예전처럼 새것으로 바뀐다(둘이 남지 않게).
                                              # 수임처 이름으로 시작하는 파일은 새 이름일 수 있어 건드리지 않는다
            shutil.copy2(f, dest / name)
            rep.copied.append(dest / name)
            if name.lower().endswith(".xls"):
                built.append(name)
        _note_upload_source(paths, o, prefix)
        # kafa 가 만든 때 — '올렸음' 표시 뒤에 다시 만든 파일인지를 파일 시각이 아니라 이 기록으로 본다(엑셀이 다시 저장해도 그대로)
        from kafa.progress import note_file_builds
        note_file_builds(paths.internal, o.client, o.period, built)
    if rep.result.ok:
        done = paths.sheets / DONE
        done.mkdir(exist_ok=True)
        partial = bool(only) or keep is not None
        full = read_sheet_rows(sheet) if partial else []
        rest = [r for r in full if not picked(r)] if partial else []
        if not rest:                               # 전부(또는 남은 수임처가 없다) — 전표 검토를 통째로 _반영됨 으로
            rep.archived = done / f"전표검토_{_stamp()}{sheet.suffix}"
            try:
                shutil.move(str(sheet), str(rep.archived))
            except PermissionError:
                rep.archived = None                # 엑셀에서 열려 있다 — 다음 '처리하기' 가 새로 만든다
        else:                                      # 이 수임처 행만 꺼내 따로 남기고, 다른 수임처 행은 전표 검토에 그대로
            usage = _usage(paths)
            gone = [r for r in full if picked(r)]
            tag = "_".join(sorted(only))[:40] if only else "고른달"
            rep.archived = write_sheet(done / f"전표검토_{_stamp()}_{tag}.xlsx", gone,
                                       sheet_accounts(config_dir, usage, {r.client for r in gone}))
            try:
                write_sheet(paths.sheet, rest, sheet_accounts(config_dir, usage, {r.client for r in rest}))
            except DeskError:
                rep.archived = None                # 엑셀에서 열려 있다 — 다음 '처리하기'가 받은 파일로 다시 만든다(보관한 파일 행은 빠진다)
            if sheet != paths.sheet:
                try:
                    sheet.unlink()                 # 옛 .xls — 새 전표 검토로 대신한다
                except OSError:
                    pass
    return rep


# ── 처음 한 번: 폴더·실행 아이콘 ──



def setup(base=None, *, import_db=None, import_clients=None, python: str | None = None,
          force: bool = False, shortcut: bool | None = None) -> list[str]:
    """폴더를 만들고, 아드님 PC 의 처리 이력·수임처 속성을 옮기고, 바탕화면 'kafa 세무' 아이콘을 만든다.

    shortcut: None 이면 Windows 에서만 만든다(실행은 kafa-app — 배치 파일 없음).
    """
    from kafa.config_loader import load_clients, local_clients_path
    from kafa.store.db import VoucherStore

    paths = Paths(base_dir(base)).ensure()
    notes = [f"폴더: {paths.base}"]
    db = paths.internal / "kafa.db"
    if import_db:
        src = Path(import_db).expanduser()
        if not src.exists():
            raise DeskError(f"처리 이력 파일이 없습니다: {src}")
        if db.exists() and not force:
            notes.append("처리 이력: 이미 있어 그대로 둡니다(--force 로 덮어쓰기)")
        else:
            shutil.copy2(src, db)
            notes.append("처리 이력: 옮겼습니다")
    if import_clients:
        src = Path(import_clients).expanduser()
        if not src.exists():
            raise DeskError(f"수임처 속성 파일이 없습니다: {src}")
        dest = local_clients_path()
        if dest.exists() and not force:
            notes.append("수임처 속성: 이미 있어 그대로 둡니다(--force 로 덮어쓰기)")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            load_clients.cache_clear()
            notes.append(f"수임처 속성: 옮겼습니다 → {dest}")
    if db.exists():
        store = VoucherStore(db)
        try:
            clients = store.clients()
        finally:
            store.close()
        for cid in clients:
            (paths.inbox / cid).mkdir(exist_ok=True)
        notes.append(f"받은자료 폴더: 수임처 {len(clients)}곳")
    # 배치 파일은 만들지 않는다 — 모든 일은 프로그램(kafa-app) 화면 안에서 한다(decisions 2026-12-04).
    if shortcut is None:
        shortcut = sys.platform.startswith("win")
    if shortcut:
        notes.append(_make_shortcut_note(base))
    notes.append("실행: 바탕화면 'kafa 세무' 아이콘. 자료 넣기 · 처리하기 · 전표 검토 · 업로드본을 모두 그 화면에서 합니다")
    return notes


def _make_shortcut_note(base) -> str:
    """바탕화면 아이콘을 만들고 한 줄로 알린다. 못 만들어도 setup 은 계속한다."""
    from kafa.app import make_shortcut
    try:
        return f"바탕화면 아이콘: {make_shortcut(base)}"
    except (SystemExit, OSError, RuntimeError) as e:        # RuntimeError: kafa.app.ShortcutError
        return f"바탕화면 아이콘: 못 만들었습니다({e}) — python -m kafa.app --make-shortcut 으로 다시"
