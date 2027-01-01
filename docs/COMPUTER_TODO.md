# 컴퓨터 있을 때 할 일 (2026-12-31 정리)

위에서부터 순서대로 하세요. **필수**(1~4)는 오늘 하는 걸 추천, **선택**(5~7)은 원할 때만.
키, 비밀번호는 채팅에 쓰지 말고 각 사이트나 서버 창에 직접 입력하세요.

## 필수

### 1. GitHub 2단계 인증 (5분, 보안에서 가장 중요) -- 완료 (2027-01-01)
서버가 매시간 GitHub 코드를 받아 실행하므로, GitHub 계정을 지키는 게 서버를 지키는 것입니다.
1. github.com 로그인 -> 오른쪽 위 프로필 사진 -> **Settings**
2. 왼쪽 **Password and authentication** -> **Two-factor authentication** -> **Enable**
3. 휴대폰 인증 앱(Google Authenticator 등)으로 QR 찍기 -> 복구 코드는 따로 저장

### 2. 구글 계정 2단계 인증 (5분) -- 완료 (2027-01-01)
구글 계정으로 서버(구글 클라우드)에 바로 들어갈 수 있습니다.
1. myaccount.google.com -> **보안** -> **2단계 인증** -> 켜기

### 3. 서버 점검 (5분) -- 완료 (2027-01-01) -> 결과를 Claude 에게 붙여 넣기
1. console.cloud.google.com -> **Compute Engine** -> **VM 인스턴스** -> `fx-server` 줄의 **SSH** 버튼
2. 열린 검은 창에 아래 한 줄을 붙여 넣고 Enter
   ```
   curl -fsSL https://raw.githubusercontent.com/turtle0329-dot/owner-mindset-bot/main/deploy/doctor.sh | sudo bash
   ```
3. 나온 글을 전부 복사해서 Claude 에게 붙여 넣기 (키 값은 안 나오고 이름만 나옴)

### 4. 점검용 페이지 켜기 (5분) -- 완료 (2027-01-01) -> Claude 가 직접 서버 상태를 볼 수 있게
같은 SSH 창에서:
```
sudo bash /opt/omb/app/deploy/status_setup.sh
```
- `https://omb.136-86-249-206.sslip.io/status.json` 만 비밀번호 없이 열림 (금액, 종목, 수익률, 키 없음). 나머지 사이트는 그대로 비밀번호.
- 설정 검사에 실패하면 원래대로 되돌리고 끝남.

그다음 Claude 앱에서 (이 세션 화면):
1. 세션 제목 줄의 **클라우드 환경 메뉴** -> **Edit**
2. **Network access** 의 **Allowed domains** 에 `omb.136-86-249-206.sslip.io` 추가 (Allow package managers 는 체크 그대로)
3. 저장 -> Claude 에게 "진행상황 알려줘" 라고 하면 서버를 직접 확인

### 4-1. 구글 클라우드 유료 계정 전환 (2월 중, 늦어도 3월 4일 전, 5분) - 서버가 멈추지 않게
무료 체험판이 **2027년 3월 5일**에 끝납니다. 전환하지 않으면 서버가 멈추고, 실전 판정(3월 초) 직전에 가상 운용이 끊깁니다.
1. console.cloud.google.com -> 위쪽 '무료 체험판' 안내 또는 결제 -> **업그레이드** (유료 계정 전환)
2. 전환해도 남은 크레딧은 만료일까지 그대로 쓰고, 무료 등급(e2-micro 1대, us-west1/us-central1/us-east1)은 계속 무료
3. Compute Engine -> VM 인스턴스에서 `fx-server` 의 **머신 유형이 e2-micro**, **영역이 us-west1** 인지 확인 (아니면 요금이 나올 수 있으니 Claude 에게 알려 주기)
4. 결제 -> **예산 및 알림** -> 예산 5,000원, 알림 50%/100% 설정 (혹시 요금이 생기면 메일로 알림)

## 선택

### 5. 한투 모의투자 키 (실전 전에 주문 연습용, 3월 판정 전까지 하면 좋음)
- 한국투자증권 계좌가 있어야 함. 없으면 3월 판정 뒤에 해도 됨.
- KIS Developers(apiportal.koreainvestment.com) 에서 **모의투자** 앱키/시크릿 발급 + 모의투자 계좌번호
- SSH 창에서 `sudo bash /opt/omb/app/deploy/set_keys.sh` -> 물어보는 칸에 입력 (화면에 안 보임, 모르는 칸은 Enter)
- 효과: 매일 실전 조합(모멘텀 60 + 추세 자산배분 40)으로 모의 주문, 체결 확인 기록

### 6. Claude API 키 (5-B 사업보고서 평가 전략을 켜고 싶을 때만)
- platform.claude.com 에서 API 키 발급, 월 $20 상한으로 설정돼 있음
- SSH 창에서 `sudo bash /opt/omb/app/deploy/server_setup.sh` (anthropic 설치) -> `sudo bash /opt/omb/app/deploy/set_keys.sh` 의 Claude API 키 칸에 입력

### 7. 디자인 플러그인 (사이트를 더 다듬고 싶을 때만)
- 사이트 화면은 재판 12 조건대로 이미 바꿨음 (큰 카드, 기준 칸, 밝게/어둡게).
- 더 다듬고 싶으면 내 컴퓨터의 Claude 앱(Code 탭)에 임페커블 플러그인 설치 -> 설치 전에 Claude 가 무엇을 까는지 먼저 보여 주고 확인받음.

## 끝나면
1~4 결과(특히 3번 점검 결과)를 Claude 에게 보내 주세요. 그걸로 서버 상태, 백테스트, 실전 조합 점검(재판 8)을 확인합니다.
