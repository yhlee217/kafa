# 개발용 Windows PC 설치

아드님 개발용 Windows PC 에 kafa 를 설치해 코드를 고치고, 테스트를 돌리고, **가짜 자료**로 아버님 화면을
끝까지 돌려 보는 방법이다. 아버님 PC 설치는 `docs/install_windows.md`.
명령은 모두 PowerShell(Windows 터미널) 기준이다.

손으로 하려면 1~6절을 따르고, Claude Code 에게 한 번에 맡기려면 맨 아래 **'Claude Code 프롬프트'** 를 붙여넣는다.

## 1. 도구 설치 (한 번)

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Git.Git
setx PYTHONUTF8 1          # 한글 출력·파일 인코딩을 UTF-8로 (새 터미널부터 적용)
```

설치가 끝나면 **터미널을 닫고 새로 연다**. `py -0p` 에 3.12 가 보이고 `git --version` 이 나오면 된다.
Microsoft Store 판 python 은 쓰지 않는다 — `python` 을 쳤을 때 스토어가 열리면 설정 → 앱 → 고급 앱 설정 →
앱 실행 별칭에서 python 두 개를 끈다.

## 2. 코드 받기

```powershell
mkdir C:\dev -Force; cd C:\dev
git clone -c core.autocrlf=input https://github.com/yhlee217/kafa
cd kafa
git config user.name "이름"; git config user.email "GitHub 이메일"
```

- `core.autocrlf=input` — 줄바꿈을 맥과 같은 LF 로 유지한다(Windows 에서 커밋해도 파일 전체가 바뀐 것처럼
  보이지 않는다).
- 경로는 영문(`C:\dev\kafa`)을 권한다.

## 3. 가상환경과 설치

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\python -m pip install -e ".[dev]"
```

'대행사 조회'용 playwright 가 같이 설치된다. `playwright install` 은 필요 없다 — Windows 의 Edge(`channel="msedge"`)를 쓴다.

