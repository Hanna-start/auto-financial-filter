#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""한국 스크리너 백테스트 — "과거 그 시점에 이 기준으로 골랐다면 다음 분기까지 어땠나".

시점 처리(미래 정보 차단):
  - 재무: 각 리밸런싱일에 '이미 공시됐을' 보고서만 사용. 법정 제출기한 기준
    1Q(11013)=5/15, 반기(11012)=8/14, 3Q(11014)=11/14, 사업보고서(11011)=다음해 3/31.
    리밸런싱일은 기한 직후: 5/20, 8/20, 11/20, 4/5 (휴장이면 다음 거래일).
  - 유동성: 리밸런싱일 '전날까지' 20거래일 평균 거래대금(종가×거래량 근사) ≥ 100억원.
  - 매수: 리밸런싱일 종가. 다음 리밸런싱일 종가까지 보유. 동일 가중. 수익률=FDR 일별 등락률 누적
    (가격 수익률, 배당 제외).

변형:
  - A(현행): engine.KR_CRITERIA 그대로(이익피크 16분기 이력 요구). DB 이력이 2022Q1부터라
    16분기는 2026-04 이후 시점에서야 충족 가능 → 그 전 기간은 후보 0(현금, 수익 0%)으로 기록.
  - B(피크 이력조건 없음): min_peak_quarters=0. 과거 전 기간 평가용. 나머지 기준은 현행과 같음.

비교 대상: 코스피/코스닥 지수, 같은 명단 중 유동성 통과 종목 동일가중.

한계(결과 해석 시 반드시 함께 볼 것):
  - 생존 편향: 재무 DB와 명단이 '2026년 현재 상장사'뿐이라 그 사이 상장폐지된 회사는 후보가 될 수 없다.
    → 전략·동일가중 비교군 모두 낙관 쪽으로 치우친다(지수는 이 편향이 없음).
  - 재무 값은 DB에 적재된 값(이후 정정 반영 가능성). 실제 공시일이 아닌 법정 기한으로 시점을 근사.
  - 거래비용·세금·배당 제외. 기간이 약 3.5년(13구간)으로 짧아 통계적 결론을 내기 어렵다.
"""
import json, os, sqlite3, sys
from dataclasses import replace
from datetime import date, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import engine  # noqa: E402

PRICES = os.path.join(HERE, "cache", "prices")
DATA = engine.DATA_DIR
OUT = os.path.join(HERE, "output")
END = date(2026, 11, 30)

AVAIL = {"11013": (5, 15, 0), "11012": (8, 14, 0), "11014": (11, 14, 0), "11011": (3, 31, 1)}
REBAL_MD = [(4, 5), (5, 20), (8, 20), (11, 20)]


def available(y, r, d):
    m, dd, plus = AVAIL[r]
    return date(int(y) + plus, m, dd) < d


class PITConn:
    """engine.load_company가 쓰는 conn.execute(...).fetchall()만 흉내 — 시점 이후 보고서를 걸러 돌려준다."""
    def __init__(self, rows, d):
        self.rows = [r for r in rows if available(r[0], r[1], d)]

    def execute(self, *_):
        return self

    def fetchall(self):
        return self.rows


def load_prices(code):
    p = os.path.join(PRICES, f"{code}.csv")
    if not os.path.exists(p):
        return None
    df = pd.read_csv(p, index_col=0, parse_dates=True)
    if df.empty:
        return None
    df.index = df.index.date
    return df


def main():
    os.makedirs(OUT, exist_ok=True)
    kospi_idx, kosdaq_idx = load_prices("KS11"), load_prices("KQ11")
    cal = sorted(kospi_idx.index)                         # 거래일 달력
    def next_td(d):
        return next(x for x in cal if x >= d)
    rebal = []
    for y in range(2023, 2027):
        for m, dd in REBAL_MD:
            d = date(y, m, dd)
            if date(2023, 5, 16) <= d <= date(2026, 8, 31):
                rebal.append(next_td(d))
    rebal = sorted(rebal)
    end_td = max(x for x in cal if x <= END)
    periods = list(zip(rebal, rebal[1:] + [end_td]))

    conn = sqlite3.connect("file:" + engine.DB + "?mode=ro", uri=True)
    sql = (f"SELECT bsns_year,reprt_code,fs_div,계정,값,값_누적 FROM financials_q "
           f"WHERE corp_code=? AND 계정 IN ({engine._ACCT_PH})")
    crit = {"A_현행(피크16분기)": engine.KR_CRITERIA,
            "B_피크이력조건없음": replace(engine.KR_CRITERIA, min_peak_quarters=0)}

    summary, detail = {}, []
    for market, fname, idx in (("KOSPI", "kospi_index.json", kospi_idx),
                               ("KOSDAQ", "kosdaq_index.json", kosdaq_idx)):
        uni = json.load(open(os.path.join(DATA, fname), encoding="utf-8"))
        comp = []
        for u in uni:
            px = load_prices(u["stock_code"])
            if px is None:
                continue
            rows = conn.execute(sql, (u["corp_code"], *engine.ACCT)).fetchall()
            comp.append((u, px, rows))
        series = {k: [] for k in list(crit) + ["유동성통과_동일가중", "지수"]}
        split_flags = []
        for s, e in periods:
            picks = {k: [] for k in crit}; liq_rets = []
            for u, px, rows in comp:
                hist = px[[d < s for d in px.index]].tail(engine.TRADING_AVG_DAYS)
                if len(hist) < 10 or s not in px.index:
                    continue
                amount = float((hist["Close"] * hist["Volume"]).mean())
                hold = px[[(s < d <= e) for d in px.index]]
                if hold.empty:
                    continue
                big = hold[hold["Change"].abs() > 0.4]
                ret = float((1 + hold["Change"]).prod() - 1)
                d = engine.load_company(PITConn(rows, s), u["corp_code"])
                m = engine.compute(d) if d else None
                passed_liq = amount >= engine.KR_CRITERIA.min_trading
                if passed_liq:
                    liq_rets.append(ret)
                for k, c in crit.items():
                    if m and all(engine.screen(m, amount, c).values()):
                        picks[k].append((u["corp_name"], ret))
                        if len(big):
                            split_flags.append((market, str(s), u["corp_name"], len(big)))
            for k in crit:
                r = sum(x[1] for x in picks[k]) / len(picks[k]) if picks[k] else 0.0
                series[k].append(r)
                detail.append({"market": market, "variant": k, "start": str(s), "end": str(e),
                               "n": len(picks[k]), "ret": r,
                               "picks": [[n, round(x, 4)] for n, x in picks[k]]})
            series["유동성통과_동일가중"].append(sum(liq_rets) / len(liq_rets) if liq_rets else 0.0)
            ic = idx.loc[[d for d in idx.index if s <= d <= e], "Close"]
            series["지수"].append(float(ic.iloc[-1] / ic.iloc[0] - 1))
        def stats(rs):
            cum = 1.0
            for r in rs:
                cum *= 1 + r
            return {"누적": cum - 1, "구간별": rs}
        summary[market] = {k: stats(v) for k, v in series.items()}
        summary[market]["_split_suspect"] = split_flags
    summary["_periods"] = [[str(s), str(e)] for s, e in periods]
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump(detail, open(os.path.join(OUT, "detail.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    for market in ("KOSPI", "KOSDAQ"):
        print(market)
        for k, v in summary[market].items():
            if not k.startswith("_"):
                print(f"  {k:<16} 누적 {v['누적']*100:7.1f}%")
        print("  분할의심(일 ±40% 초과) 보유건:", len(summary[market]["_split_suspect"]))


if __name__ == "__main__":
    main()
