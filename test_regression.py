"""
회귀 테스트: 핵심 계산 로직이 여전히 정확한지 확인.

실행: python3 test_regression.py
(pytest 설치돼 있으면 `pytest test_regression.py`로도 실행 가능 — assert 기반이라 호환됨)

이 테스트들은 실제 회사 데이터 없이도 항상 돌아가도록, 손으로 검증 가능한 합성(synthetic)
데이터로 구성했다. 2026-08-13에 실제로 발견/수정했던 버그들을 재현하는 케이스 위주:
  - 부분기간(진행 중인 주/월) raw_daily 절삭 문제 (raw_cutoff_date)
  - CR/객단가 단순평균 금지 원칙
  - 컨버터의 병합 셀(ffill) 문제

새 기능을 추가하거나 기존 계산 로직을 건드릴 때마다 이 스크립트를 돌려서, 예전에
잡았던 버그가 다시 생기지 않았는지 확인하는 용도.
"""
import sys
import os
import io
import pandas as pd
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

PASS, FAIL = [], []


def check(name, condition, detail=""):
    if condition:
        PASS.append(name)
        print(f"  \u2705 {name}")
    else:
        FAIL.append(name)
        print(f"  \u274c {name}  {detail}")


def _load_app_functions(*names):
    """app.py는 최상단에 st.set_page_config() 등 Streamlit 전용 코드가 있어서 그냥
    import하면 에러가 난다 — 필요한 함수 소스만 추출해서 격리된 네임스페이스에서 실행.
    함수들이 app.py와 dashboard_helpers.py(리팩토링으로 분리됨) 양쪽에 나뉘어 있을 수
    있어서, 이름을 먼저 app.py에서 찾고 없으면 dashboard_helpers.py에서 찾는다."""
    app_path = os.path.join(_HERE, "app.py")
    helpers_path = os.path.join(_HERE, "dashboard_helpers.py")
    with open(app_path, encoding="utf-8") as f:
        app_src = f.read()
    helpers_src = ""
    if os.path.exists(helpers_path):
        with open(helpers_path, encoding="utf-8") as f:
            helpers_src = f.read()
    from utils import (
        UNIT_CONFIG, compute_kpi_deltas, raw_cutoff_date, _partial_last_period, _match_mean,
        pct_delta_safe, metric_kpi_stats, metric_period_series,
    )
    ns = {
        "pd": pd, "np": np, "io": io,
        "metric_kpi_stats": metric_kpi_stats, "metric_period_series": metric_period_series,
        "UNIT_CONFIG": UNIT_CONFIG, "compute_kpi_deltas": compute_kpi_deltas,
        "raw_cutoff_date": raw_cutoff_date, "_partial_last_period": _partial_last_period,
        "_match_mean": _match_mean, "pct_delta_safe": pct_delta_safe,
        "BPU_GROUPS": {"자사": ["e-영업1", "e-영업2"], "입점": ["e-영업3", "e-영업4"]},
    }
    for name in names:
        for src in (app_src, helpers_src):
            if f"def {name}" in src:
                start = src.index(f"def {name}")
                nxt_candidates = [i for i in (src.find("\ndef ", start + 10),) if i != -1]
                nxt = min(nxt_candidates) if nxt_candidates else len(src)
                exec(src[start:nxt], ns)
                break
        else:
            raise ValueError(f"함수 '{name}'을 app.py/dashboard_helpers.py 어디서도 못 찾음")
    return ns


# ============================================================
# 1. raw_cutoff_date: 절삭 기준이 기간의 '시작'이 아니라 '끝'인지
#    (2026-08-13 버그: 기준시점=주의 월요일 라벨인데 그 날짜까지만 잘라서,
#     이미 존재하는 화/수요일 데이터까지 버려지고 있었음)
# ============================================================
def test_raw_cutoff_date():
    print("\n[1] raw_cutoff_date — 절삭 기준")
    from utils import raw_cutoff_date
    check(
        "주별: 월요일 -> 그 주 일요일까지",
        raw_cutoff_date(pd.Timestamp("2026-08-10"), "주별") == pd.Timestamp("2026-08-16"),
    )
    check(
        "월별: 1일 -> 그 달 말일까지",
        raw_cutoff_date(pd.Timestamp("2026-08-01"), "월별") == pd.Timestamp("2026-08-31"),
    )
    check(
        "월마감: 1일 -> 그 달 말일까지",
        raw_cutoff_date(pd.Timestamp("2026-08-01"), "월마감") == pd.Timestamp("2026-08-31"),
    )
    check(
        "일별: 그대로(당일)",
        raw_cutoff_date(pd.Timestamp("2026-08-10"), "일별") == pd.Timestamp("2026-08-10"),
    )


# ============================================================
# 2. compute_kpi_deltas: 부분기간(진행 중인 주) — 실제 존재하는 날짜를 다 써야 함
# ============================================================
def test_partial_week_uses_all_available_days():
    print("\n[2] 부분주(진행 중인 주) — 있는 날짜를 다 써야 함")
    from utils import compute_kpi_deltas, raw_cutoff_date

    dates = pd.date_range("2025-01-01", "2026-08-12")  # 그 주는 8/10~12까지만 존재(3일)
    np.random.seed(1)
    vals = pd.Series(np.random.randint(10_000_000, 20_000_000, len(dates)), index=dates)
    sel = pd.Timestamp("2026-08-10")  # "8월 2주차" 라벨(그 주의 월요일)

    series = vals.resample("W-SUN").mean()
    series.index = series.index - pd.Timedelta(days=6)
    series = series[series.index <= sel]
    raw = vals[vals.index <= raw_cutoff_date(sel, "주별")]
    stats = compute_kpi_deltas(series, "주별", raw_daily=raw)

    expected = vals.loc[["2026-08-10", "2026-08-11", "2026-08-12"]].mean()
    check(
        "3일(8/10~12) 평균을 정확히 씀",
        abs(stats["current"] - expected) < 0.01,
        f"got={stats['current']}, expected={expected}",
    )

    # 예전 버그(선택시점까지만 절삭)와 비교 — 다른 값이 나와야 "버그가 있었다"가 재현됨
    raw_buggy = vals[vals.index <= sel]
    stats_buggy = compute_kpi_deltas(series, "주별", raw_daily=raw_buggy)
    check(
        "예전 버그 방식(월요일까지만 절삭)은 다른 값 -> 지금 방식이 실제로 다르게 동작함을 확인",
        stats_buggy["current"] != stats["current"],
        f"buggy={stats_buggy['current']}, fixed={stats['current']}",
    )