`kafa-desk`·`pytest` 를 그냥 치려면 가상환경을 켠다(처음 한 번 실행 정책을 푼다).

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned    # 처음 한 번
.venv\Scripts\Activate.ps1                              # 터미널을 열 때마다
```

## 4. 테스트

```powershell
.venv\Scripts\python -m pytest -q
```

전부 통과해야 한다. 테스트는 합성 데이터만 쓰고 개발자 PC 의 실제 운영 파일(`~/.kafa`, `~/kafa-out`)을 건드리지
않는다(`tests/conftest.py`). Windows 에서만 실패하는 게 있으면 실패한 테스트 이름과 오류 마지막 줄을 남긴다.

## 5. 가짜 자료로 프로그램 써 보기

`tools/make_demo.py` 가 지어낸 수임처 2곳·거래처 8건짜리 받은자료를 만든다. 프로그램은 `kafa-app`
(콘솔 창 없이 뜨는 `kafa-app.exe`) — 아버님 PC 의 바탕화면 아이콘이 부르는 것과 같다.

```powershell
cd C:\dev\kafa
.venv\Scripts\python tools\make_demo.py C:\dev\kafa-demo
.venv\Scripts\kafa-app.exe --base C:\dev\kafa-demo
```

프로그램 창(Edge 앱 창)이 열린다. 홈 → 자료 넣기 → **처리하기** → 전표 검토에서 확정 → **업로드본 만들기**까지
끝까지 해 봐도 된다(가짜 자료). 창을 닫으면 잠시 뒤 프로그램이 스스로 꺼진다. 다시 하려면 `C:\dev\kafa-demo` 를
지우고 위 두 줄을 다시 실행한다. `--base` 를 꼭 붙인다(빼면 `%USERPROFILE%\kafa` 를 쓴다).

- 바탕화면 아이콘까지 보려면 `.venv\Scripts\python -m kafa.app --make-shortcut --base C:\dev\kafa-demo`
  (`kafa-app.exe --make-shortcut` 도 되지만 콘솔 없는 프로그램이라 결과를 알림 창으로 보여 준다)
  ('kafa 세무' 아이콘이 생긴다. 시험이 끝나면 지운다). `kafa-desk setup` 도 아이콘을 만든다 — 개발 PC 에서는
  `--base` 를 꼭 붙이고, 아버님용 아이콘과 헷갈리지 않게 시험 뒤 지운다.
- `pytest` 는 진짜 바탕화면을 건드리지 않는다(conftest 가 `KAFA_DESKTOP` 을 임시 폴더로). Windows 에서는
  `tests/test_shortcut.py` 가 임시 폴더에 실제 바로가기를 만들어 대상 · 아이콘을 읽어 본다.
- 개발 중 콘솔에 주소를 띄워 보고 싶으면 `.venv\Scripts\python -m kafa.desk_cli screen --base C:\dev\kafa-demo`.

### 대행사 조회 한 건 시험 (본인 카드로)

결과 화면을 읽는 자리는 실제 조회 화면을 봐야 맞출 수 있다. 아버님 수임처 자료가 아니라 **본인 카드로 최근에
결제한 대행사 건 하나**로 시험한다. 카드 앱의 이용내역에서 가맹점 이름이 '토스페이먼츠' · '(주)다날' ·
'(주)케이지이니시스' · '나이스페이먼츠' 처럼 찍힌 건을 고르고 결제일과 금액을 본다(토스 · 다날은 보안문자가 없어 먼저 하기 좋다).

```bat
.venv\Scripts\kafa-lookup try 토스페이먼츠 2026-12-01 12900 --base C:\dev\kafa-demo
```

- 카드번호를 물으면 16자리를 친다(화면에 보이지 않는다. 저장하지 않는다).
- Edge 창이 뜨고 프로그램이 칸을 채워 조회한다. 이니시스 · 나이스는 창에서 보안문자를 풀고 조회를 누른다(5분).
- 결과는 `찾음` / `없음` / `확인 필요` 와 **이름 · 숫자를 가린 결과 화면 구조**. 가게 이름까지 보려면 `--show`.
- 가린 구조(`kafa-demo\_내부\pg_debug\`에도 남는다)는 클로드에게 그대로 보내도 된다 — 결과 읽는 자리를 맞추는 데 쓴다.
  `--show` 로 본 가게 · 상품 이름과 카드번호는 보내지 않는다.

## 6. 개발할 때 지킬 것

- **실제 세무 자료는 이 PC 에 두지 않는다.** 원본은 아버님 PC(와 지금은 아드님 맥의 처리 이력)에만 있다.
  꼭 써야 하면 **저장소 폴더(`C:\dev\kafa`) 밖**에 둔다 — `.gitignore` 가 엑셀은 막지만 `.db` 는 막지 않는다.
- 작업은 브랜치에서 하고 PR 로 올린다. 첫 push 때 GitHub 로그인 창이 한 번 뜬다.
- 업데이트는 `git pull`. (kafa-app 은 켜질 때 `stable` 배포본을 받아 앞으로 감기를 한다 — main 이고 고친 파일이 없을 때만.
  개발 브랜치 · 고친 파일이 있으면 건드리지 않는다. 시험(pytest)은 KAFA_NO_UPDATE 로 끈다.)
- 패키지: `pyproject.toml` 이 바뀌었으면 3번의 `pip install -e ".[dev]"` 도 다시 — **kafa 프로그램을 먼저
  끈다**(`taskkill /im kafa-app.exe /f`). 켜진 채로 하면 `kafa-app.exe` 를 바꾸지 못해 "다른 프로세스가 파일을 사용 중"
  오류가 나고, 되돌리기까지 실패하면 `kafa-app.exe` 가 없어진다 — 끄고 다시 설치하면 돌아온다.
- Claude Code 로 개발하려면 `C:\dev\kafa` 폴더를 연다 — `CLAUDE.md` 의 보안 원칙이 자동으로 적용된다.

## Claude Code 프롬프트 — 설치·실행·테스트를 한 번에

개발용 Windows PC 의 Claude Code(데스크톱 앱 Code 탭 또는 터미널)에 그대로 붙여넣는다. 이 PC 에서는 가짜 자료만
쓰므로 Claude 가 결과를 직접 읽고 확인한다. 아버님이 쓰실 프로그램(kafa-app)의 일을 Windows 에서 끝까지 돌려 본다
— 화면 창은 Claude 가 볼 수 없으니, 창에서 하는 일과 같은 요청(API)으로 확인한다.

```text
이 Windows PC에 kafa 개발 환경을 만들고, 테스트를 돌리고, 가짜 자료로 아버님이 쓰실 프로그램의 일을 끝까지 확인해 줘.
PowerShell로 진행하고, 저장소 안내는 C:\dev\kafa\docs\dev_windows.md 를 따른다.

