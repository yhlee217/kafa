"""위하고 반영 0단계 시험 — 신용카드 화면 그림 표(RealGridJS)의 유형 칸 하나를 읽고 · 바꿔 보고 · 되돌린다(2026-12-17 사용자:
"첫번째 줄의 확정 유형을 읽고 카과, 일반, 카면 등 값이 있으면 그걸 다른 값으로 바꾸는 작업 … 제대로 변경이 가능한지 부터 확인").

콘솔 통로(kafa/fetch/console.py)의 요청 'grid_try' 로 위하고 창이 있는 프로세스 안에서 돈다 — **판단은 모두 여기서(가리기 전 값으로)**,
밖(명령 · Claude)에는 가린 보고만 돌려준다(검토 후속: 가린 글자를 실제 칸에 쓰지 않게).
- read: 그 줄 · 칸의 지금 값 · 고를 수 있는 값 · 고칠 수 있는 칸인지 · 줄 상태
- try: 읽기 → 유형 칸인지 확인(고를 수 있는 값이 유형 낱말 · 고칠 수 있는 칸) → 바꿀 값 → 바꾸기(사람처럼: 칸 열고 번호 + Tab ·
  표 기능: dataProvider.setValue) → 다시 읽어 확인 → 이 PC 기록(_내부/collect_debug)
- back: 마지막 시험을 되돌린다 — 그 줄이 같은 거래(다른 칸 지문)이고 지금 값이 시험 뒤 값일 때만
저장 · 전송은 누르지 않는다(통로가 막는다).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

TRY_LOG = "0단계_유형시험.jsonl"          # _내부/collect_debug/ — 이 PC 에만(되돌리기에 쓰는 원래 값 포함)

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
  const heads = flat.filter((x) => x.visible !== false).map((x) => label(x) || x.fieldName || x.name).filter(Boolean);
  const seen = flat.filter((x) => hit(x) && x.visible !== false);
  if (seen.length > 1) return {error: 'many-columns', columns: heads.slice(0, 40)};    // 같은 이름 칸이 둘이면 고르지 않는다
  const c = seen[0];
  if (!c) return {error: 'no-column', columns: heads.slice(0, 40)};
  let dp = null;
  try { dp = g.getDataSource(); } catch (e) {}
  if (!dp) return {error: 'no-datasource', columns: heads.slice(0, 40)};
  let items = -1;
  try { items = g.getItemCount ? g.getItemCount() : dp.getRowCount(); } catch (e) {}
  const i = Number(arg.row) - 1;
  if (!(i >= 0) || (items >= 0 && i >= items)) return {error: 'no-row', rows: items};
  let dr = i;
  if (g.getDataRow) { try { dr = g.getDataRow(i); } catch (e) { dr = -1; } }
  if (!(dr >= 0)) return {error: 'not-data-row', rows: items};                           // 묶음 머리 · 합계 줄은 건드리지 않는다
  const field = c.fieldName || c.name;
  const ed = c.editor || {};
  const arr = (x) => Array.isArray(x) ? x.map((v) => String(v == null ? '' : v)) : [];
  const values = arr(c.values).length ? arr(c.values) : arr(ed.values);
  const labels = arr(c.labels).length ? arr(c.labels) : arr(ed.labels);
  const fp = (v) => { let h = 5381; const s = String(v == null ? '' : v); for (let k = 0; k < s.length; k++) h = ((h << 5) + h + s.charCodeAt(k)) | 0;
                      return (h >>> 0).toString(16).replace(/[0-9]/g, (d) => 'ghijklmnop'[d]); };
  const prints = () => { const out = {}; let fs = [];
    try { fs = (dp.getFields ? dp.getFields() : []).map((f) => f.fieldName || f.orgFieldName || f); } catch (e) {}
    if (!fs.length) fs = flat.map((x) => x.fieldName).filter(Boolean);
    for (const f of fs.slice(0, 80)) { try { out[String(f)] = fp(dp.getValue(dr, f)); } catch (e) {} }
    return out; };
  const state = () => { try { return dp.getRowState ? String(dp.getRowState(dr)) : null; } catch (e) { return null; } };
  const read = () => { let raw = null; try { raw = dp.getValue(dr, field); } catch (e) {} return raw == null ? '' : String(raw); };
  const isNull = () => { try { return dp.getValue(dr, field) == null; } catch (e) { return false; } };
  // 표 전체의 편집 금지(editOptions)도 본다 — 표 기능(setValue)은 그것을 무시하고 쓰기 때문(검토 후속)
  let eo = {};
  try { eo = (g.getEditOptions ? g.getEditOptions() : g.editOptions) || {}; } catch (e) {}
  const gridLocked = eo.editable === false || eo.readOnly === true;
  const res = {ok: true, row: i + 1, rows: items, field: String(field), col: label(c) || field, columns: heads.slice(0, 40),
               editable: !(gridLocked || c.editable === false || c.readOnly === true || ed.readOnly === true),
               editor: String(ed.type || ed.editorType || (c.lookupDisplay ? 'lookup' : '') || ''),
               values, labels, raw: read(), raw_null: isNull(), prints: prints(), state: state()};
  // 지금 표의 현재 칸(사람처럼 칠 때 커서가 그 줄 · 그 칸에 왔는지 본다)
  try { const cur = g.getCurrent ? g.getCurrent() : null;
        res.current = cur ? {item: cur.itemIndex, field: String(cur.fieldName || cur.column || '')} : null; } catch (e) { res.current = null; }
  if (arg.op === 'set') {
    try { dp.setValue(dr, field, arg.to_null ? null : String(arg.to_raw == null ? '' : arg.to_raw)); res.how = 'dataProvider.setValue'; }
    catch (e) { return {error: 'set-failed'}; }                                          // 다른 표로 넘어가지 않는다(읽은 프레임에서만)
    res.raw = read(); res.raw_null = isNull(); res.prints = prints(); res.state = state();
  }
  return res;
}"""