def test_complete_week_uses_full_average():
    print("\n[3] 완성된 주(7일 전부 존재) — 억지로 하루만 쓰면 안 됨")
    from utils import compute_kpi_deltas, raw_cutoff_date

    dates = pd.date_range("2025-01-01", "2026-08-16")  # 그 주 일요일까지 전부 존재
    np.random.seed(1)
    vals = pd.Series(np.random.randint(10_000_000, 20_000_000, len(dates)), index=dates)
    sel = pd.Timestamp("2026-08-10")

    series = vals.resample("W-SUN").mean()
    series.index = series.index - pd.Timedelta(days=6)
    series = series[series.index <= sel]
    raw = vals[vals.index <= raw_cutoff_date(sel, "주별")]
    stats = compute_kpi_deltas(series, "주별", raw_daily=raw)

    expected = vals.loc[pd.date_range("2026-08-10", "2026-08-16")].mean()
    check(
        "7일 전체 평균과 일치(부분기간으로 왜곡 안 됨)",
        abs(stats["current"] - expected) < 0.01,
        f"got={stats['current']}, expected={expected}",
    )


# ============================================================
# 3. CR/객단가: 비율 지표는 날짜별 단순평균이 아니라 분자/분모 합산 후 재계산
# ============================================================
def test_ratio_metric_no_naive_average():
    print("\n[4] 비율 지표(CR/객단가) — 단순평균 금지 원칙 (수치로 확인)")
    gmv = pd.Series([100000, 300000, 50000])  # 거래액
    cnt = pd.Series([10, 10, 5])              # 구매객수
    daily_aov = gmv / cnt                     # 날짜별 객단가
    naive_avg = daily_aov.mean()              # 잘못된 방식: 날짜별 값의 평균
    correct_aov = gmv.sum() / cnt.sum()       # 올바른 방식: 합산 후 재계산
    check(
        "단순평균과 올바른 계산이 실제로 달라짐을 확인(그래서 원칙이 중요함)",
        abs(naive_avg - correct_aov) > 1,
        f"naive={naive_avg:.0f}, correct={correct_aov:.0f}",
    )
    print(f"     참고: 단순평균={naive_avg:.0f} / 올바른 값={correct_aov:.0f} (차이 {naive_avg - correct_aov:+.0f})")


def test_bpu_weekly_report_aov_matches_gmv_over_count():
    print("\n[5] 6번 페이지(주간보고) 객단가가 거래액/구매객수와 정확히 일치하는지")
    ns = _load_app_functions(
        "aggregate_traffic", "exclude_ff_brand", "compute_bpu_comparison_rows",
        "compute_category_yoy_rows", "build_weekly_report_excel",
    )
    build_weekly_report_excel = ns["build_weekly_report_excel"]
    compute_bpu_comparison_rows = ns["compute_bpu_comparison_rows"]

    dates = pd.date_range("2025-01-01", "2026-07-31")
    np.random.seed(2)
    rows = []
    for bpu in ["e-영업1", "e-영업2", "e-영업3", "e-영업4"]:
        for seg in ["전체", "회원", "신규", "기존"]:  # 새로 추가한 지표(회원UV 등) 검증하려면 이 세그먼트들이 있어야 함
            for d in dates:
                trf = np.random.randint(1000, 2000)
                cnt = np.random.randint(50, 150)
                gmv = cnt * np.random.randint(50000, 150000)
                rows.append({"날짜": d, "BPU": bpu, "회원구분": seg, "트래픽": trf, "거래액": gmv, "구매객수": cnt})
    df_traffic = pd.DataFrame(rows)
    tot = df_traffic.groupby(["날짜", "회원구분"], as_index=False)[["트래픽", "거래액", "구매객수"]].sum()
    tot["BPU"] = "Total"
    df_traffic = pd.concat([df_traffic, tot], ignore_index=True)
    df_traffic["CR"] = (df_traffic["구매객수"] / df_traffic["트래픽"] * 100).where(df_traffic["트래픽"] > 0, 0)
    df_traffic["객단가"] = (df_traffic["거래액"] / df_traffic["구매객수"]).where(df_traffic["구매객수"] > 0, 0)
    df_category = pd.DataFrame(columns=["날짜", "BPU", "카테고리", "브랜드", "회원구분", "거래액"])

    _, left_df, _ = build_weekly_report_excel(
        "월별", pd.Timestamp("2026-07-31"), df_traffic, df_category, "전체", False
    )

    # 반올림된 표 숫자로 역산하면 반올림 오차가 정상적으로 발생하므로(실데이터로도 확인했던
    # 부분), 표 숫자가 아니라 반올림 전 정밀값끼리 직접 비교한다.
    _bpu_rows, _, _ = compute_bpu_comparison_rows(df_traffic, "월별", pd.Timestamp("2026-07-31"))
    gmv_stats = [r for r in _bpu_rows if r["metric_label"] == "거래액(순결제)" and r["bpu"] == "Total"][0]["stats"]
    cnt_stats = [r for r in _bpu_rows if r["metric_label"] == "구매객수" and r["bpu"] == "Total"][0]["stats"]
    _precise_aov = gmv_stats["current"] / cnt_stats["current"]
    _table_aov = left_df[(left_df["구분"] == "전체") & (left_df["지표"] == "객단가")][
        [c for c in left_df.columns if c.endswith("년")][-1]
    ].iloc[0]
    check(
        "정밀 거래액/구매객수 값으로 계산한 객단가와 표의 객단가가 일치(반올림 오차 이내)",
        abs(_precise_aov - _table_aov) < 1,
        f"정밀계산={_precise_aov:.4f}, 표={_table_aov}",
    )
    check("객단가가 '객단가' 지표 행 자체로도 존재", "객단가" in left_df["지표"].values)
    check(
        "주간보고 양식 지표(회원UV/기존UV/기존거래액/신규UV/신규거래액/신규구매객수)가 다 있음",
        {"회원UV", "기존UV", "기존거래액", "신규UV", "신규거래액", "신규구매객수"}.issubset(set(left_df["지표"].values)),
        f"실제 지표들: {sorted(left_df['지표'].unique())}",
    )
    _wk_order = list(dict.fromkeys(left_df["지표"]))
    check(
        "주간보고 엑셀 지표 순서: ...객단가 → 회원UV → 기존UV → 기존거래액 → 신규UV → 신규거래액 → 신규구매객수 (회원거래액 없음)",
        _wk_order[-6:] == ["회원UV", "기존UV", "기존거래액", "신규UV", "신규거래액", "신규구매객수"] and "회원거래액" not in _wk_order,
        f"실제 순서: {_wk_order}",
    )