## 지켜야 할 것
- 가짜 자료(tools\make_demo.py 가 만드는 것)만 쓴다. 이 PC에 실제 세무 자료(*.db, %USERPROFILE%\.kafa\clients.yaml,
  %USERPROFILE%\kafa\ 아래 파일, 위하고에서 받은 엑셀)가 있더라도 열거나 읽지 마.
- 무엇이든 새로 설치하거나 환경 변수를 바꾸기 전에 나에게 먼저 물어봐.
- 프로그램 코드는 고치지 마. 실패하면 실패한 테스트·단계 이름과 오류 마지막 줄을 보고하고 멈춰.
- 위하고 사이트에 접속하지 마.

## 1. 도구
- `py -0p` 로 파이썬 3.12(없으면 3.11 이상)를 확인한다. 없으면 나에게 묻고 `winget install -e --id Python.Python.3.12`.
  Microsoft Store 판 python 은 쓰지 않는다.
- `git --version`. 없으면 나에게 묻고 `winget install -e --id Git.Git`
  (이 창에서 안 잡히면 "C:\Program Files\Git\cmd\git.exe" 를 직접 쓴다).
- 사용자 환경 변수 PYTHONUTF8 가 1 이 아니면 나에게 묻고 `setx PYTHONUTF8 1`. 이 창에서는 `$env:PYTHONUTF8=1` 로 바로 쓴다.

## 2. 코드
- C:\dev\kafa 가 없으면: `git clone -c core.autocrlf=input https://github.com/yhlee217/kafa C:\dev\kafa`
- 있으면: `git -C C:\dev\kafa status --short` 가 비어 있을 때만 `git -C C:\dev\kafa pull`.
  고친 파일이 있으면 pull 하지 말고 나에게 물어봐.

## 3. 설치
cd C:\dev\kafa
py -3.12 -m venv .venv            (이미 있으면 그대로 쓴다)
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\python -m pip install -e ".[dev]"
→ C:\dev\kafa\.venv\Scripts\kafa-app.exe 가 생겼는지 확인한다(콘솔 없이 뜨는 프로그램).

## 4. 테스트
.venv\Scripts\python -m pytest -q
→ 전부 통과해야 한다. 마지막 줄을 보고한다.

## 5. 가짜 자료와 아버님 폴더
- C:\dev\kafa-demo 가 있으면 지운다(가짜 자료뿐이다). 그 밖의 폴더는 지우지 않는다.
- .venv\Scripts\python tools\make_demo.py C:\dev\kafa-demo        → "가짜 자료 8건"
- .venv\Scripts\python -m kafa.desk_cli setup --base C:\dev\kafa-demo
  → 폴더(1_받은자료·2_클로드·3_전표검토·4_업로드본·_내부)가 있고, .bat 파일은 하나도 없어야 한다.

## 6. 프로그램의 일(API) — 창에서 누르는 것과 같은 요청
- 화면 서버를 백그라운드로 띄운다:
  Start-Process -PassThru -NoNewWindow C:\dev\kafa\.venv\Scripts\python -ArgumentList "-m","kafa.desk_cli","screen","--base","C:\dev\kafa-demo","--no-browser","--port","8765"