# 사람처럼 칠 때 — 지금 입력이 가는 곳이 그림 표의 편집 칸인지(아니면 치지 않는다 · 검색 칸에 치지 않게)
FOCUS_JS = r"""() => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  return a ? {tag: a.tagName, id: a.id || '', cls: String(a.className || '').slice(0, 80)} : null; }"""


# ── 설정 · 낱말 ──

def type_words(config_dir: str | None = None) -> dict[str, str]:
    """유형 낱말 → 번호(rules.yaml vat_type_codes) + type_entry_codes(번호 → 낱말)."""
    from kafa.config_loader import load_rules
    r = load_rules(config_dir)
    out = {str(k): str(v) for k, v in (r.get("vat_type_codes") or {}).items()}
    for code, word in (r.get("type_entry_codes") or {}).items():
        out.setdefault(str(word), str(code))
    return out


def settings(config_dir: str | None = None) -> dict:
    """config/fetch/wehago_fix.yaml 의 try_type."""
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
            "commit_keys": [str(k) for k in (t.get("commit_keys") or ["Tab"])], "settle": float(t.get("settle_seconds", 1.0)),
            "editor_suffix": str(t.get("editor_suffix") or "_line")}


def word_of(label: str, words: dict[str, str]) -> str:
    """'57.카과' · '57 카과' · '카과' · '57' → '카과'. 유형 낱말이 아니면 ''."""
    s = str(label or "").strip()
    if s in words:
        return s
    core = re.sub(r"^\d+\s*[.\-:)]?\s*", "", s)
    if core in words:
        return core
    by_code = {v: k for k, v in words.items()}
    return by_code.get(s, "")


def pick_target(before: str, options: list[str], swap: dict) -> str:
    """바꿔 볼 낱말 — swap 에 있으면 그것, 없으면 고를 수 있는 낱말 중 지금과 다른 첫 값. 모르면 ''."""
    if before in swap and swap[before] != before and (not options or swap[before] in options):
        return swap[before]
    return next((o for o in options if o and o != before), "")


# ── 표 찾기(읽은 프레임에 고정) ──