# ============================================================
# 3b. CR/객단가는 항상 분자합/분모합 (일별 비율 평균 금지) — metric_kpi_stats
# ============================================================
def test_metric_kpi_stats_ratio_of_sums():
    print("\n[5b] metric_kpi_stats — CR/객단가는 합계 기준 (일별 평균 아님)")
    from utils import metric_kpi_stats
    dates = pd.date_range("2026-08-03", "2026-08-12")  # 월요일부터 10일 (진행 중인 8월)
    traffic = [100, 1000, 100, 1000, 100, 1000, 100, 1000, 100, 1000]
    buyers = [10, 10, 10, 10, 10, 10, 10, 10, 10, 10]
    gmv = [t * 100 for t in buyers]
    df = pd.DataFrame({"날짜": dates, "트래픽": traffic, "구매객수": buyers, "거래액": gmv})
    df["CR"] = df["구매객수"] / df["트래픽"] * 100
    st_ = metric_kpi_stats(df, "CR", "월별", pd.Timestamp("2026-08-31"))
    expected = sum(buyers) / sum(traffic) * 100
    naive = df["CR"].mean()
    check(
        "월별 CR = 구매객수합/트래픽합 (일별 CR 평균과 달라야 함)",
        st_ is not None and abs(st_["current"] - expected) < 1e-6 and abs(expected - naive) > 1,
        f"계산={st_['current']:.3f} 기대={expected:.3f} 단순평균={naive:.3f}",
    )
    st_d = metric_kpi_stats(df, "객단가", "월별", pd.Timestamp("2026-08-31"))
    check(
        "월별 객단가 = 거래액합/구매객수합",
        st_d is not None and abs(st_d["current"] - sum(gmv) / sum(buyers)) < 1e-6,
        f"{st_d['current'] if st_d else None}",
    )


# ============================================================
# 4. 컨버터: 병합 셀(ffill) 처리 — 2026-08-13에 발견한 버그 재현
# ============================================================
def test_converter_ffill_merged_cells():
    print("\n[6] 컨버터 — 병합 셀(ffill) 처리")
    converter_path = os.path.join(_HERE, "converter_app.py")
    if not os.path.exists(converter_path):
        print("  \u26a0\ufe0f  converter_app.py 없음 — 건너뜀")
        return
    with open(converter_path, encoding="utf-8") as f:
        src = f.read()

    ns = {"pd": pd, "io": io}
    for fn in ["_pivot_traffic", "detect_file_type", "convert_ep_traffic", "_convert_traffic_old", "_convert_traffic_new"]:
        start = src.index(f"def {fn}")
        nxt = src.index("\ndef ", start + 10)
        exec(src[start:nxt], ns)
    _convert_traffic_old = ns["_convert_traffic_old"]

    # "구 구조" 병합 셀 합성 데이터 (BPU만 매 행 값이 있고 나머지 라벨은 병합 셀처럼 비어있음)
    rows = [
        [None, "회원구분", "신규구분1", "신규구분2", "구분", "BPU", "2026-08-10", "2026-08-11"],
        ["트래픽", "전체", "전체", "전체", "전체", "전체", 1000, 1100],
        [None, None, None, None, "기본", "전체", 900, 950],
        [None, None, None, None, None, "e-영업1", 400, 420],
        [None, None, None, None, None, "e-영업2", 500, 530],
    ]
    df = pd.DataFrame(rows)
    result_df = _convert_traffic_old(df, is_xlsx=False)

    e1 = result_df[(result_df["BPU"] == "e-영업1") & (result_df["회원구분"] == "전체")]
    check("e-영업1 데이터가 (병합 셀 무시하고) 정상 추출됨", not e1.empty)
    if not e1.empty:
        r = e1[e1["날짜"] == "2026-08-10"]
        check(
            "e-영업1의 8/10 트래픽 값이 정확히 400",
            not r.empty and r.iloc[0]["트래픽"] == 400,
            f"got={r['트래픽'].tolist() if not r.empty else 'EMPTY'}",
        )


