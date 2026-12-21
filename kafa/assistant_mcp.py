"""업무 비서 전용 MCP 서버(stdio) — Claude Code CLI 가 `python -m kafa.assistant_mcp` 로 띄운다(kafa/assistant.py _run_cli).

도구는 kafa/assistant.py TOOLS(일정 · 예약 보기, 진행 현황, 처리 건수 집계, 바꾸는 일의 '제안')뿐이다.
- 계산은 이 PC 에서, AI 에게 돌려주는 값은 Names 로 가린다(수임처 → 수임처N, 거래처 → (상호), 번호 → #).
  짝(이름 목록)은 kafa 가 질문마다 `KAFA_ASK_DIR/names.json` 에 적어 둔 것을 쓴다 — 화면과 같은 번호.
- 제안은 `KAFA_ASK_DIR/<KAFA_ASK_ID>.jsonl` 에 남기고, kafa 가 CLI 가 끝난 뒤 읽어 화면에 확인 단추로 띄운다.
의존 패키지 없이(mcp 패키지를 깔지 않은 PC 에서도) 줄 단위 JSON-RPC 만 처리한다.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROTOCOL = "2025-06-18"


def _names(ask_dir: Path):
    from kafa.assistant import Names
    try:
        d = json.loads((ask_dir / "names.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return Names(d.get("clients") or [], d.get("vendors") or [], fixed=d.get("tokens") or {}, aliases=d.get("aliases") or {},
                 extra=d.get("extra") or {})


def _ctx():
    from kafa.desk import base_dir
    from kafa.screen.server import Ctx
    return Ctx(base=base_dir(os.environ.get("KAFA_BASE") or None), config_dir=os.environ.get("KAFA_CONFIG_DIR") or None)


class Server:
    def __init__(self, ctx=None, ask_dir: Path | None = None, ask_id: str = ""):
        self.ask_dir = Path(ask_dir or os.environ.get("KAFA_ASK_DIR") or ".")
        self.ask_id = ask_id or os.environ.get("KAFA_ASK_ID") or "ask"
        self._ctx = ctx
        self.names = _names(self.ask_dir)

    @property
    def ctx(self):
        if self._ctx is None:
            self._ctx = _ctx()
        return self._ctx

    def tools(self) -> list[dict]:
        from kafa.assistant import tools_for
        try:
            cfg = self.ctx.config_dir
        except Exception:  # noqa: BLE001 — 설정을 못 읽어도 도구 목록은(끈 일은 call 에서 다시 막는다)
            cfg = None
        return [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]} for t in tools_for(cfg)]

    def call(self, name: str, args: dict) -> dict:
        from kafa.assistant import call_tool
        try:
            data, prop = call_tool(self.ctx, self.names, name, args)
        except Exception as e:  # noqa: BLE001 — AI 에게 되돌려 고치게 한다(이름 · 번호는 가려서)
            msg = str(e) if isinstance(e, ValueError) else type(e).__name__
            return {"content": [{"type": "text", "text": self.names.out(msg)}], "isError": True}
        if prop is not None:
            with open(self.ask_dir / f"{self.ask_id}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"id": prop.id, "tool": prop.tool, "args": prop.args, "text": prop.text},
                                   ensure_ascii=False) + "\n")
        return {"content": [{"type": "text", "text": json.dumps(self.names.out_value(data), ensure_ascii=False)}]}

    def handle(self, msg: dict) -> dict | None:
        """요청 하나 → 응답(알림이면 None)."""
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:                                   # notifications/initialized 등
            return None
        if method == "initialize":
            want = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
            result = {"protocolVersion": want, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "kafa-assistant", "version": "1"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": self.tools()}
        elif method == "tools/call":
            p = msg.get("params") or {}
            result = self.call(str(p.get("name") or ""), p.get("arguments") or {})
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(stdin=None, stdout=None, server: Server | None = None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    srv = server or Server()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        out = srv.handle(msg) if isinstance(msg, dict) else None
        if out is not None:
            stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            stdout.flush()


def main() -> int:
    try:                                                   # Windows 콘솔 기본 인코딩(cp949)이 아니라 UTF-8 로
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
