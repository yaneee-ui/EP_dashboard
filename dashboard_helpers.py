"""EP 대시보드의 계산/렌더링 헬퍼 함수 모음.

app.py가 너무 커져서(5600줄+) 페이지 스크립트와 안 섞이는 순수 함수들만
분리했다 — 데이터 로딩(df_traffic 등)이나 사이드바 상태처럼 스크립트
실행 시점에만 존재하는 전역은 여기서 참조하지 않고, 전부 파라미터로
넘겨받는 함수들만 모았다.
"""
import streamlit as st
import streamlit.components.v1 as components
import numpy as np
import pandas as pd
import io
import unicodedata

from utils import (
    COL_DATE, COL_BPU, COL_MATCH, COL_LOWEST, UNIT_CONFIG,
    compute_kpi_deltas, raw_cutoff_date, effective_month_of_week, week_of_month,
    format_delta_html, pct_delta_safe, metric_kpi_stats, metric_period_series, week_start_label,
)
from ai_insights import generate_ranking_insights, render_ranking_insight_box


def _ref_str(val, is_pct=False):
    """비교 대상 실제 값을 괄호로 표시."""
    if val is None or pd.isna(val):
        return ""
    if is_pct:
        return f" <span style='color:#9ca3af'>({val:.1f}%)</span>"
    return f" <span style='color:#9ca3af'>({val:,.0f})</span>"


def coupon_weekday_yoy(coupon_daily, gmv_daily, period, unit, first_date, coupon_last, gmv_last):
    """쿠폰 비용(일별/주별)의 전년 동요일(364일 전) 값을 (쿠폰할인, 거래액, 비용률%)로 돌려준다.
    coupon_daily / gmv_daily: 날짜 index의 일자별 합계(거래 없는 날은 빠져 있어도 됨), period: 일별=그날, 주별=그 주 월요일, 월별=1일.
    - 진행 중인 주/달은 올해 데이터가 있는 날짜까지만, 작년도 같은 요일까지만 더한다(7일치와 비교하지 않도록).
    - 쿠폰과 거래액의 마지막 날짜가 다르면 각각 자기 마지막 날짜까지만 비교한다.
    - 작년 구간이 데이터 시작일(first_date)보다 앞이면 일부만 더해지므로 비교하지 않는다(None)."""
    shift = pd.Timedelta(days=364)
    start = pd.Timestamp(period)
    end = raw_cutoff_date(start, unit)
    if start - shift < pd.Timestamp(first_date):
        return None, None, None

    def _prev_sum(s, last):
        stop = min(end, pd.Timestamp(last))
        if stop < start:
            return None
        return float(s[(s.index >= start - shift) & (s.index <= stop - shift)].sum())

    coupon, gmv = _prev_sum(coupon_daily, coupon_last), _prev_sum(gmv_daily, gmv_last)
    rate = coupon / gmv * 100 if (coupon is not None and gmv is not None and gmv > 0) else None
    return coupon, gmv, rate


def coupon_month_yoy(coupon_daily, gmv_daily, period, first_date, coupon_last, gmv_last):
    """쿠폰 비용 '월별/월마감'의 전년 값 (쿠폰할인, 거래액, 비용률%) — 월마감 기준(작년 같은 달). 인자는 coupon_weekday_yoy와 같다.
    - 끝난 달: 작년 같은 달 1일~말일.
    - 진행 중인 달: 올해 데이터가 있는 날짜까지만, 작년 같은 달도 1일부터 그 날짜까지만 (예: 12/1~7 ↔ 작년 12/1~7).
    - 작년 달이 데이터 시작일(first_date)보다 앞이면 비교하지 않는다(None)."""
    start = pd.Timestamp(period)
    end = raw_cutoff_date(start, "월별")
    prev_start = start - pd.DateOffset(years=1)
    prev_end = prev_start + pd.offsets.MonthEnd(0)
    if prev_start < pd.Timestamp(first_date):
        return None, None, None

    def _prev_sum(s, last):
        stop = min(end, pd.Timestamp(last))
        if stop < start:
            return None
        until = prev_end if stop == end else min(prev_start + (stop - start), prev_end)
        return float(s[(s.index >= prev_start) & (s.index <= until)].sum())

    coupon, gmv = _prev_sum(coupon_daily, coupon_last), _prev_sum(gmv_daily, gmv_last)
    rate = coupon / gmv * 100 if (coupon is not None and gmv is not None and gmv > 0) else None
    return coupon, gmv, rate


def coupon_prev_same_days(coupon_daily, gmv_daily, period, unit, first_date, coupon_last, gmv_last):
    """쿠폰 비용(주별/월별)의 전주·전월 값을 (쿠폰할인, 거래액, 비용률%)로 돌려준다. 인자는 coupon_weekday_yoy와 같다.
    - 진행 중인 주: 지난주 월요일부터 같은 요일까지, 진행 중인 달: 지난달 1일부터 같은 일수만큼만 더한다
      (지난달이 더 짧으면 지난달 말일까지). 이미 끝난 주/달은 지난주/지난달 전체.
    - 쿠폰과 거래액의 마지막 날짜가 다르면 각각 자기 일수만큼 비교한다.
    - 지난 기간이 데이터 시작일(first_date)보다 앞이면 비교하지 않는다(None)."""
    start = pd.Timestamp(period)
    end = raw_cutoff_date(start, unit)
    prev_start = start - (pd.DateOffset(months=1) if unit == "월별" else pd.Timedelta(days=7))
    prev_end = start - pd.Timedelta(days=1)
    if prev_start < pd.Timestamp(first_date):
        return None, None, None

    def _prev_sum(s, last):
        stop = min(end, pd.Timestamp(last))
        if stop < start:
            return None
        until = prev_end if stop == end else min(prev_start + (stop - start), prev_end)
        return float(s[(s.index >= prev_start) & (s.index <= until)].sum())

    coupon, gmv = _prev_sum(coupon_daily, coupon_last), _prev_sum(gmv_daily, gmv_last)
    rate = coupon / gmv * 100 if (coupon is not None and gmv is not None and gmv > 0) else None
    return coupon, gmv, rate


# 7/31 네이버 쇼핑 API 중단 — 최저가·원부매칭 데이터를 못 끌어와서, 이 날짜 이후 값은 실적 하락이 아니라 수집 중단 영향
NAVER_API_STOP = pd.Timestamp("2026-08-01")
NAVER_API_NOTE = (
    "ℹ️ 7/31 네이버 쇼핑 API 중단으로 8/1부터 최저가 데이터가 없어요(0으로 표시). "
    "원부매칭도 영향이 있어 8/1 이후 값은 이전·전년과 비교할 때 주의하세요."
)


def _status_entry(df, date_col):
    if df is None or df.empty or date_col not in df.columns:
        return None, None, None
    _dmin = df[date_col].min()
    _dmax = df[date_col].max()
    _n = df[date_col].nunique()
    return _dmin.strftime("%Y-%m-%d"), _dmax.strftime("%Y-%m-%d"), _n


BPU_GROUPS = {
    "자사": ["e-영업1", "e-영업2"],
    "입점": ["e-영업3", "e-영업4"],
}


def follow_latest_range(state_key, latest, options=None, fallback_days=14, fallback_labels=2):
    """기간/주차 범위 위젯이 '예전 최신 시점'에서 끝나 있었다면, 새 데이터가 들어왔을 때 끝을 새 최신으로
    옮기고 시작도 같은 폭만큼 따라 이동시킨다.

    Streamlit 위젯은 key로 선택값을 기억해서(value= 기본값은 처음 한 번만 적용), 데이터가 하루/한 주
    늘어도 예전에 끝나 있던 날짜(예: '26-10-12주')에서 멈춰 보이는 문제가 있었다. 위젯을 만들기
    *전에* 호출해야 한다.
      - latest: 지금 데이터의 최신 시점(날짜 또는 라벨)
      - options: 라벨 위젯(select_slider)이면 정렬된 옵션 목록
      - 이전 최신이 기록돼 있으면 정확히 그 시점에 끝난 경우만, 기록이 없으면(처음 배포된 세션)
        최신에서 가까운(날짜 14일/라벨 2칸 이내) 경우만 '최근을 보고 있었다'고 보고 따라간다.
      - 사용자가 일부러 과거 구간으로 옮겨둔 경우는 건드리지 않는다."""
    marker = f"{state_key}__latest"
    prev = st.session_state.get(marker)
    st.session_state[marker] = latest
    cur = st.session_state.get(state_key)
    if cur is None:
        return
    is_range = isinstance(cur, (tuple, list)) and len(cur) == 2
    end = cur[1] if is_range else cur
    start = cur[0] if is_range else None
    if end == latest:
        return
    try:
        if options is not None:
            if end not in options or latest not in options:
                return
            gap = options.index(latest) - options.index(end)
            follow = (prev is not None and end == prev) or (prev is None and 0 < gap <= fallback_labels)
            if not follow or gap <= 0:
                return
            if is_range and start in options:
                ns = options[min(len(options) - 1, options.index(start) + gap)]
                st.session_state[state_key] = (ns, latest)
            elif not is_range:
                st.session_state[state_key] = latest
        else:
            gap_days = (latest - end).days
            follow = (prev is not None and end == prev) or (prev is None and 0 < gap_days <= fallback_days)
            if not follow or gap_days <= 0:
                return
            if is_range:
                st.session_state[state_key] = (min(start + (latest - end), latest), latest)
            else:
                st.session_state[state_key] = latest
    except Exception:
        return


def _reset_date_range(_state_key, _value):
    """'최근으로' 버튼용 콜백. on_click으로 넘겨서 위젯이 다시 그려지기 전에
    session_state를 먼저 갱신한다 (버튼 클릭 처리 중 위젯이 이미 인스턴스화된
    뒤에 st.session_state[key]=... 를 직접 대입하면 StreamlitAPIException이 남)."""
    st.session_state[_state_key] = _value


def render_week_range_filter(series, key_prefix, col_slider, col_reset, default_weeks=12):
    """'주별' 조회 시 차트 영역에 'N월 N주차' 라벨 기반 주차 범위 슬라이더를 그린다.
    (7/8/9번 페이지에서 쓰던 것과 동일한 라벨 방식을 1/2번 페이지 차트에도 적용)
    '일별'의 날짜 range picker와 같은 자리에, 같은 3분할 레이아웃(슬라이더|최근으로|전년비교선)을
    유지하기 위해 컬럼을 호출부에서 미리 만들어 넘겨받는다(컬럼 안에 컬럼을 또 만들면 레이아웃이
    불균형해지는 문제가 있어서).
    series: 이미 '주별'로 리샘플된(Monday 라벨) 시리즈. 반환값: 선택 범위로 잘라진 시리즈."""
    if series.empty:
        return series
    labels = [week_start_label(d) for d in series.index]
    n = len(labels)
    default_start_idx = max(0, n - default_weeks)
    _range_key = f"{key_prefix}_wkrange"
    follow_latest_range(_range_key, labels[-1], options=labels)
    with col_slider:
        st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>주차 범위</div>", unsafe_allow_html=True)
        sel_labels = st.select_slider(
            "주차 범위", options=labels, value=(labels[default_start_idx], labels[-1]),
            label_visibility="collapsed", key=_range_key,
        )
    with col_reset:
        st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
        st.button(
            "🔄 최근으로", key=f"{key_prefix}_wkrange_reset", use_container_width=True,
            on_click=_reset_date_range, args=(_range_key, (labels[default_start_idx], labels[-1])),
        )
    start_idx = labels.index(sel_labels[0])
    end_idx = labels.index(sel_labels[1])
    if start_idx > end_idx:
        start_idx, end_idx = end_idx, start_idx
    return series.iloc[start_idx:end_idx + 1]


def aggregate_traffic(df, bpus, member="전체"):
    """여러 BPU의 트래픽 데이터를 합산. CR/객단가는 재계산."""
    sub = df[(df["BPU"].isin(bpus)) & (df["회원구분"] == member)]
    if sub.empty:
        return sub
    agg = sub.groupby("날짜").agg({
        "트래픽": "sum", "거래액": "sum", "구매객수": "sum",
    }).reset_index()
    agg["CR"] = (agg["구매객수"] / agg["트래픽"] * 100).where(agg["트래픽"] > 0, 0)
    agg["객단가"] = (agg["거래액"] / agg["구매객수"]).where(agg["구매객수"] > 0, 0)
    agg["BPU"] = "+".join(bpus)
    agg["회원구분"] = member
    return agg


FF_BRAND_CODE = "FF"


def exclude_ff_brand(df):
    """핏플랍(FF, 2025-10월 종료) 브랜드 실적을 카테고리 집계에서 제외한다.

    - '브랜드=전체' 집계행(FF가 속한 카테고리 + '카테고리=전체' 전체 집계행)에서
      FF의 트래픽/거래액/구매객수를 빼고 CR/객단가를 재계산 (비율 지표는 그냥
      빼면 안 되고 항상 분자/분모를 먼저 뺀 뒤 재계산해야 함 - 데이터 정합성 원칙).
    - 개별 브랜드 목록(랭킹 등)에서는 FF 행 자체를 제외.
    - 다른 카테고리/브랜드 행은 전혀 건드리지 않음 (FF는 슈즈에만 있었으므로).
    """
    if df.empty or "브랜드" not in df.columns:
        return df

    ff_rows = df[(df["브랜드"] == FF_BRAND_CODE) & (df["카테고리"] != "전체")]
    df2 = df[df["브랜드"] != FF_BRAND_CODE].copy()  # FF 자체 행(전체/개별 카테고리 다 포함) 제외
    if ff_rows.empty:
        return df2

    group_keys = ["날짜", "BPU"] + (["회원구분"] if "회원구분" in df.columns else [])
    ff_agg = ff_rows.groupby(group_keys, as_index=False)[["트래픽", "거래액", "구매객수"]].sum()
    ff_agg = ff_agg.rename(columns={"트래픽": "_ff_t", "거래액": "_ff_g", "구매객수": "_ff_b"})

    ff_categories = set(ff_rows["카테고리"].unique()) | {"전체"}
    mask = (df2["브랜드"] == "전체") & (df2["카테고리"].isin(ff_categories))
    if not mask.any():
        return df2

    target = df2.loc[mask].merge(ff_agg, on=group_keys, how="left")
    target[["_ff_t", "_ff_g", "_ff_b"]] = target[["_ff_t", "_ff_g", "_ff_b"]].fillna(0)
    target["트래픽"] = target["트래픽"] - target["_ff_t"]
    target["거래액"] = target["거래액"] - target["_ff_g"]
    target["구매객수"] = target["구매객수"] - target["_ff_b"]
    target["CR"] = (target["구매객수"] / target["트래픽"] * 100).where(target["트래픽"] > 0)
    target["객단가"] = (target["거래액"] / target["구매객수"]).where(target["구매객수"] > 0)

    df2.loc[mask, ["트래픽", "거래액", "구매객수", "CR", "객단가"]] = target[
        ["트래픽", "거래액", "구매객수", "CR", "객단가"]
    ].values
    return df2


def exclude_ff_from_traffic(df_traffic, df_category):
    """EP실적 원본(df_traffic)엔 브랜드 정보가 없어서 핏플랍을 직접 제외할 수 없으므로,
    카테고리 원본(df_category)에서 FF의 일자별 트래픽/거래액/구매객수를 가져와 그만큼
    df_traffic에서 빼고 CR/객단가를 재계산한다.

    - 'e-영업1'/'e-영업2' 리터럴 행(FF가 실제로 존재하는 BPU)에서 직접 차감.
    - 'Total' 리터럴 행은 e-영업1~4를 미리 합쳐둔 별도 행이라, e-영업1+e-영업2 합계만큼
      추가로 차감해야 함 (자사/입점 뷰는 앱에서 e-영업1~4를 그때그때 합산하는 구조라
      e-영업1/e-영업2를 고치면 자동으로 반영되지만, Total은 그렇지 않음).
    - 세그먼트는 카테고리 원본에 남아있는 전체/회원/신규만 보정 가능하다(비회원/기존은
      용량 문제로 카테고리 원본에서 뺐던 세그먼트라 원천적으로 보정 불가 — 그대로 둠)."""
    if df_traffic.empty or df_category.empty:
        return df_traffic

    ff = df_category[(df_category["브랜드"] == "FF") & (df_category["카테고리"] != "전체")]
    if ff.empty:
        return df_traffic

    ff_by_bpu = ff.groupby(["날짜", "BPU", "회원구분"], as_index=False)[["트래픽", "거래액", "구매객수"]].sum()
    ff_total = ff_by_bpu.groupby(["날짜", "회원구분"], as_index=False)[["트래픽", "거래액", "구매객수"]].sum()
    ff_total["BPU"] = "Total"
    ff_all = pd.concat([ff_by_bpu, ff_total], ignore_index=True)
    ff_all = ff_all.rename(columns={"트래픽": "_ff_t", "거래액": "_ff_g", "구매객수": "_ff_b"})

    group_keys = ["날짜", "BPU", "회원구분"]
    mask = df_traffic["BPU"].isin(["Total", "e-영업1", "e-영업2"])
    if not mask.any():
        return df_traffic

    target = df_traffic.loc[mask].merge(ff_all, on=group_keys, how="left")
    target[["_ff_t", "_ff_g", "_ff_b"]] = target[["_ff_t", "_ff_g", "_ff_b"]].fillna(0)
    target["트래픽"] = target["트래픽"] - target["_ff_t"]
    target["거래액"] = target["거래액"] - target["_ff_g"]
    target["구매객수"] = target["구매객수"] - target["_ff_b"]
    target["CR"] = (target["구매객수"] / target["트래픽"] * 100).where(target["트래픽"] > 0)
    target["객단가"] = (target["거래액"] / target["구매객수"]).where(target["구매객수"] > 0)

    df2 = df_traffic.copy()
    df2.loc[mask, ["트래픽", "거래액", "구매객수", "CR", "객단가"]] = target[
        ["트래픽", "거래액", "구매객수", "CR", "객단가"]
    ].values
    return df2


def _weekly_of_year(daily_df, metric, year):
    """daily_df(날짜 컬럼 포함)를 해당 연도만 잘라서 월~일 주간 평균으로 리샘플하고,
    그 해 첫 주=1주차로 시작하는 정수 인덱스를 붙인다. (7번 페이지 전용, 스티키 헤더의
    주차 필터와 페이지 본문 둘 다에서 같은 정의를 써야 해서 모듈 레벨에 둠)"""
    d = daily_df[daily_df["날짜"].dt.year == year]
    if d.empty:
        return pd.Series(dtype="float64")
    s = d.set_index("날짜")[metric].sort_index()
    weekly = s.resample("W-SUN").mean()
    weekly.index = weekly.index - pd.Timedelta(days=6)  # 그 주의 월요일로 라벨
    weekly = weekly.reset_index(drop=True)
    weekly.index = weekly.index + 1  # 1주차부터 시작
    return weekly


def _week_labels_for_year(daily_df, metric, year):
    """_weekly_of_year와 정확히 같은 순서로 'N월 N주차' 라벨을 만든다 (1:1 대응 보장).
    그 해 1/1이 월요일이 아니면 첫 주는 실제로 전년도 12월 마지막 주에 걸치는데,
    이건 utils.week_of_month의 '월 경계는 이전 달 마지막 주로 본다' 규칙과 동일하게 처리
    (그래야 예: 1월 1주차가 두 번 나오는 라벨 중복이 안 생김). 그 경우엔 연도를 앞에 붙여
    구분한다(예: '24년 12월 5주차')."""
    d = daily_df[daily_df["날짜"].dt.year == year]
    if d.empty:
        return []
    s = d.set_index("날짜")[metric].sort_index()
    weekly_raw = s.resample("W-SUN").mean()
    labels = []
    for bucket_end in weekly_raw.index:
        mon = bucket_end - pd.Timedelta(days=6)
        labels.append(week_start_label(mon))
    return labels


def _correct_partial_week_yoy(s_target_year, s_ref_year, raw_daily_target, raw_daily_ref, target_year, ref_year):
    """s_target_year(예: 26년)의 마지막 주차가 아직 진행 중(부분)이면, s_ref_year(예: 25년)의
    같은 주차 값도 '같은 요일 위치까지만' 반영하도록 재계산해서 돌려준다.

    문제였던 것: _weekly_of_year가 각 연도를 독립적으로 리샘플(평균)하다 보니, 올해
    최신 주차가 아직 2일치(예: 월·화)만 있어도 작년 같은 주차는 이미 다 지나서 7일
    전체 평균이 그대로 나온다 — '올해 2일'을 '작년 7일'과 비교하는 불공정한 비교였음.
    이 함수는 올해 마지막 주차에 실제로 존재하는 요일 위치(월=0~일=6)를 확인해서,
    작년 같은 주차에서도 그 요일들에 해당하는 값만 뽑아 평균 내서 덮어쓴다.
    (완성된 주차라면 그대로 반환 — 보정이 필요 없음)"""
    if s_target_year.empty or raw_daily_target.empty or s_ref_year.empty:
        return s_ref_year
    last_week_num = s_target_year.index[-1]
    if last_week_num not in s_ref_year.index:
        return s_ref_year

    _jan1_target = pd.Timestamp(f"{target_year}-01-01")
    _mon0_target = _jan1_target - pd.Timedelta(days=_jan1_target.weekday())
    _week_start_target = _mon0_target + pd.Timedelta(weeks=last_week_num - 1)
    _week_end_target = _week_start_target + pd.Timedelta(days=6)

    _actual_days_target = raw_daily_target[
        (raw_daily_target.index >= _week_start_target) & (raw_daily_target.index <= _week_end_target)
    ]
    if _actual_days_target.empty or len(_actual_days_target) >= 7:
        return s_ref_year  # 데이터가 없거나 이미 7일 다 있으면(완성된 주) 보정 필요 없음

    _weekday_positions = sorted(set(d.weekday() for d in _actual_days_target.index))

    _jan1_ref = pd.Timestamp(f"{ref_year}-01-01")
    _mon0_ref = _jan1_ref - pd.Timedelta(days=_jan1_ref.weekday())
    _week_start_ref = _mon0_ref + pd.Timedelta(weeks=last_week_num - 1)
    _matching_ref_dates = [_week_start_ref + pd.Timedelta(days=wd) for wd in _weekday_positions]

    _matched_vals = raw_daily_ref.reindex(_matching_ref_dates).dropna()
    if _matched_vals.empty:
        return s_ref_year

    s_ref_year = s_ref_year.copy()
    s_ref_year.loc[last_week_num] = _matched_vals.mean()
    return s_ref_year


def aggregate_ep(df, bpus, match_status, lowest_status):
    """여러 BPU의 EP채널 데이터를 합산. 비율 지표는 재계산."""
    sub = df[(df[COL_BPU].isin(bpus)) & (df[COL_MATCH] == match_status) & (df[COL_LOWEST] == lowest_status)]
    if sub.empty:
        return sub
    # 합산 가능한 컬럼(수량) vs 재계산이 필요한 컬럼(비율) 분리
    sum_cols = [c for c in sub.columns if c not in [COL_DATE, COL_BPU, COL_MATCH, COL_LOWEST,
                "원부매칭율(%)", "최저가율(%)", "구매전환율(%)", "첫구매거래액(%)", "신규가입율", "첫구매 전환율(%)"]]
    # min_count=1: 그날 값이 전부 결측(집계 누락일, data_loader.EP_CHANNEL_MISSING)이면 0이 아니라 결측으로 남긴다
    agg = sub.groupby(COL_DATE)[sum_cols].sum(min_count=1).reset_index()

    def _ratio(num, den):
        # 분모 0 이하 -> 0 (기존과 동일). 분자·분모가 결측이면 결측 그대로(0으로 바꾸지 않음)
        return (agg[num] / agg[den] * 100).mask(agg[den] <= 0, 0)

    # 비율 재계산
    if "평균 원부매칭 상품수" in agg.columns and "평균 EP 전시 상품수" in agg.columns:
        agg["원부매칭율(%)"] = _ratio("평균 원부매칭 상품수", "평균 EP 전시 상품수")
    if "평균 최저가 상품수" in agg.columns and "평균 EP 전시 상품수" in agg.columns:
        agg["최저가율(%)"] = _ratio("평균 최저가 상품수", "평균 EP 전시 상품수")
    if "평균 EP 고객수(총결제)" in agg.columns and "평균 EP UV" in agg.columns:
        agg["구매전환율(%)"] = _ratio("평균 EP 고객수(총결제)", "평균 EP UV")
    if "평균 EP 첫구매 거래액(총결제)" in agg.columns and "평균 EP 거래액(총결제)" in agg.columns:
        agg["첫구매거래액(%)"] = _ratio("평균 EP 첫구매 거래액(총결제)", "평균 EP 거래액(총결제)")
    if "평균 EP 신규가입수" in agg.columns and "평균 EP UV" in agg.columns:
        agg["신규가입율"] = _ratio("평균 EP 신규가입수", "평균 EP UV")
    if "평균 EP 첫구매 고객수(총결제)" in agg.columns and "평균 EP UV" in agg.columns:
        agg["첫구매 전환율(%)"] = _ratio("평균 EP 첫구매 고객수(총결제)", "평균 EP UV")
    agg[COL_BPU] = "+".join(bpus)
    agg[COL_MATCH] = match_status
    agg[COL_LOWEST] = lowest_status
    return agg


def build_weekly_report_excel(unit, selected_period_date, df_traffic, df_category, cat_segment, ff_exclude, segment="전체"):
    """주간보고용 엑셀(bytes) 생성.
    - 시트1 'BPU별': compute_bpu_comparison_rows() 그대로 사용 → 1번 페이지 비교표와 100% 동일 로직/숫자
    - 시트2~6 '카테고리별(거래액/트래픽/구매객수/CR/객단가)': compute_category_yoy_rows() 그대로
      사용(BPU=e-영업1~4 각각) → 2번 페이지 '카테고리별 요약'표와 동일한 세그먼트 필터·핏플랍
      제외 규칙 적용. CR/객단가는 비율 지표라 단순평균 대신 분자/분모(구매객수/트래픽,
      거래액/구매객수)의 current·yoy_value를 직접 나눠서 계산한다.
    별도로 값을 재계산하지 않고 두 페이지가 쓰는 함수를 그대로 호출하므로, 화면에 보이는 표와
    엑셀 숫자가 어긋날 일이 없다.
    반환값: (엑셀 bytes, BPU별 DataFrame, {"거래액":df, "트래픽":df, "구매객수":df, "CR":df, "객단가":df}).

    (예전엔 여기서 df_traffic/df_category 중 더 짧은 쪽 마지막 날짜로 기준시점을 강제로
    맞추는 로직이 있었는데, 그건 "혹시 두 파일 마지막 날짜가 다를 수도 있다"는 가정 하의
    방어 코드였고 실제로 그게 원인이었던 적은 없었음. 오히려 이 로직 때문에 6번 페이지가
    1·2번 페이지랑 다른 기준일자를 쓰게 돼서 숫자가 어긋나는 새 문제가 생겨서 제거함 —
    이제 selected_period_date를 그대로 써서 1·2번 페이지와 완전히 동일한 기준을 쓴다.)"""
    cur_year = pd.Timestamp(selected_period_date).year
    prev_year = cur_year - 1
    col_prev, col_cur = f"{prev_year}년", f"{cur_year}년"

    # --- 시트1: BPU별 (1번 페이지와 동일 함수) — 이미지 기준: 전체/e-영업1~4만 ---
    # segment(전체/신규 등): BPU별 시트는 그 세그먼트 행만 골라 '전체'로 이름만 바꿔 같은 함수에
    # 태운다(종합 요약 페이지와 같은 방식). 카테고리 시트는 compute_category_yoy_rows가
    # cat_segment로 직접 거르니 호출 쪽에서 cat_segment=segment로 넘긴다.
    _seg_traffic = df_traffic
    if segment != "전체" and "회원구분" in df_traffic.columns:
        _seg_traffic = df_traffic[df_traffic["회원구분"] == segment].copy()
        _seg_traffic["회원구분"] = "전체"
    _bpu_rows, cfg, BPU_COLS = compute_bpu_comparison_rows(_seg_traffic, unit, selected_period_date)
    _bpu_keep = {"Total", "e-영업1", "e-영업2", "e-영업3", "e-영업4"}
    # 엑셀 BPU별 시트 전용: 신규 구매객수 행 추가 (1번 페이지 표에는 없는 지표).
    # 신규 세그먼트 선택 시엔 _seg_traffic에 회원구분 '신규' 행이 없어서 다른 회원 행들처럼 자동으로 빠진다.
    if "회원구분" in _seg_traffic.columns:
        for _b in ["Total", "e-영업1", "e-영업2", "e-영업3", "e-영업4"]:
            _sub = _seg_traffic[(_seg_traffic["BPU"] == _b) & (_seg_traffic["회원구분"] == "신규")]
            _bpu_rows.append({
                "metric_label": "신규구매객수", "is_pct": False, "bpu": _b,
                "stats": metric_kpi_stats(_sub, "구매객수", unit, selected_period_date) if not _sub.empty else None,
            })
    _bpu_label = {"Total": "전체"}
    left_rows = []
    # 객단가는 거래액/구매객수 값이 나온 뒤에 그 두 값으로 다시 계산해야 해서(비율 지표는
    # 날짜별 단순평균 금지 — 이 표에 있는 거래액/구매객수 숫자와 정확히 일치하도록),
    # BPU별로 거래액·구매객수 값을 따로 모아둔다.
    _gmv_by_bpu, _cnt_by_bpu = {}, {}
    for r in _bpu_rows:
        if r["bpu"] not in _bpu_keep or r["stats"] is None:
            continue
        if r["metric_label"] == "거래액(순결제)":
            _gmv_by_bpu[r["bpu"]] = r["stats"]
        elif r["metric_label"] == "구매객수":
            _cnt_by_bpu[r["bpu"]] = r["stats"]

    for r in _bpu_rows:
        if r["bpu"] not in _bpu_keep:
            continue
        stats = r["stats"]
        if stats is None:
            continue
        is_pct = r["is_pct"]
        _cur_val, _yoy_val = stats["current"], stats.get("yoy_value")
        if r["metric_label"] == "객단가":
            _gmv, _cnt = _gmv_by_bpu.get(r["bpu"]), _cnt_by_bpu.get(r["bpu"])
            if _gmv and _cnt:
                _cur_val = _gmv["current"] / _cnt["current"] if _cnt["current"] else None
                _yoy_val = (
                    _gmv.get("yoy_value") / _cnt["yoy_value"]
                    if _cnt.get("yoy_value") else None
                )
        _yoy_delta = pct_delta_safe(_cur_val, _yoy_val) if (_cur_val is not None and _yoy_val) else stats.get("yoy_delta")
        # CR(구매전환율)은 지금 4.8처럼 '이미 100배 된 숫자'로 저장돼 있는데, 엑셀에서
        # 그냥 숫자 옆에 %를 글자로 붙이는 대신 — 0.048처럼 소수로 저장하고 셀 서식을
        # 퍼센트(0.0%)로 지정하면 엑셀이 알아서 "4.8%"로 보여준다(진짜 엑셀 percent
        # 타입이라 다른 셀에서 참조 계산해도 정상 작동). 아래에서 cell.number_format으로
        # 적용한다.
        _cur_store = (_cur_val / 100) if (is_pct and _cur_val is not None) else _cur_val
        _yoy_store = (_yoy_val / 100) if (is_pct and _yoy_val is not None) else _yoy_val
        left_rows.append({
            "지표": r["metric_label"], "구분": _bpu_label.get(r["bpu"], r["bpu"]),
            col_prev: round(_yoy_store, 3) if is_pct else (round(_yoy_store) if _yoy_store is not None else None),
            col_cur: round(_cur_store, 3) if is_pct else (round(_cur_store) if _cur_store is not None else None),
            "전년비(%)": round(_yoy_delta, 1) if _yoy_delta is not None else None,
        })
    # 주간보고 양식 순서: 전체 지표들 → 회원UV → 기존UV·기존거래액 → 신규UV·신규거래액·신규구매객수
    # (회원거래액은 양식에 없어서 뺀다). 같은 지표 안에서는 BPU 순서(전체, e-영업1~4) 유지.
    _WK_METRIC_ORDER = [
        "EP UV", "거래액(순결제)", "구매객수", "구매전환율(%)", "객단가",
        "회원UV", "기존UV", "기존거래액", "신규UV", "신규거래액", "신규구매객수",
    ]
    left_rows = [r for r in left_rows if r["지표"] in _WK_METRIC_ORDER]
    left_rows.sort(key=lambda r: _WK_METRIC_ORDER.index(r["지표"]))  # stable sort
    left_df = pd.DataFrame(left_rows)

    # --- 시트2~4: 카테고리별 (거래액/트래픽/구매객수, e-영업1~4 각각) — 2번 페이지와
    # 동일 함수 재사용. 거래액 시트에서 정해지는 카테고리 순서(내림차순)를 '고정 순서'로
    # 삼아 나머지 시트에도 그대로 적용한다 — 각 시트가 자기 자신의 값 기준으로 따로
    # 정렬되면, 같은 카테고리라도 시트마다 행 순서가 달라지는 문제가 있었음.
    def _build_cat_metric_df(metric_col, order=None):
        rows, order_out = [], {}
        for bv in ["e-영업1", "e-영업2", "e-영업3", "e-영업4"]:
            _m_rows = compute_category_yoy_rows(
                df_category, bv, cat_segment, ff_exclude, unit, selected_period_date, metric_col=metric_col,
                df_traffic=df_traffic, keep_zero_current=True,
            )
            if order is None:
                order_out[bv] = [r["카테고리"] for r in _m_rows]
                _ordered = _m_rows
            else:
                _by_cat = {r["카테고리"]: r for r in _m_rows}
                _bv_order = order.get(bv, [])
                _ordered = [_by_cat[c] for c in _bv_order if c in _by_cat] + [
                    r for r in _m_rows if r["카테고리"] not in _bv_order
                ]
            # 전년(작년) 값이 없는 카테고리(신규 입점 등)는 전년비 비교 자체가 의미 없는데
            # 알파벳 순서에 섞여 들어가면 눈에 띄어서 보기 불편하다는 피드백 — 같은 BPU
            # 안에서 맨 아래로 뺀다. '전체' 합계 행(맨 위 고정)은 그대로 두고 나머지만 재배치.
            _total_row = [r for r in _ordered if r["카테고리"] == "전체"]
            _rest_rows = [r for r in _ordered if r["카테고리"] != "전체"]
            _rest_rows = sorted(_rest_rows, key=lambda r: r.get("yoy_value") is None)
            _ordered = _total_row + _rest_rows
            for r in _ordered:
                rows.append({
                    "BPU": bv, "카테고리": r["카테고리"],
                    col_prev: round(r["yoy_value"]) if r.get("yoy_value") is not None else None,
                    col_cur: round(r["current"]),
                    "전년비(%)": round(r["yoy_delta"], 1) if r.get("yoy_delta") is not None else None,
                })
        return pd.DataFrame(rows), order_out

    right_df, _cat_order_by_bpu = _build_cat_metric_df("거래액")
    right_df_traffic, _ = _build_cat_metric_df("트래픽", order=_cat_order_by_bpu)
    right_df_cnt, _ = _build_cat_metric_df("구매객수", order=_cat_order_by_bpu)

    # --- 시트5~6: 카테고리별 (CR/객단가) — 비율 지표라 단순평균 금지 원칙에 따라,
    # 이미 계산해둔 분자/분모(구매객수/트래픽, 거래액/구매객수)의 current·yoy_value를
    # 직접 나눠서 구한다(1번 페이지 BPU별 객단가와 동일한 방식).
    def _build_cat_ratio_df(num_col, den_col, order, scale=1.0):
        rows = []
        for bv in ["e-영업1", "e-영업2", "e-영업3", "e-영업4"]:
            _num_by_cat = {
                r["카테고리"]: r for r in compute_category_yoy_rows(
                    df_category, bv, cat_segment, ff_exclude, unit, selected_period_date, metric_col=num_col,
                    df_traffic=df_traffic, keep_zero_current=True,
                )
            }
            _den_by_cat = {
                r["카테고리"]: r for r in compute_category_yoy_rows(
                    df_category, bv, cat_segment, ff_exclude, unit, selected_period_date, metric_col=den_col,
                    df_traffic=df_traffic, keep_zero_current=True,
                )
            }
            _bv_order = order.get(bv, [])
            _cats = _bv_order + [c for c in _num_by_cat if c not in _bv_order]
            for cat_name in _cats:
                _n, _d = _num_by_cat.get(cat_name), _den_by_cat.get(cat_name)
                if _n is None or _d is None:
                    continue
                _cur = (_n["current"] / _d["current"] * scale) if _d["current"] else None
                _yoy = (_n.get("yoy_value") / _d["yoy_value"] * scale) if _d.get("yoy_value") else None
                _delta = pct_delta_safe(_cur, _yoy) if (_cur is not None and _yoy) else None
                _cur_store = (_cur / 100) if (scale == 100.0 and _cur is not None) else _cur
                _yoy_store = (_yoy / 100) if (scale == 100.0 and _yoy is not None) else _yoy
                rows.append({
                    "BPU": bv, "카테고리": cat_name,
                    col_prev: round(_yoy_store, 4) if (scale == 100.0 and _yoy_store is not None)
                              else (round(_yoy_store) if _yoy_store is not None else None),
                    col_cur: round(_cur_store, 4) if (scale == 100.0 and _cur_store is not None)
                             else (round(_cur_store) if _cur_store is not None else None),
                    "전년비(%)": round(_delta, 1) if _delta is not None else None,
                })
        return pd.DataFrame(rows)

    right_df_cr = _build_cat_ratio_df("구매객수", "트래픽", _cat_order_by_bpu, scale=100.0)
    right_df_aov = _build_cat_ratio_df("거래액", "구매객수", _cat_order_by_bpu, scale=1.0)

    _cat_sheets = {
        "거래액": ("카테고리별(거래액)", right_df),
        "트래픽": ("카테고리별(트래픽)", right_df_traffic),
        "구매객수": ("카테고리별(구매객수)", right_df_cnt),
        "CR": ("카테고리별(CR)", right_df_cr),
        "객단가": ("카테고리별(객단가)", right_df_aov),
    }

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        left_df.to_excel(writer, index=False, sheet_name="BPU별")
        for _sheet_name, _df in _cat_sheets.values():
            _df.to_excel(writer, index=False, sheet_name=_sheet_name)

        # CR(구매전환율) 행의 값 셀에 엑셀 퍼센트 서식을 입혀서, 저장해둔 소수(0.048)가
        # 화면엔 "4.8%"로 보이게 한다.
        _ws_bpu = writer.sheets["BPU별"]
        _pct_col_letters = [
            _ws_bpu.cell(row=1, column=ci + 1).column_letter
            for ci, cname in enumerate(left_df.columns) if cname in (col_prev, col_cur)
        ]
        for _ridx, _lbl in enumerate(left_df["지표"], start=2):  # 엑셀 행은 1=헤더, 2부터 데이터
            if _lbl == "구매전환율(%)":
                for _cl in _pct_col_letters:
                    _ws_bpu[f"{_cl}{_ridx}"].number_format = "0.0%"

        # 카테고리별(CR) 시트는 모든 행이 비율이라, 값 컬럼 전체에 퍼센트 서식을 입힌다.
        _ws_cr = writer.sheets["카테고리별(CR)"]
        _cr_pct_col_letters = [
            _ws_cr.cell(row=1, column=ci + 1).column_letter
            for ci, cname in enumerate(right_df_cr.columns) if cname in (col_prev, col_cur)
        ]
        for _ridx in range(2, len(right_df_cr) + 2):
            for _cl in _cr_pct_col_letters:
                _ws_cr[f"{_cl}{_ridx}"].number_format = "0.0%"

        # 전년비(%) 컬럼: 증가=초록, 감소=[빨강]△(마이너스 기호 대신). 저장된 값은 이미
        # "-11.0"처럼 퍼센트 숫자라(소수 아님) 서식에서 %를 그냥 곱하면(0.0%) 100배 더
        # 커져버리니, 리터럴 문자 "%"를 따옴표로 감싸서 곱하기 없이 그대로 붙인다.
        _YOY_DELTA_FMT = '[Green]0.0"%";[Red]"△"0.0"%"'
        _all_sheets = [("BPU별", left_df)] + [(s, d) for s, d in _cat_sheets.values()]
        for _sheet_name, _df in _all_sheets:
            _ws = writer.sheets[_sheet_name]
            if "전년비(%)" not in _df.columns:
                continue
            _delta_col_idx = list(_df.columns).index("전년비(%)") + 1
            _delta_col_letter = _ws.cell(row=1, column=_delta_col_idx).column_letter
            for _ridx in range(2, len(_df) + 2):
                _ws[f"{_delta_col_letter}{_ridx}"].number_format = _YOY_DELTA_FMT

        for _ws in writer.sheets.values():
            for _col in _ws.columns:
                _w = max((len(str(c.value)) for c in _col if c.value is not None), default=8)
                _ws.column_dimensions[_col[0].column_letter].width = min(_w + 3, 40)

    cat_dfs = {name: df for name, (_, df) in _cat_sheets.items()}
    return buf.getvalue(), left_df, cat_dfs


def build_forecast_excel(df_traffic, df_coupon_daily, df_ep, forecast_year, fc_cur_month_num):
    """마감 예상 실적을 사용자가 보여준 양식(구분 | 1~12월 | 전년비)대로 엑셀 한 시트에
    지표별 섹션을 쌓아서 만든다. 진행 중인(마감예상) 달 컬럼은 노란 배경으로 강조하고,
    전년비는 증가=초록/감소=빨강으로 색칠한다."""
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb_buf = io.BytesIO()
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "마감예상"

    HEADER_FILL = PatternFill("solid", fgColor="D9D9D9")
    FORECAST_FILL = PatternFill("solid", fgColor="FFF2CC")
    SECTION_FONT = Font(bold=True)
    UP_FONT = Font(color="16A34A")
    DOWN_FONT = Font(color="DC2626")

    _ep_scope = df_ep[(df_ep[COL_MATCH] == "Total") & (df_ep[COL_LOWEST] == "Total")].rename(
        columns={COL_DATE: "날짜", COL_BPU: "BPU"}
    )
    _sections = [
        ("거래액", df_traffic, "거래액", None, False, False, "sum"),
        ("비용", df_coupon_daily, "쿠폰할인", None, False, False, "sum"),
        ("트래픽", df_traffic, "트래픽", None, False, False, "sum"),
        ("구매객수", df_traffic, "구매객수", None, False, False, "sum"),
        ("객단가", df_traffic, "거래액", "구매객수", True, False, "sum"),
        ("구매전환율(CR)", df_traffic, "구매객수", "트래픽", True, True, "sum"),
        # 전시상품수는 스냅샷 지표라 화면 표(마감 예상 실적 페이지)와 동일하게 항상 평균으로.
        ("전시상품수 (평균)", _ep_scope, "평균 EP 전시 상품수", None, False, False, "avg"),
    ]

    row_idx = 1
    for label, src_df, num_col, den_col, is_ratio, is_pct, agg in _sections:
        ws.cell(row=row_idx, column=1, value=label).font = SECTION_FONT
        row_idx += 1
        header = ["구분"] + [f"{m}월" for m in range(1, 13)] + ["합계"]
        if fc_cur_month_num:
            header.append(f"전년비({fc_cur_month_num}월)")
            header.append(f"작년({fc_cur_month_num}월)")
        for c, h in enumerate(header, start=1):
            cell = ws.cell(row=row_idx, column=c, value=h)
            cell.fill = HEADER_FILL
            cell.font = Font(bold=True)
        header_row = row_idx
        row_idx += 1

        if src_df is None or src_df.empty:
            ws.cell(row=row_idx, column=1, value="(데이터 없음)")
            row_idx += 2
            continue

        _cur_tbl = build_forecast_table(src_df, label, num_col, den_col, forecast_year, is_ratio=is_ratio, ratio_scale=100 if is_pct else 1.0, agg=agg)
        _prev_tbl = None
        if fc_cur_month_num:
            _prev_tbl = build_forecast_table(src_df, label, num_col, den_col, forecast_year - 1, is_ratio=is_ratio, ratio_scale=100 if is_pct else 1.0, agg=agg)

        for row_name in FORECAST_BPU_ROWS.keys():
            ws.cell(row=row_idx, column=1, value=row_name)
            for m in range(1, 13):
                col = m + 1
                v = _cur_tbl.loc[row_name, f"{m}월"]
                if v is None or pd.isna(v) or v == 0:
                    cell = ws.cell(row=row_idx, column=col, value=None)
                elif is_pct:
                    cell = ws.cell(row=row_idx, column=col, value=round(float(v) / 100, 4))
                    cell.number_format = "0.0%"
                else:
                    cell = ws.cell(row=row_idx, column=col, value=round(float(v)))
                if fc_cur_month_num and m == fc_cur_month_num:
                    cell.fill = FORECAST_FILL
            _tot_v = _cur_tbl.loc[row_name, "합계"]
            if _tot_v is None or pd.isna(_tot_v):
                ws.cell(row=row_idx, column=14, value=None)
            elif is_pct:
                _tot_cell = ws.cell(row=row_idx, column=14, value=round(float(_tot_v) / 100, 4))
                _tot_cell.number_format = "0.0%"
            else:
                ws.cell(row=row_idx, column=14, value=round(float(_tot_v)))
            if fc_cur_month_num and _prev_tbl is not None:
                _cv = _cur_tbl.loc[row_name, f"{fc_cur_month_num}월"]
                _pv = _prev_tbl.loc[row_name, f"{fc_cur_month_num}월"]
                _yoy = pct_delta_safe(_cv, _pv) if (_cv is not None and _pv) else None
                _cell = ws.cell(row=row_idx, column=15, value=None if _yoy is None else round(_yoy / 100, 4))
                if _yoy is not None:
                    _cell.font = UP_FONT if _yoy >= 0 else DOWN_FONT
                    _cell.number_format = '+0.0%;-0.0%'
                # 작년 실제값(전년비 계산에 쓴 기준 숫자) — 비교하기 편하게 바로 옆에 표시
                if _pv is None or pd.isna(_pv):
                    ws.cell(row=row_idx, column=16, value=None)
                elif is_pct:
                    _pv_cell = ws.cell(row=row_idx, column=16, value=round(float(_pv) / 100, 4))
                    _pv_cell.number_format = "0.0%"
                else:
                    ws.cell(row=row_idx, column=16, value=round(float(_pv)))
            row_idx += 1
        row_idx += 1  # 섹션 사이 빈 줄

    ws.column_dimensions["A"].width = 12
    for c in range(2, 17):
        ws.column_dimensions[get_column_letter(c)].width = 12
    ws.freeze_panes = "B2"

    wb.save(wb_buf)
    return wb_buf.getvalue()


def _style_export_sheet(ws, df_export):
    """화면 표와 같은 양식으로: 헤더 회색 굵게, '합계' 행 굵게+회색, 비율 열은 %서식(값은 반올림 없이
    그대로), 숫자는 천단위 콤마. 비율 열 = 이름에 '(%)'가 있거나 '비용률'이 들어간 열('증감' 제외)."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    HEADER_FILL = PatternFill("solid", fgColor="E5E7EB")
    TOTAL_FILL = PatternFill("solid", fgColor="F3F4F6")
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for ci, col in enumerate(df_export.columns, start=1):
        name = str(col)
        is_pct = "(%)" in name or ("비용률" in name and "증감" not in name)
        is_pp = "(%p)" in name
        for ri in range(2, ws.max_row + 1):
            cell = ws.cell(row=ri, column=ci)
            if ci == 1:
                continue
            v = cell.value
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if is_pp:
                    cell.number_format = "+0.0;-0.0;0.0"
                elif is_pct:
                    cell.value = v / 100
                    cell.number_format = "0.0%"
                else:
                    cell.number_format = "#,##0.0" if "증감" in name else "#,##0"
        ws.column_dimensions[get_column_letter(ci)].width = 14 if ci > 1 else 16
    for ri in range(2, ws.max_row + 1):
        if ws.cell(row=ri, column=1).value == "합계":
            for c in ws[ri]:
                c.font = Font(bold=True)
                c.fill = TOTAL_FILL
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "B2"


def render_excel_download(df_export, filename, label="⬇️ 엑셀 다운로드"):
    """DataFrame을 엑셀 파일로 변환해 다운로드 버튼으로 제공."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_export.to_excel(writer, index=False, sheet_name="누적 데이터")
        _style_export_sheet(writer.sheets["누적 데이터"], df_export)
    st.download_button(
        label,
        data=buf.getvalue(),
        file_name=filename,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=False,
    )


def _truncate_by_range(series, cum_start, cum_end, cum_unit):
    """누적 데이터의 시작일/종료일 필터를 적용.
    월별/월마감은 리샘플 라벨이 '그 달의 말일'이라, 종료일이 월중(예: 7/27)이면
    라벨(7/31)이 종료일보다 커서 그 달 전체가 잘못 걸러지는 문제가 있었음.
    → 월 단위(연-월)로 비교해 종료월이 포함되면 살리도록 수정.
    """
    if series.empty:
        return series
    start_ts = pd.Timestamp(cum_start)
    end_ts = pd.Timestamp(cum_end)
    if cum_unit in ("월별", "월마감"):
        mask = (series.index.to_period("M") >= start_ts.to_period("M")) & \
               (series.index.to_period("M") <= end_ts.to_period("M"))
    else:
        mask = (series.index >= start_ts) & (series.index <= end_ts)
    return series[mask]


def compute_bpu_comparison_rows(df_traffic, unit="일별", selected_period_date=None):
    """render_bpu_comparison_table과 동일한 로직(집계 방식·월마감 규칙·부분기간 보정)으로
    지표×BPU 조합별 compute_kpi_deltas 결과를 계산해 구조화된 리스트로 반환한다.
    HTML 렌더링(render_bpu_comparison_table)과 엑셀 내보내기가 이 함수를 공유해서
    두 군데 숫자가 어긋나지 않게 한다."""
    BPU_COLS = ["Total", "e-영업1", "e-영업2", "e-영업3", "e-영업4", "자사", "입점"]
    METRICS = [
        ("트래픽", "전체", "EP UV", False),
        ("거래액", "전체", "거래액(순결제)", False),
        ("구매객수", "전체", "구매객수", False),
        ("CR", "전체", "구매전환율(%)", True),
        ("객단가", "전체", "객단가", False),
        ("트래픽", "회원", "회원UV", False),
        ("거래액", "회원", "회원거래액", False),
        ("트래픽", "신규", "신규UV", False),
        ("거래액", "신규", "신규거래액", False),
        ("트래픽", "기존", "기존UV", False),
        ("거래액", "기존", "기존거래액", False),
    ]
    SUMMABLE_METRICS = {"트래픽", "거래액", "구매객수"}
    cfg = UNIT_CONFIG[unit]

    def _sub_for(bpu_key, member="전체"):
        if bpu_key in BPU_GROUPS:
            return aggregate_traffic(df_traffic, BPU_GROUPS[bpu_key], member)
        return df_traffic[(df_traffic["BPU"] == bpu_key) & (df_traffic["회원구분"] == member)]

    rows = []
    for metric_key, member, metric_label, is_pct in METRICS:
        for bpu_key in BPU_COLS:
            sub = _sub_for(bpu_key, member)
            # CR/객단가는 일별 비율의 평균이 아니라 분자합/분모합으로 계산(metric_kpi_stats)
            stats = metric_kpi_stats(sub, metric_key, unit, selected_period_date) if not sub.empty else None
            rows.append({"metric_label": metric_label, "is_pct": is_pct, "bpu": bpu_key, "stats": stats})
    return rows, cfg, BPU_COLS


def _bpu_cells(stats, is_pct):
    """(값 문자열, 전일비 td, 전주평균비 td, 전년비 td) — 상세표/한눈에표가 공유."""
    if stats is None:
        return "-", "<td>-</td>", "<td>-</td>", "<td>-</td>"
    val_str = f"{stats['current']:.1f}%" if is_pct else f"{stats['current']:,.0f}"
    prev = f"<td class='d'>{format_delta_html(stats['prev_delta'])}{_ref_str(stats.get('prev_value'), is_pct)}</td>"
    avg = f"<td class='d'>{format_delta_html(stats['avg_delta'])}{_ref_str(stats.get('avg_value'), is_pct)}</td>"
    yoy = f"<td class='d'>{format_delta_html(stats['yoy_delta'])}{_ref_str(stats.get('yoy_value'), is_pct)}</td>"
    return val_str, prev, avg, yoy


def render_bpu_comparison_table(df_traffic, unit="일별", selected_period_date=None):
    """사업부별(Total/e-영업1~4/자사/입점) 실적 비교.
    상단의 '조회 단위'와 '기준 시점'을 그대로 따른다 → Total 열은 KPI 카드 값과 일치.
    화면 구성 (예전엔 지표 11개를 표 11개로 쌓아서 약 5,200px이었음):
      1) 한눈에 보기 — 지표 × 사업부 한 장 (값 + 전년비)
      2) 지표별 상세 — 지표 하나를 골라 전일비/전주평균비/전년비까지 확인"""
    rows, cfg, BPU_COLS = compute_bpu_comparison_rows(df_traffic, unit, selected_period_date)

    by_metric = {}
    for r in rows:
        by_metric.setdefault(r["metric_label"], {"is_pct": r["is_pct"], "cells": {}})
        by_metric[r["metric_label"]]["cells"][r["bpu"]] = r["stats"]

    groups = [
        ("전체", ["EP UV", "거래액(순결제)", "구매객수", "구매전환율(%)", "객단가"]),
        ("회원", ["회원UV", "회원거래액"]),
        ("신규", ["신규UV", "신규거래액"]),
        ("기존", ["기존UV", "기존거래액"]),
    ]
    _disp = {"Total": "전체"}

    # --- 1) 한눈에 보기 ---
    st.markdown("**한눈에 보기** <span style='color:#6b7280;font-size:0.8rem;'>· 값 + "
                f"{cfg['yoy_label']}</span>", unsafe_allow_html=True)
    head = "<th>지표</th>" + "".join(f"<th>{_disp.get(b, b)}</th>" for b in BPU_COLS)
    body = []
    for gname, metrics in groups:
        body.append(
            f"<tr><td colspan='{len(BPU_COLS)+1}' style='background:#eef2ff;color:#374151;font-weight:700;"
            f"font-size:0.78rem;padding:4px 10px;'>{gname}</td></tr>"
        )
        for m in metrics:
            info = by_metric.get(m)
            if not info:
                continue
            tds = [f"<td class='m' style='white-space:nowrap;'>{m}</td>"]
            for b in BPU_COLS:
                stt = info["cells"].get(b)
                if stt is None:
                    tds.append("<td class='v'>-</td>")
                    continue
                v, _, _, _ = _bpu_cells(stt, info["is_pct"])
                yd = stt.get("yoy_delta")
                dl = format_delta_html(yd) if yd is not None else ""
                tds.append(
                    f"<td class='v' style='white-space:nowrap;'>{v}<br/>"
                    f"<span style='font-size:0.78em;font-weight:400;'>{dl}</span></td>"
                )
            body.append(f"<tr>{''.join(tds)}</tr>")
    st.markdown(
        f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr>{head}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table></div>",
        unsafe_allow_html=True,
    )

    # --- 2) 지표별 상세 ---
    st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
    st.markdown(
        "**지표별 상세** <span style='color:#6b7280;font-size:0.8rem;'>· "
        f"{cfg['prev_label']} · {cfg['avg_label']} · {cfg['yoy_label']}</span>",
        unsafe_allow_html=True,
    )
    metric_order = [m for _, ms in groups for m in ms if m in by_metric]
    sel = st.radio(
        "지표 선택", metric_order,
        index=metric_order.index("거래액(순결제)") if "거래액(순결제)" in metric_order else 0,
        horizontal=True, key="bpu_cmp_metric", label_visibility="collapsed",
    )
    info = by_metric[sel]
    is_pct = info["is_pct"]
    header_html = "<th>구분</th>" + "".join(f"<th>{_disp.get(b, b)}</th>" for b in BPU_COLS)
    row_val, row_prev, row_avg, row_yoy = [], [], [], []
    for b in BPU_COLS:
        v, prev, avg, yoy = _bpu_cells(info["cells"].get(b), is_pct)
        row_val.append(f"<td class='v'>{v}</td>" if v != "-" else "<td>-</td>")
        row_prev.append(prev)
        row_avg.append(avg)
        row_yoy.append(yoy)
    nw = "style='white-space:nowrap;'"
    st.markdown(
        "<div style='overflow-x:auto;'><table class='summary-table'>"
        f"<thead><tr>{header_html}</tr></thead><tbody>"
        f"<tr><td class='m' {nw}>값</td>{''.join(row_val)}</tr>"
        f"<tr><td class='m' {nw}>{cfg['prev_label']}</td>{''.join(row_prev)}</tr>"
        f"<tr><td class='m' {nw}>{cfg['avg_label']}</td>{''.join(row_avg)}</tr>"
        f"<tr><td class='m' {nw}>{cfg['yoy_label']}</td>{''.join(row_yoy)}</tr>"
        "</tbody></table></div>",
        unsafe_allow_html=True,
    )


def compute_category_yoy_rows(df_category, bpu_value, cat_segment, ff_exclude, unit, selected_period_date, metric_col="거래액", df_traffic=None, keep_zero_current=False):
    """2번 페이지 '카테고리별 요약'표와 완전히 동일한 규칙(세그먼트 필터·핏플랍 제외·
    compute_kpi_deltas)으로 특정 BPU 하나의 카테고리별 metric_col(기본 거래액) stats를 계산한다.
    '전체' 카테고리 행도 포함해서 맨 위에 오도록 반환.

    df_traffic(전체 실적, EP실적)을 넘기면 '전체' 행(합계)은 카테고리 원본 대신 그 BPU의 전체 실적
    값으로 대체한다 — 카테고리 단위는 한 구매가 여러 카테고리에 걸쳐 중복 집계되기 때문.
    (EP실적에는 브랜드가 없어서 핏플랍 제외 상태에서는 대체하지 않는다.)"""
    d = df_category[df_category["BPU"] == bpu_value]
    if d.empty:
        return []
    if "회원구분" in d.columns:
        d = d[d["회원구분"] == cat_segment]
    if ff_exclude:
        d = exclude_ff_brand(d)
    if metric_col not in d.columns:
        raise ValueError(
            f"ep_category.csv에 '{metric_col}' 컬럼이 없어요. 컨버터에서 만든 파일이 맞는지, "
            "혹은 오래된 버전의 컨버터로 만든 파일은 아닌지 확인해주세요."
        )
    d = d[d["브랜드"] == "전체"][["날짜", "카테고리", metric_col]]
    if d.empty:
        return []

    cfg = UNIT_CONFIG[unit]
    _agg = "sum" if unit == "월마감" else "mean"

    def _period_series(_s):
        _ser = _s.resample(cfg["rule"]).agg(_agg)
        if unit == "주별":
            _ser.index = _ser.index - pd.Timedelta(days=6)
        elif unit == "월마감" and not _ser.empty and _s.index.max() < _ser.index[-1]:
            _ser = _ser.iloc[:-1]
        if not _ser.empty:
            _ser = _ser[_ser.index <= selected_period_date]
        return _ser

    # 전체 카테고리 기준으로 '선택한 기간의 마지막 구간'이 어디인지 구해둔다 — 어떤 카테고리가 이번
    # 구간엔 거래가 없고 과거 구간에만 값이 있으면(예: 5월에만 있던 리빙, 25년 4월까지만 있던 캠핑),
    # series의 마지막 값(과거 달 값)이 '현재 값'으로 잘못 표시되던 문제가 있어 그런 카테고리는 뺀다.
    _all_ser = _period_series(d.groupby("날짜")[metric_col].sum().sort_index())
    _expected_last = _all_ser.index[-1] if not _all_ser.empty else None

    rows = []
    for cat_name, g in d.groupby("카테고리"):
        s = g.set_index("날짜")[metric_col].sort_index()
        series = _period_series(s)
        if series.empty or (_expected_last is not None and series.index[-1] != _expected_last):
            continue
        _s_raw = s[s.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s
        stats = compute_kpi_deltas(series, unit, raw_daily=_s_raw)
        if stats is None:
            continue
        # 이번 구간 값이 0이면 보통 숨기지만(거래액 없는 카테고리 제외), keep_zero_current=True면 작년 값이
        # 있는 행은 남겨서(전년비 -100%) 카테고리 합계와 '전체'가 작년 열에서도 맞게 한다.
        if not stats["current"] and not (keep_zero_current and stats.get("yoy_value")):
            continue
        rows.append({"카테고리": cat_name, **stats})

    if df_traffic is not None and not ff_exclude and metric_col in ("트래픽", "거래액", "구매객수"):
        _tr = df_traffic[df_traffic["BPU"] == bpu_value]
        if "회원구분" in _tr.columns:
            _tr = _tr[_tr["회원구분"] == cat_segment]
        # 카테고리 원본이 EP실적보다 하루 이틀 늦게 갱신되는 경우가 있다 — '전체' 행만 더 최신
        # 날짜까지 평균하면 카테고리 행들의 합계와 기간이 어긋나 합계가 전체보다 커 보이므로,
        # 카테고리 원본의 마지막 날짜까지만 쓴다.
        _tr = _tr[_tr["날짜"] <= d["날짜"].max()]
        if not _tr.empty and metric_col in _tr.columns:
            _ts = _tr.set_index("날짜")[metric_col].sort_index()
            _tser = _ts.resample(cfg["rule"]).agg(_agg)
            if unit == "주별":
                _tser.index = _tser.index - pd.Timedelta(days=6)
            elif unit == "월마감" and not _tser.empty and _ts.index.max() < _tser.index[-1]:
                _tser = _tser.iloc[:-1]
            if not _tser.empty:
                _tser = _tser[_tser.index <= selected_period_date]
            _t_raw = _ts[_ts.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else _ts
            _t_stats = compute_kpi_deltas(_tser, unit, raw_daily=_t_raw)
            if _t_stats is not None and _t_stats["current"]:
                rows = [r for r in rows if r["카테고리"] != "전체"]
                rows.append({"카테고리": "전체", **_t_stats})

    # 거래액 내림차순으로 정렬했었는데, 그러면 주간보고 시트가 기간마다 순위 바뀜에
    # 따라 카테고리 행 순서가 계속 들썩여서 기간별 비교가 불편하다는 피드백이 있었음
    # — 이름순 고정으로 바꿔서 같은 카테고리는 항상 같은 자리에 나오게 함.
    _head = [r for r in rows if r["카테고리"] == "전체"]
    _rest = sorted([r for r in rows if r["카테고리"] != "전체"], key=lambda r: r["카테고리"])
    return _head + _rest


DASHBOARD_EVENTS = [
    (pd.Timestamp("2026-08-04"), "최저가쿠폰 초기화(18시)"),
    (pd.Timestamp("2026-08-05"), "다나와 기준 쿠폰 배치"),
    (pd.Timestamp("2026-11-19"), "EP APP 실적 분리 집계 시작(쇼핑검색광고)"),
]

# 집계 기준이 바뀐 시점 — 모든 화면 맨 위에 한 줄 안내로 띄운다(데이터가 그 날짜 이후까지 있을 때만).
# 새 항목은 여기에 추가하면 된다.
DATA_BASIS_NOTES = [
    {
        "start": pd.Timestamp("2026-11-19"),
        "label": "EP APP 실적 분리 집계",
        "detail": "11/19(목)부터 EP APP 실적이 쇼핑검색광고와 나누어져 집계되고 있어요. "
                  "그래서 11/19 이후 EP 거래액이 실제보다 줄어든 것처럼 보일 수 있어요. "
                  "전년비·전주비를 볼 때 감안해주세요.",
    },
]


# ---- EP + 쇼핑검색광고 APP 합산 보기 ----
# 11/19부터 EP APP 실적 일부가 쇼핑검색광고(광고 채널) APP로 분리 집계돼서, 이 날짜 이후
# 광고 APP 실적을 EP에 더해 주면 전년 EP와 같은 기준이 된다. 원본 하나(카테고리 x BPU x 신규여부)로
# 전체/BPU/카테고리/신규를 모두 만들기 때문에 켜도 전체 = BPU합 = 카테고리합이 유지된다.
EP_AD_APP_START = pd.Timestamp("2026-11-19")
# 합산이 실제로 반영된 부분의 제목 옆에만 붙는 초록 표시 (app.py의 _ad_tag()로 사용)
AD_APP_BADGE = (
    " <span data-adapp='1' title='11/19 이후 EP 거래액·구매객수에 쇼핑검색광고 APP 실적을 더한 값이에요. 전년은 EP 그대로예요. "
    "트래픽은 그대로라 CR은 조금 높게 보일 수 있어요.' style='cursor:help;display:inline-block;vertical-align:middle;margin-left:6px;padding:1px 8px;"
    "border-radius:999px;background:#d1fae5;color:#065f46;font-size:0.7rem;font-weight:600;line-height:1.6;"
    "white-space:nowrap;'>쇼검 APP 합산</span>"
)


def _add_ad_metrics(df, add, keys, base_mask):
    """df에서 base_mask & keys가 add와 일치하는 행의 거래액·구매객수에 add(거래액·주문고객수)를 더하고
    CR(%)·객단가를 합계로 재계산한다. df는 복사본이어야 함(제자리 수정). 반환: 못 붙인 거래액 합(행이 없던 몫)."""
    if add is None or add.empty or not base_mask.any():
        return float(add["거래액"].sum()) if add is not None and not add.empty else 0.0
    sub = df.loc[base_mask, keys].copy()
    for k in keys:
        if k != "날짜":
            sub[k] = sub[k].astype(str)
    sub["_i"] = sub.index
    a = add.copy()
    for k in keys:
        if k != "날짜":
            a[k] = a[k].astype(str)
    m = sub.merge(a, on=keys, how="right", indicator=True)
    missing = float(m.loc[m["_merge"] == "right_only", "거래액"].sum())
    m = m[m["_merge"] == "both"]
    if m.empty:
        return missing
    ii = m["_i"].astype(int).values
    g = df.loc[ii, "거래액"].astype(float).values + m["거래액"].values
    c = df.loc[ii, "구매객수"].astype(float).values + m["주문고객수"].values
    t = df.loc[ii, "트래픽"].astype(float).values
    with np.errstate(divide="ignore", invalid="ignore"):
        vals = {"거래액": g, "구매객수": c, "CR": np.where(t > 0, c / t * 100, 0), "객단가": np.where(c > 0, g / c, 0)}
    for col, v in vals.items():
        # 로더가 float32로 줄여둔 컬럼은 같은 dtype으로 맞춰 넣고, 정수 컬럼(업로드 등)은 float로 올린다
        if not pd.api.types.is_float_dtype(df[col].dtype):
            df[col] = df[col].astype("float64")
        df.loc[ii, col] = np.asarray(v, dtype=df[col].dtype)
    return missing


def apply_ep_ad_app(frames, df_ad_cat):
    """EP 실적에 쇼핑검색광고 APP 실적을 더한 복사본을 돌려준다 (원본 DataFrame은 건드리지 않음).
    frames: {"traffic", "category", "total_daily", "total_daily_seg", "chall", "lux"} 중 있는 것만.
    반환: 같은 키의 dict (+ "missing": 붙일 행이 없던 거래액 합).
    - 회원구분: 전체·회원 = 신규+기존(비회원은 거래액이 항상 0이라 회원 = 전체), 신규 = 당년신규여부 Y, 기존 = N. 비회원은 그대로.
    - traffic: BPU Total·e-영업1~4 / category: 브랜드=전체 행(카테고리별 + 카테고리=전체).
      더한 거래액은 category의 '쇼검APP' 열에도 남긴다(브랜드별 화면처럼 합산 전 합계가 필요한 곳에서 뺄 때 사용).
    - total_daily·total_daily_seg·chall(14번)·lux(13번): 채널 EP에 더하고 광고에서 같은 금액을 뺀다 (채널 합계는 그대로).
      13번은 쇼검 원본에 순금+실버 구분이 없어서 '전체 (순금+실버 포함)'에만 들어가도록 구분 '쇼검APP' 행으로 추가한다
      (쇼검 원본의 EP 명품 = 13번 전체와 날짜·신규여부·디바이스별로 같은 것 확인함).
    브랜드·상품 단위, 트래픽, EP채널(Data.xlsx)은 원본에 구분이 없어서 그대로 둔다.
    주문고객수는 카테고리·BPU별 값을 더한 것이라, 여러 카테고리에서 산 고객은 중복된다(전체 구매객수 기준 +1~2%)."""
    out = dict(frames)
    out["missing"] = 0.0
    if df_ad_cat is None or df_ad_cat.empty:
        return out
    ac = df_ad_cat[(df_ad_cat["디바이스"] == "A") & (df_ad_cat["날짜"] >= EP_AD_APP_START)]
    if ac.empty:
        return out
    _cols = ["거래액", "주문고객수"]
    seg = pd.concat([
        ac.assign(회원구분="전체"), ac.assign(회원구분="회원"),
        ac[ac["신규"] == "Y"].assign(회원구분="신규"), ac[ac["신규"] == "N"].assign(회원구분="기존"),
    ])
    by_bpu = seg.groupby(["날짜", "BPU", "회원구분"], as_index=False)[_cols].sum()
    by_total = seg.groupby(["날짜", "회원구분"], as_index=False)[_cols].sum().assign(BPU="Total")

    tr = frames.get("traffic")
    if tr is not None and not tr.empty:
        keys = ["날짜", "BPU", "회원구분"]
        tr = tr.copy().reset_index(drop=True)
        out["missing"] += _add_ad_metrics(
            tr, pd.concat([by_total, by_bpu], ignore_index=True)[keys + _cols], keys, tr["BPU"].notna())
        out["traffic"] = tr

    cat = frames.get("category")
    if cat is not None and not cat.empty and "브랜드" in cat.columns:
        cat = cat.copy().reset_index(drop=True)
        before = cat["거래액"].astype(float)
        by_cat = seg.groupby(["날짜", "BPU", "카테고리", "회원구분"], as_index=False)[_cols].sum()
        cat_add = pd.concat([by_cat, by_bpu.assign(카테고리="전체")], ignore_index=True)
        out["missing"] += _add_ad_metrics(
            cat, cat_add, ["날짜", "BPU", "카테고리", "회원구분"], cat["브랜드"] == "전체")
        cat["쇼검APP"] = (cat["거래액"].astype(float) - before).astype("float32")
        out["category"] = cat

    def _move(df, add, keys):
        # 채널 EP에 더하고 광고에서 같은 금액을 뺀다
        df = df.copy().reset_index(drop=True)
        amt = df[keys].merge(add, on=keys, how="left")["거래액"].fillna(0).values
        sign = (df["채널"] == "EP").astype(int).values - (df["채널"] == "광고").astype(int).values
        df["거래액"] = df["거래액"].astype(float) + amt * sign
        return df

    td = frames.get("total_daily")
    if td is not None and not td.empty:
        out["total_daily"] = _move(td, ac.groupby("날짜", as_index=False)["거래액"].sum(), ["날짜"])
    ts = frames.get("total_daily_seg")
    if ts is not None and not ts.empty:
        out["total_daily_seg"] = _move(ts, by_total[["날짜", "회원구분", "거래액"]], ["날짜", "회원구분"])

    ch = frames.get("chall")
    if ch is not None and not ch.empty:
        kind_of = {bpu: k for k, bpus in KIND_BPU.items() for bpu in bpus}
        add = ac.assign(구분=ac["BPU"].map(kind_of)).groupby(["날짜", "구분", "카테고리"], as_index=False)["거래액"].sum()
        add = add[add["날짜"] <= ch["날짜"].max()]
        out["chall"] = pd.concat(
            [ch, add.assign(채널="EP"), add.assign(채널="광고", 거래액=-add["거래액"])], ignore_index=True,
        )[list(ch.columns)].sort_values("날짜").reset_index(drop=True)

    lux = frames.get("lux")
    if lux is not None and not lux.empty and luxury_has_segments(lux):
        add = ac[(ac["카테고리"] == "명품") & (ac["날짜"] <= lux["날짜"].max())]
        add = add.assign(고객구분=add["신규"].map({"Y": "신규", "N": "기존"}), 구분=LUXURY_AD_APP_KIND)
        add = add.groupby(["날짜", "구분", "고객구분"], as_index=False)[_cols].sum()
        out["lux"] = pd.concat(
            [lux, add.assign(채널="EP"),
             add.assign(채널="광고", 거래액=-add["거래액"], 주문고객수=-add["주문고객수"])], ignore_index=True,
        )[list(lux.columns)].sort_values("날짜").reset_index(drop=True)
    return out


# 25년 1/1~6/16은 아직 비상품랜딩 보정·쥬얼리(잡화→명품) 이동 전 데이터 (둘 다 데이터팀 보정 예정, 2026-12-15 기준).
# (12/9 회신의 "1/1~6/16은 보정 전과 동일"은 현재 상태를 말한 것 — 쥬얼리도 나중에 바뀐다.)
# 보정이 끝난 25년 원본을 받으면 교체하고 이 안내를 지운다.
PRIOR_YEAR_NOTE_END = pd.Timestamp("2025-06-16")
PRIOR_YEAR_NOTE = (
    "ℹ️ 25년 1/1~6/16은 비상품랜딩 보정·쥬얼리(잡화→명품) 이동 전 데이터예요(데이터팀 보정 대기 중). "
    "26년 같은 기간과 비교하면 명품 전년비는 높게, 잡화는 낮게 보이고 정상·이월 트래픽도 다르게 보일 수 있어요."
)


def render_prior_year_note():
    st.markdown(
        "<div style='background:#fffbeb;border:1px solid #fde68a;border-left:4px solid #f59e0b;border-radius:8px;"
        "padding:6px 12px;margin:2px 0 8px;font-size:0.8rem;color:#92400e;line-height:1.55;'>"
        f"{PRIOR_YEAR_NOTE}</div>",
        unsafe_allow_html=True,
    )


def render_data_basis_notes(last_date=None, ad_app_on=None, ad_app_last=None):
    """집계 기준 변경 안내(한 줄 박스). last_date가 변경 시점보다 앞이면 표시하지 않는다.
    ad_app_on: 'EP + 쇼검 APP 합산'이 적용된 상태인지(True/False). None이면 버튼 안내 없이 기존 문구만.
    켜져 있을 때는 상단 박스를 띄우지 않고 실제로 반영된 부분의 제목에만 AD_APP_BADGE를 붙인다.
    (단, 쇼검 APP 원본이 EP실적보다 늦으면 그 뒤 날짜는 EP만이라 전년비가 낮게 보이므로 그때만 경고한다)"""
    if ad_app_on and (last_date is None or pd.Timestamp(last_date) >= EP_AD_APP_START):
        if ad_app_last is not None and last_date is not None and pd.Timestamp(ad_app_last) < pd.Timestamp(last_date):
            st.markdown(
                "<div data-adapp-note='1' style='background:#fff7ed;border:1px solid #fed7aa;border-left:4px solid #f97316;"
                "border-radius:8px;padding:7px 12px;margin:2px 0 8px;font-size:0.82rem;color:#9a3412;line-height:1.55;'>"
                f"⚠️ <b>{pd.Timestamp(ad_app_last) + pd.Timedelta(days=1):%m/%d}부터는 쇼검 APP 원본이 아직 없어서 EP만 보여요.</b> "
                "그 뒤 날짜는 '쇼검 APP 합산' 표시가 있어도 전년비가 실제보다 낮게 보여요.</div>",
                unsafe_allow_html=True,
            )
        return
    for n in DATA_BASIS_NOTES:
        if last_date is not None and pd.Timestamp(last_date) < n["start"]:
            continue
        _hint = (" 사이드바 <b>보기 기준 → EP + 쇼검 APP 합산</b>을 켜면 전년과 같은 기준으로 볼 수 있어요."
                 if ad_app_on is False and n["start"] == EP_AD_APP_START else "")
        st.markdown(
            "<div style='background:#eff6ff;border:1px solid #bfdbfe;border-left:4px solid #3b82f6;border-radius:8px;"
            "padding:7px 12px;margin:2px 0 8px;font-size:0.82rem;color:#1e3a8a;line-height:1.55;'>"
            f"📌 <b>{n['label']}</b> · {n['detail']}{_hint}</div>",
            unsafe_allow_html=True,
        )

# 특정 지표 그래프에만 붙이는 이벤트 (DASHBOARD_EVENTS는 모든 일별 그래프에 공통으로 뜨고,
# 이건 그 지표·매체를 볼 때만 뜬다 — 예: 상품수가 늘어난 원인처럼 한 지표에만 의미 있는 사건).
# metrics: 이 지표 그래프에서만 / bpus: 이 매체 필터일 때만 (None이면 모든 매체)
METRIC_EVENTS = [
    {
        "date": pd.Timestamp("2026-11-10"),
        "label": "[명품] 트렌비 상품 추가 (전시 상품수 증가 원인)",
        "metrics": ("평균 EP 전시 상품수",),
        "bpus": ("Total", "e-영업3", "입점"),
    },
]


def metric_events_for(metric, bpu):
    """지금 보고 있는 지표/매체에 해당하는 지표별 이벤트를 (날짜, 라벨) 목록으로 돌려준다."""
    return [
        (e["date"], e["label"]) for e in METRIC_EVENTS
        if metric in e["metrics"] and (not e.get("bpus") or bpu in e["bpus"])
    ]


# 일별 그래프에 '음영'으로 표시하고 그래프 아래에 설명을 붙이는 기간 메모.
# bpus: 이 매체를 볼 때만 표시 / category: 이 카테고리를 볼 때만 표시 (None이면 전체)
# 새 항목은 여기에 추가하면 된다 (시각은 시:분까지 적어두면 설명에 그대로 나오고, 음영은 날짜 단위로 칠한다).
# kind: 색 구분 — 없으면 "coupon"(쿠폰 운영, 노랑), "issue"(장애·오류, 빨강)
PERIOD_NOTE_STYLES = {
    "coupon": {"icon": "🟨", "bg": "#fffbeb", "border": "#fde68a", "accent": "#f59e0b", "title": "#92400e", "shade": "#fde68a"},
    "issue": {"icon": "🟥", "bg": "#fef2f2", "border": "#fecaca", "accent": "#ef4444", "title": "#991b1b", "shade": "#fca5a5"},
}
DASHBOARD_PERIOD_NOTES = [
    {
        "start": pd.Timestamp("2026-11-04 14:00"),
        "end": pd.Timestamp("2026-11-06 10:00"),
        "label": "명품 EP쿠폰율 상향 (10% → 11%)",
        "bpus": ("입점", "e-영업3", "e-영업4"),
        "category": "명품",
        "detail": "입점 > 명품의 EP쿠폰율을 10%에서 11%로 1%p 올려 운영한 기간이에요.",
    },
    {
        "start": pd.Timestamp("2026-11-06 16:00"),
        "end": pd.Timestamp("2026-11-09 10:00"),
        "label": "e-영업2 EP쿠폰 13% 추가 운영",
        "bpus": ("e-영업2",),
        "category": None,  # 카테고리 전반에 적용된 쿠폰이라 어떤 카테고리를 봐도 표시
        "detail": "e-영업2에 13% EP쿠폰을 추가로 얹어 운영한 기간이에요.",
        "caution": "이 구간의 거래액·구매전환율 변동에는 추가 쿠폰 영향이 섞여 있을 수 있으니, 전후·전년 비교할 때 참고하세요.",
    },
    {
        "start": pd.Timestamp("2026-11-16 11:00"),
        "end": pd.Timestamp("2026-11-23 10:00"),
        "label": "e-영업2 EP쿠폰 13% 추가 운영",
        "bpus": ("e-영업2",),
        "category": None,  # 카테고리 전반에 적용된 쿠폰이라 어떤 카테고리를 봐도 표시
        "detail": "e-영업2에 13% EP쿠폰을 추가로 얹어 운영하는 기간이에요 (11/6~9에 이어 두 번째).",
        "caution": "이 구간의 거래액·구매전환율 변동에는 추가 쿠폰 영향이 섞여 있을 수 있으니, 전후·전년 비교할 때 참고하세요.",
    },
    {
        "start": pd.Timestamp("2026-12-11 10:00"),
        "end": pd.Timestamp("2026-12-14 10:00"),
        "label": "e-영업2 EP쿠폰 13% 추가 운영",
        "bpus": ("e-영업2",),
        "category": None,
        "detail": "e-영업2에 13% EP쿠폰을 추가로 얹어 운영한 기간이에요 (11/6~9, 11/16~23에 이어 세 번째).",
        "caution": "이 구간의 거래액·구매전환율 변동에는 추가 쿠폰 영향이 섞여 있을 수 있으니, 전후·전년 비교할 때 참고하세요.",
    },
    {
        # 11/30 배치 수정은 '오후'로만 전달받아 정확한 시각은 모른다 — 음영은 11/30 하루를 칠하고 설명에는 '오후'로 적는다(start_txt).
        # EP·쇼검 APP이 이 기간 0 근처/마이너스로 급감했다가 12/4부터 정상.
        "start": pd.Timestamp("2026-11-30 12:00"),
        "start_txt": "오후",
        "kind": "issue",
        "end": pd.Timestamp("2026-12-03 16:00"),
        "label": "통합EP/요약EP 딥링크 이슈 (EP+쇼핑검색 APP 급감)",
        "bpus": None,
        "category": None,  # 매체·카테고리와 무관하게 EP 전체에 영향
        "detail": "11/30(월) 오후 통합EP/요약EP 배치 수정 후, 요약EP로 넘어갈 때 딥링크 파라미터가 N으로 넘어가 "
                  "웹 링크로 열린 기간이에요. EP+쇼핑검색 APP 거래액·유입이 급감했고, 12/3(목) 16시에 수정돼 12/4부터 정상이에요.",
        "caution": "이 구간의 EP 거래액·UV·구매객수 전년비는 실제 부진보다 낮게 보일 수 있으니, 전후·전년 비교할 때 참고하세요. "
                   "12/3은 16시까지 영향을 받았어요.",
    },
]


def period_notes_for(bpu, category):
    """지금 보고 있는 매체/카테고리에 해당하는 기간 메모만 골라서 돌려준다."""
    out = []
    for n in DASHBOARD_PERIOD_NOTES:
        if n.get("bpus") and bpu not in n["bpus"]:
            continue
        if n.get("category") and category != n["category"]:
            continue
        out.append(n)
    return out


def _fmt_note_dt(ts):
    return f"{ts.month}/{ts.day}({'월화수목금토일'[ts.weekday()]}) {ts.hour}시" if ts.hour or ts.minute else f"{ts.month}/{ts.day}({'월화수목금토일'[ts.weekday()]})"


def render_period_notes(notes, chart_start=None, chart_end=None):
    """그래프 아래에 기간 메모 설명 상자를 그린다. chart_start/end: 그래프에 보이는 날짜 범위(겹칠 때만 표시)."""
    for n in notes:
        if chart_start is not None and chart_end is not None:
            if n["end"].normalize() < pd.Timestamp(chart_start).normalize() or n["start"].normalize() > pd.Timestamp(chart_end).normalize():
                continue
        dur = n["end"] - n["start"]
        hours = int(dur.total_seconds() // 3600)
        dur_txt = f"{hours // 24}일 {hours % 24}시간" if hours % 24 else f"{hours // 24}일"
        start_txt = n.get("start_txt")  # 정확한 시각을 모를 때('오후' 등) 시각 대신 이 문구를 쓴다
        start_disp = f"{n['start'].month}/{n['start'].day}({'월화수목금토일'[n['start'].weekday()]}) {start_txt}" if start_txt else _fmt_note_dt(n["start"])
        if start_txt:
            dur_txt = "약 " + (f"{hours // 24}일" if hours % 24 < 12 else f"{hours // 24 + 1}일")
        partial = []
        if n["start"].hour or n["start"].minute:
            partial.append(f"{n['start'].month}/{n['start'].day}은 {start_txt or str(n['start'].hour) + '시'}부터")
        if n["end"].hour or n["end"].minute:
            partial.append(f"{n['end'].month}/{n['end'].day}은 {n['end'].hour}시까지")
        partial_txt = (
            f"{', '.join(partial)}만 적용돼서 일 단위 그래프에서는 음영 구간의 {'양 끝날이' if len(partial) > 1 else (str(n['start'].month) + '/' + str(n['start'].day) if (n['start'].hour or n['start'].minute) else str(n['end'].month) + '/' + str(n['end'].day)) + '이'} 부분일이에요. "
            if partial else ""
        )
        sty = PERIOD_NOTE_STYLES[n.get("kind", "coupon")]
        st.markdown(
            f"<div style='background:{sty['bg']};border:1px solid {sty['border']};border-left:4px solid {sty['accent']};border-radius:8px;"
            "padding:10px 14px;margin:6px 0 10px;font-size:0.84rem;color:#374151;line-height:1.65;'>"
            f"<div style='font-weight:700;color:{sty['title']};'>{sty['icon']} {n['label']}</div>"
            f"<div>기간: <b>{start_disp} ~ {_fmt_note_dt(n['end'])}</b> ({dur_txt})</div>"
            f"<div>{n.get('detail', '')}</div>"
            f"<div style='color:#6b7280;font-size:0.8rem;'>{partial_txt}"
            f"{n.get('caution') or '이 구간의 거래액·구매전환율 변동에는 쿠폰율 상향 영향이 섞여 있을 수 있으니, 전후 비교할 때 참고하세요.'}</div></div>",
            unsafe_allow_html=True,
        )


def _is_pct_metric(name):
    """지표 이름이 비율(%) 지표인지: CR, '~율', '(%)'가 들어간 이름 (값은 이미 % 단위)."""
    n = str(name)
    return n == "CR" or "(%)" in n or n.endswith("율") or n.endswith("전환율")


def render_line_chart(chart_df, height=350, unit="일별", yoy_actual_dates=None, ref_date=None, ref_label=None, period_notes=None, yoy_legend_label=None, extra_events=None):
    """줌/팬이 비활성화된 라인 차트 (마커 + 호버 툴팁 포함).
    st.line_chart는 마우스 휠 확대/축소가 기본 활성화돼 스크롤 시 화면이 튀므로,
    Altair로 직접 그려 인터랙션을 끈다. (첫 컬럼=금년 진한 파랑, 둘째=전년 하늘색)
    unit이 '월별'/'월마감'이면 x축을 월 단위(연-월)로 표시한다.
    yoy_actual_dates: chart_df.index와 같은 길이의 날짜 배열/시리즈. '전년' 계열은 화면상
    올해 날짜 위치에 겹쳐 그려지지만(비교하기 좋으라고) 실제 값은 작년 것이므로, 이걸 주면
    '(전년)'이 포함된 계열의 툴팁 날짜만 실제 작년 날짜로 보여준다(안 주면 x축 날짜 그대로).
    일별(비월별) 조회일 땐, DASHBOARD_EVENTS 중 화면에 보이는 날짜 범위에 해당하는 이벤트를
    빨간 점선 세로줄 + 라벨로 같이 표시한다.
    ref_date/ref_label: '지난 연도 흐름 보기'처럼 전년 비교선 없이 그 해 데이터만 단독으로
    그릴 때, 지금 조회 중인 시점이 이 과거 연도 흐름에서 어디쯤(동주/동월)인지 주황 다이아몬드
    마커로 짚어준다(ref_date=chart_df 안에 실제로 있는 날짜, ref_label=마커 옆 설명 문구).
    없으면(None) 마커를 그리지 않는다.
    period_notes: period_notes_for()가 돌려준 기간 메모 목록. 일별 그래프에서 그 기간의 날짜들을 옅은 색
    (쿠폰 = 노랑, 장애 = 빨강) 음영으로 칠하고(그래프 뒤), 그래프 아래에 설명 상자를 붙인다. 다른 조회 단위에선 설명 상자만 붙인다.
    yoy_legend_label: 둘째 계열(비교선)의 범례 문구를 직접 정한다(행사 비교처럼 '전년 동요일'이 아닌 경우)."""
    import altair as alt

    if chart_df is None or chart_df.empty:
        st.info("표시할 데이터가 없습니다.")
        return

    cols = list(chart_df.columns)
    colors = ["#2563eb", "#7dd3fc"][: len(cols)]
    # 비율 지표(CR, ~율, (%))는 값이 이미 % 단위(예: 3.5 = 3.5%)라서 축·툴팁에 소수 1자리 + % 로 보여준다
    # (안 그러면 툴팁이 정수로 반올림돼 '0'이 되고, 축은 SI 접두사로 '800m'처럼 나온다)
    _is_pct = _is_pct_metric(cols[0])

    _df = chart_df.copy()
    _df.index.name = "날짜"

    # 금년(cols[0]) 라인 호버 시 전년비(%)도 같이 보이게 — 같은 날짜의 전년 비교 컬럼
    # (cols[1], "(전년)"이 붙은 컬럼)과 비교해서 미리 계산해둔다. melt 대상 컬럼(cols)에
    # 섞이지 않도록, 계산은 여기서 다 끝내고 결과(딕셔너리)만 남긴다.
    _yoy_col = cols[1] if len(cols) > 1 else None
    _yoy_map = {}
    if _yoy_col is not None:
        # 전년 데이터가 통째로 없으면(브랜드/카테고리 조합에 작년 실적이 아예 없는 경우)
        # 이 컬럼이 전부 None이 되면서 dtype이 object로 잡혀서 .abs() 호출 시
        # "TypeError: bad operand type for abs(): 'NoneType'"가 났음 — 숫자로 강제
        # 변환(coerce)해서 방지한다(변환 안 되는 값은 NaN이 되고, NaN끼리 연산하면
        # 결과도 NaN이라 이후 dropna 등에서 자연스럽게 걸러짐).
        _yoy_numeric = pd.to_numeric(_df[_yoy_col], errors="coerce")
        _cur_numeric = pd.to_numeric(_df[cols[0]], errors="coerce")
        _yoy_pct = (_cur_numeric - _yoy_numeric) / _yoy_numeric.abs() * 100
        _yoy_map = _yoy_pct.to_dict()

    long_df = _df[cols].reset_index().melt("날짜", var_name="구분", value_name="값")
    long_df = long_df.dropna(subset=["값"])
    long_df["값_표시"] = long_df["값"].map(lambda v: f"{v:,.1f}%" if _is_pct else f"{v:,.0f}")

    if _yoy_map:
        long_df["전년비"] = long_df["날짜"].map(_yoy_map)
        long_df["전년비_표시"] = long_df.apply(
            lambda r: (f"{'' if r['전년비'] >= 0 else '△'}{abs(r['전년비']):.1f}%"
                       if r["구분"] == cols[0] and pd.notna(r["전년비"]) else "-"),
            axis=1,
        )
    else:
        long_df["전년비_표시"] = "-"

    # 범례 문구를 간소화한다 — 파랑(cols[0])은 항상 "N년"(데이터의 최신 연도, 동적 계산이라
    # 해가 바뀌어도 하드코딩 없이 자동으로 맞음), 하늘(cols[1])은 조회단위별로 미리 정한
    # 짧은 문구로. 원래 컬럼명("거래액"/"전년동요일비(전년)" 등)은 이제 legend/tooltip에
    # 안 보이고, 대신 아래 매핑된 라벨만 쓴다.
    _YOY_LEGEND_LABEL = {
        "일별": "전년 동요일", "주별": "전년 동일주차",
        "월별": "전년 동요일", "월마감": "전년 동월",
    }
    _cur_year_label = f"{int(pd.DatetimeIndex(chart_df.index).year.max()) % 100}년"
    _yoy_display_label = yoy_legend_label or _YOY_LEGEND_LABEL.get(unit, "전년")
    _label_map = {cols[0]: _cur_year_label}
    if len(cols) > 1:
        _label_map[cols[1]] = _yoy_display_label
    long_df["구분"] = long_df["구분"].map(lambda c: _label_map.get(c, c))
    cols = [_label_map.get(c, c) for c in cols]  # 아래 색상 도메인도 같이 맞춘다

    # 전년 비교선의 툴팁 날짜를 실제 작년 날짜로 교체 (x축 위치는 올해 날짜 그대로 유지)
    long_df["_tooltip_date"] = long_df["날짜"]
    if yoy_actual_dates is not None:
        _actual_map = dict(zip(pd.DatetimeIndex(chart_df.index), pd.DatetimeIndex(yoy_actual_dates)))
        _is_yoy_row = long_df["구분"] == _yoy_display_label
        long_df.loc[_is_yoy_row, "_tooltip_date"] = long_df.loc[_is_yoy_row, "날짜"].map(_actual_map)

    _is_monthly = unit in ("월별", "월마감")
    _event_rows = []
    _shade_labels = []
    if _is_monthly:
        x_enc = alt.X(
            "날짜:T", title=None, timeUnit="yearmonth",
            axis=alt.Axis(format="%Y-%m", labelAngle=0),
        )
        _date_fmt = "%Y-%m"
    else:
        # temporal(T) 타입 x축은 Vega-Lite가 자체적으로 '보기 좋은' 틱 간격을 자동으로 골라서,
        # 며칠 안 되는 좁은 구간에서도 하루에 여러 개의 틱(포맷은 %m/%d라 같은 날짜로 중복 표시)이
        # 찍히는 문제가 있었음. 실제 데이터 포인트 날짜만 문자열 라벨(ordinal)로 써서 방지하고,
        # 점이 많으면(20개 초과) 라벨을 적당히 솎아서 겹치지 않게 한다.
        long_df["_date_label"] = long_df["날짜"].dt.strftime("%m/%d")
        _uniq_dates = sorted(long_df["날짜"].unique())
        _label_order = [pd.Timestamp(d).strftime("%m/%d") for d in _uniq_dates]
        _n = len(_label_order)
        if _n > 20:
            _step = -(-_n // 20)  # ceil(n/20)
            _tick_vals = _label_order[::_step]
            if _label_order[-1] not in _tick_vals:
                _tick_vals.append(_label_order[-1])
        else:
            _tick_vals = _label_order
        _shade_labels = []
        for _n in (period_notes or []):
            _s0, _e0 = _n["start"].normalize(), _n["end"].normalize()
            for _d in _uniq_dates:
                if _s0 <= pd.Timestamp(_d).normalize() <= _e0:
                    _shade_labels.append((pd.Timestamp(_d).strftime("%m/%d"), _n["label"], _n.get("kind", "coupon")))
        # 음영(사각형)을 같이 그리려면 x축이 칸(band) 스케일이어야 해서, 음영이 있을 때만 바꾼다
        x_enc = alt.X(
            "_date_label:O", title=None, sort=_label_order,
            axis=alt.Axis(labelAngle=0, values=_tick_vals),
            **({"scale": alt.Scale(type="band", paddingInner=0, paddingOuter=0)} if _shade_labels else {}),
        )
        _date_fmt = "%Y-%m-%d"

        # 화면에 보이는 날짜 범위 안에 있는 이벤트만 세로 점선+라벨로 표시
        _event_rows = []
        # extra_events: 이 그래프에만 붙일 (날짜, 라벨) 목록 — metric_events_for()가 만들어 준다
        for ev_date, ev_label in list(DASHBOARD_EVENTS) + list(extra_events or []):
            if ev_date.normalize() in set(pd.DatetimeIndex(_uniq_dates).normalize()):
                _event_rows.append({"_date_label": ev_date.strftime("%m/%d"), "이벤트": ev_label})

    chart = (
        alt.Chart(long_df)
        .mark_line(strokeWidth=3, point=alt.OverlayMarkDef(size=45, filled=True, opacity=1))
        .encode(
            x=x_enc,
            y=alt.Y(
                "값:Q", title=None, scale=alt.Scale(zero=False),
                axis=(alt.Axis(format=".1f", labelExpr="datum.label + '%'") if _is_pct else alt.Axis(format="~s")),
            ),
            color=alt.Color(
                "구분:N",
                scale=alt.Scale(domain=cols, range=colors),
                legend=alt.Legend(orient="bottom", title=None),
            ),
            tooltip=[
                alt.Tooltip("_tooltip_date:T", title="날짜", format=_date_fmt),
                alt.Tooltip("구분:N", title="구분"),
                alt.Tooltip("값_표시:N", title="값"),
                alt.Tooltip("전년비_표시:N", title="전년비"),
            ],
        )
        .properties(height=height)
    )

    if _event_rows:
        _ev_df = pd.DataFrame(_event_rows)
        # 세로선 없이, 금년(cols[0]) 라인의 그 날짜 실제 값 위치에만 마커를 찍는다
        _main_vals = long_df[long_df["구분"] == cols[0]][["_date_label", "값"]]
        _ev_df = _ev_df.merge(_main_vals, on="_date_label", how="left").dropna(subset=["값"])
        if not _ev_df.empty:
            _ev_marker = alt.Chart(_ev_df).mark_point(
                shape="triangle-down", size=110, color="#dc2626", filled=True, opacity=0.95,
            ).encode(
                x=alt.X("_date_label:O", sort=_label_order),
                y=alt.Y("값:Q"),
                tooltip=[alt.Tooltip("_date_label:N", title="날짜"), alt.Tooltip("이벤트:N", title="이벤트")],
            )
            chart = alt.layer(chart, _ev_marker).resolve_scale(x="shared", y="shared")

    _ref_matched = False
    if ref_date is not None:
        _ref_ts = pd.Timestamp(ref_date)
        _ref_main = long_df[long_df["구분"] == cols[0]]
        if _is_monthly:
            _ref_match = _ref_main[_ref_main["날짜"].dt.to_period("M") == _ref_ts.to_period("M")]
        else:
            _ref_match = _ref_main[_ref_main["날짜"] == _ref_ts.normalize()]
        if not _ref_match.empty:
            _ref_matched = True
            _ref_df = _ref_match.iloc[[0]].copy()
            _ref_df["_ref_label"] = ref_label or "현재 조회 시점"
            _ref_marker = alt.Chart(_ref_df).mark_point(
                shape="diamond", size=200, color="#f59e0b", filled=True, opacity=1,
                stroke="#b45309", strokeWidth=2,
            ).encode(
                x=x_enc,
                y=alt.Y("값:Q"),
                tooltip=[
                    alt.Tooltip("_tooltip_date:T", title="날짜", format=_date_fmt),
                    alt.Tooltip("_ref_label:N", title="표시"),
                    alt.Tooltip("값_표시:N", title="값"),
                ],
            )
            chart = alt.layer(chart, _ref_marker).resolve_scale(x="shared", y="shared")

    if _shade_labels:
        _shade_df = pd.DataFrame(_shade_labels, columns=["_date_label", "기간 메모", "kind"])
        _shades = [
            alt.Chart(_g).mark_rect(color=PERIOD_NOTE_STYLES[_kind]["shade"], opacity=0.5).encode(
                x=alt.X("_date_label:O", sort=_label_order),
                tooltip=[alt.Tooltip("_date_label:N", title="날짜"), alt.Tooltip("기간 메모:N", title="기간 메모")],
            )
            for _kind, _g in _shade_df.groupby("kind", sort=False)
        ]
        chart = alt.layer(*_shades, chart).resolve_scale(x="shared", y="shared")

    # .interactive()를 호출하지 않으므로 휠 확대/축소·드래그 팬이 비활성화됨
    st.altair_chart(chart, use_container_width=True)

    if period_notes:
        render_period_notes(period_notes, pd.DatetimeIndex(chart_df.index).min(), pd.DatetimeIndex(chart_df.index).max())
    if _event_rows:
        _ev_caption = "  ·  ".join(f"📌 {r['_date_label']} {r['이벤트']}" for r in _event_rows)
        st.caption(_ev_caption)
    if _ref_matched:
        st.caption(f"🔶 {ref_label or '현재 조회 시점'}")


def render_category_compare_chart(df_wide, height=320, unit="일별", metric_label="거래액"):
    """카테고리 여러 개의 흐름을 한 차트에 겹쳐 그린다.
    render_line_chart는 '금년 1개 + 전년 비교 1개' 정확히 2계열만 상정하고 있어서
    (색상 팔레트도 2개뿐, 전년비 툴팁도 cols[0] 전용) 카테고리 N개 비교에는 못 쓴다.
    이 함수는 전년비교선·이벤트 마커 없이(계열이 늘어나면 오히려 더 복잡해져서) 카테고리별
    라인만 겹쳐 그리는 용도로 따로 뺐다. df_wide: index=날짜, columns=카테고리명.
    metric_label: "거래액"/"트래픽"/"구매객수"/"CR"/"객단가" — 축·툴팁 단위 표시를 결정한다
    (Vega의 기본 SI 접두사 포맷("~s")은 "50M"처럼 알파벳 단위를 쓰는데, 거래액처럼 값이 큰
    지표는 "5,000만원"에 익숙한 국내 보고서 관행에 안 맞아서 "백만" 단위를 직접 계산해 붙인다)."""
    import altair as alt

    if df_wide is None or df_wide.empty:
        st.info("표시할 데이터가 없습니다.")
        return

    cols = list(df_wide.columns)
    _palette = ["#2563eb", "#f97316", "#16a34a", "#db2777", "#7c3aed", "#0891b2", "#ca8a04"]
    colors = [_palette[i % len(_palette)] for i in range(len(cols))]

    if metric_label == "CR":
        y_axis = alt.Axis(title=None, format=".1f", labelExpr="datum.label + '%'")
        tooltip_val = alt.Tooltip("값:Q", title="값", format=",.1f")
    elif metric_label == "거래액":
        # 축 라벨만 "N백만"으로 줄여 보여주고(값/1,000,000), 툴팁은 원 단위 정확한 값 그대로.
        y_axis = alt.Axis(title=None, labelExpr="format(datum.value / 1000000, ',.0f') + '백만'")
        tooltip_val = alt.Tooltip("값:Q", title="값", format=",.0f")
    else:
        y_axis = alt.Axis(title=None, format=",.0f")
        tooltip_val = alt.Tooltip("값:Q", title="값", format=",.0f")

    _df = df_wide.copy()
    _df.index.name = "날짜"
    long_df = _df.reset_index().melt("날짜", var_name="카테고리", value_name="값")
    long_df = long_df.dropna(subset=["값"])
    if long_df.empty:
        st.info("표시할 데이터가 없습니다.")
        return

    _is_monthly = unit in ("월별", "월마감")
    if _is_monthly:
        x_enc = alt.X("날짜:T", title=None, timeUnit="yearmonth", axis=alt.Axis(format="%Y-%m", labelAngle=0))
        tooltip_date = alt.Tooltip("날짜:T", title="날짜", format="%Y-%m")
    else:
        # render_line_chart와 동일한 이유로 temporal(T) x축 대신 실제 데이터 날짜만
        # 문자열(ordinal) 라벨로 써서, 좁은 구간에서 틱이 중복 표시되는 문제를 피한다.
        long_df["_date_label"] = long_df["날짜"].dt.strftime("%m/%d")
        _uniq_dates = sorted(long_df["날짜"].unique())
        _label_order = [pd.Timestamp(d).strftime("%m/%d") for d in _uniq_dates]
        _n = len(_label_order)
        if _n > 20:
            _step = -(-_n // 20)  # ceil(n/20)
            _tick_vals = _label_order[::_step]
            if _label_order[-1] not in _tick_vals:
                _tick_vals.append(_label_order[-1])
        else:
            _tick_vals = _label_order
        x_enc = alt.X("_date_label:O", title=None, sort=_label_order, axis=alt.Axis(labelAngle=0, values=_tick_vals))
        tooltip_date = alt.Tooltip("_date_label:N", title="날짜")

    chart = (
        alt.Chart(long_df)
        .mark_line(strokeWidth=3, point=alt.OverlayMarkDef(size=40, filled=True, opacity=1))
        .encode(
            x=x_enc,
            y=alt.Y("값:Q", title=None, axis=y_axis, scale=alt.Scale(zero=False)),
            color=alt.Color(
                "카테고리:N", scale=alt.Scale(domain=cols, range=colors),
                legend=alt.Legend(orient="bottom", title=None),
            ),
            tooltip=[tooltip_date, alt.Tooltip("카테고리:N", title="카테고리"), tooltip_val],
        )
        .properties(height=height)
    )
    # .interactive()를 호출하지 않으므로 휠 확대/축소·드래그 팬이 비활성화됨
    st.altair_chart(chart, use_container_width=True)


FORECAST_BPU_ROWS = {"Total": None, "자사": BPU_GROUPS["자사"], "정상": ["e-영업1"], "이월": ["e-영업2"], "입점": BPU_GROUPS["입점"]}


def compute_monthly_forecast_series(df, num_col, den_col, year, bpu_list, segment="전체", agg="sum"):
    """1~12월 각각의 (분자합계, 분모합계)를 계산한다. 진행 중인(마지막) 달은 일할계산으로
    마감예상 처리 — 지금까지의 합계를 경과일수로 나눠 이번 달 전체 일수만큼 곱해서 추정.
    완성된(지나간) 달은 그대로 실제 합계, 아직 시작 안 한 달은 (0, 0).
    den_col이 None이면 절대값 지표(거래액/트래픽 등)라 분모 계산은 건너뛴다.

    agg="avg"면 합산 대신 그 달의 일평균을 쓰고, 일할계산(월말까지 확대)도 하지 않는다 —
    전시상품수처럼 '그 시점의 스냅샷' 성격의 지표는 날짜가 늘어난다고 값이 비례해서
    커지는 게 아니라서, 합산하거나 일할계산으로 부풀리면 의미 없는 숫자가 된다(예:
    30일 평균이 아니라 30일치를 다 더해버리면 실제 전시상품수의 30배가 찍힘). 지금까지의
    평균이 이미 최선의 추정치라 확대 없이 그대로 쓴다."""
    if bpu_list is None:
        # "Total"을 뜻하는 bpu_list=None인 경우: 데이터에 BPU="Total" 행이 실제로 있으면
        # 그걸 쓰고(df_traffic처럼), 없으면(쿠폰 데이터처럼 Total 집계행 자체가 없는 소스)
        # e-영업1~4를 다 더해서 Total을 만든다.
        if "Total" in df["BPU"].unique().tolist():
            sub = df[df["BPU"] == "Total"]
        else:
            sub = df[df["BPU"].isin(["e-영업1", "e-영업2", "e-영업3", "e-영업4"])]
    else:
        sub = df[df["BPU"].isin(bpu_list)]
    if "회원구분" in sub.columns and segment in sub["회원구분"].unique().tolist():
        sub = sub[sub["회원구분"] == segment]
    _abs_last = df["날짜"].max()
    nums, dens = [], []
    for m in range(1, 13):
        m_start = pd.Timestamp(year, m, 1)
        m_end = (m_start + pd.offsets.MonthBegin(1)) - pd.Timedelta(days=1)
        if m_start > _abs_last:
            nums.append(0.0)
            dens.append(0.0 if den_col else None)
            continue
        month_data = sub[(sub["날짜"] >= m_start) & (sub["날짜"] <= min(m_end, _abs_last))]
        days_elapsed = month_data["날짜"].nunique()
        if days_elapsed == 0:
            nums.append(0.0)
            dens.append(0.0 if den_col else None)
            continue
        days_in_month = m_end.day
        if agg == "avg":
            num_sum = month_data[num_col].mean()
            den_sum = month_data[den_col].mean() if den_col else None
        else:
            num_sum = month_data[num_col].sum()
            den_sum = month_data[den_col].sum() if den_col else None
            _is_partial = m_end > _abs_last  # 이번 달 마지막날이 아직 안 지났으면 진행 중
            if _is_partial:
                num_sum = num_sum / days_elapsed * days_in_month
                if den_sum is not None:
                    den_sum = den_sum / days_elapsed * days_in_month
        nums.append(num_sum)
        dens.append(den_sum)
    return nums, dens


def build_forecast_table(df_traffic, metric_label, num_col, den_col, year, segment="전체", is_ratio=False, ratio_scale=1.0, agg="sum"):
    """지표 하나(예: 거래액)에 대해 Total/자사/정상/이월/입점 5개 행 x 1~12월+합계 컬럼의
    DataFrame을 만든다. is_ratio=True면 분자/분모를 각각 예상한 뒤 나눠서 비율을 재계산한다
    (비율 지표는 절대 단순평균 금지 원칙 — 예상 CR = 예상 구매객수/예상 트래픽 이런 식으로).
    agg="avg"면(전시상품수 등 스냅샷 지표) 월별 칸도 평균으로 계산하고(compute_monthly_
    forecast_series 참고), '합계' 칸도 월별 평균끼리 단순 평균하지 않고 연초~현재까지
    실제 존재하는 모든 날짜를 다시 한 번 평균낸다 — 월마다 날짜 수가 달라서 월평균의
    평균을 내면 짧은 달이 과대/과소 반영되기 때문."""
    rows = []
    for row_name, bpu_list in FORECAST_BPU_ROWS.items():
        nums, dens = compute_monthly_forecast_series(df_traffic, num_col, den_col, year, bpu_list, segment, agg=agg)
        if is_ratio:
            vals = [
                (n / d * ratio_scale) if (d and d != 0) else (0.0 if n == 0 else None)
                for n, d in zip(nums, dens)
            ]
        else:
            vals = nums
        row = {"구분": row_name}
        for m, v in enumerate(vals, start=1):
            row[f"{m}월"] = v
        if is_ratio:
            _tot_num = sum(nums)
            _tot_den = sum(d for d in dens if d)
            row["합계"] = (_tot_num / _tot_den * ratio_scale) if _tot_den else 0.0
        elif agg == "avg":
            if bpu_list is None:
                _sub_all = df_traffic[df_traffic["BPU"] == "Total"] if "Total" in df_traffic["BPU"].unique().tolist() \
                    else df_traffic[df_traffic["BPU"].isin(["e-영업1", "e-영업2", "e-영업3", "e-영업4"])]
            else:
                _sub_all = df_traffic[df_traffic["BPU"].isin(bpu_list)]
            if "회원구분" in _sub_all.columns and segment in _sub_all["회원구분"].unique().tolist():
                _sub_all = _sub_all[_sub_all["회원구분"] == segment]
            _year_data = _sub_all[_sub_all["날짜"].dt.year == year]
            row["합계"] = _year_data[num_col].mean() if not _year_data.empty else None
        else:
            row["합계"] = sum(nums)
        rows.append(row)
    df_out = pd.DataFrame(rows).set_index("구분")
    df_out.attrs["metric_label"] = metric_label
    return df_out


_DIGIT_HAS_BATCHIM = {"0": True, "1": False, "2": False, "3": True, "4": False, "5": False, "6": True, "7": True, "8": True, "9": True}


def _has_batchim(word):
    """단어 마지막 글자의 받침 유무를 판단한다 (한글이면 유니코드 계산, 숫자로 끝나면
    그 숫자의 한국어 발음 기준 — 'e-영업1'처럼 BPU 이름이 숫자로 끝나는 경우 대응)."""
    if not word:
        return False
    last = word[-1]
    if last.isdigit():
        return _DIGIT_HAS_BATCHIM.get(last, False)
    if "가" <= last <= "힣":
        return (ord(last) - ord("가")) % 28 != 0
    return False


def _emphasize(text):
    """인사이트 결론/액션 문구를 노란 배경으로 강조 표시."""
    return f"<span style='background:#fef3c7;padding:1px 5px;border-radius:4px;font-weight:600;'>{text}</span>"


def _josa_ga(word):
    """단어 뒤에 '이' 또는 '가'를 자동으로 붙인다."""
    return "이" if _has_batchim(word) else "가"


def _josa_eun(word):
    """단어 뒤에 '은' 또는 '는'을 자동으로 붙인다."""
    return "은" if _has_batchim(word) else "는"


def generate_rule_based_insights(bpu_rows, bpu_cfg, category_movers=None, coupon_stats=None, forecast_stats=None):
    """규칙 기반 자동 인사이트. 이미 계산된 stats(compute_bpu_comparison_rows 결과 등)만
    받아서 문장으로 조립한다 — LLM을 호출하지 않으므로 화면에 보이는 숫자와 항상 100%
    일치하고, 할루시네이션(엉뚱한 숫자를 말하는) 위험이 없다.
    각 섹션은 {"title": str, "body": str} 형태로 반환하고, 필요한 입력이 없으면(예:
    category_movers=None) 해당 섹션은 건너뛴다."""
    sections = []
    _prev_label = bpu_cfg.get("prev_label", "전기간비")
    _yoy_label = bpu_cfg.get("yoy_label", "전년비")

    def _find(metric_label, bpu="Total"):
        for r in bpu_rows:
            if r["metric_label"] == metric_label and r["bpu"] == bpu and r["stats"]:
                return r["stats"]
        return None

    def _fmt(v, is_pct=False):
        if v is None or pd.isna(v):
            return "-"
        return f"{v:.1f}%" if is_pct else f"{v:,.0f}"

    def _fmt_delta(v):
        return format_delta_html(v) if v is not None else "-"

    # 1) 기본 지표 해석
    _gmv = _find("거래액(순결제)")
    _uv = _find("EP UV")
    _cr = _find("구매전환율(%)")
    _aov = _find("객단가")
    if _gmv:
        _body = (
            f"거래액 {_fmt(_gmv['current'])} ({_prev_label} {_fmt_delta(_gmv.get('prev_delta'))}, "
            f"{_yoy_label} {_fmt_delta(_gmv.get('yoy_delta'))}) · "
            f"트래픽 {_fmt(_uv['current']) if _uv else '-'} · "
            f"CR {_fmt(_cr['current'], True) if _cr else '-'} · "
            f"객단가 {_fmt(_aov['current']) if _aov else '-'}"
        )
        sections.append({"title": "① 이번 기간 기본 지표는?", "body": _body})

    # 2) 자사 vs 입점 성장 비교
    _gmv_jasa = _find("거래액(순결제)", "자사")
    _gmv_ipjeom = _find("거래액(순결제)", "입점")
    if _gmv_jasa and _gmv_ipjeom:
        _jy, _iy = _gmv_jasa.get("yoy_delta"), _gmv_ipjeom.get("yoy_delta")
        if _jy is not None and _iy is not None:
            _leader = "자사" if _jy > _iy else "입점"
            _body = (
                f"자사 거래액 {_yoy_label} {_fmt_delta(_jy)}, 입점 거래액 {_yoy_label} {_fmt_delta(_iy)}.<br>"
                f"{_emphasize(f'{_leader}{_josa_ga(_leader)} 더 빠르게 성장하고 있어요.')}"
            )
            sections.append({"title": "② 자사·입점 중 어디가 더 크고 있나?", "body": _body})

    # 3) BPU별 병목/기회 — 거래액뿐 아니라 트래픽·CR도 같이 봐서, 부진이 '유입 감소'
    # 때문인지 '전환율 저하' 때문인지 원인까지 구분해서 보여준다.
    _bpu_names = ["e-영업1", "e-영업2", "e-영업3", "e-영업4"]
    _bpu_yoys = [(b, _find("거래액(순결제)", b)) for b in _bpu_names]
    _bpu_yoys = [(b, s.get("yoy_delta")) for b, s in _bpu_yoys if s and s.get("yoy_delta") is not None]
    if len(_bpu_yoys) >= 2:
        _bpu_yoys.sort(key=lambda x: x[1], reverse=True)
        _best_b, _best_v = _bpu_yoys[0]
        _worst_b, _worst_v = _bpu_yoys[-1]
        _worst_uv = _find("EP UV", _worst_b)
        _worst_cr = _find("구매전환율(%)", _worst_b)
        _cause_bits = []
        if _worst_uv and _worst_uv.get("yoy_delta") is not None:
            _cause_bits.append(f"트래픽 {_yoy_label} {_fmt_delta(_worst_uv['yoy_delta'])}")
        if _worst_cr and _worst_cr.get("yoy_delta") is not None:
            _cause_bits.append(f"CR {_yoy_label} {_fmt_delta(_worst_cr['yoy_delta'])}")
        _cause_txt = f" (원인 분해 — {' · '.join(_cause_bits)})" if _cause_bits else ""
        _body = (
            f"거래액 {_yoy_label} 기준 <b>{_best_b}</b>{_josa_ga(_best_b)} 가장 좋아요({_fmt_delta(_best_v)}).<br>"
            f"반대로 <b>{_worst_b}</b>{_josa_eun(_worst_b)} {_fmt_delta(_worst_v)}로 가장 부진해요{_cause_txt}"
            f" — {_emphasize('우선 점검이 필요해요.')}"
        )
        sections.append({"title": "③ 가장 큰 병목·기회는 어디?", "body": _body})

    # 4) 카테고리 하이라이트 — 비율(전년비 %) 기준 상승/하락에 더해, 절대액(거래액 실제
    # 감소분) 기준으로 영향도가 가장 큰 카테고리도 같이 본다. 비율만 보면 원래 작았던
    # 카테고리가 확 꺾여도(예: -90%) 튀어 보이는데, 실제 사업에 미치는 영향은 절대액이
    # 큰 카테고리(예: -15%지만 규모가 훨씬 큰 경우)가 더 클 수 있어서 둘 다 봐야 한다.
    if category_movers:
        _lines = []
        _all_cats_flat = []
        for _item in category_movers:
            _bpu_name, _tops, _bottoms = _item[0], _item[1], _item[2]
            _all_movers = _item[3] if len(_item) > 3 else []
            # 상승/하락을 BPU당 한 줄로 합친다 (예전엔 두 줄이라 BPU 4개면 8줄까지
            # 늘어나서 너무 길었음 - 사용자 피드백으로 줄임).
            _bits = []
            if _tops:
                _bits.append(f"최대 상승(비율): <b>{_tops[0]['카테고리']}</b> ({_fmt_delta(_tops[0]['전년비'])})")
            if _bottoms:
                _bits.append(f"최대 하락(비율): <b>{_bottoms[0]['카테고리']}</b> ({_fmt_delta(_bottoms[0]['전년비'])})")
            if _bits:
                _lines.append(f"{_bpu_name} " + " · ".join(_bits))
            for _c in _all_movers:
                if _c.get("작년거래액") is not None:
                    _all_cats_flat.append({**_c, "BPU": _bpu_name, "절대변화": _c["거래액"] - _c["작년거래액"]})
        if _lines:
            sections.append({"title": "④ 카테고리 중 뭐가 성장을 끌고/깎아먹나? (비율 기준)", "body": "<br>".join(_lines)})

        if _all_cats_flat:
            _worst_abs = min(_all_cats_flat, key=lambda r: r["절대변화"])
            _best_abs = max(_all_cats_flat, key=lambda r: r["절대변화"])
            _abs_body = (
                f"{_emphasize('비율은 작아 보여도 실제 매출 임팩트는 이쪽이 더 클 수 있어요.')}<br>"
                f"절대액 기준 가장 큰 감소: <b>{_worst_abs['BPU']} · {_worst_abs['카테고리']}</b> "
                f"{_worst_abs['절대변화']:,.0f} ({_fmt_delta(_worst_abs['전년비'])})<br>"
                f"가장 큰 증가: <b>{_best_abs['BPU']} · {_best_abs['카테고리']}</b> +{_best_abs['절대변화']:,.0f}"
            )
            sections.append({"title": "④-2 절대 매출액 기준으로는 어디 영향이 가장 큰가?", "body": _abs_body})

    # 5) 쿠폰 비용 효율 (옵션)
    if coupon_stats and coupon_stats.get("비용률") is not None:
        _rate = coupon_stats["비용률"]
        _rate_prev = coupon_stats.get("비용률_전기간")
        if _rate_prev is not None:
            _dir = "상승" if _rate > _rate_prev else "하락"
            _body = f"비용률 {_rate:.2f}% (지난 기간 {_rate_prev:.2f}% 대비 {_dir}). 거래액 대비 쿠폰 지출 비중을 계속 지켜봐야 해요."
        else:
            _body = f"비용률 {_rate:.2f}%."
        sections.append({"title": "⑤ 쿠폰 비용 효율은 괜찮나?", "body": _body})

    # 6) 마감예상 vs 작년 (옵션)
    if forecast_stats and forecast_stats.get("yoy") is not None:
        _fy = forecast_stats["yoy"]
        _fm = forecast_stats.get("month", "이번 달")
        _tone = "양호해요" if _fy >= 0 else "작년보다 부진할 것으로 보여요"
        _body = f"{_fm} 마감예상 거래액이 작년 동월 대비 {_fmt_delta(_fy)} — {_tone}."
        sections.append({"title": "⑥ 이번 달 마감예상이 작년 대비 어떤가?", "body": _body})

    return sections


def generate_forecast_report_insight(df_traffic, df_category, df_coupon_daily, forecast_year, fc_cur_month_num):
    """10번 페이지(마감 예상 실적) 전용 리포트형 자동 인사이트. 사용자가 실제로 쓰는
    수기 리포트 양식(▶ N월 실적: 전년 동기간비 .../- N월 마감 실적(예상): .../- 전달
    비용률...)에 맞춰 한 섹션으로 조립한다. 숫자는 전부 이 함수 안에서 새로 계산하고
    (기존 자동요약 문구를 재사용하지 않음), 화면의 다른 표들과 같은 원본 df를 그대로 써서
    항상 숫자가 일치하게 한다."""
    if not fc_cur_month_num:
        return []
    cm, py = fc_cur_month_num, forecast_year - 1

    def _fmt_eok(v):
        if v is None or pd.isna(v):
            return "-"
        return f"{v / 1e8:,.1f}억"

    def _fmt_pct(v):
        return format_delta_html(v) if v is not None else "-"

    # --- ① 전년 동기간비 (이번 달 지금까지의 실제값 vs 작년 동요일 — 대시보드 전체에서
    # 쓰는 364일 고정 오프셋 매칭 규칙과 통일. 달력상 같은 날짜(예: 9/1~9/28)로 맞추면
    # 요일 구성이 달라져서 숫자가 어긋난다는 피드백으로 동요일 매칭으로 바꿈) ---
    _abs_last = df_traffic["날짜"].max()
    _cm_start = pd.Timestamp(forecast_year, cm, 1)
    _cur_dates = pd.date_range(_cm_start, _abs_last)
    _py_dates = _cur_dates - pd.Timedelta(days=364)

    def _actual_sum(dates, col):
        s = df_traffic[
            (df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")
            & (df_traffic["날짜"].isin(dates))
        ]
        return s[col].sum()

    _gmv_cur = _actual_sum(_cur_dates, "거래액")
    _gmv_py = _actual_sum(_py_dates, "거래액")
    _trf_cur = _actual_sum(_cur_dates, "트래픽")
    _trf_py = _actual_sum(_py_dates, "트래픽")
    _pt_cur = (_gmv_cur / _trf_cur) if _trf_cur else None
    _pt_py = (_gmv_py / _trf_py) if _trf_py else None

    _line1 = (
        f"<b>▶ {cm}월 실적 :</b> 전년 동기간비 거래액 {_fmt_pct(pct_delta_safe(_gmv_cur, _gmv_py))}, "
        f"트래픽 {_fmt_pct(pct_delta_safe(_trf_cur, _trf_py))}, "
        f"트래픽당 거래액 {_fmt_pct(pct_delta_safe(_pt_cur, _pt_py))}"
    )

    # --- ② N월 마감 실적(예상) vs 전년 마감(실제) + 핏플랍 제외 버전 ---
    _fc_nums, _ = compute_monthly_forecast_series(df_traffic, "거래액", None, forecast_year, None)
    _py_nums, _ = compute_monthly_forecast_series(df_traffic, "거래액", None, py, None)
    _forecast_gmv = _fc_nums[cm - 1]
    _py_actual_gmv = _py_nums[cm - 1]
    _line2 = (
        f"- {cm}월 마감 실적 (예상): {_fmt_eok(_forecast_gmv)} "
        f"(전년비 {_fmt_pct(pct_delta_safe(_forecast_gmv, _py_actual_gmv))}) "
        f"*전년 마감 {_fmt_eok(_py_actual_gmv)}"
    )

    if not df_category.empty and "브랜드" in df_category.columns:
        def _ff_month_sum(year):
            s = df_category[
                (df_category["브랜드"] == FF_BRAND_CODE) & (df_category["카테고리"] != "전체")
                & (df_category["회원구분"] == "전체")
                & (df_category["날짜"] >= pd.Timestamp(year, cm, 1))
                & (df_category["날짜"] <= (pd.Timestamp(year, cm, 1) + pd.offsets.MonthBegin(1)) - pd.Timedelta(days=1))
            ]
            return s["거래액"].sum()

        _ff_cur = _ff_month_sum(forecast_year)
        _ff_py = _ff_month_sum(py)
        _forecast_ex_ff = _forecast_gmv - _ff_cur
        _py_actual_ex_ff = _py_actual_gmv - _ff_py
        _line2 += (
            f"<br>&nbsp;&nbsp;/ 핏플랍 거래액 {_fmt_eok(_ff_py)} "
            f"(핏플랍 제외 시, {_fmt_eok(_forecast_ex_ff)}, "
            f"전년비 {_fmt_pct(pct_delta_safe(_forecast_ex_ff, _py_actual_ex_ff))})"
        )

    # --- ③ 이번 달(N월) 마감 비용률 — 쿠폰할인도 거래액과 같은 일할계산 방식으로
    # 마감예상 처리해서, 진행 중인 달이어도 나머지 라인들과 동일한 N월 기준으로 맞춘다. ---
    _line3 = ""
    if df_coupon_daily is not None and not df_coupon_daily.empty:
        _cost_cur, _ = compute_monthly_forecast_series(df_coupon_daily, "쿠폰할인", None, forecast_year, None)
        _cost_py, _ = compute_monthly_forecast_series(df_coupon_daily, "쿠폰할인", None, py, None)
        _rate_cur = (_cost_cur[cm - 1] / _forecast_gmv * 100) if _forecast_gmv else None
        _rate_py = (_cost_py[cm - 1] / _py_actual_gmv * 100) if _py_actual_gmv else None
        if _rate_cur is not None:
            _rate_py_str = f"{_rate_py:.1f}%" if _rate_py is not None else "-"
            _line3 = f"<br>- {cm}월 예상 마감 비용률 {_rate_cur:.1f}% (전년 {_rate_py_str})"

    return [{"title": f"{cm}월 실적 리포트", "body": f"{_line1}<br>{_line2}{_line3}"}]


def compute_next_month_target(df_traffic, df_category, ref_year, next_month, target_pct):
    """담달 목표를 '전년비 목표 %' 하나로 정하면, 전년 동월 실제 마감·핏플랍 제외 성장률을
    계산한다. 주차별 표(weeks)는 목표 %로 스케일하지 않고 항상 작년 같은 달의 실제
    주차별 실적 그대로 반환한다 — 처음에 이 표를 요청받았을 때 '작년 실적 기준'이라고
    명확히 정해졌고, 목표 %로 스케일한 값을 넣으면 위쪽 요약 줄의 '작년 마감' 숫자와
    아래 표의 TOTAL이 서로 달라져서 헷갈린다는 피드백이 있었음(실제로 발생함) — 그래서
    표는 항상 target_pct와 무관하게 작년 실적 그대로 두고, 목표 총액은 요약 줄에서만
    별도 숫자로 보여준다.

    주차 경계는 대시보드 다른 곳의 week_of_month(연간 연속 월~일 그리드)와 다르게, 이
    표는 '그 달 1일부터 시작해서 일요일 단위로 자르고 말일까지 전부 담는' 달력월 전용
    경계를 쓴다 — 목표 수립은 그 달 1일~말일 매출이 하나도 안 빠지고 옆 달로도 안 새는
    게 중요해서(예: 연간 그리드로는 10월 1~5일이 9월 마지막 주로 빠지고, 10월 마지막
    주는 11월 1~2일까지 걸쳐 들어가 버림), 이 표에서만 별도로 계산한다. 1주차는 1일부터
    그 주 일요일까지(짧을 수 있음), 마지막 주차는 그 전 월요일부터 말일까지(역시 짧을
    수 있음)로 자른다. 데이터가 없으면 None."""
    s = df_traffic[(df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")]
    if s.empty:
        return None
    s = s.set_index("날짜")["거래액"].sort_index()

    month_start = pd.Timestamp(ref_year, next_month, 1)
    month_end = (month_start + pd.offsets.MonthBegin(1)) - pd.Timedelta(days=1)

    weeks_raw = []
    cur = month_start
    week_num = 1
    while cur <= month_end:
        days_until_sunday = 6 - cur.weekday()  # Mon=0 ... Sun=6
        chunk_end = min(cur + pd.Timedelta(days=days_until_sunday), month_end)
        chunk = s[(s.index >= cur) & (s.index <= chunk_end)]
        weeks_raw.append((week_num, chunk.sum(), chunk.size, cur, chunk_end))
        cur = chunk_end + pd.Timedelta(days=1)
        week_num += 1
    if not weeks_raw:
        return None

    prev_actual = sum(w[1] for w in weeks_raw)
    if prev_actual <= 0:
        return None
    target_gmv = prev_actual * (1 + target_pct / 100)
    weeks = [(wn, v, c, start, end) for wn, v, c, start, end in weeks_raw]
    # 목표 주차별 배분: 올해(ref_year+1) 달력월 일자마다 '전년 동요일'(364일 전)의 실적 흐름을
    # 따라(행사 아닌 날은 전후 주와 1:2:1 평활 + 주말 쏠림 절반으로 완화) 목표 총액을 일별로 나눈 뒤 주차(월~일, 1일/말일은 짧을 수 있음)로 묶는다. 요일·행사
    # 시점이 올해 날짜에 맞게 밀려서(예: 전년 블프 11/21~28 -> 올해 11/20~27) 행사 주간이 제자리에 온다.
    tgt_start = pd.Timestamp(ref_year + 1, next_month, 1)
    tgt_end = (tgt_start + pd.offsets.MonthBegin(1)) - pd.Timedelta(days=1)
    tgt_days = pd.date_range(tgt_start, tgt_end)
    try:
        _cal0 = load_event_calendar()
    except Exception:
        _cal0 = pd.DataFrame()

    def _prev_day(d):
        """올해 행사 기간의 날짜는 event_calendar.csv '전년비교행사'로 지정된 전년 행사의 같은
        순번 날짜(행사 첫날=첫날)에, 그 외는 전년 동요일(364일 전)에 맞춘다."""
        if not _cal0.empty and "전년비교행사" in _cal0.columns:
            cur_ev = _cal0[(_cal0["시작일"] <= d) & (_cal0["종료일"] >= d) & _cal0["전년비교행사"].notna()]
            if not cur_ev.empty:
                ev = cur_ev.iloc[0]
                prev_ev = _cal0[(_cal0["연도"] == ev["연도"] - 1) & (_cal0["행사명"] == ev["전년비교행사"])]
                if not prev_ev.empty:
                    pe = prev_ev.iloc[0]
                    return min(pe["시작일"] + (d - ev["시작일"]), pe["종료일"])
        return d - pd.Timedelta(days=364)

    def _base_val(d):
        pd_ = _prev_day(d)
        if pd_ == d - pd.Timedelta(days=364):
            # 행사가 아닌 날은 전년 같은 요일의 전/후 주(±7일)와 1:2:1로 섞어 하루짜리 튀는 값을 완화
            vals = [(s.get(pd_ + pd.Timedelta(days=k)), w) for k, w in ((-7, 1), (0, 2), (7, 1))]
            vals = [(v, w) for v, w in vals if v is not None and pd.notna(v)]
            if vals:
                v = sum(v * w for v, w in vals) / sum(w for _, w in vals)
                # 주말 쏠림 완화: 그 주(±3일) 평균과의 차이를 절반만 반영
                win = s[(s.index >= pd_ - pd.Timedelta(days=3)) & (s.index <= pd_ + pd.Timedelta(days=3))]
                if len(win) >= 5:
                    m = float(win.mean())
                    v = m + 0.5 * (v - m)
                return v
            return float("nan")
        return s.get(pd_, float("nan"))

    base = pd.Series([_base_val(d) for d in tgt_days], index=tgt_days)
    if base.notna().sum() == 0 or base.sum() <= 0:
        base = pd.Series([float(v) for v in [prev_actual / len(tgt_days)] * len(tgt_days)], index=tgt_days)
    base = base.fillna(base.mean())
    daily_target = base / base.sum() * target_gmv
    target_weeks = []
    cur, wn = tgt_start, 1
    while cur <= tgt_end:
        chunk_end = min(cur + pd.Timedelta(days=6 - cur.weekday()), tgt_end)
        chunk = daily_target[(daily_target.index >= cur) & (daily_target.index <= chunk_end)]
        target_weeks.append((wn, float(chunk.sum()), chunk.size, cur, chunk_end))
        cur, wn = chunk_end + pd.Timedelta(days=1), wn + 1

    # 주차별 행사 표기: 올해 행사 / 전년 동요일(364일 전) 구간에 걸친 행사
    week_events = []
    try:
        _cal = load_event_calendar()
    except Exception:
        _cal = pd.DataFrame()

    def _ev_names(lo, hi):
        if _cal is None or _cal.empty:
            return []
        hit = _cal[(_cal["시작일"] <= hi) & (_cal["종료일"] >= lo)]
        return [str(n).split(" (")[0] for n in hit["행사명"]]

    def _prev_span(lo, hi):
        mapped = [_prev_day(d) for d in pd.date_range(lo, hi)]
        return min(mapped), max(mapped)

    for _, _, _, ws_, we_ in target_weeks:
        week_events.append((
            _ev_names(ws_, we_),
            _ev_names(*_prev_span(ws_, we_)),
        ))

    ff_prev, prev_ex_ff, target_ex_ff, ex_ff_yoy_pct = 0.0, prev_actual, target_gmv, target_pct
    if not df_category.empty and "브랜드" in df_category.columns:
        m_start = pd.Timestamp(ref_year, next_month, 1)
        m_end = (m_start + pd.offsets.MonthBegin(1)) - pd.Timedelta(days=1)
        ff_sub = df_category[
            (df_category["브랜드"] == FF_BRAND_CODE) & (df_category["카테고리"] != "전체")
            & (df_category["회원구분"] == "전체")
            & (df_category["날짜"] >= m_start) & (df_category["날짜"] <= m_end)
        ]
        ff_prev = ff_sub["거래액"].sum()
        prev_ex_ff = prev_actual - ff_prev
        # 담달(목표 대상)은 핏플랍 종료(2025-10) 이후라 매출 0으로 가정 — 목표 총액 그대로.
        target_ex_ff = target_gmv
        ex_ff_yoy_pct = pct_delta_safe(target_ex_ff, prev_ex_ff) if prev_ex_ff else None

    return {
        "prev_actual": prev_actual, "target_gmv": target_gmv, "yoy_pct": target_pct,
        "ff_prev": ff_prev, "prev_ex_ff": prev_ex_ff, "target_ex_ff": target_ex_ff,
        "ex_ff_yoy_pct": ex_ff_yoy_pct, "weeks": weeks, "target_weeks": target_weeks, "week_events": week_events,
    }


def render_next_month_target_table(result, next_month, weeks_key="weeks", gmv_label="거래액"):
    """compute_next_month_target() 결과의 주차별 표(거래액/일평균, 단위 백만원)로.
    weeks_key="weeks"면 작년 실적, "target_weeks"면 목표 배분. 헤더에 그 주차의 실제 대상
    일자 구간(예: 10/1~10/5)도 괄호로 같이 보여준다."""
    weeks = result[weeks_key]
    total_sum = sum(v for _, v, _, _, _ in weeks)
    total_cnt = sum(c for _, _, c, _, _ in weeks)

    def _eok_m(v):
        return f"{v / 1_000_000:,.0f}"

    def _date_range(start, end):
        return f"{start.month}/{start.day}~{end.month}/{end.day}"

    header_cells = "".join(
        f"<th style='text-align:right;'>{week_start_label(start)}<br>"
        f"<span style='font-weight:400;color:#9ca3af;font-size:0.72rem;'>({_date_range(start, end)})</span></th>"
        for wn, _, _, start, end in weeks
    )
    header_cells += "<th style='text-align:right;font-weight:700;'>TOTAL</th>"
    gmv_cells = "".join(f"<td style='text-align:right;'>{_eok_m(v)}</td>" for _, v, _, _, _ in weeks)
    gmv_cells += f"<td style='text-align:right;font-weight:700;'>{_eok_m(total_sum)}</td>"
    avg_cells = "".join(f"<td style='text-align:right;'>{_eok_m(v / c) if c else '-'}</td>" for _, v, c, _, _ in weeks)
    avg_cells += f"<td style='text-align:right;font-weight:700;'>{_eok_m(total_sum / total_cnt) if total_cnt else '-'}</td>"

    ev_rows = ""
    if weeks_key == "target_weeks" and result.get("week_events"):
        def _ev_cells(idx):
            return "".join(
                f"<td style='text-align:right;font-size:0.78rem;color:#b45309;'>{'<br>'.join(ev[idx]) or '-'}</td>"
                for ev in result["week_events"]
            ) + "<td></td>"
        ev_rows = (
            f"<tr><td class='m'>올해 행사</td>{_ev_cells(0)}</tr>"
            f"<tr><td class='m'>전년 동요일 구간 행사</td>{_ev_cells(1)}</tr>"
        )
    return (
        "<div style='overflow-x:auto;'><table class='summary-table'><thead><tr>"
        f"<th>구분</th>{header_cells}</tr></thead><tbody>"
        f"<tr><td class='m'>{gmv_label}</td>{gmv_cells}</tr>"
        f"<tr><td class='m'>일평균</td>{avg_cells}</tr>"
        f"{ev_rows}"
        "</tbody></table></div>"
    )


def build_next_month_target_excel(result, ref_year, next_month, next_year):
    """compute_next_month_target() 결과(요약 3줄 + 주차별 배분표)를 엑셀 bytes로."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = f"{next_year}년 {next_month}월 목표"
    HEADER_FILL = PatternFill("solid", fgColor="D9D9D9")
    TOTAL_FILL = PatternFill("solid", fgColor="EAEAEA")
    BOLD = Font(bold=True)

    ws.cell(row=1, column=1, value=f"{next_year}년 {next_month}월 목표 수립").font = Font(bold=True, size=13)

    ff_note = ""
    if result["ff_prev"]:
        ff_note = f" / 핏플랍 거래액 : {result['ff_prev'] / 1e8:.1f}억 (핏플랍 제외 시, {result['prev_ex_ff'] / 1e8:.1f}억)"
    ws.cell(row=2, column=1, value=f"- {ref_year}년 {next_month}월 마감 {result['prev_actual'] / 1e8:.1f}억{ff_note}")

    ex_ff_note = ""
    if result["ff_prev"]:
        ex_ff_note = f" / 핏플랍 제외 시, 전년비 {result['ex_ff_yoy_pct']:+.1f}%" if result["ex_ff_yoy_pct"] is not None else " / 핏플랍 제외 시, 전년비 -"
    ws.cell(
        row=3, column=1,
        value=f"- {next_year}년 {next_month}월 목표 {result['target_gmv'] / 1e8:.1f}억 (전년비 {result['yoy_pct']:+.1f}%){ex_ff_note}",
    )

    header_row = 5
    ws.cell(row=header_row, column=1, value="구분").fill = HEADER_FILL
    ws.cell(row=header_row, column=1).font = BOLD
    weeks = result["weeks"]
    for i, (wn, _, _, start, end) in enumerate(weeks, start=2):
        c = ws.cell(row=header_row, column=i, value=f"{week_start_label(start)}\n({start.month}/{start.day}~{end.month}/{end.day})")
        c.fill = HEADER_FILL
        c.font = BOLD
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    _total_col = len(weeks) + 2
    c = ws.cell(row=header_row, column=_total_col, value="TOTAL")
    c.fill = HEADER_FILL
    c.font = BOLD
    c.alignment = Alignment(horizontal="center")

    total_sum = sum(v for _, v, _, _, _ in weeks)
    total_cnt = sum(cnt for _, _, cnt, _, _ in weeks)
    ws.cell(row=header_row + 1, column=1, value="거래액").font = BOLD
    for i, (_, v, _, _, _) in enumerate(weeks, start=2):
        ws.cell(row=header_row + 1, column=i, value=round(v)).number_format = "#,##0"
    tc = ws.cell(row=header_row + 1, column=_total_col, value=round(total_sum))
    tc.number_format = "#,##0"
    tc.font, tc.fill = BOLD, TOTAL_FILL

    ws.cell(row=header_row + 2, column=1, value="일평균").font = BOLD
    for i, (_, v, cnt, _, _) in enumerate(weeks, start=2):
        ws.cell(row=header_row + 2, column=i, value=round(v / cnt) if cnt else None).number_format = "#,##0"
    tc2 = ws.cell(row=header_row + 2, column=_total_col, value=round(total_sum / total_cnt) if total_cnt else None)
    tc2.number_format = "#,##0"
    tc2.font, tc2.fill = BOLD, TOTAL_FILL

    # 목표 주차별 배분 (전년 동요일 흐름 × 목표, 올해 날짜 기준) — 위 작년 실적 표 아래에 같은 양식으로
    t_weeks = result["target_weeks"]
    _t_total_col = len(t_weeks) + 2
    t_hdr = header_row + 4
    ws.cell(row=t_hdr - 1, column=1, value=f"{next_year}년 {next_month}월 목표 주차별 배분 (전년 동요일 흐름 적용)").font = BOLD
    ws.cell(row=t_hdr, column=1, value="구분").fill = HEADER_FILL
    ws.cell(row=t_hdr, column=1).font = BOLD
    for i, (_, _, _, start, end) in enumerate(t_weeks, start=2):
        c = ws.cell(row=t_hdr, column=i, value=f"{week_start_label(start)}\n({start.month}/{start.day}~{end.month}/{end.day})")
        c.fill = HEADER_FILL
        c.font = BOLD
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    c = ws.cell(row=t_hdr, column=_t_total_col, value="TOTAL")
    c.fill = HEADER_FILL
    c.font = BOLD
    c.alignment = Alignment(horizontal="center")
    t_sum = sum(v for _, v, _, _, _ in t_weeks)
    ws.cell(row=t_hdr + 1, column=1, value="목표 거래액").font = BOLD
    for i, (_, v, _, _, _) in enumerate(t_weeks, start=2):
        ws.cell(row=t_hdr + 1, column=i, value=round(v)).number_format = "#,##0"
    tc = ws.cell(row=t_hdr + 1, column=_t_total_col, value=round(t_sum))
    tc.number_format = "#,##0"
    tc.font, tc.fill = BOLD, TOTAL_FILL
    ws.cell(row=t_hdr + 2, column=1, value="일평균").font = BOLD
    for i, (_, v, cnt, _, _) in enumerate(t_weeks, start=2):
        ws.cell(row=t_hdr + 2, column=i, value=round(v / cnt) if cnt else None).number_format = "#,##0"
    tc2 = ws.cell(row=t_hdr + 2, column=_t_total_col, value=round(t_sum / total_cnt) if total_cnt else None)
    tc2.number_format = "#,##0"
    tc2.font, tc2.fill = BOLD, TOTAL_FILL
    ws.row_dimensions[t_hdr].height = 30

    ws.column_dimensions["A"].width = 14
    for i in range(2, max(_total_col, _t_total_col) + 1):
        ws.column_dimensions[chr(64 + i) if i <= 26 else "A"].width = 14
    ws.row_dimensions[header_row].height = 30
    ws.freeze_panes = "B6"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_category_page_insights(cat_payload, cfg, cat_movers=None):
    """2번(카테고리 실적 요약) 페이지 전용 규칙 기반 인사이트. cat_payload는 KPI 카드용
    {"name","value","prev_delta","yoy_delta"} 리스트, cat_movers는 카테고리별
    {"카테고리","거래액","yoy"} 리스트(이미 표에 쓰는 것 그대로 재사용)."""
    sections = []
    _prev_label, _yoy_label = cfg.get("prev_label", "전기간비"), cfg.get("yoy_label", "전년비")

    def _fmt_delta(v):
        return format_delta_html(v) if v is not None else "-"

    if cat_payload:
        _bits = [f"{p['name']} {p['value']} ({_yoy_label} {_fmt_delta(p.get('yoy_delta'))})" for p in cat_payload[:3]]
        sections.append({"title": "① 이 카테고리·브랜드 조합의 기본 지표는?", "body": " · ".join(_bits)})

    if cat_movers:
        _valid = [r for r in cat_movers if r.get("yoy") is not None]
        if len(_valid) >= 2:
            _ranked = sorted(_valid, key=lambda r: r["yoy"], reverse=True)
            _top, _bottom = _ranked[0], _ranked[-1]
            _body = (
                f"최대 상승: <b>{_top['카테고리']}</b> {_top['거래액']:,.0f} ({_fmt_delta(_top['yoy'])})<br>"
                f"최대 하락: <b>{_bottom['카테고리']}</b> {_bottom['거래액']:,.0f} ({_fmt_delta(_bottom['yoy'])})"
            )
            sections.append({"title": "② 어느 카테고리가 성장을 끌고/깎아먹나? (비율 기준)", "body": _body})

        # 절대액 기준 — 비율만 보면 원래 작았던 카테고리가 크게 흔들려도(예: -90%) 튀어
        # 보이는데, 실제 매출 임팩트는 절대액이 큰 카테고리가 더 클 수 있어서 같이 본다.
        _valid_abs = [r for r in cat_movers if r.get("yoy_v") is not None]
        if len(_valid_abs) >= 2:
            _with_abs = [{**r, "절대변화": r["거래액"] - r["yoy_v"]} for r in _valid_abs]
            _worst_abs = min(_with_abs, key=lambda r: r["절대변화"])
            _best_abs = max(_with_abs, key=lambda r: r["절대변화"])
            _abs_body = (
                f"{_emphasize('비율은 작아 보여도 실제 매출 임팩트는 이쪽이 더 클 수 있어요.')}<br>"
                f"가장 큰 감소: <b>{_worst_abs['카테고리']}</b> {_worst_abs['절대변화']:,.0f} "
                f"({_fmt_delta(_worst_abs['yoy'])})<br>"
                f"가장 큰 증가: <b>{_best_abs['카테고리']}</b> "
                f"+{_best_abs['절대변화']:,.0f} ({_fmt_delta(_best_abs['yoy'])})"
            )
            sections.append({"title": "②-2 절대 매출액 기준으로는 어디 영향이 가장 큰가?", "body": _abs_body})
    return sections


def render_monthly_comparison_table(base_df, title, caption_extra=""):
    """26년|전년비|25년 월별 실적 비교표. base_df는 이미 원하는 BPU/카테고리/세그먼트로
    필터링된 df_traffic 형식(날짜/거래액/트래픽/구매객수 컬럼)이어야 한다. 일할계산 없이
    있는 만큼의 실제값만 쓰고, 당월(진행 중인 달)의 전년비만 '동요일 매칭'(26년에 실제
    존재하는 날짜들을 364일씩 당겨서 25년의 그 날짜들만 비교)으로 공정하게 계산한다."""
    st.markdown(f"**{title}**")
    if base_df is None or base_df.empty:
        st.info("데이터가 없습니다.")
        return

    _mc_abs_last = base_df["날짜"].max()
    _mc_cur_month = _mc_abs_last.month

    def _monthly_actual_series(year, num_col, den_col, is_ratio, scale=1.0):
        vals = []
        for m in range(1, 13):
            m_start = pd.Timestamp(year, m, 1)
            m_end = (m_start + pd.offsets.MonthBegin(1)) - pd.Timedelta(days=1)
            if m_start > _mc_abs_last:
                vals.append(None)
                continue
            md = base_df[(base_df["날짜"] >= m_start) & (base_df["날짜"] <= min(m_end, _mc_abs_last))]
            if md.empty:
                vals.append(None)
                continue
            if is_ratio:
                _den_sum = md[den_col].sum()
                vals.append((md[num_col].sum() / _den_sum * scale) if _den_sum else None)
            else:
                vals.append(md[num_col].sum())
        return vals

    def _cur_month_yoy_value_matched(num_col, den_col, is_ratio, scale=1.0):
        cur_start = pd.Timestamp(_mc_abs_last.year, _mc_cur_month, 1)
        cur_dates = base_df[(base_df["날짜"] >= cur_start) & (base_df["날짜"] <= _mc_abs_last)]["날짜"].unique()
        if len(cur_dates) == 0:
            return None, []
        matched = [pd.Timestamp(d) - pd.Timedelta(days=364) for d in cur_dates]
        md = base_df[base_df["날짜"].isin(matched)]
        if md.empty:
            return None, matched
        if is_ratio:
            _den_sum = md[den_col].sum()
            return ((md[num_col].sum() / _den_sum * scale) if _den_sum else None), matched
        return md[num_col].sum(), matched

    _mc_metric_defs = [
        ("거래액", "거래액", None, False, 1.0),
        ("트래픽", "트래픽", None, False, 1.0),
        ("구매객수", "구매객수", None, False, 1.0),
        ("CR", "구매객수", "트래픽", True, 100.0),
        ("객단가", "거래액", "구매객수", True, 1.0),
    ]

    def _mc_fmt(v, is_pct, is_billion=False):
        if v is None or pd.isna(v):
            return "-"
        if is_pct:
            return f"{v:.1f}%"
        if is_billion:
            return f"{v / 100_000_000:,.2f}억"
        return f"{v:,.0f}"

    _mc_last_day_label = f"~{_mc_abs_last.month}/{_mc_abs_last.day}"
    # 당월 강조는 배경색 대신 테두리로 — 좌우는 얇게(2px), 위/아래는 굵게(4px)해서
    # 컬럼 전체(헤더 2줄 + 데이터 행 전부)를 감싼다.
    # border-left/right(진짜 border)로 했더니 border-collapse 테이블이라 인접 셀의
    # 얇은 회색 border와 합쳐지는 과정에서 좌우 선이 브라우저마다 다르게(또는 아예 안)
    # 그려지는 문제가 있었음(표 한가운데 있는 강조 열도 잘려 보임 — 스크롤 경계 문제가
    # 아니었음). box-shadow(inset)는 셀 자기 박스 안쪽에 독립적으로 그려져서 인접 셀
    # border와 절대 합쳐지지 않으니 이 문제 자체가 없다.
    _MC_HL_COLOR = "#f59e0b"
    _MC_CUR_HL = f"box-shadow:inset 2px 0 0 {_MC_HL_COLOR}, inset -2px 0 0 {_MC_HL_COLOR};"
    _MC_CUR_HL_TOP = f"box-shadow:inset 2px 0 0 {_MC_HL_COLOR}, inset -2px 0 0 {_MC_HL_COLOR}, inset 0 4px 0 {_MC_HL_COLOR};"
    _MC_CUR_HL_BOTTOM = f"box-shadow:inset 2px 0 0 {_MC_HL_COLOR}, inset -2px 0 0 {_MC_HL_COLOR}, inset 0 -4px 0 {_MC_HL_COLOR};"

    _, _mc_matched_dates = _cur_month_yoy_value_matched("거래액", None, False)
    if _mc_matched_dates:
        _mc_25_start, _mc_25_end = min(_mc_matched_dates), max(_mc_matched_dates)
        _mc_25_day_label = f"{_mc_25_start.month}/{_mc_25_start.day}~{_mc_25_end.month}/{_mc_25_end.day}"
    else:
        _mc_25_day_label = _mc_last_day_label

    def _mc_th(m, day_label=None):
        _day_label = day_label if day_label is not None else _mc_last_day_label
        _hl = _MC_CUR_HL_TOP if m == _mc_cur_month else ""
        _lbl = f"{m}월{f'({_day_label})' if m == _mc_cur_month else ''}"
        return f"<th style='white-space:nowrap;{_hl}'>{_lbl}</th>"

    _mc_month_headers_26 = "".join(_mc_th(m) for m in range(1, _mc_cur_month + 1))
    _mc_month_headers_yoy = "".join(_mc_th(m) for m in range(1, _mc_cur_month + 1))
    _mc_month_headers_25 = "".join(_mc_th(m, _mc_25_day_label) for m in range(1, _mc_cur_month + 1))

    def _mc_td(v, m, is_pct, is_billion=False, is_delta=False, is_last_row=False):
        if m == _mc_cur_month:
            _hl = _MC_CUR_HL_BOTTOM if is_last_row else _MC_CUR_HL
        else:
            _hl = ""
        _content = format_delta_html(v) if is_delta else _mc_fmt(v, is_pct, is_billion)
        return f"<td style='text-align:right;white-space:nowrap;{_hl}'>{_content}</td>"

    _mc_rows_html = ""
    for _mc_row_idx, (_mc_label, _mc_num, _mc_den, _mc_is_ratio, _mc_scale) in enumerate(_mc_metric_defs):
        _mc_is_pct = _mc_label == "CR"
        _mc_is_billion = _mc_label == "거래액"
        _mc_is_last_row = _mc_row_idx == len(_mc_metric_defs) - 1
        _v26 = _monthly_actual_series(2026, _mc_num, _mc_den, _mc_is_ratio, _mc_scale)
        _v25 = _monthly_actual_series(2025, _mc_num, _mc_den, _mc_is_ratio, _mc_scale)
        _v25[_mc_cur_month - 1], _ = _cur_month_yoy_value_matched(_mc_num, _mc_den, _mc_is_ratio, _mc_scale)
        _cells_26 = "".join(_mc_td(_v26[m - 1], m, _mc_is_pct, _mc_is_billion, is_last_row=_mc_is_last_row) for m in range(1, _mc_cur_month + 1))
        _cells_25 = "".join(_mc_td(_v25[m - 1], m, _mc_is_pct, _mc_is_billion, is_last_row=_mc_is_last_row) for m in range(1, _mc_cur_month + 1))
        _cells_yoy = ""
        for m in range(1, _mc_cur_month + 1):
            _yoy = pct_delta_safe(_v26[m - 1], _v25[m - 1]) if (_v26[m - 1] is not None and _v25[m - 1]) else None
            _cells_yoy += _mc_td(_yoy, m, _mc_is_pct, is_delta=True, is_last_row=_mc_is_last_row)
        _mc_rows_html += (
            f"<tr class='mc-row' data-i='{_mc_row_idx}'><td class='m' style='white-space:nowrap;'>{_mc_label}</td>"
            f"{_cells_26}{_cells_yoy}{_cells_25}</tr>"
        )

    _mc_n_rows = len(_mc_metric_defs)
    _mc_n_cols = 1 + _mc_cur_month * 3
    _mc_frame_h = 70 + _mc_n_rows * 30  # JS가 실제 높이로 재조정하기 전 안전마진(넉넉하게)

    # 클릭 강조가 되려면 JS가 필요해서 components.html(iframe)로 렌더링한다 — iframe은
    # 부모 문서의 전역 CSS를 상속받지 않으므로, summary-table/delta 클래스 스타일을
    # 이 문서 안에 직접 넣어준다(styles.py의 정의와 동일하게 맞춤).
    _mc_doc = f"""
<html><head><style>
  body {{ margin:0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }}
  /* width:100%였을 때는 표가 컨테이너 폭에 강제로 눌려서(table-layout:auto라도) 달이
     많아지면(연말로 갈수록) 오른쪽 열(특히 강조 표시된 이번 달 열)이 뭉개져 잘려 보였음 —
     감싼 div의 overflow-x:auto가 실제로 작동하려면 표 자체는 내용 폭만큼 자연스럽게
     커지게 둬야 한다(min-width:100%로 좁을 땐 그래도 컨테이너를 꽉 채움). */
  .summary-table {{ min-width:100%; width:max-content; border-collapse:collapse; font-size:0.72rem;
    background:#fff; border:1px solid #eaecef; border-radius:8px; overflow:hidden; table-layout:auto; }}
  .summary-table thead th {{ background:#f7f8fa; color:#6b7280; font-weight:600; text-align:left;
    padding:4px 5px; border-bottom:1px solid #eaecef; font-size:0.66rem; white-space:nowrap; }}
  .summary-table tbody td {{ padding:4px 5px; border-bottom:1px solid #f1f2f4; color:#111827; white-space:nowrap; }}
  .summary-table tbody tr:last-child td {{ border-bottom:none; }}
  .summary-table td.m {{ font-weight:500; }}
  .delta.up {{ color:#16a34a; font-weight:600; }}
  .delta.down {{ color:#dc2626; font-weight:600; }}
  .delta.neutral {{ color:#9ca3af; font-weight:600; }}
  .mc-row {{ cursor:pointer; transition:background .15s; }}
  .mc-row:hover {{ background:#f8fafc; }}
  .mc-row.sel {{ background:#eff6ff; }}
  .mc-row.sel td.m {{ color:#2563eb; font-weight:700; }}
</style></head><body>
  <!-- 오른쪽에 padding을 살짝 줘서, 이번 달 강조 열의 굵은(2px) 오른쪽 테두리가
       overflow-x:auto 컨테이너의 스크롤 가능 폭 계산에서 아슬아슬하게 잘리는 문제를
       방지한다(border-collapse 테이블은 가장 바깥 굵은 border가 폭 계산에 안 잡히는
       경우가 있음 — 여유 공간을 둬서 항상 다 보이게). -->
  <div style="overflow-x:auto;padding-right:6px;"><table class="summary-table">
    <thead>
      <tr><th rowspan="2" style="white-space:nowrap;">구분</th><th colspan="{_mc_cur_month}" style="text-align:center;background:#eef2ff;white-space:nowrap;">26년</th>
      <th colspan="{_mc_cur_month}" style="text-align:center;background:#fef3c7;white-space:nowrap;">전년비</th>
      <th colspan="{_mc_cur_month}" style="text-align:center;background:#f3f4f6;white-space:nowrap;">25년</th></tr>
      <tr>{_mc_month_headers_26}{_mc_month_headers_yoy}{_mc_month_headers_25}</tr>
    </thead>
    <tbody>{_mc_rows_html}</tbody>
  </table></div>
<script>
(function() {{
  var rows = Array.prototype.slice.call(document.querySelectorAll('.mc-row'));
  rows.forEach(function(r) {{
    r.addEventListener('click', function() {{ r.classList.toggle('sel'); }});
  }});

  // 픽셀 어림값(_mc_frame_h)이 실제 렌더링 높이와 안 맞으면 iframe 안에서 세로 스크롤이
  // 생긴다 — 그래서 실제 렌더된 콘텐츠 높이를 측정해서 iframe 자체를 그만큼으로 맞춘다
  // (components.html이 만드는 iframe은 같은 origin이라 frameElement 접근 가능).
  function _resizeToContent() {{
    var h = document.body.scrollHeight;
    if (window.frameElement) {{
      window.frameElement.style.height = h + 'px';
      window.frameElement.setAttribute('height', h);
    }}
  }}
  _resizeToContent();
  window.addEventListener('load', _resizeToContent);
  setTimeout(_resizeToContent, 100);
}})();
</script>
</body></html>
"""
    components.html(_mc_doc, height=_mc_frame_h, scrolling=False)
    _cap = (
        "일할계산(마감예상) 없이, 진행 중인 달은 있는 날짜까지의 실제값만 보여줘요. "
        f"전년비 기준: 테두리로 표시한 {_mc_cur_month}월은 전년 동요일({_mc_25_day_label}), 그 전 달들은 작년 같은 달이에요."
    )
    if caption_extra:
        _cap += f" {caption_extra}"
    st.caption(_cap)


_INSIGHT_CIRCLED_DIGITS = "①②③④⑤⑥⑦⑧⑨⑩"


def _insight_bullet_title(title):
    """'① 이번 기간 기본 지표는?' / '②-2 절대 매출액 기준으로는...' 같은 번호 매긴
    제목을 글머리표 옆에 붙는 짧은 굵은 리드 문구로 다듬는다(앞 번호·물음표 제거).
    정규식 없이 문자열 조작만 쓴다 — 이 함수가 test_regression.py에서 소스 일부만
    떼어내 exec()하는 범위에 포함돼 있어서, 모듈 top-level import(re 등)에 기대면
    그 격리 실행 환경에 없어서 깨진다."""
    t = title.strip()
    if t and t[0] in _INSIGHT_CIRCLED_DIGITS:
        t = t[1:]
        if t.startswith("-"):
            t = t[1:]
            while t and t[0].isdigit():
                t = t[1:]
        t = t.lstrip()
    return t[:-1] if t.endswith("?") else t


def render_insight_panel(sections, key_prefix=""):
    """generate_rule_based_insights() 결과를 카드 형태로 렌더링.
    파란 테마 '핵심 요약' 스타일 참고 이미지에 맞춰, 흰 배경/회색 테두리 대신
    옅은 파란 배경·테두리에 글머리표(•) 목록 형태로 표시한다."""
    if not sections:
        return
    st.markdown(
        "<div style='background:#eff6ff;border:1px solid #bfdbfe;border-radius:10px;"
        "padding:18px 22px 20px;margin-bottom:14px;'>"
        "<div style='font-weight:700;font-size:0.95rem;margin-bottom:6px;color:#1d4ed8;'>💡 자동 인사이트</div>"
        "<div style='font-size:0.76rem;color:#60a5fa;margin-bottom:14px;'>현재 조회조건 기준으로 자동 정리돼요 (계산된 값 그대로 조립 — AI 호출 없음).</div>"
        + "".join(
            f"<div style='margin-bottom:14px;font-size:0.82rem;color:#374151;line-height:1.7;'>"
            f"<span style='color:#2563eb;font-weight:700;margin-right:4px;'>•</span>"
            f"<span style='font-weight:600;color:#1e3a8a;'>{_insight_bullet_title(s['title'])}</span>"
            f"<br>{s['body']}"
            f"</div>"
            for s in sections
        )
        + "</div>",
        unsafe_allow_html=True,
    )


def render_conversion_funnel(traffic_val, purchase_val, subtitle=None, compact=False, cmp=None, cmp_labels=None):
    """트래픽(UV) -> 구매전환 2단계 퍼널 카드. 사용자가 보여준 '노출→클릭→전환' 예시와
    같은 형태로 만들고 싶었지만, 이 대시보드 데이터엔 노출수·클릭수가 없어서(EP실적/
    카테고리 원본 둘 다 트래픽(UV)과 구매객수까지만 있음) 실제로 있는 2단계로 구성했다.
    KPI 카드와 동일한 값(호출부에서 이미 계산해둔 current)을 그대로 받아쓰므로 카드
    숫자와 항상 일치한다. compact=True면 세그먼트 3개를 나란히 놓는
    render_conversion_funnel_row()용으로 패딩·글자 크기를 줄인다."""
    if traffic_val is None or purchase_val is None or pd.isna(traffic_val) or traffic_val <= 0:
        st.info("표시할 데이터가 없습니다.")
        return

    cr = purchase_val / traffic_val * 100
    drop_n = traffic_val - purchase_val
    drop_pct = 100 - cr
    _bar_w2 = min(max(cr, 6), 100)  # 라벨이 안 보일 만큼 얇아지지 않게 최소 폭만 확보(통과율 숫자는 실제 값 그대로 표시)

    _pad = "14px 16px" if compact else "20px 24px"
    _title_size = "0.92rem" if compact else "1.05rem"
    _icon_size = "26px" if compact else "34px"
    _icon_font = "0.85rem" if compact else "1.05rem"
    _label_w = "40px" if compact else "52px"
    _pct_w = "88px" if compact else "120px"
    _bar_pad = "7px 10px" if compact else "10px 14px"
    _final_pct_size = "1.05rem" if compact else "1.3rem"
    _indent = "34px" if compact else "58px"
    # 구매 막대는 전환율이 낮으면 폭이 최소치(6%)까지 좁아지는데, 고정 픽셀 min-width로는
    # 패딩을 뺀 자리가 모자라 "1,076"도 "1,..."로 잘렸음 — 막대 폭의 최소값을 숫자 길이
    # (min-width:max-content)로 잡아서 숫자가 항상 다 보이게 한다.
    _final_sub = "" if compact else "<span style='color:#9ca3af;font-size:0.8rem;'>트래픽 대비 구매 비율</span>"

    # 전일비/전주(평균)비/전년(동요일)비: KPI 카드와 같은 계산(metric_kpi_stats) 결과를 호출부에서 받아 그대로 표시
    def _cmp_html(key, indent=_indent):
        stats = (cmp or {}).get(key)
        if not stats or not cmp_labels:
            return ""
        parts = [
            f"{lab} {format_delta_html(stats.get(k))}"
            for lab, k in zip(cmp_labels, ("prev_delta", "avg_delta", "yoy_delta"))
        ]
        return (
            f"<div style='padding-left:{indent};margin:5px 0 2px;font-size:0.74rem;color:#6b7280;line-height:1.5;'>"
            + " · ".join(parts) + "</div>"
        )

    st.markdown(
        f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:{_pad};'>"
        f"<div style='font-size:{_title_size};font-weight:700;color:#111827;'>전환 퍼널</div>"
        f"<div style='font-size:0.76rem;color:#6b7280;margin-bottom:14px;'>"
        f"트래픽 → 구매 단계별 이탈률{f' · {subtitle}' if subtitle else ''}</div>"

        "<div style='display:flex;align-items:center;gap:8px;'>"
        f"<div style='width:{_icon_size};height:{_icon_size};flex:0 0 {_icon_size};border-radius:50%;background:#ccfbf1;"
        f"display:flex;align-items:center;justify-content:center;font-size:{_icon_font};'>👁️</div>"
        f"<div style='font-weight:600;width:{_label_w};flex:0 0 {_label_w};font-size:0.85rem;'>트래픽</div>"
        "<div style='flex:1;background:#f1f5f9;border-radius:8px;min-width:0;'>"
        f"<div style='width:100%;background:#0d9488;color:#fff;font-weight:700;padding:{_bar_pad};border-radius:8px;"
        f"white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'>{traffic_val:,.0f}</div></div>"
        f"<div style='width:{_pct_w};flex:0 0 {_pct_w};text-align:right;font-size:0.78rem;color:#6b7280;'>"
        "통과율 <span style='color:#0d9488;font-weight:700;'>100%</span></div>"
        "</div>"
        f"{_cmp_html('트래픽')}"

        f"<div style='padding-left:{_indent};margin:6px 0;font-size:0.78rem;color:#9ca3af;'>"
        f"┊ 이탈 {drop_pct:.1f}% ({drop_n:,.0f})</div>"

        "<div style='display:flex;align-items:center;gap:8px;'>"
        f"<div style='width:{_icon_size};height:{_icon_size};flex:0 0 {_icon_size};border-radius:50%;background:#fee2e2;"
        f"display:flex;align-items:center;justify-content:center;font-size:{_icon_font};'>🛒</div>"
        f"<div style='font-weight:600;width:{_label_w};flex:0 0 {_label_w};font-size:0.85rem;'>구매</div>"
        "<div style='flex:1;background:#f1f5f9;border-radius:8px;min-width:0;'>"
        f"<div style='width:{_bar_w2:.1f}%;min-width:max-content;background:#ef4444;color:#fff;font-weight:700;padding:{_bar_pad};"
        f"border-radius:8px;white-space:nowrap;box-sizing:border-box;'>{purchase_val:,.0f}</div></div>"
        f"<div style='width:{_pct_w};flex:0 0 {_pct_w};text-align:right;font-size:0.78rem;color:#6b7280;'>"
        f"통과율 <span style='color:#ef4444;font-weight:700;'>{cr:.2f}%</span></div>"
        "</div>"
        f"{_cmp_html('구매')}"

        "<div style='margin-top:14px;padding-top:12px;border-top:1px solid #f1f2f4;"
        "display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;'>"
        f"<div><span style='font-weight:600;font-size:0.85rem;'>최종 전환율</span> {_final_sub}</div>"
        f"<div style='font-size:{_final_pct_size};font-weight:800;color:#2563eb;'>{cr:.2f}% "
        f"<span style='font-size:0.72rem;font-weight:400;color:#9ca3af;'>({purchase_val:,.0f} / {traffic_val:,.0f})</span></div>"
        "</div>"
        f"{_cmp_html('전환율', '0')}"
        "</div>",
        unsafe_allow_html=True,
    )


def render_conversion_funnel_row(segments, subtitle=None, cmp_labels=None):
    """전환 퍼널을 세그먼트별(보통 전체/회원/신규)로 나란히 st.columns에 배치해서
    한눈에 비교할 수 있게 한다. segments: [(라벨, 트래픽값, 구매값), ...]."""
    if not segments:
        st.info("표시할 데이터가 없습니다.")
        return
    cols = st.columns(len(segments))
    for col, seg in zip(cols, segments):
        label, tv, pv = seg[0], seg[1], seg[2]
        cmp = seg[3] if len(seg) > 3 else None
        with col:
            st.markdown(f"<div style='font-weight:700;margin-bottom:4px;color:#374151;'>{label}</div>", unsafe_allow_html=True)
            render_conversion_funnel(tv, pv, subtitle=subtitle, compact=True, cmp=cmp, cmp_labels=cmp_labels)


def render_donut_chart(labels, values, colors=None, center_title="", center_value="", size=300,
                       deltas=None, delta_label="", prev_delta_label="", center_sub=""):
    """클릭 가능한 SVG 도넛 차트.
    - 조각이나 범례를 클릭하면 해당 항목이 강조되고 나머지는 흐려진다(다시 클릭하면 해제).
    - deltas가 주어지면 범례에 항목별 전년 거래액/전년비 증감을 함께 표시한다.
    - JS 동작이 필요하므로 components.html(iframe)로 렌더링한다."""
    import math
    import html as _html

    total = sum(v for v in values if v and v > 0)
    if total <= 0:
        st.info("표시할 데이터가 없습니다.")
        return

    palette = colors or [
        "#2563eb", "#3b82f6", "#60a5fa", "#93c5fd", "#7dd3fc",
        "#38bdf8", "#0ea5e9", "#0284c7", "#a5b4fc", "#c7d2fe", "#e2e8f0",
    ]
    NEG_COLOR = "#ef4444"  # 마이너스(반품 등) 항목은 도넛 조각엔 안 넣지만, 범례엔 이 색으로 표시
    cx = cy = size / 2
    r_outer = size / 2 - 6
    r_inner = r_outer * 0.62

    def _pt(r, ang):
        rad = math.radians(ang - 90)
        return cx + r * math.cos(rad), cy + r * math.sin(rad)

    paths = []
    start = 0.0
    visible_idx = []
    for i, (lab, val) in enumerate(zip(labels, values)):
        if not val or val <= 0:
            continue
        visible_idx.append(i)
        frac = val / total
        end = start + frac * 360
        mid = (start + end) / 2
        # 선택 시 바깥으로 살짝 튀어나오는 오프셋
        _mrad = math.radians(mid - 90)
        pop = f"translate({math.cos(_mrad) * 9:.2f}px, {math.sin(_mrad) * 9:.2f}px)"
        tip = _html.escape(f"{lab}: {val:,.0f} ({frac * 100:.1f}%)")
        color = palette[i % len(palette)]

        if frac >= 0.9999:
            paths.append(
                f"<circle class='seg' data-i='{i}' data-pop='{pop}' cx='{cx}' cy='{cy}' "
                f"r='{(r_outer + r_inner) / 2:.2f}' fill='none' stroke='{color}' "
                f"stroke-width='{r_outer - r_inner:.2f}'><title>{tip}</title></circle>"
            )
            start = end
            continue

        large = 1 if (end - start) > 180 else 0
        x1, y1 = _pt(r_outer, start)
        x2, y2 = _pt(r_outer, end)
        x3, y3 = _pt(r_inner, end)
        x4, y4 = _pt(r_inner, start)
        d = (
            f"M {x1:.2f} {y1:.2f} A {r_outer:.2f} {r_outer:.2f} 0 {large} 1 {x2:.2f} {y2:.2f} "
            f"L {x3:.2f} {y3:.2f} A {r_inner:.2f} {r_inner:.2f} 0 {large} 0 {x4:.2f} {y4:.2f} Z"
        )
        paths.append(
            f"<path class='seg' data-i='{i}' data-pop='{pop}' d='{d}' fill='{color}' "
            f"stroke='#fff' stroke-width='1.5'><title>{tip}</title></path>"
        )
        start = end

    center_html = ""
    if center_title or center_value or center_sub:
        _cy_base = cy - 14 if center_sub else cy - 6
        center_html = (
            f"<text x='{cx}' y='{_cy_base}' text-anchor='middle' font-size='11' fill='#6b7280' "
            f"style='pointer-events:none'>{_html.escape(center_title)}</text>"
            f"<text x='{cx}' y='{_cy_base + 20}' text-anchor='middle' font-size='15' font-weight='700' "
            f"fill='#111827' style='pointer-events:none'>{_html.escape(center_value)}</text>"
        )
        if center_sub:
            center_html += (
                f"<text x='{cx}' y='{_cy_base + 38}' text-anchor='middle' font-size='10.5' "
                f"fill='#6b7280' style='pointer-events:none'>{_html.escape(center_sub)}</text>"
            )

    _has_delta = deltas is not None
    header_html = ""
    if _has_delta:
        _prev_col_html = (
            f"<span style='width:96px;text-align:right;'>{_html.escape((prev_delta_label or '전기간').replace('비',''))}</span>"
            f"<span style='width:70px;text-align:right;'>{_html.escape(prev_delta_label or '전기간비')}</span>"
            if prev_delta_label else ""
        )
        header_html = (
            "<div class='lg-head'>"
            "<span style='width:17px;flex-shrink:0;'></span>"
            "<span style='flex:1;'>항목</span>"
            "<span style='width:96px;text-align:right;'>올해</span>"
            "<span style='width:44px;text-align:right;'>비중</span>"
            "<span style='width:96px;text-align:right;'>작년</span>"
            f"<span style='width:70px;text-align:right;'>{_html.escape(delta_label or '전년비')}</span>"
            f"{_prev_col_html}"
            "</div>"
        )

    def _delta_span(v):
        if v is None:
            return "<span style='color:#9ca3af'>-</span>"
        color = "#16a34a" if v >= 0 else "#dc2626"
        text = f"{abs(v):.1f}%" if v >= 0 else f"△ {abs(v):.1f}%"
        return f"<span style='color:{color};font-weight:600'>{text}</span>"

    legend_items = []
    for i, (lab, val) in enumerate(zip(labels, values)):
        if not val:
            continue
        is_neg = val < 0
        pct = val / total * 100
        _dot_color = NEG_COLOR if is_neg else palette[i % len(palette)]
        row = (
            f"<div class='lg' data-i='{i}'>"
            f"<span class='dot' style='background:{_dot_color};'></span>"
            f"<span style='flex:1;color:#374151;'>{_html.escape(str(lab))}</span>"
        )
        if _has_delta:
            _d = deltas[i] if i < len(deltas) else None
            _prev_val = _d.get("prev") if isinstance(_d, dict) else None
            _yoy_val = _d.get("yoy") if isinstance(_d, dict) else None
            _prev_delta_val = _d.get("prev_delta") if isinstance(_d, dict) else None
            _prev_delta_value_val = _d.get("prev_delta_value") if isinstance(_d, dict) else None
            _prev_str = f"{_prev_val:,.0f}" if _prev_val is not None else "-"
            _prev_delta_value_str = f"{_prev_delta_value_val:,.0f}" if _prev_delta_value_val is not None else "-"
            _prev_delta_col = (
                f"<span style='color:#9ca3af;width:96px;text-align:right;'>{_prev_delta_value_str}</span>"
                f"<span style='width:70px;text-align:right;'>{_delta_span(_prev_delta_val)}</span>"
                if prev_delta_label else ""
            )
            row += (
                f"<span style='color:#374151;width:96px;text-align:right;'>{val:,.0f}</span>"
                f"<span style='color:#9ca3af;width:44px;text-align:right;'>{pct:.1f}%</span>"
                f"<span style='color:#9ca3af;width:96px;text-align:right;'>{_prev_str}</span>"
                f"<span style='width:70px;text-align:right;'>{_delta_span(_yoy_val)}</span>"
                f"{_prev_delta_col}"
            )
        else:
            row += (
                f"<span style='color:#6b7280;margin-left:10px;'>{val:,.0f}</span>"
                f"<span style='color:#9ca3af;margin-left:8px;width:48px;text-align:right;'>{pct:.1f}%</span>"
            )
        row += "</div>"
        legend_items.append(row)

    n_rows = len(legend_items)
    frame_h = int(max(size + 46, 70 + n_rows * 25 + (24 if _has_delta else 0)))
    legend_min = (606 if prev_delta_label else 440) if _has_delta else 260

    doc = f"""
<!DOCTYPE html><html><head><meta charset='utf-8'><style>
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:'Source Sans Pro','Apple SD Gothic Neo','Malgun Gothic',sans-serif; }}
  .wrap {{ display:flex; align-items:center; gap:24px; flex-wrap:wrap;
          background:#fff; border:1px solid #e5e7eb; border-radius:10px; padding:16px 20px; }}
  svg {{ flex-shrink:0; }}
  .seg {{ cursor:pointer; transition:opacity .15s ease, transform .15s ease; }}
  .seg.dim {{ opacity:.22; }}
  .legend {{ flex:1; min-width:{legend_min}px; }}
  .lg-head {{ display:flex; align-items:center; font-size:11px; color:#9ca3af;
              border-bottom:1px solid #f1f2f4; padding-bottom:4px; margin-bottom:6px; }}
  .lg {{ display:flex; align-items:center; margin-bottom:4px; font-size:12.5px;
         cursor:pointer; border-radius:5px; padding:2px 5px; transition:opacity .15s, background .15s; }}
  .lg:hover {{ background:#f8fafc; }}
  .lg.sel {{ background:#eef2ff; font-weight:600; }}
  .lg.dim {{ opacity:.4; }}
  .dot {{ display:inline-block; width:10px; height:10px; border-radius:2px;
          margin-right:7px; flex-shrink:0; }}
  .hint {{ font-size:10.5px; color:#9ca3af; margin-top:8px; }}
</style></head><body>
<div class='wrap'>
  <svg width='{size}' height='{size}' viewBox='0 0 {size} {size}'>{''.join(paths)}{center_html}</svg>
  <div class='legend'>{header_html}{''.join(legend_items)}
    <div class='hint'>💡 조각이나 항목을 클릭하면 해당 항목만 강조됩니다 (다시 클릭하면 해제)</div>
  </div>
</div>
<script>
(function() {{
  var sel = null;
  var segs = Array.prototype.slice.call(document.querySelectorAll('.seg'));
  var lgs  = Array.prototype.slice.call(document.querySelectorAll('.lg'));
  function apply() {{
    segs.forEach(function(s) {{
      var i = parseInt(s.getAttribute('data-i'), 10);
      if (sel === null) {{ s.classList.remove('dim'); s.style.transform = ''; }}
      else if (i === sel) {{ s.classList.remove('dim'); s.style.transform = s.getAttribute('data-pop'); }}
      else {{ s.classList.add('dim'); s.style.transform = ''; }}
    }});
    lgs.forEach(function(l) {{
      var i = parseInt(l.getAttribute('data-i'), 10);
      l.classList.toggle('sel', sel === i);
      l.classList.toggle('dim', sel !== null && i !== sel);
    }});
  }}
  function toggle(i) {{ sel = (sel === i) ? null : i; apply(); }}
  segs.forEach(function(s) {{
    s.addEventListener('click', function() {{ toggle(parseInt(s.getAttribute('data-i'), 10)); }});
  }});
  lgs.forEach(function(l) {{
    l.addEventListener('click', function() {{ toggle(parseInt(l.getAttribute('data-i'), 10)); }});
  }});
}})();
</script></body></html>
"""
    components.html(doc, height=frame_h, scrolling=False)


def compute_official_total(df_scope, unit, selected_period_date, metric_col="거래액"):
    """df_scope(보통 카테고리='전체'&브랜드='전체' 등으로 필터된 단일 그룹)의
    metric_col(기본 거래액) 값을 조회단위로 리샘플하여 (현재값, 전년동기값) 튜플로 반환.
    도넛 중앙에 표시할 '진짜 전체값'을 개별 항목 합산과 별개로 정확히 구하기 위함.
    compute_kpi_deltas를 그대로 재사용해서, 진행 중인(부분) 달/주에도 KPI 카드·요약표와
    똑같은 기준(같은 날짜 수만큼 동요일 매칭)으로 전년비가 계산되도록 한다."""
    if df_scope.empty:
        return None, None
    s_full = df_scope.set_index("날짜")[metric_col].sort_index()
    _agg = "sum" if unit == "월마감" else "mean"
    series_full = s_full.resample(UNIT_CONFIG[unit]["rule"]).agg(_agg)
    if unit == "주별":
        series_full.index = series_full.index - pd.Timedelta(days=6)
    elif unit == "월마감" and not series_full.empty and s_full.index.max() < series_full.index[-1]:
        series_full = series_full.iloc[:-1]
    series = series_full[series_full.index <= selected_period_date] if not series_full.empty else series_full
    if series.empty:
        return None, None
    _s_raw = s_full[s_full.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s_full
    stats = compute_kpi_deltas(series, unit, raw_daily=_s_raw)
    if stats is None:
        return None, None
    return stats["current"], stats.get("yoy_value")


def render_revenue_ranking(sub_df, group_col, unit, selected_period_date, title, subtitle, label_map=None, hide_zero=False, ai_key=None, ai_context=None, donut=False, official_total=None, metric_col="거래액", metric_label="거래액", bar_color_cur="#2563eb", bar_color_prev="#7dd3fc", donut_colors=None, donut_top_n=10):
    """
    official_total: (현재값, 작년값) 튜플이 주어지면, 도넛 중앙의 '총 {지표}'를
    개별 항목 합산이 아니라 이 값으로 표시한다. (카테고리/브랜드가 여러 개 겹치는 거래는
    개별 항목 합산이 실제 전체보다 커질 수 있어, KPI 카드와 항상 일치시키기 위함)

    group_col(카테고리 또는 브랜드) 기준 값 랭킹을 올해/작년 이중 막대로 렌더링.
    label_map이 주어지면 표시 라벨을 매핑해서 보여준다 (예: 브랜드코드 -> 브랜드명).
    hide_zero=True면 올해/작년 값이 둘 다 0(또는 0에 가까움)인 항목은 목록에서 제외.
    ai_key가 주어지면 'AI 인사이트' 버튼과 결과 박스를 함께 표시한다.
    """
    rows = []
    for name in sorted(sub_df[group_col].unique()):
        s_full = sub_df[sub_df[group_col] == name].set_index("날짜")[metric_col].sort_index()
        _agg = "sum" if unit == "월마감" else "mean"
        series_full = s_full.resample(UNIT_CONFIG[unit]["rule"]).agg(_agg)
        if unit == "주별":
            series_full.index = series_full.index - pd.Timedelta(days=6)
        elif unit == "월마감" and not series_full.empty and s_full.index.max() < series_full.index[-1]:
            series_full = series_full.iloc[:-1]
        series = series_full[series_full.index <= selected_period_date] if not series_full.empty else series_full
        if series.empty:
            continue
        _s_raw = s_full[s_full.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s_full
        # compute_kpi_deltas 재사용 — KPI 카드·요약표와 동일 기준(부분월이면 동요일 매칭)으로 전년비 계산
        _stats = compute_kpi_deltas(series, unit, raw_daily=_s_raw)
        if _stats is None:
            continue
        cur_val = _stats["current"]
        prev_val = _stats.get("yoy_value")

        if hide_zero:
            _cur_zero = pd.isna(cur_val) or abs(cur_val) < 0.5
            _prev_zero = prev_val is None or pd.isna(prev_val) or abs(prev_val) < 0.5
            if _cur_zero and _prev_zero:
                continue

        rows.append({
            group_col: name, "값": cur_val, "전년값": prev_val,
            "전기간값": _stats.get("prev_value"), "전기간비": _stats.get("prev_delta"),
        })

    if ai_key:
        _rk_c1, _rk_c2 = st.columns([4, 1])
        with _rk_c1:
            st.markdown(f"**{title}**  ·  <span style='color:#6b7280;font-size:0.85rem'>{subtitle}</span>", unsafe_allow_html=True)
        with _rk_c2:
            _rk_clicked = st.button("🤖 AI 인사이트", key=f"ai_btn_{ai_key}", use_container_width=True)
    else:
        st.markdown(f"**{title}**  ·  <span style='color:#6b7280;font-size:0.85rem'>{subtitle}</span>", unsafe_allow_html=True)
        _rk_clicked = False

    if not rows:
        st.info("해당 조건에 데이터가 없습니다.")
        return

    share_df = pd.DataFrame(rows).sort_values("값", ascending=False).reset_index(drop=True)
    _total_gmv = share_df["값"].sum()
    share_df["비중"] = (share_df["값"] / _total_gmv * 100) if _total_gmv > 0 else 0
    _max_gmv = max(
        share_df["값"].max() if not share_df.empty else 1,
        share_df["전년값"].max(skipna=True) if share_df["전년값"].notna().any() else 0,
        1,
    )
    _yoy_label_share = UNIT_CONFIG[unit]["yoy_label"]
    _prev_label_share = UNIT_CONFIG[unit]["prev_label"]

    # --- AI 인사이트 (요청 시) ---
    if ai_key:
        _ai_rank_result = None
        _rk_ctx_key = f"ai_rank_ctx_{ai_key}"
        _rk_cur_ctx = ai_context or subtitle
        if _rk_clicked:
            _rank_payload = []
            for _, r in share_df.iterrows():
                _nm = r[group_col]
                _nm_disp = label_map.get(_nm, _nm) if label_map else _nm
                _yv = None
                if pd.notna(r["전년값"]) and r["전년값"] != 0:
                    _yv = pct_delta_safe(r["값"], r["전년값"])
                _rank_payload.append({
                    "name": str(_nm_disp),
                    "current": float(r["값"]) if pd.notna(r["값"]) else 0.0,
                    "prev": float(r["전년값"]) if pd.notna(r["전년값"]) else 0.0,
                    "share": float(r["비중"]),
                    "yoy": round(float(_yv), 1) if _yv is not None else None,
                })
            with st.spinner("AI 인사이트 생성 중..."):
                _ai_rank_result = generate_ranking_insights(
                    _rank_payload, ai_context or subtitle, f"rank_{ai_key}"
                )
                st.session_state[f"ai_rank_result_{ai_key}"] = _ai_rank_result
                st.session_state[_rk_ctx_key] = _rk_cur_ctx
        elif (
            f"ai_rank_result_{ai_key}" in st.session_state
            and st.session_state.get(_rk_ctx_key) == _rk_cur_ctx
        ):
            _ai_rank_result = st.session_state[f"ai_rank_result_{ai_key}"]
        else:
            # 매체/세그먼트/조회단위 등 조회 조건이 바뀌어서 이전 인사이트가 더 이상
            # 맞지 않으므로 캐시를 지운다 (버튼을 다시 눌러야 새 조건으로 재생성됨).
            st.session_state.pop(f"ai_rank_result_{ai_key}", None)
            st.session_state.pop(_rk_ctx_key, None)
        render_ranking_insight_box(_ai_rank_result)

    bar_rows_html = []
    for _, r in share_df.iterrows():
        _pct_width = max(0, (r["값"] / _max_gmv * 100)) if _max_gmv > 0 else 0
        _has_prev = pd.notna(r["전년값"])
        _prev_pct_width = max(0, (r["전년값"] / _max_gmv * 100)) if _has_prev and _max_gmv > 0 else 0
        _yoy_delta = pct_delta_safe(r["값"], r["전년값"]) if _has_prev and r["전년값"] != 0 else None
        _prev_val_str = f"{r['전년값']:,.0f}" if _has_prev else "-"

        _raw_label = r[group_col]
        _display_label = label_map.get(_raw_label, _raw_label) if label_map else _raw_label
        _label_width = 190 if label_map else 80

        _prev_delta_val = r.get("전기간비")
        _prev_delta_str = f" · {_prev_label_share} {format_delta_html(_prev_delta_val)}" if pd.notna(_prev_delta_val) else ""

        bar_rows_html.append(
            "<div style='margin-bottom:12px;'>"
            "<div style='display:flex;align-items:center;margin-bottom:3px;'>"
            f"<div style='width:{_label_width}px;flex-shrink:0;font-size:0.8rem;color:#374151;font-weight:600;'>{_display_label}</div>"
            "<div style='flex:1;background:#f1f2f4;border-radius:4px;height:20px;margin:0 10px;position:relative;'>"
            f"<div style='width:{_pct_width:.1f}%;background:{bar_color_cur};height:100%;border-radius:4px;'></div>"
            "</div>"
            f"<div style='width:190px;flex-shrink:0;text-align:right;font-size:0.82rem;color:#374151;'>"
            f"{r['값']:,.0f} <span style='color:#9ca3af'>({r['비중']:.1f}%)</span>{_prev_delta_str}</div>"
            "</div>"
            "<div style='display:flex;align-items:center;'>"
            f"<div style='width:{_label_width}px;flex-shrink:0;'></div>"
            "<div style='flex:1;background:#f1f2f4;border-radius:4px;height:14px;margin:0 10px;position:relative;'>"
            f"<div style='width:{_prev_pct_width:.1f}%;background:{bar_color_prev};height:100%;border-radius:4px;'></div>"
            "</div>"
            f"<div style='width:190px;flex-shrink:0;text-align:right;font-size:0.76rem;color:#9ca3af;'>"
            f"{_prev_val_str}{f' · {_yoy_label_share} ' + format_delta_html(_yoy_delta) if _yoy_delta is not None else ''}</div>"
            "</div>"
            "</div>"
        )
    # --- 도넛 차트 모드: 구성비를 한눈에 + 전년비 상세는 접이식 ---
    if donut:
        # donut_top_n=None이면 '기타'로 묶지 않고 전부 개별 조각으로 보여줌 (카테고리처럼
        # 항목 수가 적어서 다 보여줘도 되는 경우 — 브랜드처럼 항목이 많을 땐 기존대로
        # top_n으로 자르고 나머지를 '기타'로 묶어야 도넛이 안 지저분해짐).
        _top_n = donut_top_n if donut_top_n is not None else len(share_df)
        _dn_pos = share_df[share_df["값"] > 0].copy()
        _dn_neg = share_df[share_df["값"] < 0].copy()
        _labels, _values, _deltas = [], [], []
        for _, r in _dn_pos.head(_top_n).iterrows():
            _nm = r[group_col]
            _labels.append(str(label_map.get(_nm, _nm) if label_map else _nm))
            _values.append(float(r["값"]))
            _pv = float(r["전년값"]) if pd.notna(r["전년값"]) else None
            _yv = pct_delta_safe(r["값"], r["전년값"]) if (_pv is not None and r["전년값"] != 0) else None
            _deltas.append({"prev": _pv, "yoy": _yv, "prev_delta": r.get("전기간비"), "prev_delta_value": r.get("전기간값")})

        _rest_df = _dn_pos.iloc[_top_n:] if len(_dn_pos) > _top_n else None
        if _rest_df is not None and len(_rest_df) > 0:
            _rest_cur = float(_rest_df["값"].sum())
            if _rest_cur > 0:
                _rest_prev = float(_rest_df["전년값"].sum(skipna=True)) if _rest_df["전년값"].notna().any() else None
                _rest_yoy = pct_delta_safe(_rest_cur, _rest_prev) if (_rest_prev and _rest_prev != 0) else None
                _labels.append(f"기타 ({len(_rest_df)}개)")
                _values.append(_rest_cur)
                _deltas.append({"prev": _rest_prev, "yoy": _rest_yoy, "prev_delta": None, "prev_delta_value": None})

        # 값이 마이너스인 항목(반품 등으로 순값이 음수)도 도넛에 그대로 포함시킨다.
        # top_n/기타 묶음과는 무관하게 항상 개별 조각으로 넣어서 묻히지 않게 함
        # (render_donut_chart 쪽에서 절대값 크기로 조각을 그리고 빨간 점선으로 구분해서 보여줌).
        for _, r in _dn_neg.sort_values("값").iterrows():
            _nm = r[group_col]
            _labels.append(str(label_map.get(_nm, _nm) if label_map else _nm))
            _values.append(float(r["값"]))
            _pv = float(r["전년값"]) if pd.notna(r["전년값"]) else None
            _yv = pct_delta_safe(r["값"], r["전년값"]) if (_pv is not None and r["전년값"] != 0) else None
            _deltas.append({"prev": _pv, "yoy": _yv, "prev_delta": r.get("전기간비"), "prev_delta_value": r.get("전기간값")})

        # 전체 합계 기준 전년비 — official_total(카테고리=전체 등 진짜 전체값)이 있으면 그걸 우선 사용.
        # (개별 항목을 단순 합산하면, 여러 카테고리에 걸친 거래가 중복 집계되어
        #  KPI 카드의 진짜 전체값보다 커질 수 있음 — 그래서 중앙 표시는 항상 official_total과 일치시킴)
        if official_total is not None:
            _tot_cur, _tot_prev = official_total
            _tot_cur = float(_tot_cur) if _tot_cur is not None else float(share_df["값"].sum())
        else:
            _tot_cur = float(share_df["값"].sum())
            _tot_prev = float(share_df["전년값"].sum(skipna=True)) if share_df["전년값"].notna().any() else None
        if _tot_prev and _tot_prev != 0:
            _tot_yoy = pct_delta_safe(_tot_cur, _tot_prev)
            _center_sub = f"{_yoy_label_share} {_tot_yoy:+.1f}%"
        else:
            _center_sub = ""

        render_donut_chart(
            _labels, _values,
            colors=donut_colors,
            center_title=f"총 {metric_label}",
            center_value=f"{_tot_cur:,.0f}",
            center_sub=_center_sub,
            deltas=_deltas,
            delta_label=_yoy_label_share,
            prev_delta_label=_prev_label_share,
        )
        if official_total is not None:
            st.caption(
                f"ℹ️ 중앙 '총 {metric_label}'은 KPI카드와 동일한 전체 집계값이에요. "
                "여러 카테고리/브랜드에 걸친 거래가 있으면, 아래 항목별 값을 다 더한 합계는 "
                "이 값과 정확히 일치하지 않을 수 있어요(항목 간 중복 집계 가능)."
            )
        if len(_dn_neg) > 0:
            st.caption(
                "🔴 빨간 점 항목은 값이 마이너스예요(반품 등으로 환불이 매출보다 많은 경우). "
                "도넛 조각으로는 표시되지 않고, 오른쪽 목록에 실제 마이너스 값 그대로 표시돼요."
            )

        with st.expander(f"📊 {title} · 전체 항목 전년 대비 막대로 보기 ({_yoy_label_share})", expanded=False):
            st.markdown(
                "<div style='display:flex;gap:14px;margin-bottom:10px;font-size:0.76rem;color:#6b7280;'>"
                f"<span><span style='display:inline-block;width:10px;height:10px;background:{bar_color_cur};border-radius:2px;margin-right:4px;'></span>올해</span>"
                f"<span><span style='display:inline-block;width:10px;height:10px;background:{bar_color_prev};border-radius:2px;margin-right:4px;'></span>작년(동시점)</span>"
                "</div>" + "".join(bar_rows_html),
                unsafe_allow_html=True,
            )
        return

    st.markdown(
        "<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:16px 20px;'>"
        "<div style='display:flex;gap:14px;margin-bottom:10px;font-size:0.76rem;color:#6b7280;'>"
        f"<span><span style='display:inline-block;width:10px;height:10px;background:{bar_color_cur};border-radius:2px;margin-right:4px;'></span>올해</span>"
        f"<span><span style='display:inline-block;width:10px;height:10px;background:{bar_color_prev};border-radius:2px;margin-right:4px;'></span>작년(동시점)</span>"
        "</div>"
        + "".join(bar_rows_html) +
        "</div>",
        unsafe_allow_html=True,
    )


def render_top_products(sub_df, unit, selected_period_date, title, subtitle, brand_label=None, top_n=15):
    """상품(SKU) 단위 거래액 상위 랭킹 테이블.

    sub_df: 날짜/상품코드/상품명/브랜드/카테고리/거래액(/구매건수) 컬럼을 가진, 이미
    BPU·카테고리로 필터링된 상품 데이터. selected_period_date가 속한 '한 기간'(일/주/월,
    unit 기준)의 거래액만 합산해서 랭킹을 매긴다 — 다른 카테고리 섹션의 KPI 카드와 같은
    기준 시점. 구매건수는 있으면만 표시(과거 raw 미보유 구간 등 컬럼 자체가 없거나 전부
    결측이면 건너뜀)."""
    st.markdown(f"**{title}**  ·  <span style='color:#6b7280;font-size:0.85rem'>{subtitle}</span>", unsafe_allow_html=True)

    if sub_df.empty:
        st.info("해당 조건에 상품 데이터가 없습니다.")
        return

    _period_start = pd.Timestamp(selected_period_date)
    if unit in ("월별", "월마감"):
        _period_start = _period_start.replace(day=1)
    _period_end = raw_cutoff_date(selected_period_date, unit)

    _win = sub_df[(sub_df["날짜"] >= _period_start) & (sub_df["날짜"] <= _period_end)]
    if _win.empty:
        st.info("선택한 기간에 상품 데이터가 없습니다.")
        return

    _has_qty = "구매건수" in _win.columns and _win["구매건수"].notna().any()
    _sum_cols = ["거래액", "구매건수"] if _has_qty else ["거래액"]
    _agg = _win.groupby(["상품코드", "상품명", "브랜드", "카테고리"], as_index=False, observed=True)[_sum_cols].sum(min_count=1)
    _agg = _agg[_agg["거래액"] > 0].sort_values("거래액", ascending=False).reset_index(drop=True)
    if _agg.empty:
        st.info("선택한 기간에 상품 데이터가 없습니다.")
        return

    _total = _agg["거래액"].sum()
    _agg["비중"] = (_agg["거래액"] / _total * 100) if _total > 0 else 0
    _agg = _agg.head(top_n).copy()
    _agg.insert(0, "순위", range(1, len(_agg) + 1))
    if brand_label:
        _agg["브랜드"] = _agg["브랜드"].map(brand_label)

    _show_cat_col = _win["카테고리"].nunique() > 1
    _cols = ["순위", "상품코드", "상품명", "브랜드"] + (["카테고리"] if _show_cat_col else [])
    _cols += ["구매건수"] if _has_qty else []
    _cols += ["거래액", "비중"]
    _disp = _agg[_cols].copy()
    # 상품명 끝에 공백이 붙은 상품(예: '... 200ml ')이나 보이지 않는 문자가 섞인 상품은 Streamlit 표(캔버스)에서
    # 이름이 통째로 빈칸으로 그려지는 문제가 있었다 — 표시용으로만 공백/비가시 문자를 정리한다.
    _disp["상품명"] = (
        _disp["상품명"].astype(object).map(
            lambda v: "" if pd.isna(v) else "".join(
                (" " if ch in " 　" else ch) for ch in str(v) if unicodedata.category(ch) not in ("Cf", "Cc")
            ).strip()
        )
    )
    if _has_qty:
        _disp["구매건수"] = _disp["구매건수"].map(lambda v: "-" if pd.isna(v) else f"{v:,.0f}")
    _disp["거래액"] = _disp["거래액"].map(lambda v: f"{v:,.0f}")
    _disp["비중"] = _disp["비중"].map(lambda v: f"{v:.1f}%")
    st.dataframe(_disp, hide_index=True, use_container_width=True)


# ============================================================
# 12. 행사 기간 비교 — 임의의 두 날짜 구간(보통 작년 같은 행사 vs 올해 같은 행사)을
# BPU별/카테고리별로 비교. 조회단위(일별/주별/월별)에 묶인 기존 페이지들과 달리
# 완전히 자유로운 두 구간을 받는다 (전년동요일=364일 고정 오프셋이 아님).
# ============================================================
BPUS_ALL = ["Total", "e-영업1", "e-영업2", "e-영업3", "e-영업4"]
_BPU_ROW_LABEL = {"Total": "전체", "e-영업1": "e-영업1", "e-영업2": "e-영업2", "e-영업3": "e-영업3", "e-영업4": "e-영업4"}


def load_event_calendar(path="event_calendar.csv"):
    """행사 캘린더(연도/월/행사명/시작일/종료일) CSV를 읽는다. 파일이 없으면 빈 DF."""
    import os

    if not os.path.exists(path):
        return pd.DataFrame(columns=["연도", "월", "행사명", "시작일", "종료일"])
    df = pd.read_csv(path)
    df["시작일"] = pd.to_datetime(df["시작일"])
    df["종료일"] = pd.to_datetime(df["종료일"])
    return df.sort_values(["연도", "월"]).reset_index(drop=True)


EVENT_CMP_MODES = ("진행일", "동요일")
_WD_KR = ["월", "화", "수", "목", "금", "토", "일"]


def resolve_event_days(have, range_a, range_b, mode="진행일"):
    """행사 비교에서 '어느 날짜끼리' 비교할지 정한다. 반환: (A 날짜 리스트, B 날짜 리스트).
    have: 데이터가 있는 날짜 집합. B는 데이터가 있는 날만 쓴다(진행 중인 행사).
    - 진행일: 행사 시작일부터 N일차끼리. B가 n일이면 A도 앞에서 n일(1일차=1일차).
    - 동요일: 같은 요일끼리. B의 k번째 '월요일'은 A의 k번째 '월요일'과 짝짓고, 짝이 없는 날은 양쪽 다 뺀다.
      (예: 올해 월~월 / 작년 금~금 행사면 월~목은 작년 월~목, 금~일은 작년 금~일과 비교)"""
    all_a = [d for d in pd.date_range(pd.Timestamp(range_a[0]), pd.Timestamp(range_a[1])) if d in have]
    days_b = [d for d in pd.date_range(pd.Timestamp(range_b[0]), pd.Timestamp(range_b[1])) if d in have]
    if mode == "동요일":
        by_wd = {}
        for d in all_a:
            by_wd.setdefault(d.weekday(), []).append(d)
        seen, pa, pb = {}, [], []
        for d in days_b:
            k = seen.get(d.weekday(), 0)
            seen[d.weekday()] = k + 1
            lst = by_wd.get(d.weekday(), [])
            if k < len(lst):
                pa.append(lst[k])
                pb.append(d)
        return pa, pb
    return all_a[:len(days_b)], days_b


def describe_event_pairs(days_a, days_b, mode, limit=8):
    """대응 날짜를 사람이 읽는 문장으로 (예: '1일차 11/2(월) ↔ 11/21(금)')."""
    def f(d):
        return f"{d.month}/{d.day}({_WD_KR[d.weekday()]})"
    parts = []
    for i, (a, b) in enumerate(zip(days_a, days_b)):
        head = f"{i + 1}일차 " if mode != "동요일" else ""
        parts.append(f"{head}{f(b)} ↔ {f(a)}")
    shown = parts[:limit]
    if len(parts) > limit:
        shown.append(f"외 {len(parts) - limit}일")
    return " · ".join(shown)


def compute_event_comparison(df_traffic, df_category, df_coupon_daily, range_a, range_b, mode="진행일"):
    """구간 A(보통 작년 행사) vs 구간 B(보통 올해 행사)를 일평균 기준으로 비교.
    range_a/range_b: (시작 Timestamp, 종료 Timestamp). 비교할 날짜는 mode로 정한다
    (resolve_event_days: '진행일' = N일차끼리, '동요일' = 같은 요일끼리) — 각 날짜 수로 나눠 일평균을 낸다.

    반환: {
      'ndays_a', 'ndays_b',
      'bpu_rows': [{'지표','구분','A','B','전년비'}...],
      'cat_rows': {'거래액': [...], '트래픽': [...]} (각 BPU별 '전체' 행 포함),
      'coupon': {'A':{'쿠폰할인','거래액','비용률'}, 'B':{...}},
    }
    """
    _have = set(pd.to_datetime(df_traffic["날짜"].unique()))
    days_a, days_b = resolve_event_days(_have, range_a, range_b, mode)
    ndays_a = len(days_a)
    ndays_b = len(days_b)

    def _tr_bpu_metrics(rng, ndays):
        s = df_traffic[df_traffic["날짜"].isin(rng)]
        s_all = s[s["회원구분"] == "전체"]
        s_mem = s[s["회원구분"] == "회원"]
        out = {}
        for b in BPUS_ALL:
            t = s_all[s_all["BPU"] == b]
            trf, gmv, cnt = t["트래픽"].sum(), t["거래액"].sum(), t["구매객수"].sum()
            out[b] = {
                "트래픽": trf / ndays, "거래액": gmv / ndays, "구매객수": cnt / ndays,
                "CR": (cnt / trf * 100 if trf else None), "객단가": (gmv / cnt if cnt else None),
                "회원 트래픽": s_mem[s_mem["BPU"] == b]["트래픽"].sum() / ndays,
            }
        return out

    m_a = _tr_bpu_metrics(days_a, ndays_a)
    m_b = _tr_bpu_metrics(days_b, ndays_b)

    bpu_rows = []
    for metric in ["트래픽", "회원 트래픽", "거래액", "구매객수", "CR", "객단가"]:
        for b in BPUS_ALL:
            va, vb = m_a[b][metric], m_b[b][metric]
            d = (vb / va - 1) * 100 if va else None
            bpu_rows.append({
                "지표": metric, "구분": _BPU_ROW_LABEL[b],
                "A": va, "B": vb, "전년비": d, "is_pct": metric == "CR",
            })

    cat_sub = df_category[
        (df_category["브랜드"] == "전체") & (df_category["회원구분"] == "전체") & (df_category["카테고리"] != "전체")
    ]
    cat_total_sub = df_category[
        (df_category["브랜드"] == "전체") & (df_category["회원구분"] == "전체") & (df_category["카테고리"] == "전체")
    ]

    def _cat_metric(rng, ndays, metric):
        s = cat_sub[cat_sub["날짜"].isin(rng)]
        return s.groupby(["BPU", "카테고리"])[metric].sum() / ndays

    def _cat_total_metric(rng, ndays, metric):
        s = cat_total_sub[cat_total_sub["날짜"].isin(rng)]
        return s.groupby("BPU")[metric].sum() / ndays

    cat_rows = {}
    for metric in ["거래액", "트래픽"]:
        pv_all = _cat_metric(days_a, ndays_a, metric)
        cv_all = _cat_metric(days_b, ndays_b, metric)
        pv_tot = _cat_total_metric(days_a, ndays_a, metric)
        cv_tot = _cat_total_metric(days_b, ndays_b, metric)
        rows = []
        for bpu in ["e-영업1", "e-영업2", "e-영업3", "e-영업4"]:
            cats = sorted(
                set(pv_all.get(bpu, pd.Series(dtype=float)).index) | set(cv_all.get(bpu, pd.Series(dtype=float)).index)
            )
            bpu_group = [("전체", pv_tot.get(bpu, 0.0), cv_tot.get(bpu, 0.0), True)]
            for c in cats:
                p = pv_all.get((bpu, c), 0.0)
                cu = cv_all.get((bpu, c), 0.0)
                bpu_group.append((c, p, cu, False))
            bpu_group[1:] = sorted(bpu_group[1:], key=lambda x: x[2], reverse=True)
            for name, p, cu, is_total in bpu_group:
                d = (cu / p - 1) * 100 if p else None
                rows.append({"BPU": bpu, "카테고리": name, "A": p, "B": cu, "전년비": d, "is_total": is_total})
        cat_rows[metric] = rows

    def _coupon_stats(rng, ndays):
        c = df_coupon_daily[df_coupon_daily["날짜"].isin(rng)]
        t = df_traffic[
            df_traffic["날짜"].isin(rng)
            & (df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")
        ]
        cost, gmv = c["쿠폰할인"].sum(), t["거래액"].sum()
        return {"쿠폰할인": cost / ndays, "거래액": gmv / ndays, "비용률": (cost / gmv * 100) if gmv else None}

    coupon = {"A": _coupon_stats(days_a, ndays_a), "B": _coupon_stats(days_b, ndays_b)}

    return {"ndays_a": ndays_a, "ndays_b": ndays_b, "bpu_rows": bpu_rows, "cat_rows": cat_rows, "coupon": coupon,
            "days_a": days_a, "days_b": days_b, "mode": mode}


def summary_compare_ranges(unit, selected_period_date, last_date):
    """실적 요약의 조회 단위/기준 시점에 맞는 '이번 구간'과 '전년 비교 구간' (KPI 카드와 같은 규칙).
    일별/주별/월별 = 364일 전(동요일, 월별은 진행 중이든 끝난 달이든 같은 기준), 월마감 = 작년 같은 달.
    이번 구간은 데이터가 있는 마지막 날까지만 잡는다.
    반환: (cur(시작, 끝), prev(시작, 끝), 부분기간 여부)"""
    d = pd.Timestamp(selected_period_date).normalize()
    last = pd.Timestamp(last_date).normalize()
    if unit == "주별":
        start = d - pd.Timedelta(days=d.weekday())
        full_end = start + pd.Timedelta(days=6)
    elif unit in ("월별", "월마감"):
        start = d.replace(day=1)
        full_end = start + pd.offsets.MonthEnd(0)
    else:
        start = full_end = d
    end = min(full_end, last)
    partial = end < full_end
    if unit == "월마감":
        _ps = pd.Timestamp(start - pd.DateOffset(years=1))
        prev = (_ps, _ps + pd.offsets.MonthEnd(0))
    else:
        prev = (start - pd.Timedelta(days=364), end - pd.Timedelta(days=364))
    return (start, end), prev, partial


def category_gmv_rows(df_category, rng_prev, rng_cur, agg="mean", segment="전체", ff_exclude=False):
    """BPU x 카테고리 거래액을 이번 구간(B)과 전년 구간(A)로 계산한 행 목록 (render_category_movers 입력).
    agg='mean'이면 구간의 달력 일수로 나눈 일평균, 'sum'이면 합계. ff_exclude면 핏플랍(FF) 기여분을 뺀다."""
    base_cols = (df_category["브랜드"] == "전체") & (df_category["회원구분"] == segment) & (df_category["카테고리"] != "전체")
    base = df_category[base_cols]
    ff = df_category[(df_category["브랜드"] == "FF") & (df_category["회원구분"] == segment) & (df_category["카테고리"] != "전체")] if ff_exclude else None

    def _agg(rng):
        n = (rng[1] - rng[0]).days + 1
        w = base[(base["날짜"] >= rng[0]) & (base["날짜"] <= rng[1])].groupby(["BPU", "카테고리"])["거래액"].sum()
        if ff is not None:
            f = ff[(ff["날짜"] >= rng[0]) & (ff["날짜"] <= rng[1])].groupby(["BPU", "카테고리"])["거래액"].sum()
            w = w.sub(f, fill_value=0)
        return w / n if agg == "mean" else w

    a, b = _agg(rng_prev), _agg(rng_cur)
    rows = []
    for key in sorted(set(a.index) | set(b.index)):
        rows.append({"BPU": key[0], "카테고리": key[1], "A": float(a.get(key, 0.0)), "B": float(b.get(key, 0.0)), "is_total": False})
    return rows


def render_category_movers(rows, caption=None):
    """카테고리별 거래액 증감 Top 변동 카드(전체 + 정상/이월/입점). rows = [{BPU, 카테고리, A(작년), B(올해), is_total}].
    증감액은 백만원 단위로 표시한다. 행사 기간 비교 / 실적 요약 탭에서 같이 쓴다."""
    def _build_movers(bpu_filter):
        _agg = {}
        for row in rows:
            if row["is_total"]:
                continue
            if bpu_filter is not None and row["BPU"] not in bpu_filter:
                continue
            e = _agg.setdefault(row["카테고리"], {"A": 0.0, "B": 0.0})
            e["A"] += row["A"] or 0.0
            e["B"] += row["B"] or 0.0
        out = []
        for cat, v in _agg.items():
            diff = v["B"] - v["A"]
            # 기준(작년) 값이 0 이하면 증감률이 의미가 없어서 비운다
            pct = (v["B"] / v["A"] - 1) * 100 if v["A"] > 0 else None
            out.append({"카테고리": cat, "diff": diff, "pct": pct, "A": v["A"], "B": v["B"]})
        out.sort(key=lambda x: x["diff"], reverse=True)
        return out

    def _mover_rows(items, positive, scale):
        """카테고리별 한 줄: 이름 | 변동 크기 막대 | 증감액(백만원) + 증감률. 막대 길이는 같은 카드의 최대 변동폭 기준."""
        _color = "#16a34a" if positive else "#dc2626"
        _bg = "#dcfce7" if positive else "#fee2e2"
        if not items:
            return "<div style='color:#9ca3af;font-size:0.82rem;padding:8px 0;'>해당 없음</div>"
        _html = ""
        for it in items:
            _w = max(abs(it["diff"]) / scale * 100, 3) if scale else 3
            _val = f"{'+' if positive else '△'}{abs(it['diff']) / 1e6:,.1f}"
            if it["pct"] is None:
                _pct = ""
            else:
                _pct = (
                    f"<span style='font-size:0.72rem;color:{_color};background:{_bg};border-radius:10px;"
                    f"padding:1px 7px;margin-left:6px;'>{'+' if it['pct'] >= 0 else '△'}"
                    f"{'>999' if abs(it['pct']) > 999 else format(abs(it['pct']), '.1f')}%</span>"
                )
            _note = (
                "<span style='font-size:0.68rem;color:#9ca3af;margin-left:4px;'>순취소</span>"
                if it["B"] < 0 else ""
            )
            _html += (
                "<div style='display:grid;grid-template-columns:76px minmax(40px,1fr) auto;align-items:center;gap:10px;"
                "padding:5px 0;border-bottom:1px solid #f1f2f4;'>"
                f"<div style='font-size:0.88rem;white-space:nowrap;'>{it['카테고리']}{_note}</div>"
                f"<div style='background:#f3f4f6;border-radius:6px;height:10px;'>"
                f"<div style='width:{_w:.1f}%;height:10px;background:{_color};border-radius:6px;'></div></div>"
                f"<div style='text-align:right;white-space:nowrap;font-weight:700;color:{_color};font-size:0.9rem;'>{_val}{_pct}</div>"
                "</div>"
            )
        return _html

    def _group_card(name, sub, movers, wide):
        # 증가/감소는 실제로 늘고/줄어든 카테고리만 Top 3로 (반대 방향이 섞여 보이지 않게)
        _ups = [m for m in movers if m["diff"] > 0][:3]
        _downs = sorted([m for m in movers if m["diff"] < 0], key=lambda x: x["diff"])[:3]
        _scale = max([abs(m["diff"]) for m in _ups + _downs] or [0])

        def _sec(title, color, rows):
            return (
                f"<div><div style='font-weight:700;font-size:0.82rem;color:{color};margin-bottom:2px;'>{title}</div>{rows}</div>"
            )

        _grid = (
            "display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:22px;" if wide
            else "display:grid;grid-template-columns:1fr;gap:12px;"
        )
        _sub = f"<span style='color:#9ca3af;font-weight:400;font-size:0.78rem;'> · {sub}</span>" if sub else ""
        return (
            "<div style='background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px 18px;height:100%;box-sizing:border-box;'>"
            f"<div style='font-weight:700;color:#111827;margin-bottom:8px;'>{name}{_sub}</div>"
            f"<div style='{_grid}'>"
            + _sec("▲ 증가 Top 3", "#16a34a", _mover_rows(_ups, True, _scale))
            + _sec("▼ 감소 Top 3", "#dc2626", _mover_rows(_downs, False, _scale))
            + "</div></div>"
        )

    if caption:
        st.caption(caption)
    st.markdown(_group_card("전체", "전 BPU 합산", _build_movers(None), wide=True), unsafe_allow_html=True)

    # 정상(e-영업1) / 이월(e-영업2) / 입점(e-영업3+4) 별로도 나눠서 본다 — 3개를 나란히
    st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
    _cards = "".join(
        _group_card(_g_name, " + ".join(_g_bpus), _build_movers(_g_bpus), wide=False)
        for _g_name, _g_bpus in [("정상", ["e-영업1"]), ("이월", ["e-영업2"]), ("입점", ["e-영업3", "e-영업4"])]
    )
    st.markdown(
        f"<div style='display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;align-items:stretch;'>{_cards}</div>",
        unsafe_allow_html=True,
    )



def render_event_comparison_summary(result, label_a="작년", label_b="올해", ad_badge=""):
    """compute_event_comparison() 결과를 '한눈에 보는' 대시보드 형태로 그린다
    (KPI 카드 + BPU별 거래액 바 차트 + 카테고리 Top 변동 + 쿠폰 비용률 카드).
    상세 표(render_event_comparison_tables)는 이 요약 아래 expander에 넣는 용도로
    분리했다 - 요약은 스캔하기 좋게, 전체 숫자가 필요할 때만 펼쳐보게."""
    import altair as alt

    _bpu_lookup = {(r["지표"], r["구분"]): r for r in result["bpu_rows"]}

    # --- 1) Total KPI 카드 ---
    st.markdown("**핵심 지표 (Total · 일평균)**" + ad_badge, unsafe_allow_html=True)
    _metrics = ["트래픽", "회원 트래픽", "거래액", "구매객수", "CR", "객단가"]
    _cols = st.columns(len(_metrics))
    for i, m in enumerate(_metrics):
        r = _bpu_lookup.get((m, "전체"))
        with _cols[i]:
            if r is None or r["B"] is None:
                st.markdown(
                    "<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;"
                    "padding:14px 12px;min-height:118px;'>"
                    f"<div style='color:#6b7280;font-size:0.78rem;'>{m}</div>"
                    "<div style='font-size:1.2rem;color:#9ca3af;'>-</div></div>",
                    unsafe_allow_html=True,
                )
                continue
            _is_pct = r["is_pct"]
            _val_str = f"{r['B']:.1f}%" if _is_pct else f"{r['B']:,.0f}"
            st.markdown(
                "<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;"
                "padding:14px 12px;min-height:118px;'>"
                f"<div style='color:#6b7280;font-size:0.78rem;margin-bottom:4px;'>{m}</div>"
                f"<div style='font-size:1.35rem;font-weight:700;color:#111827;'>{_val_str}</div>"
                f"<div style='font-size:0.74rem;margin-top:6px;'>{label_a}비 {format_delta_html(r['전년비'])}"
                f"{_ref_str(r['A'], _is_pct)}</div>"
                "</div>",
                unsafe_allow_html=True,
            )
    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

    # --- 2) BPU별 거래액 비교 바 차트 ---
    st.markdown("**BPU별 거래액 비교**  ·  <span style='color:#6b7280;font-size:0.85rem'>일평균</span>" + ad_badge, unsafe_allow_html=True)
    _bar_rows = []
    for b in ["e-영업1", "e-영업2", "e-영업3", "e-영업4"]:
        r = _bpu_lookup.get(("거래액", b))
        if r and r["A"] is not None and r["B"] is not None:
            _pct = r.get("전년비")
            if _pct is None:
                _lab, _lab_color = "", "#6b7280"
            elif _pct < 0:
                _lab, _lab_color = f"△{abs(_pct):.1f}%", "#dc2626"
            else:
                _lab, _lab_color = f"{_pct:+.1f}%", "#16a34a"
            _bar_rows.append({"BPU": b, "구분": label_a, "값": r["A"], "라벨": "", "라벨색": "#6b7280"})
            _bar_rows.append({"BPU": b, "구분": label_b, "값": r["B"], "라벨": _lab, "라벨색": _lab_color})
    if _bar_rows:
        _bar_df = pd.DataFrame(_bar_rows)
        _y_max = float(_bar_df["값"].max()) * 1.15
        _base = alt.Chart(_bar_df)
        _enc_x = alt.X("BPU:N", title=None, axis=alt.Axis(labelAngle=0))
        _enc_off = alt.XOffset("구분:N", sort=[label_a, label_b])
        _enc_y = alt.Y("값:Q", title=None, axis=alt.Axis(format="~s"), scale=alt.Scale(domain=[0, _y_max]))
        _bars = _base.mark_bar().encode(
            x=_enc_x, xOffset=_enc_off, y=_enc_y,
            color=alt.Color(
                "구분:N", scale=alt.Scale(domain=[label_a, label_b], range=["#93c5fd", "#2563eb"]),
                legend=alt.Legend(orient="bottom", title=None),
            ),
            tooltip=[alt.Tooltip("BPU:N", title="BPU"), alt.Tooltip("구분:N", title="구분"),
                     alt.Tooltip("값:Q", title="거래액", format=",.0f"),
                     alt.Tooltip("라벨:N", title=f"{label_a} 대비")],
        )
        _labels = _base.transform_filter(alt.datum["구분"] == label_b).mark_text(
            dy=-8, fontSize=13, fontWeight="bold",
        ).encode(
            x=_enc_x, xOffset=_enc_off, y=_enc_y,
            text="라벨:N", color=alt.Color("라벨색:N", scale=None),
        )
        _chart = alt.layer(_bars, _labels).properties(height=260)
        st.altair_chart(_chart, use_container_width=True)
    else:
        st.info("표시할 데이터가 없습니다.")
    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

    # --- 3) 카테고리 Top 변동 (전 BPU 합산 거래액 기준) ---
    st.markdown(
        "**카테고리 Top 변동**  ·  <span style='color:#6b7280;font-size:0.85rem'>거래액, 일평균 · 전체(전 BPU 합산) + 정상/이월/입점</span>" + ad_badge,
        unsafe_allow_html=True,
    )
    render_category_movers(
        result["cat_rows"]["거래액"],
        caption="증감액 단위: 백만원(일평균, 올해 − 작년) · 막대는 같은 카드 안에서의 변동폭 비교 · '순취소'는 이번 기간 거래액이 마이너스인 카테고리",
    )

    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

    # --- 4) 쿠폰 비용률 카드 ---
    st.markdown("**쿠폰 비용률**" + ad_badge, unsafe_allow_html=True)
    _ca, _cb = result["coupon"]["A"], result["coupon"]["B"]
    _cc1, _cc2 = st.columns(2)
    for _col, _label, _stat in [(_cc1, label_a, _ca), (_cc2, label_b, _cb)]:
        with _col:
            _rate_str = f"{_stat['비용률']:.2f}%" if _stat["비용률"] is not None else "-"
            st.markdown(
                "<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;'>"
                f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>{_label} 비용률</div>"
                f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#111827;'>{_rate_str}</div>"
                f"<div style='font-size:0.76rem;color:#9ca3af;margin-top:4px;'>"
                f"쿠폰할인 {_stat['쿠폰할인']:,.0f} · 거래액 {_stat['거래액']:,.0f} (일평균)</div>"
                "</div>",
                unsafe_allow_html=True,
            )
    if _ca["비용률"] is not None and _cb["비용률"] is not None:
        _pt_diff = _cb["비용률"] - _ca["비용률"]
        _worse = _pt_diff >= 0  # 비용률은 오르면 나쁜 지표(마진 악화)라 부호 해석이 반대
        _diff_html = (
            f"<span style='color:#dc2626;'>△{_pt_diff:.2f}%p 상승(비용 부담 증가)</span>" if _worse
            else f"<span style='color:#16a34a;'>{abs(_pt_diff):.2f}%p 하락(비용 부담 감소)</span>"
        )
        st.markdown(f"<div style='font-size:0.78rem;color:#6b7280;margin-top:4px;'>{label_a} 대비 {_diff_html}</div>", unsafe_allow_html=True)


def render_event_comparison_tables(result, label_a="작년", label_b="올해", ad_badge=""):
    """compute_event_comparison() 결과를 화면용 HTML 표 3개(BPU별/카테고리별 거래액/
    카테고리별 트래픽)로 그린다. 엑셀과 동일한 숫자를 쓰므로 화면·다운로드가 항상 일치."""

    def _fmt_num(v, is_pct=False):
        if v is None or pd.isna(v):
            return "-"
        return f"{v:.1f}%" if is_pct else f"{v:,.0f}"

    def _fmt_delta(v):
        return _ev_delta_html(v) if v is not None and not pd.isna(v) else ""

    _th, _td = _EVT_TH, _EVT_TD

    def _tbl(first_col, body, scroll_style=""):
        return (
            f"<div style='overflow-x:auto;{scroll_style}'>"
            "<table style='border-collapse:collapse;width:100%;'>"
            f"<thead><tr><th style='{_th}text-align:left;'>{first_col}</th><th style='{_th}'>{label_a}</th>"
            f"<th style='{_th}'>{label_b}</th><th style='{_th}{_EVT_YOY_TH}'>전년비</th></tr></thead>"
            f"<tbody>{body}</tbody></table></div>"
        )

    st.markdown("**BPU별 상세실적**  ·  <span style='color:#6b7280;font-size:0.85rem'>일평균 기준</span>" + ad_badge, unsafe_allow_html=True)
    _sections = ""
    _cur_metric = None
    for r in result["bpu_rows"]:
        if r["지표"] != _cur_metric:
            _cur_metric = r["지표"]
            _sections += f"<tr><td colspan='4' style='{_th}{_EVT_GRP}text-align:left;'>{_cur_metric}</td></tr>"
        _tot = _EVT_TOTAL if r["구분"] == "전체" else ""
        _sections += (
            f"<tr><td style='{_td}{_tot}text-align:left;'>{r['구분']}</td>"
            f"<td style='{_td}{_tot}'>{_fmt_num(r['A'], r['is_pct'])}</td>"
            f"<td style='{_td}{_tot}'>{_fmt_num(r['B'], r['is_pct'])}</td>"
            f"<td style='{_td}{_tot}{_EVT_YOY_TD}'>{_fmt_delta(r['전년비'])}</td></tr>"
        )
    st.markdown(_tbl("구분", _sections), unsafe_allow_html=True)

    st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

    for title, metric in [("카테고리별 거래액", "거래액"), ("카테고리별 트래픽", "트래픽")]:
        st.markdown(f"**{title}**" + (ad_badge if metric != "트래픽" else ""), unsafe_allow_html=True)
        _body = ""
        _cur_bpu = None
        for r in result["cat_rows"][metric]:
            if r["BPU"] != _cur_bpu:
                _cur_bpu = r["BPU"]
                _body += f"<tr><td colspan='4' style='{_th}{_EVT_GRP}text-align:left;'>{_cur_bpu}</td></tr>"
            _tot = _EVT_TOTAL if r["is_total"] else ""
            _body += (
                f"<tr><td style='{_td}{_tot}text-align:left;'>{r['카테고리']}</td>"
                f"<td style='{_td}{_tot}'>{_fmt_num(r['A'])}</td>"
                f"<td style='{_td}{_tot}'>{_fmt_num(r['B'])}</td>"
                f"<td style='{_td}{_tot}{_EVT_YOY_TD}'>{_fmt_delta(r['전년비'])}</td></tr>"
            )
        st.markdown(_tbl("카테고리", _body, "max-height:420px;overflow-y:auto;"), unsafe_allow_html=True)
        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

    st.markdown("**쿠폰 비용률**" + ad_badge, unsafe_allow_html=True)
    _ca, _cb = result["coupon"]["A"], result["coupon"]["B"]
    _rate_a = f"{_ca['비용률']:.2f}%" if _ca["비용률"] is not None else "-"
    _rate_b = f"{_cb['비용률']:.2f}%" if _cb["비용률"] is not None else "-"
    st.markdown(
        "<div style='overflow-x:auto;'><table style='border-collapse:collapse;width:100%;'>"
        f"<thead><tr><th style='{_th}text-align:left;'>구분</th><th style='{_th}'>{label_a}</th><th style='{_th}'>{label_b}</th></tr></thead>"
        "<tbody>"
        f"<tr><td style='{_td}text-align:left;'>쿠폰할인(일평균)</td><td style='{_td}'>{_fmt_num(_ca['쿠폰할인'])}</td>"
        f"<td style='{_td}'>{_fmt_num(_cb['쿠폰할인'])}</td></tr>"
        f"<tr><td style='{_td}text-align:left;'>거래액(일평균, Total)</td><td style='{_td}'>{_fmt_num(_ca['거래액'])}</td>"
        f"<td style='{_td}'>{_fmt_num(_cb['거래액'])}</td></tr>"
        f"<tr><td style='{_td}{_EVT_TOTAL}text-align:left;'>비용률</td><td style='{_td}{_EVT_TOTAL}'>{_rate_a}</td>"
        f"<td style='{_td}{_EVT_TOTAL}'>{_rate_b}</td></tr>"
        "</tbody></table></div>",
        unsafe_allow_html=True,
    )


def build_event_comparison_excel(result, label_a="작년", label_b="올해"):
    """compute_event_comparison() 결과를 엑셀 bytes로 - BPU별 상세실적/카테고리별
    거래액/카테고리별 트래픽 3개 시트. 화면(render_event_comparison_tables)과 완전히
    같은 result를 쓰므로 화면에 보이는 숫자와 다운로드 숫자가 항상 일치한다."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    HEADER_FILL = PatternFill("solid", fgColor="D9D9D9")
    SECTION_FILL = PatternFill("solid", fgColor="EEF2FF")
    UP_FONT = Font(color="16A34A")
    DOWN_FONT = Font(color="DC2626")
    BOLD = Font(bold=True)

    def _write_header(ws, cols):
        for c, val in enumerate(cols, start=1):
            cell = ws.cell(row=1, column=c, value=val)
            cell.fill = HEADER_FILL
            cell.font = BOLD

    ws1 = wb.active
    ws1.title = "BPU별 상세실적"
    _write_header(ws1, ["지표", "구분", label_a, label_b, "증감"])
    r = 2
    _cur_metric = None
    for row in result["bpu_rows"]:
        if row["지표"] != _cur_metric:
            _cur_metric = row["지표"]
            ws1.cell(row=r, column=1, value=_cur_metric).font = BOLD
            for c in range(1, 6):
                ws1.cell(row=r, column=c).fill = SECTION_FILL
            r += 1
        ws1.cell(row=r, column=1, value=row["지표"])
        ws1.cell(row=r, column=2, value=row["구분"])
        va_cell = ws1.cell(row=r, column=3, value=round(row["A"], 1) if row["A"] is not None else None)
        vb_cell = ws1.cell(row=r, column=4, value=round(row["B"], 1) if row["B"] is not None else None)
        if row["is_pct"]:
            va_cell.number_format = vb_cell.number_format = '0.0"%"'
        else:
            va_cell.number_format = vb_cell.number_format = "#,##0"
        d_cell = ws1.cell(row=r, column=5, value=round(row["전년비"], 1) if row["전년비"] is not None else None)
        if row["전년비"] is not None:
            d_cell.number_format = '+0.0"%";-0.0"%"'
            d_cell.font = UP_FONT if row["전년비"] >= 0 else DOWN_FONT
        r += 1
    for c, w in zip("ABCDE", [12, 12, 14, 14, 10]):
        ws1.column_dimensions[c].width = w
    ws1.freeze_panes = "A2"

    for title, metric in [("카테고리별 거래액", "거래액"), ("카테고리별 트래픽", "트래픽")]:
        ws = wb.create_sheet(title)
        _write_header(ws, ["BPU", "카테고리", label_a, label_b, "증감"])
        r = 2
        _cur_bpu = None
        for row in result["cat_rows"][metric]:
            if row["BPU"] != _cur_bpu:
                _cur_bpu = row["BPU"]
                ws.cell(row=r, column=1, value=_cur_bpu).font = BOLD
                for c in range(1, 6):
                    ws.cell(row=r, column=c).fill = SECTION_FILL
                r += 1
            b_cell = ws.cell(row=r, column=1, value=row["BPU"])
            c_cell = ws.cell(row=r, column=2, value=row["카테고리"])
            va_cell = ws.cell(row=r, column=3, value=round(row["A"]) if row["A"] else (0 if row["A"] == 0 else None))
            vb_cell = ws.cell(row=r, column=4, value=round(row["B"]) if row["B"] else (0 if row["B"] == 0 else None))
            va_cell.number_format = vb_cell.number_format = "#,##0"
            if row["is_total"]:
                for cell in (b_cell, c_cell, va_cell, vb_cell):
                    cell.font = BOLD
            d_cell = ws.cell(row=r, column=5, value=round(row["전년비"], 1) if row["전년비"] is not None else None)
            if row["전년비"] is not None:
                d_cell.number_format = '+0.0"%";-0.0"%"'
                _base_font = UP_FONT if row["전년비"] >= 0 else DOWN_FONT
                d_cell.font = Font(bold=True, color=_base_font.color) if row["is_total"] else _base_font
            r += 1
        for c, w in zip("ABCDE", [10, 10, 14, 14, 10]):
            ws.column_dimensions[c].width = w
        ws.freeze_panes = "A2"

    ws_c = wb.create_sheet("쿠폰 비용률")
    _write_header(ws_c, ["구분", label_a, label_b])
    _ca, _cb = result["coupon"]["A"], result["coupon"]["B"]
    ws_c.append(["쿠폰할인(일평균)", round(_ca["쿠폰할인"]), round(_cb["쿠폰할인"])])
    ws_c.append(["거래액(일평균, Total)", round(_ca["거래액"]), round(_cb["거래액"])])
    ws_c.append([
        "비용률",
        round(_ca["비용률"] / 100, 4) if _ca["비용률"] is not None else None,
        round(_cb["비용률"] / 100, 4) if _cb["비용률"] is not None else None,
    ])
    for c in ("B", "C"):
        ws_c[f"{c}2"].number_format = ws_c[f"{c}3"].number_format = "#,##0"
        ws_c[f"{c}4"].number_format = "0.00%"
        ws_c[f"{c}4"].font = BOLD
    ws_c["A4"].font = BOLD
    for c, w in zip("ABC", [22, 16, 16]):
        ws_c.column_dimensions[c].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================================================
# 월별 실적 추이 (전체 vs EP) — 1_전체실적.xlsx 기반 (ep_total_daily.csv)
# ============================================================
# 미디어커머스·브랜드광고는 규모가 작아서 표에서 뺐다 (데이터는 ep_total_daily.csv에 그대로 있음)
TREND_CHANNEL_ORDER = ["전체", "EP", "직접", "광고", "제휴", "PUSH"]
_TREND_FALLBACK_CHANNELS = ["직접", "광고", "제휴", "PUSH"]


def total_daily_with_channel_fallback(df_total, df_chall):
    """전체실적 원본(ep_total_daily)에 없는 (날짜, 채널) 거래액을 전체채널별실적(ep_channel_all)으로 채운다.
    1_전체실적.xlsx는 채널별 행이 올해(2026)분만 있어서 작년 직접/광고/제휴/PUSH는 거래액만 이쪽에서 가져오고
    트래픽은 비워둔다(원본에 없음). 원본이 있는 날짜는 절대 덮어쓰지 않는다."""
    d = df_total.copy()
    if df_chall is None or df_chall.empty or d.empty:
        return d
    ch = df_chall[df_chall["채널"].isin(_TREND_FALLBACK_CHANNELS)].copy()
    ch["날짜"] = pd.to_datetime(ch["날짜"])
    ch = ch.groupby(["날짜", "채널"], as_index=False)["거래액"].sum()
    have = set(zip(pd.to_datetime(d["날짜"]), d["채널"]))
    add = ch[[(a, b) not in have for a, b in zip(ch["날짜"], ch["채널"])]].copy()
    add = add[add["날짜"] <= pd.to_datetime(d["날짜"]).max()]
    if add.empty:
        return d
    add["트래픽"] = float("nan")
    return pd.concat([d, add[["날짜", "채널", "거래액", "트래픽"]]], ignore_index=True)


def compute_total_monthly_trend(df_total):
    """전사(전체)·EP·기타 채널 월별 일평균 거래액/트래픽/트래픽당 거래액 + 전년비.

    기준일 = 데이터 마지막 날짜. 진행 중인 달은 올해 1일~기준일, 작년은 같은 요일
    기준(364일 전) 동일 일수로 비교한다 (그 외 달은 달력 월 전체). 트래픽당 거래액은
    일평균의 비율이 아니라 합계/합계로 계산(비율 지표 단순평균 금지 원칙).
    원본에 없는 채널·값(예: 작년 채널별 트래픽)은 None으로 둔다."""
    d = df_total.copy()
    d["날짜"] = pd.to_datetime(d["날짜"])
    channels = [c for c in TREND_CHANNEL_ORDER if c in set(d["채널"])]
    ref = d["날짜"].max()
    cur_y, cur_m = ref.year, ref.month
    cur_days = pd.date_range(ref.replace(day=1), ref)
    prev_days = pd.DatetimeIndex([x - pd.Timedelta(days=364) for x in cur_days])

    def _agg(days):
        sub = d[d["날짜"].isin(days)]
        n = int(sub[sub["채널"] == "전체"]["날짜"].nunique())
        if n == 0:
            return None
        out = {"n": n}
        for ch in channels:
            s = sub[sub["채널"] == ch]
            g, t = s["거래액"].dropna(), s["트래픽"].dropna()
            out[ch] = {"gmv": float(g.sum()) if len(g) else None, "tr": float(t.sum()) if len(t) else None}
        return out

    def _fmt_rng(days):
        return f"{days.min().month}/{days.min().day}~{days.max().month}/{days.max().day}"

    years = {}
    for y in (cur_y - 1, cur_y):
        months = {}
        for m in range(1, 13):
            if y == cur_y and m > cur_m:
                months[m] = None
                continue
            if m == cur_m and y == cur_y:
                days, label = cur_days, _fmt_rng(cur_days)
            elif m == cur_m and y == cur_y - 1:
                days, label = prev_days, _fmt_rng(prev_days)
            else:
                days = pd.date_range(pd.Timestamp(y, m, 1), pd.Timestamp(y, m, 1) + pd.offsets.MonthEnd(0))
                label = "마감" if (y < cur_y or m < cur_m) else ""
            a = _agg(days)
            if a:
                a["label"] = label
            months[m] = a
        years[y] = months

    def _metrics(a):
        if not a:
            return None
        n = a["n"]
        gmv, tr, gpt = {}, {}, {}
        for ch in channels:
            g, t = a[ch]["gmv"], a[ch]["tr"]
            gmv[ch] = g / n if g is not None else None
            tr[ch] = t / n if t is not None else None
            gpt[ch] = g / t if (g is not None and t) else None
        return {"gmv": gmv, "tr": tr, "gpt": gpt, "label": a["label"]}

    table = {y: {m: _metrics(a) for m, a in months.items()} for y, months in years.items()}
    return {"ref": ref, "cur_year": cur_y, "cur_month": cur_m, "table": table, "channels": channels}


def _trend_blocks(result, all_channels=False):
    """(섹션, [(행 라벨, 값 키, 종류)]) — 화면/엑셀 공용 행 정의.
    값 키 = (지표, 채널) 또는 ("share", 분자키, 분모키). 기본은 기존 양식(전체/EP/EP비중),
    all_channels=True면 원본에 있는 모든 채널과 채널별 비중까지 나열한다."""
    if not all_channels:
        return [
            ("일평균\n거래액", [("전체", ("gmv", "전체"), "mm"), ("EP", ("gmv", "EP"), "mm"),
                            ("EP비중", ("share", ("gmv", "EP"), ("gmv", "전체")), "pct")]),
            ("일평균\n트래픽", [("전체", ("tr", "전체"), "int"), ("EP", ("tr", "EP"), "int"),
                            ("EP비중", ("share", ("tr", "EP"), ("tr", "전체")), "pct")]),
            ("트래픽당\n거래액", [("전체", ("gpt", "전체"), "int"), ("EP", ("gpt", "EP"), "int")]),
        ]
    chs = result["channels"]
    others = [c for c in chs if c != "전체"]
    return [
        ("일평균\n거래액", [(c, ("gmv", c), "mm") for c in chs]),
        ("거래액\n비중", [(c, ("share", ("gmv", c), ("gmv", "전체")), "pct1") for c in others]),
        ("일평균\n트래픽", [(c, ("tr", c), "int") for c in chs]),
        ("트래픽\n비중", [(c, ("share", ("tr", c), ("tr", "전체")), "pct1") for c in others]),
        ("트래픽당\n거래액", [(c, ("gpt", c), "int") for c in chs]),
    ]


def _trend_value(mt, key):
    if mt is None:
        return None
    if key[0] == "share":
        a, b = _trend_value(mt, key[1]), _trend_value(mt, key[2])
        return a / b if a is not None and b else None
    return mt[key[0]].get(key[1])


def _trend_fmt(v, kind):
    if v is None:
        return ""
    if kind == "mm":
        return f"{v / 1e6:,.1f}"
    if kind == "int":
        return f"{v:,.0f}"
    if kind == "pct":
        return f"{v * 100:.0f}%"
    if kind == "pct1":
        return f"{v * 100:.1f}%"
    return f"{v}"


def _trend_yoy(cur, prev):
    # 작년 값이 0 이하(취소가 더 많은 날 등)면 증감률이 의미가 없어서 비워 둔다
    if cur is None or prev is None or prev <= 0:
        return None
    return cur / prev - 1


def render_total_monthly_trend_html(result, all_channels=False):
    """템플릿(월별 실적 추이) 양식 그대로 HTML 표 3개(작년/올해/전년비)로 렌더링."""
    tbl, cur_m, cur_y = result["table"], result["cur_month"], result["cur_year"]
    blocks = _trend_blocks(result, all_channels)
    th = "padding:3px 5px;border:1px solid #cbd5e1;text-align:center;font-size:0.76rem;"
    td = "padding:3px 5px;border:1px solid #cbd5e1;text-align:right;font-size:0.78rem;"

    def _col_style(m, base):
        return base + ("background:#eff6ff;border-left:2px solid #2563eb;border-right:2px solid #2563eb;" if m == cur_m else "")

    def _head(y):
        cells = "".join(
            f"<th style='{_col_style(m, th)}background:#f8fafc;'>"
            f"<div style='font-size:0.62rem;color:#dc2626;font-weight:400;min-height:0.9rem;'>"
            f"{tbl[y][m]['label'] if tbl[y][m] else ''}</div>{m}월</th>"
            for m in range(1, 13)
        )
        return f"<tr><th colspan='2' style='{th}background:#f8fafc;'>구분</th>{cells}</tr>"

    def _rows(y, yoy):
        rows = [_head(y)]
        for sec, lines in blocks:
            if yoy:
                lines = [ln for ln in lines if not ln[2].startswith("pct")]
            for i, (lab, key, kind) in enumerate(lines):
                tds = ""
                for m in range(1, 13):
                    cell_style = _col_style(m, td) + ("font-weight:700;" if lab == "EP" else "")
                    if yoy:
                        r = _trend_yoy(_trend_value(tbl[cur_y][m], key), _trend_value(tbl[cur_y - 1][m], key))
                        if r is None:
                            txt = ""
                        elif r < 0:
                            txt, cell_style = f"△{abs(r) * 100:.0f}%", cell_style + "color:#dc2626;"
                        else:
                            txt = f"{r * 100:.0f}%"
                    else:
                        txt = _trend_fmt(_trend_value(tbl[y][m], key), kind)
                        if lab == "EP":
                            cell_style += "background:#fde047;" if (m == cur_m and y == cur_y) else "background:#fef9c3;"
                    tds += f"<td style='{cell_style}'>{txt}</td>"
                first = (f"<td rowspan='{len(lines)}' style='{th}white-space:pre-line;background:#fefce8;font-weight:600;'>{sec}</td>"
                         if i == 0 else "")
                rows.append(f"<tr>{first}<td style='{th}background:#fefce8;white-space:nowrap;'>{lab}</td>{tds}</tr>")
        return "".join(rows)

    def _table(title, body):
        return (f"<div style='font-weight:700;margin:14px 0 4px;'>{title}</div>"
                f"<div style='overflow-x:auto;'><table style='border-collapse:collapse;width:100%;'>{body}</table></div>")

    html = (_table(f"{cur_y - 1}년", _rows(cur_y - 1, False))
            + _table(f"{cur_y}년", _rows(cur_y, False))
            + _table("전년비", _rows(cur_y, True)))
    st.markdown(html, unsafe_allow_html=True)


def build_total_monthly_trend_excel(result, all_channels=False):
    """월별 실적 추이를 템플릿과 같은 배치(작년/올해/전년비 3블록)로 엑셀 저장."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    tbl, cur_m, cur_y = result["table"], result["cur_month"], result["cur_year"]
    blocks = _trend_blocks(result, all_channels)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "월별 실적 추이"
    thin = Side(style="thin", color="CBD5E1")
    blue = Side(style="medium", color="2563EB")
    f_head = PatternFill("solid", fgColor="F8FAFC")
    f_lab = PatternFill("solid", fgColor="FEFCE8")
    f_ep = PatternFill("solid", fgColor="FEF9C3")
    f_cur_ep = PatternFill("solid", fgColor="FDE047")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right = Alignment(horizontal="right", vertical="center")

    ws.cell(row=1, column=1, value="□ 월별 실적 추이").font = Font(bold=True, size=12)

    def _border(col):
        if col >= 3 and col - 2 == cur_m:
            return Border(left=blue, right=blue, top=thin, bottom=thin)
        return Border(left=thin, right=thin, top=thin, bottom=thin)

    def _header(y, row):
        ws.cell(row=row, column=1, value=f"{y}년").font = Font(bold=True)
        row += 1
        ws.cell(row=row, column=1, value="구분")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        for m in range(1, 13):
            mt = tbl[y][m]
            lab = mt["label"] if mt else ""
            ws.cell(row=row, column=2 + m, value=(f"{lab}\n{m}월" if lab else f"{m}월"))
        for col in range(1, 15):
            c = ws.cell(row=row, column=col)
            c.alignment, c.fill, c.border, c.font = center, f_head, _border(col), Font(bold=True)
        ws.row_dimensions[row].height = 30
        return row + 1

    def _body(y, row, yoy=False):
        for sec, lines in blocks:
            if yoy:
                lines = [ln for ln in lines if not ln[2].startswith("pct")]
            top = row
            for lab, key, kind in lines:
                ws.cell(row=row, column=2, value=lab)
                for col in (1, 2):
                    ws.cell(row=row, column=col).alignment = center
                    ws.cell(row=row, column=col).fill = f_lab
                    ws.cell(row=row, column=col).border = _border(col)
                for m in range(1, 13):
                    c = ws.cell(row=row, column=2 + m)
                    c.alignment, c.border = right, _border(2 + m)
                    bold, color = lab == "EP", None
                    if yoy:
                        r = _trend_yoy(_trend_value(tbl[cur_y][m], key), _trend_value(tbl[cur_y - 1][m], key))
                        if r is not None:
                            c.value = r
                            c.number_format = '0%;"△"0%'
                            color = "DC2626" if r < 0 else None
                    else:
                        v = _trend_value(tbl[y][m], key)
                        if v is not None:
                            c.value = v
                            c.number_format = {"mm": "#,##0", "int": "#,##0", "pct": "0%", "pct1": "0.0%"}[kind]
                        if lab == "EP":
                            c.fill = f_cur_ep if (m == cur_m and y == cur_y) else f_ep
                    c.font = Font(bold=bold, color=color)
                row += 1
            ws.cell(row=top, column=1, value=sec).font = Font(bold=True)
            if len(lines) > 1:
                ws.merge_cells(start_row=top, start_column=1, end_row=row - 1, end_column=1)
        return row

    row = 3
    for y in (cur_y - 1, cur_y):
        row = _body(y, _header(y, row)) + 1
    ws.cell(row=row, column=1, value="전년비").font = Font(bold=True)
    row = _body(cur_y, _header(cur_y, row + 1), yoy=True)

    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["B"].width = 14 if all_channels else 9
    for col in range(3, 15):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 11
    ws.cell(row=row + 1, column=1,
            value="※ 거래액 단위: 원(일평균) · 트래픽당 거래액 = 거래액 합계/트래픽 합계 · 진행 중인 달은 작년 동요일(364일 전) 동일 일수 기준").font = Font(color="6B7280", size=9)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================================================
# 일자별 비교 (기준일 포함 최근 2일) — Total/자사/정상/이월/입점 x 지표 5개
# ============================================================
_DAILY_CMP_METRICS = [
    # (표시 라벨, 분자 컬럼, 분모 컬럼, 종류)  종류: mm=백만원, int=정수, pct=%
    ("거래액 (백만)", "거래액", None, "mm"),
    ("트래픽", "트래픽", None, "int"),
    ("구매객수", "구매객수", None, "int"),
    ("CR", "구매객수", "트래픽", "pct"),
    ("객단가", "거래액", "구매객수", "int"),
]


def compute_daily_compare(df_traffic, ref_date=None, n_days=2, segment="전체"):
    """기준일 포함 최근 n_days일의 값 + 전일비 + 전년동요일비(364일 전).

    구분(Total/자사/정상/이월/입점)별로 날짜 단위 합산 후 비율 지표(CR/객단가)는
    합계/합계로 계산한다. 전일비는 기준일 vs 바로 전날, 전년동요일비는 기준일 vs 364일 전."""
    base = df_traffic[df_traffic["회원구분"] == segment] if "회원구분" in df_traffic.columns else df_traffic
    ref = pd.Timestamp(ref_date) if ref_date is not None else base["날짜"].max()
    dates = [ref - pd.Timedelta(days=i) for i in range(n_days - 1, -1, -1)]
    yoy_date = ref - pd.Timedelta(days=364)

    def _day_values(bpu_list):
        if bpu_list is None:
            sub = base[base["BPU"] == "Total"]
        else:
            sub = base[base["BPU"].isin(bpu_list)]
        return sub.groupby("날짜")[["거래액", "트래픽", "구매객수"]].sum()

    rows = []
    for label, num_col, den_col, kind in _DAILY_CMP_METRICS:
        for grp, bpu_list in FORECAST_BPU_ROWS.items():
            g = _day_values(bpu_list)

            def _val(d):
                if d not in g.index:
                    return None
                num = g.loc[d, num_col]
                if den_col is None:
                    return float(num)
                den = g.loc[d, den_col]
                if not den:
                    return None
                return float(num) / float(den) * (100 if kind == "pct" else 1)

            vals = [_val(d) for d in dates]
            cur, prev, yoy = vals[-1], (vals[-2] if len(vals) > 1 else None), _val(yoy_date)
            rows.append({
                "지표": label, "구분": grp, "kind": kind, "값": vals,
                "전일비": pct_delta_safe(cur, prev) if (cur is not None and prev) else None,
                "전년동요일비": pct_delta_safe(cur, yoy) if (cur is not None and yoy) else None,
            })
    return {"rows": rows, "dates": dates, "ref": ref, "yoy_date": yoy_date}


def _daily_fmt(v, kind):
    if v is None or pd.isna(v):
        return "-"
    if kind == "mm":
        return f"{v / 1e6:,.1f}"
    if kind == "pct":
        return f"{v:.1f}%"
    return f"{v:,.0f}"


def _daily_delta_html(v):
    if v is None or pd.isna(v):
        return "-"
    if v < 0:
        return f"<span style='color:#dc2626;font-weight:700;'>△{abs(v):.0f}%</span>"
    return f"<span style='color:#2563eb;font-weight:700;'>{v:.0f}%</span>"


def render_daily_compare_html(result):
    """보고서 양식(지표 묶음 x 구분 행, 날짜 열 + 전일비/전년동요일비) 그대로 HTML 렌더링."""
    th = "padding:4px 10px;border:1px solid #cbd5e1;text-align:center;font-size:0.82rem;background:#f1f5f9;"
    td = "padding:4px 10px;border:1px solid #e2e8f0;text-align:right;font-size:0.84rem;"
    head_dates = "".join(f"<th style='{th}'>{d.month}월 {d.day:02d}일</th>" for d in result["dates"])
    head = (f"<tr><th colspan='2' style='{th}'>구분</th>{head_dates}"
            f"<th style='{th}'>전일비</th><th style='{th}'>전년동요일비</th></tr>")
    body, by_metric = "", {}
    for r in result["rows"]:
        by_metric.setdefault(r["지표"], []).append(r)
    for metric, rs in by_metric.items():
        for i, r in enumerate(rs):
            first = (f"<td rowspan='{len(rs)}' style='{th}font-weight:700;background:#e5e7eb;'>{metric}</td>" if i == 0 else "")
            strong = "font-weight:700;" if r["구분"] in ("Total", "입점") else ""
            vals = "".join(f"<td style='{td}{strong}'>{_daily_fmt(v, r['kind'])}</td>" for v in r["값"])
            body += (f"<tr>{first}<td style='{th}{strong}'>{r['구분']}</td>{vals}"
                     f"<td style='{td}'>{_daily_delta_html(r['전일비'])}</td>"
                     f"<td style='{td}'>{_daily_delta_html(r['전년동요일비'])}</td></tr>")
    st.markdown(f"<div style='overflow-x:auto;'><table style='border-collapse:collapse;'>{head}{body}</table></div>",
                unsafe_allow_html=True)


def build_daily_compare_excel(result):
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "일자별"
    thin = Side(style="thin", color="CBD5E1")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    f_head = PatternFill("solid", fgColor="F1F5F9")
    f_metric = PatternFill("solid", fgColor="E5E7EB")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    hdr = ["구분", ""] + [f"{d.month}월 {d.day:02d}일" for d in result["dates"]] + ["전일비", "전년동요일비"]
    ws.append(hdr)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=2)
    for c in range(1, len(hdr) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font, cell.alignment, cell.border = f_head, Font(bold=True), center, box

    by_metric = {}
    for r in result["rows"]:
        by_metric.setdefault(r["지표"], []).append(r)
    row = 2
    n_dates = len(result["dates"])
    for metric, rs in by_metric.items():
        top = row
        for r in rs:
            ws.cell(row=row, column=2, value=r["구분"])
            for j, v in enumerate(r["값"]):
                cell = ws.cell(row=row, column=3 + j)
                if v is not None:
                    if r["kind"] == "pct":
                        cell.value, cell.number_format = v / 100, "0.0%"
                    else:
                        cell.value, cell.number_format = v, "#,##0"
            for j, key in enumerate(["전일비", "전년동요일비"]):
                cell = ws.cell(row=row, column=3 + n_dates + j)
                if r[key] is not None:
                    cell.value = r[key] / 100
                    cell.number_format = '0%;"△"0%'
                    cell.font = Font(bold=True, color="DC2626" if r[key] < 0 else "2563EB")
            bold = r["구분"] in ("Total", "입점")
            for c in range(2, len(hdr) + 1):
                cell = ws.cell(row=row, column=c)
                cell.border = box
                if bold and c < 3 + n_dates:
                    cell.font = Font(bold=True)
            ws.cell(row=row, column=2).alignment = center
            row += 1
        ws.cell(row=top, column=1, value=metric.replace("(백만)", "(원)")).font = Font(bold=True)
        ws.cell(row=top, column=1).fill = f_metric
        ws.cell(row=top, column=1).alignment = center
        ws.merge_cells(start_row=top, start_column=1, end_row=row - 1, end_column=1)
        for rr in range(top, row):
            ws.cell(row=rr, column=1).border = box

    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 9
    for c in range(3, len(hdr) + 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(c)].width = 14
    ws.cell(row=row + 1, column=1,
            value=f"※ 전일비 = {result['dates'][-1].strftime('%m/%d')} vs 전날 · 전년동요일비 = vs {result['yoy_date'].strftime('%Y-%m-%d')}(364일 전) · CR/객단가는 합계 기준 재계산").font = Font(color="6B7280", size=9)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================================================
# 카테고리별 일자별 비교 (정상/이월/입점 x 카테고리, 기준일 포함 최근 2일)
# ============================================================
_DAILY_CAT_GROUPS = {"정상": ["e-영업1"], "이월": ["e-영업2"], "입점": ["e-영업3", "e-영업4"]}


def compute_daily_category_compare(df_category, segment="전체", ff_exclude=False, ref_date=None, n_days=2, df_traffic=None):
    """정상(e-영업1)/이월(e-영업2)/입점(e-영업3+4) 그룹별 카테고리 거래액·트래픽의 최근 n_days일 값,
    전일비, 전년동요일비(364일 전). 각 그룹 맨 위는 TOTAL(카테고리='전체' 행).
    두 날짜 모두 값이 없거나 0인 카테고리는 숨긴다. 세그먼트/핏플랍 제외는 2번 페이지와 같은 규칙.

    TOTAL 행은 카테고리 단위 중복 집계를 피하려고 df_traffic(전체 실적, EP실적)의 값으로 대체한다
    (EP실적에는 브랜드가 없어서 핏플랍 제외 상태에서는 카테고리 원본의 전체 행을 그대로 쓴다)."""
    d = df_category
    if "회원구분" in d.columns:
        d = d[d["회원구분"] == segment]
    if ff_exclude:
        d = exclude_ff_brand(d)
    d = d[d["브랜드"] == "전체"]
    ref = pd.Timestamp(ref_date) if ref_date is not None else d["날짜"].max()
    dates = [ref - pd.Timedelta(days=i) for i in range(n_days - 1, -1, -1)]
    yoy_date = ref - pd.Timedelta(days=364)
    need = set(dates) | {yoy_date}

    out = {}
    for metric in ["거래액", "트래픽"]:
        blocks = []
        for grp, bpus in _DAILY_CAT_GROUPS.items():
            sub = d[d["BPU"].isin(bpus) & d["날짜"].isin(need)]
            piv = sub.groupby(["카테고리", "날짜"], observed=True)[metric].sum().unstack("날짜")
            piv = piv.reindex(columns=sorted(need))
            if df_traffic is not None and not ff_exclude:
                tt = df_traffic[df_traffic["BPU"].isin(bpus) & df_traffic["날짜"].isin(need)]
                if "회원구분" in tt.columns:
                    tt = tt[tt["회원구분"] == segment]
                if not tt.empty:
                    tot = tt.groupby("날짜")[metric].sum().astype("float64")
                    piv.loc["전체"] = [tot.get(x, float("nan")) for x in piv.columns]

            def _row(name):
                if name not in piv.index:
                    return None
                r = piv.loc[name]
                vals = [None if pd.isna(r.get(x)) else float(r.get(x)) for x in dates]
                yoy = None if pd.isna(r.get(yoy_date)) else float(r.get(yoy_date))
                cur, prev = vals[-1], (vals[-2] if len(vals) > 1 else None)
                return {
                    "카테고리": "TOTAL" if name == "전체" else name, "값": vals,
                    "전일비": pct_delta_safe(cur, prev) if (cur is not None and prev) else None,
                    "전년동요일비": pct_delta_safe(cur, yoy) if (cur is not None and yoy) else None,
                }

            rows = []
            total = _row("전체")
            if total:
                rows.append(total)
            for name in sorted(n for n in piv.index if n != "전체"):
                r = _row(name)
                if r and any(v for v in r["값"]):
                    rows.append(r)
            if rows:
                blocks.append({"group": grp, "rows": rows})
        out[metric] = blocks
    return {"metrics": out, "dates": dates, "ref": ref, "yoy_date": yoy_date}


def _daily_cat_fmt(v, metric):
    if v is None or pd.isna(v):
        return "-"
    return f"{v / 1e6:,.1f}" if metric == "거래액" else f"{v:,.0f}"


def _daily_cat_delta_html(v):
    if v is None or pd.isna(v):
        return "-"
    if v < 0:
        return f"<span style='color:#dc2626;font-weight:700;'>△{abs(v):,.0f}%</span>"
    return f"<span style='color:#2563eb;font-weight:700;'>{v:,.0f}%</span>"


def render_daily_category_compare_html(result, metric):
    th = "padding:3px 8px;border:1px solid #cbd5e1;text-align:center;font-size:0.8rem;background:#f1f5f9;"
    td = "padding:3px 8px;border:1px solid #e2e8f0;text-align:right;font-size:0.82rem;"
    heads = "".join(f"<th style='{th}'>{x.month}월 {x.day:02d}일</th>" for x in result["dates"])
    body = (f"<tr><th style='{th}'>구분</th><th style='{th}'>카테고리</th>{heads}"
            f"<th style='{th}'>전일비</th><th style='{th}'>전년동요일비</th></tr>")
    for blk in result["metrics"][metric]:
        for i, r in enumerate(blk["rows"]):
            first = (f"<td rowspan='{len(blk['rows'])}' style='{th}font-weight:700;background:#e5e7eb;'>{blk['group']}</td>"
                     if i == 0 else "")
            strong = "font-weight:700;background:#f3f4f6;" if r["카테고리"] == "TOTAL" else ""
            vals = "".join(f"<td style='{td}{strong}'>{_daily_cat_fmt(v, metric)}</td>" for v in r["값"])
            body += (f"<tr>{first}<td style='{th}{strong}'>{r['카테고리']}</td>{vals}"
                     f"<td style='{td}{strong}'>{_daily_cat_delta_html(r['전일비'])}</td>"
                     f"<td style='{td}{strong}'>{_daily_cat_delta_html(r['전년동요일비'])}</td></tr>")
    return f"<div style='overflow-x:auto;'><table style='border-collapse:collapse;width:100%;'>{body}</table></div>"


def build_daily_category_compare_excel(result):
    """거래액(왼쪽)·트래픽(오른쪽)을 한 시트에 나란히 — 보고서 양식과 같은 배치."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "카테고리별 일자"
    thin = Side(style="thin", color="CBD5E1")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    f_head = PatternFill("solid", fgColor="F1F5F9")
    f_grp = PatternFill("solid", fgColor="E5E7EB")
    center = Alignment(horizontal="center", vertical="center")
    n = len(result["dates"])
    width = 4 + n

    for k, metric in enumerate(["거래액", "트래픽"]):
        c0 = 1 + k * (width + 1)
        ws.cell(row=1, column=c0, value=metric + (" (원)" if metric == "거래액" else "")).font = Font(bold=True)
        hdr = ["구분", "카테고리"] + [f"{x.month}월 {x.day:02d}일" for x in result["dates"]] + ["전일비", "전년동요일비"]
        for j, h in enumerate(hdr):
            cell = ws.cell(row=2, column=c0 + j, value=h)
            cell.fill, cell.font, cell.alignment, cell.border = f_head, Font(bold=True), center, box
        row = 3
        for blk in result["metrics"][metric]:
            top = row
            for r in blk["rows"]:
                is_total = r["카테고리"] == "TOTAL"
                ws.cell(row=row, column=c0 + 1, value=r["카테고리"])
                for j, v in enumerate(r["값"]):
                    cell = ws.cell(row=row, column=c0 + 2 + j)
                    if v is not None:
                        cell.value = v
                        cell.number_format = "#,##0"
                for j, key in enumerate(["전일비", "전년동요일비"]):
                    cell = ws.cell(row=row, column=c0 + 2 + n + j)
                    if r[key] is not None:
                        cell.value = r[key] / 100
                        cell.number_format = '#,##0%;"△"#,##0%'
                        cell.font = Font(bold=True, color="DC2626" if r[key] < 0 else "2563EB")
                for j in range(1, width):
                    cell = ws.cell(row=row, column=c0 + j)
                    cell.border = box
                    if is_total:
                        cell.fill = PatternFill("solid", fgColor="F3F4F6")
                        if j < 2 + n:
                            cell.font = Font(bold=True)
                row += 1
            gc = ws.cell(row=top, column=c0, value=blk["group"])
            gc.font, gc.fill, gc.alignment = Font(bold=True), f_grp, center
            ws.merge_cells(start_row=top, start_column=c0, end_row=row - 1, end_column=c0)
            for rr in range(top, row):
                ws.cell(row=rr, column=c0).border = box
        ws.column_dimensions[openpyxl.utils.get_column_letter(c0)].width = 8
        ws.column_dimensions[openpyxl.utils.get_column_letter(c0 + 1)].width = 11
        for j in range(2, width):
            ws.column_dimensions[openpyxl.utils.get_column_letter(c0 + j)].width = 13
    ws.column_dimensions[openpyxl.utils.get_column_letter(width + 1)].width = 4

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================================================
# 행사 상세 실적 (전년동요일) — 구분 | BPU | 작년 | 올해 | 전년비 양식
# ============================================================
_EVENT_DETAIL_METRICS = [
    # (표시 라벨, 분자, 분모, 종류)  종류: int / mm(백만원) / pct
    ("트래픽", "트래픽", None, "int"),
    ("거래액\n(백만원)", "거래액", None, "mm"),
    ("구매객수", "구매객수", None, "int"),
    ("CR", "구매객수", "트래픽", "pct"),
    ("객단가", "거래액", "구매객수", "int"),
]
_EVENT_DETAIL_BPUS = [("전체", "Total"), ("e-영업1", "e-영업1"), ("e-영업2", "e-영업2"),
                      ("e-영업3", "e-영업3"), ("e-영업4", "e-영업4")]


def compute_event_detail(df_traffic, range_b, agg="sum", range_a=None, mode="진행일"):
    """올해 행사 기간(range_b)과 비교 기간(range_a, 보통 작년 같은 행사 기간)의 BPU별
    트래픽/거래액/구매객수/CR/객단가. range_a가 없으면 range_b의 동요일(364일 전)을 쓴다.

    올해 데이터가 아직 없는 날짜(진행 중인 행사)는 빼고, 비교 기간도 같은 일수(앞에서부터)만
    쓴다 — 일수가 같아야 합계 기준 전년비가 공정하다. CR/객단가는 합계/합계.
    agg: 'sum'(행사 기간 합계) / 'mean'(일평균) — 비율 지표는 영향 없음."""
    base = df_traffic[df_traffic["회원구분"] == "전체"] if "회원구분" in df_traffic.columns else df_traffic
    have = set(pd.to_datetime(base["날짜"].unique()))
    if range_a is not None:
        prev_days, cur_days = resolve_event_days(have, range_a, range_b, mode)
    else:
        cur_days = [d for d in pd.date_range(pd.Timestamp(range_b[0]), pd.Timestamp(range_b[1])) if d in have]
        prev_days = [d - pd.Timedelta(days=364) for d in cur_days]
    n = len(cur_days)

    def _sums(days, bpu):
        sub = base[(base["BPU"] == bpu) & (base["날짜"].isin(days))]
        # 로더가 float32로 캐스팅해서 읽으므로 합산은 float64로 해서 누적 오차를 줄인다
        return {c: float(sub[c].astype("float64").sum()) for c in ["트래픽", "거래액", "구매객수"]}

    rows = []
    cache = {}
    for label, bpu_key in _EVENT_DETAIL_BPUS:
        cache[bpu_key] = (_sums(prev_days, bpu_key), _sums(cur_days, bpu_key))
    for m_label, num, den, kind in _EVENT_DETAIL_METRICS:
        for label, bpu_key in _EVENT_DETAIL_BPUS:
            vals = []
            for s in cache[bpu_key]:
                if den is None:
                    v = s[num] / n if (agg == "mean" and n) else s[num]
                else:
                    v = s[num] / s[den] * (100 if kind == "pct" else 1) if s[den] else None
                vals.append(v)
            a, b = vals
            rows.append({"지표": m_label, "BPU": label, "kind": kind, "A": a, "B": b,
                         "전년비": ((b / a - 1) * 100 if (a and b is not None) else None)})
    return {
        "rows": rows, "n": n, "agg": agg,
        "cur": (cur_days[0], cur_days[-1]) if cur_days else None,
        "prev": (prev_days[0], prev_days[-1]) if prev_days else None,
        "n_prev": len(prev_days),
        "by_range": range_a is not None,
        "cur_days": cur_days, "prev_days": prev_days, "mode": mode,
    }


def _ev_fmt(v, kind):
    if v is None or pd.isna(v):
        return ""
    if kind == "mm":
        return f"{v / 1e6:,.1f}"
    if kind == "pct":
        return f"{v:.1f}%"
    return f"{v:,.0f}"


# 행사 기간 비교 하단 표(BPU 상세 / 카테고리별 / 상세 표 보기)가 모두 같은 모양이 되도록 공통 스타일을 한 곳에 둔다.
# 머리글 흰 배경, 구분 칸 연회색, 전체/소계 행 연파랑, 전년비 열은 노란 머리글 + 파란 테두리로 강조.
_EVT_TH = "padding:4px 6px;border:1px solid #9ca3af;text-align:center;font-size:0.78rem;font-weight:700;background:#fff;white-space:nowrap;"
_EVT_TD = "padding:4px 6px;border:1px solid #cbd5e1;text-align:right;font-size:0.8rem;white-space:nowrap;"
_EVT_GRP = "background:#f3f4f6;"
_EVT_TOTAL = "background:#dbeafe;font-weight:700;"
_EVT_YOY_TH = "background:#fde047;border-left:3px solid #1d4ed8;border-right:3px solid #1d4ed8;border-top:3px solid #1d4ed8;"
_EVT_YOY_TD = "border-left:3px solid #1d4ed8;border-right:3px solid #1d4ed8;"
_EVT_YOY_LAST = "border-bottom:3px solid #1d4ed8;"


def _ev_delta_html(v):
    if v is None or pd.isna(v):
        return ""
    if v < 0:
        return f"<span style='color:#dc2626;font-weight:700;'>△{abs(v):.1f}%</span>"
    return f"<span style='color:#2563eb;font-weight:700;'>{v:.1f}%</span>"


def render_event_detail_html(result, title, year_a, year_b):
    """보고서 양식(구분/BPU/작년/올해/전년비, 전년비 열 강조) 그대로 HTML 렌더링."""
    th, td, box = _EVT_TH, _EVT_TD, _EVT_YOY_TD
    head = (f"<tr><th style='{th}'>구분</th><th style='{th}'>BPU</th>"
            f"<th style='{th}'>{year_a % 100}년</th><th style='{th}'>{year_b % 100}년</th>"
            f"<th style='{th}{_EVT_YOY_TH}'>전년비</th></tr>")
    body, by_metric = "", {}
    for r in result["rows"]:
        by_metric.setdefault(r["지표"], []).append(r)
    total_metrics = len(by_metric)
    for mi, (metric, rs) in enumerate(by_metric.items()):
        for i, r in enumerate(rs):
            first = (f"<td rowspan='{len(rs)}' style='{th}{_EVT_GRP}white-space:pre-line;'>{metric}</td>"
                     if i == 0 else "")
            is_total = r["BPU"] == "전체"
            row_bg = _EVT_TOTAL if is_total else ""
            last = (mi == total_metrics - 1 and i == len(rs) - 1)
            body += (f"<tr>{first}<td style='{th}{row_bg}'>{r['BPU']}</td>"
                     f"<td style='{td}{row_bg}'>{_ev_fmt(r['A'], r['kind'])}</td>"
                     f"<td style='{td}{row_bg}'>{_ev_fmt(r['B'], r['kind'])}</td>"
                     f"<td style='{td}{row_bg}{box}{_EVT_YOY_LAST if last else ''}'>"
                     f"{_ev_delta_html(r['전년비'])}</td></tr>")
    pre = (
        "<tr><td colspan='2' style='border:none;'></td>"
        "<td style='border:none;text-align:center;font-size:0.78rem;color:#6b7280;padding:2px 4px;white-space:nowrap;'>"
        f"{'전년 행사기간' if result.get('by_range') else '전년동요일'}</td>"
        "<td colspan='2' style='border:none;'></td></tr>"
    )
    st.markdown(
        f"<div style='font-weight:700;margin:6px 0 2px;'>☐ {title}</div>"
        f"<div style='overflow-x:auto;'><table style='border-collapse:collapse;min-width:420px;max-width:640px;'>"
        f"{pre}{head}{body}</table></div>",
        unsafe_allow_html=True,
    )


def build_event_detail_excel(result, title, year_a, year_b):
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "행사 상세 실적"
    thin = Side(style="thin", color="9CA3AF")
    heavy = Side(style="thick", color="1D4ED8")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right = Alignment(horizontal="right", vertical="center")
    f_total = PatternFill("solid", fgColor="DBEAFE")
    f_metric = PatternFill("solid", fgColor="F3F4F6")
    f_yoy_head = PatternFill("solid", fgColor="FDE047")

    ws.cell(row=1, column=1, value=f"☐ {title}").font = Font(bold=True, size=12)
    ws.cell(row=2, column=3, value="전년 행사기간" if result.get("by_range") else "전년동요일").alignment = center
    for j, h in enumerate(["구분", "BPU", f"{year_a}년", f"{year_b}년", "전년비"]):
        c = ws.cell(row=3, column=1 + j, value=h)
        c.font, c.alignment = Font(bold=True), center
        c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws.cell(row=3, column=5).fill = f_yoy_head
    ws.cell(row=3, column=5).border = Border(left=heavy, right=heavy, top=heavy, bottom=thin)

    by_metric = {}
    for r in result["rows"]:
        by_metric.setdefault(r["지표"], []).append(r)
    row = 4
    last_row = 3 + len(result["rows"])
    for metric, rs in by_metric.items():
        top = row
        for r in rs:
            ws.cell(row=row, column=2, value=r["BPU"]).alignment = center
            for j, (key, col) in enumerate([("A", 3), ("B", 4)]):
                v = r[key]
                c = ws.cell(row=row, column=col)
                if v is not None:
                    if r["kind"] == "pct":
                        c.value, c.number_format = v / 100, "0.0%"
                    else:
                        # 거래액(mm)도 화면과 달리 원 단위 전체값 그대로 저장
                        c.value, c.number_format = v, "#,##0"
                c.alignment = right
            yc = ws.cell(row=row, column=5)
            if r["전년비"] is not None:
                yc.value = r["전년비"] / 100
                yc.number_format = '0.0%;"△"0.0%'
                yc.font = Font(bold=True, color="DC2626" if r["전년비"] < 0 else "2563EB")
            yc.alignment = right
            for col in range(2, 6):
                c = ws.cell(row=row, column=col)
                is_yoy = col == 5
                c.border = Border(
                    left=heavy if is_yoy else thin, right=heavy if is_yoy else thin,
                    top=thin, bottom=heavy if (is_yoy and row == last_row) else thin,
                )
                if r["BPU"] == "전체":
                    c.fill = f_total
                    if col < 5:
                        c.font = Font(bold=True)
            row += 1
        mc = ws.cell(row=top, column=1, value=metric.replace("(백만원)", "(원)"))
        mc.alignment, mc.font, mc.fill = center, Font(bold=True), f_metric
        ws.merge_cells(start_row=top, start_column=1, end_row=row - 1, end_column=1)
        for rr in range(top, row):
            ws.cell(row=rr, column=1).border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 11
    for col in "CDE":
        ws.column_dimensions[col].width = 15
    cur, prev = result["cur"], result["prev"]
    if cur and prev:
        ws.cell(row=row + 1, column=1,
                value=(f"※ {year_b}년 {cur[0].strftime('%m/%d')}~{cur[1].strftime('%m/%d')} vs {year_a}년 {'행사 기간' if result.get('by_range') else '동요일'} "
                       f"{prev[0].strftime('%m/%d')}~{prev[1].strftime('%m/%d')} ({result['n']}일) · "
                       f"{'일평균' if result['agg'] == 'mean' else '기간 합계'} · CR/객단가는 합계 기준 재계산")).font = Font(color="6B7280", size=9)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================================================
# 행사 카테고리별 상세 (정상/이월/입점[3BPU·4BPU] x 카테고리, 작년 vs 올해)
# ============================================================
_EVENT_CAT_SECTIONS = [
    # (구분, [(소계 행 라벨, BPU)])
    ("정상", [("전체", "e-영업1")]),
    ("이월", [("전체", "e-영업2")]),
    ("입점", [("3BPU", "e-영업3"), ("4BPU", "e-영업4")]),
]
_EVENT_CAT_METRICS = [
    # (표시 이름, 종류, 설명)  종류: mm=백만원, int=정수, pct=비율(%)
    ("거래액", "mm"), ("트래픽", "int"), ("구매객수", "int"), ("CR", "pct"), ("객단가", "int"),
]


def compute_event_category_detail(df_category, range_b, agg="sum", range_a=None, df_traffic=None, mode="진행일"):
    """행사 기간(올해 range_b vs 비교 range_a)의 정상/이월/입점(3BPU·4BPU) x 카테고리별
    거래액·트래픽·구매객수·CR·객단가. 올해 데이터가 있는 일수만큼만 비교 기간도 앞에서부터
    잘라 일수를 맞춘다. CR/객단가는 합계/합계로 재계산. 증감(diff)은 올해-작년(CR은 %p).

    카테고리 단위 값은 한 구매가 여러 카테고리에 걸치면 중복 집계되므로, 소계 행(전체/3BPU/4BPU)은
    df_traffic(전체 실적, EP실적)의 BPU 값으로 대체해 BPU 표와 맞춘다. 카테고리 행은 카테고리 원본."""
    d = df_category
    if "회원구분" in d.columns:
        d = d[d["회원구분"] == "전체"]
    d = d[d["브랜드"] == "전체"]
    have = set(pd.to_datetime(d["날짜"].unique()))
    if range_a is not None:
        prev_days, cur_days = resolve_event_days(have, range_a, range_b, mode)
    else:
        cur_days = [x for x in pd.date_range(pd.Timestamp(range_b[0]), pd.Timestamp(range_b[1])) if x in have]
        prev_days = [x - pd.Timedelta(days=364) for x in cur_days]
    n = len(cur_days)

    cols = ["거래액", "트래픽", "구매객수"]

    def _sums(days, bpu):
        s = d[(d["BPU"] == bpu) & d["날짜"].isin(days)]
        s = s[["카테고리"] + cols].astype({c: "float64" for c in cols})
        tbl = s.groupby("카테고리", observed=True)[cols].sum()
        if df_traffic is not None:
            tb = df_traffic[(df_traffic["BPU"] == bpu) & df_traffic["날짜"].isin(days)]
            if "회원구분" in tb.columns:
                tb = tb[tb["회원구분"] == "전체"]
            if not tb.empty:
                tbl.loc["전체", cols] = [float(tb[c].astype("float64").sum()) for c in cols]
        return tbl

    def _value(row, metric):
        if row is None:
            return None
        g, t, c = float(row["거래액"]), float(row["트래픽"]), float(row["구매객수"])
        div = n if (agg == "mean" and n) else 1
        if metric == "거래액":
            return g / div
        if metric == "트래픽":
            return t / div
        if metric == "구매객수":
            return c / div
        if metric == "CR":
            return c / t * 100 if t else None
        return g / c if c else None  # 객단가

    def _get(tbl, name):
        return tbl.loc[name] if name in tbl.index else None

    out = {}
    for metric, kind in _EVENT_CAT_METRICS:
        rows = []
        for grp, subs in _EVENT_CAT_SECTIONS:
            for sub_label, bpu in subs:
                ta, tb = _sums(prev_days, bpu), _sums(cur_days, bpu)
                names = ["전체"] + sorted(n_ for n_ in (set(ta.index) | set(tb.index)) if n_ != "전체")
                for name in names:
                    ra, rb = _get(ta, name), _get(tb, name)
                    if name != "전체":
                        if not ((ra is not None and ra.sum()) or (rb is not None and rb.sum())):
                            continue
                    a, b = _value(ra, metric), _value(rb, metric)
                    rows.append({
                        "구분": grp, "카테고리": sub_label if name == "전체" else name,
                        "is_total": name == "전체", "A": a, "B": b, "kind": kind,
                        "전년비": ((b / a - 1) * 100 if (a and b is not None) else None),
                        "diff": (b - a) if (a is not None and b is not None) else None,
                    })
        out[metric] = rows
    return {
        "metrics": out, "n": n, "agg": agg,
        "cur": (cur_days[0], cur_days[-1]) if cur_days else None,
        "prev": (prev_days[0], prev_days[-1]) if prev_days else None,
    }


def _evc_fmt(v, kind, diff=False):
    if v is None or pd.isna(v):
        return ""
    if kind == "mm":
        return f"{v / 1e6:,.1f}"
    if kind == "pct":
        return f"{v:.1f}%p" if diff else f"{v:.1f}%"
    return f"{v:,.0f}"


def render_event_category_table_html(result, metric, title, year_a, year_b):
    """한 지표의 카테고리별 표(구분/카테고리/작년/올해/전년비/증감)를 HTML 문자열로 반환."""
    rows = result["metrics"][metric]
    kind = dict(_EVENT_CAT_METRICS)[metric]
    th, td = _EVT_TH, _EVT_TD
    unit = " (백만원)" if kind == "mm" else ""
    head = (f"<tr><th style='{th}'>구분</th><th style='{th}'>카테고리</th>"
            f"<th style='{th}'>{year_a % 100}년</th><th style='{th}'>{year_b % 100}년</th>"
            f"<th style='{th}{_EVT_YOY_TH}'>전년비</th><th style='{th}color:#9ca3af;'>증감</th></tr>")
    span = {}
    for r in rows:
        span[r["구분"]] = span.get(r["구분"], 0) + 1
    seen, body = set(), ""
    for i, r in enumerate(rows):
        first = ""
        if r["구분"] not in seen:
            seen.add(r["구분"])
            first = f"<td rowspan='{span[r['구분']]}' style='{th}{_EVT_GRP}'>{r['구분']}</td>"
        bg = _EVT_TOTAL if r["is_total"] else ""
        yo_html = _ev_delta_html(r["전년비"])
        df_ = r["diff"]
        if df_ is None:
            df_html = ""
        else:
            col = "#16a34a" if df_ > 0 else ("#dc2626" if df_ < 0 else "#9ca3af")
            shown = df_ / 1e6 if kind == "mm" else df_
            txt = f"{shown:+,.1f}" if kind in ("mm", "pct") else f"{shown:+,.0f}"
            df_html = f"<span style='color:{col};font-size:0.74rem;font-weight:600;'>{txt}</span>"
        _last = _EVT_YOY_LAST if i == len(rows) - 1 else ""
        body += (f"<tr>{first}<td style='{th}{bg}'>{r['카테고리']}</td>"
                 f"<td style='{td}{bg}'>{_evc_fmt(r['A'], kind)}</td><td style='{td}{bg}'>{_evc_fmt(r['B'], kind)}</td>"
                 f"<td style='{td}{bg}{_EVT_YOY_TD}{_last}'>{yo_html}</td><td style='{td}'>{df_html}</td></tr>")
    # '전년 행사기간'은 전년(25년) 열 바로 위에 두고, 단위는 오른쪽 끝 위에 둔다
    pre = ("<tr>"
           "<td colspan='2' style='border:none;'></td>"
           "<td style='border:none;text-align:center;font-size:0.74rem;color:#6b7280;padding:2px 4px;white-space:nowrap;'>전년 행사기간</td>"
           "<td colspan='2' style='border:none;'></td>"
           f"<td style='border:none;text-align:right;font-size:0.72rem;color:#6b7280;padding:2px 0;white-space:nowrap;'>{unit.strip()}</td>"
           "</tr>")
    return (f"<div style='font-weight:700;margin:4px 0 2px;'>☐ {title}</div>"
            f"<div style='overflow-x:auto;'><table style='border-collapse:collapse;width:100%;'>{pre}{head}{body}</table></div>")


def add_event_category_sheet(xlsx_bytes, result, title_prefix, year_a, year_b):
    """기존 행사 상세 실적 엑셀(bytes)에 '카테고리별' 시트를 추가해서 새 bytes로 반환.
    5개 지표 표(거래액/트래픽/구매객수/CR/객단가)를 가로로 나란히 배치."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.create_sheet("카테고리별")
    thin = Side(style="thin", color="6B7280")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    f_total = PatternFill("solid", fgColor="E5E7EB")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right = Alignment(horizontal="right", vertical="center")
    width = 6

    for k, (metric, kind) in enumerate(_EVENT_CAT_METRICS):
        c0 = 1 + k * (width + 1)
        ws.cell(row=1, column=c0, value=f"☐ {title_prefix} 카테고리별 {metric}").font = Font(bold=True, size=12)
        ws.cell(row=2, column=c0 + 2, value="전년 행사기간").alignment = center
        if kind == "mm":
            ws.cell(row=2, column=c0 + 5, value="(원)").alignment = right
        for j, h in enumerate(["구분", "카테고리", f"{year_a % 100}년", f"{year_b % 100}년", "전년비", "증감"]):
            c = ws.cell(row=3, column=c0 + j, value=h)
            c.font, c.alignment, c.border = Font(bold=True, color="9CA3AF" if h == "증감" else None), center, box
        rows = result["metrics"][metric]
        row = 4
        top_by_grp = {}
        for r in rows:
            top_by_grp.setdefault(r["구분"], [row, row])[1] = row
            ws.cell(row=row, column=c0 + 1, value=r["카테고리"]).alignment = center
            for off, key in ((2, "A"), (3, "B")):
                v = r[key]
                c = ws.cell(row=row, column=c0 + off)
                if v is not None:
                    if kind == "pct":
                        c.value, c.number_format = v / 100, "0.0%"
                    else:
                        c.value, c.number_format = v, "#,##0"
                c.alignment = right
            yc = ws.cell(row=row, column=c0 + 4)
            if r["전년비"] is not None:
                yc.value = r["전년비"] / 100
                yc.number_format = '0%;"△"0%'
                if r["전년비"] < 0:
                    yc.font = Font(color="DC2626", bold=r["is_total"])
            yc.alignment = right
            dc = ws.cell(row=row, column=c0 + 5)
            if r["diff"] is not None:
                if kind == "pct":
                    dc.value, dc.number_format = r["diff"], '+0.0"%p";-0.0"%p";0.0"%p"'
                else:
                    dc.value, dc.number_format = r["diff"], "+#,##0;-#,##0;0"
                dc.font = Font(size=9, bold=True, color="16A34A" if r["diff"] > 0 else ("DC2626" if r["diff"] < 0 else "9CA3AF"))
            dc.alignment = right
            for j in range(1, width):
                cell = ws.cell(row=row, column=c0 + j)
                cell.border = box
                if r["is_total"] and j < 5:
                    cell.fill = f_total
                    if j >= 1:
                        _neg = j == 4 and r["전년비"] is not None and r["전년비"] < 0
                        cell.font = Font(bold=True, color="DC2626" if _neg else None)
            row += 1
        for grp, (t, b) in top_by_grp.items():
            g = ws.cell(row=t, column=c0, value=grp)
            g.alignment, g.font, g.fill = center, Font(bold=True), f_total
            if b > t:
                ws.merge_cells(start_row=t, start_column=c0, end_row=b, end_column=c0)
            for rr in range(t, b + 1):
                ws.cell(row=rr, column=c0).border = box
        ws.column_dimensions[openpyxl.utils.get_column_letter(c0)].width = 7
        ws.column_dimensions[openpyxl.utils.get_column_letter(c0 + 1)].width = 11
        for j in range(2, width):
            ws.column_dimensions[openpyxl.utils.get_column_letter(c0 + j)].width = 11
        ws.column_dimensions[openpyxl.utils.get_column_letter(c0 + width)].width = 3

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


LUXURY_CHANNEL_ORDER = ["EP", "직접", "광고", "제휴", "PUSH"]
LUXURY_AD_APP_KIND = "쇼검APP"  # 'EP + 쇼검 APP 합산'을 켰을 때만 생기는 구분 (apply_ep_ad_app)
LUXURY_KIND_OPTIONS = {
    "전체 (순금+실버 포함)": ["순금제외", "순금+실버", LUXURY_AD_APP_KIND],
    "순금+실버 제외": ["순금제외"],
    "순금+실버만": ["순금+실버"],
}


LUXURY_CUST_OPTIONS = ["전체", "신규", "기존"]
LUXURY_METRIC_OPTIONS = ["거래액", "주문고객수", "객단가"]


def luxury_has_segments(df_lux):
    """명품 raw에 신규/기존(당년신규여부)·주문고객수가 들어 있는지 (예전 형식 파일이면 False)."""
    return "고객구분" in df_lux.columns and df_lux["고객구분"].isin(["신규", "기존"]).any()


def luxury_daily_by_channel(df_lux, kinds, cust="전체", value="거래액"):
    """날짜 x 채널 표 (kinds에 든 구분들을 합산, 없는 날은 0).
    cust: 전체(신규+기존) / 신규 / 기존, value: 거래액 / 주문고객수.
    주문고객수 '합계' 열은 채널별 값을 더한 것이라 여러 채널로 산 고객은 중복될 수 있다."""
    sub = df_lux[df_lux["구분"].isin(kinds)]
    if cust != "전체" and "고객구분" in sub.columns:
        sub = sub[sub["고객구분"] == cust]
    if sub.empty or value not in sub.columns or sub[value].isna().all():
        return pd.DataFrame()
    pv = sub.pivot_table(index="날짜", columns="채널", values=value, aggfunc="sum").fillna(0)
    pv = pv.reindex(pd.date_range(pv.index.min(), pv.index.max()), fill_value=0)
    cols = [c for c in LUXURY_CHANNEL_ORDER if c in pv.columns] + [c for c in pv.columns if c not in LUXURY_CHANNEL_ORDER]
    pv = pv[cols]
    pv["합계"] = pv.sum(axis=1)
    return pv


def compute_luxury_channel_compare(daily, range_cur, range_prev, per_day=False, den=None):
    """채널별 올해/전년 기간 합계, 증감, 전년비(%), 비중. daily = luxury_daily_by_channel() 결과.
    합계 행은 마지막. 전년 값이 0 이하면 전년비는 None.
    den(분모 일자표)을 주면 비율 지표(예: 객단가 = 거래액/주문고객수)로 계산한다: 기간 합계끼리 나눔
    (일별 비율 평균 금지), 일평균/누적 구분 없음, 비중은 의미가 없어 None. 분모 0이면 값은 NaN."""
    if den is not None:
        _n = compute_luxury_channel_compare(daily, range_cur, range_prev, False)
        _d = {r["채널"]: r for r in compute_luxury_channel_compare(den, range_cur, range_prev, False)}
        out = []
        for r in _n:
            d = _d.get(r["채널"], {"올해": 0, "전년": 0})
            c = r["올해"] / d["올해"] if d["올해"] > 0 else float("nan")
            p = r["전년"] / d["전년"] if d["전년"] > 0 else float("nan")
            out.append({
                "채널": r["채널"], "올해": c, "전년": p, "증감": c - p,
                "전년비": ((c / p - 1) * 100) if (p == p and p > 0 and c == c) else None,
                "비중": None, "전년비중": None,
            })
        return out
    rows = []
    cur = daily.loc[range_cur[0]:range_cur[1]].sum()
    prev = daily.loc[range_prev[0]:range_prev[1]].sum()
    # 일평균이면 금액을 기간 일수로 나눈다(비중은 비율이라 그대로). 전년비도 일평균끼리 비교.
    dc = (range_cur[1] - range_cur[0]).days + 1
    dp = (range_prev[1] - range_prev[0]).days + 1
    cur_tot, prev_tot = cur.get("합계", 0), prev.get("합계", 0)
    if per_day:
        cur, prev = cur / dc, prev / dp
    for ch in list(daily.columns):
        c, p = float(cur.get(ch, 0)), float(prev.get(ch, 0))
        rows.append({
            "채널": ch, "올해": c, "전년": p, "증감": c - p,
            "전년비": ((c / p - 1) * 100) if p > 0 else None,
            "비중": (c / cur["합계"] * 100) if cur["합계"] else None,
            "전년비중": (p / prev["합계"] * 100) if prev["합계"] else None,
        })
    tot = [r for r in rows if r["채널"] == "합계"]
    return [r for r in rows if r["채널"] != "합계"] + tot


def shift_prev_year(d, basis="동요일"):
    """전년 비교 날짜. 동요일 = 364일 전(같은 요일), 동일 = 작년 같은 월/일(요일은 달라질 수 있음)."""
    d = pd.Timestamp(d)
    return d - pd.Timedelta(days=364) if basis == "동요일" else d - pd.DateOffset(years=1)


def compute_luxury_monthly_yoy(daily, year, last_date, per_day=False, basis="동요일", den=None):
    """월별 전년비. 화면에서 고른 비교 기준(basis)을 모든 달에 똑같이 쓴다:
    동요일 = 그 달 전체(진행 중이면 1일~last_date)를 364일 전과, 동일 = 작년 같은 월·일과 비교. 채널별 + 합계의 (올해, 전년, 전년비%) 반환: {월: {채널: (c, p, pct)}}
    den(분모 일자표)을 주면 비율 지표(객단가 등): 월 합계끼리 나눈 값으로 비교 (분모 0이면 NaN)."""
    if den is not None:
        _n = compute_luxury_monthly_yoy(daily, year, last_date, False, basis)
        _d = compute_luxury_monthly_yoy(den, year, last_date, False, basis)
        out = {}
        for m, v in _n.items():
            out[m] = {"_partial": v["_partial"]}
            for ch in [k for k in v if k != "_partial"]:
                nc, npv, _ = v[ch]
                dc, dpv, _ = _d[m].get(ch, (0, 0, None))
                c = nc / dc if dc > 0 else float("nan")
                p = npv / dpv if dpv > 0 else float("nan")
                out[m][ch] = (c, p, ((c / p - 1) * 100) if (p == p and p > 0 and c == c) else None)
        return out
    out = {}
    for m in range(1, 13):
        a = pd.Timestamp(year, m, 1)
        if a > last_date:
            break
        full_end = a + pd.offsets.MonthEnd(0)
        partial = full_end > last_date
        b = last_date if partial else full_end
        if partial or basis == "동요일":
            pa, pb = shift_prev_year(a, basis), shift_prev_year(b, basis)
        else:
            pa = pd.Timestamp(year - 1, m, 1)
            pb = pa + pd.offsets.MonthEnd(0)
        cur = daily.loc[a:b].sum()
        prev = daily.loc[pa:pb].sum()
        if per_day:
            cur, prev = cur / ((b - a).days + 1), prev / ((pb - pa).days + 1)
        out[m] = {
            ch: (float(cur.get(ch, 0)), float(prev.get(ch, 0)),
                 ((cur.get(ch, 0) / prev.get(ch, 0) - 1) * 100) if prev.get(ch, 0) > 0 else None)
            for ch in daily.columns
        }
        out[m]["_partial"] = partial
    return out


def channel_all_daily(df_ch, kinds=None, category="전체"):
    """전체채널별 raw(ep_channel_all) -> 날짜 x 채널 거래액 표(EP 먼저, 마지막에 합계).
    kinds: 정상/이월/입점 중 합칠 구분(None=전부), category: '전체'면 카테고리 전부 합산."""
    sub = df_ch
    if kinds:
        sub = sub[sub["구분"].isin(kinds)]
    if category != "전체":
        sub = sub[sub["카테고리"] == category]
    if sub.empty:
        return pd.DataFrame()
    pv = sub.pivot_table(index="날짜", columns="채널", values="거래액", aggfunc="sum").fillna(0)
    pv = pv.reindex(pd.date_range(df_ch["날짜"].min(), df_ch["날짜"].max()), fill_value=0)
    cols = [c for c in LUXURY_CHANNEL_ORDER if c in pv.columns] + [c for c in pv.columns if c not in LUXURY_CHANNEL_ORDER]
    pv = pv[cols]
    pv["합계"] = pv.sum(axis=1)
    return pv


def compute_channel_weekly_yoy(daily, last_date, n_weeks=20, per_day=False, basis="동요일"):
    """최근 n_weeks개 주(월~일)의 채널별 전년비. 진행 중인 주는 last_date까지만 쓰고 전년 동요일(364일 전)과
    같은 일수끼리 비교. 반환: [(주 시작일, {채널: (올해, 전년, 전년비%)}, 진행중여부)] (오래된 주 -> 최신 주)"""
    last_date = pd.Timestamp(last_date)
    cur_start = last_date - pd.Timedelta(days=last_date.weekday())
    out = []
    for k in range(n_weeks - 1, -1, -1):
        s = cur_start - pd.Timedelta(weeks=k)
        e = min(s + pd.Timedelta(days=6), last_date)
        ps, pe = shift_prev_year(s, basis), shift_prev_year(e, basis)
        if ps < daily.index.min():
            continue
        cur, prev = daily.loc[s:e].sum(), daily.loc[ps:pe].sum()
        if per_day:
            cur, prev = cur / ((e - s).days + 1), prev / ((pe - ps).days + 1)
        out.append((s, {
            ch: (float(cur.get(ch, 0)), float(prev.get(ch, 0)),
                 ((cur.get(ch, 0) / prev.get(ch, 0) - 1) * 100) if prev.get(ch, 0) > 0 else None)
            for ch in daily.columns
        }, e < s + pd.Timedelta(days=6)))
    return out


def generate_channel_page_insights(sum_rows, periods, unit_label, kind_label="전체", cat_label="전체", per_day=False):
    """14번(전체 채널별 전년비) 규칙 기반 인사이트. sum_rows = compute_luxury_channel_compare() 결과(선택 기간),
    periods = [(라벨, {채널: 전년비%})] (오래된 -> 최신). 숫자는 모두 이미 계산된 값을 조립만 한다."""
    rows = {r["채널"]: r for r in sum_rows}
    if "EP" not in rows or "합계" not in rows:
        return []
    ep, tot = rows["EP"], rows["합계"]
    others = [r for r in sum_rows if r["채널"] not in ("EP", "합계")]
    scope = f"{kind_label} · {cat_label}"
    sections = []

    def _d(v):
        return format_delta_html(v) if v is not None else "-"

    def _m(v, sign=False):
        # 일평균은 금액이 작아 소수 첫째 자리까지, 단위 라벨도 '일평균'을 붙인다
        dec = 1 if per_day else 0
        return f"{v / 1e6:{'+' if sign else ''},.{dec}f}"
    unit_txt = "백만원/일" if per_day else "백만원"

    # ① EP vs 전체 채널
    if ep["전년비"] is not None and tot["전년비"] is not None:
        gap = ep["전년비"] - tot["전년비"]
        ranked = sorted([r for r in sum_rows if r["채널"] != "합계" and r["전년비"] is not None], key=lambda r: -r["전년비"])
        rank = [r["채널"] for r in ranked].index("EP") + 1
        body = (
            f"[{scope}] EP {'일평균 ' if per_day else ''}거래액 {_m(ep['올해'])}{unit_txt}, 전년비 {_d(ep['전년비'])}. 전체 채널 합계({_d(tot['전년비'])})보다 "
            f"{abs(gap):.1f}%p {'높아요(EP가 더 잘 버티는 중).' if gap >= 0 else '낮아요(EP가 전체보다 더 빠지는 중).'} "
            f"채널 {len(ranked)}개 중 전년비 {rank}위예요."
        )
        if ep["비중"] is not None and ep["전년비중"] is not None:
            body += f" 전체 거래액에서 EP 비중은 {ep['전년비중']:.1f}% → {ep['비중']:.1f}%예요."
        sections.append({"title": "① EP는 전체 채널 대비 어떤가요?", "body": body})

    # ② 채널별 증감 기여
    movers = sorted([r for r in sum_rows if r["채널"] != "합계"], key=lambda r: r["증감"])
    down = [r for r in movers if r["증감"] < 0][:2]
    up = [r for r in reversed(movers) if r["증감"] > 0][:1]
    if down or up:
        parts = []
        if down:
            parts.append("가장 크게 빠진 채널은 " + ", ".join(f"{r['채널']} {_m(r['증감'], True)}{unit_txt}({_d(r['전년비'])})" for r in down))
        if up:
            parts.append("늘어난 채널은 " + ", ".join(f"{r['채널']} {_m(r['증감'], True)}{unit_txt}({_d(r['전년비'])})" for r in up))
        sections.append({
            "title": "② 어느 채널이 증감을 만들었나요?",
            "body": f"합계 {'일평균 ' if per_day else ''}증감 {_m(tot['증감'], True)}{unit_txt} 중 " + " · ".join(parts) + "예요.",
        })

    # ③ 전년비 흐름 (최근 4개 기간)
    recent = [(l, p) for l, p in periods if p.get("EP") is not None and p.get("합계") is not None][-4:]
    if len(recent) >= 2:
        seq = " → ".join(f"{l.replace('*', '')} {p['EP']:+.1f}%" for l, p in recent)
        gaps = [p["EP"] - p["합계"] for _, p in recent]
        trend = ""
        if all(recent[i][1]["EP"] > recent[i + 1][1]["EP"] for i in range(len(recent) - 1)):
            trend = f" EP 전년비가 {len(recent)}{'개월' if unit_label == '월' else '주'} 연속 낮아지고 있어요."
        elif all(recent[i][1]["EP"] < recent[i + 1][1]["EP"] for i in range(len(recent) - 1)):
            trend = f" EP 전년비가 {len(recent)}{'개월' if unit_label == '월' else '주'} 연속 개선되고 있어요."
        gap_txt = (
            f" 합계 대비 격차는 {gaps[0]:+.1f}%p → {gaps[-1]:+.1f}%p로 "
            f"{'벌어졌어요(EP가 상대적으로 약해짐).' if gaps[-1] < gaps[0] else '좁혀졌어요(EP가 상대적으로 나아짐).'}"
        )
        sections.append({"title": f"③ 최근 {len(recent)}{'개월' if unit_label == '월' else '주'} EP 전년비 흐름은?", "body": f"EP {seq}.{trend}{gap_txt}"})

    # ④ EP보다 더 약한/강한 채널
    weak = [r for r in others if r["전년비"] is not None and r["전년비"] < ep["전년비"] and r["비중"] and r["비중"] >= 3]
    strong = [r for r in others if r["전년비"] is not None and r["전년비"] > ep["전년비"] and r["비중"] and r["비중"] >= 3]
    small = [r["채널"] for r in others if r["비중"] is not None and r["비중"] < 3]
    if ep["전년비"] is not None and (weak or strong):
        parts = []
        if weak:
            parts.append("EP보다 더 빠지는 채널: " + ", ".join(f"{r['채널']} {_d(r['전년비'])}" for r in weak))
        if strong:
            parts.append("EP보다 나은 채널: " + ", ".join(f"{r['채널']} {_d(r['전년비'])}" for r in strong))
        note = f" ({', '.join(small)}는 비중 3% 미만이라 전년비 변동이 커서 제외했어요.)" if small else ""
        sections.append({"title": "④ EP와 비교한 다른 채널", "body": " / ".join(parts) + "." + note})
    return sections


def stable_range(state_key, picked, default):
    """date_input 범위 위젯은 시작일만 눌렀을 때(1개짜리 튜플) 값이 불완전한 채로 화면이 다시 그려진다.
    그때 기본값/전체기간으로 되돌아가면 그래프나 화면 높이가 확 바뀌어서 달력이 밀리고 두 번째 날짜 클릭이
    엉뚱한 곳에 들어갔다. 마지막으로 완성된 (시작, 끝)을 기억해 두었다가 불완전한 동안엔 그 값을 그대로 쓴다."""
    marker = f"{state_key}__ok"
    if isinstance(picked, (tuple, list)) and len(picked) == 2:
        st.session_state[marker] = (picked[0], picked[1])
        return (picked[0], picked[1])
    return st.session_state.get(marker, default)


# ============================================================
# 정상/이월/입점 (= e-영업1 / e-영업2 / e-영업3+4) 분석용
# ============================================================
KIND_BPU = {"정상": ["e-영업1"], "이월": ["e-영업2"], "입점": ["e-영업3", "e-영업4"]}
KIND_ORDER = ["정상", "이월", "입점"]


def compute_kind_category_gap(df_ch, range_cur, range_prev, min_base=1e6):
    """전체채널별실적(ep_channel_all) -> 구분(정상/이월/입점 + 합계) x 카테고리(+ 합계)별
    EP 전년비, 전사(전 채널) 전년비, 격차(EP - 전사, %p), EP 증감액.
    EP 전년 값이 min_base(원) 미만인 칸은 전년비를 비운다(작은 칸의 ±수백%가 색을 다 잡아먹지 않게)."""
    def _sum(df, r):
        return df[(df["날짜"] >= r[0]) & (df["날짜"] <= r[1])]

    cur, prev = _sum(df_ch, range_cur), _sum(df_ch, range_prev)
    rows = []
    kinds = KIND_ORDER + ["합계"]
    cats = sorted(set(cur["카테고리"]) | set(prev["카테고리"])) + ["합계"]
    for k in kinds:
        ck = cur if k == "합계" else cur[cur["구분"] == k]
        pk = prev if k == "합계" else prev[prev["구분"] == k]
        for cat in cats:
            cc = ck if cat == "합계" else ck[ck["카테고리"] == cat]
            pc = pk if cat == "합계" else pk[pk["카테고리"] == cat]
            ep_c, ep_p = float(cc.loc[cc["채널"] == "EP", "거래액"].sum()), float(pc.loc[pc["채널"] == "EP", "거래액"].sum())
            al_c, al_p = float(cc["거래액"].sum()), float(pc["거래액"].sum())
            if max(ep_c, ep_p) < min_base:
                continue
            ep_y = (ep_c / ep_p - 1) * 100 if ep_p >= min_base else None
            al_y = (al_c / al_p - 1) * 100 if al_p >= min_base else None
            rows.append({
                "구분": k, "카테고리": cat, "EP 올해": ep_c, "EP 전년": ep_p, "EP 증감": ep_c - ep_p,
                "EP 전년비": ep_y, "전사 전년비": al_y,
                "격차": (ep_y - al_y) if (ep_y is not None and al_y is not None) else None,
                "EP 점유율": ep_c / al_c * 100 if al_c > 0 else None,
                "EP 점유율 전년": ep_p / al_p * 100 if al_p > 0 else None,
            })
    return pd.DataFrame(rows)


def decompose_gmv_yoy(uv, cr, aov, gmv):
    """거래액 = 유입(UV) x 전환율(CR) x 객단가 의 전년비를 요인별 기여(%p)로 나눈다(로그 분해).
    각 인자는 (올해, 전년). 세 요인 기여의 합 = 거래액 전년비(%). 값이 없거나 0 이하면 None."""
    import math
    try:
        lx = {k: math.log(v[0] / v[1]) for k, v in (("유입(UV)", uv), ("전환율(CR)", cr), ("객단가", aov))}
        g = (gmv[0] / gmv[1] - 1) * 100
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    tot = sum(lx.values())
    if tot == 0:
        return {"거래액 전년비": g, **{k: 0.0 for k in lx}}
    return {"거래액 전년비": g, **{k: v / tot * g for k, v in lx.items()}}


# ---------------------------------------------------------------------------
# 주간 모니터링 지표 (11. 주간보고용) — 12월 액션 점검용 고정 지표
#   ① 구분별 EP 점유율 (EP 거래액 / 전 채널 거래액, 전체채널별실적)
#   ② 회원·비회원 유입 분해 (EP실적: 비회원 = 전체 - 회원, 2025 원본엔 비회원 행이 없어서)
#   ③ 전시 상품당 유입 (EP실적 UV / EP채널 Data.xlsx 전시상품수, 둘 다 있는 날짜만)
#      EP채널 UV는 11/19부터 EP실적 UV와의 차이가 약 4% -> 10%로 벌어져서 분자는 EP실적을 쓴다(2026-12-03).
#   ④ 신규 전환율 (EP실적: 신규 구매객수 / 신규 UV)
# 주별 값은 sum/sum(일평균 지표는 합계 / 일수), 전년비는 그 주에 실제 있는 날짜의 364일 전(동요일)과 비교.
# ---------------------------------------------------------------------------
MONITOR_KINDS = ["전체"] + KIND_ORDER
MONITOR_PCT_METRICS = ("EP 점유율", "비회원 비중", "신규 전환율")
MONITOR_METRICS = [
    # (지표, 단위, 비율지표 여부(전년비를 %p 차이로), 설명)
    ("EP 점유율", "%", True, "EP 거래액 ÷ 전 채널 거래액"),
    ("회원 UV", "명/일", False, "일평균"),
    ("비회원 UV", "명/일", False, "일평균 · 전체 UV − 회원 UV"),
    ("비회원 비중", "%", True, "비회원 UV ÷ 전체 UV · 오르면 유입 질 하락 신호"),
    ("전시 상품당 유입", "UV/상품", False, "EP실적 UV ÷ EP채널 전시상품수"),
    ("전시상품수", "개/일", False, "일평균 · EP채널 데이터"),
    ("신규 전환율", "%", True, "신규 구매객수 ÷ 신규 UV"),
]


def _monitor_daily_parts(df_traffic, df_ep, df_ch):
    """지표 -> 구분 -> 날짜 인덱스 DataFrame(n, d). 주별 값 = n 합계 / d 합계."""
    out = {m[0]: {} for m in MONITOR_METRICS}
    kind_bpu = {"전체": ["Total"], **KIND_BPU}

    if df_traffic is not None and not df_traffic.empty:
        t = df_traffic.pivot_table(index=["날짜", "BPU"], columns="회원구분",
                                   values=["트래픽", "구매객수"], aggfunc="sum", observed=True)
        for k, bpus in kind_bpu.items():
            sub = t[t.index.get_level_values("BPU").isin(bpus)].groupby(level="날짜").sum(min_count=1)
            if sub.empty or ("트래픽", "전체") not in sub.columns:
                continue
            uv_all = sub[("트래픽", "전체")]
            one = pd.Series(1.0, index=sub.index)
            if ("트래픽", "회원") in sub.columns:
                uv_mem = sub[("트래픽", "회원")]
                out["회원 UV"][k] = pd.DataFrame({"n": uv_mem, "d": one})
                out["비회원 UV"][k] = pd.DataFrame({"n": uv_all - uv_mem, "d": one})
                out["비회원 비중"][k] = pd.DataFrame({"n": (uv_all - uv_mem) * 100, "d": uv_all})
            if ("트래픽", "신규") in sub.columns and ("구매객수", "신규") in sub.columns:
                out["신규 전환율"][k] = pd.DataFrame({"n": sub[("구매객수", "신규")] * 100, "d": sub[("트래픽", "신규")]})

    if df_ep is not None and not df_ep.empty and "평균 EP 전시 상품수" in df_ep.columns:
        e = df_ep[(df_ep["원부매칭여부"] == "Total") & (df_ep["최저가여부"] == "Total")]
        for k, bpus in kind_bpu.items():
            sub = e[e["BPU"].isin(bpus)].groupby("날짜", observed=True)[["평균 EP 전시 상품수"]].sum(min_count=1)
            if sub.empty:
                continue
            out["전시상품수"][k] = pd.DataFrame({"n": sub["평균 EP 전시 상품수"], "d": 1.0}, index=sub.index)
            # 유입은 EP실적 UV(회원구분 전체), 상품수는 EP채널 — 두 원본에 모두 있는 날짜만 남는다(dropna)
            if df_traffic is not None and not df_traffic.empty:
                tk = df_traffic[(df_traffic["회원구분"] == "전체") & df_traffic["BPU"].isin(bpus)]
                uv = tk.groupby("날짜")["트래픽"].sum(min_count=1).astype(float)
                out["전시 상품당 유입"][k] = pd.DataFrame({"n": uv, "d": sub["평균 EP 전시 상품수"]})

    if df_ch is not None and not df_ch.empty:
        for k in MONITOR_KINDS:
            sub = df_ch if k == "전체" else df_ch[df_ch["구분"] == k]
            al = sub.groupby("날짜")["거래액"].sum()
            ep = sub[sub["채널"] == "EP"].groupby("날짜")["거래액"].sum().reindex(al.index).fillna(0)
            out["EP 점유율"][k] = pd.DataFrame({"n": ep * 100, "d": al})

    for m in out:
        for k in out[m]:
            out[m][k] = out[m][k].dropna().sort_index()
    return out


def compute_weekly_monitor(df_traffic, df_ep, df_ch, last_date=None, n_weeks=5):
    """최근 n_weeks주(월~일) 주별 값 + 주별 전년(동요일) 값 + 전년비.
    반환: {"weeks": [(월요일, 표시끝날짜)], "rows": [...], "last": {출처: 마지막 날짜}}
    rows 항목: 지표, 구분, 단위, 설명, is_ratio, 값[], 전년[], 전년비[] (비율지표는 %p 차이, 나머지는 %)"""
    parts = _monitor_daily_parts(df_traffic, df_ep, df_ch)
    if last_date is None:
        last_date = df_traffic["날짜"].max()
    last_date = pd.Timestamp(last_date)
    ref_mon = last_date - pd.Timedelta(days=last_date.weekday())
    starts = [ref_mon - pd.Timedelta(weeks=w) for w in range(n_weeks - 1, -1, -1)]
    weeks = [(s, min(s + pd.Timedelta(days=6), last_date)) for s in starts]
    sh = pd.Timedelta(days=364)

    def _val(df, days):
        x = df.reindex(days).dropna()
        return (x["n"].sum() / x["d"].sum()) if (not x.empty and x["d"].sum()) else None

    rows = []
    for name, unit, is_ratio, desc in MONITOR_METRICS:
        for k in MONITOR_KINDS:
            df = parts[name].get(k)
            if df is None or df.empty:
                continue
            vals, prevs, yoys = [], [], []
            for s, e in weeks:
                # 그 주에 '실제로 있는 날짜'만 — 부분주/출처별 마지막 날짜가 달라도 전년과 같은 일수로 비교
                days = df.index[(df.index >= s) & (df.index <= e)]
                cur = _val(df, days)
                prv = _val(df, days - sh) if len(days) else None
                vals.append(cur)
                prevs.append(prv)
                if cur is None or prv is None:
                    yoys.append(None)
                elif is_ratio:
                    yoys.append(cur - prv)
                else:
                    yoys.append(pct_delta_safe(cur, prv))
            rows.append({"지표": name, "구분": k, "단위": unit, "설명": desc, "is_ratio": is_ratio,
                         "값": vals, "전년": prevs, "전년비": yoys})
    last = {}
    if df_traffic is not None and not df_traffic.empty:
        last["EP실적"] = df_traffic["날짜"].max()
    if df_ch is not None and not df_ch.empty:
        last["전체채널별실적"] = df_ch["날짜"].max()
    if df_ep is not None and not df_ep.empty:
        last["EP채널(Data.xlsx)"] = df_ep["날짜"].max()
    return {"weeks": weeks, "rows": rows, "last": last}


def _monitor_fmt(v, name):
    if v is None or pd.isna(v):
        return "-"
    if name == "전시 상품당 유입":
        return f"{v:.4f}"
    if name in MONITOR_PCT_METRICS:
        return f"{v:.1f}%"
    return f"{v:,.0f}"


def _monitor_delta_html(v, is_ratio):
    if v is None or pd.isna(v):
        return "<span class='delta neutral'>-</span>"
    u = "%p" if is_ratio else "%"
    if v > 0:
        return f"<span class='delta up'>{v:.1f}{u}</span>"
    if v < 0:
        return f"<span class='delta down'>△ {abs(v):.1f}{u}</span>"
    return f"<span class='delta neutral'>0.0{u}</span>"


def render_weekly_monitor_html(result):
    weeks = result["weeks"]
    head = "".join(
        f"<th>{week_start_label(s)}<br><span style='font-weight:400;font-size:0.72rem;color:#9ca3af;'>"
        f"{s.month}/{s.day}~{e.month}/{e.day}</span></th>" for s, e in weeks)
    body, cur = "", None
    ncol = 1 + len(weeks)
    for r in result["rows"]:
        if r["지표"] != cur:
            cur = r["지표"]
            body += (f"<tr><td colspan='{ncol}' style='background:#eef2ff;font-weight:700;text-align:left;'>{cur}"
                     f" <span style='font-weight:400;font-size:0.75rem;color:#6b7280;'>({r['단위']} · {r['설명']})</span></td></tr>")
        cells = "".join(
            f"<td style='text-align:right;'>{_monitor_fmt(v, cur)}<br>"
            f"<span style='font-size:0.75rem;'>{_monitor_delta_html(y, r['is_ratio'])}</span>"
            f"<span style='font-size:0.72rem;color:#9ca3af;'> ({_monitor_fmt(p, cur)})</span></td>"
            for v, p, y in zip(r["값"], r["전년"], r["전년비"]))
        body += f"<tr><td class='m'>{r['구분']}</td>{cells}</tr>"
    return ("<div style='overflow-x:auto;'><table class='summary-table'>"
            f"<thead><tr><th>구분</th>{head}</tr></thead><tbody>{body}</tbody></table></div>")


def build_weekly_monitor_excel(result):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "주간모니터링"
    weeks = result["weeks"]
    h1 = ["지표", "구분"]
    for s, e in weeks:
        h1 += [f"{week_start_label(s)} ({s.month}/{s.day}~{e.month}/{e.day})", "", ""]
    h2 = ["", ""] + ["올해", "전년(동요일)", "전년비"] * len(weeks)
    ws.append(h1)
    ws.append(h2)
    fill = PatternFill("solid", fgColor="D9D9D9")
    for rr in (1, 2):
        for c in range(1, len(h1) + 1):
            ws.cell(row=rr, column=c).fill = fill
            ws.cell(row=rr, column=c).font = Font(bold=True)
            ws.cell(row=rr, column=c).alignment = Alignment(horizontal="center")
    for i in range(len(weeks)):
        ws.merge_cells(start_row=1, start_column=3 + i * 3, end_row=1, end_column=5 + i * 3)
    up, down = Font(color="16A34A"), Font(color="DC2626")

    def _conv(x, pct):
        if x is None or pd.isna(x):
            return None
        return x / 100 if pct else x

    for r in result["rows"]:
        name = r["지표"]
        pct = name in MONITOR_PCT_METRICS
        line = [f"{name} ({r['단위']})", r["구분"]]
        for v, p, y in zip(r["값"], r["전년"], r["전년비"]):
            # 비율지표 전년비는 %p 숫자 그대로, 나머지는 % 서식용 소수
            yv = None if y is None else (round(y, 2) if r["is_ratio"] else y / 100)
            line += [_conv(v, pct), _conv(p, pct), yv]
        ws.append(line)
        rr = ws.max_row
        vfmt = "0.0%" if pct else ("0.0000" if name == "전시 상품당 유입" else "#,##0")
        for i in range(len(weeks)):
            c0 = 3 + i * 3
            ws.cell(row=rr, column=c0).number_format = vfmt
            ws.cell(row=rr, column=c0 + 1).number_format = vfmt
            dc = ws.cell(row=rr, column=c0 + 2)
            dc.number_format = '+0.0"%p";-0.0"%p"' if r["is_ratio"] else "+0.0%;-0.0%"
            y = r["전년비"][i]
            if y is not None:
                dc.font = up if y >= 0 else down
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 8
    for c in range(3, len(h1) + 1):
        ws.column_dimensions[get_column_letter(c)].width = 12
    ws.freeze_panes = "C3"
    ws2 = wb.create_sheet("데이터 기준")
    ws2.append(["출처", "마지막 날짜"])
    for k, v in result["last"].items():
        ws2.append([k, pd.Timestamp(v).strftime("%Y-%m-%d")])
    ws2.append([])
    ws2.append(["※ 전년비: 그 주에 실제 데이터가 있는 날짜의 364일 전(동요일)과 비교. 비율 지표(점유율·비중·전환율)는 %p 차이."])
    ws2.append(["※ 비회원 UV = 전체 UV − 회원 UV (2025 원본엔 비회원 행이 없어서). 점유율은 전체채널별실적의 정상/이월/입점 구분 기준."])
    ws2.append(["※ 전시 상품당 유입 = EP실적 UV ÷ EP채널(Data.xlsx) 전시상품수, 두 원본에 모두 있는 날짜만."])
    ws2.column_dimensions["A"].width = 22
    ws2.column_dimensions["B"].width = 14
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