# ============================================================
# 5. pct_delta_safe: 전년값이 음수일 때 부호가 뒤집히는 문제 — 2026-08-14 발견 버그
# ============================================================
def test_pct_delta_safe_handles_negative_base():
    print("\n[7] pct_delta_safe — 분모(전년값)가 음수일 때도 부호가 직관적으로 맞는지")
    from utils import pct_delta_safe

    # 실제로 발견된 버그: 작년 반품/취소로 거래액이 마이너스였고, 올해는 플러스로
    # 전환(명백한 개선)인데, 기존 공식은 이걸 "-405%"(하락)로 보여줬음.
    d = pct_delta_safe(12619364, -4137818)
    check(
        "적자->흑자 전환은 양수(개선)로 표시돼야 함",
        d is not None and d > 0,
        f"got={d}",
    )
    check("그 크기도 정확히 405.0%", d is not None and abs(d - 405.0) < 0.1, f"got={d}")

    # 반대 방향(흑자->적자 전환)도 확인 — 이건 음수(악화)로 나와야 정상
    d2 = pct_delta_safe(-5, 10)
    check("흑자->적자 전환은 음수(악화)로 표시돼야 함", d2 is not None and d2 < 0, f"got={d2}")

    # 둘 다 양수인 일반적인 경우는 기존 공식과 완전히 동일해야 함(회귀 없음)
    d3 = pct_delta_safe(15, 10)
    check("일반적인 경우(둘 다 양수)는 기존 공식과 동일", d3 is not None and abs(d3 - 50.0) < 0.001, f"got={d3}")


# ============================================================
# 6. render_line_chart: 전년 데이터가 통째로 없을 때(object dtype) 크래시 안 나는지
#    — 2026-08-14 발견 버그 ("TypeError: bad operand type for abs(): 'NoneType'")
# ============================================================
def test_monthly_yoy_basis():
    """월별 = 전년 동요일(끝난 달도), 월마감 = 작년 같은 달. 월이 끝나는 순간 기준이 바뀌던 버그 방지."""
    from utils import UNIT_CONFIG, metric_kpi_stats, monthly_weekday_yoy, monthly_weekday_yoy_list
    from dashboard_helpers import summary_compare_ranges, compute_luxury_monthly_yoy, coupon_weekday_yoy

    idx = pd.date_range("2025-01-01", "2026-11-30")
    rng = range(len(idx))
    df = pd.DataFrame({"날짜": idx, "거래액": [1000.0 + (i * 37) % 911 for i in rng],
                       "구매객수": [10.0 + (i * 7) % 13 for i in rng], "트래픽": [500.0 + (i * 11) % 97 for i in rng]})
    d = df.set_index("날짜")
    wd, cal = d.loc["2025-11-02":"2025-12-01"], d.loc["2025-11-01":"2025-11-30"]
    end = pd.Timestamp("2026-11-30")
    check("월별·월마감 이름", (UNIT_CONFIG["월별"]["yoy_label"], UNIT_CONFIG["월마감"]["yoy_label"]) == ("전년동요일비", "전년동월비"))
    st_ = metric_kpi_stats(df, "거래액", "월별", end)
    check("월별: 끝난 달도 전년 동요일(11/2~12/1) 일평균과 비교", abs(st_["yoy_value"] - wd["거래액"].mean()) < 1e-6)
    st_c = metric_kpi_stats(df, "거래액", "월마감", end)
    check("월마감: 작년 같은 달(11/1~11/30) 합계와 비교", abs(st_c["yoy_value"] - cal["거래액"].sum()) < 1e-6)
    st_r = metric_kpi_stats(df, "CR", "월별", end)
    check("월별 CR: 전년 동요일 구간의 분자합/분모합", abs(st_r["yoy_value"] - wd["구매객수"].sum() / wd["트래픽"].sum() * 100) < 1e-9)
    part = df[df["날짜"] <= "2026-11-29"]
    st_p = metric_kpi_stats(part, "거래액", "월별", end)
    check("월별: 진행 중인 달(~11/29)도 같은 기준(11/2~11/30)", abs(st_p["yoy_value"] - d.loc["2025-11-02":"2025-11-30", "거래액"].mean()) < 1e-6)
    check("월별: 전년 구간이 데이터 시작 전이면 비교 안 함(2025-12)", monthly_weekday_yoy(d["거래액"], "2025-12-31") is None)
    check("월별: 2026-01은 전년(2025-01-02~) 비교 가능", monthly_weekday_yoy(d["거래액"], "2026-01-31") is not None)
    check("월별 추이 그래프 전년선 = KPI 카드 전년 값",
          abs(monthly_weekday_yoy_list(df, "CR", [end])[0] - st_r["yoy_value"]) < 1e-9)
    ts = pd.Timestamp
    check("비교 구간: 월별(끝난 달) = 동요일", summary_compare_ranges("월별", end, end)[1] == (ts("2025-11-02"), ts("2025-12-01")))
    check("비교 구간: 월마감 = 작년 같은 달", summary_compare_ranges("월마감", end, end)[1] == (ts("2025-11-01"), ts("2025-11-30")))
    lux = d[["거래액"]].rename(columns={"거래액": "EP"})
    a = compute_luxury_monthly_yoy(lux, 2026, end, False, "동요일")[11]["EP"][1]
    b = compute_luxury_monthly_yoy(lux, 2026, end, False, "동일")[11]["EP"][1]
    check("명품·전체 채널 월별: 고른 비교 기준을 끝난 달에도 적용",
          abs(a - wd["거래액"].sum()) < 1e-6 and abs(b - cal["거래액"].sum()) < 1e-6)
    cp = coupon_weekday_yoy(d["구매객수"], d["거래액"], "2026-11-01", "월별", "2025-01-01", end, end)
    check("coupon_weekday_yoy: 전년 동요일 구간 합계", abs(cp[0] - wd["구매객수"].sum()) < 1e-6 and abs(cp[1] - wd["거래액"].sum()) < 1e-6)


