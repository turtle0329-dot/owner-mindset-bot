# owner-mindset-bot

탑다운 + 경영자 마인드 미국 주식 가상매매 봇. 무료 자료만 사용 (Claude API는 5-B 전략에서만, 월 $20 상한).

## 전략 (각각 300만 원 가상계좌, SPY 단순 보유와 비교)

| # | 전략 | 핵심 |
|---|---|---|
| 1 | 효율적 투자선 자산배분 | 미국 ETF 7개, 비중 0.5/N~2/N 안에서 샤프 최대, 1년마다 비중 재계산, 매달 리밸런싱 |
| 2 | 모멘텀 대장주 | S&P500 시총 상위 50 중 12-1개월 수익률 상위 5개, 매달 교체 |
| 3 | 기술적 분석 | 골든/데드크로스, MACD, OBV, 모멘텀, 볼린저, 투자심리선, 봉 패턴, 52주 돌파 점수 |
| 4 | 버핏 방식 | ROE 12%+ 5년 중 4년, 흑자, 부채, FCF, 저PER, 버크셔 13F, PER x PBR <= 22.5 |
| 5-A | 통합 (숫자 규칙) | 국면별 주식 비중 + 버핏 품질 + 독점력 + 모멘텀 + 효율적 투자선 비중 + 3분할 매수 / 1/3 분할매도 / 펀더멘털 붕괴 또는 -10% 전량 매도 |
| 5-B | 통합 + Claude | 5-A + Claude 10-K 평가 (가상매매 전용) |

## 무료 자료
- 가격: Yahoo (현재 상장), Tiingo 무료 키 (상장폐지 종목, 월 500종목)
- 과거 S&P500 구성: github.com/fja05680/sp500
- 재무제표, 회사 업종, 버크셔 13F: SEC EDGAR
- 거시경제: FRED

## 백테스트 원칙
- 그날 실제 S&P500 종목만 후보 (생존 편향 방지)
- 재무는 실제 공시일 이후부터 사용, 최초 공시값만 (정정값 미사용)
- 장 마감 후 판단, 다음 날 시가 체결, 수수료 0.1% + 슬리피지 0.05%
- 상장폐지 종목은 마지막 가격으로 청산
- Claude(5-B)는 2026년 6월까지의 일을 알고 있으므로 백테스트하지 않음

## 사용법
```bash
pip install -r requirements.txt
echo "TIINGO_API_KEY=키" > .env      # 상장폐지 종목용 (선택)
PYTHONPATH=src python -m omb.cli fetch       # 자료 받기 (Tiingo 무료는 매달 이어 받기)
PYTHONPATH=src python -m omb.cli backtest    # 결과: reports/
PYTHONPATH=src python -m omb.cli backtest --only s5a --stop 0.15   # 손절폭 비교
```

## 한투 모의투자 (미국 주식)
한국투자증권 홈페이지 -> 트레이딩 -> 모의투자 신청 (리그: 해외주식), KIS Developers 에서 모의투자 앱키 발급 후 `.env`:
```
KIS_APP_KEY=모의투자 앱키
KIS_APP_SECRET=모의투자 앱시크리트
KIS_ACCOUNT=12345678-01
```
```bash
PYTHONPATH=src python -m omb.cli update                  # 가격 최신으로
PYTHONPATH=src python -m omb.cli kis-check               # 연결 확인
PYTHONPATH=src python -m omb.cli kis-paper               # 5-A 목표 비중과 주문 계획만 출력
PYTHONPATH=src python -m omb.cli kis-paper --send        # 모의계좌로 지정가 주문 (미국 장중에만)
```
- 실전 계좌는 코드에서 막혀 있음 (모의투자 서버만 사용). 주문 기록: data/kis_orders.csv
- 서버에서는 평일 14:45 UTC (뉴욕 장 시작 15~75분 후) 자동 실행

## 오너뷰 사이트
탭: 오늘 신호 (5-A 목표 비중, 다음 장 주문과 이유) / 가상계좌 (서버 첫 실행일부터 300만 원) / 전략 자산 곡선 / 종목 차트.
매일 한국 07:00 갱신. 차트: TradingView Lightweight Charts 4.1.3 (Apache-2.0, src/omb/static).
```bash
sudo bash /opt/omb/app/deploy/caddy_setup.sh     # 별도 주소 https://omb.<서버IP>.sslip.io/ + 아이디/비밀번호 (기존 사이트는 그대로)
sudo -u omb bash -c 'cd /opt/omb/app && OMB_SITE=/var/www/omb/site PYTHONPATH=src /opt/omb/venv/bin/python -m omb.site'   # 첫 생성
```
로컬: `PYTHONPATH=src python -m omb.site` -> ./site

## 서버 (Google Cloud)
Cloud Shell 에서 한 줄 실행 (무료 등급 e2-micro VM, us-central1-a, 매시간 자료/Tiingo 이어 받기, 다 받으면 백테스트 1회, 평일 한투 모의투자):
```bash
bash <(curl -fsSL https://raw.githubusercontent.com/turtle0329-dot/owner-mindset-bot/main/deploy/gcp_create.sh)
gcloud compute ssh omb --zone us-central1-a --command 'tail -20 /opt/omb/app/logs/hourly.log'        # 진행 상황
gcloud compute ssh omb --zone us-central1-a --command 'cat /opt/omb/app/reports/full_v2/summary.md'  # 결과
```
