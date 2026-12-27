"""처리 전에 Claude 에게 물을 것을 정리한다 — 질문지(<결과폴더>/_ai/questions.json).

inbox 의 파일을 **처리와 똑같이 준비해서**(이력·시드·기존 답·유형 추천까지) 분류만 해 보고,
그래도 계정이 안 정해지는 행의 비-PII 특징만 모은다. 파일은 옮기지 않고 업로드본도 쓰지
않는다(중복 가드도 기록하지 않는다 — flush 하지 않으므로).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PrepareResult:
    files: int = 0
    questions: object = None             # host_picks.QuestionSet
    path: Path | None = None          # 질문지
    merged: object = None                # host_picks.MergeResult(새 답지를 먼저 합쳤으면)
    failures: dict[str, str] = field(default_factory=dict)
    own: int = 0                         # 이번에 처리한 파일에서 나온 물을 것(수임처 하나 처리 — 다른 수임처의 남은 질문은 빼고)

    @property
    def new(self) -> int:
        return len(self.questions.questions) if self.questions is not None else 0


def prepare_questions(inbox, output_dir, *, client_type: str | None = None,
                      config_dir: str | None = None, on_file=None, row_hook=None, clients=None) -> PrepareResult:
    """on_file(파일 상대경로, FileContext, 분류 결과) — 같은 분류로 다른 것(아버님 전표 검토)도 만들 때.
    row_hook(파일 상대경로, 행들) — 분류 전에 행을 고친다(찾은 실제 상품 붙이기 등, runner.file_context)."""
    from kafa.cli import classify_rows
    from kafa.config_loader import reset_active_client, set_active_client
    from kafa.pipeline.runner import file_context, list_inbox, load_office_prior, resolve_client
    from kafa.recommend.host_picks import (
        QuestionSet,
        account_catalog,
        clean_note,
        client_scope,
        known_names,
        load_picks,
        people_of,
        merge_answers,
        write_questions,
    )
    from kafa.store.db import VoucherStore

    inbox = Path(inbox)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = PrepareResult(merged=merge_answers(out_dir, config_dir=config_dir))
    picks = load_picks(out_dir)
    qs = QuestionSet()
    files = list_inbox(inbox, out_dir, clients)          # clients 가 있으면 그 수임처만(수임처 하나씩 처리)
    res.files = len(files)
    db = VoucherStore(out_dir / "kafa.db")
    try:
        prior = load_office_prior(db, config_dir=config_dir)
        wide: list = []

        def wide_names() -> set:               # 처음 지시를 만날 때 한 번만 모은다
            if not wide:
                wide.append(known_names(db=db, config_dir=config_dir))
            return wide[0]
        guards: dict = {}       # 수임처마다 하나 — 앞 파일에서 본 전표는 뒤 파일에서 '중복'(저장은 하지 않는다)
        for f in files:
            token = set_active_client(resolve_client(inbox, f))     # 그 수임처 계정표로
            try:
                ctx = file_context(f, inbox, out_dir, db, picks, prior=prior,
                                   client_type=client_type, row_hook=row_hook, config_dir=config_dir)
                ctx.dup = guards.setdefault(ctx.client, ctx.dup)
                classified, _ = classify_rows(
                    ctx.rows, client_type=ctx.ctype, seed=ctx.seed,
                    recommender=ctx.recommender, dup=ctx.dup, profile=ctx.profile,
                    type_index=ctx.type_index, config_dir=config_dir)
                prompt = str((ctx.profile or {}).get("prompt") or "").strip()
                names = known_names(ctx.client, db=db, rows=ctx.rows, config_dir=config_dir)   # 가릴 상호(이 PC 안에서만)
                qs.add(classified, picks, config_dir=config_dir,
                       scope=client_scope(ctx.client, prompt) if prompt else None,
                       note=clean_note(prompt, ctx.client, names=names | wide_names(), people=people_of(ctx.client),
                                       config_dir=config_dir) if prompt else "", names=names,   # 질문지로 가는 지시도 대표 → '(대표)'(검토 후속).
                       # 지시는 모든 수임처의 거래처 · 대표 이름으로 가린다(네 번째 써 보기 중간 — 다른 수임처 거래처 이름이 그대로 갔다)
                       file_rel=f.relative_to(inbox).as_posix())
                if on_file is not None:
                    on_file(f.relative_to(inbox).as_posix(), ctx, classified)
            except Exception as e:  # noqa: BLE001 — 파일별 격리(처리 단계에서 다시 걸린다)
                res.failures[str(f.relative_to(inbox))] = f"{type(e).__name__}: {e}"
            finally:
                reset_active_client(token)
        usage = db.account_usage()
    finally:
        db.close()
    res.own = len(qs.questions)
    if clients or res.failures:  # 수임처 하나만 처리 · 읽지 못한 파일이 있음 — 아직 답을 받지 않은 앞 질문은 남긴다(답이 버려지지 않게,
                                 # 네 번째 써 보기: 전표 검토는 그대로인데 그 수임처 질문이 사라졌다)
        import json

        from kafa.recommend.host_picks import QUESTIONS, ai_dir
        try:
            old = json.loads((ai_dir(out_dir) / QUESTIONS).read_text(encoding="utf-8")).get("questions") or []
        except (OSError, ValueError):
            old = []
        picks_now = load_picks(out_dir)
        from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS, known_names, sent_features
        names = known_names(config_dir=config_dir)
        # 이번에 다시 분류한 파일의 건만 걸린 앞 질문은 버린다 — 그 건은 이번 질문(있으면)으로 다시 물었다. AI 지시를 저장한 뒤 처리하면
        # 지시가 붙은 질문(…@범위)과 앞의 일반 질문이 같은 건을 가리켜 두 번 물었다(열한 번째 써 보기 중간)
        try:
            old_rows = json.loads((Path(out_dir) / KEY_DIR / QUESTION_ROWS).read_text(encoding="utf-8"))
            old_rows = old_rows if isinstance(old_rows, dict) else {}
        except (OSError, ValueError):
            old_rows = {}
        redone = {f.relative_to(inbox).as_posix() for f in files} - set(res.failures)

        def stale(qid: str) -> bool:
            keys = [str(k) for k in old_rows.get(qid) or []]
            return bool(keys) and all(k.rsplit("#", 1)[0] in redone for k in keys)
        for q in old:
            qid = q.get("id") if isinstance(q, dict) else None
            if qid and qid not in qs.questions and qid not in picks_now and not stale(qid):
                q = sent_features(q, names)                # 예전 질문도 지금 기준으로 다시 가린다(번호는 보내기 직전에 또)
                if q.get("note"):
                    q["note"] = clean_note(q["note"], names=names, config_dir=config_dir)
                qs.questions[qid] = q
    res.questions = qs
    res.path = write_questions(out_dir, qs.questions,
                               account_catalog(usage, config_dir=config_dir))
    _write_question_rows(out_dir, qs)
    return res


def _write_question_rows(out_dir, qs) -> None:
    """질문마다 걸린 전표 검토 건 키 — 홈이 담당자가 이미 고른 건을 '물을 것'에서 빼고 센다(세 번째 써 보기 중간).
    이 PC 안(_내부/_ai)에만 — 질문 파일(보내는 것)에는 넣지 않는다. 남겨 둔 앞 질문은 앞 기록의 키를 잇는다."""
    import json

    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    path = Path(out_dir) / KEY_DIR / QUESTION_ROWS     # _ai 밖 — Cowork 에 연결하는 _ai 폴더에 수임처 · 파일 이름이 든 키를 두지 않는다(검토 후속 · 보안 제0원칙)
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        old = old if isinstance(old, dict) else {}
    except (OSError, ValueError):
        old = {}
    try:                                                 # 예전 자리(_ai 안)에 남은 것은 지운다
        from kafa.recommend.host_picks import ai_dir
        (ai_dir(out_dir) / QUESTION_ROWS).unlink(missing_ok=True)
    except OSError:
        pass
    keep = {qid: list(qs.rows_of.get(qid) or old.get(qid) or []) for qid in qs.questions}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