def test_coupon_prev_same_days():
    """쿠폰 전주비·전월비: 진행 중인 주/달은 같은 일수끼리, 끝난 기간은 지난 기간 전체와 비교."""
    from dashboard_helpers import coupon_prev_same_days

    idx = pd.date_range("2025-01-01", "2026-12-31")
    cp = pd.Series([float(i) for i in range(len(idx))], index=idx)
    gm = pd.Series([1000.0 + i for i in range(len(idx))], index=idx)

    def f(p, unit, cl, gl=None):
        return coupon_prev_same_days(cp, gm, p, unit, "2025-01-01", cl, gl or cl)

    def tot(s, a, b):
        return float(s.loc[a:b].sum())

    r = f("2026-11-30", "주별", "2026-12-02")
    check("전주비: 진행 중인 주(월~수) ↔ 지난주 월~수", r[:2] == (tot(cp, "2026-11-23", "2026-11-25"), tot(gm, "2026-11-23", "2026-11-25")))
    check("전주비: 비용률 = 같은 기간 쿠폰합/거래액합", abs(r[2] - r[0] / r[1] * 100) < 1e-9)
    check("전주비: 끝난 주 ↔ 지난주 전체", f("2026-11-23", "주별", "2026-12-02")[0] == tot(cp, "2026-11-16", "2026-11-22"))
    check("전월비: 12/1~2 ↔ 11/1~2", f("2026-12-01", "월별", "2026-12-02")[0] == tot(cp, "2026-11-01", "2026-11-02"))
    check("전월비: 끝난 달(11월 30일) ↔ 지난달 전체(10월 31일)", f("2026-11-01", "월별", "2026-11-30")[0] == tot(cp, "2026-10-01", "2026-10-31"))
    check("전월비: 지난달이 더 짧으면 말일까지(3/1~30 ↔ 2/1~28)", f("2026-03-01", "월별", "2026-03-30")[0] == tot(cp, "2026-02-01", "2026-02-28"))
    r = f("2026-12-01", "월별", "2026-12-02", "2026-12-03")
    check("쿠폰·거래액 마지막 날짜가 다르면 각자 일수만큼", r[:2] == (tot(cp, "2026-11-01", "2026-11-02"), tot(gm, "2026-11-01", "2026-11-03")))
    check("지난 기간이 데이터 시작 전이면 비교 안 함", f("2025-01-01", "월별", "2025-01-10") == (None, None, None))


def test_coupon_month_yoy():
    """쿠폰 월별 전년비 = 월마감 기준(작년 같은 달). 진행 중인 달은 작년 같은 날짜까지만."""
    from dashboard_helpers import coupon_month_yoy

    idx = pd.date_range("2024-01-01", "2026-12-31")
    cp = pd.Series([float(i) for i in range(len(idx))], index=idx)
    gm = pd.Series([1000.0 + i for i in range(len(idx))], index=idx)

    def f(p, cl, gl=None, first="2025-01-01"):
        return coupon_month_yoy(cp, gm, p, first, cl, gl or cl)

    def tot(s, a, b):
        return float(s.loc[a:b].sum())

    r = f("2026-11-01", "2026-12-07")
    check("쿠폰 월별: 끝난 달 ↔ 작년 같은 달 1일~말일", r[:2] == (tot(cp, "2025-11-01", "2025-11-30"), tot(gm, "2025-11-01", "2025-11-30")))
    check("쿠폰 월별: 비용률 = 같은 기간 쿠폰합/거래액합", abs(r[2] - r[0] / r[1] * 100) < 1e-9)
    check("쿠폰 월별: 진행 중인 달(12/1~7) ↔ 작년 12/1~7", f("2026-12-01", "2026-12-07")[0] == tot(cp, "2025-12-01", "2025-12-07"))
    check("쿠폰 월별: 윤년 2월은 작년 2월 말일까지(2025-02 ↔ 2024-02-29)",
          f("2025-02-01", "2025-03-05", first="2024-01-01")[0] == tot(cp, "2024-02-01", "2024-02-29"))
    r = f("2026-12-01", "2026-12-06", "2026-12-07")
    check("쿠폰 월별: 쿠폰·거래액 마지막 날짜가 다르면 각자 날짜까지",
          r[:2] == (tot(cp, "2025-12-01", "2025-12-06"), tot(gm, "2025-12-01", "2025-12-07")))
    check("쿠폰 월별: 작년 달이 데이터 시작 전이면 비교 안 함", f("2025-12-01", "2026-12-07") == (None, None, None))


def test_product_concat_keeps_new_existing_rows():
    """상품 데이터: 같은 상품의 신규(Y)/기존(N) 두 줄은 모두 남고, 파일이 겹치는 키만 현재 파일 우선."""
    from data_loader import concat_prefer_later, load_product_data

    k = ["날짜", "상품코드"]
    old = pd.DataFrame({"날짜": ["2026-08-31"] * 3 + ["2026-09-01"], "상품코드": ["A", "A", "B", "A"],
                        "신규여부": ["N", "Y", "N", "N"], "거래액": [100, 10, 5, 999]})
    new = pd.DataFrame({"날짜": ["2026-09-01"] * 2, "상품코드": ["A", "A"], "신규여부": ["N", "Y"], "거래액": [200, 20]})
    r = concat_prefer_later([old, new], k)
    check("상품: 신규/기존 두 줄이 모두 남음", r[r["날짜"] == "2026-08-31"]["거래액"].sum() == 115)
    check("상품: 겹치는 날은 현재 파일 값만", r[r["날짜"] == "2026-09-01"]["거래액"].sum() == 220)
    check("상품: 파일이 하나면 그대로", len(concat_prefer_later([old], k)) == len(old))

    raw = pd.concat([pd.read_csv(f) for f in ("ep_product_archive.csv.gz", "ep_product.csv.gz") if os.path.exists(f)])
    got = load_product_data()["거래액"].astype("float64").sum()
    check("상품: 로더 거래액 합 = 저장 파일 합", abs(got / raw["거래액"].sum() - 1) < 1e-5, f"{got:,.0f} vs {raw['거래액'].sum():,.0f}")