def _locate(pg, arg: dict, cfg: dict, frame: int | None):
    """(프레임, 읽은 결과) — frame 을 주면 그 프레임만. 표를 못 찾으면 표 그릇을 눌러(cell 과 같다) 다시."""
    from kafa.fetch.basics_script import _grid, settings as basics_settings
    from kafa.fetch.console import _hit_at
    from kafa.fetch.inspect import _frames_of
    bcfg = basics_settings()

    def attempt():
        frames = _frames_of(pg)
        if frame is not None:
            frames = frames[frame:frame + 1]
        last = None
        for fr in frames:
            try:
                r = fr.evaluate(TRY_JS, {**arg, "op": "read"})
            except Exception:  # noqa: BLE001 — 다른 출처 프레임 · 로딩 중
                continue
            if isinstance(r, dict) and r.get("ok"):
                return fr, r
            if isinstance(r, dict) and (last is None or r.get("error") != "no-grid"):
                last = r
        return None, last or {"error": "no-grid"}

    fr, res = attempt()
    if fr is None and res.get("error") in ("no-grid", "no-column"):
        _gp, rects = _grid(pg, "rects", containers=[str(x) for x in (bcfg.get("grid_containers") or [])])
        for rect in rects or []:
            x, y = rect["x"] + min(rect["w"] * 0.25, 160), rect["y"] + float(bcfg.get("grid_first_row_offset", 45))
            if _hit_at(pg, x, y):
                continue                                     # 사람만 누르는 버튼 자리는 누르지 않는다
            pg.mouse.click(x, y)
            time.sleep(0.3)
            fr, res = attempt()
            if fr is not None or res.get("error") not in ("no-grid", "no-column"):
                break
    return fr, res


def _shown(raw: str, r: dict) -> str:
    vals, labs = r.get("values") or [], r.get("labels") or []
    return labs[vals.index(raw)] if raw in vals and vals.index(raw) < len(labs) and labs[vals.index(raw)] else raw


def _is_type_column(r: dict, words: dict[str, str]) -> bool:
    """고를 수 있는 값이 모두 유형 낱말(또는 그 번호)이면 유형 칸 — 아니면 쓰지 않고, 값도 다 가린다."""
    opts = (r.get("labels") or []) or (r.get("values") or [])
    return bool(opts) and all(word_of(o, words) for o in opts if str(o).strip())


def _read_log(log: Path) -> list[dict]:
    """기록 읽기 — 깨진 줄 · 모양이 다른 줄은 그 줄만 건너뛴다(검토 후속: 한 줄 때문에 기록 전체를 잃지 않게)."""
    out = []
    try:
        text = log.read_text(encoding="utf-8")
    except OSError:
        return out
    for x in text.splitlines():
        try:
            d = json.loads(x)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def _write_log(log: Path, lines: list[dict]) -> None:
    """기록 다시 쓰기 — 임시 파일에 쓰고 바꿔 끼운다(쓰다 끊겨도 앞 기록이 남게)."""
    import os
    tmp = log.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8")
    os.replace(tmp, log)


def _diff(a: dict, b: dict, field: str) -> list[str]:
    return sorted(f for f in set(a or {}) | set(b or {}) if f != field and (a or {}).get(f) != (b or {}).get(f))


def _row_print(r: dict) -> str:
    """그 줄의 다른 칸 지문을 하나로 — 되돌릴 때 같은 거래인지 본다(값은 없다)."""
    p = {k: v for k, v in (r.get("prints") or {}).items() if k != r.get("field")}
    return json.dumps(p, sort_keys=True)


# ── 보고(밖으로 — 가린 것) ──