- 파이썬 표준 라이브러리(urllib)로 확인 스크립트를 %TEMP% 에 만들어 C:\dev\kafa\.venv\Scripts\python 으로 실행한다.
  POST 에는 머리글 X-Kafa: 1 과 Content-Type: application/json 을 붙인다. 순서대로 확인할 것:
  1) GET / → 200, 본문에 "kafa 세무" / GET /api/ping → app 이 "kafa"
  2) GET /api/overview → clients 2, waiting_files 2, sheet false
  3) 자료 넣기: POST /api/folder {"client":"시험상사"} → 200. 그 폴더에 C:\dev\kafa-demo\1_받은자료\다온인쇄\11월.xlsx 를
     base64 로 POST /api/upload {"client":"시험상사","filename":"11월.xlsx","data":…} → 200, file "11월.xlsx"
     / 같은 요청에 filename "메모.txt" → 400 / POST /api/remove-file {"client":"시험상사","filename":"11월.xlsx"} → 200
  4) POST /api/prepare {} → 200, rows 7 / GET /api/claude → questions 1 이상, prompt 가 비어 있지 않음
  5) GET /api/state → rows 7 / POST /api/save 로 첫 행 chosen "소모품비", type_chosen "카과" → saved 1
     / chosen "없는계정" → 400, errors 1개
  6) X-Kafa 머리글 없이 POST /api/save → 403 / Host 머리글 evil.example 인 GET /api/state → 403
  7) POST /api/finish {} → ok true, uploads 2 / GET /api/uploads → 2개 / GET /api/overview → sheet false, uploads 2
- 끝나면 그 서버 프로세스를 끈다(Stop-Process).

## 7. 프로그램 실행기(kafa-app.exe)
- Start-Process -PassThru C:\dev\kafa\.venv\Scripts\kafa-app.exe -ArgumentList "--base","C:\dev\kafa-demo","--no-window","--port","8766"
  → 3초 뒤 GET http://127.0.0.1:8766/api/ping 이 app "kafa" 로 답해야 한다(콘솔 창 없이 떠 있음).
- 같은 명령을 한 번 더 실행하면 새로 띄우지 않고 곧 끝나야 한다(이미 떠 있는 프로그램을 찾는다). 5초 안에 끝나는지 본다.
- 첫 프로세스를 끈다. C:\dev\kafa-demo\_내부\kafa-app.log 에 "시작" 줄이 있는지 본다.

## 마지막 보고 (이 형식으로)
- 파이썬 / git 버전, PYTHONUTF8, kafa-app.exe 있음
- 테스트: N개 통과 (실패하면 이름과 오류 마지막 줄)
- 5 setup: 폴더 / .bat 없음
- 6 프로그램의 일: 1)~7) 각각 통과·실패
- 7 실행기: 떠 있음 / 두 번째는 곧 끝남 / 로그
- 내가 직접 해 볼 것: 데모를 다시 만들고 kafa-app.exe 로 창을 여는 명령
```

### 프롬프트가 끝난 뒤 직접 볼 것

Claude 는 프로그램 창을 눈으로 보지 못한다. 데모를 다시 만들고 창을 직접 써 본다.

```powershell
cd C:\dev\kafa
Remove-Item C:\dev\kafa-demo -Recurse -Force; .venv\Scripts\python tools\make_demo.py C:\dev\kafa-demo
.venv\Scripts\kafa-app.exe --base C:\dev\kafa-demo
```

프로그램 창에서: 홈 → 자료 넣기(파일 하나를 수임처 줄에 끌어다 놓아 보기) → **처리하기** → 전표 검토에서 한 건의
계정·유형을 바꿔 **확정하고 다음 건** → **업로드본 만들기** → 업로드본 화면. 한글 깨짐, 글자 크기, 1536×864
노트북 화면에서 표가 잘리는지, 창을 닫은 뒤 아이콘(명령)을 다시 누르면 다시 열리는지 본다.
