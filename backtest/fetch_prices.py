#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""백테스트용 한국 일봉 수집 (FinanceDataReader 종목별 조회 → CSV 캐시).

대상: dart-audit-extractor/data의 코스피·코스닥 명단(현재 상장사 = 생존 기업만).
기간: 2023-04-01 ~ 2026-11-30. 이미 받은 종목은 건너뛴다(재실행 = 이어받기).
지수: KS11(코스피), KQ11(코스닥).
"""
import json, os, sys, time
import FinanceDataReader as fdr

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "cache", "prices")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import DATA_DIR as DATA  # noqa: E402
START, END = "2023-04-01", "2026-11-30"


def main():
    os.makedirs(OUT, exist_ok=True)
    codes = []
    for f in ("kospi_index.json", "kosdaq_index.json"):
        codes += [r["stock_code"] for r in json.load(open(os.path.join(DATA, f), encoding="utf-8"))]
    codes = ["KS11", "KQ11"] + sorted(set(codes))
    fail = []
    for i, code in enumerate(codes):
        p = os.path.join(OUT, f"{code}.csv")
        if os.path.exists(p):
            continue
        for attempt in range(3):
            try:
                df = fdr.DataReader(code, START, END)
                df.to_csv(p, encoding="utf-8")
                break
            except Exception as e:
                if attempt == 2:
                    fail.append((code, str(e)[:120]))
                time.sleep(1.5 * (attempt + 1))
        time.sleep(0.15)
        if i % 200 == 0:
            print(f"{i}/{len(codes)} fail={len(fail)}", flush=True)
    json.dump(fail, open(os.path.join(HERE, "cache", "fetch_failures.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("done", len(codes), "fail", len(fail), flush=True)


if __name__ == "__main__":
    sys.exit(main())
