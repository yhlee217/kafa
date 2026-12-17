"""위하고 반영 0단계 시험 — 신용카드 화면 그림 표(RealGridJS)의 한 칸을 읽고 · 바꿔 보고 · 되돌린다(2026-12-17 사용자:
"첫번째 줄의 확정 유형을 읽고 카과, 일반, 카면 등 값이 있으면 그걸 다른 값으로 바꾸는 작업 … 제대로 변경이 가능한지 부터 확인").

콘솔 통로(kafa/fetch/console.py)의 요청 'grid_try' 로 돈다 — 위하고 창에서:
- read: 그 줄 · 칸의 지금 값(글자 · 저장 값) · 고를 수 있는 값 · 고칠 수 있는 칸인지 · 그 줄 상태 · 그 줄의 다른 칸 지문(값은 돌려주지 않는다)
- set: 표 부품으로 값을 바로 넣는다(dataProvider.setValue — 사람이 치는 길과 다를 수 있어 둘 다 시험)
사람처럼 치는 길은 통로의 'cell'(커서 옮기기 + 치기 + Tab)을 쓴다.

돌려주는 값은 유형 낱말(카과 · 일반 …)과 짧은 코드뿐 — 그 밖의 값이 오면 가린다(엉뚱한 칸을 골라도 값이 새지 않게).
저장 · 전송은 누르지 않는다(통로가 막는다).
"""
from __future__ import annotations

import time

_LAST: dict = {}          # (줄, 칸) → 마지막으로 읽은 그 줄의 칸 지문 — 통로 프로세스 안에만(밖으로 내보내지 않는다)

TRY_JS = r"""(arg) => {
  const norm = (t) => String(t == null ? '' : t).replace(/\s+/g, '').toLowerCase();
  let g = null;
  for (const ns of [window.Grids, window.RealGridJS, window.RealGrid]) {
    try { const a = ns && ns.getActiveGrid && ns.getActiveGrid(); if (a) { g = a; break; } } catch (e) {}
  }
  if (!g) return {error: 'no-grid'};
  const flat = [];
  const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) flat.push(c); } };
  try { walk(g.getColumns()); } catch (e) { return {error: 'no-columns'}; }
  const label = (c) => { const h = c.header; return h && typeof h === 'object' ? (h.text || '') : (h || ''); };
  const want = norm(arg.col);
  const hit = (c) => [label(c), c.fieldName, c.name].some((x) => norm(x) === want);
  const c = flat.find((x) => hit(x) && x.visible !== false) || flat.find(hit);
  const heads = flat.filter((x) => x.visible !== false).map((x) => label(x) || x.fieldName || x.name).filter(Boolean);
  if (!c) return {error: 'no-column', columns: heads.slice(0, 40)};
  let dp = null;
  try { dp = g.getDataSource(); } catch (e) {}
  if (!dp) return {error: 'no-datasource', columns: heads.slice(0, 40)};
  let n = -1;
  try { n = dp.getRowCount(); } catch (e) {}
  const i = Number(arg.row) - 1;
  if (!(i >= 0) || (n >= 0 && i >= n)) return {error: 'no-row', rows: n};
  let dr = i;
  try { if (g.getDataRow) { const d = g.getDataRow(i); if (d >= 0) dr = d; } } catch (e) {}
  const field = c.fieldName || c.name;
  const ed = c.editor || {};
  const arr = (x) => Array.isArray(x) ? x.map((v) => String(v == null ? '' : v)) : [];
  const values = arr(c.values).length ? arr(c.values) : arr(ed.values);
  const labels = arr(c.labels).length ? arr(c.labels) : arr(ed.labels);
  const shown = (raw) => { const k = values.indexOf(String(raw == null ? '' : raw)); return k >= 0 && labels[k] ? labels[k] : String(raw == null ? '' : raw); };
  // 그 줄의 칸들 — 값 대신 짧은 지문(글자로만)만: 고친 뒤 다른 칸이 바뀌지 않았는지 보려고
  const fp = (v) => { let h = 5381; const s = String(v == null ? '' : v); for (let k = 0; k < s.length; k++) h = ((h << 5) + h + s.charCodeAt(k)) | 0;
                      return (h >>> 0).toString(16).replace(/[0-9]/g, (d) => 'ghijklmnop'[d]); };
  const prints = () => { const out = {}; let fs = [];
    try { fs = (dp.getFields ? dp.getFields() : []).map((f) => f.fieldName || f.orgFieldName || f); } catch (e) {}
    if (!fs.length) fs = flat.map((x) => x.fieldName).filter(Boolean);
    for (const f of fs.slice(0, 80)) { try { out[String(f)] = fp(dp.getValue(dr, f)); } catch (e) {} }
    return out; };
  const state = () => { try { return dp.getRowState ? String(dp.getRowState(dr)) : null; } catch (e) { return null; } };
  const read = () => { let raw = null; try { raw = dp.getValue(dr, field); } catch (e) {} return raw; };
  const before = read();
  const res = {ok: true, row: i + 1, rows: n, field: String(field), col: label(c) || field, columns: heads.slice(0, 40),
               editable: !(c.editable === false || c.readOnly === true || ed.readOnly === true),
               editor: String(ed.type || ed.editorType || (c.lookupDisplay ? 'lookup' : '') || ''),
               labels: {before: shown(before), raw_before: String(before == null ? '' : before), options: labels.length ? labels : values},
               prints_before: prints(), state_before: state()};
  if (arg.op === 'set') {
    let to = String(arg.to_raw == null ? '' : arg.to_raw);
    const k = labels.indexOf(String(arg.to_label || ''));
    if (!to) to = k >= 0 ? values[k] : String(arg.to_label || '');
    try { g.commit && g.commit(true); } catch (e) {}
    let how = '';
    try { dp.setValue(dr, field, to); how = 'dataProvider.setValue'; }
    catch (e) { try { g.setValue(i, field, to); how = 'gridView.setValue'; } catch (e2) { res.ok = false; res.error = 'set-failed'; } }
    res.how = how;
  }
  const after = read();
  res.labels.after = shown(after);
  res.labels.raw_after = String(after == null ? '' : after);
  res.prints_after = prints();
  res.state_after = state();
  return res;
}"""