def test_monitor_uv_per_item():
    """주간 모니터링 '전시 상품당 유입'은 EP실적 UV / EP채널 전시상품수 (EP채널 UV 아님)."""
    from dashboard_helpers import compute_weekly_monitor

    idx = pd.date_range("2025-01-01", "2026-12-06")
    rows = []
    for b in ("Total", "e-영업1", "e-영업2", "e-영업3", "e-영업4"):
        rows.append(pd.DataFrame({"날짜": idx, "BPU": b, "회원구분": "전체", "트래픽": 1000.0, "구매객수": 1.0}))
    tr = pd.concat(rows)
    ep = pd.concat([pd.DataFrame({"날짜": idx, "BPU": b, "원부매칭여부": "Total", "최저가여부": "Total",
                                  "평균 EP 전시 상품수": 500.0, "평균 EP UV": 1.0})
                    for b in ("Total", "e-영업1", "e-영업2", "e-영업3", "e-영업4")])
    r = compute_weekly_monitor(tr, ep, None, last_date=idx[-1])
    v = {(x["지표"], x["구분"]): x["값"][-1] for x in r["rows"]}
    check("상품당 유입(전체) = EP실적 UV 1000 / 상품 500 = 2.0 (EP채널 UV 아님)", abs(v[("전시 상품당 유입", "전체")] - 2.0) < 1e-9)
    check("상품당 유입(입점) = e3+e4 합산", abs(v[("전시 상품당 유입", "입점")] - 2.0) < 1e-9)
    r2 = compute_weekly_monitor(tr, ep[ep["날짜"] <= "2026-12-02"], None, last_date=idx[-1])
    v2 = {(x["지표"], x["구분"]): x["값"][-1] for x in r2["rows"]}
    check("EP채널이 늦으면 둘 다 있는 날짜만 계산", abs(v2[("전시 상품당 유입", "전체")] - 2.0) < 1e-9)


def test_period_notes_deeplink():
    """딥링크 이슈(11/30~12/3 16시)는 매체·카테고리와 무관하게 모든 일별 그래프에서 기간 메모로 나온다."""
    import ast
    src = open("dashboard_helpers.py", encoding="utf-8").read()
    i = src.index("DASHBOARD_PERIOD_NOTES = [")
    seg = src[i:src.index("def period_notes_for", i)]
    ns = {"pd": pd}
    exec(seg, ns)
    notes = [n for n in ns["DASHBOARD_PERIOD_NOTES"] if "딥링크" in n["label"]]
    check("딥링크 기간 메모 1건", len(notes) == 1)
    n = notes[0]
    check("기간 11/30 오후 ~ 12/3 16시", n["start"].normalize() == pd.Timestamp("2026-11-30") and n.get("start_txt") == "오후" and n["end"] == pd.Timestamp("2026-12-03 16:00"))
    check("매체·카테고리 제한 없음", not n.get("bpus") and not n.get("category"))
    for bpu, cat in (("Total", "전체"), ("e-영업2", "명품"), ("입점", "골프")):
        got = [x for x in ns["DASHBOARD_PERIOD_NOTES"] if not (x.get("bpus") and bpu not in x["bpus"]) and not (x.get("category") and cat != x["category"])]
        check(f"{bpu}/{cat}에서도 딥링크 메모 표시", any("딥링크" in x["label"] for x in got))


def test_period_note_kinds():
    """쿠폰 운영과 장애(딥링크)는 색이 다르고, 12/11 10시~12/14 10시 e-영업2 추가 쿠폰이 있다."""
    from dashboard_helpers import DASHBOARD_PERIOD_NOTES as notes, PERIOD_NOTE_STYLES as sty, period_notes_for

    check("딥링크는 issue, 나머지는 coupon", all(n.get("kind", "coupon") == ("issue" if "딥링크" in n["label"] else "coupon") for n in notes))
    check("두 종류의 음영·테두리 색이 다름", sty["coupon"]["shade"] != sty["issue"]["shade"] and sty["coupon"]["accent"] != sty["issue"]["accent"])
    dec = [n for n in period_notes_for("e-영업2", "전체") if n["start"] == pd.Timestamp("2026-12-11 10:00")]
    check("e-영업2 12/11 10시~12/14 10시 추가 쿠폰", len(dec) == 1 and dec[0]["end"] == pd.Timestamp("2026-12-14 10:00"))


def test_render_line_chart_handles_missing_yoy_data():
    print("\n[8] render_line_chart — 전년 데이터가 전부 없어도 안 죽는지")
    # render_line_chart는 리팩토링으로 dashboard_helpers.py에 있음 (app.py에 없으면
    # 거기서 찾는다 — 두 파일 다 지원해서 리팩토링 전후 어느 쪽이든 통과하게 함).
    app_path = os.path.join(_HERE, "app.py")
    helpers_path = os.path.join(_HERE, "dashboard_helpers.py")
    with open(app_path, encoding="utf-8") as f:
        app_src = f.read()
    src = app_src
    if "DASHBOARD_EVENTS = [" not in src and os.path.exists(helpers_path):
        with open(helpers_path, encoding="utf-8") as f:
            src = f.read()
    start = src.index("DASHBOARD_EVENTS = [")
    end = src.index("\ndef render_donut_chart")
    func_src = src[start:end]

    class _FakeSt:
        def info(self, *a, **k): pass
        def altair_chart(self, chart, **k): pass
        def caption(self, txt): pass

    # render_donut_chart 앞에 있는 다른 헬퍼 함수들이 이 추출 범위에 같이 딸려 들어오는데,
    # 그 함수들이 참조하는 BPU_GROUPS를 미리 네임스페이스에 넣어줘야 함(실제 앱에서는
    # 이미 정의돼 있어서 문제없음 — 이건 순전히 이 테스트의 추출 범위 문제).
    ns = {"pd": pd, "st": _FakeSt(), "BPU_GROUPS": {"자사": ["e-영업1", "e-영업2"], "입점": ["e-영업3", "e-영업4"]}}
    try:
        exec(func_src, ns)
    except Exception as e:
        check("render_line_chart 소스 로드", False, f"exec 실패: {e}")
        return
    render_line_chart = ns["render_line_chart"]

    dates = pd.date_range("2026-06-01", periods=5)
    # 브랜드/카테고리 조합에 작년 실적이 아예 없으면 이 컬럼이 전부 None이 되면서
    # object dtype이 되고, 예전 코드(.abs() 직접 호출)는 여기서 크래시났음.
    chart_df = pd.DataFrame(
        {"거래액": [100, 200, 150, 300, 250], "전년동요일비(전년)": [None] * 5}, index=dates
    )
    try:
        render_line_chart(chart_df, unit="일별")
        check("전년 데이터 전부 없어도 크래시 안 남", True)
    except TypeError as e:
        check("전년 데이터 전부 없어도 크래시 안 남", False, f"TypeError: {e}")