def report(r: dict, words: dict[str, str], extra: dict | None = None) -> dict:
    """유형 칸이면 유형 낱말만, 아니면 값은 하나도 돌려주지 않는다(검토 후속: 엉뚱한 칸의 작은 금액도)."""
    typed = _is_type_column(r, words)

    def one(v):
        w = word_of(_shown(str(v or ""), r), words) if typed else ""
        return w if w else ("" if not str(v or "") else "(가림)")
    out = {"ok": bool(r.get("ok")), "row": r.get("row"), "rows": r.get("rows"), "editable": r.get("editable"),
           "editor": r.get("editor"), "type_column": typed, "state": r.get("state"),
           "headers": [str(r.get("col") or "")], "columns": r.get("columns") or [],
           "labels": {"now": one(r.get("raw")), "options": [word_of(o, words) or "(가림)" for o in ((r.get("labels") or []) or (r.get("values") or []))][:30]
                      if typed else []},
           "fields_checked": len(r.get("prints") or {})}
    if extra:
        out.update(extra)
    return out


# ── 요청 ──

def handle(pg, req: dict, *, base: Path, words_human=(), allow=(), names=(), vocab=frozenset()) -> dict:
    """op: read · try · back. 사람처럼 치는 길은 통로의 cell · keys 와 같은 막기(사람만 누르는 버튼 · 키)를 지난다."""
    from kafa.fetch.console import _input
    cfg = settings()
    words = type_words()
    op = req.get("op") if req.get("op") in ("read", "try", "back") else "read"
    row = int(req.get("row") or 1)
    col = str(req.get("col") or cfg["column"]).strip()
    frame = req.get("frame") if isinstance(req.get("frame"), int) else None
    arg = {"row": row, "col": col}
    fr, r0 = _locate(pg, arg, cfg, frame)
    if fr is None:
        err = r0.get("error")
        msg = {"no-grid": "그림 표를 찾지 못했습니다(신용카드 화면의 표에서 줄을 한 번 눌러 두세요)",
               "no-column": f"'{col}' 칸이 없습니다", "many-columns": f"'{col}' 이름의 칸이 둘 이상이라 고르지 않았습니다",
               "no-row": f"{row}번째 줄이 없습니다(줄 수 {r0.get('rows')})", "not-data-row": f"{row}번째 줄은 거래 줄이 아닙니다(묶음 · 합계 줄)"}
        return {"ok": False, "error": msg.get(err, f"읽지 못했습니다({err})"), "columns": r0.get("columns") or []}
    log = Path(base) / "_내부" / "collect_debug" / TRY_LOG
    if op == "read":
        return report(r0, words)
    if not _is_type_column(r0, words):
        return {**report(r0, words), "ok": False, "error": f"'{col}' 칸은 유형 칸으로 보이지 않아 바꾸지 않았습니다(고를 수 있는 값이 카과 · 일반 … 이 아님)"}
    if not r0.get("editable"):
        return {**report(r0, words), "ok": False, "error": "그 칸은 고칠 수 없는 칸(읽기 전용)이라 바꾸지 않았습니다"}
    labels = r0.get("labels") or r0.get("values") or []
    opt_words = [word_of(o, words) for o in labels]
    before_word = word_of(_shown(r0["raw"], r0), words)
    how = "api" if req.get("how") == "api" else "keys"
    rec_back = None
    if op == "back":
        # 되돌릴 기록 — 값이 실제로 바뀐 시험(목표와 다른 값이어도) 중 아직 되돌리지 않은 마지막 것
        rec_back = next((x for x in reversed(_read_log(log)) if x.get("row") == row and x.get("field") == r0["field"]
                         and not x.get("back") and x.get("touched") and not x.get("undone")), None)
        if not rec_back:
            return {**report(r0, words), "ok": False, "error": "되돌릴 시험 기록이 없습니다"}
        if rec_back.get("row_print") != _row_print(r0):
            return {**report(r0, words), "ok": False,
                    "error": "그 줄이 시험한 거래와 다릅니다(다시 조회 · 정렬 · 수임처가 바뀜) — 되돌리지 않았습니다. 위하고에서 저장하지 않고 닫으면 원래대로입니다"}
        if rec_back.get("raw_after") is not None and rec_back.get("raw_after") != r0["raw"]:
            return {**report(r0, words), "ok": False, "error": "그 칸 값이 시험 뒤에 또 바뀌어 되돌리지 않았습니다"}
        if rec_back.get("raw_after") is None and r0["raw"] == rec_back.get("raw_before") and bool(r0.get("raw_null")) == bool(rec_back.get("raw_null_before")):
            return {**report(r0, words), "ok": False, "error": "그 칸은 이미 원래 값입니다"}
        to_raw, to_word = str(rec_back.get("raw_before") or ""), str(rec_back.get("before_word") or "")
        to_null = bool(rec_back.get("raw_null_before"))
        how = rec_back.get("how") or how
    else:
        to_word = str(req.get("to") or "") or pick_target(before_word, [w for w in opt_words if w], cfg["swap"])
        if not to_word or to_word == before_word or to_word not in opt_words:
            return {**report(r0, words), "ok": False, "error": "바꿔 볼 유형을 정하지 못했습니다(--to 일반 처럼, 그 칸에서 고를 수 있는 값으로)"}
        to_raw = (r0.get("values") or labels)[opt_words.index(to_word)] if r0.get("values") else to_word
        to_null = False
    from kafa.fetch.console import CELL_JS, take_blocked
    shown_codes = set(words) | set(words.values()) | {str(v) for v in (r0.get("values") or []) if word_of(_shown(str(v), r0), words)}
    touched = False                                         # 칸에 무엇이든 쳤거나 넣었다 — 그러면 결과와 상관없이 기록을 남긴다
    r1: dict = {}
    typed, fail = "", ""
    if how == "api":
        typed = "표 기능(값 바로 넣기)"
        touched = True
        try:
            r1 = fr.evaluate(TRY_JS, {**arg, "op": "set", "to_raw": to_raw, "to_null": to_null})
        except Exception as e:  # noqa: BLE001
            r1 = {"error": type(e).__name__}
        if not isinstance(r1, dict) or not r1.get("ok"):
            fail, r1 = "표 기능으로 넣지 못했습니다", {}
    else:
        # 커서 옮기기도 읽은 프레임에서만(검토 후속: 다른 프레임의 같은 이름 칸으로 가지 않게), 옮긴 뒤 그 표의 현재 칸이 그 줄 · 그 칸인지 확인
        try:
            moved = fr.evaluate(CELL_JS, {"row": row, "col": col})
        except Exception:  # noqa: BLE001
            moved = None
        if not isinstance(moved, dict) or not moved.get("ok"):
            return {**report(r0, words), "ok": False, "error": "칸으로 가지 못했습니다(읽은 표에서 그 줄 · 칸을 고르지 못함)"}
        try:
            here = fr.evaluate(TRY_JS, {**arg, "op": "read"})
            foc = fr.evaluate(FOCUS_JS)
        except Exception:  # noqa: BLE001
            here, foc = {}, None
        cur = (here or {}).get("current") or {}
        if cur.get("item") is not None and (cur.get("item") != row - 1 or cur.get("field") not in (r0["field"], "")):
            return {**report(r0, words), "ok": False, "error": "커서가 다른 줄 · 칸에 있어 치지 않았습니다"}
        if not foc or not str(foc.get("id") or "").endswith(cfg["editor_suffix"]):
            return {**report(r0, words), "ok": False,
                    "error": "칸의 편집 자리가 열리지 않아 치지 않았습니다(입력이 다른 곳 — 검색 칸 등 — 으로 갈 수 있어서)"}
        if op == "back":
            # 되돌릴 때는 기록한 원래 저장 값 그대로(같은 낱말에 코드가 둘이어도 원래 코드로 — 검토 후속), 빈칸이면 지우기
            text = "" if to_raw == "" else (to_raw if to_raw in (r0.get("values") or []) else words.get(to_word, to_raw))
        else:
            text = words.get(to_word, to_word) if cfg["type_as"] == "code" and to_word in words else to_word
        touched = True
        req_in = {"kind": "keys", "keys": (["Delete"] if text == "" else []) + cfg["commit_keys"]}
        if text:
            req_in["text"] = text
        res_in = _input(pg, req_in, [], words_human, names, vocab)
        shown_text = "(지우기)" if text == "" else (text if text in shown_codes else "(원래 값)")
        typed = f"사람처럼(칸 열고 '{shown_text}' 치고 {'+'.join(cfg['commit_keys'])})"
        if not res_in.get("ok"):
            fail = f"치다가 멈췄습니다: {res_in.get('error')}"
        time.sleep(cfg["settle"])
        try:
            r1 = fr.evaluate(TRY_JS, {**arg, "op": "read"})
        except Exception:  # noqa: BLE001
            r1 = {}
        if not isinstance(r1, dict) or not r1.get("ok"):
            fail, r1 = fail or "바꾼 뒤 다시 읽지 못했습니다", {}
        if fail:
            try:
                _input(pg, {"kind": "keys", "keys": ["Escape"]}, [], words_human, names, vocab)   # 열린 편집 칸을 닫는다
            except Exception:  # noqa: BLE001
                pass
    blocked = take_blocked(pg)
    raw_after = r1.get("raw") if r1 else None               # 다시 읽지 못했으면 모른다(None)
    after_word = word_of(_shown(raw_after, r1), words) if r1 else ""
    if op == "back":
        changed = raw_after == to_raw and bool(r1.get("raw_null")) == to_null
    else:
        changed = raw_after == to_raw
    moved_any = raw_after is None or raw_after != r0["raw"] or bool(r1.get("raw_null")) != bool(r0.get("raw_null"))
    other = _diff(r0.get("prints"), r1.get("prints"), r0["field"]) if r1 else []
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "row": row, "col": col, "field": r0["field"], "how": how, "back": op == "back",
           "before_word": before_word, "raw_before": r0["raw"], "raw_null_before": bool(r0.get("raw_null")), "to_word": to_word,
           "after_word": after_word, "raw_after": raw_after, "ok": bool(changed), "touched": bool(touched and moved_any),
           "editable": r0.get("editable"), "editor": r0.get("editor"), "state": [r0.get("state"), r1.get("state") if r1 else None],
           # 되돌릴 때 비교할 그 줄 모습 — 바꾼 *뒤*(위하고 연동으로 다른 칸이 같이 바뀌어도 되돌릴 수 있게 — 2026-12-17 실화면)
           "other_changed": other, "blocked": blocked, "row_print": _row_print(r1 or r0), "error": fail}
    log.parent.mkdir(parents=True, exist_ok=True)
    if rec_back is not None and changed:
        rec["undone_at"] = rec_back.get("at")
    lines = _read_log(log)
    if rec_back is not None and changed:                   # 되돌린 시험은 다시 되돌리지 않게 표시
        for x in lines:
            if x.get("at") == rec_back.get("at") and x.get("row") == row and x.get("field") == r0["field"] and not x.get("back"):
                x["undone"] = True
    try:
        _write_log(log, lines + [rec])
    except OSError:
        pass
    to_text = to_word or ("(빈칸)" if to_raw == "" else "(원래 값)")
    out = report(r1 or r0, words, {"before": before_word or ("(빈칸)" if not r0["raw"] else "(가림)"),
                                   "to": to_text, "after": (after_word or ("(빈칸)" if raw_after == "" else "(가림)")) if r1 else "(모름)",
                                   "changed": bool(changed), "typed": typed, "state_before": r0.get("state"),
                                   "other_changed": {"columns": other}, "blocked": blocked, "back": op == "back"})
    if fail or (touched and not changed and moved_any):
        out["error"] = (fail + " — " if fail else "") + ("칸이 바뀌었을 수 있습니다. 위하고 화면을 보고, 이상하면 저장하지 말고 닫으세요"
                                                       + ("" if op == "back" else "(또는 --back)"))
    out["ok"] = bool(changed)
    return out


TEXT_KEYS = ("before", "to", "after", "typed", "error")


def pack(out: dict) -> dict:
    """보일 글(유형 낱말 · 안내 문구)을 'texts' 아래로 — 통로의 가림(mask_value)이 화면 글자로 두는 자리. 값은 이 글에 들어가지 않는다."""
    texts = {k: out.pop(k) for k in TEXT_KEYS if k in out}
    return {**out, "texts": texts}