def run(pg, req: dict, cfg: dict | None = None) -> dict:
    """그 탭의 그림 표에서 줄 · 칸을 읽거나(op=read) 표 부품으로 바꾼다(op=set). 지금 쓰는 표에 그 칸이 없으면 표 그릇을 눌러 찾는다(cell 과 같다)."""
    from kafa.fetch.basics_script import _grid, settings
    from kafa.fetch.console import _hit_at
    from kafa.fetch.inspect import _frames_of
    cfg = cfg if cfg is not None else settings()
    arg = {"op": "set" if req.get("op") == "set" else "read", "row": req.get("row") or 1, "col": str(req.get("col") or "").strip(),
           "to_label": str(req.get("to_label") or ""), "to_raw": req.get("to_raw")}
    if not arg["col"]:
        return {"ok": False, "error": "칸 이름(--col)을 주세요."}

    def attempt(op):
        last = None
        for fr in _frames_of(pg):
            try:
                r = fr.evaluate(TRY_JS, {**arg, "op": op})
            except Exception:  # noqa: BLE001 — 다른 출처 프레임 · 로딩 중
                continue
            if isinstance(r, dict) and r.get("ok") is not None and r.get("error") is None:
                return r
            if isinstance(r, dict) and (last is None or r.get("error") != "no-grid"):
                last = r
        return last or {"error": "no-grid"}

    res = attempt("read")                                    # 먼저 읽기만 — 표를 찾은 뒤에만 바꾼다
    if res.get("error") in ("no-grid", "no-column"):
        _gp, rects = _grid(pg, "rects", containers=[str(x) for x in (cfg.get("grid_containers") or [])])
        for rect in rects or []:
            x, y = rect["x"] + min(rect["w"] * 0.25, 160), rect["y"] + float(cfg.get("grid_first_row_offset", 45))
            if _hit_at(pg, x, y):
                continue                                     # 사람만 누르는 버튼 자리는 누르지 않는다
            pg.mouse.click(x, y)
            time.sleep(0.3)
            res = attempt("read")
            if res.get("error") not in ("no-grid", "no-column"):
                break
    if res.get("error"):
        return {"ok": False, "error": res["error"], "columns": res.get("columns") or [], "rows": res.get("rows")}
    if arg["op"] == "set":
        res = attempt("set")
        if res.get("error"):
            return {"ok": False, "error": res["error"]}
    key = (arg["row"], arg["col"])
    res["prints_prev"] = _LAST.get(key)                       # 앞 요청(사람처럼 치기 전 읽기)의 지문 — 사이에 다른 칸이 바뀌었는지
    _LAST[key] = res.get("prints_after") or {}
    return {"ok": bool(res.get("ok")), **{k: v for k, v in res.items() if k != "ok"}}


