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

## 5. 가짜 자료로 답지 화면 써 보기

`tools/make_demo.py` 가 지어낸 수임처 2곳·거래처 8건짜리 받은자료를 만든다.

```powershell
cd C:\dev\kafa
.venv\Scripts\python tools\make_demo.py C:\dev\kafa-demo
.venv\Scripts\python -m kafa.desk_cli screen --base C:\dev\kafa-demo
```

브라우저가 열리면 **처리하기** → 확정 → **업로드본 만들기**까지 끝까지 해 봐도 된다(가짜 자료).
다시 하려면 `C:\dev\kafa-demo` 를 지우고 위 두 줄을 다시 실행한다.

아버님이 보실 .bat 까지 똑같이 보려면:

```powershell
.venv\Scripts\python -m kafa.desk_cli setup --base C:\dev\kafa-demo
```

그다음 `C:\dev\kafa-demo\답지_화면.bat` 을 더블클릭한다. `--base` 를 꼭 붙인다(빼면 `%USERPROFILE%\kafa` 에 만든다).

## 6. 개발할 때 지킬 것

- **실제 세무 자료는 이 PC 에 두지 않는다.** 원본은 아버님 PC(와 지금은 아드님 맥의 처리 이력)에만 있다.
  꼭 써야 하면 **저장소 폴더(`C:\dev\kafa`) 밖**에 둔다 — `.gitignore` 가 엑셀은 막지만 `.db` 는 막지 않는다.
- 작업은 브랜치에서 하고 PR 로 올린다. 첫 push 때 GitHub 로그인 창이 한 번 뜬다.
- 업데이트는 `git pull`. `pyproject.toml` 이 바뀌었으면 3번의 `pip install -e ".[dev]"` 도 다시.
- Claude Code 로 개발하려면 `C:\dev\kafa` 폴더를 연다 — `CLAUDE.md` 의 보안 원칙이 자동으로 적용된다.

## Claude Code 프롬프트 — 설치·실행·테스트를 한 번에

개발용 Windows PC 의 Claude Code(데스크톱 앱 Code 탭 또는 터미널)에 그대로 붙여넣는다. 이 PC 에서는 가짜 자료만
쓰므로 Claude 가 결과를 직접 읽고 확인한다. 아버님이 쓰실 흐름(.bat → 답지 화면 → 업로드본)을 Windows 에서
끝까지 돌려 본다.

```text
이 Windows PC에 kafa 개발 환경을 만들고, 테스트를 돌리고, 가짜 자료로 아버님이 쓰실 흐름을 끝까지 돌려 확인해 줘.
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

## 4. 테스트
.venv\Scripts\python -m pytest -q
→ 전부 통과해야 한다(628개 이상). 마지막 줄을 보고한다.

## 5. 가짜 자료와 아버님 폴더
- C:\dev\kafa-demo 가 있으면 지운다(가짜 자료뿐이다). 그 밖의 폴더는 지우지 않는다.
- .venv\Scripts\python tools\make_demo.py C:\dev\kafa-demo        → "가짜 자료 8건"
- .venv\Scripts\python -m kafa.desk_cli setup --base C:\dev\kafa-demo
  → C:\dev\kafa-demo 에 답지_화면.bat · 처리하기.bat · 업로드본_만들기.bat 이 생겼는지,
    각 .bat 에 "chcp 65001" 과 C:\dev\kafa\.venv 의 python 경로가 들어 있는지 확인한다.

## 6. 처리하기.bat (아버님이 누르는 것과 똑같이)
cmd /c "C:\dev\kafa-demo\처리하기.bat < nul"
→ 출력에 "받은 자료 2개", "확인할 건 7건" 이 있고, C:\dev\kafa-demo\3_답지\답지.xlsx 가 생겨야 한다.
  한글이 깨져 보이면 그 줄을 그대로 보고한다.

## 7. 답지 화면(API)
- 화면 서버를 백그라운드로 띄운다:
  Start-Process -PassThru -NoNewWindow C:\dev\kafa\.venv\Scripts\python -ArgumentList "-m","kafa.desk_cli","screen","--base","C:\dev\kafa-demo","--no-browser","--port","8765"
- 파이썬 표준 라이브러리(urllib)로 짧은 확인 스크립트를 %TEMP% 에 만들어 C:\dev\kafa\.venv\Scripts\python 으로 실행한다.
  POST 에는 머리글 X-Kafa: 1 과 Content-Type: application/json 을 붙인다. 확인할 것:
  1) GET http://127.0.0.1:8765/ → 200, 본문에 "답지"
  2) GET /api/state → rows 7건, clients 2곳, has_type 이 true
  3) POST /api/save {"changes":[{"file": 첫 행 file, "row": 첫 행 row, "chosen": "소모품비", "type_chosen": "카과"}]}
     → 200, saved 1 / 다시 GET /api/state 하면 그 행의 chosen 이 "(판)소모품비", type_chosen 이 "카과"
  4) POST /api/save 에 chosen "없는계정" → 400, errors 1개(아무것도 저장되지 않음)
  5) X-Kafa 머리글 없이 POST /api/save → 403
  6) Host 머리글을 evil.example 로 바꾼 GET /api/state → 403
- 끝나면 그 서버 프로세스를 끈다(Stop-Process).

## 8. 업로드본_만들기.bat
cmd /c "C:\dev\kafa-demo\업로드본_만들기.bat < nul"
→ C:\dev\kafa-demo\4_업로드본 아래에 _upload.xls 가 2개, 답지.xlsx 는 3_답지\_반영됨 으로 옮겨져야 한다.
  1_받은자료 의 원본 2개는 _내부\_archive 로 옮겨진다.

## 마지막 보고 (이 형식으로)
- 파이썬 / git 버전, PYTHONUTF8
- 테스트: N개 통과 (실패하면 이름과 오류 마지막 줄)
- 5 setup: .bat 3개 / chcp·python 경로 확인
- 6 처리하기.bat: 확인할 건 N건 / 한글 출력 정상 여부
- 7 답지 화면: 1)~6) 각각 통과·실패
- 8 업로드본_만들기.bat: 업로드본 N개 / 답지 옮김 / 원본 보관
- 내가 직접 해 볼 것: 데모를 다시 만들고 답지_화면.bat 을 더블클릭하는 명령 두 줄
```

### 프롬프트가 끝난 뒤 직접 볼 것

Claude 는 브라우저 화면을 눈으로 보지 못한다. 데모를 다시 만들고 화면을 직접 써 본다.

```powershell
cd C:\dev\kafa
Remove-Item C:\dev\kafa-demo -Recurse -Force; .venv\Scripts\python tools\make_demo.py C:\dev\kafa-demo
.venv\Scripts\python -m kafa.desk_cli setup --base C:\dev\kafa-demo
```

`C:\dev\kafa-demo\답지_화면.bat` 을 더블클릭 → **처리하기** → 한 건의 계정·유형을 바꿔 **확정하고 다음 건** →
**업로드본 만들기**. 한글 깨짐, 글자 크기, 1536×864 노트북 화면에서 표가 잘리는지 본다.

