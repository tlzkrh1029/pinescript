# pinescript

TradingView에서 사용하는 Pine Script 지표를 보관하는 저장소입니다. 지표마다 폴더를 하나씩 두고, 폴더 안의 README에 계산 방식과 데이터 출처, 변경 이력을 기록합니다.

| 폴더 | 지표 | 설명 |
|---|---|---|
| [`cost-per-transaction`](cost-per-transaction/) | BTC Cost per Transaction (`BTC %ex`) | 채굴자 수익 ÷ 트랜잭션 수를 정규화하고 이동평균 3개로 표시합니다. |
| [`1-125-flow-v2`](1-125-flow-v2/) | Crypto Flow v2 (`Flow v2 (1-10)` 등 4개) | **권장 버전입니다.** 시가총액 순위 구간별 코인의 기준 시각 이후·최근 60분 상대 강도를 순위표와 강조 선으로 보여 주고, 네 순위표를 차트 오른쪽에 같은 격자로 쌓습니다. 숫자 칸은 히트맵 바탕으로 강약을 보여 줍니다. |
| [`1-125-flow`](1-125-flow/) | Crypto Ranks 1-10 / 11-50 / 51-100 / 101-125 | 이전 버전입니다. 시가총액 순위 구간의 코인들을 호스트 차트 위에 겹쳐 그리고, 보이는 구간의 등락률을 순위표로 보여 줍니다. 새로 설치할 때는 `1-125-flow-v2`를 쓰세요. |
| [`td-sequential`](td-sequential/) | TD Sequential (`TD Seq`) | DeMark의 셋업 9와 카운트다운 13을 차트에 숫자로 표시하고 TDST 선을 그립니다. |
| [`td-research-v6`](td-research-v6/) | TD Research v6 | Kidze 차트 연구 기반의 Sequential·Combo·Aggressive 후보를 표시하며, 9·13 확대와 꼬리 바깥 라벨 배치를 적용한 연구판입니다. |
| [`nvt-signal`](nvt-signal/) | NVT - Network Value to Transactions (`NVT`) | gliderfund의 보호 스크립트 "NVT (original)"을 Pine v6로 재구성했습니다. blockchain.com 거래량을 쓰는 v1과 Glassnode 전송량을 쓰는 v2가 있으며, README에 검증 결과와 2026-11 리페인트 원인을 정리했습니다. |
| [`upper-wick-trendline`](upper-wick-trendline/) | Upper Wick Auto Trendline (`UW Trendline`) | 분실한 자동 추세선 스크립트를 그 스크립트가 그렸던 선 20개의 기록과 사용하던 사람의 기억으로 역추적해서 Pine v6로 다시 작성했습니다. 새 스윙 고점(좌우 12봉보다 고가가 높은 봉)이 바로 앞의 스윙 고점보다 낮을 때마다 하락 추세선을 만듭니다. 선마다 두 고점에서 아래로 내려가는 기둥 한 쌍을 그리고, 두 고점을 잇는 선분과 그 오른쪽으로 이어지는 연장점도 그립니다. 기둥을 표시할지, 선분과 연장점을 표시할지는 설정에서 따로 정할 수 있습니다. 지나간 선도 차트에 남겨 둡니다. README에 기록과의 대조 결과와 확정하지 못한 사항을 정리했습니다. 현재 버전의 코드는 2026-12-29에 TradingView 서버에서 오류 없이 컴파일되고 실행되었습니다. TradingView가 계산한 결과는 같은 규칙을 Python으로 미리 계산한 값과 같았습니다. 원본을 쓰던 사람은 같은 날에 이 지표를 차트에서 보고 원본과 거의 같아 보인다고 답했습니다. |