def type_words(config_dir: str | None = None) -> set[str]:
    """그대로 보여도 되는 유형 낱말 — rules.yaml vat_type_codes 의 이름 · 번호와 type_entry_codes."""
    from kafa.config_loader import load_rules
    r = load_rules(config_dir)
    out = {str(k) for k in (r.get("vat_type_codes") or {})} | {str(v) for v in (r.get("vat_type_codes") or {}).values()}
    for k, v in (r.get("type_entry_codes") or {}).items():
        out |= {str(k), str(v)}
    return out


def settings(config_dir: str | None = None) -> dict:
    """config/fetch/wehago_fix.yaml 의 try_type."""
    from pathlib import Path

    import yaml

    from kafa.config_loader import _DEFAULT_CONFIG_DIR
    p = (Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR) / "fetch" / "wehago_fix.yaml"
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except OSError:
        data = {}
    t = data.get("try_type") or {}
    return {"column": str(t.get("column") or "유형"), "swap": {str(k): str(v) for k, v in (t.get("swap") or {}).items()},
            "type_as": "label" if t.get("type_as") == "label" else "code",
            "commit_keys": [str(k) for k in (t.get("commit_keys") or ["Tab"])], "settle": float(t.get("settle_seconds", 1.0))}


def pick_target(before: str, options: list[str], swap: dict) -> str:
    """바꿔 볼 값 — swap 에 있으면 그것, 없으면 고를 수 있는 값 중 지금과 다른 첫 값. 모르면 ''."""
    if before in swap and swap[before] != before:
        return swap[before]
    return next((o for o in options if o and o != before), "")


def safe_labels(res: dict, vocab: set[str]) -> dict:
    """돌려줄 값 정리 — 유형 낱말(vocab) · 3자리 이하 코드만 그대로, 그 밖은 첫 글자만(엉뚱한 칸을 골라도 값이 새지 않게)."""
    def one(v):
        s = str(v or "")
        if not s or s in vocab or (s.isdigit() and len(s) <= 3):
            return s
        return s[:1] + "*" * min(len(s) - 1, 6)
    lab = dict(res.get("labels") or {})
    for k in ("before", "raw_before", "after", "raw_after"):
        if k in lab:
            lab[k] = one(lab[k])
    lab["options"] = [one(x) for x in (lab.get("options") or [])][:30]
    out = {**res, "labels": lab}
    pb, pa, pp = res.get("prints_before") or {}, res.get("prints_after") or {}, res.get("prints_prev")
    for k in ("prints_before", "prints_after", "prints_prev"):
        out.pop(k, None)
    field = str(res.get("field") or "")

    def diff(a, b):
        return sorted(f for f in set(a) | set(b) if f != field and a.get(f) != b.get(f))
    # 바꾼 칸 말고 달라진 칸(칸 이름만 — 값은 없다). 이번 요청 안(표 기능으로 바꿈) · 앞 읽기 이후(사람처럼 친 뒤)
    out["changed"] = {"columns": diff(pb, pa)}
    if pp is not None:
        out["changed_since_last"] = {"columns": diff(pp, pa)}
    out["fields_checked"] = len(pb)
    return out