# ============================================================
# 9. week_of_month — 월 경계에 걸친 주가 다음 달 1주차로 재배정될 때, 그 바로 다음
#    (진짜 그 달의 첫) 월요일과 주차 번호가 겹치지 않는지
#    (2026-09-08 버그: 8/31(월)~9/6(일) 주가 '9월 1주차'로 재배정된 뒤, 진짜 9월의
#     첫 월요일인 9/7도 똑같이 '9월 1주차'로 계산되고 있었음 - 주간보고 탭에
#     '9월 1주차'가 두 번 나란히 표시됨)
# ============================================================
def test_week_of_month_no_collision_at_month_boundary():
    print("\n[9] week_of_month — 월 경계 주차 번호 충돌")
    from utils import week_of_month, effective_month_of_week

    boundary_monday = pd.Timestamp("2026-08-31")  # 화~일 6일이 전부 9월
    next_monday = pd.Timestamp("2026-09-07")      # 달력상 진짜 9월의 첫 월요일

    check(
        "8/31(월)이 9월로 재배정됨",
        effective_month_of_week(boundary_monday).month == 9,
    )
    check(
        "8/31(월) 주는 9월 1주차",
        week_of_month(boundary_monday) == 1,
    )
    check(
        "9/7(월) 주는 9월 2주차(1주차와 안 겹침)",
        week_of_month(next_monday) == 2,
        f"실제 값: {week_of_month(next_monday)}",
    )


def test_data_quality_checks():
    """홈 화면 데이터 품질 점검: 뒤처진 데이터 / 빠진 날 / 상품 커버리지 급락 / 채널 트래픽 급등을 잡는지."""
    print("\n[데이터 품질 점검]")
    import data_quality as dq

    base = pd.Timestamp("2026-11-03")
    full = pd.date_range("2026-09-01", base)

    # 1) 최신성: 하루 뒤처진 데이터는 warn, 같은 날이면 ok
    res = dq.check_freshness([("A", pd.DatetimeIndex(full)), ("B", pd.DatetimeIndex(full[:-1]))], base)
    lv = {r["msg"].split(":")[0]: r["level"] for r in res}
    check("최신성: 같은 날이면 ok", lv["A"] == "ok")
    check("최신성: 1일 뒤처지면 warn", lv["B"] == "warn")
    res = dq.check_freshness([("C", pd.DatetimeIndex(full[:-4]))], base)
    check("최신성: 3일 이상이면 error", res[0]["level"] == "error")

    # 2) 빠진 날짜
    ds = pd.DatetimeIndex([d for d in full if d != pd.Timestamp("2026-10-25")])
    res = dq.check_gaps([("X", ds)])
    check("빠진 날짜: 10/25 감지", res[0]["level"] == "warn" and "10/25" in res[0]["msg"])
    res = dq.check_gaps([("Y", pd.DatetimeIndex(full))])
    check("빠진 날짜: 없으면 ok", res[0]["level"] == "ok")

    # 3) 상품 커버리지: 평소 97% -> 마지막날 80%
    cat = pd.DataFrame({"날짜": full, "카테고리": "전체", "브랜드": "전체", "회원구분": "전체", "거래액": 100.0})
    prod = pd.DataFrame({"날짜": full, "거래액": [97.0] * (len(full) - 1) + [80.0]})
    res = dq.check_product_coverage(prod, cat)
    check("상품 커버리지: 급락 감지", res and res[0]["level"] == "warn" and "11/3" in res[0]["msg"])
    prod_ok = pd.DataFrame({"날짜": full, "거래액": 97.0})
    res = dq.check_product_coverage(prod_ok, cat)
    check("상품 커버리지: 평소면 ok", res and res[0]["level"] == "ok")

    # 4) 채널 트래픽 급등
    rows = []
    for d in full:
        v = 1000.0 if d < base - pd.Timedelta(days=1) else 40000.0
        rows.append({"날짜": d, "채널": "광고", "트래픽": v, "거래액": 1.0})
    res = dq.check_channel_traffic(pd.DataFrame(rows))
    check("채널 트래픽: 40배 급등 감지", res and res[0]["level"] == "warn" and "광고" in res[0]["msg"])
    rows = [{"날짜": d, "채널": "제휴", "트래픽": 1000.0 + (i % 5) * 50, "거래액": 1.0} for i, d in enumerate(full)]
    res = dq.check_channel_traffic(pd.DataFrame(rows))
    check("채널 트래픽: 평소면 ok", res and res[0]["level"] == "ok")

    # 4-2) 제휴 월초 급증은 정상, 월중 급증은 경고
    rows = [{"날짜": d, "채널": "제휴", "트래픽": 1000.0, "거래액": 1.0} for d in pd.date_range("2026-10-05", "2026-11-04")]
    for r_ in rows:
        if r_["날짜"] >= pd.Timestamp("2026-11-02"):
            r_["트래픽"] = 40000.0
    res = dq.check_channel_traffic(pd.DataFrame(rows))
    check("채널 트래픽: 제휴 월초(11/2~) 급증은 정상", res and res[0]["level"] == "ok")
    rows = [{"날짜": d, "채널": "제휴", "트래픽": 40000.0 if d >= pd.Timestamp("2026-10-30") else 1000.0, "거래액": 1.0}
            for d in pd.date_range("2026-10-01", "2026-10-30")]
    res = dq.check_channel_traffic(pd.DataFrame(rows))
    check("채널 트래픽: 제휴 월중(10/30) 급증은 경고", res and res[0]["level"] == "warn")

    # 5) 합계 일치
    tr = pd.DataFrame({"날짜": full, "BPU": "Total", "회원구분": "전체", "거래액": 100.0})
    c_ok = pd.DataFrame({"날짜": full, "카테고리": "전체", "브랜드": "전체", "회원구분": "전체", "BPU": "e-영업1", "거래액": 100.0})
    res = dq.check_sum_consistency(tr, c_ok, None)
    check("합계 일치: 같으면 ok", res and res[0]["level"] == "ok")
    c_bad = c_ok.copy(); c_bad.loc[c_bad.index[-1], "거래액"] = 80.0
    res = dq.check_sum_consistency(tr, c_bad, None)
    check("합계 일치: 20% 차이 감지", res and res[0]["level"] == "warn")


