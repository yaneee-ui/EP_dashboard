"""★일자별실적_A_M_P_전채널_카테고리 추가.xlsx -> ep_ad_app_cat.csv 변환.

2026-11-19부터 EP APP 실적 일부가 쇼핑검색광고(광고) APP로 나뉘어 집계되고 있어서,
대시보드의 'EP + 쇼검 APP 합산' 보기(사이드바 버튼)에서 EP에 더할 금액을 만드는 원본.
(예전엔 일자별 파일 ★일자별실적_A_M_P_전채널.xlsx도 같이 썼는데, 거래액 합계가 카테고리 원본과
같아서 2026-11-30부터 카테고리 원본 하나로 전체/BPU/카테고리/신규를 모두 만든다.)

원본 특징: 피벗 형태, 머리글 5줄
  채널(광고/EP) / 지표(거래액/주문고객수) / 디바이스(A=앱, M=모바일웹, P=PC, 총계) / 당년신규여부(N/Y/총계)
  행: 결제_연도 / 결제_연월 / 영업상품카테고리명 / BPU / 결제_일자 (카테고리·BPU는 첫 행에만 있어서 ffill)
광고(쇼핑검색광고) 채널만 저장한다. 원본에 없는 기간(예: 12월 파일에는 없는 11월)은 기존 값을 보존한다.

출력 컬럼: 날짜, BPU, 카테고리, 디바이스(A/M/P), 신규(N/Y), 거래액, 주문고객수
"""
import glob
import os
import re
import sys

import pandas as pd

from raw_sanity import abort, guard

NAME = "쇼검 APP(카테고리)"
DIRS = [".", os.path.join(os.path.expanduser("~"), "Desktop", "EP+AD_dashboard")]
OUT = "ep_ad_app_cat.csv"

SRC = None
for d in DIRS:
    # ~$ 로 시작하는 건 엑셀로 열어둔 동안 생기는 잠금 파일. 이름 끝에 연도가 붙은 건(_25년, _2025) 과거 연도 파일이라 제외
    # (나중에 저장됐다고 그걸 읽으면 올해 값이 갱신되지 않고 작년 광고 APP이 합산돼 버린다)
    hits = [h for h in glob.glob(os.path.join(d, "*A_M_P*카테고리*.xlsx"))
            if not os.path.basename(h).startswith("~$") and not re.search("_(20)?[0-9]{2}년?[.]xlsx$", os.path.basename(h))]
    if hits:
        SRC = max(hits, key=os.path.getmtime)
        break
if SRC is None:
    abort(NAME, ["원본을 못 찾았어요: ★일자별실적_A_M_P_전채널_카테고리 추가.xlsx"])
with open(SRC, "rb") as f:
    if f.read(2) != b"PK":
        abort(NAME, ["정상 xlsx가 아니에요(DRM 잠금 가능성). DRM 해제 후 다시 실행해주세요."])

raw = pd.read_excel(SRC, header=None)
if list(raw.iloc[4, :5]) != ["결제_연도(YYYY)", "결제_연월(YYYYMM)", "영업상품카테고리명", "BPU", "결제_일자(YYYYMMDD)"]:
    abort(NAME, [f"머리글 위치가 예상과 달라요: {list(raw.iloc[4, :5])}"])
ch_row, met_row, dev_row, new_row = raw.iloc[1].ffill(), raw.iloc[2].ffill(), raw.iloc[3].ffill(), raw.iloc[4]
body = raw.iloc[5:].copy()
body[[2, 3]] = body[[2, 3]].ffill()
body = body[body[4].astype(str).str.fullmatch(r"\d{8}")]
dates = pd.to_datetime(body[4].astype(str), format="%Y%m%d")

parts, ep_total = {}, None
for c in range(5, raw.shape[1]):
    ch, met, dev, nw = ch_row[c], met_row[c], dev_row[c], new_row[c]
    vals = pd.to_numeric(body[c], errors="coerce").fillna(0)
    if ch == "EP" and met == "거래액" and dev == "총계":
        ep_total = vals.groupby(dates).sum()
    if ch == "광고" and dev in ("A", "M", "P") and nw in ("N", "Y"):
        parts.setdefault((dev, nw), {})[met] = vals.values
if not any(dev == "A" for dev, _ in parts):
    abort(NAME, ["광고 APP(A) 열을 못 찾았어요."])
frames = []
for (dev, nw), mets in parts.items():
    if set(mets) != {"거래액", "주문고객수"}:
        abort(NAME, [f"{dev}/{nw} 열에 거래액·주문고객수가 다 있지 않아요."])
    frames.append(pd.DataFrame({
        "날짜": dates.values, "BPU": body[3].values, "카테고리": body[2].values,
        "디바이스": dev, "신규": nw, "거래액": mets["거래액"], "주문고객수": mets["주문고객수"],
    }))
out = pd.concat(frames, ignore_index=True)
out = out[(out["거래액"] != 0) | (out["주문고객수"] != 0)]
out["거래액"] = out["거래액"].round(0)

# 날짜 밀림·일부만 받아진 파일 확인: 같은 원본의 EP 합계를 대시보드 EP실적과 날짜별로 대조
if ep_total is not None and os.path.exists("ep_traffic.csv"):
    tr = pd.read_csv("ep_traffic.csv", parse_dates=["날짜"])
    ref = tr[(tr["BPU"] == "Total") & (tr["회원구분"] == "전체")].set_index("날짜")["거래액"]
    ratio = (ep_total / ref.reindex(ep_total.index)).dropna()
    bad = ratio[(ratio - 1).abs() > 0.05]
    if len(bad):
        print("⚠️ 원본의 EP 거래액이 EP실적과 5% 넘게 다른 날짜가 있어요:",
              {f"{d:%m/%d}": round(float(r), 3) for d, r in bad.items()})

guard(NAME, OUT, out, dims=["BPU", "카테고리"])

if os.path.exists(OUT):
    old = pd.read_csv(OUT, parse_dates=["날짜"])
    kept = old[(old["날짜"] < out["날짜"].min()) | (old["날짜"] > out["날짜"].max())]
    if len(kept):
        print(f"원본에 없는 기간의 기존 {len(kept):,}행({kept['날짜'].min():%m/%d}~{kept['날짜'].max():%m/%d})은 보존했어요.")
        out = pd.concat([kept, out], ignore_index=True)
out = out.sort_values(["날짜", "BPU", "카테고리", "디바이스", "신규"]).reset_index(drop=True)
out.to_csv(OUT, index=False, encoding="utf-8-sig")

print(f"원본: {SRC}")
print(f"저장: {OUT}, shape={out.shape}, 날짜 {out['날짜'].min():%Y-%m-%d} ~ {out['날짜'].max():%Y-%m-%d}, "
      f"카테고리 {out['카테고리'].nunique()}개, BPU {sorted(out['BPU'].unique())}")
print("광고 APP 거래액(최근 10일, 백만원):")
print((out[out["디바이스"] == "A"].groupby("날짜")["거래액"].sum().tail(10) / 1e6).round(1).to_string())
