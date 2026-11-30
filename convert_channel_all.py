"""전체채널별실적.csv (유입채널 x 카테고리 x 정상/이월/입점 구분별 일자별 거래액 raw)를
대시보드가 쓰는 ep_channel_all.csv.gz(날짜/구분/채널/카테고리/거래액)로 변환.

원본: UTF-16 탭 구분. 머리글 3줄 — 1행 'AF대분류명 / 영업상품카테고리명' 라벨, 2행 유입채널(광고/제휴/직접/
EP/PUSH), 3행 카테고리. 데이터 행은 결제_연도 / 정상이월구분명(정상·이월·입점) / 결제_일자(YYYYMMDD) /
채널×카테고리 거래액(빈칸 = 0).
(2026-11-30부터 카테고리 아래에 디바이스(A/M/P)가 한 줄 더 있는 머리글 4줄 형식도 받는다 — 디바이스는 합쳐서 저장.
 여기 '광고'는 모든 광고라서 광고 A를 쇼핑검색광고 APP으로 보면 안 된다.) 구분 3개는 서로 겹치지 않아서 합치면 전체.
(명품실적(순금+실버/순금제외).csv 와 달리 26년 9월 기준 카테고리 정의 그대로의 raw라 여기 '명품'은
쥬얼리 포함 여부가 날짜에 따라 다를 수 있어요 — 명품만 정확히 보려면 13번 화면의 명품 raw를 쓰세요.)
"""
import pandas as pd
from raw_sanity import abort, guard

SRC = "전체채널별실적.csv"
OUT = "ep_channel_all.csv.gz"
KINDS = {"정상", "이월", "입점"}

try:
    raw = pd.read_csv(SRC, sep="\t", encoding="utf-16", header=None, dtype=str)
except Exception as e:
    abort("전체채널별실적", [f"'{SRC}'을 읽을 수 없어요 ({type(e).__name__}) — UTF-16 탭 구분 CSV가 맞는지 확인하세요."])

problems = []
# 마지막 머리글 줄 위치: 예전 형식 = 3번째 줄(카테고리), 디바이스 포함 형식 = 4번째 줄(A/M/P)
H = next((i for i in (2, 3) if raw.shape[0] > 10 and raw.shape[1] > 10
          and raw.iloc[i, 1] == "정상이월구분명" and raw.iloc[i, 2] == "결제_일자(YYYYMMDD)"), None)
if H is None or (H == 3 and not set(raw.iloc[3, 3:].dropna()) <= {"A", "M", "P"}):
    abort("전체채널별실적", [
        "머리글이 예상과 달라요 (3번째 줄 또는 4번째 줄이 '결제_연도 / 정상이월구분명 / 결제_일자 / ...'여야 해요).",
        f"읽힌 3~4번째 줄 앞부분: {raw.iloc[2:4, :4].values.tolist()}",
    ])

channels = raw.iloc[1, 3:].ffill().tolist()
cats = (raw.iloc[2, 3:].ffill() if H == 3 else raw.iloc[2, 3:]).tolist()
body = raw.iloc[H + 1:].copy()
body = body[body[2].str.fullmatch(r"\d{8}", na=False)]
unknown = set(body[1].dropna()) - KINDS
if unknown:
    problems.append(f"정상/이월/입점이 아닌 구분이 있어요: {sorted(unknown)}")
if body.empty:
    abort("전체채널별실적", ["일자 행이 없어요."])
body["날짜"] = pd.to_datetime(body[2], format="%Y%m%d")
dup = body.duplicated(["날짜", 1]).sum()
if dup:
    problems.append(f"같은 날짜·구분이 {dup}행 중복돼 있어요.")
per_kind = body.groupby(1)["날짜"].nunique()
if per_kind.nunique() > 1:
    problems.append(f"구분별 일수가 달라요: {per_kind.to_dict()} — 일부 구분이 빠졌을 수 있어요.")
if problems:
    abort("전체채널별실적", problems)

vals = body.iloc[:, 3:3 + len(channels)].apply(lambda s: pd.to_numeric(s.str.replace(",", "", regex=False), errors="coerce"))
# 열 번호를 같이 넣어서 (디바이스별로) 같은 채널·카테고리 열이 여러 개여도 겹치지 않게 한 뒤 합친다
vals.columns = pd.MultiIndex.from_arrays([channels, cats, range(len(cats))], names=["채널", "카테고리", "열"])
vals.index = pd.MultiIndex.from_arrays([body["날짜"], body[1]], names=["날짜", "구분"])
long = vals.stack(["채널", "카테고리", "열"], future_stack=True).dropna().rename("거래액").reset_index()
long = long.groupby(["날짜", "구분", "채널", "카테고리"], as_index=False)["거래액"].sum()
long = long[long["거래액"] != 0]
long["거래액"] = long["거래액"].round().astype("int64")
out_df = long.sort_values(["날짜", "구분", "채널", "카테고리"]).reset_index(drop=True)

guard("전체채널별실적", OUT, out_df, dims=["구분", "채널", "카테고리"])
out_df.to_csv(OUT, index=False, encoding="utf-8-sig", compression="gzip")

print(f"저장 완료: {OUT}, shape={out_df.shape}")
print("날짜 범위:", out_df["날짜"].min(), "~", out_df["날짜"].max())
print("거래액 합계(채널별):", {c: f"{v:,.0f}" for c, v in out_df.groupby("채널")["거래액"].sum().items()})
print("거래액 합계(구분별):", {c: f"{v:,.0f}" for c, v in out_df.groupby("구분")["거래액"].sum().items()})