def test_home_watch_items():
    """홈 '주목할 변화': 급락/급등만 뽑고, 정상 범위면 비어 있어야 한다."""
    print("\n[홈 주목할 변화]")
    import home_page as hp

    def rows(prev, yoy):
        return [{"metric_label": "거래액(순결제)", "bpu": "e-영업3", "is_pct": False,
                 "stats": {"current": 1e8, "prev_delta": prev, "avg_delta": 0, "yoy_delta": yoy}}]

    check("주목: 정상 범위는 없음", hp.compute_watch_items(rows(5.0, 10.0)) == [])
    check("주목: 전일 -25% 감지", len(hp.compute_watch_items(rows(-25.0, 0.0))) == 1)
    check("주목: 전년 -15% 감지", len(hp.compute_watch_items(rows(0.0, -15.0))) == 1)
    check("주목: 전년 +60% 상승 감지", len(hp.compute_watch_items(rows(0.0, 60.0))) == 1)


def test_event_compare_modes():
    """행사 비교 기준: 진행일(N일차끼리) / 동요일(같은 요일끼리) 날짜 대응."""
    print("\n[행사 비교 기준]")
    from dashboard_helpers import resolve_event_days
    T = pd.Timestamp
    have = set(pd.date_range("2025-11-01", "2026-11-04"))
    a = (T("2025-11-21"), T("2025-11-28"))   # 금~금 (8일)
    b = (T("2026-11-02"), T("2026-11-09"))   # 월~월, 데이터는 11/4(수)까지

    pa, pb = resolve_event_days(have, a, b, "진행일")
    check("진행일: 이번 3일(11/2~11/4) ↔ 작년 1~3일차(11/21~11/23)",
          [d.strftime("%m/%d") for d in pb] == ["11/02", "11/03", "11/04"]
          and [d.strftime("%m/%d") for d in pa] == ["11/21", "11/22", "11/23"])
    pa, pb = resolve_event_days(have, a, b, "동요일")
    check("동요일: 월~수(11/2~11/4) ↔ 작년 월~수(11/24~11/26)",
          [d.strftime("%m/%d") for d in pa] == ["11/24", "11/25", "11/26"]
          and [d.weekday() for d in pa] == [d.weekday() for d in pb])

    have2 = set(pd.date_range("2025-11-01", "2026-11-09"))
    pa, pb = resolve_event_days(have2, a, b, "동요일")
    check("동요일: 짝 없는 날(이번 2번째 월요일 11/9)은 양쪽에서 제외 → 7일 대 7일",
          len(pa) == len(pb) == 7 and T("2026-11-09") not in pb and T("2025-11-28") not in pa)
    check("동요일: 모든 짝의 요일 일치", all(x.weekday() == y.weekday() for x, y in zip(pa, pb)))
    pa, pb = resolve_event_days(have2, a, b, "진행일")
    check("진행일: 완료된 행사는 8일 대 8일", len(pa) == len(pb) == 8)


if __name__ == "__main__":
    print("=" * 60)
    print("EP 대시보드 회귀 테스트")
    print("=" * 60)

    test_raw_cutoff_date()
    test_partial_week_uses_all_available_days()
    test_complete_week_uses_full_average()
    test_ratio_metric_no_naive_average()
    test_bpu_weekly_report_aov_matches_gmv_over_count()
    test_metric_kpi_stats_ratio_of_sums()
    test_converter_ffill_merged_cells()
    test_pct_delta_safe_handles_negative_base()
    test_monthly_yoy_basis()
    test_coupon_prev_same_days()
    test_coupon_month_yoy()
    test_product_concat_keeps_new_existing_rows()
    test_monitor_uv_per_item()
    test_period_notes_deeplink()
    test_period_note_kinds()
    test_render_line_chart_handles_missing_yoy_data()
    test_week_of_month_no_collision_at_month_boundary()
    test_data_quality_checks()
    test_home_watch_items()
    test_event_compare_modes()

    print()
    print("=" * 60)
    print(f"결과: {len(PASS)}개 통과 / {len(FAIL)}개 실패")
    if FAIL:
        print("실패한 항목:", ", ".join(FAIL))
        sys.exit(1)
    else:
        print("\u2705 전부 통과!")
    print("=" * 60)
