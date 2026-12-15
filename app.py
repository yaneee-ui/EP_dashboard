"""EP 실적 현황 대시보드

위: EP 실적 (트래픽/거래액/구매객수/CR/객단가) — EP실적 데이터
아래: EP 채널 지표 (원부매칭율/최저가율 등) — 기존 EP 데이터, 원부매칭/최저가 필터 적용
"""
import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import datetime as _dt
import io

from data_loader import (
    load_data, load_traffic_data, load_category_data, load_product_data, load_brand_names,
    load_coupon_daily, build_coupon_monthly, build_coupon_monthly_detail, load_total_daily, load_total_daily_seg, load_luxury_channel, load_channel_all, load_ad_app_cat,
)
from ai_insights import (
    render_metric_insight, generate_ranking_insights, render_ranking_insight_box,
)
from sidebar import render_sidebar, render_sidebar_data_status
from home_page import render_home, EP_YEARLY_GMV_TARGET
from filters import filter_by_combo
from kpi import render_kpi_cards
from charts import main_trend_data
from comparison_table import render_summary_table_html
from utils import (
    COL_DATE, COL_BPU, COL_MATCH, COL_LOWEST, METRIC_COLS, UNIT_CONFIG,
    resample_series, make_period_label, compute_kpi_deltas, week_of_month, raw_cutoff_date, monthly_weekday_yoy_list,
    effective_month_of_week,
    format_value, format_delta_html, format_delta_text, pct_delta_safe,
)
from utils import _match_mean, _partial_last_period
from utils import metric_kpi_stats, metric_period_series, week_start_label
from styles import CUSTOM_CSS
from insight_card import render_insight_card
from dashboard_helpers import (
    _ref_str, coupon_weekday_yoy, coupon_month_yoy, coupon_prev_same_days, render_prior_year_note, NAVER_API_STOP, NAVER_API_NOTE, _status_entry, BPU_GROUPS, _reset_date_range, follow_latest_range,
    render_week_range_filter, aggregate_traffic, FF_BRAND_CODE, exclude_ff_brand,
    exclude_ff_from_traffic, _weekly_of_year, _week_labels_for_year, _correct_partial_week_yoy,
    aggregate_ep, build_weekly_report_excel, build_forecast_excel, render_excel_download,
    KIND_BPU, KIND_ORDER, render_data_basis_notes, apply_ep_ad_app, AD_APP_BADGE, EP_AD_APP_START, compute_weekly_monitor, render_weekly_monitor_html, build_weekly_monitor_excel, compute_kind_category_gap, decompose_gmv_yoy,
    LUXURY_KIND_OPTIONS, LUXURY_CUST_OPTIONS, LUXURY_METRIC_OPTIONS, luxury_has_segments, luxury_daily_by_channel, compute_luxury_channel_compare, compute_luxury_monthly_yoy,
    channel_all_daily, compute_channel_weekly_yoy, generate_channel_page_insights, stable_range, shift_prev_year,
    _truncate_by_range, compute_bpu_comparison_rows, render_bpu_comparison_table, compute_category_yoy_rows,
    DASHBOARD_EVENTS, metric_events_for, period_notes_for, render_line_chart, render_category_compare_chart, FORECAST_BPU_ROWS, compute_monthly_forecast_series,
    build_forecast_table, _DIGIT_HAS_BATCHIM, _has_batchim, _emphasize,
    _josa_ga, _josa_eun, generate_rule_based_insights, generate_category_page_insights, generate_forecast_report_insight,
    compute_next_month_target, render_next_month_target_table, build_next_month_target_excel,
    compute_total_monthly_trend, render_total_monthly_trend_html, build_total_monthly_trend_excel,
    total_daily_with_channel_fallback, render_category_movers, summary_compare_ranges, category_gmv_rows,
    compute_daily_compare, render_daily_compare_html, build_daily_compare_excel,
    compute_daily_category_compare, render_daily_category_compare_html, build_daily_category_compare_excel,
    render_monthly_comparison_table, render_insight_panel, render_donut_chart,
    render_conversion_funnel, render_conversion_funnel_row, compute_official_total,
    render_revenue_ranking, render_top_products,
    load_event_calendar, compute_event_comparison, render_event_comparison_tables,
    render_event_comparison_summary, build_event_comparison_excel,
    compute_event_detail, render_event_detail_html, build_event_detail_excel,
    resolve_event_days, describe_event_pairs,
    compute_event_category_detail, render_event_category_table_html, add_event_category_sheet,
)



# ============================================================
# 인사이트 카드: 좌측 자동요약(API 미사용) + 우측 AI·메모(GitHub 저장)
# ============================================================

st.set_page_config(page_title="EP 실적 현황 대시보드", layout="wide", page_icon="👨‍💻")
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

# --- 사이드바 ---
side = render_sidebar()

# --- 데이터 로드 ---
df_ep = load_data()           # 기존 EP 데이터 (원부매칭율 등)
df_traffic = load_traffic_data()  # EP실적 데이터 (트래픽/거래액 등)
df_category = load_category_data()  # 카테고리/브랜드별 실적 데이터
df_product = load_product_data()  # 상품(SKU)별 거래액 데이터 (카테고리별 상위 상품 랭킹용)
df_total_daily = load_total_daily()  # 전사 vs EP 일자별 트래픽/거래액 (월별 실적 추이용)
df_total_daily_seg = load_total_daily_seg()  # 위와 같은 원본의 신규/기존/비회원/회원 구분 (주간보고용 월별 실적 추이 세그먼트용)
df_chall = load_channel_all()  # 전체 채널 x 카테고리 x 정상/이월/입점 일자별 거래액 (14번 화면 전용)
df_lux = load_luxury_channel()  # 명품 유입채널별 일자별 거래액 (13번 화면 전용)
df_coupon_daily = load_coupon_daily()  # 쿠폰명별 일자별 상세 할인 데이터 (BPU: e-영업1~4)
df_coupon = build_coupon_monthly(df_coupon_daily)  # 월별 BPU 집계(Total/자사/입점/e-영업1~4) - daily에서 파생
df_coupon_detail = build_coupon_monthly_detail(df_coupon_daily)  # 월별 쿠폰명별 상세 - daily에서 파생
BRAND_NAMES = load_brand_names()  # 브랜드 코드 -> 한글 브랜드명


def brand_label(code):
    """브랜드 코드를 '코드 (브랜드명)' 형태로 표시. '전체'는 그대로."""
    if code == "전체" or code not in BRAND_NAMES:
        return code
    return f"{code} ({BRAND_NAMES[code]})"


BRAND_LABELS = {code: brand_label(code) for code in BRAND_NAMES}  # 랭킹 차트용 "코드 (이름)" 매핑

# --- EP + 쇼핑검색광고 APP 합산 보기 (사이드바 '보기 기준' 버튼) ---
df_ad_cat = load_ad_app_cat()
_ad_app_last = df_ad_cat["날짜"].max() if not df_ad_cat.empty else None
_raw_frames = {
    "traffic": df_traffic, "category": df_category, "total_daily": df_total_daily,
    "total_daily_seg": df_total_daily_seg, "chall": df_chall, "lux": df_lux,
}  # 합산 전 원본 (홈 화면의 데이터 품질 점검은 항상 이걸로)
_ad_on = False  # 실제로 합산된 상태인지 (버튼이 켜져 있고 쇼검 APP 데이터가 있을 때)
if side["ep_ad_app"]:
    if df_ad_cat.empty:
        st.sidebar.warning("쇼검 APP 데이터(ep_ad_app_cat.csv)가 없어서 합산하지 못했어요.")
    else:
        _adj = apply_ep_ad_app(_raw_frames, df_ad_cat)
        df_traffic, df_category, df_total_daily = _adj["traffic"], _adj["category"], _adj["total_daily"]
        df_total_daily_seg, df_chall, df_lux = _adj["total_daily_seg"], _adj["chall"], _adj["lux"]
        _ad_on = True


def _ad_tag(reflected=True, end=None, unit=None):
    """쇼검 APP 합산이 실제로 반영된 부분의 제목에만 붙이는 초록 표시.
    버튼이 꺼져 있거나 reflected=False(비회원·브랜드 선택·트래픽 지표 등)면 빈 문자열.
    end: 그 부분이 보여주는 마지막 날짜(unit을 주면 기간 라벨로 보고 그 기간의 끝으로 바꿈). 11/19 전에 끝나면 표시하지 않는다.
    제목을 찍는 st.markdown에 unsafe_allow_html=True가 필요하다."""
    if end is not None:
        end = raw_cutoff_date(end, unit) if unit else pd.Timestamp(end)
        reflected = reflected and end >= EP_AD_APP_START
    return AD_APP_BADGE if (_ad_on and reflected) else ""


# --- 사이드바 맨 아래: 데이터셋별 반영 현황(며칠까지) ---
def _last(df, col="날짜"):
    return df[col].max() if df is not None and not df.empty and col in df.columns else None


render_sidebar_data_status([
    ("EP실적", _last(df_traffic)),
    ("EP채널", _last(df_ep, COL_DATE)),
    ("전체실적", _last(df_total_daily)),
    ("카테고리", _last(df_category)),
    ("상품", _last(df_product)),
    ("쿠폰", _last(df_coupon_daily)),
    ("명품 채널", _last(df_lux)),
    ("전체 채널", _last(df_chall)),
    ("쇼검 APP", _ad_app_last),
], side["status_slot"])


unit = side["view_unit"]

# 자사/입점 합산용 BPU 그룹 정의




































# 일자별 그래프에 표시할 이벤트 주석 (날짜, 라벨). 필요하면 여기에 추가/수정하면 됨.

































# 데이터 반영 현황
last_date_ep = df_ep[COL_DATE].max()
last_date_tr = df_traffic["날짜"].max()
_weekday_kr = ["월", "화", "수", "목", "금", "토", "일"]

# --- 페이지 헤더 + 매체 필터 + 기준 시점 (스크롤 시 상단 고정) ---
_sticky = st.container(key="sticky_header")
_page_num = side["page"].split(".")[0]

with _sticky:
    # 고정 대상 식별용 마커 (반드시 이 컨테이너의 첫 요소여야 함)
    st.markdown("<div id='sticky-marker-anchor'></div>", unsafe_allow_html=True)

    BPU_OPTIONS = [
        ("전체", "Total"),
        ("e-영업1", "e-영업1"),
        ("e-영업2", "e-영업2"),
        ("e-영업3", "e-영업3"),
        ("e-영업4", "e-영업4"),
        ("자사 (e1+e2)", "자사"),
        ("입점 (e3+e4)", "입점"),
    ]

    _page_titles = {
        "0": "🏠 홈",
        "1": "📊 실적 요약", "2": "🗂️ 카테고리 실적 요약", "3": "🧭 종합 요약",
        "4": "📋 누적 데이터", "5": "🏷️ 누적 데이터 (카테고리)",
        "6": "📅 전체 실적 (주차별)", "7": "👤 회원 실적 (주차별)", "8": "✨ 신규 실적 (주차별)",
        "9": "🎟️ 쿠폰 비용 분석", "10": "📈 마감 예상 실적", "11": "📑 주간보고용",
        "12": "🎉 행사 기간 비교", "13": "💎 명품 채널별 실적", "14": "📡 전체 채널별 전년비",
    }

    # ========================================================
    # 페이지 5: 쿠폰 비용 분석 — 매체/쿠폰유형/기준일자(또는 기준시점)를
    # 1·2번 페이지와 동일하게 상단 고정 필터로 올림
    # ========================================================
    if _page_num == "9":
        _cp_bpu_options_top = (
            [b for b in ["Total", "자사", "입점", "e-영업1", "e-영업2", "e-영업3", "e-영업4"] if b in df_coupon["BPU"].unique()]
            if not df_coupon.empty else []
        )
        coupon_unit = "월별" if unit in ("월별", "월마감") else unit
        _cp_closed = unit == "월마감"  # 월마감 = 끝난 달만 (월별 = 진행 중인 달 포함). 전년비교는 둘 다 작년 같은 달
        _cp_unit_label = "월마감" if _cp_closed else coupon_unit

        if not _cp_bpu_options_top:
            st.markdown(
                f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>",
                unsafe_allow_html=True,
            )
        else:
            # 기준 시점 옵션: 매체/쿠폰유형 선택과 무관하게, 존재하는 날짜 전체를 기준으로 산출
            # (페이지1/2도 매체 선택 전에 Total 기준으로 기간 옵션부터 만드는 것과 동일한 방식)
            if coupon_unit == "월별":
                _cp_period_s = df_coupon.groupby("연월")["쿠폰할인"].sum().sort_index()
                if _cp_closed and len(_cp_period_s) > 1:
                    _cp_data_end = df_coupon_daily["날짜"].max()
                    if _cp_data_end < _cp_data_end + pd.offsets.MonthEnd(0):  # 마지막 달이 아직 안 끝남
                        _cp_period_s = _cp_period_s.iloc[:-1]
            else:
                _cp_rule_preview = "D" if coupon_unit == "일별" else "W-SUN"
                _cp_period_s = df_coupon_daily.groupby("날짜")["쿠폰할인"].sum().resample(_cp_rule_preview).sum()
                if coupon_unit == "주별":
                    _cp_period_s.index = _cp_period_s.index - pd.Timedelta(days=6)

            if coupon_unit == "일별":
                _cp_min_d = _cp_period_s.index.min().date()
                _cp_max_d = _cp_period_s.index.max().date()
                _cp_prev_date = st.session_state.get("coupon_ref_date", _cp_max_d)
                try:
                    _cp_ref_preview = pd.Timestamp(_cp_prev_date).strftime("%Y-%m-%d")
                except Exception:
                    _cp_ref_preview = _cp_max_d.strftime("%Y-%m-%d")
            else:
                _cp_period_labels = [
                    (d.strftime("%Y년 %m월") if coupon_unit == "월별" else week_start_label(d))
                    for d in _cp_period_s.index
                ]
                _cp_default_label = _cp_period_labels[-1] if _cp_period_labels else ""
                _cp_prev_label_sel = st.session_state.get("coupon_ref_period", _cp_default_label)
                _cp_ref_preview = _cp_prev_label_sel if _cp_prev_label_sel in _cp_period_labels else _cp_default_label

            st.markdown(
                f"<div style='display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:6px;'>"
                f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>"
                f"<span style='font-size:0.8rem;color:#6b7280;'>조회 단위: <b>{_cp_unit_label}</b> · 기준: <b>{_cp_ref_preview}</b></span>"
                f"</div>",
                unsafe_allow_html=True,
            )

            # 기준 일자/시점 바로 옆에 단축 버튼(금일/전일 등) 두 칸을 붙여서 간격이 벌어지지 않게 한다
            fc1, fc2, fc3, _cpq_col, _fc_spacer = st.columns([1, 1.5, 1, 1, 3.5], gap="small")
            with fc1:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>매체</div>", unsafe_allow_html=True)
                coupon_bpu = st.selectbox("매체", _cp_bpu_options_top, index=0, key="coupon_bpu", label_visibility="collapsed")
            with fc2:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>쿠폰 유형</div>", unsafe_allow_html=True)
                coupon_type_sel = st.radio(
                    "쿠폰유형", ["합산", "플러스", "일반"], horizontal=True, key="coupon_type_sel", label_visibility="collapsed",
                )
            with fc3:
                _cp_label3 = "기준 일자" if coupon_unit == "일별" else "기준 시점"
                st.markdown(f"<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>{_cp_label3}</div>", unsafe_allow_html=True)
                if coupon_unit == "일별":
                    _cp_sel_date = st.date_input(
                        "기준 일자", value=_cp_max_d, min_value=_cp_min_d, max_value=_cp_max_d,
                        label_visibility="collapsed", key="coupon_ref_date",
                    )
                    coupon_ref_ts = pd.Timestamp(_cp_sel_date)
                    if coupon_ref_ts not in _cp_period_s.index:
                        _cand = _cp_period_s.index[_cp_period_s.index <= coupon_ref_ts]
                        coupon_ref_ts = _cand[-1] if len(_cand) else _cp_period_s.index[-1]
                else:
                    _cp_sel_label = st.selectbox(
                        "기준 시점", _cp_period_labels[::-1], index=0,
                        label_visibility="collapsed", key="coupon_ref_period",
                    )
                    coupon_ref_ts = _cp_period_s.index[_cp_period_labels.index(_cp_sel_label)]

            # 기준 시점 단축 버튼 — 1/2번 페이지와 같은 방식: 항상 데이터 최신 시점 기준 상대값이라
            # 눌러도 위치가 누적되지 않는다. (일별 금일/전일, 주별 금주/전주, 월별 금월/전월)
            with _cpq_col:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>&nbsp;</div>", unsafe_allow_html=True)
                with st.container(key="cp_quick_row"):
                    _cpq_b1, _cpq_b2 = st.columns([1, 1])
            if coupon_unit == "일별":
                _cpq1 = ("금일", "coupon_quick_cur", ("coupon_ref_date", _cp_max_d))
                _cpq2 = ("전일", "coupon_quick_prev", ("coupon_ref_date", _cp_max_d - _dt.timedelta(days=1)))
            else:
                _cpq_names = ("금주", "전주") if coupon_unit == "주별" else ("금월", "전월")
                _cpq_cur = _cp_period_labels[-1] if _cp_period_labels else ""
                _cpq_prev = _cp_period_labels[-2] if len(_cp_period_labels) >= 2 else _cpq_cur
                _cpq1 = (_cpq_names[0], "coupon_quick_cur", ("coupon_ref_period", _cpq_cur))
                _cpq2 = (_cpq_names[1], "coupon_quick_prev", ("coupon_ref_period", _cpq_prev))
            with _cpq_b1:
                st.button(_cpq1[0], key=_cpq1[1], on_click=_reset_date_range, args=_cpq1[2])
            with _cpq_b2:
                st.button(_cpq2[0], key=_cpq2[1], on_click=_reset_date_range, args=_cpq2[2])

    # ========================================================
    # 페이지 1 / 2: 매체필터 + 기준시점 (+카테고리/브랜드)
    # ========================================================
    elif _page_num in ("1", "2"):
        # 기준 시점 옵션: 페이지1은 트래픽(EP실적) 데이터, 페이지2는 카테고리 데이터 기준으로 생성
        # (두 데이터의 최신 날짜가 다를 수 있어, 실제 존재하는 기간만 선택지로 제공)
        if _page_num == "2" and not df_category.empty:
            _period_base_df = df_category[(df_category["카테고리"] == "전체") & (df_category["브랜드"] == "전체")]
            if "회원구분" in _period_base_df.columns:
                _period_base_df = _period_base_df[_period_base_df["회원구분"] == "전체"]
            _period_metric_col = "트래픽"
        else:
            _period_base_df = df_traffic[(df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")]
            _period_metric_col = "트래픽"

        _period_s = _period_base_df.set_index("날짜")[_period_metric_col].resample(UNIT_CONFIG[unit]["rule"]).mean().dropna()
        if unit == "주별":
            _period_s.index = _period_s.index - pd.Timedelta(days=6)
        if unit == "월마감":
            _last_base_date = _period_base_df["날짜"].max()
            if not _period_s.empty and _last_base_date < _period_s.index[-1]:
                _period_s = _period_s.iloc[:-1]  # 미완성 달 제외

        if unit == "일별":
            _min_d = _period_s.index.min().date()
            _max_d = _period_s.index.max().date()
        else:
            _period_labels = [make_period_label(d, unit) for d in _period_s.index]

        # 위젯 렌더 전, 세션 상태로 현재 선택값을 미리 파악해 제목 옆에 표시
        if unit == "일별":
            _prev_date = st.session_state.get("period_filter_date", _max_d)
            try:
                _period_label_preview = make_period_label(pd.Timestamp(_prev_date), unit)
            except Exception:
                _period_label_preview = make_period_label(pd.Timestamp(_max_d), unit)
        else:
            _default_label = _period_labels[-1] if _period_labels else ""
            _prev_label_sel = st.session_state.get("period_filter", _default_label)
            _period_label_preview = _prev_label_sel if _prev_label_sel in _period_labels else _default_label

        st.markdown(
            f"<div style='display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:6px;'>"
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>"
            f"<span style='font-size:0.8rem;color:#6b7280;'>조회 단위: <b>{unit}</b> · 기준: <b>{_period_label_preview}</b></span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        _is_cat_page = _page_num == "2"
        _ff_exclude = False  # 기본값 (아래에서 조건에 맞으면 덮어씀)
        if _is_cat_page:
            fc1, fc2, fc3, fc4, fc5, _fc_spacer = st.columns([1, 1, 1, 1, 2, 3])
        else:
            fc1, fc2, fc3, _fc_spacer = st.columns([1, 1, 2, 4])

        with fc1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>매체 필터</div>", unsafe_allow_html=True)
            _bpu_label_sel = st.selectbox(
                "매체 필터", [l for l, _ in BPU_OPTIONS],
                label_visibility="collapsed", key="bpu_filter",
            )
            bpu = dict(BPU_OPTIONS)[_bpu_label_sel]

        with fc2:
            _label2 = "기준 일자" if unit == "일별" else "기준 시점"
            st.markdown(f"<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>{_label2}</div>", unsafe_allow_html=True)
            if unit == "일별":
                _sel_date = st.date_input(
                    "기준 일자", value=_max_d, min_value=_min_d, max_value=_max_d,
                    label_visibility="collapsed", key="period_filter_date",
                )
                selected_period_date = pd.Timestamp(_sel_date)
                if selected_period_date not in _period_s.index:
                    _cand = _period_s.index[_period_s.index <= selected_period_date]
                    selected_period_date = _cand[-1] if len(_cand) else _period_s.index[-1]
                # 매번 날짜를 직접 고르는 대신 자주 쓰는 최근 시점으로 바로 이동하는 단축
                # 버튼 — 항상 실제 데이터의 최신일(_max_d) 기준 상대값이라, 눌러도 위치가
                # 누적되지 않고 매번 같은 곳으로 이동한다(달력 조작 없이 빠르게 확인 용도).
                # 버튼 자체는 이 필터 줄 오른쪽 빈 공간(_fc_spacer)에 그린다 — fc2 밑에
                # 바로 붙이면 이 칼럼만 두 줄이 돼서 다른 필터들과 높이가 안 맞았음.
                _pq1_label, _pq1_key, _pq1_args = "전일", "period_quick_d1", ("period_filter_date", _max_d - _dt.timedelta(days=1))
                _pq2_label, _pq2_key, _pq2_args = "전전일", "period_quick_d2", ("period_filter_date", _max_d - _dt.timedelta(days=2))
            else:
                _sel_label = st.selectbox(
                    "기준 시점", _period_labels[::-1], index=0,
                    label_visibility="collapsed", key="period_filter",
                )
                selected_period_date = _period_s.index[_period_labels.index(_sel_label)]
                _pq_cur_label, _pq_prev_label = ("금주", "전주") if unit == "주별" else ("당월", "전월")
                _pq_cur_val = _period_labels[-1] if _period_labels else _sel_label
                _pq_prev_val = _period_labels[-2] if len(_period_labels) >= 2 else _pq_cur_val
                _pq1_label, _pq1_key, _pq1_args = _pq_cur_label, "period_quick_cur", ("period_filter", _pq_cur_val)
                _pq2_label, _pq2_key, _pq2_args = _pq_prev_label, "period_quick_prev", ("period_filter", _pq_prev_val)

        # 1번 페이지(카테고리 필터가 없는 페이지)는 매체필터/기준시점과 같은 줄 fc3에 핏플랍 제외 배치
        # (2번 페이지는 카테고리/브랜드 뒤 fc5에 배치 — 두 페이지 다 '마지막 필터 바로 옆' 위치로 통일)
        # 기준시점 단축 버튼(금주/전주 등)도 핏플랍 제외 바로 옆에 나란히 붙인다 — 예전엔 별도의
        # 넓은 spacer 칼럼에 따로 그려서, 두 top-level 칼럼 사이 거터 때문에 핏플랍 제외 체크박스와
        # 버튼 사이가 붕 떠 보였음. 같은 칼럼 안에서 nested columns로 붙이면 그 문제가 없다.
        if not _is_cat_page:
            with fc3:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>&nbsp;</div>", unsafe_allow_html=True)
                _show_ff = (not df_category.empty) and (df_category["브랜드"] == "FF").any()
                with st.container(key="ff_quick_row"):
                    if _show_ff:
                        _sub_ff, _sub_b1, _sub_b2 = st.columns([1, 1, 1])
                        with _sub_ff:
                            _ff_exclude = st.checkbox(
                                "핏플랍 제외",
                                value=st.session_state.get("cat_ff_exclude", False), key="cat_ff_exclude",
                                help="핏플랍은 2025년 10월에 종료된 브랜드예요. 켜면 카테고리 원본(ep_category.csv)에서 "
                                     "FF 실적을 찾아 EP실적(트래픽/거래액/구매객수)에서도 빼고 CR/객단가를 다시 계산해요. "
                                     "2번 페이지의 체크박스와 같은 설정을 공유해요.",
                            )
                    else:
                        _ff_exclude = False
                        _sub_b1, _sub_b2 = st.columns([1, 1])
                    with _sub_b1:
                        st.button(_pq1_label, key=_pq1_key, on_click=_reset_date_range, args=_pq1_args)
                    with _sub_b2:
                        st.button(_pq2_label, key=_pq2_key, on_click=_reset_date_range, args=_pq2_args)

        # 카테고리 페이지일 때만 매체필터 옆에 카테고리/브랜드 필터 노출
        selected_cat, selected_brand = "전체", "전체"
        cat_segment = "전체"
        if _is_cat_page and not df_category.empty:
            # 매체필터(bpu) 기준으로 데이터 범위 결정 (자사/입점은 합산)
            if bpu in BPU_GROUPS:
                _cat_bpu_df_preview = df_category[df_category["BPU"].isin(BPU_GROUPS[bpu])]
            elif bpu == "Total":
                _cat_bpu_df_preview = df_category
            else:
                _cat_bpu_df_preview = df_category[df_category["BPU"] == bpu]

            with fc3:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>카테고리</div>", unsafe_allow_html=True)
                _valid_cats_top = (
                    _cat_bpu_df_preview.dropna(subset=["트래픽", "거래액", "구매객수"], how="all")
                    .loc[lambda d: (d["트래픽"] > 0) | (d["거래액"] > 0) | (d["구매객수"] > 0), "카테고리"]
                    .unique()
                )
                _cat_options_top = ["전체"] + sorted([c for c in _valid_cats_top if c != "전체"])
                selected_cat = st.selectbox("카테고리", _cat_options_top, index=0, label_visibility="collapsed", key="cat_select")

            with fc4:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>브랜드</div>", unsafe_allow_html=True)
                _cat_filtered_top = _cat_bpu_df_preview[_cat_bpu_df_preview["카테고리"] == selected_cat]
                _valid_brands_top = (
                    _cat_filtered_top.dropna(subset=["트래픽", "거래액", "구매객수"], how="all")
                    .loc[lambda d: (d["트래픽"] > 0) | (d["거래액"] > 0) | (d["구매객수"] > 0), "브랜드"]
                    .unique()
                )
                _brand_options_top = ["전체"] + sorted([b for b in _valid_brands_top if b != "전체"])
                selected_brand = st.selectbox("브랜드", _brand_options_top, index=0, format_func=brand_label, label_visibility="collapsed", key="brand_select")

            # 핏플랍(FF) 제외 — 브랜드 필터 옆에 배치, FF 브랜드 데이터가 실제로 있을 때만 노출.
            # 기준시점 단축 버튼도 바로 옆에 나란히 붙인다(페이지1과 동일한 이유).
            with fc5:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>&nbsp;</div>", unsafe_allow_html=True)
                _show_ff = (df_category["브랜드"] == "FF").any()
                with st.container(key="ff_quick_row"):
                    if _show_ff:
                        _sub_ff, _sub_b1, _sub_b2 = st.columns([1, 1, 1])
                        with _sub_ff:
                            _ff_exclude = st.checkbox(
                                "핏플랍 제외",
                                value=False, key="cat_ff_exclude",
                                help="핏플랍은 2025년 10월에 종료된 브랜드예요. 켜면 슈즈 카테고리·전체 집계에서 "
                                     "FF 실적을 빼고 CR/객단가까지 다시 계산해서 보여줘요 (트래픽/구매객수도 같이 빠짐).",
                            )
                    else:
                        _ff_exclude = False
                        _sub_b1, _sub_b2 = st.columns([1, 1])
                    with _sub_b1:
                        st.button(_pq1_label, key=_pq1_key, on_click=_reset_date_range, args=_pq1_args)
                    with _sub_b2:
                        st.button(_pq2_label, key=_pq2_key, on_click=_reset_date_range, args=_pq2_args)

            # 세그먼트(고객 구분) — 카테고리 레벨(브랜드=전체)에서만 제공
            _has_segment = "회원구분" in df_category.columns
            if _has_segment and selected_brand == "전체":
                _cat_seg_options = [s for s in ["전체", "회원", "비회원", "신규", "기존"] if s in df_category["회원구분"].unique()]
            else:
                _cat_seg_options = ["전체"]
            if len(_cat_seg_options) > 1:
                st.markdown("<div style='margin-top:6px;'></div>", unsafe_allow_html=True)
                cat_segment = st.radio(
                    "고객 구분", _cat_seg_options, horizontal=True,
                    key="cat_seg_filter", label_visibility="collapsed",
                )
            else:
                cat_segment = "전체"
                if _has_segment and selected_brand != "전체":
                    st.caption("ℹ️ 브랜드별 데이터는 전체 세그먼트만 제공됩니다.")

        # 페이지1(실적요약)일 때는 EP실적용 세그먼트(고객 구분) 필터만 노출 (핏플랍 제외는 위 fc3에서 처리됨)
        if _page_num == "1":
            _seg_options = [s for s in ["전체", "회원", "비회원", "신규", "기존"] if s in df_traffic["회원구분"].unique()]
            st.markdown("<div style='margin-top:6px;'></div>", unsafe_allow_html=True)
            segment = st.radio(
                "고객 구분", _seg_options, horizontal=True,
                key="seg_filter", label_visibility="collapsed",
            )

        period_label = make_period_label(selected_period_date, unit)

    # ========================================================
    # 페이지 6: 주간보고용은 자체 필터(기준 시점)를 페이지 본문에서 처리하므로,
    # 여기서는 간단한 제목만 표시
    # ========================================================
    elif _page_num in ("0", "11"):
        st.markdown(
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>",
            unsafe_allow_html=True,
        )

    # ========================================================
    # 페이지 12: 행사 기간 비교도 자체 필터(행사 선택, 두 기간)를 페이지 본문에서
    # 처리하므로, 여기서는 간단한 제목만 표시 (안 그러면 4/5번 페이지용 매체/기간유형/
    # 집계방식 필터가 여기에도 딸려나옴 - 이 페이지엔 의미 없는 필터라서).
    # ========================================================
    elif _page_num == "14":
        st.markdown(
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>",
            unsafe_allow_html=True,
        )
        _ch_kind, _ch_cat, _ch_unit, _ch_in, _ch_agg, _ch_basis = "전체", "전체", "월별", None, "일평균", "동요일"
        if not df_chall.empty:
            _ch_last_top = df_chall["날짜"].max().normalize()
            _ch_first_top = df_chall["날짜"].min().normalize()
            _t1, _t2, _t3, _t3b, _t3c, _t4, _t_sp = st.columns([1, 1, 1, 1, 1.2, 2, 1])
            with _t1:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>구분</div>", unsafe_allow_html=True)
                _ch_kind = st.selectbox("구분", ["전체", "정상", "이월", "입점"], label_visibility="collapsed", key="chall_kind")
            with _t2:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>카테고리</div>", unsafe_allow_html=True)
                _ch_cat = st.selectbox("카테고리", ["전체"] + sorted(df_chall["카테고리"].unique()), label_visibility="collapsed", key="chall_cat")
            with _t3:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>흐름 단위</div>", unsafe_allow_html=True)
                _ch_unit = st.selectbox("흐름 단위", ["월별", "주차별"], label_visibility="collapsed", key="chall_unit")
            with _t3b:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>집계 방식</div>", unsafe_allow_html=True)
                _ch_agg = st.selectbox("집계 방식", ["일평균", "누적"], label_visibility="collapsed", key="chall_agg")
            with _t3c:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>비교 기준</div>", unsafe_allow_html=True)
                _ch_basis = st.selectbox(
                    "비교 기준", ["동요일", "동일"], label_visibility="collapsed", key="chall_basis",
                    help="동요일: 364일 전(같은 요일끼리) / 동일: 작년 같은 월·일(요일은 달라질 수 있어요)",
                )
            with _t4:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>조회 기간</div>", unsafe_allow_html=True)
                follow_latest_range("chall_range", _ch_last_top.date())
                _ch_in = st.date_input(
                    "조회 기간", value=(_ch_last_top.replace(day=1).date(), _ch_last_top.date()),
                    min_value=(_ch_first_top + pd.Timedelta(days=364)).date(), max_value=_ch_last_top.date(),
                    label_visibility="collapsed", key="chall_range",
                )

    elif _page_num == "13":
        st.markdown(
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>",
            unsafe_allow_html=True,
        )
        _lux_view, _lux_agg, _lux_unit, _lux_sort, _lux_in, _lux_basis = list(LUXURY_KIND_OPTIONS)[0], "일평균", "일자별", "최신순", None, "동요일"
        _lux_cust, _lux_metric = "전체", "거래액"
        if not df_lux.empty:
            _lux_last_top = df_lux["날짜"].max().normalize()
            _lux_first_top = df_lux["날짜"].min().normalize()
            _lux_seg_ok = luxury_has_segments(df_lux)
            _u1, _u1b, _u1c, _u2, _u3, _u4, _u4b, _u5 = st.columns([1.4, 1.9, 1, 0.9, 0.9, 0.9, 0.9, 1.8])
            with _u1:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>구분</div>", unsafe_allow_html=True)
                _lux_view = st.selectbox("구분", list(LUXURY_KIND_OPTIONS), label_visibility="collapsed", key="lux_kind")
            # 고객(전체/신규/기존 = 당년신규여부 Y/N)·지표(거래액/주문고객수)는 원본에 신규여부가 들어온 뒤(26-11-24~)부터
            with _u1b:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>고객</div>", unsafe_allow_html=True)
                _lux_cust = st.radio(
                    "고객", LUXURY_CUST_OPTIONS if _lux_seg_ok else ["전체"], horizontal=True, label_visibility="collapsed", key="lux_cust",
                    help="신규 = 당년 신규 고객(원본 당년신규여부 Y), 기존 = N. 전체 = 신규 + 기존",
                )
            with _u1c:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>지표</div>", unsafe_allow_html=True)
                _lux_metric = st.selectbox(
                    "지표", LUXURY_METRIC_OPTIONS if _lux_seg_ok else ["거래액"], label_visibility="collapsed", key="lux_metric",
                    help="주문고객수의 '합계'는 채널별 고객수를 더한 값이라, 여러 채널로 산 고객은 중복돼요. 객단가 = 거래액 ÷ 주문고객수.",
                )
            with _u2:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>집계 방식</div>", unsafe_allow_html=True)
                _lux_agg = st.selectbox("집계 방식", ["일평균", "누적"], label_visibility="collapsed", key="lux_agg")
            with _u3:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>기간 유형</div>", unsafe_allow_html=True)
                _lux_unit = st.selectbox("기간 유형", ["일자별", "주차별", "월별"], label_visibility="collapsed", key="lux_unit")
            with _u4:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>정렬</div>", unsafe_allow_html=True)
                _lux_sort = st.selectbox("정렬", ["최신순", "오래된순"], label_visibility="collapsed", key="lux_sort")
            with _u4b:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>비교 기준</div>", unsafe_allow_html=True)
                _lux_basis = st.selectbox(
                    "비교 기준", ["동요일", "동일"], label_visibility="collapsed", key="lux_basis",
                    help="동요일: 364일 전(같은 요일끼리) / 동일: 작년 같은 월·일(요일은 달라질 수 있어요)",
                )
            with _u5:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>조회 기간</div>", unsafe_allow_html=True)
                follow_latest_range("lux_range", _lux_last_top.date())
                _lux_in = st.date_input(
                    "조회 기간", value=(_lux_last_top.replace(day=1).date(), _lux_last_top.date()),
                    min_value=_lux_first_top.date(), max_value=_lux_last_top.date(),
                    label_visibility="collapsed", key="lux_range",
                )

    elif _page_num == "12":
        st.markdown(
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>",
            unsafe_allow_html=True,
        )

    # ========================================================
    # 페이지 10: 종합 요약 — 1/2번 페이지와 동일한 스타일로 기준시점(전역 조회단위 기준)
    # + 세그먼트를 상단 고정 영역에 배치 (별도 조회단위 선택은 안 둠 — 사이드바 것과
    # 중복돼서 혼란스러웠던 걸 반영해 제거)
    # ========================================================
    elif _page_num == "3":
        _sum_period_base = df_traffic[(df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")]
        if _sum_period_base.empty:
            _sum_period_base = df_traffic[df_traffic["BPU"] == "Total"]
        _sum_period_s = (
            _sum_period_base.set_index("날짜")["트래픽"].resample(UNIT_CONFIG[unit]["rule"]).mean().dropna()
        )
        if unit == "주별":
            _sum_period_s.index = _sum_period_s.index - pd.Timedelta(days=6)
        if unit == "월마감":
            _sum_last_base_date = _sum_period_base["날짜"].max()
            if not _sum_period_s.empty and _sum_last_base_date < _sum_period_s.index[-1]:
                _sum_period_s = _sum_period_s.iloc[:-1]

        _sum_period_labels = [make_period_label(d, unit) for d in _sum_period_s.index]
        _sum_default_label = _sum_period_labels[-1] if _sum_period_labels else ""
        _sum_prev_label_sel = st.session_state.get("sum_period_filter", _sum_default_label)
        _sum_period_preview = _sum_prev_label_sel if _sum_prev_label_sel in _sum_period_labels else _sum_default_label
        _sum_prev_segment = st.session_state.get("sum_segment_filter", "전체")

        st.markdown(
            f"<div style='display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:6px;'>"
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>"
            f"<span style='font-size:0.8rem;color:#6b7280;'>조회 단위: <b>{unit}</b> · 기준: <b>{_sum_period_preview}</b>"
            f" · 세그먼트: <b>{_sum_prev_segment}</b></span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        _sfc1, _sfc2, _sfc_spacer = st.columns([1.3, 1.7, 5.6])
        with _sfc1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>기준시점</div>", unsafe_allow_html=True)
            if _sum_period_labels:
                _sum_sel_label = st.selectbox(
                    "기준시점", _sum_period_labels, index=len(_sum_period_labels) - 1,
                    label_visibility="collapsed", key="sum_period_filter",
                )
                sum_selected_period_date = _sum_period_s.index[_sum_period_labels.index(_sum_sel_label)]
            else:
                sum_selected_period_date = df_traffic["날짜"].max() if not df_traffic.empty else pd.Timestamp.today()
        with _sfc2:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>세그먼트</div>", unsafe_allow_html=True)
            sum_segment = st.radio(
                "세그먼트", ["전체", "회원", "신규"], horizontal=True,
                label_visibility="collapsed", key="sum_segment_filter",
            )

    # ========================================================
    # 페이지 11: 마감 예상 실적 — 연도 하나만 고르면 되는 단순한 필터라 셀렉트박스 하나만
    # ========================================================
    elif _page_num == "10":
        _fc_years = sorted(df_traffic["날짜"].dt.year.unique().tolist(), reverse=True) if not df_traffic.empty else [pd.Timestamp.today().year]
        st.markdown(
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>",
            unsafe_allow_html=True,
        )
        _fc_col1, _fc_spacer = st.columns([1, 6])
        with _fc_col1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>연도</div>", unsafe_allow_html=True)
            forecast_year = st.selectbox("연도", _fc_years, index=0, label_visibility="collapsed", key="forecast_year_filter")

    # ========================================================
    # 페이지 7/8/9: 전체·회원·신규 실적(주차별) — 주차 범위 필터를 상단 고정 영역에 배치
    # (세 페이지가 세그먼트만 다르고 주차 필터 UI는 동일해서 하나로 묶음)
    # ========================================================
    elif _page_num in ("6", "7", "8"):
        st.markdown(
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>",
            unsafe_allow_html=True,
        )
        if df_traffic.empty:
            wk_range = (1, 1)
        else:
            # 25년/26년 각각의 실제 데이터로 라벨을 만들고(두 해가 다르게 밀릴 수 있어서),
            # 더 긴 쪽(보통 25년, 최대 53주)을 기준으로 슬라이더를 그린다.
            # _week_labels_for_year가 _weekly_of_year와 정확히 같은 순서로 라벨을 만들어서
            # 인덱스가 어긋나지 않는다.
            _wk7_total = df_traffic[df_traffic["BPU"] == "Total"]
            _wk7_labels_25 = _week_labels_for_year(_wk7_total, "트래픽", 2025)
            _wk7_labels_26 = _week_labels_for_year(_wk7_total, "트래픽", 2026)
            _wk7_n_weeks = max(len(_wk7_labels_25), len(_wk7_labels_26))
            # 주 라벨은 올해(26년) 기준 월요일 날짜('26-10-05주')로 통일 — 올해 N번째 주의 날짜.
            # 작년 같은 순번 주는 같은 x 위치에 맞춰 비교되므로, 라벨은 올해 날짜 하나로 둔다.
            _wk7_first_mon = pd.Timestamp("2026-01-01") - pd.Timedelta(days=pd.Timestamp("2026-01-01").weekday())
            _wk7_labels = [week_start_label(_wk7_first_mon + pd.Timedelta(weeks=i)) for i in range(_wk7_n_weeks)]
            if not _wk7_labels:
                _wk7_labels = ["1주차"]

            # 기본값 = 최근 10주. '최근'은 26년(진행 중인 올해) 기준 마지막 주차로 잡고,
            # 26년 데이터가 없으면 라벨 목록 전체의 마지막 10주로 대체한다.
            _wk7_latest_wk = len(_wk7_labels_26) if _wk7_labels_26 else len(_wk7_labels)
            _wk7_default_end = max(1, min(_wk7_latest_wk, len(_wk7_labels)))
            _wk7_default_start = max(1, _wk7_default_end - 9)

            _wk7_c1, _wk7_spacer = st.columns([2, 3])
            with _wk7_c1:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>주차 범위</div>", unsafe_allow_html=True)
                follow_latest_range("wk_traffic_range", _wk7_labels[_wk7_default_end - 1], options=_wk7_labels)
                _wk7_sel_labels = st.select_slider(
                    "주차 범위", options=_wk7_labels,
                    value=(_wk7_labels[_wk7_default_start - 1], _wk7_labels[_wk7_default_end - 1]),
                    label_visibility="collapsed", key="wk_traffic_range",
                )
            wk_range = (_wk7_labels.index(_wk7_sel_labels[0]) + 1, _wk7_labels.index(_wk7_sel_labels[1]) + 1)

    # ========================================================
    # 페이지 3 / 4: 매체필터 + 기간유형 + 시작일/종료일 (+카테고리/브랜드)
    # ========================================================
    else:
        CUM_UNIT_OPTIONS = [("일자별", "일별"), ("주차별", "주별"), ("월별", "월별"), ("월마감", "월마감")]

        _cum_bpu_prev = st.session_state.get("cum_bpu_filter", "전체")
        _cum_unit_prev = st.session_state.get("cum_unit_filter", "일자별")
        _cum_agg_prev = st.session_state.get("cum_agg_mode", "일평균")
        st.markdown(
            f"<div style='display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:6px;'>"
            f"<span style='font-size:1.15rem;font-weight:700;'>{_page_titles[_page_num]}</span>"
            f"<span style='font-size:0.8rem;color:#6b7280;'>매체: <b>{_cum_bpu_prev}</b> · 기간유형: <b>{_cum_unit_prev}</b> · 집계: <b>{_cum_agg_prev}</b></span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        _is_cum_cat_page = _page_num == "5"
        gc1, gc2, gc3, gc4, gc5, gc6, _gc_spacer = st.columns([1, 1, 1, 1, 1, 1, 2])

        with gc1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>매체</div>", unsafe_allow_html=True)
            _cum_bpu_label = st.selectbox(
                "매체", [l for l, _ in BPU_OPTIONS],
                label_visibility="collapsed", key="cum_bpu_filter",
            )
            bpu = dict(BPU_OPTIONS)[_cum_bpu_label]

        with gc2:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>기간 유형</div>", unsafe_allow_html=True)
            _cum_unit_label = st.selectbox(
                "기간 유형", [l for l, _ in CUM_UNIT_OPTIONS],
                label_visibility="collapsed", key="cum_unit_filter",
            )
            cum_unit = dict(CUM_UNIT_OPTIONS)[_cum_unit_label]

        with gc3:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>집계 방식</div>", unsafe_allow_html=True)
            if cum_unit == "월마감":
                # 월마감은 '완료된 달의 총 실적'을 보는 기준이라 일평균은 의미가 없어서 누적으로 고정.
                # (일별/주별/월별에서는 그대로 일평균/누적 토글 가능)
                cum_agg_mode = "누적"
                st.markdown(
                    "<div style='padding:0.4rem 0.6rem;background:#f3f4f6;border-radius:6px;"
                    "font-size:0.85rem;color:#374151;'>누적 <span style='color:#9ca3af;font-size:0.72rem;'>"
                    "(월마감은 항상 누적)</span></div>",
                    unsafe_allow_html=True,
                )
            else:
                cum_agg_mode = st.selectbox(
                    "집계 방식", ["일평균", "누적"],
                    label_visibility="collapsed", key="cum_agg_mode",
                )

        # 데이터 있는 전체 날짜 범위 (트래픽 데이터 기준)
        _cum_min_d = df_traffic["날짜"].min().date()
        _cum_max_d = df_traffic["날짜"].max().date()

        with gc4:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>시작일</div>", unsafe_allow_html=True)
            cum_start = st.date_input(
                "시작일", value=_cum_min_d, min_value=_cum_min_d, max_value=_cum_max_d,
                label_visibility="collapsed", key="cum_start_date",
            )
        with gc5:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>종료일</div>", unsafe_allow_html=True)
            follow_latest_range("cum_end_date", _cum_max_d)
            cum_end = st.date_input(
                "종료일", value=_cum_max_d, min_value=_cum_min_d, max_value=_cum_max_d,
                label_visibility="collapsed", key="cum_end_date",
            )
        with gc6:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>정렬</div>", unsafe_allow_html=True)
            cum_sort_order = st.selectbox(
                "정렬", ["최신순", "오래된순"],
                label_visibility="collapsed", key="cum_sort_order",
            )

        # 카테고리 페이지(4번)는 둘째 줄에 카테고리/브랜드 필터 추가
        selected_cat, selected_brand = "전체", "전체"
        if _is_cum_cat_page and not df_category.empty:
            if bpu in BPU_GROUPS:
                _cat_bpu_df_preview = df_category[df_category["BPU"].isin(BPU_GROUPS[bpu])]
            elif bpu == "Total":
                _cat_bpu_df_preview = df_category
            else:
                _cat_bpu_df_preview = df_category[df_category["BPU"] == bpu]

            st.markdown("<div style='margin-top:8px;'></div>", unsafe_allow_html=True)
            gc5, gc6, _gc_spacer2 = st.columns([1, 1, 8])

            with gc5:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>카테고리</div>", unsafe_allow_html=True)
                _valid_cats_top = (
                    _cat_bpu_df_preview.dropna(subset=["트래픽", "거래액", "구매객수"], how="all")
                    .loc[lambda d: (d["트래픽"] > 0) | (d["거래액"] > 0) | (d["구매객수"] > 0), "카테고리"]
                    .unique()
                )
                _cat_options_top = ["전체"] + sorted([c for c in _valid_cats_top if c != "전체"])
                selected_cat = st.selectbox("카테고리", _cat_options_top, index=0, label_visibility="collapsed", key="cat_select")

            with gc6:
                st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>브랜드</div>", unsafe_allow_html=True)
                _cat_filtered_top = _cat_bpu_df_preview[_cat_bpu_df_preview["카테고리"] == selected_cat]
                _valid_brands_top = (
                    _cat_filtered_top.dropna(subset=["트래픽", "거래액", "구매객수"], how="all")
                    .loc[lambda d: (d["트래픽"] > 0) | (d["거래액"] > 0) | (d["구매객수"] > 0), "브랜드"]
                    .unique()
                )
                _brand_options_top = ["전체"] + sorted([b for b in _valid_brands_top if b != "전체"])
                selected_brand = st.selectbox("브랜드", _brand_options_top, index=0, format_func=brand_label, label_visibility="collapsed", key="brand_select")


        # 페이지3(누적 데이터)/4(카테고리)는 둘째 줄에 세그먼트(고객 구분) 필터 추가
        cum_segment = "전체"
        if _page_num == "4":
            _cum_seg_options = [s for s in ["전체", "회원", "비회원", "신규", "기존"] if s in df_traffic["회원구분"].unique()]
            if len(_cum_seg_options) > 1:
                st.markdown("<div style='margin-top:8px;'></div>", unsafe_allow_html=True)
                cum_segment = st.radio(
                    "고객 구분", _cum_seg_options, horizontal=True,
                    key="cum_seg_filter", label_visibility="collapsed",
                )
        elif _page_num == "5":
            _has_cum_cat_segment = "회원구분" in df_category.columns
            if _has_cum_cat_segment and selected_brand == "전체":
                _cum_cat_seg_options = [s for s in ["전체", "회원", "비회원", "신규", "기존"] if s in df_category["회원구분"].unique()]
            else:
                _cum_cat_seg_options = ["전체"]
            if len(_cum_cat_seg_options) > 1:
                st.markdown("<div style='margin-top:8px;'></div>", unsafe_allow_html=True)
                cum_segment = st.radio(
                    "고객 구분", _cum_cat_seg_options, horizontal=True,
                    key="cum_cat_seg_filter", label_visibility="collapsed",
                )
            elif _has_cum_cat_segment and selected_brand != "전체":
                st.caption("ℹ️ 브랜드별 데이터는 전체 세그먼트만 제공됩니다.")

# 필터 영역 상단 고정(fixed) CSS — position:fixed는 스크롤 컨테이너 구조와 무관하게 항상 화면에 고정됨
st.markdown(
    """
    <style>
    /* 방법 1: container key 클래스 직접 타겟팅 */
    .st-key-sticky_header {
        position: fixed !important;
        top: 3.7rem !important;
        left: 22rem !important;
        right: 2rem !important;
        width: auto !important;  /* Streamlit 기본 width:100%(=화면 전체 폭)를 꺼야 left/right 사이에 맞춰짐 (안 끄면 오른쪽이 잘림) */
        z-index: 999 !important;
        background: #f7f8fa !important;
        padding: 6px 16px 8px 16px !important;
        border-bottom: 1px solid #e5e7eb !important;
        box-shadow: 0 2px 6px rgba(0,0,0,0.06) !important;
    }
    /* 방법 2: 마커 기반 :has() 셀렉터 (백업) */
    div[data-testid="stVerticalBlock"]:has(> div[data-testid="element-container"] > div#sticky-marker-anchor) {
        position: fixed !important;
        top: 3.7rem !important;
        left: 22rem !important;
        right: 2rem !important;
        width: auto !important;  /* Streamlit 기본 width:100%(=화면 전체 폭)를 꺼야 left/right 사이에 맞춰짐 (안 끄면 오른쪽이 잘림) */
        z-index: 999 !important;
        background: #f7f8fa !important;
        padding: 6px 16px 8px 16px !important;
        border-bottom: 1px solid #e5e7eb !important;
        box-shadow: 0 2px 6px rgba(0,0,0,0.06) !important;
    }
    /* Streamlit 자체 상단 툴바(Share/GitHub 등)는 항상 최상단에 보이도록 z-index 우선 */
    header[data-testid="stHeader"] {
        z-index: 1000 !important;
    }
    /* 고정 영역 내부 위젯(selectbox/date_input) 상하 여백 축소 + 폭 제한(잘림 방지) */
    .st-key-sticky_header div[data-testid="stSelectbox"],
    .st-key-sticky_header div[data-testid="stDateInput"] {
        margin-bottom: -6px !important;
        max-width: 260px !important;
    }
    .st-key-sticky_header div[data-testid="stSelectbox"] > div,
    .st-key-sticky_header div[data-testid="stDateInput"] > div {
        max-width: 260px !important;
    }
    .st-key-sticky_header div[data-testid="element-container"] {
        margin-bottom: 0 !important;
    }
    /* 고정 영역 안 가로 라디오는 한 줄로 (칸이 좁으면 마지막 항목이 아래 줄로 떨어져 겹쳐 보였음) */
    .st-key-sticky_header [data-testid="stRadio"] [role="radiogroup"] {
        flex-wrap: nowrap !important;
    }
    .st-key-sticky_header [data-testid="stRadio"] label {
        white-space: nowrap !important;
    }
    /* 라디오가 든 칸은 내용 폭만큼 자리를 잡고(좁은 화면에서 옆 칸으로 넘쳐 겹치지 않게), 그 줄은 한 줄로 유지해서
       나머지 칸(여백 칸 포함)이 비율대로 줄어들게 한다 — 안 그러면 여백 칸이 다음 줄로 밀려 영역이 높아짐 */
    .st-key-sticky_header [data-testid="stColumn"]:has([data-testid="stRadio"]) {
        flex: 0 0 auto !important;
        width: auto !important;
        min-width: fit-content !important;
    }
    .st-key-sticky_header [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stRadio"]) {
        flex-wrap: nowrap !important;
    }
    /* '전년 비교선 표시' 체크박스를 각자 컬럼의 오른쪽 끝에 붙임 (기본은 왼쪽 정렬이라
       [3,1,1] 비율의 마지막 칸에서 체크박스와 라벨 뒤로 빈 공간이 남는 문제 해결).
       내부 label이 컨테이너 폭 전체로 늘어나면 justify-content가 무효화되므로
       label 자체도 콘텐츠 크기로 고정한다. */
    .st-key-tr_yoy, .st-key-ep_yoy_cb, .st-key-cat_yoy {
        width: 100% !important;
        display: flex !important;
        justify-content: flex-end !important;
    }
    .st-key-tr_yoy label, .st-key-ep_yoy_cb label, .st-key-cat_yoy label,
    .st-key-tr_yoy div[data-testid="stCheckbox"], .st-key-ep_yoy_cb div[data-testid="stCheckbox"],
    .st-key-cat_yoy div[data-testid="stCheckbox"] {
        flex: 0 0 auto !important;
        width: auto !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# 고정된 필터 영역이 차지하던 자리만큼, 아래 콘텐츠가 가려지지 않도록 여백 확보
if _page_num == "5":
    _spacer_height = 155
elif _page_num in ("1", "2", "4", "3", "10"):
    _spacer_height = 100
else:
    _spacer_height = 65
st.markdown(
    f"<div id='sticky-spacer' data-min='{_spacer_height}' style='height:{_spacer_height}px;'></div>"
    "<div id='content-align-marker' style='height:0;'></div>",
    unsafe_allow_html=True,
)

# 사이드바 접힘/펼침/크기조정에 맞춰 고정 영역의 좌우 위치를 아래 콘텐츠와 정확히 일치시킴
components.html(
    """
    <script>
    function adjustStickyPosition() {
        try {
            const doc = window.parent.document;
            const marker = doc.querySelector('#content-align-marker');
            const stickyEls = doc.querySelectorAll('.st-key-sticky_header');
            if (marker && stickyEls.length) {
                const rect = marker.getBoundingClientRect();
                const rightPx = window.parent.innerWidth - rect.right;
                const PAD = 16; // 고정 영역 자체의 좌우 padding(px)과 동일한 값
                stickyEls.forEach(function(el) {
                    el.style.setProperty('left', (rect.left - PAD) + 'px', 'important');
                    el.style.setProperty('right', (rightPx - PAD) + 'px', 'important');
                });
            }
        } catch (e) {}
    }
    // 고정 필터 영역 높이가 화면마다/필터 줄바꿈마다 달라서, 고정 여백(_spacer_height)만으로는 바로 아래
    // 첫 요소(예: 집계 기준 안내 박스)가 가려질 수 있음 — 실제 고정 영역 아래쪽 + 8px까지 여백을 늘린다.
    function adjustStickySpacer() {
        try {
            const doc = window.parent.document;
            const sp = doc.querySelector('#sticky-spacer');
            const marker = doc.querySelector('#content-align-marker');
            const st = doc.querySelector('.st-key-sticky_header');
            if (!sp || !marker || !st) return;
            let sc = marker.parentElement;
            while (sc && sc !== doc.body && !(sc.scrollHeight > sc.clientHeight && /(auto|scroll)/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
            const scrollTop = (sc && sc !== doc.body) ? sc.scrollTop : (window.parent.scrollY || 0);
            const cur = sp.getBoundingClientRect().height;
            const markerTopAt0 = marker.getBoundingClientRect().top + scrollTop;
            const need = cur + (st.getBoundingClientRect().bottom + 8 - markerTopAt0);
            const minH = parseFloat(sp.dataset.min || '0');
            const h = Math.max(minH, Math.round(need));
            if (Math.abs(h - cur) > 2) sp.style.height = h + 'px';
        } catch (e) {}
    }
    adjustStickyPosition();
    adjustStickySpacer();
    try {
        const obs = new MutationObserver(adjustStickyPosition);
        obs.observe(window.parent.document.body, {attributes: true, subtree: true, attributeFilter: ['style', 'class']});
        window.parent.addEventListener('resize', adjustStickyPosition);
    } catch (e) {}
    setInterval(function() { adjustStickyPosition(); adjustStickySpacer(); }, 400); // 안전망: 주기적 재계산
    </script>
    """,
    height=0,
)



# 집계 기준 변경 안내 — 모든 화면 맨 위 공통 (DATA_BASIS_NOTES에 항목 추가)
render_data_basis_notes(df_traffic["날짜"].max() if not df_traffic.empty else None,
                        ad_app_on=_ad_on, ad_app_last=_ad_app_last)
render_prior_year_note()

if side["page"].startswith("0."):
    render_home(
        df_ep, df_traffic, df_category, df_product, df_total_daily, df_coupon_daily, df_lux, df_chall, COL_DATE,
        quality_frames=_raw_frames, ad_badge=_ad_tag(),
    )


if side["page"].startswith("1."):
    # 핏플랍(FF) 제외 — 2번 페이지와 체크박스를 공유. df_traffic엔 브랜드 정보가 없어서
    # 카테고리 원본(df_category)에서 FF 기여분을 가져와 빼는 방식 (exclude_ff_from_traffic 참고)
    if _ff_exclude:
        df_traffic = exclude_ff_from_traffic(df_traffic, df_category)

    # ============================================================
    # 상단: EP 실적 (트래픽/거래액/구매객수/CR/객단가)
    # ============================================================
    st.markdown("---")
    st.markdown("### 📈 EP 실적" + _ad_tag(segment != "비회원", selected_period_date, unit), unsafe_allow_html=True)

    # 세그먼트 필터는 상단 고정 영역에서 이미 선택됨 (segment 변수 재사용)

    # 트래픽 데이터 필터 (자사/입점이면 합산)
    if bpu in BPU_GROUPS:
        tr_combo = aggregate_traffic(df_traffic, BPU_GROUPS[bpu], segment)
        tr_member = aggregate_traffic(df_traffic, BPU_GROUPS[bpu], "회원")
    else:
        tr_combo = df_traffic[(df_traffic["BPU"] == bpu) & (df_traffic["회원구분"] == segment)].copy()
        tr_member = df_traffic[(df_traffic["BPU"] == bpu) & (df_traffic["회원구분"] == "회원")].copy()

    if tr_combo.empty:
        st.warning(f"{bpu}의 EP실적 데이터가 없습니다.")
    else:
        # KPI 카드 (트래픽 지표 5개)
        TRAFFIC_METRICS = [
            ("트래픽", "EP UV"),
            ("거래액", "거래액(순결제)"),
            ("구매객수", "구매객수"),
            ("CR", "구매전환율(%)"),
            ("객단가", "객단가"),
        ]
        all_items = TRAFFIC_METRICS

        # 핏플랍(FF) 제외 중일 때, KPI 카드에 참고로 보여줄 FF 기여분 계산용 데이터 준비.
        # df_category에서 FF만 뽑아 지금 선택된 매체(bpu)+세그먼트 범위로 맞춘다.
        # (세그먼트가 카테고리 원본에 없는 비회원/기존이면 FF 기여분을 못 구해서 표기 생략)
        _ff_note_df = None
        if _ff_exclude and not df_category.empty and segment in ("전체", "회원", "신규"):
            _ff_raw = df_category[
                (df_category["브랜드"] == "FF") & (df_category["카테고리"] != "전체") & (df_category["회원구분"] == segment)
            ]
            if bpu in BPU_GROUPS:
                _ff_raw = _ff_raw[_ff_raw["BPU"].isin(BPU_GROUPS[bpu])]
            elif bpu != "Total":
                _ff_raw = _ff_raw[_ff_raw["BPU"] == bpu]
            if not _ff_raw.empty:
                _ff_note_df = _ff_raw.groupby("날짜", as_index=False)[["트래픽", "거래액", "구매객수"]].sum()

        # 1단계: 값/증감 먼저 계산 (AI 인사이트용 payload 구성)
        _kpi_computed = {}
        _ff_computed = {}
        for col_name, display_name in all_items:
            s = tr_combo.set_index("날짜")[col_name].sort_index()
            # 절대값 지표(트래픽/거래액/구매객수)는 월마감이면 합계, 그 외 일평균. 비율 지표
            # (CR/객단가)는 항상 분자합/분모합으로 계산(일별 비율 평균 금지) — metric_kpi_stats
            _agg = "sum" if (unit == "월마감" and col_name in {"트래픽", "거래액", "구매객수"}) else "mean"
            stats = metric_kpi_stats(tr_combo, col_name, unit, selected_period_date)
            _s_raw = s[s.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s
            _kpi_computed[display_name] = (col_name, stats)

            # CR/객단가는 계산되는 값이라 FF 기여분을 따로 표기할 필요 없음 — 여기서 건너뜀
            _ff_stats = None
            if _ff_note_df is not None and col_name in ("트래픽", "거래액", "구매객수"):
                ff_s = _ff_note_df.set_index("날짜")[col_name].sort_index()
                # 메인 시리즈(s)와 날짜 범위를 맞춘다 (FF 매출 0인 날엔 원본에 행 자체가 없어서,
                # 안 맞추면 FF 시리즈만 마지막 날짜가 짧아져 '진행 중인 기간' 판정이 어긋나던 버그 있었음)
                ff_s = ff_s.reindex(s.index, fill_value=0)
                ff_series = ff_s.resample(UNIT_CONFIG[unit]["rule"]).agg(_agg)
                if unit == "주별":
                    ff_series.index = ff_series.index - pd.Timedelta(days=6)
                elif unit == "월마감" and not ff_series.empty and ff_s.index.max() < ff_series.index[-1]:
                    ff_series = ff_series.iloc[:-1]
                ff_series = ff_series[ff_series.index <= selected_period_date] if not ff_series.empty else ff_series
                _ff_s_raw = ff_s[ff_s.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else ff_s
                _ff_stats = compute_kpi_deltas(ff_series, unit, raw_daily=_ff_s_raw)
            _ff_computed[display_name] = _ff_stats

        # 2단계: 인사이트 카드 (좌: 자동요약 / 우: AI·메모)
        _ai_context_ep = f"실적요약 · {bpu} · {segment} · {unit} · 기준 {period_label}"
        _ai_payload_ep = []
        cfg = UNIT_CONFIG[unit]
        for display_name, (col_name, stats) in _kpi_computed.items():
            if stats:
                _is_pct_tmp = col_name == "CR"
                _val_str_tmp = f"{stats['current']:.1f}%" if _is_pct_tmp else f"{stats['current']:,.0f}"
                _ai_payload_ep.append({
                    "name": display_name, "value": _val_str_tmp,
                    "prev_label": cfg["prev_label"], "prev_delta": float(stats["prev_delta"] or 0),
                    "yoy_label": cfg["yoy_label"], "yoy_delta": float(stats["yoy_delta"] or 0),
                })

        # KPI 카드뿐 아니라 하단 '사업부별 실적 비교'표 내용도 요약에 반영 —
        # 거래액 기준으로 e-영업1~4 중 가장 많이 오르고/내린 사업부를 뽑는다.
        # (render_bpu_comparison_table과 완전히 같은 함수를 재사용해서 숫자가 어긋나지 않음)
        _extra_sections_ep = []
        _bpu_rows_all = []
        try:
            _bpu_rows_all, _, _ = compute_bpu_comparison_rows(df_traffic, unit, selected_period_date)
            _bpu_gmv_rows = [
                r for r in _bpu_rows_all
                if r["metric_label"] == "거래액(순결제)" and r["bpu"] in ("e-영업1", "e-영업2", "e-영업3", "e-영업4") and r["stats"]
            ]
            if len(_bpu_gmv_rows) >= 2:
                _key_delta = lambda r: r["stats"].get("yoy_delta") if r["stats"].get("yoy_delta") is not None else r["stats"].get("prev_delta")
                _ranked = sorted([r for r in _bpu_gmv_rows if _key_delta(r) is not None], key=_key_delta, reverse=True)
                if _ranked:
                    _bpu_items = []
                    _top, _bottom = _ranked[0], _ranked[-1]
                    for _r, _tag in ((_top, "최대 상승"), (_bottom, "최대 하락")):
                        if _r is _top and _r is _bottom:
                            continue  # 사업부가 1개뿐이면 하나만
                        _bpu_items.append({
                            "name": f"{_r['bpu']} ({_tag})", "value": f"{_r['stats']['current']:,.0f}",
                            "yoy_label": cfg["yoy_label"], "yoy_delta": _r["stats"].get("yoy_delta"),
                            "prev_label": cfg["prev_label"], "prev_delta": _r["stats"].get("prev_delta"),
                        })
                    if _bpu_items:
                        _extra_sections_ep.append({"header": "사업부(BPU)별 거래액 비교", "items": _bpu_items})
        except Exception:
            pass  # 요약은 보조 기능이라, 계산 중 문제가 있어도 KPI 요약은 그대로 보여준다

        # 규칙 기반 자동 인사이트 — 이미 계산된 _bpu_rows_all/cfg를 그대로 재사용해서
        # 화면 숫자와 100% 일치하는 구조화된 요약을 만든다(LLM 호출 없음). render_insight_card의
        # expander 안에 같이 넣어서 한 번에 접고 펼 수 있게 한다.
        _rb_sections_ep = generate_rule_based_insights(_bpu_rows_all, cfg) if _bpu_rows_all else []

        _memo_key_ep = f"ep_summary::{bpu}::{segment}::{unit}::{period_label}"
        _ai_result_ep = render_insight_card(
            _ai_payload_ep, _ai_context_ep, "ep_summary", _memo_key_ep, period_label,
            extra_sections=_extra_sections_ep, rule_based_sections=_rb_sections_ep,
        )


        # 3단계: KPI 카드 렌더링 (+ 지표별 AI 한줄 인사이트)
        # 일별 이외(주별/월별/월마감)는 "이번 기간에 실제로 어느 날짜까지 들어있는지"가
        # 안 보이면 헷갈릴 수 있어서(예: 월별인데 이번 달이 아직 다 안 지났으면), 금년/전년
        # 정확한 날짜 범위를 캡션으로 보여준다. _partial_last_period는 '부분기간'일 때만
        # 날짜 목록을 주고 완성된 기간이면 None을 줘서(그건 그것대로 맞는 설계 — KPI
        # 계산 자체엔 완성된 기간의 날짜 목록이 필요 없어서), 여기서는 그거에 기대지 않고
        # 기간의 시작/끝을 직접 계산한다 — 완성된 기간이든 진행 중이든 항상 뜨게.
        if unit != "일별" and selected_period_date is not None and _s_raw is not None and not _s_raw.empty:
            _kc_s = (
                selected_period_date - pd.Timedelta(days=selected_period_date.weekday())
                if unit == "주별" else selected_period_date.replace(day=1)
            )
            _kc_e = min(_s_raw.index.max(), raw_cutoff_date(selected_period_date, unit))
            if _kc_s <= _kc_e:
                if unit == "월마감":
                    _kp_s, _kp_e = _kc_s - pd.DateOffset(years=1), _kc_e - pd.DateOffset(years=1)
                else:
                    _kp_s, _kp_e = _kc_s - pd.Timedelta(days=364), _kc_e - pd.Timedelta(days=364)

                def _md(d):
                    return f"{d.month}/{d.day}"

                _kpi_yoy_note = "전년 동월" if unit == "월마감" else "동요일 기준"
                st.markdown(
                    f"<div class='chart-caption'>📅 {_kc_s.year}년: {_md(_kc_s)}-{_md(_kc_e)}"
                    f" &nbsp;vs&nbsp; {_kp_s.year}년({_kpi_yoy_note}): {_md(_kp_s)}-{_md(_kp_e)}</div>",
                    unsafe_allow_html=True,
                )

        kpi_cols = st.columns(5)
        for i, (col_name, display_name) in enumerate(all_items):
            with kpi_cols[i]:
                _, stats = _kpi_computed[display_name]
                if stats:
                    _is_pct = col_name == "CR"
                    if _is_pct:
                        val_str = f"{stats['current']:.1f}%"
                    elif col_name == "객단가":
                        val_str = f"{stats['current']:,.0f}"
                    else:
                        val_str = f"{stats['current']:,.0f}"

                    cfg = UNIT_CONFIG[unit]

                    def _ff_note(v, _is_pct=_is_pct):
                        if v is None or pd.isna(v) or abs(v) < 0.5:
                            return ""
                        _s = f"{v:.1f}%" if _is_pct else f"{v:,.0f}"
                        return f" <span style='color:#ef4444;font-weight:600;'>[FF {_s}]</span>"

                    _ff_stats = _ff_computed.get(display_name)
                    _ff_cur_note = _ff_note(_ff_stats["current"]) if _ff_stats else ""
                    _ff_prev_note = _ff_note(_ff_stats.get("prev_value")) if _ff_stats else ""
                    _ff_avg_note = _ff_note(_ff_stats.get("avg_value")) if _ff_stats else ""
                    _ff_yoy_note = _ff_note(_ff_stats.get("yoy_value")) if _ff_stats else ""

                    st.markdown(
                        f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;min-height:180px;'>"
                        f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>{display_name}</div>"
                        f"<div style='font-size:clamp(1.05rem,1.9vw,1.5rem);font-weight:700;color:#111827;white-space:nowrap;'>{val_str}</div>{_ff_cur_note}"
                        f"<div style='font-size:0.78rem;margin-top:6px;'>"
                        f"{cfg['prev_label']} {format_delta_html(stats['prev_delta'])}{_ref_str(stats.get('prev_value'), _is_pct)}{_ff_prev_note}<br/>"
                        f"{cfg['avg_label']} {format_delta_html(stats['avg_delta'])}{_ref_str(stats.get('avg_value'), _is_pct)}{_ff_avg_note}<br/>"
                        f"{cfg['yoy_label']} {format_delta_html(stats['yoy_delta'])}{_ref_str(stats.get('yoy_value'), _is_pct)}{_ff_yoy_note}"
                        f"</div></div>",
                        unsafe_allow_html=True,
                    )
                    render_metric_insight(_ai_result_ep, display_name)

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # --- 전환 퍼널 (트래픽 → 구매전환, 세그먼트별 3개 나란히) ---
        # 노출/클릭 데이터가 없어서 '노출→클릭→전환' 3단계 대신, 우리 데이터가 실제로
        # 갖고 있는 트래픽(UV)→구매전환 2단계로 구성한다. 상단 '고객 구분' 라디오
        # (segment) 값과 무관하게 전체/회원/신규 3개를 한 번에 계산해서 나란히 보여줘야
        # 세그먼트 간 비교가 한눈에 되므로, segment 하나만 반영하는 _kpi_computed 대신
        # 세그먼트별로 직접 다시 필터링해서 계산한다 (compute_official_total이 KPI 카드와
        # 동일한 리샘플·부분기간 보정 로직이라 숫자는 항상 일치함).
        st.markdown("**전환 퍼널**" + _ad_tag(True, selected_period_date, unit), unsafe_allow_html=True)
        st.caption(f"{bpu} · {period_label} 기준 · 세그먼트별 트래픽 → 구매 전환")
        _funnel_segments = []
        for _fseg in ["전체", "회원", "신규"]:
            if bpu in BPU_GROUPS:
                _fseg_df = aggregate_traffic(df_traffic, BPU_GROUPS[bpu], _fseg)
            else:
                _fseg_df = df_traffic[(df_traffic["BPU"] == bpu) & (df_traffic["회원구분"] == _fseg)]
            _f_tr, _ = compute_official_total(_fseg_df, unit, selected_period_date, metric_col="트래픽")
            _f_pur, _ = compute_official_total(_fseg_df, unit, selected_period_date, metric_col="구매객수")
            _f_cmp = {
                "트래픽": metric_kpi_stats(_fseg_df, "트래픽", unit, selected_period_date),
                "구매": metric_kpi_stats(_fseg_df, "구매객수", unit, selected_period_date),
                "전환율": metric_kpi_stats(_fseg_df, "CR", unit, selected_period_date),
            }
            _funnel_segments.append((_fseg, _f_tr, _f_pur, _f_cmp))
        render_conversion_funnel_row(
            _funnel_segments, cmp_labels=[UNIT_CONFIG[unit]["prev_label"], UNIT_CONFIG[unit]["avg_label"], UNIT_CONFIG[unit]["yoy_label"]],
        )
        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

        # --- 카테고리별 거래액 (같은 매체·세그먼트·기간 기준) ---
        # 페이지 1엔 카테고리 필터가 따로 없어서, 지금 선택된 매체(bpu)+고객구분(segment)
        # 그대로에서 전 카테고리 거래액 랭킹을 보여준다 (2번 페이지의 '카테고리별 거래액
        # 비중'과 동일한 함수 재사용).
        if df_category.empty:
            st.caption("ℹ️ 카테고리 데이터가 없어서 카테고리별 거래액은 건너뛰었어요 (사이드바에서 ep_category.csv를 업로드하면 나와요).")
        else:
            _p1_cat_base = df_category
            if bpu in BPU_GROUPS:
                _p1_cat_base = _p1_cat_base[_p1_cat_base["BPU"].isin(BPU_GROUPS[bpu])]
            elif bpu != "Total":
                _p1_cat_base = _p1_cat_base[_p1_cat_base["BPU"] == bpu]
            if "회원구분" in _p1_cat_base.columns:
                _p1_cat_base = _p1_cat_base[_p1_cat_base["회원구분"] == segment]

            _p1_share_df = _p1_cat_base[(_p1_cat_base["브랜드"] == "전체") & (_p1_cat_base["카테고리"] != "전체")]
            if bpu == "Total" or bpu in BPU_GROUPS:
                _p1_share_df = _p1_share_df.groupby(["날짜", "카테고리"], as_index=False)["거래액"].sum()
            _p1_official_df = _p1_cat_base[(_p1_cat_base["카테고리"] == "전체") & (_p1_cat_base["브랜드"] == "전체")]
            if bpu == "Total" or bpu in BPU_GROUPS:
                _p1_official_df = _p1_official_df.groupby("날짜", as_index=False)["거래액"].sum()
            _p1_official_total = compute_official_total(_p1_official_df, unit, selected_period_date)

            render_revenue_ranking(
                _p1_share_df, "카테고리", unit, selected_period_date, "카테고리별 거래액",
                f"{bpu} · {segment} 기준" + _ad_tag(segment != "비회원", selected_period_date, unit),
                donut=True, official_total=_p1_official_total,
                ai_key="p1_cat_share",
                ai_context=f"실적요약 카테고리별 거래액 · {bpu} · {segment} · {unit} · 기준 {period_label}",
            )

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # 지표 추이 차트 (트래픽 지표)
        st.markdown("**EP 실적 추이**" + _ad_tag(segment != "비회원" and st.session_state.get("tr_metric", "거래액") != "트래픽"), unsafe_allow_html=True)
        tr_metric_options = ["트래픽", "거래액", "구매객수", "CR", "객단가"]
        tr_metric = st.radio(
            "지표 선택", tr_metric_options, index=tr_metric_options.index("거래액"), key="tr_metric",
            horizontal=True, label_visibility="collapsed",
        )

        # 리샘플 (전체 기간 — 전년 비교선용)
        s_raw = tr_combo.set_index("날짜")[tr_metric].sort_index()
        _agg = "sum" if (unit == "월마감" and tr_metric in {"트래픽", "거래액", "구매객수"}) else "mean"
        tr_full = metric_period_series(tr_combo, tr_metric, unit)  # CR/객단가는 분자합/분모합

        # 올해만 추출
        # 기준 일자를 작년 이전으로 골랐을 땐 그 해를 '올해' 구간으로 쓴다(안 그러면 최신 연도를
        # 기준일까지 자르다 빈 시리즈가 돼서 아래 기간 선택이 에러남)
        latest_year = int(selected_period_date.year) if selected_period_date is not None else int(tr_full.index.max().year)
        tr_series = tr_full[tr_full.index.year == latest_year]
        # 표/KPI 카드는 selected_period_date까지만 자르는데 이 차트는 최신 연도 데이터를
        # 끝까지 다 보여주고 있어서 표랑 차트 마지막 지점이 다른 값을 가리키는 버그가
        # 있었음(2번 페이지에서 먼저 발견됨) — 여기도 동일하게 자른다.
        if selected_period_date is not None and not tr_series.empty:
            tr_series = tr_series[tr_series.index <= selected_period_date]
            # 위에서 tr_full은 '전체 원본'을 먼저 리샘플(평균)한 뒤에 잘랐기 때문에, 원본이
            # 기준시점보다 더 뒤(예: 8/12)까지 있으면 마지막으로 남은 주(예: 8/10 라벨)의
            # 평균값 자체에 기준시점 이후 날짜(8/11,8/12)가 이미 섞여 들어가 있을 수 있다.
            # KPI 카드는 raw_daily를 기준시점까지 먼저 잘라서 이 문제가 없는데 차트만
            # 걸려있었음 — 마지막 지점이 진행 중인(부분) 기간이면 실제 원본을 기준시점까지
            # 자른 값으로 다시 계산해서 덮어쓴다.
            _tr_is_partial, _tr_cur_days, _ = _partial_last_period(
                s_raw[s_raw.index <= raw_cutoff_date(selected_period_date, unit)], unit
            )
            if _tr_is_partial and _tr_cur_days is not None and len(_tr_cur_days) > 0 and not tr_series.empty:
                _corrected = s_raw.loc[_tr_cur_days].mean()
                if pd.notna(_corrected):
                    tr_series.iloc[-1] = _corrected

        # 일별이면 최근 30일 + 기간 조정
        if unit == "일별":
            _default_start = max(tr_series.index.min().date(), tr_series.index.max().date() - _dt.timedelta(days=30))
            _tr_range_key = f"tr_range_{bpu}_{segment}"
            col_d, col_reset, col_y = st.columns([3, 1, 1])
            with col_d:
                follow_latest_range(_tr_range_key, tr_series.index.max().date())
                dr = st.date_input("기간", value=(_default_start, tr_series.index.max().date()),
                                   min_value=tr_series.index.min().date(), max_value=tr_series.index.max().date(),
                                   key=_tr_range_key)
            with col_reset:
                st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
                st.button(
                    "🔄 최근으로", key=f"tr_range_reset_{bpu}_{segment}", use_container_width=True,
                    on_click=_reset_date_range, args=(_tr_range_key, (_default_start, tr_series.index.max().date())),
                )
            with col_y:
                show_tr_yoy = st.checkbox("전년 비교선 표시", value=True, key="tr_yoy")
            if isinstance(dr, tuple) and len(dr) == 2:
                tr_series = tr_series[(tr_series.index >= pd.Timestamp(dr[0])) & (tr_series.index <= pd.Timestamp(dr[1]))]
        else:
            if unit == "주별":
                col_wk, col_reset, col_y = st.columns([3, 1, 1])
                tr_series = render_week_range_filter(tr_series, f"tr_{bpu}_{segment}", col_wk, col_reset)
                with col_y:
                    st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
                    show_tr_yoy = st.checkbox("전년 비교선 표시", value=True, key="tr_yoy")
            else:
                _sp1, _sp2, col_y = st.columns([3, 1, 1])
                with col_y:
                    show_tr_yoy = st.checkbox("전년 비교선 표시", value=True, key="tr_yoy")

        chart_df = pd.DataFrame({tr_metric: tr_series})

        # 전년 비교선 (동요일 364일 / 월마감은 1년)
        yoy_col_name = None
        _tr_yoy_actual_dates = None
        if show_tr_yoy and not tr_series.empty:
            if unit == "월마감":
                prev_dates = tr_series.index - pd.DateOffset(years=1)
            else:
                prev_dates = tr_series.index - pd.Timedelta(days=364)
            yoy_vals = []
            yoy_actual = []
            # 마지막 지점이 진행 중인(부분) 주/월이면, 표(KPI카드)와 똑같이 '동요일 매칭
            # 평균'으로 계산한다 — 안 그러면 '이번 주 며칠치'를 '작년 그 주 전체 평균'과
            # 비교하는 격이라 차트 비교선이 표랑 다른 값을 보여주는 문제가 있었음.
            _is_partial, _cur_days, _ = _partial_last_period(
                s_raw[s_raw.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s_raw, unit
            )
            for i, pd_date in enumerate(prev_dates):
                if _is_partial and i == len(prev_dates) - 1 and _cur_days is not None:
                    _matched = _match_mean(s_raw, [d - pd.Timedelta(days=364) for d in _cur_days])
                    yoy_vals.append(_matched)
                    yoy_actual.append(pd_date)
                elif pd_date in tr_full.index:
                    yoy_vals.append(tr_full.loc[pd_date])
                    yoy_actual.append(pd_date)
                else:
                    cand = tr_full.index[tr_full.index <= pd_date]
                    yoy_vals.append(tr_full.loc[cand[-1]] if len(cand) else None)
                    yoy_actual.append(cand[-1] if len(cand) else pd_date)
            if unit == "월별":  # 월별 = 전년 동요일 (KPI 카드와 같은 계산). 툴팁은 작년 같은 달 이름으로 표시
                _tr_src = tr_combo if selected_period_date is None else tr_combo[tr_combo["날짜"] <= raw_cutoff_date(selected_period_date, unit)]
                yoy_vals = monthly_weekday_yoy_list(_tr_src, tr_metric, tr_series.index)
                yoy_actual = [d - pd.DateOffset(years=1) for d in tr_series.index]
            yoy_label = UNIT_CONFIG[unit]["yoy_label"]
            yoy_col_name = f"{yoy_label}(전년)"
            chart_df[yoy_col_name] = yoy_vals
            _tr_yoy_actual_dates = yoy_actual

        # 금년=진한 파랑, 전년=하늘색
        render_line_chart(
            chart_df, height=350, unit=unit, yoy_actual_dates=_tr_yoy_actual_dates,
            period_notes=period_notes_for(bpu, "전체"),
        )

        _tr_start = tr_series.index.min().strftime('%Y-%m-%d')
        _tr_end = tr_series.index.max().strftime('%Y-%m-%d')
        _yoy_note = ""
        if show_tr_yoy and not tr_series.empty:
            _yoy_s = prev_dates[0].strftime('%Y-%m-%d')
            _yoy_e = prev_dates[-1].strftime('%Y-%m-%d')
            if unit in ("월별", "월마감"):  # 월말 라벨 대신 실제로 비교한 날짜 범위로
                _m_s = tr_series.index.min().replace(day=1)
                _m_e = min(tr_series.index.max(), s_raw.index.max())
                _tr_start, _tr_end = _m_s.strftime('%Y-%m-%d'), _m_e.strftime('%Y-%m-%d')
                _m_shift = pd.DateOffset(years=1) if unit == "월마감" else pd.Timedelta(days=364)
                _yoy_s, _yoy_e = (_m_s - _m_shift).strftime('%Y-%m-%d'), (_m_e - _m_shift).strftime('%Y-%m-%d')
            _yoy_note = f"<br/>전년 비교: {_yoy_s} - {_yoy_e} ({'전년 동월' if unit == '월마감' else '동요일 기준'})"
        st.markdown(
            f"<div class='chart-caption'>올해: {_tr_start} - {_tr_end}{_yoy_note}</div>",
            unsafe_allow_html=True,
        )

        # --- 지난 연도 흐름 보기 (전년 비교 없이, 과거 연도 하나만 명확하게) ---
        # "작년 10월 흐름이 이랬으니 올해 미리 대응" 목적으로 과거 연도를 보고 싶다는
        # 요청 — 처음엔 위 차트의 '기간' 선택기를 과거로도 옮길 수 있게 했었는데, 그러면
        # 지금 보는 게 금년 구간인지 과거 구간인지 한눈에 구분이 안 된다는 피드백이 있어서
        # 원복하고 이렇게 완전히 별도 영역으로 분리함 — 제목에 연도를 못박아 항상 명확하게.
        _tr_past_years = sorted(
            (y for y in tr_full.index.year.unique() if y != latest_year), reverse=True
        ) if not tr_full.empty else []
        if _tr_past_years:
            with st.expander(f"📅 지난 연도 흐름 보기 ({_tr_past_years[0]}년 등, 전년 대비 없이 그 해만)"):
                _tr_py_year = st.selectbox(
                    "조회 연도", _tr_past_years, index=0, key=f"tr_past_year_{bpu}_{segment}",
                )
                _tr_py_series = tr_full[tr_full.index.year == _tr_py_year]
                if _tr_py_series.empty:
                    st.info("해당 연도 데이터가 없습니다.")
                else:
                    st.markdown(
                        f"<div style='font-weight:700;font-size:1rem;color:#1d4ed8;margin-bottom:6px;'>"
                        f"🗓️ {_tr_py_year}년 {tr_metric} 흐름 <span style='font-weight:400;color:#6b7280;font-size:0.8rem;'>"
                        f"(전년 비교선 없음 — {_tr_py_year}년 데이터만 표시)</span></div>",
                        unsafe_allow_html=True,
                    )
                    # 지금 조회 중인 시점(selected_period_date)이 이 과거 연도로 치면 언제였는지
                    # 짚어준다 — "작년 이맘때 흐름"을 보는 목적 자체가 '지금 시점'을 기준으로
                    # 과거를 돌아보는 거라, 그 기준점이 이 단독 차트 어디쯤인지 안 보이면
                    # 흐름만 보고 지금이 어디인지 감을 못 잡는 문제가 있었음.
                    _tr_ref_date = None
                    _tr_ref_label = None
                    if selected_period_date is not None:
                        _tr_target = pd.Timestamp(selected_period_date) - pd.Timedelta(days=364 * (latest_year - _tr_py_year))
                        _tr_pos = _tr_py_series.index.get_indexer([_tr_target], method="nearest")[0]
                        _tr_ref_date = _tr_py_series.index[_tr_pos]
                        _tr_ref_word = {"일별": "동요일", "주별": "동주", "월별": "동월", "월마감": "동월"}.get(unit, "동시점")
                        _tr_ref_label = (
                            f"{make_period_label(_tr_ref_date, unit)} — {_tr_py_year}년 {_tr_ref_word} "
                            f"(올해 {period_label} 기준)"
                        )
                    render_line_chart(
                        pd.DataFrame({tr_metric: _tr_py_series}), height=300, unit=unit,
                        ref_date=_tr_ref_date, ref_label=_tr_ref_label,
                    )
                    st.markdown(
                        f"<div class='chart-caption'>{_tr_py_year}년: "
                        f"{_tr_py_series.index.min().strftime('%Y-%m-%d')} - {_tr_py_series.index.max().strftime('%Y-%m-%d')}</div>",
                        unsafe_allow_html=True,
                    )

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # 실적 요약 표 (트래픽 지표)
        # Total(EP실적 '전체' 구분)은 비상품랜딩(상품 상세를 거치지 않는 랜딩)이 트래픽에 포함돼 있고,
        # 자사/입점/e-영업1~4는 상품 페이지(기본 구분) 기준이라 포함돼 있지 않다.
        _lp_note = "비상품랜딩 포함" if bpu == "Total" else "비상품랜딩 제외"
        st.markdown(
            f"**EP 실적 요약 표**  ·  <span style='color:#6b7280;font-size:0.85rem'>{bpu}</span>"
            f"{_ad_tag(segment != '비회원', selected_period_date, unit)}"
            f"  <span style='background:#eef2ff;color:#3730a3;font-size:0.76rem;padding:1px 8px;border-radius:10px;"
            f"margin-left:4px;'>트래픽 {_lp_note}</span>",
            unsafe_allow_html=True,
        )
        body_rows = []
        prev_label = yoy_label = None
        for col_name, display_name in all_items:
            stats = metric_kpi_stats(tr_combo, col_name, unit, selected_period_date)
            if stats is None:
                body_rows.append(f"<tr><td>{display_name}</td><td>-</td><td>-</td><td>-</td></tr>")
                continue
            prev_label = stats["prev_label"]
            yoy_label = stats["yoy_label"]
            is_pct = col_name == "CR"
            val = f"{stats['current']:.1f}%" if is_pct else f"{stats['current']:,.0f}"
            body_rows.append(
                f"<tr><td class='m'>{display_name}</td><td class='v'>{val}</td>"
                f"<td class='d'>{format_delta_html(stats['prev_delta'])}{_ref_str(stats.get('prev_value'), is_pct)}</td>"
                f"<td class='d'>{format_delta_html(stats['yoy_delta'])}{_ref_str(stats.get('yoy_value'), is_pct)}</td></tr>"
            )

        # 회원UV 행 추가 (선택된 세그먼트와 무관하게 항상 표시)
        if not tr_member.empty:
            s_mem = tr_member.set_index("날짜")["트래픽"].sort_index()
            _agg_mem = "sum" if unit == "월마감" else "mean"
            series_mem = s_mem.resample(UNIT_CONFIG[unit]["rule"]).agg(_agg_mem)
            if unit == "주별":
                series_mem.index = series_mem.index - pd.Timedelta(days=6)
            elif unit == "월마감" and not series_mem.empty and s_mem.index.max() < series_mem.index[-1]:
                series_mem = series_mem.iloc[:-1]
            if not series_mem.empty:
                series_mem = series_mem[series_mem.index <= selected_period_date]
            _s_mem_raw = s_mem[s_mem.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s_mem
            stats_mem = compute_kpi_deltas(series_mem, unit, raw_daily=_s_mem_raw)
            if stats_mem is None:
                body_rows.append("<tr><td>회원UV</td><td>-</td><td>-</td><td>-</td></tr>")
            else:
                body_rows.append(
                    f"<tr><td class='m'>회원UV</td><td class='v'>{stats_mem['current']:,.0f}</td>"
                    f"<td class='d'>{format_delta_html(stats_mem['prev_delta'])}{_ref_str(stats_mem.get('prev_value'))}</td>"
                    f"<td class='d'>{format_delta_html(stats_mem['yoy_delta'])}{_ref_str(stats_mem.get('yoy_value'))}</td></tr>"
                )

        html = (
            "<table class='summary-table'>"
            f"<thead><tr><th>지표</th><th>값</th><th>{prev_label or '-'}</th><th>{yoy_label or '-'}</th></tr></thead>"
            f"<tbody>{''.join(body_rows)}</tbody></table>"
        )
        st.markdown(html, unsafe_allow_html=True)

        # --- 월마감일 때 누계 표시 ---
        if unit == "월마감" and not tr_combo.empty:
            latest_year = int(tr_combo["날짜"].max().year)
            # 선택 월이 있으면 그 월을 cutoff로, 없으면 마감 완료된 마지막 달
            _cutoff = selected_period_date
            _cutoff_month = _cutoff.month

            # 올해 누계 (1월 ~ 마감 월)
            ytd_cur = tr_combo[
                (tr_combo["날짜"] >= f"{latest_year}-01-01") &
                (tr_combo["날짜"] <= _cutoff)
            ]
            # 전년 동기간
            ytd_prev = tr_combo[
                (tr_combo["날짜"] >= f"{latest_year-1}-01-01") &
                (tr_combo["날짜"] <= f"{latest_year-1}-{_cutoff_month:02d}-{_cutoff.day:02d}")
            ]
            # 회원UV용

            st.markdown(f"<br/>", unsafe_allow_html=True)
            st.markdown(f"**📊 1~{_cutoff_month}월 누계**  ·  <span style='color:#6b7280;font-size:0.85rem'>전년 동기간 비교</span>", unsafe_allow_html=True)

            ytd_items = [
                ("트래픽", "EP UV", False),
                ("거래액", "거래액(순결제)", False),
                ("구매객수", "구매객수", False),
                ("_CR", "구매전환율(%)", True),
                ("_객단가", "객단가", False),
            ]

            ytd_rows = []
            for key, label, is_pct_ytd in ytd_items:
                if key == "_CR":
                    c_val = ytd_cur["구매객수"].sum() / ytd_cur["트래픽"].sum() * 100 if ytd_cur["트래픽"].sum() > 0 else 0
                    p_val = ytd_prev["구매객수"].sum() / ytd_prev["트래픽"].sum() * 100 if not ytd_prev.empty and ytd_prev["트래픽"].sum() > 0 else None
                    c_str = f"{c_val:.1f}%"
                    p_str = f"{p_val:.1f}%" if p_val else "-"
                elif key == "_객단가":
                    c_val = ytd_cur["거래액"].sum() / ytd_cur["구매객수"].sum() if ytd_cur["구매객수"].sum() > 0 else 0
                    p_val = ytd_prev["거래액"].sum() / ytd_prev["구매객수"].sum() if not ytd_prev.empty and ytd_prev["구매객수"].sum() > 0 else None
                    c_str = f"{c_val:,.0f}"
                    p_str = f"{p_val:,.0f}" if p_val else "-"

                else:
                    c_val = ytd_cur[key].sum()
                    p_val = ytd_prev[key].sum() if not ytd_prev.empty else None
                    c_str = f"{c_val:,.0f}"
                    p_str = f"{p_val:,.0f}" if p_val else "-"

                yoy_d = pct_delta_safe(c_val, p_val) if p_val and p_val != 0 else None
                ytd_rows.append(
                    f"<tr><td class='m'>{label}</td><td class='v'>{c_str}</td>"
                    f"<td class='v'>{p_str}</td>"
                    f"<td class='d'>{format_delta_html(yoy_d)}</td></tr>"
                )

            ytd_html = (
                "<table class='summary-table'>"
                f"<thead><tr><th>지표</th><th>{latest_year}년 누계</th>"
                f"<th>{latest_year-1}년 동기간</th><th>YoY</th></tr></thead>"
                f"<tbody>{''.join(ytd_rows)}</tbody></table>"
            )
            st.markdown(ytd_html, unsafe_allow_html=True)



    # --- 쿠폰 비용 요약 (최신월 기준, 상세는 5.쿠폰 비용 분석 페이지) ---
    if not df_coupon.empty:
        st.markdown("---")
        st.markdown("### 🎟️ 쿠폰 비용 요약" + _ad_tag(True, selected_period_date, unit), unsafe_allow_html=True)
        # 위쪽 '기준 일자/시점'과 '매체 필터'를 따른다: 기준 시점이 속한 달의 1일 ~ 기준 시점(그 기간의 끝)까지 누계.
        # (예전엔 매체·기준일과 무관하게 항상 '최신월 Total'만 보여줬음)
        _cs_cut = pd.Timestamp(raw_cutoff_date(selected_period_date, unit)) if selected_period_date is not None else df_coupon_daily["날짜"].max()
        _cs_cut = min(_cs_cut, df_coupon_daily["날짜"].max())
        _cs_start = _cs_cut.replace(day=1)
        _cs_bpus = BPU_GROUPS[bpu] if bpu in BPU_GROUPS else (["e-영업1", "e-영업2", "e-영업3", "e-영업4"] if bpu == "Total" else [bpu])
        _cs_rows = df_coupon_daily[
            df_coupon_daily["BPU"].isin(_cs_bpus) & (df_coupon_daily["날짜"] >= _cs_start) & (df_coupon_daily["날짜"] <= _cs_cut)
        ]
        _cs_by_month = _cs_rows["쿠폰할인"]
        if not _cs_by_month.empty:
            _cs_latest = _cs_start
            _cs_gmv_df = df_traffic[
                df_traffic["BPU"].isin(_cs_bpus) & (df_traffic["회원구분"] == "전체")
                & (df_traffic["날짜"] >= _cs_start) & (df_traffic["날짜"] <= _cs_cut)
            ]
            _cs_gmv_val = _cs_gmv_df["거래액"].sum()
            _cs_coupon_val = _cs_rows["쿠폰할인"].sum()
            _cs_rate = (_cs_coupon_val / _cs_gmv_val * 100) if _cs_gmv_val else None
            _cs_part = "" if _cs_cut.day == (_cs_cut + pd.offsets.MonthEnd(0)).day else f" (~{_cs_cut.day}일 누계)"
            _cs_c1, _cs_c2, _cs_c3 = st.columns(3)
            with _cs_c1:
                st.markdown(
                    f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;'>"
                    f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>{_cs_latest.strftime('%Y년 %m월')} 쿠폰할인{_cs_part}</div>"
                    f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#111827;'>{_cs_coupon_val:,.0f}</div></div>",
                    unsafe_allow_html=True,
                )
            with _cs_c2:
                st.markdown(
                    f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;'>"
                    f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>거래액({'Total' if bpu == 'Total' else bpu})</div>"
                    f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#111827;'>{_cs_gmv_val:,.0f}</div></div>"
                    if _cs_gmv_val else "<div></div>",
                    unsafe_allow_html=True,
                )
            with _cs_c3:
                st.markdown(
                    f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;'>"
                    f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>비용률</div>"
                    f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#7c3aed;'>{_cs_rate:.2f}%</div></div>"
                    if _cs_rate is not None else "<div></div>",
                    unsafe_allow_html=True,
                )
            st.caption(f"{bpu} · 기준 시점이 속한 달 기준이에요. 👉 매체별·쿠폰유형별 상세, 쿠폰명 랭킹은 사이드바 '5. 쿠폰 비용 분석' 페이지에서 볼 수 있어요.")

    st.markdown("---")
    st.markdown("### 🏢 사업부별 실적 비교" + _ad_tag(True, selected_period_date, unit), unsafe_allow_html=True)
    _bpu_cfg = UNIT_CONFIG[unit]
    st.markdown(
        f"<div class='chart-caption'>Total / e-영업1~4 / 자사 / 입점 · "
        f"<b>{unit}</b> 기준 · 기준시점: <b>{period_label}</b> · "
        f"값·{_bpu_cfg['prev_label']}·{_bpu_cfg['avg_label']}·{_bpu_cfg['yoy_label']}</div>",
        unsafe_allow_html=True,
    )
    render_bpu_comparison_table(df_traffic, unit=unit, selected_period_date=selected_period_date)

    # --- 카테고리 Top 변동 (카테고리 원본 기준 · 전 BPU + 정상/이월/입점, 전년 비교) ---
    if not df_category.empty:
        st.markdown("---")
        st.markdown("### 🗂️ 카테고리 Top 변동" + _ad_tag(True, selected_period_date, unit), unsafe_allow_html=True)
        _tv_last = df_category["날짜"].max()
        _tv_seg = segment if segment in ("전체", "회원", "신규") else "전체"
        _tv_cur, _tv_prev, _tv_partial = summary_compare_ranges(
            unit, selected_period_date if selected_period_date is not None else _tv_last, _tv_last
        )
        _tv_sum = unit == "월마감"
        _tv_notes = []
        if _tv_seg != segment:
            _tv_notes.append(f"카테고리 원본에 '{segment}' 구분이 없어 전체 기준")
        elif _tv_seg != "전체":
            _tv_notes.append(f"{_tv_seg} 기준")
        if _ff_exclude:
            _tv_notes.append("핏플랍 제외 적용")
        st.markdown(
            f"<div class='chart-caption'><b>{unit}</b> 기준 · 기준시점: <b>{period_label}</b> · "
            f"이번 {_tv_cur[0]:%Y-%m-%d} – {_tv_cur[1]:%Y-%m-%d}{' (진행 중)' if _tv_partial else ''} vs "
            f"전년 {_tv_prev[0]:%Y-%m-%d} – {_tv_prev[1]:%Y-%m-%d}"
            + (f" · {' · '.join(_tv_notes)}" if _tv_notes else "") + "</div>",
            unsafe_allow_html=True,
        )
        render_category_movers(
            category_gmv_rows(df_category, _tv_prev, _tv_cur, "sum" if _tv_sum else "mean", _tv_seg, _ff_exclude),
            caption=(
                f"증감액 단위: 백만원({'기간 합계' if _tv_sum else '일평균'}, 올해 − 작년) · 막대는 같은 카드 안에서의 변동폭 비교 · "
                "'순취소'는 이번 기간 거래액이 마이너스인 카테고리 · 비교 기준은 위 KPI 카드의 전년비와 같아요"
            ),
        )

    # ============================================================
    # 하단: EP 채널 지표 (원부매칭율/최저가율 등)
    # ============================================================
    st.markdown("---")
    st.markdown("### 🏷️ EP 채널 지표")
    st.caption(NAVER_API_NOTE)

    # 원부매칭/최저가 필터
    from utils import COL_MATCH, COL_LOWEST
    c1, c2 = st.columns(2)
    match_options = [v for v in ["Total", "매칭"] if v in df_ep[COL_MATCH].unique()]
    lowest_options = [v for v in ["Total", "최저가"] if v in df_ep[COL_LOWEST].unique()]
    match_status = c1.selectbox("원부매칭여부", match_options, index=0, key="ep_match")
    lowest_status = c2.selectbox("최저가여부", lowest_options, index=0, key="ep_lowest")

    if bpu in BPU_GROUPS:
        df_ep_combo = aggregate_ep(df_ep, BPU_GROUPS[bpu], match_status, lowest_status)
    else:
        df_ep_combo = filter_by_combo(df_ep, bpu, match_status, lowest_status)

    # 순결제비중(%) = 순결제거래액 / 총결제거래액 — 취소·반품 반영 전(총결제) 대비 반영 후(순결제)
    # 비율. 카테고리별로는 총결제 데이터가 없어서(원본에 그 구분이 없음) BPU 단위인 이
    # EP채널 섹션에서만 제공한다. aggregate_ep()가 BPU 합산 시 순결제/총결제를 이미
    # 올바르게 합산해두므로, 합산된 값 기준으로 다시 나누기만 하면 됨(비율 재평균 아님).
    if not df_ep_combo.empty and {"평균 EP 거래액(순결제)", "평균 EP 거래액(총결제)"}.issubset(df_ep_combo.columns):
        df_ep_combo = df_ep_combo.copy()
        df_ep_combo["순결제비중(%)"] = (
            df_ep_combo["평균 EP 거래액(순결제)"] / df_ep_combo["평균 EP 거래액(총결제)"] * 100
        ).mask(df_ep_combo["평균 EP 거래액(총결제)"] <= 0, 0)  # 결측(집계 누락일)은 0이 아니라 결측 그대로

    if df_ep_combo.empty:
        st.warning("선택한 조합에 데이터가 없습니다.")
    else:
        # EP 채널 지표 KPI
        # 순서 = KPI 카드·추이 지표 버튼·요약 표 순서. 자주 보는 4개(전시상품수/총결제/순결제/순결제비중)를
        # 앞에, 원부매칭·최저가 관련 4개를 뒤에 둔다.
        EP_CHANNEL_METRICS = [
            ("평균 EP 전시 상품수", "전시상품수"),
            ("평균 EP 거래액(총결제)", "거래액(총결제)"),
            ("평균 EP 거래액(순결제)", "거래액(순결제)"),
            ("순결제비중(%)", "순결제비중(%)"),
            ("원부매칭율(%)", "원부매칭율(%)"),
            ("최저가율(%)", "최저가율(%)"),
            ("평균 원부매칭 상품수", "원부매칭상품수"),
            ("평균 최저가 상품수", "최저가상품수"),
        ]

        def _render_ep_kpi_card(metric_key, display_name):
            series = resample_series(df_ep_combo, metric_key, unit).dropna()
            series = series[series.index <= selected_period_date]
            _ep_raw = df_ep_combo.set_index(COL_DATE)[metric_key].sort_index()
            _ep_raw = _ep_raw[_ep_raw.index <= raw_cutoff_date(selected_period_date, unit)]
            stats = compute_kpi_deltas(series, unit, raw_daily=_ep_raw)
            if not stats:
                return
            _is_pct = "%" in metric_key or metric_key == "신규가입율"
            val_str = f"{stats['current']:.1f}%" if _is_pct else f"{stats['current']:,.0f}"
            cfg = UNIT_CONFIG[unit]
            st.markdown(
                f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;min-height:180px;'>"
                f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>{display_name}</div>"
                f"<div style='font-size:clamp(1.05rem,1.7vw,1.5rem);white-space:nowrap;font-weight:700;color:#111827;'>{val_str}</div>"
                f"<div style='font-size:0.78rem;margin-top:6px;'>"
                f"{cfg['prev_label']} {format_delta_html(stats['prev_delta'])}{_ref_str(stats.get('prev_value'), _is_pct)}<br/>"
                f"{cfg['avg_label']} {format_delta_html(stats['avg_delta'])}{_ref_str(stats.get('avg_value'), _is_pct)}<br/>"
                f"{cfg['yoy_label']} {format_delta_html(stats['yoy_delta'])}{_ref_str(stats.get('yoy_value'), _is_pct)}"
                f"</div></div>",
                unsafe_allow_html=True,
            )

        # 카드가 8개라 한 줄에 다 넣으면 너무 좁아서 두 줄로 나눈다:
        # 윗줄 = 주요 4개(전시상품수/총결제/순결제/순결제비중), 아랫줄 = 원부매칭·최저가 관련 4개.
        _EP_KPI_ROW1 = EP_CHANNEL_METRICS[:4]
        _EP_KPI_ROW2 = EP_CHANNEL_METRICS[4:]
        ep_cols = st.columns(len(_EP_KPI_ROW1))
        for i, (metric_key, display_name) in enumerate(_EP_KPI_ROW1):
            with ep_cols[i]:
                _render_ep_kpi_card(metric_key, display_name)
        if _EP_KPI_ROW2:
            st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
            st.caption("🔗 원부매칭 · 최저가")
            ep_cols2 = st.columns(len(_EP_KPI_ROW1))
            for i, (metric_key, display_name) in enumerate(_EP_KPI_ROW2):
                with ep_cols2[i]:
                    _render_ep_kpi_card(metric_key, display_name)

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # EP 채널 지표 추이
        st.markdown("**EP 채널 추이**")
        ep_metrics_list = [m for m, _ in EP_CHANNEL_METRICS]
        ep_metric = st.radio(
            "지표", ep_metrics_list,
            index=ep_metrics_list.index("평균 EP 거래액(총결제)") if "평균 EP 거래액(총결제)" in ep_metrics_list else 0,
            key="ep_metric",
            horizontal=True, label_visibility="collapsed",
        )

        _ep_latest_year = int(last_date_ep.year)
        if unit == "일별":
            _ep_max_d = last_date_ep.date()
            _ep_min_d = _dt.date(_ep_latest_year, 1, 1)
            _ep_default_start = max(_ep_min_d, _ep_max_d - _dt.timedelta(days=30))
            _ep_range_key = f"ep_range_{bpu}_{match_status}_{lowest_status}"
            col_ed, col_ereset, col_ey = st.columns([3, 1, 1])
            with col_ed:
                follow_latest_range(_ep_range_key, _ep_max_d)
                ep_dr = st.date_input(
                    "기간", value=(_ep_default_start, _ep_max_d),
                    min_value=_ep_min_d, max_value=_ep_max_d, key=_ep_range_key,
                )
            with col_ereset:
                st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
                st.button(
                    "🔄 최근으로", key=f"ep_range_reset_{bpu}_{match_status}_{lowest_status}", use_container_width=True,
                    on_click=_reset_date_range, args=(_ep_range_key, (_ep_default_start, _ep_max_d)),
                )
            with col_ey:
                show_ep_yoy = st.checkbox("전년 비교선 표시", value=True, key="ep_yoy_cb")
            if isinstance(ep_dr, tuple) and len(ep_dr) == 2:
                _ep_date_start, _ep_date_end = ep_dr
            else:
                _ep_date_start, _ep_date_end = _ep_default_start, _ep_max_d
        else:
            _esp1, _esp2, col_ey = st.columns([3, 1, 1])
            with col_ey:
                show_ep_yoy = st.checkbox("전년 비교선 표시", value=True, key="ep_yoy_cb")
            _ep_date_start = _dt.date(_ep_latest_year, 1, 1)
            # 절대 최신 날짜(last_date_ep)가 아니라 선택된 기준시점까지만 —
            # 안 그러면 표/KPI 카드는 기준시점까지만 보여주는데 이 차트만 그 뒤 데이터까지
            # 더 보여줘서 마지막 지점 값이 서로 달라지는 버그가 있었음(다른 차트 2곳에서
            # 먼저 발견돼서 여기도 같은 패턴인지 점검함).
            _ep_date_end = selected_period_date.date() if selected_period_date is not None else last_date_ep.date()

        ep_trend, ep_yoy = main_trend_data(df_ep_combo, ep_metric, unit, show_yoy=show_ep_yoy,
                                           current_year=_ep_latest_year,
                                           date_start=_ep_date_start,
                                           date_end=_ep_date_end)

        # 지표별 이벤트(예: 11/10 트렌비 상품 추가 → 전시 상품수 증가)는 해당 지표·매체를 볼 때만 표시
        render_line_chart(ep_trend, height=350, unit=unit, extra_events=metric_events_for(ep_metric, bpu))

        st.markdown(
            f"<div class='chart-caption'>EP채널 데이터 · {bpu} / {match_status} / {lowest_status} 기준"
            f"{(' · 전년 비교선(' + ('동월' if unit == '월마감' else '동요일') + ') 포함') if show_ep_yoy else ''}</div>",
            unsafe_allow_html=True,
        )

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # --- EP 채널 요약 표 (EP실적 요약표와 동일 스타일 · 동일 비교 기준) ---
        st.markdown(f"**EP 채널 요약 표**  ·  <span style='color:#6b7280;font-size:0.85rem'>{bpu} / {match_status} / {lowest_status}</span>", unsafe_allow_html=True)

        ep_body_rows = []
        ep_prev_label = ep_yoy_label = None
        for metric_key, display_name in EP_CHANNEL_METRICS:
            series = resample_series(df_ep_combo, metric_key, unit)
            series = series[series.index <= selected_period_date] if not series.empty else series
            _ep_raw2 = df_ep_combo.set_index(COL_DATE)[metric_key].sort_index()
            _ep_raw2 = _ep_raw2[_ep_raw2.index <= raw_cutoff_date(selected_period_date, unit)]
            stats = compute_kpi_deltas(series, unit, raw_daily=_ep_raw2)
            if stats is None:
                ep_body_rows.append(f"<tr><td>{display_name}</td><td>-</td><td>-</td><td>-</td></tr>")
                continue
            ep_prev_label = stats["prev_label"]
            ep_yoy_label = stats["yoy_label"]
            _is_pct = "%" in metric_key or metric_key == "신규가입율"
            val = f"{stats['current']:.1f}%" if _is_pct else f"{stats['current']:,.0f}"
            ep_body_rows.append(
                f"<tr><td class='m'>{display_name}</td><td class='v'>{val}</td>"
                f"<td class='d'>{format_delta_html(stats['prev_delta'])}{_ref_str(stats.get('prev_value'), _is_pct)}</td>"
                f"<td class='d'>{format_delta_html(stats['yoy_delta'])}{_ref_str(stats.get('yoy_value'), _is_pct)}</td></tr>"
            )
        ep_summary_html = (
            "<table class='summary-table'>"
            f"<thead><tr><th>지표</th><th>값</th><th>{ep_prev_label or '-'}</th><th>{ep_yoy_label or '-'}</th></tr></thead>"
            f"<tbody>{''.join(ep_body_rows)}</tbody></table>"
        )
        st.markdown(ep_summary_html, unsafe_allow_html=True)


if side["page"].startswith("2."):
    # ============================================================
    # 카테고리별 실적 (카테고리 → 브랜드 드릴다운, 전년비교 가능)
    # ============================================================
    st.markdown("---")
    st.markdown("### 🗂️ 카테고리별 실적" + _ad_tag(cat_segment != "비회원" and selected_brand == "전체", selected_period_date, unit), unsafe_allow_html=True)

    if df_category.empty:
        st.info("카테고리 데이터가 없습니다. 사이드바에서 ep_category.csv를 업로드해주세요.")
    else:
        # 핏플랍(FF) 제외 여부(_ff_exclude)는 상단 고정 필터에서 이미 정해져서 넘어온다.

        # 매체필터(bpu)에 맞춰 카테고리 데이터 필터링 (자사/입점은 합산)
        if bpu in BPU_GROUPS:
            cat_bpu_df = df_category[df_category["BPU"].isin(BPU_GROUPS[bpu])]
        elif bpu == "Total":
            cat_bpu_df = df_category  # 전체 BPU 합산은 아래에서 groupby로 처리
        else:
            cat_bpu_df = df_category[df_category["BPU"] == bpu]

        # 세그먼트 필터는 상단 고정 영역에서 이미 선택됨 (cat_segment 변수 재사용)
        _has_segment = "회원구분" in df_category.columns

        # 세그먼트 필터 적용 전 원본 보관 (브랜드 랭킹은 세그먼트=전체 데이터만 있으므로 이걸 사용)
        cat_bpu_df_all_seg = cat_bpu_df

        if _has_segment:
            cat_bpu_df = cat_bpu_df[cat_bpu_df["회원구분"] == cat_segment]

        _ff_only_df = None
        if _ff_exclude:
            _ff_only_df = cat_bpu_df[(cat_bpu_df["브랜드"] == "FF") & (cat_bpu_df["카테고리"] != "전체")]
            cat_bpu_df = exclude_ff_brand(cat_bpu_df)
            cat_bpu_df_all_seg = exclude_ff_brand(cat_bpu_df_all_seg)

        # 카테고리별 거래액 요약(전기간비/평균비/전년비) — 아래쪽 '카테고리별 요약'표랑
        # 인사이트 카드(자동요약) 둘 다에서 쓸 거라 여기서 한 번만 계산해둔다.
        # 카테고리 선택 필터와 무관하게 전체 카테고리를 대상으로 함 (개요용이라서).
        _cat_summary_rows = []
        _cat_daily_df_early = cat_bpu_df[(cat_bpu_df["브랜드"] == "전체") & (cat_bpu_df["카테고리"] != "전체")]
        if bpu == "Total" or bpu in BPU_GROUPS:
            _cat_daily_df_early = _cat_daily_df_early.groupby(["날짜", "카테고리"], as_index=False)["거래액"].sum()
        else:
            _cat_daily_df_early = _cat_daily_df_early[["날짜", "카테고리", "거래액"]]
        if not _cat_daily_df_early.empty:
            _cat_cfg_early = UNIT_CONFIG[unit]
            _cat_agg_early = "sum" if unit == "월마감" else "mean"
            for cat_name, g in _cat_daily_df_early.groupby("카테고리"):
                s = g.set_index("날짜")["거래액"].sort_index()
                series = s.resample(_cat_cfg_early["rule"]).agg(_cat_agg_early)
                if unit == "주별":
                    series.index = series.index - pd.Timedelta(days=6)
                elif unit == "월마감" and not series.empty and s.index.max() < series.index[-1]:
                    series = series.iloc[:-1]
                if not series.empty:
                    series = series[series.index <= selected_period_date]
                _s_raw = s[s.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s
                stats = compute_kpi_deltas(series, unit, raw_daily=_s_raw)
                if stats is None or not stats["current"]:
                    continue
                _cat_summary_rows.append({
                    "카테고리": cat_name, "거래액": stats["current"],
                    "prev": stats["prev_delta"], "avg": stats["avg_delta"], "yoy": stats["yoy_delta"],
                    "prev_v": stats.get("prev_value"), "avg_v": stats.get("avg_value"), "yoy_v": stats.get("yoy_value"),
                })
        _cat_summary_rows.sort(key=lambda r: r["거래액"], reverse=True)

        cat_combo = cat_bpu_df[(cat_bpu_df["카테고리"] == selected_cat) & (cat_bpu_df["브랜드"] == selected_brand)]
        if (bpu == "Total" or bpu in BPU_GROUPS) and not cat_combo.empty:
            cat_combo = cat_combo.groupby("날짜", as_index=False).agg({"트래픽": "sum", "거래액": "sum", "구매객수": "sum"})
            cat_combo["CR"] = (cat_combo["구매객수"] / cat_combo["트래픽"] * 100).where(cat_combo["트래픽"] > 0, 0)
            cat_combo["객단가"] = (cat_combo["거래액"] / cat_combo["구매객수"]).where(cat_combo["구매객수"] > 0, 0)

        if cat_combo.empty:
            st.warning(f"{selected_cat} / {brand_label(selected_brand)} 조합에 데이터가 없습니다.")
        else:
            st.markdown(
                f"<div class='chart-caption'>{bpu} · <b>{selected_cat}</b> / <b>{brand_label(selected_brand)}</b> 기준</div>",
                unsafe_allow_html=True,
            )

            # --- KPI 카드 ---
            CAT_METRICS = [
                ("트래픽", "UV"),
                ("거래액", "거래액"),
                ("구매객수", "구매객수"),
                ("CR", "구매전환율(%)"),
                ("객단가", "객단가"),
            ]

            # 핏플랍 제외 중이고, 지금 보는 화면이 실제로 FF의 영향을 받는 범위(카테고리=전체/슈즈,
            # 브랜드=전체)일 때만 'FF 기여분'을 계산해서 KPI 카드에 참고용으로 같이 보여준다.
            _ff_note_df = None
            if _ff_exclude and _ff_only_df is not None and not _ff_only_df.empty and selected_brand == "전체":
                if selected_cat == "전체":
                    _ff_scope = _ff_only_df
                else:
                    _ff_scope = _ff_only_df[_ff_only_df["카테고리"] == selected_cat]
                if not _ff_scope.empty:
                    _ff_note_df = _ff_scope.groupby("날짜", as_index=False).agg(
                        {"트래픽": "sum", "거래액": "sum", "구매객수": "sum"}
                    )
                    _ff_note_df["CR"] = (_ff_note_df["구매객수"] / _ff_note_df["트래픽"] * 100).where(_ff_note_df["트래픽"] > 0)
                    _ff_note_df["객단가"] = (_ff_note_df["거래액"] / _ff_note_df["구매객수"]).where(_ff_note_df["구매객수"] > 0)

            # 1단계: 값/증감 먼저 계산 (AI payload 구성용)
            _cat_computed = {}
            _ff_computed = {}
            for col_name, display_name in CAT_METRICS:
                s = cat_combo.set_index("날짜")[col_name].sort_index()
                _agg = "sum" if (unit == "월마감" and col_name in {"트래픽", "거래액", "구매객수"}) else "mean"
                _cat_computed[display_name] = (col_name, metric_kpi_stats(cat_combo, col_name, unit, selected_period_date))

                _ff_stats = None
                # CR/객단가는 트래픽·구매객수·거래액에서 계산되는 값이라, FF 기여분을 따로
                # 표기할 필요 없음(원본 3개 지표만 보면 충분) — 여기서 계산 자체를 건너뜀.
                if _ff_note_df is not None and col_name in ("트래픽", "거래액", "구매객수"):
                    ff_s = _ff_note_df.set_index("날짜")[col_name].sort_index()
                    # 메인 시리즈(s)와 날짜 범위를 맞춘다. FF는 매출 0인 날엔 원본에 행 자체가
                    # 없을 수 있어서, 그대로 두면 FF 시리즈의 마지막 날짜가 메인보다 짧아져
                    # '진행 중인 달' 판정(cur_days)이 메인과 어긋나는 문제가 있었음.
                    ff_s = ff_s.reindex(s.index, fill_value=0)
                    ff_series = ff_s.resample(UNIT_CONFIG[unit]["rule"]).agg(_agg)
                    if unit == "주별":
                        ff_series.index = ff_series.index - pd.Timedelta(days=6)
                    elif unit == "월마감" and not ff_series.empty and ff_s.index.max() < ff_series.index[-1]:
                        ff_series = ff_series.iloc[:-1]
                    ff_series = ff_series[ff_series.index <= selected_period_date] if not ff_series.empty else ff_series
                    _ff_s_raw = ff_s[ff_s.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else ff_s
                    # compute_kpi_deltas를 그대로 재사용해서, 메인 지표와 정확히 같은 기준 시점
                    # (전기간/전년동기)의 FF 값을 뽑는다. 전년비교 기준연도(2025)에 FF가 활발했으므로,
                    # 지금(2026) 시점만 보면 0에 가깝지만 전년동기 쪽엔 값이 커질 수 있음.
                    _ff_stats = compute_kpi_deltas(ff_series, unit, raw_daily=_ff_s_raw)
                _ff_computed[display_name] = _ff_stats

            # 2단계: 인사이트 카드 (좌: 자동요약 / 우: AI·메모)
            _cfg_cat = UNIT_CONFIG[unit]
            _ai_payload_cat = []
            for display_name, (col_name, stats) in _cat_computed.items():
                if stats:
                    _is_pct_c = col_name == "CR"
                    _ai_payload_cat.append({
                        "name": display_name,
                        "value": f"{stats['current']:.1f}%" if _is_pct_c else f"{stats['current']:,.0f}",
                        "prev_label": _cfg_cat["prev_label"], "prev_delta": float(stats["prev_delta"] or 0),
                        "yoy_label": _cfg_cat["yoy_label"], "yoy_delta": float(stats["yoy_delta"] or 0),
                    })
            _ai_context_cat = (
                f"카테고리 실적 · {bpu} · {selected_cat}/{brand_label(selected_brand)} · {cat_segment} · "
                f"{unit} · 기준 {period_label}" + (" · 핏플랍제외" if _ff_exclude else "")
            )
            _memo_key_cat = (
                f"cat_summary::{bpu}::{selected_cat}::{selected_brand}::{cat_segment}::{unit}::{period_label}"
                + ("::ff제외" if _ff_exclude else "")
            )

            # KPI 카드뿐 아니라 하단 '카테고리별 요약'표 내용도 요약에 반영 —
            # 거래액 전년비 기준으로 가장 많이 오르고/내린 카테고리를 뽑는다.
            # (_cat_summary_rows는 위에서 이미 계산해둔 걸 그대로 씀 — 표와 숫자가 어긋나지 않음)
            _extra_sections_cat = []
            try:
                _cat_movers = [r for r in _cat_summary_rows if r.get("yoy") is not None]
                if len(_cat_movers) >= 2:
                    _ranked_cat = sorted(_cat_movers, key=lambda r: r["yoy"], reverse=True)
                    _top_c, _bottom_c = _ranked_cat[0], _ranked_cat[-1]
                    _cat_items = []
                    for _r, _tag in ((_top_c, "최대 상승"), (_bottom_c, "최대 하락")):
                        _cat_items.append({
                            "name": f"{_r['카테고리']} ({_tag})", "value": f"{_r['거래액']:,.0f}",
                            "yoy_label": _cfg_cat["yoy_label"], "yoy_delta": _r["yoy"],
                        })
                    if _cat_items:
                        _extra_sections_cat.append({"header": "카테고리별 거래액 톱무버", "items": _cat_items})
            except Exception:
                pass  # 요약은 보조 기능이라, 계산 중 문제가 있어도 KPI 요약은 그대로 보여준다

            _rb_sections_cat = generate_category_page_insights(_ai_payload_cat, _cfg_cat, _cat_summary_rows)

            _ai_result_cat = render_insight_card(
                _ai_payload_cat, _ai_context_cat, "cat_summary", _memo_key_cat, period_label,
                extra_sections=_extra_sections_cat, rule_based_sections=_rb_sections_cat,
            )

            # 3단계: KPI 카드 렌더링 (+ 지표별 AI 한줄 인사이트)
            cat_cols = st.columns(5)
            for i, (col_name, display_name) in enumerate(CAT_METRICS):
                with cat_cols[i]:
                    _, stats = _cat_computed[display_name]
                    if stats:
                        _is_pct = col_name == "CR"
                        val_str = f"{stats['current']:.1f}%" if _is_pct else f"{stats['current']:,.0f}"
                        cfg = UNIT_CONFIG[unit]

                        def _ff_note(v, _is_pct=_is_pct):
                            # 값이 거의 0이면(그 시점엔 FF 영향이 없으면) 표시 안 함 —
                            # 지금이 2026년이면 '현재'/전기간 쪽은 대부분 0, 전년비교 쪽(2025)에
                            # 큰 값이 나오는 게 정상 (FF는 2025-10월에 종료됐으므로)
                            if v is None or pd.isna(v) or abs(v) < 0.5:
                                return ""
                            _s = f"{v:.1f}%" if _is_pct else f"{v:,.0f}"
                            return f" <span style='color:#ef4444;font-weight:600;'>[FF {_s}]</span>"

                        _ff_stats = _ff_computed.get(display_name)
                        _ff_cur_note = _ff_note(_ff_stats["current"]) if _ff_stats else ""
                        _ff_prev_note = _ff_note(_ff_stats.get("prev_value")) if _ff_stats else ""
                        _ff_yoy_note = _ff_note(_ff_stats.get("yoy_value")) if _ff_stats else ""

                        st.markdown(
                            f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;min-height:180px;'>"
                            f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>{display_name}</div>"
                            f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#111827;'>{val_str}</div>{_ff_cur_note}"
                            f"<div style='font-size:0.76rem;margin-top:6px;'>"
                            f"{cfg['prev_label']} {format_delta_html(stats['prev_delta'])}{_ref_str(stats.get('prev_value'), _is_pct)}{_ff_prev_note}<br/>"
                            f"{cfg['yoy_label']} {format_delta_html(stats['yoy_delta'])}{_ref_str(stats.get('yoy_value'), _is_pct)}{_ff_yoy_note}"
                            f"</div></div>",
                            unsafe_allow_html=True,
                        )
                        render_metric_insight(_ai_result_cat, display_name)
                    else:
                        st.markdown(
                            f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;min-height:160px;'>"
                            f"<div style='color:#6b7280;font-size:0.8rem;'>{display_name}</div>"
                            f"<div style='font-size:1.2rem;color:#9ca3af;'>-</div></div>",
                            unsafe_allow_html=True,
                        )

            st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

            # --- 전환 퍼널 (트래픽 → 구매전환, 세그먼트별 3개 나란히) ---
            # 페이지 상단 '고객 구분'(cat_segment) 라디오와 무관하게 전체/회원/신규를
            # 한 번에 계산해서 나란히 보여준다. cat_bpu_df_all_seg는 세그먼트 필터를
            # 적용하기 '전' 원본(위에서 이미 매체+핏플랍 필터까지만 적용해서 보관해둔
            # 것)이라, 여기서 카테고리/브랜드 범위만 더 좁혀서 세그먼트별로 다시 뽑는다.
            st.markdown("**전환 퍼널**" + _ad_tag(selected_brand == "전체", selected_period_date, unit), unsafe_allow_html=True)
            st.caption(f"{bpu} · {selected_cat}/{brand_label(selected_brand)} · {period_label} 기준 · 세그먼트별 트래픽 → 구매 전환")
            _cat_funnel_segments = []
            for _fseg in ["전체", "회원", "신규"]:
                _fseg_df = cat_bpu_df_all_seg[
                    (cat_bpu_df_all_seg["카테고리"] == selected_cat) & (cat_bpu_df_all_seg["브랜드"] == selected_brand)
                ]
                if _has_segment:
                    _fseg_df = _fseg_df[_fseg_df["회원구분"] == _fseg]
                if bpu == "Total" or bpu in BPU_GROUPS:
                    _fseg_df = _fseg_df.groupby("날짜", as_index=False)[["트래픽", "구매객수"]].sum()
                _f_tr, _ = compute_official_total(_fseg_df, unit, selected_period_date, metric_col="트래픽")
                _f_pur, _ = compute_official_total(_fseg_df, unit, selected_period_date, metric_col="구매객수")
                _cat_funnel_segments.append((_fseg, _f_tr, _f_pur))
            render_conversion_funnel_row(_cat_funnel_segments)
            st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

            # 위 퍼널은 '선택한 카테고리' 하나만 보여주는데, 여기서는 전체 카테고리를 놓고
            # 어디가 가장 효율적인지(트래픽 대비 구매전환이 높은지) 비교한다. 비율 지표
            # 단순평균 금지 원칙에 따라 카테고리별로 트래픽/구매객수를 각각 합산한 뒤
            # 나눠서 계산(compute_official_total이 이미 그렇게 처리). 세그먼트는 상단
            # '고객 구분' 필터와 무관하게 '전체' 기준으로 고정 — 위 퍼널의 '전체' 카드와
            # 같은 기준이라 숫자가 서로 어긋나지 않는다.
            _eff_base_df = cat_bpu_df_all_seg[
                (cat_bpu_df_all_seg["브랜드"] == "전체") & (cat_bpu_df_all_seg["카테고리"] != "전체")
            ]
            if _has_segment:
                _eff_base_df = _eff_base_df[_eff_base_df["회원구분"] == "전체"]
            _eff_rows = []
            for _cat_name, _g in _eff_base_df.groupby("카테고리"):
                if bpu == "Total" or bpu in BPU_GROUPS:
                    _g = _g.groupby("날짜", as_index=False)[["트래픽", "구매객수"]].sum()
                _e_tr, _ = compute_official_total(_g, unit, selected_period_date, metric_col="트래픽")
                _e_pur, _ = compute_official_total(_g, unit, selected_period_date, metric_col="구매객수")
                # 트래픽이 극히 적은(하루 한두 명 수준) 카테고리는 전환율이 0%나 100%
                # 근처로 튀어서 진짜 '부진/효율' 신호처럼 보이지만 사실은 노이즈다 —
                # 최소 트래픽 기준(30) 미만은 랭킹에서 제외한다.
                if _e_tr and _e_tr >= 30 and _e_pur is not None:
                    _eff_rows.append((_cat_name, _e_tr, _e_pur, _e_pur / _e_tr * 100))
            if len(_eff_rows) >= 2:
                _eff_rows.sort(key=lambda r: r[3], reverse=True)
                _best_e, _worst_e = _eff_rows[0], _eff_rows[-1]
                _eff_body = (
                    f"<b>{_best_e[0]}</b>{_josa_ga(_best_e[0])} 구매전환율 {_best_e[3]:.1f}%로 가장 효율적이에요 "
                    f"(트래픽 {_best_e[1]:,.0f} · 구매 {_best_e[2]:,.0f}).<br>"
                    f"반대로 <b>{_worst_e[0]}</b>{_josa_eun(_worst_e[0])} {_worst_e[3]:.1f}%로 가장 부진해요 "
                    f"(트래픽 {_worst_e[1]:,.0f} · 구매 {_worst_e[2]:,.0f}) — {_emphasize('전환 동선 점검이 필요해요.')}"
                )
                render_insight_panel([{
                    "title": f"🎯 카테고리별 효율은 어디가 가장 좋은가? ({bpu} · {period_label} 기준 · 전체 세그먼트 · 트래픽 30 이상)",
                    "body": _eff_body,
                }])

            st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

            # --- 추이 차트 (전년 비교선 포함) ---
            st.markdown("**카테고리 실적 추이**" + _ad_tag(cat_segment != "비회원" and selected_brand == "전체" and st.session_state.get("cat_metric", "거래액") != "트래픽"), unsafe_allow_html=True)
            cat_metric = st.radio(
                "지표", ["트래픽", "거래액", "구매객수", "CR", "객단가"],
                index=1, key="cat_metric", horizontal=True, label_visibility="collapsed",
            )

            s_raw = cat_combo.set_index("날짜")[cat_metric].sort_index()
            _agg = "sum" if (unit == "월마감" and cat_metric in {"트래픽", "거래액", "구매객수"}) else "mean"
            cat_full = metric_period_series(cat_combo, cat_metric, unit)  # CR/객단가는 분자합/분모합

            latest_year_cat = (
                (int(selected_period_date.year) if selected_period_date is not None else int(cat_full.index.max().year))
                if not cat_full.empty else None
            )
            cat_series = cat_full[cat_full.index.year == latest_year_cat] if latest_year_cat else cat_full
            # 표(카테고리 실적 요약 표)/KPI 카드는 selected_period_date까지만 자르는데,
            # 이 차트는 그걸 안 하고 최신 연도 데이터를 끝까지 다 보여주고 있어서 표랑 차트
            # 마지막 지점이 다른 값을 가리키는 버그가 있었음 — 여기서도 동일하게 자른다.
            if selected_period_date is not None and not cat_series.empty:
                cat_series = cat_series[cat_series.index <= selected_period_date]
                # 마지막 지점이 진행 중인(부분) 주/월이면, 원본이 기준시점보다 더 뒤까지
                # 있을 때 그 평균값에 기준시점 이후 날짜가 섞여 들어가 있을 수 있다(리샘플을
                # 먼저 하고 나중에 자르는 순서라서). KPI 카드처럼 실제 원본을 기준시점까지
                # 자른 값으로 마지막 지점을 다시 계산해서 덮어쓴다.
                _cat_is_partial2, _cat_cur_days2, _ = _partial_last_period(
                    s_raw[s_raw.index <= raw_cutoff_date(selected_period_date, unit)], unit
                )
                if _cat_is_partial2 and _cat_cur_days2 is not None and len(_cat_cur_days2) > 0 and not cat_series.empty:
                    _corrected2 = s_raw.loc[_cat_cur_days2].mean()
                    if pd.notna(_corrected2):
                        cat_series.iloc[-1] = _corrected2

            if unit == "일별" and not cat_series.empty:
                _cat_max_d = cat_series.index.max().date()
                _cat_min_d = cat_series.index.min().date()
                _cat_default_start = max(_cat_min_d, _cat_max_d - _dt.timedelta(days=30))
                # 카테고리/브랜드/매체 조합마다 별도 키를 써서, 다른 조합에서 수동으로 바꾼
                # 기간이 이어서 남지 않도록 함(예전엔 키가 고정돼 있어 다른 카테고리 선택시에도
                # 이전에 봤던 기간이 그대로 남아있는 문제가 있었음)
                _cat_range_key = f"cat_range_{bpu}_{selected_cat}_{selected_brand}"
                col_cd, col_reset, col_cy = st.columns([3, 1, 1])
                with col_cd:
                    follow_latest_range(_cat_range_key, _cat_max_d)
                    cat_dr = st.date_input(
                        "기간", value=(_cat_default_start, _cat_max_d),
                        min_value=_cat_min_d, max_value=_cat_max_d, key=_cat_range_key,
                    )
                with col_reset:
                    st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
                    st.button(
                        "🔄 최근으로", key=f"cat_range_reset_{bpu}_{selected_cat}_{selected_brand}", use_container_width=True,
                        on_click=_reset_date_range, args=(_cat_range_key, (_cat_default_start, _cat_max_d)),
                    )
                with col_cy:
                    show_cat_yoy = st.checkbox("전년 비교선 표시", value=True, key="cat_yoy")
                if isinstance(cat_dr, tuple) and len(cat_dr) == 2:
                    cat_series = cat_series[(cat_series.index >= pd.Timestamp(cat_dr[0])) & (cat_series.index <= pd.Timestamp(cat_dr[1]))]
            else:
                if unit == "주별":
                    col_wk, col_reset, col_cy = st.columns([3, 1, 1])
                    cat_series = render_week_range_filter(
                        cat_series, f"cat_{bpu}_{selected_cat}_{selected_brand}", col_wk, col_reset
                    )
                    with col_cy:
                        st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
                        show_cat_yoy = st.checkbox("전년 비교선 표시", value=True, key="cat_yoy")
                else:
                    _csp1, _csp2, col_cy = st.columns([3, 1, 1])
                    with col_cy:
                        show_cat_yoy = st.checkbox("전년 비교선 표시", value=True, key="cat_yoy")

            cat_chart_df = pd.DataFrame({cat_metric: cat_series})

            _cat_yoy_actual_dates = None
            if show_cat_yoy and not cat_series.empty:
                if unit == "월마감":
                    prev_dates = cat_series.index - pd.DateOffset(years=1)
                else:
                    prev_dates = cat_series.index - pd.Timedelta(days=364)
                yoy_vals = []
                yoy_actual = []
                # 마지막 지점이 진행 중인(부분) 주/월이면 표(카테고리 실적 요약 표)와 동일하게
                # '동요일 매칭 평균'으로 계산 (이유는 페이지1의 동일 로직 주석 참고)
                _cat_is_partial, _cat_cur_days, _ = _partial_last_period(
                    s_raw[s_raw.index <= raw_cutoff_date(selected_period_date, unit)] if selected_period_date is not None else s_raw, unit
                )
                for i, pd_date in enumerate(prev_dates):
                    if _cat_is_partial and i == len(prev_dates) - 1 and _cat_cur_days is not None:
                        _matched = _match_mean(s_raw, [d - pd.Timedelta(days=364) for d in _cat_cur_days])
                        yoy_vals.append(_matched)
                        yoy_actual.append(pd_date)
                    elif pd_date in cat_full.index:
                        yoy_vals.append(cat_full.loc[pd_date])
                        yoy_actual.append(pd_date)
                    else:
                        cand = cat_full.index[cat_full.index <= pd_date]
                        yoy_vals.append(cat_full.loc[cand[-1]] if len(cand) else None)
                        yoy_actual.append(cand[-1] if len(cand) else pd_date)
                if unit == "월별":  # 월별 = 전년 동요일 (이유는 페이지1의 동일 로직 참고)
                    _cat_src = cat_combo if selected_period_date is None else cat_combo[cat_combo["날짜"] <= raw_cutoff_date(selected_period_date, unit)]
                    yoy_vals = monthly_weekday_yoy_list(_cat_src, cat_metric, cat_series.index)
                    yoy_actual = [d - pd.DateOffset(years=1) for d in cat_series.index]
                yoy_label_cat = UNIT_CONFIG[unit]["yoy_label"]
                cat_chart_df[f"{yoy_label_cat}(전년)"] = yoy_vals
                _cat_yoy_actual_dates = yoy_actual
            render_line_chart(
                cat_chart_df, height=350, unit=unit, yoy_actual_dates=_cat_yoy_actual_dates,
                period_notes=period_notes_for(bpu, selected_cat),
            )

            # --- 지난 연도 흐름 보기 (페이지1과 동일한 이유·구조) ---
            _cat_past_years = sorted(
                (y for y in cat_full.index.year.unique() if y != latest_year_cat), reverse=True
            ) if not cat_full.empty else []
            if _cat_past_years:
                with st.expander(f"📅 지난 연도 흐름 보기 ({_cat_past_years[0]}년 등, 전년 대비 없이 그 해만)"):
                    _cat_py_year = st.selectbox(
                        "조회 연도", _cat_past_years, index=0,
                        key=f"cat_past_year_{bpu}_{selected_cat}_{selected_brand}",
                    )
                    _cat_py_series = cat_full[cat_full.index.year == _cat_py_year]
                    if _cat_py_series.empty:
                        st.info("해당 연도 데이터가 없습니다.")
                    else:
                        st.markdown(
                            f"<div style='font-weight:700;font-size:1rem;color:#1d4ed8;margin-bottom:6px;'>"
                            f"🗓️ {_cat_py_year}년 {cat_metric} 흐름 <span style='font-weight:400;color:#6b7280;font-size:0.8rem;'>"
                            f"(전년 비교선 없음 — {_cat_py_year}년 데이터만 표시)</span></div>",
                            unsafe_allow_html=True,
                        )
                        # 페이지1과 동일한 이유로, 지금 조회 시점이 이 과거 연도의 언제에
                        # 해당하는지 마커로 짚어준다.
                        _cat_ref_date = None
                        _cat_ref_label = None
                        if selected_period_date is not None:
                            _cat_target = pd.Timestamp(selected_period_date) - pd.Timedelta(days=364 * (latest_year_cat - _cat_py_year))
                            _cat_pos = _cat_py_series.index.get_indexer([_cat_target], method="nearest")[0]
                            _cat_ref_date = _cat_py_series.index[_cat_pos]
                            _cat_ref_word = {"일별": "동요일", "주별": "동주", "월별": "동월", "월마감": "동월"}.get(unit, "동시점")
                            _cat_ref_label = (
                                f"{make_period_label(_cat_ref_date, unit)} — {_cat_py_year}년 {_cat_ref_word} "
                                f"(올해 {period_label} 기준)"
                            )
                        render_line_chart(
                            pd.DataFrame({cat_metric: _cat_py_series}), height=300, unit=unit,
                            ref_date=_cat_ref_date, ref_label=_cat_ref_label,
                        )
                        st.markdown(
                            f"<div class='chart-caption'>{_cat_py_year}년: "
                            f"{_cat_py_series.index.min().strftime('%Y-%m-%d')} - {_cat_py_series.index.max().strftime('%Y-%m-%d')}</div>",
                            unsafe_allow_html=True,
                        )

            st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

            # --- 카테고리 실적 요약 표 (EP실적/EP채널과 동일 스타일·기준) ---
            st.markdown(
                f"**카테고리 실적 요약 표**  ·  <span style='color:#6b7280;font-size:0.85rem'>{bpu} · {selected_cat} / {brand_label(selected_brand)}</span>"
                + _ad_tag(cat_segment != "비회원" and selected_brand == "전체", selected_period_date, unit),
                unsafe_allow_html=True,
            )
            cat_summary_rows = []
            cat_prev_label = cat_yoy_label = None
            for col_name, display_name in CAT_METRICS:
                stats2 = metric_kpi_stats(cat_combo, col_name, unit, selected_period_date)
                if stats2 is None:
                    cat_summary_rows.append(f"<tr><td>{display_name}</td><td>-</td><td>-</td><td>-</td></tr>")
                    continue
                cat_prev_label = stats2["prev_label"]
                cat_yoy_label = stats2["yoy_label"]
                _is_pct2 = col_name == "CR"
                val2 = f"{stats2['current']:.1f}%" if _is_pct2 else f"{stats2['current']:,.0f}"
                cat_summary_rows.append(
                    f"<tr><td class='m'>{display_name}</td><td class='v'>{val2}</td>"
                    f"<td class='d'>{format_delta_html(stats2['prev_delta'])}{_ref_str(stats2.get('prev_value'), _is_pct2)}</td>"
                    f"<td class='d'>{format_delta_html(stats2['yoy_delta'])}{_ref_str(stats2.get('yoy_value'), _is_pct2)}</td></tr>"
                )
            cat_summary_html = (
                "<table class='summary-table'>"
                f"<thead><tr><th>지표</th><th>값</th><th>{cat_prev_label or '-'}</th><th>{cat_yoy_label or '-'}</th></tr></thead>"
                f"<tbody>{''.join(cat_summary_rows)}</tbody></table>"
            )
            st.markdown(cat_summary_html, unsafe_allow_html=True)

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # --- 카테고리별 거래액 비중 (브랜드=전체 기준, 선택 시점까지) ---
        _share_df = cat_bpu_df[(cat_bpu_df["브랜드"] == "전체") & (cat_bpu_df["카테고리"] != "전체")]
        if bpu == "Total" or bpu in BPU_GROUPS:
            _share_df = _share_df.groupby(["날짜", "카테고리"], as_index=False)["거래액"].sum()

        # 진짜 전체값(카테고리=전체&브랜드=전체) — 개별 카테고리 합산이 아니라 이걸로 중앙에 표시
        _official_all_df = cat_bpu_df[(cat_bpu_df["카테고리"] == "전체") & (cat_bpu_df["브랜드"] == "전체")]
        if bpu == "Total" or bpu in BPU_GROUPS:
            _official_all_df = _official_all_df.groupby("날짜", as_index=False)["거래액"].sum()
        _official_cat_total = compute_official_total(_official_all_df, unit, selected_period_date)

        render_revenue_ranking(_share_df, "카테고리", unit, selected_period_date, "카테고리별 거래액 비중",
                               f"{bpu} 기준" + _ad_tag(cat_segment != "비회원", selected_period_date, unit),
                               donut=True, official_total=_official_cat_total, donut_top_n=None,
                               ai_key="cat_share", ai_context=f"카테고리별 거래액 비중 · {bpu} · {cat_segment} · {unit} · 기준 {period_label}" + (" · 핏플랍제외" if _ff_exclude else ""))

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # --- 브랜드별 거래액 랭킹 ---
        # 카테고리='전체'면 전체 브랜드 랭킹, 특정 카테고리 선택시 그 카테고리 안의 브랜드만.
        # 예전엔 "브랜드 레벨 데이터는 세그먼트=전체만 존재한다"는 가정으로 cat_bpu_df_all_seg
        # (세그먼트 필터 적용 전 원본)를 썼는데, 실제로는 브랜드 레벨에도 회원/비회원/신규/
        # 기존 데이터가 다 있어서(카테고리 도넛과 똑같이) 상단 라디오가 이 표에만 안 먹히는
        # 문제가 있었음 — cat_bpu_df(이미 cat_segment로 필터링됨)로 바꿔서 통일.
        if selected_cat == "전체":
            _brand_share_df = cat_bpu_df[(cat_bpu_df["카테고리"] == "전체") & (cat_bpu_df["브랜드"] != "전체")]
            _brand_subtitle = f"{bpu} · 전체 카테고리 기준"
        else:
            _brand_share_df = cat_bpu_df[(cat_bpu_df["카테고리"] == selected_cat) & (cat_bpu_df["브랜드"] != "전체")]
            _brand_subtitle = f"{bpu} · {selected_cat} 카테고리 기준"
        if bpu == "Total" or bpu in BPU_GROUPS:
            _brand_share_df = _brand_share_df.groupby(["날짜", "브랜드"], as_index=False)["거래액"].sum()

        # 진짜 전체값(선택한 카테고리 범위 기준, 브랜드=전체) — 브랜드 합산이 아니라 이걸로 중앙에 표시
        _official_brand_scope_df = cat_bpu_df[(cat_bpu_df["카테고리"] == selected_cat) & (cat_bpu_df["브랜드"] == "전체")]
        if "쇼검APP" in _official_brand_scope_df.columns:
            # 브랜드별 값은 쇼검 APP 합산 전 원본이라, 가운데 합계도 합산 전으로 맞춘다
            _official_brand_scope_df = _official_brand_scope_df.assign(
                거래액=_official_brand_scope_df["거래액"] - _official_brand_scope_df["쇼검APP"].fillna(0))
        if bpu == "Total" or bpu in BPU_GROUPS:
            _official_brand_scope_df = _official_brand_scope_df.groupby("날짜", as_index=False)["거래액"].sum()
        _official_brand_total = compute_official_total(_official_brand_scope_df, unit, selected_period_date)

        render_revenue_ranking(_brand_share_df, "브랜드", unit, selected_period_date, "브랜드별 거래액 랭킹", _brand_subtitle,
                               label_map=BRAND_LABELS, hide_zero=True,
                               donut=True, official_total=_official_brand_total,
                               ai_key="brand_rank", ai_context=f"브랜드별 거래액 랭킹 · {_brand_subtitle} · {unit} · 기준 {period_label}" + (" · 핏플랍제외" if _ff_exclude else ""))

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

        # --- 카테고리별 상위 상품 (거래액) ---
        # 상품(SKU) 단위 데이터가 업로드된 경우에만 표시. BPU는 다른 섹션과 동일하게
        # BPU_GROUPS(자사/입점)로 합산하고, 카테고리는 상단에서 선택한 selected_cat을 그대로 씀
        # ('전체'면 전 카테고리 통합 랭킹, 특정 카테고리면 그 안에서의 상품 랭킹).
        if df_product.empty:
            st.caption("ℹ️ 상품 단위 데이터가 없어서 '카테고리별 상위 상품'은 건너뛰었어요 — 사이드바에서 ep_product.csv를 업로드하면 볼 수 있어요.")
        else:
            _prod_df = df_product
            if bpu in BPU_GROUPS:
                _prod_df = _prod_df[_prod_df["BPU"].isin(BPU_GROUPS[bpu])]
            elif bpu != "Total":
                _prod_df = _prod_df[_prod_df["BPU"] == bpu]
            if _ff_exclude:
                _prod_df = _prod_df[_prod_df["브랜드"] != "FF"]
            if selected_cat != "전체":
                _prod_df = _prod_df[_prod_df["카테고리"] == selected_cat]
            # 상단에서 브랜드를 골랐으면 그 브랜드 상품만 (전체면 브랜드 구분 없이 통합 랭킹)
            if selected_brand != "전체":
                _prod_df = _prod_df[_prod_df["브랜드"] == selected_brand]

            # 상품(SKU) 데이터는 신규여부(Y/N)만 있고 회원/비회원 구분은 없음 —
            # 신규/기존 선택 시에만 상단 라디오(cat_segment)를 따라가고, 회원/비회원은
            # 걸러줄 방법이 없어서 전체 상품을 보여주되 안내 문구로 한계를 밝힌다.
            _prod_seg_note = None
            if cat_segment == "신규":
                _prod_df = _prod_df[_prod_df["신규여부"] == "Y"]
            elif cat_segment == "기존":
                _prod_df = _prod_df[_prod_df["신규여부"] == "N"]
            elif cat_segment in ("회원", "비회원"):
                _prod_seg_note = f"ℹ️ 상품 데이터는 회원/비회원 구분이 없어서 '{cat_segment}' 대신 전체 기준으로 표시했어요 (신규/기존 선택 시에는 구분 가능)."

            _prod_title = "카테고리별 상위 상품 (거래액)" if selected_cat == "전체" else f"{selected_cat} 상위 상품 (거래액)"
            if selected_brand != "전체":
                _prod_title = f"{brand_label(selected_brand)} 상위 상품 (거래액)"
            _prod_subtitle = _brand_subtitle if cat_segment == "전체" else f"{_brand_subtitle} · {cat_segment}"
            if selected_brand != "전체":
                _prod_subtitle += f" · {brand_label(selected_brand)} 브랜드 기준"
            render_top_products(
                _prod_df, unit, selected_period_date, _prod_title, _prod_subtitle,
                brand_label=brand_label,
            )
            if _prod_seg_note:
                st.caption(_prod_seg_note)

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

        # --- 카테고리별 트래픽 비중 (거래액 랭킹과 동일 로직, 지표만 트래픽) ---
        # 거래액 섹션(카테고리+브랜드) 다음에 트래픽 섹션(카테고리+브랜드)이 오도록,
        # 지표 단위로 묶어서 배치한다 (레벨 단위로 번갈아 나오면 헷갈린다는 피드백 반영).
        _share_df_traffic = cat_bpu_df[(cat_bpu_df["브랜드"] == "전체") & (cat_bpu_df["카테고리"] != "전체")]
        if bpu == "Total" or bpu in BPU_GROUPS:
            _share_df_traffic = _share_df_traffic.groupby(["날짜", "카테고리"], as_index=False)["트래픽"].sum()
        _official_all_df_traffic = cat_bpu_df[(cat_bpu_df["카테고리"] == "전체") & (cat_bpu_df["브랜드"] == "전체")]
        if bpu == "Total" or bpu in BPU_GROUPS:
            _official_all_df_traffic = _official_all_df_traffic.groupby("날짜", as_index=False)["트래픽"].sum()
        _official_cat_total_traffic = compute_official_total(_official_all_df_traffic, unit, selected_period_date, metric_col="트래픽")

        render_revenue_ranking(_share_df_traffic, "카테고리", unit, selected_period_date, "카테고리별 트래픽 비중", f"{bpu} 기준",
                               donut=True, official_total=_official_cat_total_traffic, donut_top_n=None,
                               metric_col="트래픽", metric_label="트래픽",
                               bar_color_cur="#ea580c", bar_color_prev="#fdba74",
                               donut_colors=["#ea580c", "#f97316", "#fb923c", "#fdba74", "#fed7aa",
                                             "#c2410c", "#9a3412", "#7c2d12", "#fef3c7", "#fde68a", "#e2e8f0"],
                               ai_key="cat_share_traffic", ai_context=f"카테고리별 트래픽 비중 · {bpu} · {cat_segment} · {unit} · 기준 {period_label}" + (" · 핏플랍제외" if _ff_exclude else ""))

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # --- 브랜드별 트래픽 랭킹 (거래액 랭킹과 동일 로직, 지표만 트래픽 — 세그먼트도
        # 위 거래액 랭킹과 같은 이유로 cat_bpu_df 사용) ---
        if selected_cat == "전체":
            _brand_share_df_traffic = cat_bpu_df[(cat_bpu_df["카테고리"] == "전체") & (cat_bpu_df["브랜드"] != "전체")]
        else:
            _brand_share_df_traffic = cat_bpu_df[(cat_bpu_df["카테고리"] == selected_cat) & (cat_bpu_df["브랜드"] != "전체")]
        if bpu == "Total" or bpu in BPU_GROUPS:
            _brand_share_df_traffic = _brand_share_df_traffic.groupby(["날짜", "브랜드"], as_index=False)["트래픽"].sum()

        _official_brand_scope_df_traffic = cat_bpu_df[(cat_bpu_df["카테고리"] == selected_cat) & (cat_bpu_df["브랜드"] == "전체")]
        if bpu == "Total" or bpu in BPU_GROUPS:
            _official_brand_scope_df_traffic = _official_brand_scope_df_traffic.groupby("날짜", as_index=False)["트래픽"].sum()
        _official_brand_total_traffic = compute_official_total(_official_brand_scope_df_traffic, unit, selected_period_date, metric_col="트래픽")

        render_revenue_ranking(_brand_share_df_traffic, "브랜드", unit, selected_period_date, "브랜드별 트래픽 랭킹", _brand_subtitle,
                               label_map=BRAND_LABELS, hide_zero=True,
                               donut=True, official_total=_official_brand_total_traffic,
                               metric_col="트래픽", metric_label="트래픽",
                               bar_color_cur="#ea580c", bar_color_prev="#fdba74",
                               donut_colors=["#ea580c", "#f97316", "#fb923c", "#fdba74", "#fed7aa",
                                             "#c2410c", "#9a3412", "#7c2d12", "#fef3c7", "#fde68a", "#e2e8f0"],
                               ai_key="brand_rank_traffic", ai_context=f"브랜드별 트래픽 랭킹 · {_brand_subtitle} · {unit} · 기준 {period_label}" + (" · 핏플랍제외" if _ff_exclude else ""))

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

        # --- 카테고리별 요약표 (조회 단위에 맞춰 전기간비/평균비/전년비) ---
        # 사이드바 조회단위(일별/주별/월별/월마감)를 그대로 따라간다 — KPI 카드와 같은
        # compute_kpi_deltas를 재사용해서 라벨(전일비/전주비/전월비 등)도 자동으로 맞춰짐.
        # 카테고리 선택 필터와 무관하게 전체 카테고리를 대상으로 함 (개요용 표라서).
        # _cat_summary_rows는 위(cat_bpu_df 확정 직후)에서 이미 계산해둔 걸 그대로 씀
        # (인사이트 카드 자동요약에서도 같은 값을 써서 숫자가 어긋나지 않게 하기 위함).
        st.markdown("**카테고리별 요약**" + _ad_tag(cat_segment != "비회원" and (st.session_state.get("cat_summary_view_mode", "단일 매체") == "단일 매체" or st.session_state.get("cat_summary_group_metric", "거래액") != "트래픽"), selected_period_date, unit), unsafe_allow_html=True)
        _cat_view_col1, _cat_view_col2 = st.columns([2, 3])
        with _cat_view_col1:
            _cat_view_mode = st.radio(
                "보기 방식", ["단일 매체", "정상·이월·입점 나란히"],
                horizontal=True, key="cat_summary_view_mode", label_visibility="collapsed",
            )

        if _cat_view_mode == "단일 매체":
            st.caption(f"{bpu} · 거래액 기준 · {unit}")
            if not _cat_summary_rows:
                st.info("거래액이 있는 카테고리가 없습니다.")
            else:
                _cat_cfg = UNIT_CONFIG[unit]
                _cat_summary_body = "".join(
                    f"<tr><td class='m'>{r['카테고리']}</td>"
                    f"<td class='v' style='text-align:right;'>{r['거래액']:,.0f}</td>"
                    f"<td style='text-align:right;'>{format_delta_html(r['prev'])}{_ref_str(r['prev_v'])}</td>"
                    f"<td style='text-align:right;'>{format_delta_html(r['avg'])}{_ref_str(r['avg_v'])}</td>"
                    f"<td style='text-align:right;'>{format_delta_html(r['yoy'])}{_ref_str(r['yoy_v'])}</td></tr>"
                    for r in _cat_summary_rows
                )
                st.markdown(
                    "<div style='overflow-x:auto;'><table class='summary-table'><thead><tr>"
                    "<th>카테고리</th><th style='text-align:right;'>거래액</th>"
                    f"<th style='text-align:right;'>{_cat_cfg['prev_label']}</th>"
                    f"<th style='text-align:right;'>{_cat_cfg['avg_label']}</th>"
                    f"<th style='text-align:right;'>{_cat_cfg['yoy_label']}</th>"
                    "</tr></thead><tbody>" + _cat_summary_body + "</tbody></table></div>",
                    unsafe_allow_html=True,
                )
                st.caption(f"ℹ️ 기준: {period_label} · 거래액이 있는 카테고리만 표시돼요.")
        else:
            # 매체 필터와 무관하게 정상(e-영업1)/이월(e-영업2)/입점(e-영업3+4) 세 그룹을
            # 항상 나란히 보여준다 — "오늘 정상 카테고리별 실적이 이월/입점이랑 비교해서
            # 어떤지 한 화면에서 보고 싶다"는 요청으로 추가함. compute_category_yoy_rows가
            # 단일 BPU만 받으므로, 입점(e3+e4)은 그 두 BPU만 추려서 BPU 라벨을 임시로
            # 하나로 합친 뒤 넘기는 방식으로 그룹 합산을 재사용한다.
            _cat_group_metric = st.radio(
                "지표", ["거래액", "트래픽", "구매객수", "CR", "객단가"],
                index=0, horizontal=True, key="cat_summary_group_metric",
            )
            _CAT_GROUPS = {"정상": ["e-영업1"], "이월": ["e-영업2"], "입점": ["e-영업3", "e-영업4"]}

            def _cat_rows_for_group(bpus, metric_col):
                if len(bpus) == 1:
                    return compute_category_yoy_rows(
                        df_category, bpus[0], cat_segment, _ff_exclude, unit, selected_period_date, metric_col=metric_col
                    )
                # 입점(e3+e4)처럼 BPU 2개를 합칠 땐, 그냥 BPU 라벨만 하나로 바꿔치기하면
                # 같은 (날짜,카테고리,브랜드,회원구분) 조합에 행이 2개(e3분, e4분) 남아서
                # compute_category_yoy_rows 내부의 resample(...).mean()이 둘을 '평균'해
                # 버려 합계가 반토막 나는 버그가 있었음 — 먼저 트래픽/거래액/구매객수를
                # 실제로 합산하고, CR/객단가는 그 합산값으로 다시 계산(비율 단순평균 금지
                # 원칙)한 뒤에 넘긴다.
                _sub = df_category[df_category["BPU"].isin(bpus)]
                _sub = _sub.groupby(["날짜", "카테고리", "브랜드", "회원구분"], as_index=False)[
                    ["트래픽", "거래액", "구매객수"]
                ].sum()
                _sub["CR"] = (_sub["구매객수"] / _sub["트래픽"] * 100).where(_sub["트래픽"] > 0, 0)
                _sub["객단가"] = (_sub["거래액"] / _sub["구매객수"]).where(_sub["구매객수"] > 0, 0)
                _sub["BPU"] = "GROUP"
                return compute_category_yoy_rows(
                    _sub, "GROUP", cat_segment, _ff_exclude, unit, selected_period_date, metric_col=metric_col
                )

            def _cat_rows_for_group_ratio(bpus, num_col, den_col, scale):
                _num = {r["카테고리"]: r for r in _cat_rows_for_group(bpus, num_col)}
                _den = {r["카테고리"]: r for r in _cat_rows_for_group(bpus, den_col)}

                def _div(nv, dv):
                    return (nv / dv * scale) if (nv is not None and dv not in (None, 0) and pd.notna(dv)) else None

                out = []
                for cat_name, n in _num.items():
                    d = _den.get(cat_name)
                    if d is None:
                        continue
                    cur = _div(n["current"], d["current"])
                    if cur is None:
                        continue
                    prev_v = _div(n.get("prev_value"), d.get("prev_value"))
                    yoy_v = _div(n.get("yoy_value"), d.get("yoy_value"))
                    out.append({
                        "카테고리": cat_name, "current": cur,
                        "prev_label": n["prev_label"], "prev_value": prev_v,
                        "prev_delta": pct_delta_safe(cur, prev_v) if prev_v else None,
                        "yoy_label": n["yoy_label"], "yoy_value": yoy_v,
                        "yoy_delta": pct_delta_safe(cur, yoy_v) if yoy_v else None,
                    })
                _head = [r for r in out if r["카테고리"] == "전체"]
                _rest = sorted([r for r in out if r["카테고리"] != "전체"], key=lambda r: r["current"], reverse=True)
                return _head + _rest

            if _cat_group_metric == "CR":
                _group_rows_fn = lambda bpus: _cat_rows_for_group_ratio(bpus, "구매객수", "트래픽", 100.0)
            elif _cat_group_metric == "객단가":
                _group_rows_fn = lambda bpus: _cat_rows_for_group_ratio(bpus, "거래액", "구매객수", 1.0)
            else:
                _group_rows_fn = lambda bpus: _cat_rows_for_group(bpus, _cat_group_metric)

            _is_pct_group = _cat_group_metric == "CR"
            _group_cols = st.columns(3)
            for _gcol, (_gname, _gbpus) in zip(_group_cols, _CAT_GROUPS.items()):
                with _gcol:
                    st.markdown(f"**{_gname}**", unsafe_allow_html=True)
                    _grows = _group_rows_fn(_gbpus)
                    if not _grows:
                        st.caption("데이터 없음")
                        continue
                    _gcfg = UNIT_CONFIG[unit]
                    _rows_html = []
                    for r in _grows:
                        _val_str = f"{r['current']:.1f}%" if _is_pct_group else f"{r['current']:,.0f}"
                        _rows_html.append(
                            f"<tr><td class='m'>{r['카테고리']}</td>"
                            f"<td class='v' style='text-align:right;'>{_val_str}</td>"
                            f"<td style='text-align:right;'>{format_delta_html(r.get('prev_delta'))}{_ref_str(r.get('prev_value'), _is_pct_group)}</td>"
                            f"<td style='text-align:right;'>{format_delta_html(r.get('yoy_delta'))}{_ref_str(r.get('yoy_value'), _is_pct_group)}</td></tr>"
                        )
                    st.markdown(
                        "<div style='overflow-x:auto;'><table class='summary-table'><thead><tr>"
                        f"<th>카테고리</th><th style='text-align:right;'>{_cat_group_metric}</th>"
                        f"<th style='text-align:right;'>{_gcfg['prev_label']}</th>"
                        f"<th style='text-align:right;'>{_gcfg['yoy_label']}</th>"
                        "</tr></thead><tbody>" + "".join(_rows_html) + "</tbody></table></div>",
                        unsafe_allow_html=True,
                    )
            st.caption(f"ℹ️ 기준: {period_label} · 매체 필터와 무관하게 정상/이월/입점 3그룹을 고정으로 보여줘요.")

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        # ── 월별 실적 비교 (26년 | 전년비 | 25년) — 지금 선택된 매체/카테고리/브랜드/
        # 세그먼트 필터 그대로 반영. 3번(종합요약) 페이지와 같은 함수 재사용. ──
        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        st.markdown("---")
        st.markdown(
            f"#### 📆 월별 실적 비교 (26년 vs 25년 · {bpu} · {selected_cat}/{brand_label(selected_brand)} · {cat_segment})"
            + _ad_tag(cat_segment != "비회원" and selected_brand == "전체"),
            unsafe_allow_html=True,
        )
        if cat_combo.empty:
            st.info("선택한 조합에 데이터가 없습니다.")
        else:
            _p2_base = cat_combo.groupby("날짜", as_index=False)[["거래액", "트래픽", "구매객수"]].sum()
            render_monthly_comparison_table(
                _p2_base, f"{bpu} · {selected_cat}/{brand_label(selected_brand)}",
                caption_extra="매체·카테고리·브랜드 필터를 바꾸면 이 표도 같이 바뀌어요.",
            )

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        st.markdown("---")

        # --- 카테고리 비교 (여러 카테고리의 실적 흐름을 한 차트에 겹쳐서) — 페이지
        # 제일 하단에 배치. 위 단일 카테고리 필터(selected_cat)와는 별개의 멀티셀렉트라서,
        # 페이지 나머지 필터·표는 안 건드리고 이 차트만 여러 카테고리를 동시에 보여준다. ---
        st.markdown("**카테고리 비교**" + _ad_tag(cat_segment != "비회원" and st.session_state.get("cat_compare_metric", "거래액") != "트래픽"), unsafe_allow_html=True)
        cat_compare_metric = st.radio(
            "지표", ["트래픽", "거래액", "구매객수", "CR", "객단가"],
            index=1, key="cat_compare_metric", horizontal=True, label_visibility="collapsed",
        )
        # 이 비교 차트는 매체 필터를 페이지와 독립적으로 고를 수 있어서, 카테고리
        # 목록도 페이지 상단 매체 기준(_cat_options_top)이 아니라 전체 카테고리
        # 원본에서 뽑는다 — 안 그러면 상단 매체엔 없고 여기서 고른 매체에만 있는
        # 카테고리가 선택지에서 아예 빠지는 문제가 생긴다.
        _cat_compare_options_all = sorted(
            c for c in df_category["카테고리"].dropna().unique() if c != "전체"
        )
        _cat_compare_default = [
            r["카테고리"] for r in _cat_summary_rows[:2] if r["카테고리"] in _cat_compare_options_all
        ]
        # 비교할 카테고리 / 매체 필터를 나란히 배치
        _cmp_col_cat, _cmp_col_bpu = st.columns([3, 1])
        with _cmp_col_cat:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>비교할 카테고리 (2~5개)</div>", unsafe_allow_html=True)
            selected_cats_compare = st.multiselect(
                "비교할 카테고리 (2~5개)", _cat_compare_options_all, default=_cat_compare_default,
                key="cat_compare_select", max_selections=5, label_visibility="collapsed",
            )
        with _cmp_col_bpu:
            # 페이지 상단 매체 필터와는 별개로, 이 비교 차트만 다른 매체 기준으로
            # 보고 싶을 때를 위해 따로 둔다.
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>매체 필터</div>", unsafe_allow_html=True)
            _cmp_bpu_label_sel = st.selectbox(
                "매체 필터", [l for l, _ in BPU_OPTIONS],
                index=[l for l, _ in BPU_OPTIONS].index(_bpu_label_sel),
                key="cat_compare_bpu", label_visibility="collapsed",
            )
        bpu_compare = dict(BPU_OPTIONS)[_cmp_bpu_label_sel]
        if bpu_compare in BPU_GROUPS:
            _cmp_bpu_df = df_category[df_category["BPU"].isin(BPU_GROUPS[bpu_compare])]
        elif bpu_compare == "Total":
            _cmp_bpu_df = df_category
        else:
            _cmp_bpu_df = df_category[df_category["BPU"] == bpu_compare]
        if _has_segment:
            _cmp_bpu_df = _cmp_bpu_df[_cmp_bpu_df["회원구분"] == cat_segment]
        if _ff_exclude:
            _cmp_bpu_df = exclude_ff_brand(_cmp_bpu_df)

        if len(selected_cats_compare) >= 2:
            # 위 '카테고리별 요약'용 _cat_daily_df_early는 거래액 컬럼 하나뿐이라, CR/객단가처럼
            # 트래픽·구매객수가 같이 필요한 비율 지표는 못 구한다 — 여기서 세 컬럼을 다
            # 남긴 버전을 따로 만든다. 비율 지표는 날짜별 단순평균이 아니라 항상
            # 분자/분모를 먼저 더한 뒤 나눠야 하므로(비율 단순평균 금지 원칙), 리샘플
            # 전에 일자 단위로 먼저 계산해둔다.
            _cat_daily_metrics_bpu = _cmp_bpu_df[(_cmp_bpu_df["브랜드"] == "전체") & (_cmp_bpu_df["카테고리"] != "전체")]
            if bpu_compare == "Total" or bpu_compare in BPU_GROUPS:
                _cat_daily_metrics_bpu = _cat_daily_metrics_bpu.groupby(
                    ["날짜", "카테고리"], as_index=False
                )[["트래픽", "거래액", "구매객수"]].sum()
            else:
                _cat_daily_metrics_bpu = _cat_daily_metrics_bpu[["날짜", "카테고리", "트래픽", "거래액", "구매객수"]]
            if cat_compare_metric in ("CR", "객단가"):
                _cat_daily_metrics_bpu = _cat_daily_metrics_bpu.copy()
                _cat_daily_metrics_bpu["CR"] = (
                    _cat_daily_metrics_bpu["구매객수"] / _cat_daily_metrics_bpu["트래픽"] * 100
                ).where(_cat_daily_metrics_bpu["트래픽"] > 0, 0)
                _cat_daily_metrics_bpu["객단가"] = (
                    _cat_daily_metrics_bpu["거래액"] / _cat_daily_metrics_bpu["구매객수"]
                ).where(_cat_daily_metrics_bpu["구매객수"] > 0, 0)
            # 절대값 지표(트래픽/거래액/구매객수)는 월마감일 때 기간 합계, 그 외엔 일평균 —
            # 위 단일 카테고리 차트(cat_full 리샘플)와 동일한 규칙. 비율 지표(CR/객단가)는
            # 이미 일자별로 계산해뒀으니 항상 평균(=해당 기간 일별 비율의 평균)으로 묶는다.
            _cmp_agg = "sum" if (unit == "월마감" and cat_compare_metric in {"트래픽", "거래액", "구매객수"}) else "mean"

            _compare_frames = {}
            for _cname in selected_cats_compare:
                _g = _cat_daily_metrics_bpu[_cat_daily_metrics_bpu["카테고리"] == _cname]
                if _g.empty:
                    continue
                _s_raw_c = _g.set_index("날짜")[cat_compare_metric].sort_index()
                _series_c = _s_raw_c.resample(UNIT_CONFIG[unit]["rule"]).agg(_cmp_agg)
                if unit == "주별":
                    _series_c.index = _series_c.index - pd.Timedelta(days=6)
                elif unit == "월마감" and not _series_c.empty and _s_raw_c.index.max() < _series_c.index[-1]:
                    _series_c = _series_c.iloc[:-1]
                # 위 단일 카테고리 차트와 동일하게 최신 연도만 남긴다 — 안 그러면 일별/주별
                # 조회 시 2년치가 한 차트에 다 찍혀서 너무 빽빽해진다(전년 비교는 이 차트에선
                # 안 그리니, 지난해 구간을 같이 보여줄 이유도 없음).
                if not _series_c.empty:
                    _series_c = _series_c[_series_c.index.year == int(_series_c.index.max().year)]
                if selected_period_date is not None and not _series_c.empty:
                    _series_c = _series_c[_series_c.index <= selected_period_date]
                    # 마지막 지점이 진행 중인(부분) 기간이면, 위 단일 카테고리 차트와
                    # 동일하게 실제 원본 평균으로 보정한다(안 그러면 아직 안 끝난 주/달의
                    # 평균이 낮게 잡혀서 마지막 지점이 뚝 떨어져 보이는 착시가 생김).
                    _is_partial_c, _cur_days_c, _ = _partial_last_period(
                        _s_raw_c[_s_raw_c.index <= raw_cutoff_date(selected_period_date, unit)], unit
                    )
                    if _is_partial_c and _cur_days_c is not None and len(_cur_days_c) > 0:
                        _corrected_c = _s_raw_c.loc[_cur_days_c].mean()
                        if pd.notna(_corrected_c):
                            _series_c.iloc[-1] = _corrected_c
                _compare_frames[_cname] = _series_c

            if _compare_frames:
                _compare_df = pd.DataFrame(_compare_frames)
                # 조회 단위별 기간/주차 필터 — 위 단일 카테고리 차트와 동일한 UI·기본값
                # (일별=최근 30일, 주별=최근 12주). 월별/월마감은 단일 차트와 동일하게
                # 최신 연도 전체(위에서 이미 잘라둠)를 그대로 보여주고 별도 필터는 안 둔다.
                if unit == "일별" and not _compare_df.empty:
                    _cmp_max_d = _compare_df.index.max().date()
                    _cmp_min_d = _compare_df.index.min().date()
                    _cmp_default_start = max(_cmp_min_d, _cmp_max_d - _dt.timedelta(days=30))
                    _cmp_range_key = f"cat_compare_range_{bpu_compare}"
                    col_cmpd, col_cmpr = st.columns([3, 1])
                    with col_cmpd:
                        st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>기간</div>", unsafe_allow_html=True)
                        follow_latest_range(_cmp_range_key, _cmp_max_d)
                        cmp_dr = st.date_input(
                            "기간", value=(_cmp_default_start, _cmp_max_d),
                            min_value=_cmp_min_d, max_value=_cmp_max_d,
                            key=_cmp_range_key, label_visibility="collapsed",
                        )
                    with col_cmpr:
                        st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
                        st.button(
                            "🔄 최근으로", key=f"{_cmp_range_key}_reset", use_container_width=True,
                            on_click=_reset_date_range, args=(_cmp_range_key, (_cmp_default_start, _cmp_max_d)),
                        )
                    if isinstance(cmp_dr, tuple) and len(cmp_dr) == 2:
                        _compare_df = _compare_df[
                            (_compare_df.index >= pd.Timestamp(cmp_dr[0])) & (_compare_df.index <= pd.Timestamp(cmp_dr[1]))
                        ]
                elif unit == "주별" and not _compare_df.empty:
                    col_cmpw, col_cmpr = st.columns([3, 1])
                    # render_week_range_filter는 시리즈 하나를 기준으로 슬라이더를 그리고
                    # 그 범위로 자른 시리즈를 반환한다 — 첫 카테고리 열을 기준 삼아 선택
                    # 범위(날짜 인덱스)만 얻어서 전체 비교 표(_compare_df)에 동일하게 적용한다.
                    _cmp_ref_series = render_week_range_filter(
                        _compare_df.iloc[:, 0], f"cat_compare_{bpu_compare}", col_cmpw, col_cmpr,
                    )
                    _compare_df = _compare_df.loc[_cmp_ref_series.index]

                render_category_compare_chart(_compare_df, height=320, unit=unit, metric_label=cat_compare_metric)
            else:
                st.info("선택한 카테고리에 데이터가 없습니다.")
        else:
            st.caption("2개 이상 선택하면 비교 그래프가 표시돼요.")

        # ── 정상·이월에 같이 있는 브랜드 비교 (예: HZ가 정상은 빠지고 이월은 느는지) ──
        st.markdown("---")
        st.markdown("#### 🔀 정상·이월·입점에 같이 있는 브랜드 비교")
        _bb_cfg = UNIT_CONFIG[unit]
        st.caption(
            f"한 브랜드가 여러 BPU(정상 = e-영업1, 이월 = e-영업2, 입점 = e-영업3+4)에 걸쳐 있을 때 구분별 거래액과 "
            f"{_bb_cfg['yoy_label']}를 나란히 봐요. 기준: {make_period_label(selected_period_date, unit)} · 위 조회 단위·기준 시점을 따르고, "
            "세그먼트는 전체 기준(브랜드별 세그먼트 데이터가 없어서). 매체 필터와는 무관하게 전 BPU를 봐요."
        )
        _bb_src = df_category[(df_category["브랜드"] != "전체") & (df_category["브랜드"] != "입점") & (df_category["카테고리"] != "전체")]
        if "회원구분" in _bb_src.columns:
            _bb_src = _bb_src[_bb_src["회원구분"] == "전체"]
        if _ff_exclude:
            _bb_src = exclude_ff_brand(_bb_src)
        _bb_kind_of = {b: k for k, bs in KIND_BPU.items() for b in bs}
        _bb_src = _bb_src.assign(구분=_bb_src["BPU"].map(_bb_kind_of)).dropna(subset=["구분"])
        # 실제 거래가 있는 구분만 센다(빈 행만 있는 구분은 제외 — 예: 히스헤지스가 이월에 0원 행만 있는 경우)
        _bb_multi = _bb_src[_bb_src["거래액"] > 0].groupby("브랜드")["구분"].nunique()
        _bb_brands = list(_bb_multi[_bb_multi >= 2].index)
        _bb_rows = []
        for _br in _bb_brands:
            _row = {"브랜드": _br}
            for _k in KIND_ORDER + ["합계"]:
                _sub = _bb_src[_bb_src["브랜드"] == _br]
                if _k != "합계":
                    _sub = _sub[_sub["구분"] == _k]
                if _sub.empty:
                    continue
                _d = _sub.groupby("날짜", as_index=False)[["거래액", "트래픽", "구매객수"]].sum()
                _st = metric_kpi_stats(_d, "거래액", unit, selected_period_date)
                if _st is None:
                    continue
                _row[f"{_k} 올해"] = _st["current"]
                _row[f"{_k} 전년"] = _st.get("yoy_value")
                _row[f"{_k} 전년비"] = _st.get("yoy_delta")
            # 이번 기간(올해 또는 전년)에 실제 거래가 있는 구분이 2개 이상인 브랜드만
            _active = sum(1 for _k in KIND_ORDER if (_row.get(f"{_k} 올해") or 0) > 0 or (_row.get(f"{_k} 전년") or 0) > 0)
            if _active >= 2:
                _bb_rows.append(_row)
        if not _bb_rows:
            st.info("여러 구분에 걸친 브랜드가 없어요.")
        else:
            _bb_df = pd.DataFrame(_bb_rows).sort_values("합계 올해", ascending=False)
            _bb_kinds = [k for k in KIND_ORDER if f"{k} 올해" in _bb_df.columns]
            _bb_amt = {"일별": "해당일", "월마감": "월합계"}.get(unit, "일평균")

            def _bb_v(v):
                return "-" if v is None or pd.isna(v) else f"{v / 1e6:,.1f}"

            def _bb_d(v):
                return "-" if v is None or pd.isna(v) else format_delta_html(v)

            _bb_head = "<th>브랜드</th>" + "".join(
                f"<th style='text-align:right;'>{k}<br><span style='font-weight:400;font-size:0.72rem;'>올해 · 전년비</span></th>"
                for k in _bb_kinds + ["합계"]
            )
            _bb_body = "".join(
                f"<tr><td class='m'>{brand_label(r['브랜드'])}</td>" + "".join(
                    f"<td style='text-align:right;'>{_bb_v(r.get(f'{k} 올해'))} {_bb_d(r.get(f'{k} 전년비'))}</td>"
                    for k in _bb_kinds + ["합계"]
                ) + "</tr>"
                for r in _bb_df.to_dict("records")
            )
            st.markdown(
                f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr>{_bb_head}</tr></thead>"
                f"<tbody>{_bb_body}</tbody></table></div>",
                unsafe_allow_html=True,
            )
            st.caption(f"단위: 백만원({_bb_amt}, 1·2번 페이지 KPI와 같은 기준).")
            import altair as alt
            _bb_long = pd.DataFrame([
                {"브랜드": brand_label(r["브랜드"]), "구분": k, "올해": (r.get(f"{k} 올해") or 0) / 1e6,
                 "전년": (r.get(f"{k} 전년") or 0) / 1e6, "전년비(%)": r.get(f"{k} 전년비")}
                for r in _bb_df.to_dict("records") for k in _bb_kinds if pd.notna(r.get(f"{k} 올해"))
            ])
            if not _bb_long.empty:
                _bb_sel = st.multiselect(
                    "그래프에 볼 브랜드", list(_bb_long["브랜드"].unique()), default=list(_bb_long["브랜드"].unique())[:6], key="cat_bb_brands",
                )
                _bb_plot = _bb_long[_bb_long["브랜드"].isin(_bb_sel)].melt(
                    id_vars=["브랜드", "구분", "전년비(%)"], value_vars=["전년", "올해"], var_name="연도", value_name="거래액(백만원)"
                )
                if not _bb_plot.empty:
                    # 색: 구분(정상 파랑 · 이월 주황 · 입점 초록), 연도는 진하기(전년 연하게)
                    _bb_colors = {"정상": ("#bfdbfe", "#2563eb"), "이월": ("#fed7aa", "#f97316"), "입점": ("#bbf7d0", "#16a34a")}
                    _bb_present = [k for k in KIND_ORDER if k in set(_bb_plot["구분"])]
                    _bb_domain = [f"{k} {y}" for k in _bb_present for y in ("전년", "올해")]
                    _bb_plot["범례"] = _bb_plot["구분"] + " " + _bb_plot["연도"]
                    _bb_chart = alt.Chart(_bb_plot).mark_bar().encode(
                        x=alt.X("구분:N", sort=KIND_ORDER, title=None, axis=alt.Axis(labelAngle=0)),
                        xOffset=alt.XOffset("연도:N", sort=["전년", "올해"]),
                        y=alt.Y("거래액(백만원):Q", title=f"거래액(백만원, {_bb_amt})"),
                        color=alt.Color("범례:N", scale=alt.Scale(domain=_bb_domain, range=[c for k in _bb_present for c in _bb_colors[k]]),
                                        legend=alt.Legend(orient="top", title=None)),
                        tooltip=["브랜드", "구분", "연도", alt.Tooltip("거래액(백만원):Q", format=",.1f"), alt.Tooltip("전년비(%):Q", format="+.1f")],
                    ).properties(width=120, height=240).facet(
                        # 한 줄로 배치 (8개를 넘게 고르면 다음 줄로)
                        facet=alt.Facet("브랜드:N", title=None, sort=_bb_sel), columns=min(max(len(_bb_sel), 1), 8),
                        spacing=10,
                    )
                    st.altair_chart(_bb_chart, use_container_width=False)
            render_excel_download(
                _bb_df.assign(브랜드=_bb_df["브랜드"].map(brand_label)),
                f"브랜드_정상이월입점_{pd.Timestamp(selected_period_date):%Y%m%d}.xlsx", label="⬇️ 브랜드 비교 엑셀",
            )



# ============================================================
# 페이지 3: 누적 데이터 (EP실적 + EP채널 합쳐서 기간별 표)
# ============================================================
if side["page"].startswith("4."):
    st.markdown("---")
    st.markdown(
        f"<div class='chart-caption'>매체: <b>{bpu}</b> · 기간유형: <b>{cum_unit}</b> · 집계: <b>{cum_agg_mode}</b> · "
        f"고객구분: <b>{cum_segment}</b> · {cum_start} ~ {cum_end}"
        f"{' (EP채널 지표는 고객구분 구분 없이 전체 기준)' if cum_segment != '전체' else ''}</div>",
        unsafe_allow_html=True,
    )
    _agg_func = "sum" if cum_agg_mode == "누적" else "mean"

    # --- EP실적 부분 (트래픽/거래액/구매객수는 합계 가능, CR/객단가는 합계 기반 재계산) ---
    if bpu in BPU_GROUPS:
        _cum_tr = aggregate_traffic(df_traffic, BPU_GROUPS[bpu], cum_segment)
    else:
        _cum_tr = df_traffic[(df_traffic["BPU"] == bpu) & (df_traffic["회원구분"] == cum_segment)]

    tr_table_rows = {}
    if not _cum_tr.empty:
        base_series = {}
        for base_metric in ["트래픽", "거래액", "구매객수"]:
            s = _cum_tr.set_index("날짜")[base_metric].sort_index()
            series = s.resample(UNIT_CONFIG[cum_unit]["rule"]).agg(_agg_func)
            if cum_unit == "주별":
                series.index = series.index - pd.Timedelta(days=6)
            elif cum_unit == "월마감" and not series.empty and s.index.max() < series.index[-1]:
                series = series.iloc[:-1]
            series = _truncate_by_range(series, cum_start, cum_end, cum_unit)
            base_series[base_metric] = series
            tr_table_rows[base_metric] = series

        # 비율 지표(CR/객단가)는 일평균/누적 모드와 무관하게 항상 기간 합계 기반으로 재계산
        # (일별 비율값을 단순 평균하면 부정확 — 분자·분모를 각각 합산한 뒤 비율을 구해야 정확함)
        _sum_series = {}
        for base_metric in ["트래픽", "거래액", "구매객수"]:
            s = _cum_tr.set_index("날짜")[base_metric].sort_index()
            series_sum = s.resample(UNIT_CONFIG[cum_unit]["rule"]).sum()
            if cum_unit == "주별":
                series_sum.index = series_sum.index - pd.Timedelta(days=6)
            elif cum_unit == "월마감" and not series_sum.empty and s.index.max() < series_sum.index[-1]:
                series_sum = series_sum.iloc[:-1]
            series_sum = _truncate_by_range(series_sum, cum_start, cum_end, cum_unit)
            _sum_series[base_metric] = series_sum
        tr_table_rows["CR"] = (_sum_series["구매객수"] / _sum_series["트래픽"] * 100).replace([float("inf")], None)
        tr_table_rows["객단가"] = (_sum_series["거래액"] / _sum_series["구매객수"]).replace([float("inf")], None)

        # 비용률 = 쿠폰할인 ÷ 거래액(분자·분모 각각 기간 합계). 쿠폰 데이터는 고객구분이 없어서
        # 전체 고객구분일 때만 계산하고, 쿠폰 데이터 시작일(2025-01-01) 이전 기간은 '-'.
        if cum_segment == "전체" and not df_coupon_daily.empty:
            if bpu == "Total":
                _cum_cp = df_coupon_daily
            elif bpu in BPU_GROUPS:
                _cum_cp = df_coupon_daily[df_coupon_daily["BPU"].isin(BPU_GROUPS[bpu])]
            else:
                _cum_cp = df_coupon_daily[df_coupon_daily["BPU"] == bpu]
            _cp_s = _cum_cp.groupby("날짜")["쿠폰할인"].sum().sort_index()
            _cp_series = _cp_s.resample(UNIT_CONFIG[cum_unit]["rule"]).sum()
            if cum_unit == "주별":
                _cp_series.index = _cp_series.index - pd.Timedelta(days=6)
            _cp_series = _cp_series.reindex(_sum_series["거래액"].index)
            _cp_series[_cp_series.index < _cum_cp["날짜"].min()] = float("nan")
            tr_table_rows["비용률"] = (_cp_series / _sum_series["거래액"] * 100).where(_sum_series["거래액"] > 0)

    # --- EP채널 부분 (전시상품수 등은 모드에 따라 평균/합계, 원부매칭율/최저가율은 항상 합계기반 재계산) ---
    if bpu in BPU_GROUPS:
        _cum_ep = aggregate_ep(df_ep, BPU_GROUPS[bpu], "Total", "Total")
    elif bpu == "Total":
        _cum_ep = df_ep[(df_ep[COL_BPU] == "Total") & (df_ep[COL_MATCH] == "Total") & (df_ep[COL_LOWEST] == "Total")]
    else:
        _cum_ep = df_ep[(df_ep[COL_BPU] == bpu) & (df_ep[COL_MATCH] == "Total") & (df_ep[COL_LOWEST] == "Total")]

    ep_table_rows = {}
    if not _cum_ep.empty:
        # 전시상품수/원부매칭상품수/최저가상품수는 그 시점의 스냅샷 성격 지표라 CR/객단가·
        # 원부매칭율/최저가율과 마찬가지로 집계 모드(일평균/누적)와 무관하게 항상 평균으로
        # 계산한다 — '누적'으로 더해버리면 기간이 길어질수록 실제 전시상품수와 무관하게
        # 값이 계속 커지는 의미 없는 숫자가 됨.
        for base_metric in ["평균 EP 전시 상품수", "평균 원부매칭 상품수", "평균 최저가 상품수"]:
            s = _cum_ep.set_index(COL_DATE)[base_metric].sort_index()
            series = s.resample(UNIT_CONFIG[cum_unit]["rule"]).mean()
            if cum_unit == "주별":
                series.index = series.index - pd.Timedelta(days=6)
            elif cum_unit == "월마감" and not series.empty and s.index.max() < series.index[-1]:
                series = series.iloc[:-1]
            series = _truncate_by_range(series, cum_start, cum_end, cum_unit)
            ep_table_rows[base_metric] = series

        # 원부매칭율/최저가율은 일평균/누적 모드와 무관하게 항상 기간 합계 기반으로 재계산
        ep_base_sum = {}
        for base_metric in ["평균 EP 전시 상품수", "평균 원부매칭 상품수", "평균 최저가 상품수"]:
            s = _cum_ep.set_index(COL_DATE)[base_metric].sort_index()
            series_sum = s.resample(UNIT_CONFIG[cum_unit]["rule"]).sum()
            if cum_unit == "주별":
                series_sum.index = series_sum.index - pd.Timedelta(days=6)
            elif cum_unit == "월마감" and not series_sum.empty and s.index.max() < series_sum.index[-1]:
                series_sum = series_sum.iloc[:-1]
            series_sum = _truncate_by_range(series_sum, cum_start, cum_end, cum_unit)
            ep_base_sum[base_metric] = series_sum
        ep_table_rows["원부매칭율(%)"] = (ep_base_sum["평균 원부매칭 상품수"] / ep_base_sum["평균 EP 전시 상품수"] * 100).replace([float("inf")], None)
        ep_table_rows["최저가율(%)"] = (ep_base_sum["평균 최저가 상품수"] / ep_base_sum["평균 EP 전시 상품수"] * 100).replace([float("inf")], None)

    # --- 병합해서 표 만들기 (정렬 순서는 상단 필터로 선택) ---
    all_dates = sorted(set().union(
        *[s.index for s in tr_table_rows.values()],
        *[s.index for s in ep_table_rows.values()],
    ), reverse=(cum_sort_order == "최신순"))

    if not all_dates:
        st.info("선택한 조건에 데이터가 없습니다.")
    else:
        COLS = [
            ("트래픽", "UV", False), ("거래액", "거래액(순결제)", False), ("구매객수", "구매객수", False),
            ("CR", "구매전환율(%)", True), ("객단가", "객단가", False), ("비용률", "비용률(%)", True),
            ("원부매칭율(%)", "원부매칭율(%)", True), ("최저가율(%)", "최저가율(%)", True),
            ("평균 EP 전시 상품수", "전시상품수 (평균)", False), ("평균 원부매칭 상품수", "원부매칭상품수 (평균)", False),
            ("평균 최저가 상품수", "최저가상품수 (평균)", False),
        ]
        header_html = "<th>구분</th>" + "".join(f"<th>{label}</th>" for _, label, _ in COLS)
        body_rows = []
        export_rows = []
        for d in all_dates:
            row_label = make_period_label(d, cum_unit)
            cells = []
            export_row = {"구분": row_label}
            for key, label, is_pct in COLS:
                src = tr_table_rows.get(key, ep_table_rows.get(key))
                val = src.get(d) if src is not None and d in src.index else None
                if val is None or pd.isna(val):
                    cells.append("<td>-</td>")
                    export_row[label] = None
                elif is_pct:
                    cells.append(f"<td>{val:.1f}%</td>")
                    export_row[label] = float(val)  # 엑셀에는 반올림 없이 원본 값 그대로
                else:
                    cells.append(f"<td>{val:,.0f}</td>")
                    export_row[label] = float(val)  # 엑셀에는 반올림 없이 원본 값 그대로
            body_rows.append(f"<tr><td class='m'>{row_label}</td>{''.join(cells)}</tr>")
            export_rows.append(export_row)

        # --- 합계 행: 절대값 지표는 선택 기간 전체 합산, 비율 지표(CR/객단가/원부매칭율/
        # 최저가율)는 분자·분모를 각각 합산한 뒤 재계산한다(단순 평균 금지 원칙 그대로).
        # (엑셀 다운로드에도 포함되도록, export_rows 조립보다 먼저 계산해서 앞에 끼워넣는다.) ---
        _tot_cur_range = (
            _cum_tr[(_cum_tr["날짜"] >= pd.Timestamp(cum_start)) & (_cum_tr["날짜"] <= pd.Timestamp(cum_end))]
            if not _cum_tr.empty else pd.DataFrame()
        )
        _tot_ep_range = (
            _cum_ep[(_cum_ep[COL_DATE] >= pd.Timestamp(cum_start)) & (_cum_ep[COL_DATE] <= pd.Timestamp(cum_end))]
            if not _cum_ep.empty else pd.DataFrame()
        )
        _tot_vals = {}
        for _m in ["트래픽", "거래액", "구매객수"]:
            _tot_vals[_m] = _tot_cur_range[_m].sum() if not _tot_cur_range.empty else None
        _tot_vals["CR"] = (
            (_tot_vals["구매객수"] / _tot_vals["트래픽"] * 100)
            if _tot_vals["트래픽"] else None
        )
        _tot_vals["객단가"] = (
            (_tot_vals["거래액"] / _tot_vals["구매객수"])
            if _tot_vals["구매객수"] else None
        )
        _tot_vals["비용률"] = None
        if "비용률" in tr_table_rows and _tot_vals["거래액"]:
            _cp_rng = _cum_cp[(_cum_cp["날짜"] >= pd.Timestamp(cum_start)) & (_cum_cp["날짜"] <= pd.Timestamp(cum_end))]
            _gmv_rng = _tot_cur_range[_tot_cur_range["날짜"] >= _cum_cp["날짜"].min()]["거래액"].sum()
            if _gmv_rng:
                _tot_vals["비용률"] = _cp_rng["쿠폰할인"].sum() / _gmv_rng * 100
        # 스냅샷 지표라 합계 행도 평균으로 — 원부매칭율/최저가율 계산은 두 값 다 같은
        # 기간의 평균이라 비율(분자평균/분모평균)이 합계 기반(분자합/분모합)과 동일함.
        for _m in ["평균 EP 전시 상품수", "평균 원부매칭 상품수", "평균 최저가 상품수"]:
            _tot_vals[_m] = _tot_ep_range[_m].mean() if not _tot_ep_range.empty else None
        _tot_vals["원부매칭율(%)"] = (
            (_tot_vals["평균 원부매칭 상품수"] / _tot_vals["평균 EP 전시 상품수"] * 100)
            if _tot_vals["평균 EP 전시 상품수"] else None
        )
        _tot_vals["최저가율(%)"] = (
            (_tot_vals["평균 최저가 상품수"] / _tot_vals["평균 EP 전시 상품수"] * 100)
            if _tot_vals["평균 EP 전시 상품수"] else None
        )
        _tot_cells = []
        _tot_export_row = {"구분": "합계"}
        for key, label, is_pct in COLS:
            v = _tot_vals.get(key)
            if v is None or pd.isna(v):
                _tot_cells.append("<td>-</td>")
                _tot_export_row[label] = None
            elif is_pct:
                _tot_cells.append(f"<td>{v:.1f}%</td>")
                _tot_export_row[label] = float(v)
            else:
                _tot_cells.append(f"<td>{v:,.0f}</td>")
                _tot_export_row[label] = float(v)
        _total_row_html = f"<tr style='background:#f3f4f6;font-weight:700;'><td class='m'>합계</td>{''.join(_tot_cells)}</tr>"
        export_rows.insert(0, _tot_export_row)

        _tc1, _tc2 = st.columns([4, 1])
        with _tc1:
            st.markdown(f"**누적 데이터**  ·  <span style='color:#6b7280;font-size:0.85rem'>{len(all_dates)}개 기간</span>"
                        + _ad_tag(cum_segment != "비회원"), unsafe_allow_html=True)
        with _tc2:
            _fname = f"누적데이터_{bpu}_{cum_unit}_{cum_start}_{cum_end}.xlsx".replace(" ", "")
            render_excel_download(pd.DataFrame(export_rows), _fname)

        table_html = (
            "<div class='scroll-table total-first'><table class='summary-table'>"
            f"<thead><tr>{header_html}</tr></thead>"
            f"<tbody>{_total_row_html}{''.join(body_rows)}</tbody></table></div>"
        )
        st.markdown(table_html, unsafe_allow_html=True)
        if pd.Timestamp(cum_end) >= NAVER_API_STOP:
            st.caption(NAVER_API_NOTE)

        # 규칙 기반 자동 인사이트 — 이 페이지는 전기간비/전년비 개념이 없는 단순 누적표라
        # (표 자체에 이미 '합계' 행이 있음) 짧게 한 줄만: 선택 기간의 핵심 합계값 요약.
        if _tot_vals.get("거래액") is not None:
            _cum_body = (
                f"{cum_start} ~ {cum_end} 누적 — 트래픽 {_tot_vals.get('트래픽', 0):,.0f} · "
                f"거래액 {_tot_vals['거래액']:,.0f} · 구매객수 {_tot_vals.get('구매객수', 0):,.0f}"
            )
            if _tot_vals.get("CR") is not None:
                _cum_body += f" · CR {_tot_vals['CR']:.1f}%"
            if _tot_vals.get("객단가") is not None:
                _cum_body += f" · 객단가 {_tot_vals['객단가']:,.0f}"
            render_insight_panel([{"title": "① 이 기간 누적 실적은?", "body": _cum_body}])


# ============================================================
# 페이지 4: 누적 데이터 (카테고리)
# ============================================================
if side["page"].startswith("5."):
    st.markdown("---")
    st.markdown(
        f"<div class='chart-caption'>매체: <b>{bpu}</b> · 기간유형: <b>{cum_unit}</b> · 집계: <b>{cum_agg_mode}</b> · "
        f"고객구분: <b>{cum_segment}</b> · {cum_start} ~ {cum_end} · <b>{selected_cat}</b> / <b>{brand_label(selected_brand)}</b></div>",
        unsafe_allow_html=True,
    )
    _agg_func = "sum" if cum_agg_mode == "누적" else "mean"

    if df_category.empty:
        st.info("카테고리 데이터가 없습니다.")
    else:
        if bpu in BPU_GROUPS:
            _cum_cat_df = df_category[df_category["BPU"].isin(BPU_GROUPS[bpu])]
        elif bpu == "Total":
            _cum_cat_df = df_category
        else:
            _cum_cat_df = df_category[df_category["BPU"] == bpu]

        if "회원구분" in _cum_cat_df.columns:
            _cum_cat_df = _cum_cat_df[_cum_cat_df["회원구분"] == cum_segment]

        _cum_cat_combo = _cum_cat_df[(_cum_cat_df["카테고리"] == selected_cat) & (_cum_cat_df["브랜드"] == selected_brand)]
        if (bpu == "Total" or bpu in BPU_GROUPS) and not _cum_cat_combo.empty:
            _cum_cat_combo = _cum_cat_combo.groupby("날짜", as_index=False).agg({"트래픽": "sum", "거래액": "sum", "구매객수": "sum"})
            _cum_cat_combo["CR"] = (_cum_cat_combo["구매객수"] / _cum_cat_combo["트래픽"] * 100).where(_cum_cat_combo["트래픽"] > 0, 0)
            _cum_cat_combo["객단가"] = (_cum_cat_combo["거래액"] / _cum_cat_combo["구매객수"]).where(_cum_cat_combo["구매객수"] > 0, 0)

        if _cum_cat_combo.empty:
            st.warning(f"{selected_cat} / {brand_label(selected_brand)} 조합에 데이터가 없습니다.")
        else:
            CAT_CUM_COLS = [
                ("트래픽", "UV", False), ("거래액", "거래액", False), ("구매객수", "구매객수", False),
                ("CR", "구매전환율(%)", True), ("객단가", "객단가", False),
            ]
            cat_table_rows = {}
            # UV/거래액/구매객수는 집계 모드(일평균/누적)에 따라 평균 또는 합계
            for base_metric in ["트래픽", "거래액", "구매객수"]:
                s = _cum_cat_combo.set_index("날짜")[base_metric].sort_index()
                series = s.resample(UNIT_CONFIG[cum_unit]["rule"]).agg(_agg_func)
                if cum_unit == "주별":
                    series.index = series.index - pd.Timedelta(days=6)
                elif cum_unit == "월마감" and not series.empty and s.index.max() < series.index[-1]:
                    series = series.iloc[:-1]
                series = _truncate_by_range(series, cum_start, cum_end, cum_unit)
                cat_table_rows[base_metric] = series

            # CR/객단가는 일평균/누적 모드와 무관하게 항상 기간 합계 기반으로 재계산
            cat_base_sum = {}
            for base_metric in ["트래픽", "거래액", "구매객수"]:
                s = _cum_cat_combo.set_index("날짜")[base_metric].sort_index()
                series_sum = s.resample(UNIT_CONFIG[cum_unit]["rule"]).sum()
                if cum_unit == "주별":
                    series_sum.index = series_sum.index - pd.Timedelta(days=6)
                elif cum_unit == "월마감" and not series_sum.empty and s.index.max() < series_sum.index[-1]:
                    series_sum = series_sum.iloc[:-1]
                series_sum = _truncate_by_range(series_sum, cum_start, cum_end, cum_unit)
                cat_base_sum[base_metric] = series_sum
            cat_table_rows["CR"] = (cat_base_sum["구매객수"] / cat_base_sum["트래픽"] * 100).replace([float("inf")], None)
            cat_table_rows["객단가"] = (cat_base_sum["거래액"] / cat_base_sum["구매객수"]).replace([float("inf")], None)

            all_cat_dates = sorted(set().union(*[s.index for s in cat_table_rows.values()]), reverse=(cum_sort_order == "최신순"))
            if not all_cat_dates:
                st.info("선택한 조건에 데이터가 없습니다.")
            else:
                header_html2 = "<th>구분</th>" + "".join(f"<th>{label}</th>" for _, label, _ in CAT_CUM_COLS)
                body_rows2 = []
                export_rows2 = []
                for d in all_cat_dates:
                    row_label = make_period_label(d, cum_unit)
                    cells = []
                    export_row2 = {"구분": row_label}
                    for key, label, _is_pct in CAT_CUM_COLS:
                        val = cat_table_rows[key].get(d)
                        if val is None or pd.isna(val):
                            cells.append("<td>-</td>")
                            export_row2[label] = None
                        elif _is_pct:
                            cells.append(f"<td>{val:.1f}%</td>")
                            export_row2[label] = float(val)  # 엑셀에는 반올림 없이 원본 값 그대로
                        else:
                            cells.append(f"<td>{val:,.0f}</td>")
                            export_row2[label] = float(val)  # 엑셀에는 반올림 없이 원본 값 그대로
                    body_rows2.append(f"<tr><td class='m'>{row_label}</td>{''.join(cells)}</tr>")
                    export_rows2.append(export_row2)

                _tc3, _tc4 = st.columns([4, 1])
                with _tc3:
                    st.markdown(f"**카테고리 누적 데이터**  ·  <span style='color:#6b7280;font-size:0.85rem'>{len(all_cat_dates)}개 기간</span>"
                                + _ad_tag(cum_segment != "비회원" and selected_brand == "전체"), unsafe_allow_html=True)
                with _tc4:
                    _fname2 = f"카테고리누적데이터_{bpu}_{selected_cat}_{brand_label(selected_brand)}_{cum_unit}.xlsx".replace(" ", "")
                    render_excel_download(pd.DataFrame(export_rows2), _fname2)
                table_html2 = (
                    "<div class='scroll-table'><table class='summary-table'>"
                    f"<thead><tr>{header_html2}</tr></thead>"
                    f"<tbody>{''.join(body_rows2)}</tbody></table></div>"
                )
                st.markdown(table_html2, unsafe_allow_html=True)

                # 규칙 기반 자동 인사이트 — 4번 페이지와 동일하게 짧은 누적 합계 요약.
                try:
                    _cat_cum_gmv = cat_base_sum.get("거래액")
                    _cat_cum_uv = cat_base_sum.get("트래픽")
                    if _cat_cum_gmv is not None and not _cat_cum_gmv.empty:
                        _cat_body = f"{selected_cat}/{brand_label(selected_brand)} 누적 — 거래액 {_cat_cum_gmv.sum():,.0f}"
                        if _cat_cum_uv is not None and not _cat_cum_uv.empty:
                            _cat_body += f" · 트래픽 {_cat_cum_uv.sum():,.0f}"
                        render_insight_panel([{"title": "① 이 조합의 누적 실적은?", "body": _cat_body}])
                except Exception:
                    pass


# ============================================================
# 페이지 5: 쿠폰 비용 분석
# ============================================================
if side["page"].startswith("9."):
    st.markdown("---")

    _has_daily = not df_coupon_daily.empty

    if df_coupon.empty:
        st.info("쿠폰 데이터가 없습니다. 사이드바에서 ep_coupon_daily.csv를 업로드해주세요.")
    else:
        # 매체(coupon_bpu)·쿠폰유형(coupon_type_sel)·조회단위(coupon_unit)·기준시점(coupon_ref_ts)은
        # 모두 상단 고정 필터(사이드바 바로 아래)에서 이미 정해져서 넘어온다.

        def _bpu_gmv_source(bpu_val):
            if bpu_val in BPU_GROUPS:
                return df_traffic[(df_traffic["BPU"].isin(BPU_GROUPS[bpu_val])) & (df_traffic["회원구분"] == "전체")]
            elif bpu_val == "Total":
                return df_traffic[(df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")]
            else:
                return df_traffic[(df_traffic["BPU"] == bpu_val) & (df_traffic["회원구분"] == "전체")]

        if coupon_bpu in BPU_GROUPS:
            _cpd_sub = df_coupon_daily[df_coupon_daily["BPU"].isin(BPU_GROUPS[coupon_bpu])].copy()
        elif coupon_bpu == "Total":
            _cpd_sub = df_coupon_daily.copy()
        else:
            _cpd_sub = df_coupon_daily[df_coupon_daily["BPU"] == coupon_bpu].copy()
        if coupon_type_sel != "합산":
            _cpd_sub = _cpd_sub[_cpd_sub["쿠폰유형"] == coupon_type_sel]
        _cp_by_day = _cpd_sub.groupby("날짜")["쿠폰할인"].sum().sort_index()
        _gmv_by_day = _bpu_gmv_source(coupon_bpu).groupby("날짜")["거래액"].sum().astype("float64").sort_index()

        # ============================================================
        # 전체 시계열(_combined_full) 생성 — 아래 상단 기간필터 적용 전 원본.
        # 전기간비/전년비 조회는 항상 이 전체 시계열 기준으로 해서, 선택 구간을
        # 좁혀도 비교값을 못 찾는 일이 없게 한다.
        # ============================================================
        if coupon_unit == "월별":
            _cp_sub = df_coupon[df_coupon["BPU"] == coupon_bpu].copy()
            if coupon_type_sel != "합산":
                _cp_sub = _cp_sub[_cp_sub["쿠폰유형"] == coupon_type_sel]

            _coupon_by_month = _cp_sub.groupby("연월", as_index=False)["쿠폰할인"].sum().set_index("연월")["쿠폰할인"].sort_index()
            _gmv_by_month = _bpu_gmv_source(coupon_bpu).set_index("날짜")["거래액"].resample("MS").sum()
            _coupon_by_month.index = _coupon_by_month.index.to_period("M").to_timestamp()

            _combined_full = pd.DataFrame({"쿠폰할인": _coupon_by_month, "거래액": _gmv_by_month}).dropna(how="all")
            _combined_full["거래액"] = _combined_full["거래액"].fillna(0)
            _combined_full["쿠폰할인"] = _combined_full["쿠폰할인"].fillna(0)
            _combined_full["비용률"] = (_combined_full["쿠폰할인"] / _combined_full["거래액"] * 100).where(_combined_full["거래액"] > 0)
            _combined_full = _combined_full.sort_index()
            _period_fmt = lambda d: d.strftime("%Y년 %m월")
            _prev_label = "전월비"
            _step = pd.DateOffset(months=1)

        # ============================================================
        # 일별/주별 조회: 일자별 상세(ep_coupon_daily.csv) 사용
        # 전년비교는 동요일(364일 전) 기준 — coupon_weekday_yoy 참고 (월별/월마감은 작년 같은 달)
        # ============================================================
        else:
            _rule = "D" if coupon_unit == "일별" else "W-SUN"
            _coupon_series = _cp_by_day.resample(_rule).sum()
            _gmv_series = _bpu_gmv_source(coupon_bpu).set_index("날짜")["거래액"].resample(_rule).sum()
            if coupon_unit == "주별":
                _coupon_series.index = _coupon_series.index - pd.Timedelta(days=6)
                _gmv_series.index = _gmv_series.index - pd.Timedelta(days=6)

            _combined_full = pd.DataFrame({"쿠폰할인": _coupon_series, "거래액": _gmv_series}).dropna(how="all")
            _combined_full["거래액"] = _combined_full["거래액"].fillna(0)
            _combined_full["쿠폰할인"] = _combined_full["쿠폰할인"].fillna(0)
            _combined_full["비용률"] = (_combined_full["쿠폰할인"] / _combined_full["거래액"] * 100).where(_combined_full["거래액"] > 0)
            _combined_full = _combined_full.sort_index()
            _prev_label_txt = "전일비" if coupon_unit == "일별" else "전주비"
            _period_fmt = (lambda d: d.strftime("%Y-%m-%d")) if coupon_unit == "일별" else week_start_label
            _prev_label = _prev_label_txt
            _step = {"일별": pd.DateOffset(days=1), "주별": pd.DateOffset(weeks=1)}[coupon_unit]

        _yoy_label = "전년동월비" if coupon_unit == "월별" else "전년동요일비"

        def _cp_yoy(period):
            """그 기간의 전년 (쿠폰할인, 거래액, 비용률). 월별/월마감 = 작년 같은 달, 일별/주별 = 364일 전 같은 요일."""
            _kw = dict(
                first_date=max(df_coupon_daily["날짜"].min(), df_traffic["날짜"].min()),
                coupon_last=df_coupon_daily["날짜"].max(), gmv_last=df_traffic["날짜"].max(),
            )
            if coupon_unit == "월별":
                return coupon_month_yoy(_cp_by_day, _gmv_by_day, period, **_kw)
            return coupon_weekday_yoy(_cp_by_day, _gmv_by_day, period, coupon_unit, **_kw)

        if _combined_full.empty:
            st.warning("해당 조건에 데이터가 없습니다.")
        else:
            # ============================================================
            # 상단 고정 필터의 기준일자/기준시점(coupon_ref_ts)까지만 사용.
            # KPI 카드·쿠폰명 랭킹·전년비 비교표가 모두 "그 시점 기준"으로 표시됨.
            # 전기간비/전년비는 그 이전 데이터를 찾아야 하므로 _combined_full을 그대로 쓴다.
            # ============================================================
            _latest = coupon_ref_ts
            if _latest not in _combined_full.index:
                _cp_cand = _combined_full.index[_combined_full.index <= _latest]
                _latest = _cp_cand[-1] if len(_cp_cand) else _combined_full.index[-1]
            _combined = _combined_full[_combined_full.index <= _latest]

            if _combined.empty:
                st.warning("선택한 기준일자에 데이터가 없습니다.")
            else:
                _prev_period = _latest - _step

                _cur_coupon = _combined.loc[_latest, "쿠폰할인"]
                _cur_gmv = _combined.loc[_latest, "거래액"]
                _cur_rate = _combined.loc[_latest, "비용률"]

                def _delta_pct(cur, ref):
                    return pct_delta_safe(cur, ref)

                # 전기간비/전년비는 선택 구간 밖 값도 찾을 수 있도록 _combined_full 기준으로 조회
                _prev_coupon = _combined_full.loc[_prev_period, "쿠폰할인"] if _prev_period in _combined_full.index else None
                _prev_gmv = _combined_full.loc[_prev_period, "거래액"] if _prev_period in _combined_full.index else None
                _prev_rate = _combined_full.loc[_prev_period, "비용률"] if _prev_period in _combined_full.index else None
                # 진행 중인 주/달이면 전주비·전월비도 같은 일수끼리 (며칠치를 지난 기간 전체와 비교하지 않도록)
                _cp_full_end = raw_cutoff_date(_latest, coupon_unit)
                _cp_partial = (
                    not _cp_closed and coupon_unit in ("주별", "월별")
                    and min(df_coupon_daily["날짜"].max(), df_traffic["날짜"].max()) < _cp_full_end
                )
                if _cp_partial:
                    _prev_coupon, _prev_gmv, _prev_rate = coupon_prev_same_days(
                        _cp_by_day, _gmv_by_day, _latest, coupon_unit,
                        first_date=max(df_coupon_daily["날짜"].min(), df_traffic["날짜"].min()),
                        coupon_last=df_coupon_daily["날짜"].max(), gmv_last=df_traffic["날짜"].max(),
                    )
                _yoy_coupon, _yoy_gmv, _yoy_rate = _cp_yoy(_latest)

                _yoy_note = f" · 전년 동월: {_latest - pd.DateOffset(years=1):%Y년 %m월}" if _cp_closed and _yoy_coupon is not None else ""
                if not _cp_closed:
                    _cp_end = min(_cp_full_end, df_coupon_daily["날짜"].max())

                    def _cp_rng(d0, d1):
                        return f"{d0:%Y-%m-%d}" + (f" ~ {d1:%m-%d}" if d1 > d0 else "")

                    if _yoy_coupon is None:
                        _yoy_note = " · 전년 데이터 없음"
                    elif coupon_unit != "월별":
                        _yoy_note = f" · 전년 동요일: {_cp_rng(_latest - pd.Timedelta(days=364), _cp_end - pd.Timedelta(days=364))}"
                    elif _cp_partial:
                        _py_start = _latest - pd.DateOffset(years=1)
                        _py_end = min(_py_start + (_cp_end - _latest), _py_start + pd.offsets.MonthEnd(0))
                        _yoy_note = f" · 전년 동월: {_cp_rng(_py_start, _py_end)}"
                    else:
                        _yoy_note = f" · 전년 동월: {_latest - pd.DateOffset(years=1):%Y년 %m월}"
                    if _cp_partial and _cp_end >= _latest:
                        if _prev_coupon is not None:
                            _cp_prev_end = min(_prev_period + (_cp_end - _latest), _latest - pd.Timedelta(days=1))
                            _yoy_note = f" · {_prev_label[:-1]}: {_cp_rng(_prev_period, _cp_prev_end)}" + _yoy_note
                        _yoy_note += f" (진행 중인 {'주라' if coupon_unit == '주별' else '달이라'} {(_cp_end - _latest).days + 1}일치끼리 비교)"
                st.markdown(
                    f"<div class='chart-caption'>{coupon_bpu} · {coupon_type_sel} · {_cp_unit_label} · 기준: {_period_fmt(_latest)}{_yoy_note}"
                    f"{_ad_tag(True, _latest, coupon_unit)}</div>",
                    unsafe_allow_html=True,
                )
                kc1, kc2, kc3 = st.columns(3)
                with kc1:
                    _yoy_line = f"{_yoy_label} {format_delta_html(_delta_pct(_cur_coupon, _yoy_coupon))}{_ref_str(_yoy_coupon)}<br/>"
                    st.markdown(
                        f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;min-height:150px;'>"
                        f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>쿠폰할인</div>"
                        f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#111827;'>{_cur_coupon:,.0f}</div>"
                        f"<div style='font-size:0.76rem;margin-top:6px;'>"
                        f"{_prev_label} {format_delta_html(_delta_pct(_cur_coupon, _prev_coupon))}{_ref_str(_prev_coupon)}<br/>"
                        f"{_yoy_line}"
                        f"</div></div>", unsafe_allow_html=True,
                    )
                with kc2:
                    _yoy_line2 = f"{_yoy_label} {format_delta_html(_delta_pct(_cur_gmv, _yoy_gmv))}{_ref_str(_yoy_gmv)}<br/>"
                    st.markdown(
                        f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;min-height:150px;'>"
                        f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>거래액(기존 대시보드 기준)</div>"
                        f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#111827;'>{_cur_gmv:,.0f}</div>"
                        f"<div style='font-size:0.76rem;margin-top:6px;'>"
                        f"{_prev_label} {format_delta_html(_delta_pct(_cur_gmv, _prev_gmv))}{_ref_str(_prev_gmv)}<br/>"
                        f"{_yoy_line2}"
                        f"</div></div>", unsafe_allow_html=True,
                    )
                with kc3:
                    _rate_prev_delta = (_cur_rate - _prev_rate) if (_prev_rate is not None and pd.notna(_prev_rate) and pd.notna(_cur_rate)) else None
                    _rate_yoy_delta = (_cur_rate - _yoy_rate) if (_yoy_rate is not None and pd.notna(_yoy_rate) and pd.notna(_cur_rate)) else None
                    _yoy_line3 = f"{_yoy_label} {format_delta_html(_rate_yoy_delta) if _rate_yoy_delta is not None else '-'}p{_ref_str(_yoy_rate, True)}<br/>"
                    st.markdown(
                        f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;min-height:150px;'>"
                        f"<div style='color:#6b7280;font-size:0.8rem;margin-bottom:4px;'>비용률 (쿠폰할인/거래액)</div>"
                        f"<div style='font-size:clamp(0.95rem,1.7vw,1.4rem);white-space:nowrap;font-weight:700;color:#111827;'>{_cur_rate:.2f}%</div>"
                        f"<div style='font-size:0.76rem;margin-top:6px;'>"
                        f"{_prev_label} {format_delta_html(_rate_prev_delta) if _rate_prev_delta is not None else '-'}p{_ref_str(_prev_rate, True)}<br/>"
                        f"{_yoy_line3}"
                        f"</div></div>", unsafe_allow_html=True,
                    )

                st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

                # 쿠폰 유형별 비용률 (합산 선택시)
                if coupon_type_sel == "합산":
                    st.markdown("**쿠폰 유형별 비용률 (같은 매체·기간 기준)**" + _ad_tag(True, _latest, coupon_unit), unsafe_allow_html=True)
                    _type_rows = []
                    for _t in ["플러스", "일반"]:
                        if coupon_unit == "월별":
                            _t_src = df_coupon[(df_coupon["BPU"] == coupon_bpu) & (df_coupon["쿠폰유형"] == _t)]
                            if _t_src.empty:
                                continue
                            _t_by_period = _t_src.groupby("연월")["쿠폰할인"].sum()
                            _t_by_period.index = _t_by_period.index.to_period("M").to_timestamp()
                        else:
                            if coupon_bpu in BPU_GROUPS:
                                _t_src = df_coupon_daily[(df_coupon_daily["BPU"].isin(BPU_GROUPS[coupon_bpu])) & (df_coupon_daily["쿠폰유형"] == _t)]
                            elif coupon_bpu == "Total":
                                _t_src = df_coupon_daily[df_coupon_daily["쿠폰유형"] == _t]
                            else:
                                _t_src = df_coupon_daily[(df_coupon_daily["BPU"] == coupon_bpu) & (df_coupon_daily["쿠폰유형"] == _t)]
                            if _t_src.empty:
                                continue
                            _t_by_period = _t_src.groupby("날짜")["쿠폰할인"].sum().resample(_rule).sum()
                            if coupon_unit == "주별":
                                _t_by_period.index = _t_by_period.index - pd.Timedelta(days=6)
                        _t_cur = _t_by_period.get(_latest, 0)
                        _t_rate = (_t_cur / _cur_gmv * 100) if _cur_gmv > 0 else None
                        _type_rows.append({"쿠폰유형": _t, "쿠폰할인": _t_cur, "비용률": _t_rate})
                    _type_df = pd.DataFrame(_type_rows)
                    _tcols = st.columns(len(_type_df)) if len(_type_df) else []
                    for _i, _r in enumerate(_type_df.itertuples()):
                        with _tcols[_i]:
                            _rate_html = f"비용률 {_r.비용률:.2f}%" if _r.비용률 is not None else "비용률 -"
                            st.markdown(
                                f"<div style='background:#f8fafc;border:1px solid #e5e7eb;border-radius:8px;padding:10px 14px;'>"
                                f"<div style='font-size:0.78rem;color:#6b7280;'>{_r.쿠폰유형}</div>"
                                f"<div style='font-size:1.1rem;font-weight:700;'>{_r.쿠폰할인:,.0f}</div>"
                                f"<div style='font-size:0.85rem;color:#7c3aed;'>{_rate_html}</div>"
                                f"</div>", unsafe_allow_html=True,
                            )
                    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

                # ============================================================
                # 추이 차트: 상단 기간필터가 적용된 _combined을 기본으로 사용.
                # 일별 조회일 땐 점이 너무 많아지므로, 그래프 전용 기간(줌) 컨트롤을
                # 추가로 둔다 (기본 최근 30일 + "최근으로" 리셋 버튼).
                # ============================================================
                st.markdown(f"**{_cp_unit_label} 쿠폰할인 · 비용률 추이**" + _ad_tag(), unsafe_allow_html=True)

                # 쿠폰 그래프에서는 24년 이력은 제외한다(원본엔 있어도 전년비 계산용일 뿐) — 25년 이후만 표시.
                _CP_CHART_MIN = pd.Timestamp("2025-01-01")
                _cp_chart_min_date = max(_combined.index.min(), _CP_CHART_MIN).date()
                _chart_series = _combined[_combined.index >= _CP_CHART_MIN]
                if coupon_unit == "일별" and len(_chart_series) > 1:
                    _cp_chart_default_start = max(
                        _cp_chart_min_date, _combined.index.max().date() - _dt.timedelta(days=30)
                    )
                    _cp_chart_key = f"coupon_chart_range_{coupon_bpu}_{coupon_type_sel}"
                    _cc1, _cc2 = st.columns([2, 1])
                    with _cc1:
                        st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>그래프 기간</div>", unsafe_allow_html=True)
                        follow_latest_range(_cp_chart_key, _combined.index.max().date())
                        _cp_chart_dr = st.date_input(
                            "그래프 기간",
                            value=(_cp_chart_default_start, _combined.index.max().date()),
                            min_value=_cp_chart_min_date, max_value=_combined.index.max().date(),
                            label_visibility="collapsed", key=_cp_chart_key,
                        )
                    with _cc2:
                        st.markdown("<div style='height:1.5rem;'></div>", unsafe_allow_html=True)
                        st.button(
                            "🔄 최근으로", key=f"{_cp_chart_key}_reset", use_container_width=True,
                            on_click=_reset_date_range, args=(_cp_chart_key, (_cp_chart_default_start, _combined.index.max().date())),
                        )
                    _cp_chart_dr = stable_range(_cp_chart_key, _cp_chart_dr, (_cp_chart_default_start, _combined.index.max().date()))
                    if isinstance(_cp_chart_dr, tuple) and len(_cp_chart_dr) == 2:
                        _chart_series = _combined[
                            (_combined.index >= max(pd.Timestamp(_cp_chart_dr[0]), _CP_CHART_MIN))
                            & (_combined.index <= pd.Timestamp(_cp_chart_dr[1]))
                        ]

                import altair as alt
                _trend_df = _chart_series.copy()
                _trend_df.index.name = "연월"
                _trend_df = _trend_df.reset_index()
                _trend_df["연월_label"] = _trend_df["연월"].apply(_period_fmt)
                _month_order = _trend_df["연월_label"].tolist()
                # x축 라벨이 많으면 vega가 일부를 건너뛰는데, 앞에서부터 건너뛰면 마지막(최신) 라벨이
                # 빠져 그래프가 '지난주까지'로 보이는 문제가 있었다 — 최신 기간부터 거꾸로 일정 간격으로
                # 눈금을 지정해서 항상 마지막 기간 라벨이 보이게 한다.
                _tick_stride = max(1, -(-len(_month_order) // 14))
                _tick_vals = _month_order[::-1][::_tick_stride][::-1]
                _base = alt.Chart(_trend_df).encode(
                    x=alt.X("연월_label:O", title=None, sort=_month_order,
                            axis=alt.Axis(labelAngle=-40, values=_tick_vals))
                )
                # 막대를 클릭하면 그 날짜(구간)의 쿠폰명별 랭킹이 아래 표시되도록, 클릭
                # 선택(click selection)을 막대에 건다. 선택된 막대는 진하게, 나머지는
                # 흐리게 표시해서 "지금 뭘 클릭했는지" 눈에 보이게 한다.
                _click_sel = alt.selection_point(fields=["연월_label"], on="click", empty=True, name="clicked")
                # 막대 폭은 기간 수에 맞춰 줄인다 — 일별처럼 점이 많은데 폭을 18px로 고정하면 막대끼리 겹쳐서,
                # 클릭으로 나머지가 반투명해질 때 겹친 부분이 겹겹이 비쳐 보였다.
                _bar_px = max(2, min(18, int(900 / max(len(_trend_df), 1) * 0.75)))
                _bar = _base.mark_bar(color="#93c5fd", size=_bar_px).encode(
                    y=alt.Y("쿠폰할인:Q", title="쿠폰할인", axis=alt.Axis(format="~s")),
                    opacity=alt.condition(_click_sel, alt.value(1.0), alt.value(0.55)),
                    tooltip=[alt.Tooltip("연월_label:N", title="기간"), alt.Tooltip("쿠폰할인:Q", title="쿠폰할인", format=",.0f")],
                ).add_params(_click_sel)
                _line = _base.mark_line(color="#dc2626", strokeWidth=2, point=alt.OverlayMarkDef(size=45, filled=True)).encode(
                    y=alt.Y("비용률:Q", title="비용률(%)", axis=alt.Axis(format=".1f")),
                    tooltip=[alt.Tooltip("연월_label:N", title="기간"), alt.Tooltip("비용률:Q", title="비용률", format=".2f")],
                )
                _chart = alt.layer(_bar, _line).resolve_scale(y="independent").properties(height=350)
                _chart_click_key = f"coupon_chart_click_{coupon_bpu}_{coupon_type_sel}_{coupon_unit}"
                _cp_event = st.altair_chart(
                    _chart, use_container_width=True, on_select="rerun", key=_chart_click_key,
                )
                st.caption("💡 막대를 클릭하면 그 날짜(구간)의 쿠폰명별 할인액 랭킹을 아래에서 볼 수 있어요.")
                if coupon_unit in ("주별", "월별") and len(_trend_df):
                    _cp_last_p = pd.Timestamp(_trend_df["연월"].iloc[-1])
                    _cp_data_last = df_coupon_daily["날짜"].max()
                    if coupon_unit == "주별":
                        _cp_full_days, _cp_done_days = 7, (min(_cp_data_last, _cp_last_p + pd.Timedelta(days=6)) - _cp_last_p).days + 1
                    else:
                        _cp_month_end = _cp_last_p + pd.offsets.MonthEnd(0)
                        _cp_full_days, _cp_done_days = _cp_month_end.day, (min(_cp_data_last, _cp_month_end) - _cp_last_p).days + 1
                    if 0 < _cp_done_days < _cp_full_days:
                        st.caption(
                            f"ℹ️ 마지막 구간({_period_fmt(_cp_last_p) if coupon_unit == '주별' else _cp_last_p.strftime('%Y년 %m월')})은 "
                            f"진행 중이라 {_cp_done_days}일치만 들어있어서 막대가 작게 보여요."
                        )

                # 클릭된 막대가 있으면 그 날짜를, 없으면 기존처럼 기준시점(_latest)을 랭킹 기준으로 쓴다.
                _rank_date = _latest
                _rank_date_is_clicked = False
                try:
                    _clicked_pts = _cp_event.selection.get("clicked", []) if _cp_event else []
                except AttributeError:
                    _clicked_pts = (_cp_event or {}).get("selection", {}).get("clicked", [])
                if _clicked_pts:
                    _clicked_label = _clicked_pts[0].get("연월_label")
                    _label_to_period = dict(zip(_trend_df["연월_label"], _trend_df["연월"]))
                    if _clicked_label in _label_to_period:
                        _rank_date = _label_to_period[_clicked_label]
                        _rank_date_is_clicked = True

                _export_df = _trend_df.copy()
                _export_df["연월"] = _export_df["연월_label"]
                _export_df = _export_df.drop(columns=["연월_label"])
                render_excel_download(_export_df, f"쿠폰비용_{coupon_bpu}_{coupon_type_sel}_{coupon_unit}.xlsx")

                st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

                # 쿠폰명별 랭킹 (클릭한 날짜가 있으면 그 날짜, 없으면 기준시점 기준)
                _rank_title_suffix = " (클릭한 날짜)" if _rank_date_is_clicked else ""
                st.markdown(f"**쿠폰명별 할인액 랭킹 · {_period_fmt(_rank_date)} 기준{_rank_title_suffix}**")
                if coupon_unit == "월별":
                    if df_coupon_detail.empty:
                        st.info("쿠폰 상세 데이터가 없습니다. 사이드바에서 ep_coupon_daily.csv를 업로드해주세요.")
                        _detail_sub = None
                    else:
                        _detail_sub = df_coupon_detail[df_coupon_detail["연월"] == _rank_date]
                else:
                    if not _has_daily:
                        _detail_sub = None
                    else:
                        if coupon_unit == "일별":
                            _detail_sub = df_coupon_daily[df_coupon_daily["날짜"] == _rank_date]
                        else:  # 주별: 해당 주(월~일) 범위 합산
                            _week_start, _week_end = _rank_date, _rank_date + pd.Timedelta(days=6)
                            _detail_sub = df_coupon_daily[(df_coupon_daily["날짜"] >= _week_start) & (df_coupon_daily["날짜"] <= _week_end)]

                if _detail_sub is None:
                    pass
                else:
                    if coupon_bpu in BPU_GROUPS:
                        _detail_sub = _detail_sub[_detail_sub["BPU"].isin(BPU_GROUPS[coupon_bpu])]
                    elif coupon_bpu != "Total":
                        _detail_sub = _detail_sub[_detail_sub["BPU"] == coupon_bpu]
                    if coupon_type_sel != "합산":
                        _detail_sub = _detail_sub[_detail_sub["쿠폰유형"] == coupon_type_sel]

                    if _detail_sub.empty:
                        st.info("해당 조건의 쿠폰 상세 데이터가 없습니다.")
                    else:
                        _rank = _detail_sub.groupby(["쿠폰ID", "쿠폰명", "쿠폰유형"], as_index=False)["쿠폰할인"].sum()
                        _rank = _rank.sort_values("쿠폰할인", ascending=False).head(15).reset_index(drop=True)
                        _rank_html = "".join(
                            f"<tr><td>{i+1}</td><td>{r['쿠폰ID']}</td><td>{r['쿠폰명']}</td><td>{r['쿠폰유형']}</td>"
                            f"<td style='text-align:right;'>{r['쿠폰할인']:,.0f}</td></tr>"
                            for i, r in _rank.iterrows()
                        )
                        st.markdown(
                            "<table class='summary-table'><thead><tr>"
                            "<th>#</th><th>쿠폰번호</th><th>쿠폰명</th><th>유형</th><th style='text-align:right;'>할인액</th>"
                            "</tr></thead><tbody>" + _rank_html + "</tbody></table>",
                            unsafe_allow_html=True,
                        )

                st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)

                # 전년비 비교표: 월별/월마감 = 작년 같은 달, 일별/주별 = 전년 동요일(364일 전).
                # 일별은 위 '그래프 기간'에서 고른 날짜만, 주별은 전년 값이 있는 주만 보여준다.
                st.markdown(f"**{_cp_unit_label} 전년비 비교**" + _ad_tag(True, _latest, coupon_unit), unsafe_allow_html=True)
                _yoy_periods = _chart_series.index if coupon_unit == "일별" else _combined.index
                _yoy_map = {_m: _cp_yoy(_m) for _m in _yoy_periods}
                if coupon_unit != "월별":
                    _yoy_map = {_m: v for _m, v in _yoy_map.items() if v[0] is not None or v[1] is not None}
                if _cp_closed:
                    st.caption("전년 = 작년 같은 달(1일~말일) · 끝난 달만 보여줘요.")
                elif coupon_unit == "월별":
                    st.caption("전년 = 작년 같은 달(월마감 기준) · 진행 중인 달은 작년 같은 날짜까지만 비교해요.")
                else:
                    st.caption(
                        "전년 = 364일 전 같은 요일"
                        + (" · 위 '그래프 기간'에서 고른 날짜를 보여줘요." if coupon_unit == "일별"
                           else "끼리(월~일) · 진행 중인 주는 작년도 같은 일수만큼만 비교해요.")
                    )
                if not _yoy_map:
                    st.info("선택한 기간에는 비교할 전년 데이터가 없어요 (쿠폰 데이터는 2025년부터 있어요).")
                else:
                    _yoy_rows = []
                    for _m in sorted(_yoy_map, reverse=True):
                        _py_coupon, _py_gmv, _py_rate = _yoy_map[_m]
                        _cur_gmv_m = _combined.loc[_m, "거래액"]
                        _cur_coupon_m = _combined.loc[_m, "쿠폰할인"]
                        _cur_rate_m = _combined.loc[_m, "비용률"]
                        _gmv_yoy = pct_delta_safe(_cur_gmv_m, _py_gmv) if _py_gmv else None
                        _coupon_yoy = pct_delta_safe(_cur_coupon_m, _py_coupon) if _py_coupon else None
                        _rate_yoy_pt = (_cur_rate_m - _py_rate) if (_py_rate is not None and pd.notna(_py_rate) and pd.notna(_cur_rate_m)) else None
                        _yoy_rows.append({
                            "연월": _m, "거래액": _cur_gmv_m, "작년거래액": _py_gmv, "거래액증감": _gmv_yoy,
                            "쿠폰할인": _cur_coupon_m, "작년쿠폰할인": _py_coupon, "쿠폰할인증감": _coupon_yoy,
                            "비용률": _cur_rate_m, "작년비용률": _py_rate, "비용률증감": _rate_yoy_pt,
                        })

                    def _fmt_num(v):
                        return f"{v:,.0f}" if v is not None and pd.notna(v) else "-"

                    def _fmt_pct(v):
                        return f"{v:.2f}%" if v is not None and pd.notna(v) else "-"

                    _yoy_body = ""
                    for r in _yoy_rows:
                        _yoy_body += (
                            f"<tr><td class='m' style='white-space:nowrap;'>{_period_fmt(r['연월'])}</td>"
                            f"<td style='text-align:right;'>{_fmt_num(r['거래액'])}</td>"
                            f"<td style='text-align:right;color:#9ca3af;'>{_fmt_num(r['작년거래액'])}</td>"
                            f"<td style='text-align:right;'>{format_delta_html(r['거래액증감'])}</td>"
                            f"<td style='text-align:right;'>{_fmt_num(r['쿠폰할인'])}</td>"
                            f"<td style='text-align:right;color:#9ca3af;'>{_fmt_num(r['작년쿠폰할인'])}</td>"
                            f"<td style='text-align:right;'>{format_delta_html(r['쿠폰할인증감'])}</td>"
                            f"<td style='text-align:right;'>{_fmt_pct(r['비용률'])}</td>"
                            f"<td style='text-align:right;color:#9ca3af;'>{_fmt_pct(r['작년비용률'])}</td>"
                            f"<td style='text-align:right;'>{format_delta_html(r['비용률증감'])}</td></tr>"
                        )
                    st.markdown(
                        f"<div style='overflow:auto;{'' if coupon_unit == '월별' else 'max-height:560px;'}'><table class='summary-table'>"
                        f"<thead><tr><th>{'연월' if coupon_unit == '월별' else '주차' if coupon_unit == '주별' else '날짜'}</th>"
                        "<th colspan='3' style='text-align:center;background:#eef2ff;'>거래액</th>"
                        "<th colspan='3' style='text-align:center;background:#fef3c7;'>쿠폰할인</th>"
                        "<th colspan='3' style='text-align:center;background:#fce7f3;'>비용률</th>"
                        "</tr><tr><th></th>"
                        "<th style='text-align:right;'>올해</th><th style='text-align:right;'>작년</th><th style='text-align:right;'>증감</th>"
                        "<th style='text-align:right;'>올해</th><th style='text-align:right;'>작년</th><th style='text-align:right;'>증감</th>"
                        "<th style='text-align:right;'>올해</th><th style='text-align:right;'>작년</th><th style='text-align:right;'>증감</th>"
                        "</tr></thead>"
                        f"<tbody>{_yoy_body}</tbody></table></div>",
                        unsafe_allow_html=True,
                    )

                    _yoy_export = pd.DataFrame(_yoy_rows)
                    if coupon_unit == "월별":
                        _yoy_export["연월"] = _yoy_export["연월"].dt.strftime("%Y-%m")
                        _yoy_xl = f"쿠폰비용_전년비교_{coupon_bpu}_{coupon_type_sel}_{_cp_unit_label}.xlsx"
                    else:
                        _yoy_export["연월"] = _yoy_export["연월"].apply(_period_fmt)
                        _yoy_export = _yoy_export.rename(columns={"연월": "날짜" if coupon_unit == "일별" else "주차"})
                        _yoy_xl = f"쿠폰비용_전년비교_{coupon_bpu}_{coupon_type_sel}_{coupon_unit}.xlsx"
                    render_excel_download(_yoy_export, _yoy_xl)

        # --- 구분별(자사/정상/이월/입점) 조회단위+기준시점으로 선택한 '그 기간'의 비용·비용률
        # — 상단 매체 필터(coupon_bpu)와 무관하게 전체 구분을 한번에 보여준다. ---
        st.markdown("---")
        _cost_abs_last = df_traffic["날짜"].max() if not df_traffic.empty else df_coupon_daily["날짜"].max()
        # coupon_ref_ts(선택된 기준시점)+coupon_unit으로 '그 기간'의 시작~끝을 직접 계산한다.
        # coupon_ref_ts는 이미 그 기간의 시작(일별=그날, 주별=그 주 월요일, 월별=그 달 1일)
        # 라벨이라, raw_cutoff_date로 끝만 구하면 된다. 이전엔 _chart_series(일별 전용 좁힘
        # 변수)를 재사용했는데, 주별/월별에선 안 좁혀져서 늘 '전체 누적'으로 보이는
        # 문제가 있었음 — 이제 선택한 기준시점 그 기간만 정확히 반영된다.
        _cost_ytd_start = coupon_ref_ts
        _cost_abs_last = min(raw_cutoff_date(coupon_ref_ts, coupon_unit), _cost_abs_last)
        st.markdown(
            f"**구분별 비용 현황**  ·  <span style='color:#6b7280;font-size:0.85rem'>"
            f"{_cost_ytd_start.strftime('%Y-%m-%d')} ~ {_cost_abs_last.strftime('%Y-%m-%d')} "
            f"({coupon_unit} 기준시점, 실적/예상 아님)</span>"
            f"{_ad_tag(True, _cost_abs_last)}",
            unsafe_allow_html=True,
        )
        _cost_rows = []
        for _row_name, _bpu_list in FORECAST_BPU_ROWS.items():
            if _bpu_list is None:
                _cost_sub = (
                    df_coupon_daily[df_coupon_daily["BPU"] == "Total"]
                    if "Total" in df_coupon_daily["BPU"].unique().tolist()
                    else df_coupon_daily[df_coupon_daily["BPU"].isin(["e-영업1", "e-영업2", "e-영업3", "e-영업4"])]
                )
                _gmv_sub = df_traffic[(df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")]
            else:
                _cost_sub = df_coupon_daily[df_coupon_daily["BPU"].isin(_bpu_list)]
                _gmv_sub = df_traffic[(df_traffic["BPU"].isin(_bpu_list)) & (df_traffic["회원구분"] == "전체")]
            _cost_sub = _cost_sub[(_cost_sub["날짜"] >= _cost_ytd_start) & (_cost_sub["날짜"] <= _cost_abs_last)]
            _gmv_sub = _gmv_sub[(_gmv_sub["날짜"] >= _cost_ytd_start) & (_gmv_sub["날짜"] <= _cost_abs_last)]
            _cost_v = _cost_sub["쿠폰할인"].sum() if not _cost_sub.empty else 0.0
            _gmv_v = _gmv_sub["거래액"].sum() if not _gmv_sub.empty else 0.0
            _rate_v = (_cost_v / _gmv_v * 100) if _gmv_v else None
            _cost_rows.append({"구분": _row_name, "비용(쿠폰할인)": _cost_v, "거래액": _gmv_v, "비용률": _rate_v})
        _cost_df = pd.DataFrame(_cost_rows).set_index("구분")
        _cost_styled = _cost_df.style.format({
            "비용(쿠폰할인)": lambda v: f"{v:,.0f}",
            "거래액": lambda v: f"{v:,.0f}",
            "비용률": lambda v: "-" if v is None or pd.isna(v) else f"{v:.2f}%",
        })
        st.dataframe(_cost_styled, use_container_width=True)

        # 규칙 기반 자동 인사이트 — Total 행 비용률을 재사용(bpu_rows 없이 coupon_stats만
        # 넘겨서 ⑤번 섹션만 나오게 함).
        try:
            _total_row = next((r for r in _cost_rows if r["구분"] == "Total"), None)
            if _total_row and _total_row.get("비용률") is not None:
                _coupon_rb = generate_rule_based_insights([], {}, coupon_stats={"비용률": _total_row["비용률"]})
                render_insight_panel(_coupon_rb)
        except Exception:
            pass


# ============================================================
# 페이지 6: 주간보고용 (전년동요일 요약 엑셀 다운로드)
# ============================================================
if side["page"].startswith("11."):
    st.markdown("---")
    st.markdown("### 📑 주간보고용 · 전년동요일 요약")

    # 섹션 바로가기 — 항목이 많은 페이지라 맨 위에서 눌러 해당 영역으로 바로 이동한다.
    # (각 섹션 앞에 id가 달린 빈 div(.wk-anchor)를 두고 #링크로 스크롤. 스크롤해도 따라오게 sticky)
    _wk_nav_items = [
        ("summary", "📋 요약표·엑셀"), ("monitor", "🎯 모니터링 지표"), ("w5", "📊 최근 5주 일평균"), ("w5cat", "🗂️ 카테고리별 5주"),
        ("daily", "📆 일자별 비교"), ("dailycat", "🏷️ 카테고리별 일자비교"), ("monthly", "📈 월별 추이"),
    ]
    _wk_nav_c1, _wk_nav_c2 = st.columns([4, 1.3])
    _wk_nav_c1.markdown(
        """<style>
        .wk-anchor{scroll-margin-top:14rem;height:0;}
        /* 영역 우측 상단 엑셀 다운로드 버튼 — 컬럼 안에서 오른쪽 끝으로 */
        [class*="st-key-wkdl_"]{display:flex;justify-content:flex-end;width:100% !important;}
        /* 바로가기 + 세그먼트 선택을 한 줄(카드)로 묶어 스크롤해도 따라오게 고정 */
        [data-testid="stLayoutWrapper"]:has(.wk-nav){position:sticky;top:8.1rem;z-index:50;}
        [data-testid="stHorizontalBlock"]:has(.wk-nav){
                align-items:center;gap:0.5rem;padding:8px 12px;background:#ffffff;
                border:1px solid #e5e7eb;border-radius:10px;box-shadow:0 2px 6px rgba(0,0,0,0.05);}
        .wk-nav{display:flex;flex-wrap:wrap;gap:6px;}
        .wk-segbox-label{font-size:0.72rem;color:#6b7280;margin-bottom:-4px;white-space:nowrap;}
        .wk-nav a{font-size:0.82rem;padding:4px 11px;border-radius:999px;background:#f3f4f6;color:#374151 !important;
                  text-decoration:none !important;white-space:nowrap;border:1px solid transparent;}
        .wk-nav a:hover{background:#eef2ff;color:#4338ca !important;border-color:#c7d2fe;}
        </style><div class='wk-nav'>"""
        + "".join(f"<a href='#wk-sec-{_k}'>{_t}</a>" for _k, _t in _wk_nav_items)
        + "</div>",
        unsafe_allow_html=True,
    )
    st.markdown("<div class='wk-anchor' id='wk-sec-summary'></div>", unsafe_allow_html=True)

    # 이 페이지 전 섹션(BPU별 실적 / 최근 5주 / 카테고리별 5주 / 일자별 비교 / 월별 실적 추이) 공통 세그먼트.
    # 엑셀도 이 선택대로 나오고, 파일명 끝에 _신규가 붙는다(전체는 그대로).
    # 바로가기 줄 오른쪽에 같이 둔다(스크롤해도 같이 따라옴).
    with _wk_nav_c2:
        st.markdown("<div class='wk-segbox-label'>세그먼트 (아래 표·엑셀 공통)</div>", unsafe_allow_html=True)
        _wk_seg = st.radio(
            "세그먼트", ["전체", "신규"], index=0, horizontal=True,
            label_visibility="collapsed", key="wk_segment",
        )
    _wk_seg_sfx = "" if _wk_seg == "전체" else f"_{_wk_seg}"

    if df_traffic.empty and df_category.empty:
        st.info("데이터가 없습니다. 사이드바에서 EP실적/카테고리 CSV를 업로드해주세요.")
    else:
        # 이 페이지는 항상 '월별' 기준으로 만든다 (사이드바 조회단위와 무관 — 예전 스크린샷과
        # 동일하게 "진행 중인 달 1~N일" vs "작년 같은 날짜들"을 비교하는 게 목적이라서).
        _wk_unit = "월별"

        if not df_traffic.empty:
            _wk_base = df_traffic[(df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")] \
                if "회원구분" in df_traffic.columns else df_traffic[df_traffic["BPU"] == "Total"]
            _all_dates = pd.DatetimeIndex(sorted(_wk_base["날짜"].unique()))
        else:
            _all_dates = pd.DatetimeIndex(sorted(df_category["날짜"].unique()))

        # 카테고리 세그먼트는 이 페이지 위쪽 세그먼트 선택을 따른다. 핏플랍 제외만 2번 페이지에서
        # 지금 설정해둔 값을 그대로 가져온다(2번 페이지를 안 들렀으면 기본값: 핏플랍 포함)
        _wk_cat_segment = _wk_seg
        _wk_ff_exclude = st.session_state.get("cat_ff_exclude", False)

        _rule = UNIT_CONFIG[_wk_unit]["rule"]
        _wk_s = pd.Series(1, index=_all_dates).resample(_rule).sum()
        _wk_periods = list(_wk_s.index)
        _wk_labels = [make_period_label(d, _wk_unit) for d in _wk_periods]
        _wk_c1, _wk_c2 = st.columns([1, 3], vertical_alignment="bottom")
        _wk_dl_summary_ph = _wk_c2.empty()  # 우측 상단 엑셀 버튼 자리 (아래에서 채움)
        with _wk_c1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>기준 시점(월)</div>", unsafe_allow_html=True)
            _wk_sel_label = st.selectbox(
                "기준 시점", _wk_labels[::-1], index=0,
                label_visibility="collapsed", key="wk_ref_period",
            )
        _wk_ref = _wk_periods[_wk_labels.index(_wk_sel_label)]
        st.caption(
            f"BPU별 상세는 **1. 실적 요약**과 동일한 로직, 카테고리별 거래액은 **2. 카테고리 실적 요약**과 "
            f"동일한 로직(세그먼트: {_wk_cat_segment}"
            + (", 핏플랍 제외 적용" if _wk_ff_exclude else "")
            + ")을 그대로 재사용해서 만들어요."
        )
        if _wk_ff_exclude:
            st.caption(
                "ℹ️ 핏플랍 제외는 **카테고리별 시트에만** 반영돼요 — EP실적 원본(ep_traffic.csv)엔 "
                "브랜드 정보가 없어서 BPU별 시트에서는 애초에 제외할 수가 없어요. 그래서 이 상태로는 "
                "두 시트의 '전체' 합계가 핏플랍 매출만큼 차이 날 수 있어요."
            )

        try:
            _wk_xlsx, _pv_left, _pv_cat_dfs = build_weekly_report_excel(
                _wk_unit, _wk_ref, df_traffic, df_category, _wk_cat_segment, _wk_ff_exclude, segment=_wk_seg
            )

            # 실제 계산(build_weekly_report_excel)이 selected_period_date(=_wk_ref)를 그대로
            # 쓰니까, 화면 표시용 날짜 범위도 그거 기준으로 그대로 보여준다 (전엔 두 원본 파일
            # 중 더 짧은 쪽에 맞추는 로직이 있었는데, 실제로 필요했던 적이 없고 오히려 1·2번
            # 페이지 숫자랑 안 맞는 원인이 돼서 제거함 — build_weekly_report_excel 쪽 주석 참고).
            _wk_month_start = pd.Timestamp(_wk_ref).replace(day=1)
            _wk_cur_days = _all_dates[(_all_dates >= _wk_month_start) & (_all_dates <= pd.Timestamp(_wk_ref))]
            _wk_prev_days = pd.DatetimeIndex([d - pd.Timedelta(days=364) for d in _wk_cur_days])
            _wk_cur_rng = f"{_wk_cur_days.min().strftime('%y.%m.%d')} - {_wk_cur_days.max().strftime('%m.%d')}" if len(_wk_cur_days) else "-"
            _wk_prev_rng = f"{_wk_prev_days.min().strftime('%y.%m.%d')} - {_wk_prev_days.max().strftime('%m.%d')}" if len(_wk_prev_days) else "-"

            _wk_tr_max = df_traffic["날짜"].max() if not df_traffic.empty else None
            _wk_cat_max = df_category["날짜"].max() if not df_category.empty else None
            if _wk_tr_max is not None and _wk_cat_max is not None and _wk_tr_max.normalize() != _wk_cat_max.normalize():
                st.caption(
                    f"ℹ️ 참고: EP실적 원본은 {_wk_tr_max.strftime('%Y-%m-%d')}까지, 카테고리 원본은 "
                    f"{_wk_cat_max.strftime('%Y-%m-%d')}까지 있어요. BPU별/카테고리별 시트는 각각 원본 "
                    "그대로(1·2번 페이지와 동일 기준) 계산되니, 두 시트의 마지막 날짜가 다를 수 있어요."
                )

            st.markdown(
                f"<div style='background:#f8fafc;border:1px solid #e5e7eb;border-radius:8px;padding:10px 14px;margin:8px 0;'>"
                f"<div style='font-size:0.85rem;color:#374151;'>📅 <b>올해</b> {_wk_cur_rng}"
                f" &nbsp;vs&nbsp; <b>전년 동요일</b> {_wk_prev_rng}</div>"
                f"<div style='font-size:0.76rem;color:#6b7280;margin-top:3px;'>"
                f"트래픽·거래액·구매객수는 일평균(1·2번 페이지 KPI 카드와 동일 기준), CR·객단가는 그 평균에서 재계산 · 거래액 없는 카테고리 제외</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

            _wk_dl_summary_ph.download_button(
                "⬇️ 전년동요일 요약 엑셀 다운로드",
                data=_wk_xlsx,
                file_name=f"EP_주간보고_전년동요일_{pd.Timestamp(_wk_ref).strftime('%Y%m')}{_wk_seg_sfx}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=False,
                key="wkdl_summary",
            )

            st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

            # df.style.format()을 st.dataframe()에 넘기는 방식은 이 표에서 신뢰할 수
            # 없었다 — Styler가 내부적으로 Arrow 변환을 거치는데, 값 컬럼(연도 두 개)에
            # int/float가 섞여 있어서(CR 행만 이미 문자열) 포맷 함수가 조용히 무시되거나
            # (그래서 화면엔 '1499.000000'처럼 원본 실수가 그대로 나옴), 컬럼을 2개 이상
            # format()으로 걸면 아예 그 컬럼들이 통째로 사라지는 것까지 확인함. 그래서
            # 순수 HTML 표로 직접 그린다 — 이 페이지의 '최근 5주 일평균' 표와 동일한 방식.
            _WK_LABEL_COLS = {"지표", "구분", "BPU", "카테고리"}

            def _fmt_wk_num(v):
                if isinstance(v, str):
                    return v  # CR 행은 이미 "6.0%" 문자열로 들어와 있음 - 그대로 둔다
                if v is None or pd.isna(v):
                    return "-"
                return f"{v:,.0f}"  # 나머지는 천단위 콤마, 소수점 없음

            def _fmt_wk_delta(v):
                if v is None or pd.isna(v):
                    return "-"
                return (
                    f"<span style='color:#16a34a;'>{v:.1f}%</span>" if v >= 0
                    else f"<span style='color:#dc2626;'>△{abs(v):.1f}%</span>"
                )

            def _render_wk_preview_table(df):
                if df.empty:
                    return "<div style='color:#9ca3af;font-size:0.85rem;padding:8px;'>데이터 없음</div>"
                _cols = list(df.columns)
                # "e-영업1"처럼 짧은 값도 컬럼 폭이 좁으면(3개 표를 나란히 두는 레이아웃이라
                # 폭이 빠듯함) 하이픈에서 줄바꿈돼 두 줄로 잘리는 문제가 있어서, 이 표의
                # 모든 셀에 줄바꿈 금지를 걸어 한 줄로 유지한다.
                _header = "".join(f"<th style='white-space:nowrap;'>{c}</th>" for c in _cols)
                _rows_html = []
                for _, _row in df.iterrows():
                    _cells = []
                    for c in _cols:
                        v = _row[c]
                        if c in _WK_LABEL_COLS:
                            _cells.append(f"<td style='white-space:nowrap;'>{v}</td>")
                        elif c == "전년비(%)":
                            _cells.append(f"<td style='text-align:right;white-space:nowrap;'>{_fmt_wk_delta(v)}</td>")
                        else:
                            _cells.append(f"<td style='text-align:right;white-space:nowrap;'>{_fmt_wk_num(v)}</td>")
                    _rows_html.append(f"<tr>{''.join(_cells)}</tr>")
                return (
                    "<div style='max-height:360px;overflow:auto;border-radius:8px;'>"
                    f"<table class='summary-table'><thead><tr>{_header}</tr></thead>"
                    f"<tbody>{''.join(_rows_html)}</tbody></table></div>"
                )

            # 카테고리별 미리보기는 이제 거래액/트래픽/구매객수/CR/객단가 5개 지표를 다
            # 계산해두므로(엑셀엔 항상 5개 시트 다 들어감), 화면엔 2칸만 두고 각각
            # 드롭다운으로 원하는 지표를 골라 보게 한다(기본값은 예전과 동일하게
            # 거래액/트래픽이라 기존 화면 그대로 보임).
            _cat_metric_options = ["거래액", "트래픽", "구매객수", "CR", "객단가"]

            def _render_cat_preview(metric_name):
                _df = _pv_cat_dfs[metric_name].copy()
                if metric_name == "CR" and not _df.empty:
                    # CR 시트는 엑셀 퍼센트 서식을 위해 소수(0.048)로 저장돼 있어서,
                    # 화면 미리보기에서만 "4.8%" 문자열로 바꿔 보여준다.
                    _val_cols = [c for c in _df.columns if c not in ("BPU", "카테고리", "전년비(%)")]
                    for _c in _val_cols:
                        _df[_c] = _df[_c].astype(object)
                        _df[_c] = _df[_c].apply(lambda v: f"{v*100:.1f}%" if pd.notna(v) else v)
                return _render_wk_preview_table(_df)

            _pc1, _pc2, _pc3 = st.columns(3)
            with _pc1:
                st.markdown("**BPU별**" + _ad_tag(True, _wk_ref, _wk_unit), unsafe_allow_html=True)
                # 화면 미리보기용으로만 CR(구매전환율) 행을 "4.8%"같은 보기 좋은 문자열로
                # 바꾼다 — 엑셀 파일 쪽은 진짜 퍼센트 셀서식을 쓰니 그대로(소수) 둬야
                # 정상 작동하고, 여기 화면 표시본만 따로 포맷한다.
                _pv_left_disp = _pv_left.copy()
                _cr_mask = _pv_left_disp["지표"] == "구매전환율(%)"
                _disp_cur_year = pd.Timestamp(_wk_ref).year
                _disp_col_prev, _disp_col_cur = f"{_disp_cur_year - 1}년", f"{_disp_cur_year}년"
                for _c in [_disp_col_prev, _disp_col_cur]:
                    if _c in _pv_left_disp.columns:
                        # float 컬럼에 문자열("6.0%")을 바로 대입하면 최신 pandas에서
                        # dtype 에러가 나서, 먼저 object로 바꾼 뒤 대입한다.
                        _pv_left_disp[_c] = _pv_left_disp[_c].astype(object)
                        _pv_left_disp.loc[_cr_mask, _c] = _pv_left_disp.loc[_cr_mask, _c].apply(
                            lambda v: f"{v*100:.1f}%" if pd.notna(v) else v
                        )
                st.markdown(_render_wk_preview_table(_pv_left_disp), unsafe_allow_html=True)
            with _pc2:
                _pc2_metric = st.selectbox(
                    "카테고리별 지표", _cat_metric_options, index=0,
                    key="wk_cat_preview_metric_1", label_visibility="collapsed",
                )
                st.markdown(f"**카테고리별 ({_pc2_metric})**" + _ad_tag(_pc2_metric != "트래픽", _wk_ref, _wk_unit), unsafe_allow_html=True)
                st.markdown(_render_cat_preview(_pc2_metric), unsafe_allow_html=True)
            with _pc3:
                _pc3_metric = st.selectbox(
                    "카테고리별 지표", _cat_metric_options, index=1,
                    key="wk_cat_preview_metric_2", label_visibility="collapsed",
                )
                st.markdown(f"**카테고리별 ({_pc3_metric})**" + _ad_tag(_pc3_metric != "트래픽", _wk_ref, _wk_unit), unsafe_allow_html=True)
                st.markdown(_render_cat_preview(_pc3_metric), unsafe_allow_html=True)
        except Exception as _e:
            st.error(f"요약 엑셀 생성 중 문제가 발생했어요: {_e}")

        # --- 최근 5주 일평균 표 (Total/자사/정상/이월/입점, 전주비/전년비) ---
        # --- 주간 모니터링 지표 (12월 액션 점검용 고정 지표) — 세그먼트 선택과 무관하게 항상 같은 기준 ---
        st.markdown("<div class='wk-anchor' id='wk-sec-monitor'></div>", unsafe_allow_html=True)
        st.markdown("---")
        _mon_l, _mon_r = st.columns([3, 2], vertical_alignment="center")
        _mon_l.markdown("**🎯 주간 모니터링 지표** (최근 5주 · 위 세그먼트 선택과 무관)" + _ad_tag(), unsafe_allow_html=True)
        _mon = compute_weekly_monitor(df_traffic, df_ep, df_chall, last_date=df_traffic["날짜"].max())
        if _mon["rows"]:
            with _mon_r:
                st.download_button(
                    "📥 엑셀 다운로드", data=build_weekly_monitor_excel(_mon),
                    file_name=f"주간모니터링_{df_traffic['날짜'].max():%Y%m%d}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="wkdl_monitor",
                )
            _mon_last = " · ".join(f"{k} {pd.Timestamp(v).month}/{pd.Timestamp(v).day}" for k, v in _mon["last"].items())
            st.caption(
                "칸마다 위: 올해 주간 값, 아래: 전년비 (전년 동요일 값). 비율 지표(점유율·비중·전환율)는 %p 차이. "
                "비회원 UV = 전체 − 회원. 비회원 비중은 오르면 유입 질이 떨어지는 신호. "
                "전시 상품당 유입 = EP실적 UV ÷ EP채널 전시상품수. "
                f"최신 주는 출처별로 데이터가 있는 날짜까지만 비교해요 (마지막 날짜: {_mon_last})."
            )
            st.markdown(render_weekly_monitor_html(_mon), unsafe_allow_html=True)
        else:
            st.info("모니터링 지표를 계산할 데이터가 없어요.")

        st.markdown("<div class='wk-anchor' id='wk-sec-w5'></div>", unsafe_allow_html=True)
        st.markdown("---")
        _wk_h2_l, _wk_h2_r = st.columns([3, 2], vertical_alignment="center")
        _wk_h2_l.markdown(f"**최근 5주 일평균** ({_wk_seg})" + _ad_tag(), unsafe_allow_html=True)
        _wk_dl_w5_ph = _wk_h2_r.empty()
        _wk4_abs_last = df_traffic["날짜"].max()
        _wk4_ref_monday = _wk4_abs_last - pd.Timedelta(days=_wk4_abs_last.weekday())
        _wk4_starts = [_wk4_ref_monday - pd.Timedelta(weeks=w) for w in range(4, -1, -1)]  # 오래된 주 -> 최신 주 순
        _wk4_labels = [week_start_label(d) for d in _wk4_starts]

        _wk4_metric_defs = [
            ("거래액", "거래액", None, False),
            ("트래픽", "트래픽", None, False),
            ("구매객수", "구매객수", None, False),
            ("CR", "구매객수", "트래픽", True),
            ("객단가", "거래액", "구매객수", True),
        ]

        def _wk4_series_for(bpu_list, num_col, den_col):
            sub = df_traffic if bpu_list is None else df_traffic[df_traffic["BPU"].isin(bpu_list)]
            sub = sub[(sub["BPU"] == "Total") & (sub["회원구분"] == _wk_seg)] if bpu_list is None else sub[sub["회원구분"] == _wk_seg]
            # bpu_list가 여러 개(자사=e1+e2, 입점=e3+e4)면 날짜별로 먼저 합산해야 한다 —
            # 그냥 이어붙이기만 하면 나중에 .mean()을 취할 때 'e1값과 e2값의 평균'이 돼버려서
            # (실제로 원하는 e1+e2 합산의 절반으로) 반토막 나는 버그가 있었음.
            _cols = [num_col] + ([den_col] if den_col else [])
            if bpu_list is not None and len(bpu_list) > 1:
                sub = sub.groupby("날짜", as_index=False)[_cols].sum()
            s_num = sub.set_index("날짜")[num_col].sort_index()
            s_den = sub.set_index("날짜")[den_col].sort_index() if den_col else None
            return s_num, s_den

        _wk4_all_rows = []  # HTML/엑셀 공통으로 쓸 구조화된 결과
        for _label, _num_col, _den_col, _is_ratio in _wk4_metric_defs:
            for _row_name, _bpu_list in FORECAST_BPU_ROWS.items():
                _s_num, _s_den = _wk4_series_for(_bpu_list, _num_col, _den_col)
                _wk_vals = []
                for _ws in _wk4_starts:
                    _we = _ws + pd.Timedelta(days=6)
                    _num_wk = _s_num[(_s_num.index >= _ws) & (_s_num.index <= _we)]
                    if _is_ratio:
                        _den_wk = _s_den[(_s_den.index >= _ws) & (_s_den.index <= _we)]
                        _v = (_num_wk.sum() / _den_wk.sum() * (100 if _label == "CR" else 1)) if _den_wk.sum() else None
                    else:
                        _v = _num_wk.mean() if not _num_wk.empty else None
                    _wk_vals.append(_v)
                _latest_v, _prev_v = _wk_vals[-1], _wk_vals[-2]
                _wow = pct_delta_safe(_latest_v, _prev_v) if (_latest_v is not None and _prev_v) else None
                # 전년비: 최신 주에 '실제로 존재하는 날짜'만 골라서 그 날짜들의 동요일(364일 전)과
                # 매칭한다 — 최신 주가 아직 다 안 지난(부분) 주면, 작년도 7일 전체가 아니라
                # 딱 그만큼의 날짜만 비교해야 공정하다(1번 페이지 compute_kpi_deltas와 동일 원칙).
                # 그냥 7일 전체로 비교하면 부분주(예: 3일치)를 작년 완성된 7일과 비교하게 돼서
                # 부당하게 낮게(또는 높게) 나옴 — 실제로 이 버그를 사용자가 발견함.
                _latest_ws = _wk4_starts[-1]
                _latest_we = _latest_ws + pd.Timedelta(days=6)
                _cur_actual_days = _s_num[(_s_num.index >= _latest_ws) & (_s_num.index <= _latest_we)].index
                _matched_dates = [d - pd.Timedelta(days=364) for d in _cur_actual_days]
                _num_yoy = _s_num.reindex(_matched_dates).dropna()
                if _is_ratio:
                    _den_yoy = _s_den.reindex(_matched_dates).dropna()
                    _yoy_v = (_num_yoy.sum() / _den_yoy.sum() * (100 if _label == "CR" else 1)) if _den_yoy.sum() else None
                else:
                    _yoy_v = _num_yoy.mean() if not _num_yoy.empty else None
                _yoy = pct_delta_safe(_latest_v, _yoy_v) if (_latest_v is not None and _yoy_v) else None
                # 전주(바로 이전 주, 표의 뒤에서 두 번째 컬럼)의 작년 동요일 값도 맨 오른쪽에
                # 추가로 보여준다 — 최신 주와 달리 이 주는 이미 끝난 완성된 주라 부분주 보정은
                # 필요 없지만, 혹시 데이터에 빈 날짜가 있어도 안전하게 '실제 존재하는 날짜'
                # 기준으로 동일하게 매칭한다.
                _prev_ws = _wk4_starts[-2]
                _prev_we = _prev_ws + pd.Timedelta(days=6)
                _prev_actual_days = _s_num[(_s_num.index >= _prev_ws) & (_s_num.index <= _prev_we)].index
                _prev_matched_dates = [d - pd.Timedelta(days=364) for d in _prev_actual_days]
                _prev_num_yoy = _s_num.reindex(_prev_matched_dates).dropna()
                if _is_ratio:
                    _prev_den_yoy = _s_den.reindex(_prev_matched_dates).dropna()
                    _prev_yoy_v = (_prev_num_yoy.sum() / _prev_den_yoy.sum() * (100 if _label == "CR" else 1)) if _prev_den_yoy.sum() else None
                else:
                    _prev_yoy_v = _prev_num_yoy.mean() if not _prev_num_yoy.empty else None
                _wk4_all_rows.append({
                    "지표": _label, "구분": _row_name, "값": _wk_vals,
                    "전주비": _wow, "전년비": _yoy, "작년값": _yoy_v, "전주작년값": _prev_yoy_v,
                    "is_pct": _label == "CR",
                })

        # --- HTML 표 ---
        _wk4_sections_html = ""
        _cur_metric = None
        for _r in _wk4_all_rows:
            if _r["지표"] != _cur_metric:
                _cur_metric = _r["지표"]
                _wk4_sections_html += f"<tr><td colspan='{1 + len(_wk4_labels) + 4}' style='background:#eef2ff;font-weight:700;'>{_cur_metric}</td></tr>"

            def _fmt_wk(v, is_pct):
                if v is None or pd.isna(v):
                    return "-"
                return f"{v:.1f}%" if is_pct else f"{v:,.0f}"

            _cells = "".join(f"<td style='text-align:right;'>{_fmt_wk(v, _r['is_pct'])}</td>" for v in _r["값"])
            _wk4_sections_html += (
                f"<tr><td class='m'>{_r['구분']}</td>{_cells}"
                f"<td style='text-align:right;'>{format_delta_html(_r['전주비'])}</td>"
                f"<td style='text-align:right;'>{format_delta_html(_r['전년비'])}</td>"
                f"<td style='text-align:right;color:#9ca3af;'>{_fmt_wk(_r['작년값'], _r['is_pct'])}</td>"
                f"<td style='text-align:right;color:#9ca3af;'>{_fmt_wk(_r['전주작년값'], _r['is_pct'])}</td></tr>"
            )
        def _fmt_wk4_date_range(_s, _e):
            _s, _e = pd.Timestamp(_s), pd.Timestamp(_e)
            return f"{_s.month}/{_s.day}" if _s == _e else f"{_s.month}/{_s.day}~{_e.month}/{_e.day}"

        # 마지막 주는 아직 다 안 지났을 수 있어서(예: 9/7만 있고 9/13까진 아직), 표시
        # 범위도 실제 데이터가 있는 마지막 날(_wk4_abs_last)까지만 잘라서 보여준다 —
        # 지난 주들은 이미 완결된 주라 _wk4_abs_last가 항상 그 주의 일요일 이후라서
        # 그대로 원래 범위(월~일)가 나온다.
        _wk4_display_ends = [min(_ws + pd.Timedelta(days=6), _wk4_abs_last) for _ws in _wk4_starts]
        _wk4_header = "".join(
            f"<th>{l}<br><span style='font-weight:400;font-size:0.72rem;color:#9ca3af;'>"
            f"{_fmt_wk4_date_range(_ws, _we)}</span></th>"
            for l, _ws, _we in zip(_wk4_labels, _wk4_starts, _wk4_display_ends)
        )
        # 작년(동요일) 컬럼도 실제로 몇 일자 실적이 들어갔는지 헤더에 표시 — 최신 주가
        # 부분주면 그만큼만 동요일 매칭하므로(위 _matched_dates와 동일 원칙), 여기 범위도
        # 그 실제 매칭 범위와 맞춰야 한다.
        _wk4_yoy_start = _wk4_starts[-1] - pd.Timedelta(days=364)
        _wk4_yoy_end = _wk4_display_ends[-1] - pd.Timedelta(days=364)
        _wk4_yoy_header = f"작년(동요일)<br><span style='font-weight:400;font-size:0.72rem;color:#9ca3af;'>{_fmt_wk4_date_range(_wk4_yoy_start, _wk4_yoy_end)}</span>"
        # 맨 오른쪽에 '전주'(뒤에서 두 번째 컬럼, 표에서 지금 완결된 가장 최근 주)의
        # 작년 동요일 값도 하나 더 보여준다 — 최신 주는 이미 작년(동요일) 컬럼이 있으니,
        # 전주 몫도 있으면 전주비/전년비를 같이 놓고 볼 때 참고하기 좋다는 요청.
        # 전주는 이미 끝난 완결된 주라 _wk4_display_ends 캡핑 없이 그대로 +6일 쓴다.
        _wk4_prev_ws, _wk4_prev_we = _wk4_starts[-2], _wk4_starts[-2] + pd.Timedelta(days=6)
        _wk4_prev_yoy_start = _wk4_prev_ws - pd.Timedelta(days=364)
        _wk4_prev_yoy_end = _wk4_prev_we - pd.Timedelta(days=364)
        _wk4_prev_yoy_header = f"전주 작년(동요일)<br><span style='font-weight:400;font-size:0.72rem;color:#9ca3af;'>{_fmt_wk4_date_range(_wk4_prev_yoy_start, _wk4_prev_yoy_end)}</span>"
        # 엑셀은 HTML을 못 쓰니 같은 날짜 정보를 괄호로 붙인 텍스트 라벨로 대신 넣는다.
        _wk4_labels_xl = [
            f"{l} ({_fmt_wk4_date_range(_ws, _we)})"
            for l, _ws, _we in zip(_wk4_labels, _wk4_starts, _wk4_display_ends)
        ]
        _wk4_yoy_header_xl = f"작년(동요일) ({_fmt_wk4_date_range(_wk4_yoy_start, _wk4_yoy_end)})"
        _wk4_prev_yoy_header_xl = f"전주 작년(동요일) ({_fmt_wk4_date_range(_wk4_prev_yoy_start, _wk4_prev_yoy_end)})"
        st.markdown(
            "<div style='overflow-x:auto;'><table class='summary-table'>"
            f"<thead><tr><th>구분</th>{_wk4_header}<th>전주비</th><th>전년비</th><th>{_wk4_yoy_header}</th>"
            f"<th>{_wk4_prev_yoy_header}</th></tr></thead>"
            f"<tbody>{_wk4_sections_html}</tbody></table></div>",
            unsafe_allow_html=True,
        )

        # --- 엑셀 다운로드 (CR은 진짜 %서식으로) ---
        from openpyxl.styles import Font, PatternFill
        import openpyxl
        _wk4_wb = openpyxl.Workbook()
        _wk4_ws = _wk4_wb.active
        _wk4_ws.title = "최근5주"
        _wk4_header_fill = PatternFill("solid", fgColor="D9D9D9")
        _wk4_section_font = Font(bold=True)
        _wk4_up_font = Font(color="16A34A")
        _wk4_down_font = Font(color="DC2626")
        # 카테고리별 시트는 지표 5개 x 구분(Total/자사/정상/이월/입점) 5개 = 25개 표가
        # 세로로 쭉 이어지는 구조라, 스크롤하면서도 어느 구분(BPU) 블록인지 바로 알아볼
        # 수 있게 구분별로 다른 배경색을 섹션 제목 줄에 입힌다.
        _wk4_bpu_fill = {
            "Total": PatternFill("solid", fgColor="E5E7EB"),
            "자사": PatternFill("solid", fgColor="BFDBFE"),
            "정상": PatternFill("solid", fgColor="BBF7D0"),
            "이월": PatternFill("solid", fgColor="FDE68A"),
            "입점": PatternFill("solid", fgColor="FBCFE8"),
        }

        _wk4_col_headers = ["구분"] + _wk4_labels_xl + ["전주비", "전년비", _wk4_yoy_header_xl, _wk4_prev_yoy_header_xl]
        _wk4_ws.append(_wk4_col_headers)
        for _c in range(1, len(_wk4_col_headers) + 1):
            _cell = _wk4_ws.cell(row=1, column=_c)
            _cell.fill = _wk4_header_fill
            _cell.font = Font(bold=True)

        _cur_metric = None
        for _r in _wk4_all_rows:
            if _r["지표"] != _cur_metric:
                _cur_metric = _r["지표"]
                _wk4_ws.append([_cur_metric])
                _wk4_ws.cell(row=_wk4_ws.max_row, column=1).font = _wk4_section_font
            _row_vals = [_r["구분"]]
            for v in _r["값"]:
                _row_vals.append(None if v is None or pd.isna(v) else (round(v / 100, 4) if _r["is_pct"] else round(v)))
            _row_vals.append(None if _r["전주비"] is None else round(_r["전주비"] / 100, 4))
            _row_vals.append(None if _r["전년비"] is None else round(_r["전년비"] / 100, 4))
            _yoy_v = _r.get("작년값")
            _row_vals.append(None if _yoy_v is None or pd.isna(_yoy_v) else (round(_yoy_v / 100, 4) if _r["is_pct"] else round(_yoy_v)))
            _prev_yoy_v = _r.get("전주작년값")
            _row_vals.append(None if _prev_yoy_v is None or pd.isna(_prev_yoy_v) else (round(_prev_yoy_v / 100, 4) if _r["is_pct"] else round(_prev_yoy_v)))
            _wk4_ws.append(_row_vals)
            _rr = _wk4_ws.max_row
            if _r["is_pct"]:
                for _c in range(2, 2 + len(_wk4_labels)):
                    _wk4_ws.cell(row=_rr, column=_c).number_format = "0.0%"
                _wk4_ws.cell(row=_rr, column=4 + len(_wk4_labels)).number_format = "0.0%"
                _wk4_ws.cell(row=_rr, column=5 + len(_wk4_labels)).number_format = "0.0%"
            for _c, _val in [(2 + len(_wk4_labels), _r["전주비"]), (3 + len(_wk4_labels), _r["전년비"])]:
                _cell = _wk4_ws.cell(row=_rr, column=_c)
                _cell.number_format = '+0.0%;-0.0%'
                if _val is not None:
                    _cell.font = _wk4_up_font if _val >= 0 else _wk4_down_font

        for _c in range(1, len(_wk4_col_headers) + 1):
            _wk4_ws.column_dimensions[openpyxl.utils.get_column_letter(_c)].width = 13
        _wk4_ws.freeze_panes = "B2"

        # --- 카테고리별 최근 5주 일평균 — BPU(Total/자사/정상/이월/입점) x 지표(거래액/
        # 트래픽/구매객수)로 세분화. 5x3=15개 조합이라 페이지가 너무 길어지지 않게
        # expander로 감싼다(기본 접힘). 부분주 보정 등 계산 원칙은 위 BPU별 표와 동일. ---
        st.markdown("<div class='wk-anchor' id='wk-sec-w5cat'></div>", unsafe_allow_html=True)
        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        st.markdown("---")
        _wk_h3_l, _wk_h3_r = st.columns([3, 2], vertical_alignment="center")
        _wk_h3_l.markdown(f"**카테고리별 최근 5주 일평균 (BPU·지표별 세분화)** ({_wk_seg})")
        _wk_dl_w5cat_ph = _wk_h3_r.empty()

        _wk4_cat_metric_defs = [
            ("거래액", "거래액", None, False, False),
            ("트래픽", "트래픽", None, False, False),
            ("객단가", "거래액", "구매객수", True, False),
            ("구매객수", "구매객수", None, False, False),
            ("CR", "구매객수", "트래픽", True, True),
        ]

        _wk4_cat_base_all = pd.DataFrame()
        if not df_category.empty:
            _wk4_cat_base_all = df_category[(df_category["카테고리"] != "전체") & (df_category["브랜드"] == "전체")]
            if "회원구분" in _wk4_cat_base_all.columns:
                _wk4_cat_base_all = _wk4_cat_base_all[_wk4_cat_base_all["회원구분"] == _wk_cat_segment]
            if _wk_ff_exclude:
                _wk4_cat_base_all = exclude_ff_brand(_wk4_cat_base_all)

        def _fmt_wk4(v, is_pct=False):
            if v is None or pd.isna(v):
                return "-"
            return f"{v:.1f}%" if is_pct else f"{v:,.0f}"

        def _compute_cat_rows(base_df, num_col, den_col, is_ratio, is_pct, category_list):
            """base_df에서 category_list에 있는 카테고리 전부(값이 없으면 None)에 대해
            _wk4_starts 주 수만큼 흐름을 계산한다. category_list를 고정해서 넘기기 때문에,
            어떤 지표를 계산하든 항상 같은 카테고리 집합·순서가 나온다(지표마다 카테고리가
            들쭉날쭉하게 빠지는 문제 방지 — 예: 거래액엔 있는데 트래픽엔 0이라 안 보이던 카테고리)."""
            if base_df.empty or num_col not in base_df.columns or (den_col and den_col not in base_df.columns):
                return [{"카테고리": c, "값": [None] * len(_wk4_starts), "전주비": None, "전년비": None, "작년값": None} for c in category_list]
            _cols = [num_col] + ([den_col] if den_col else [])
            daily = base_df.groupby(["날짜", "카테고리"], as_index=False)[_cols].sum()
            rows = []
            for _cat_name in category_list:
                _g = daily[daily["카테고리"] == _cat_name]
                if _g.empty:
                    rows.append({"카테고리": _cat_name, "값": [None] * len(_wk4_starts), "전주비": None, "전년비": None, "작년값": None})
                    continue
                _s_num = _g.set_index("날짜")[num_col].sort_index()
                _s_den = _g.set_index("날짜")[den_col].sort_index() if den_col else None
                _wk_vals_cat = []
                for _ws in _wk4_starts:
                    _we = _ws + pd.Timedelta(days=6)
                    _num_wk = _s_num[(_s_num.index >= _ws) & (_s_num.index <= _we)]
                    if is_ratio:
                        _den_wk = _s_den[(_s_den.index >= _ws) & (_s_den.index <= _we)]
                        _v = (_num_wk.sum() / _den_wk.sum() * (100 if is_pct else 1)) if _den_wk.sum() else None
                    else:
                        _v = _num_wk.mean() if not _num_wk.empty else None
                    _wk_vals_cat.append(_v)
                _latest_v, _prev_v = _wk_vals_cat[-1], _wk_vals_cat[-2]
                _wow = pct_delta_safe(_latest_v, _prev_v) if (_latest_v is not None and _prev_v) else None
                _cur_days = _s_num[(_s_num.index >= _wk4_starts[-1]) & (_s_num.index <= _wk4_starts[-1] + pd.Timedelta(days=6))].index
                _matched = [d - pd.Timedelta(days=364) for d in _cur_days]
                _num_yoy = _s_num.reindex(_matched).dropna()
                if is_ratio:
                    _den_yoy = _s_den.reindex(_matched).dropna()
                    _yoy_v = (_num_yoy.sum() / _den_yoy.sum() * (100 if is_pct else 1)) if _den_yoy.sum() else None
                else:
                    _yoy_v = _num_yoy.mean() if not _num_yoy.empty else None
                _yoy = pct_delta_safe(_latest_v, _yoy_v) if (_latest_v is not None and _yoy_v) else None
                rows.append({"카테고리": _cat_name, "값": _wk_vals_cat, "전주비": _wow, "전년비": _yoy, "작년값": _yoy_v})
            return rows

        # 카테고리 순서를 '거래액' 기준으로 BPU별로 미리 한 번만 계산해서 고정한다 —
        # 그래야 트래픽/CR/객단가 표에서도 거래액 표와 항상 같은 카테고리 순서로 나온다
        # (지표마다 따로 정렬하면 표마다 카테고리 순서가 들쭉날쭉해지는 문제가 있었음).
        def _cat_sort_key(r):
            v = r["값"][-1]
            _no_value = v is None or pd.isna(v) or v == 0
            # 값이 없는(0/None) 카테고리는 그룹 자체를 뒤로 보낸다(0번째 자리) — 그냥
            # 거래액 내림차순으로만 정렬하면 0이 마이너스(반품 등) 카테고리보다 위로
            # 와버려서, '데이터가 아예 없다'는 신호가 눈에 잘 안 띄는 문제가 있었음.
            return (1 if _no_value else 0, -(v if v is not None and not pd.isna(v) else 0))

        _cat_order_by_bpu = {}
        for _ob_label, _ob_list in FORECAST_BPU_ROWS.items():
            _ob_base = _wk4_cat_base_all if _ob_list is None else _wk4_cat_base_all[_wk4_cat_base_all["BPU"].isin(_ob_list)]
            _ob_all_cats = sorted(_ob_base["카테고리"].dropna().unique().tolist()) if not _ob_base.empty else []
            _ob_rows = _compute_cat_rows(_ob_base, "거래액", None, False, False, _ob_all_cats)
            _ob_rows.sort(key=_cat_sort_key)
            _cat_order_by_bpu[_ob_label] = [r["카테고리"] for r in _ob_rows]

        # 화면 미리보기는 25개(지표5 x 구분5)를 다 늘어놓으면 너무 길어서, 지표/구분을
        # 골라 그 조합 하나만 탭처럼 보여준다 — 엑셀 다운로드에는 여전히 25개 다 들어간다
        # (아래 엑셀 작성 루프는 화면 표시 여부와 무관하게 항상 전체를 돈다).
        _wk4_cat_metric_labels = [m for m, *_ in _wk4_cat_metric_defs]
        _wk4_cat_bpu_labels = list(FORECAST_BPU_ROWS.keys())
        _wcc1, _wcc2 = st.columns(2)
        with _wcc1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>지표</div>", unsafe_allow_html=True)
            _wk4_cat_sel_metric = st.radio(
                "지표", _wk4_cat_metric_labels, index=0, horizontal=True,
                key="wk4_cat_metric_sel", label_visibility="collapsed",
            )
        with _wcc2:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>구분</div>", unsafe_allow_html=True)
            _wk4_cat_sel_bpu = st.radio(
                "구분", _wk4_cat_bpu_labels, index=0, horizontal=True,
                key="wk4_cat_bpu_sel", label_visibility="collapsed",
            )
        st.caption("고른 조합의 표만 화면에 보여드려요 — 25개 표 전체는 아래 엑셀 다운로드에 다 들어있어요.")

        _wk4_cat_excel_ws = None
        if not _wk4_cat_base_all.empty:
            for _m_label, _num_col, _den_col, _is_ratio, _is_pct in _wk4_cat_metric_defs:
                for _bpu_label, _bpu_list in FORECAST_BPU_ROWS.items():
                    _base_bpu = (
                        _wk4_cat_base_all if _bpu_list is None
                        else _wk4_cat_base_all[_wk4_cat_base_all["BPU"].isin(_bpu_list)]
                    )
                    _order = _cat_order_by_bpu.get(_bpu_label, [])
                    if not _order:
                        continue
                    # 거래액 기준으로 확정한 카테고리 목록(_order)을 그대로 넘긴다 —
                    # 이 지표에서 값이 0/None이어도 행 자체는 그대로 유지되고 '-'로
                    # 표시되므로, 모든 지표 표가 항상 같은 카테고리 집합·순서를 갖는다.
                    _rows = _compute_cat_rows(_base_bpu, _num_col, _den_col, _is_ratio, _is_pct, _order)

                    # TOTAL 행 — 카테고리 전체 합산. 이미 위 BPU별 표에서 정확히 이 조합
                    # (지표=_m_label, 구분=_bpu_label)을 계산해둔 _wk4_all_rows를 그대로
                    # 재사용한다 — 새로 계산하면 반올림 등으로 미세하게 어긋날 수 있는데,
                    # 재사용하면 위 표와 100% 같은 숫자가 보장된다.
                    _total_match = next(
                        (r for r in _wk4_all_rows if r["지표"] == _m_label and r["구분"] == _bpu_label), None
                    )

                    if _m_label == _wk4_cat_sel_metric and _bpu_label == _wk4_cat_sel_bpu:
                        st.markdown(f"**{_bpu_label} {_m_label}**" + _ad_tag("트래픽" not in _m_label and "UV" not in _m_label), unsafe_allow_html=True)
                        _total_row_html = ""
                        if _total_match:
                            _total_row_html = (
                                "<tr style='background:#f3f4f6;font-weight:700;'><td class='m'>TOTAL</td>"
                                + "".join(f"<td style='text-align:right;'>{_fmt_wk4(v, _is_pct)}</td>" for v in _total_match["값"])
                                + f"<td style='text-align:right;'>{format_delta_html(_total_match['전주비'])}</td>"
                                f"<td style='text-align:right;'>{format_delta_html(_total_match['전년비'])}</td>"
                                f"<td style='text-align:right;color:#9ca3af;'>{_fmt_wk4(_total_match.get('작년값'), _is_pct)}</td></tr>"
                            )

                        _body = "".join(
                            f"<tr><td class='m'>{r['카테고리']}</td>"
                            + "".join(f"<td style='text-align:right;'>{_fmt_wk4(v, _is_pct)}</td>" for v in r["값"])
                            + f"<td style='text-align:right;'>{format_delta_html(r['전주비'])}</td>"
                            f"<td style='text-align:right;'>{format_delta_html(r['전년비'])}</td>"
                            f"<td style='text-align:right;color:#9ca3af;'>{_fmt_wk4(r['작년값'], _is_pct)}</td></tr>"
                            for r in _rows
                        )
                        st.markdown(
                            "<div style='overflow-x:auto;margin-bottom:14px;'><table class='summary-table'>"
                            f"<thead><tr><th>카테고리</th>{_wk4_header}<th>전주비</th><th>전년비</th><th>{_wk4_yoy_header}</th></tr></thead>"
                            f"<tbody>{_total_row_html}{_body}</tbody></table></div>",
                            unsafe_allow_html=True,
                        )

                    # 엑셀 시트(지표 x BPU 조합 하나당 섹션으로 누적) — 화면 표시 선택과 무관하게 항상 채운다
                    if _wk4_cat_excel_ws is None:
                        _wk4_cat_excel_ws = _wk4_wb.create_sheet("카테고리별")
                    _wk4_cat_excel_ws.append([f"{_bpu_label} · {_m_label}"])
                    _hdr_row = ["카테고리"] + _wk4_labels_xl + ["전주비", "전년비", _wk4_yoy_header_xl]
                    _title_fill = _wk4_bpu_fill.get(_bpu_label)
                    for _c in range(1, len(_hdr_row) + 1):
                        _title_cell = _wk4_cat_excel_ws.cell(row=_wk4_cat_excel_ws.max_row, column=_c)
                        _title_cell.font = Font(bold=True)
                        if _title_fill is not None:
                            _title_cell.fill = _title_fill
                    _wk4_cat_excel_ws.append(_hdr_row)
                    for _c in range(1, len(_hdr_row) + 1):
                        _cell = _wk4_cat_excel_ws.cell(row=_wk4_cat_excel_ws.max_row, column=_c)
                        _cell.fill = _wk4_header_fill
                        _cell.font = Font(bold=True)
                    if _total_match:
                        _tot_vals = ["TOTAL"] + [
                            None if v is None or pd.isna(v) else (round(v / 100, 4) if _is_pct else round(v))
                            for v in _total_match["값"]
                        ]
                        _tot_vals.append(None if _total_match["전주비"] is None else round(_total_match["전주비"] / 100, 4))
                        _tot_vals.append(None if _total_match["전년비"] is None else round(_total_match["전년비"] / 100, 4))
                        _tw = _total_match.get("작년값")
                        _tot_vals.append(None if _tw is None or pd.isna(_tw) else (round(_tw / 100, 4) if _is_pct else round(_tw)))
                        _wk4_cat_excel_ws.append(_tot_vals)
                        _rr = _wk4_cat_excel_ws.max_row
                        for _c in range(1, len(_hdr_row) + 1):
                            _wk4_cat_excel_ws.cell(row=_rr, column=_c).font = Font(bold=True)
                        if _is_pct:
                            for _c in range(2, 2 + len(_wk4_labels)):
                                _wk4_cat_excel_ws.cell(row=_rr, column=_c).number_format = "0.0%"
                            _wk4_cat_excel_ws.cell(row=_rr, column=len(_hdr_row)).number_format = "0.0%"
                        for _c, _val in [(len(_hdr_row) - 2, _total_match["전주비"]), (len(_hdr_row) - 1, _total_match["전년비"])]:
                            _cell = _wk4_cat_excel_ws.cell(row=_rr, column=_c)
                            _cell.number_format = '+0.0%;-0.0%'
                            if _val is not None:
                                _cell.font = _wk4_up_font if _val >= 0 else _wk4_down_font
                    for r in _rows:
                        _row_vals = [r["카테고리"]] + [
                            None if v is None or pd.isna(v) else (round(v / 100, 4) if _is_pct else round(v))
                            for v in r["값"]
                        ]
                        _row_vals.append(None if r["전주비"] is None else round(r["전주비"] / 100, 4))
                        _row_vals.append(None if r["전년비"] is None else round(r["전년비"] / 100, 4))
                        _wv = r["작년값"]
                        _row_vals.append(
                            None if _wv is None or pd.isna(_wv) else (round(_wv / 100, 4) if _is_pct else round(_wv))
                        )
                        _wk4_cat_excel_ws.append(_row_vals)
                        _rr = _wk4_cat_excel_ws.max_row
                        if _is_pct:
                            for _c in range(2, 2 + len(_wk4_labels)):
                                _wk4_cat_excel_ws.cell(row=_rr, column=_c).number_format = "0.0%"
                            _wk4_cat_excel_ws.cell(row=_rr, column=len(_hdr_row)).number_format = "0.0%"
                        # (len(_hdr_row)-2, -1) = (전주비, 전년비) 컬럼. TOTAL 행(위)과 같은
                        # 공식이어야 하는데 여기만 하나씩 밀려서(-1, 그대로) 마지막 컬럼인
                        # '작년(동요일)'까지 증감률(%) 서식+색이 잘못 입혀지고 있었음.
                        for _c, _val in [(len(_hdr_row) - 2, r["전주비"]), (len(_hdr_row) - 1, r["전년비"])]:
                            _cell = _wk4_cat_excel_ws.cell(row=_rr, column=_c)
                            _cell.number_format = '+0.0%;-0.0%'
                            if _val is not None:
                                _cell.font = _wk4_up_font if _val >= 0 else _wk4_down_font
                    _wk4_cat_excel_ws.append([])  # 섹션 사이 빈 줄
            if _wk4_cat_excel_ws is not None:
                for _c in range(1, 8):
                    _wk4_cat_excel_ws.column_dimensions[openpyxl.utils.get_column_letter(_c)].width = 13
                _wk4_cat_excel_ws.freeze_panes = "A2"
        else:
            st.info("카테고리 데이터가 없어서 카테고리별 흐름은 건너뛰었어요.")

        _wk4_buf = io.BytesIO()
        _wk4_wb.save(_wk4_buf)
        # 최근 5주 / 카테고리별 5주는 같은 엑셀 파일(시트 2개)이라 두 영역 우측 상단에 같은 버튼을 둔다
        for _ph, _k in ((_wk_dl_w5_ph, "wkdl_w5"), (_wk_dl_w5cat_ph, "wkdl_w5cat")):
            _ph.download_button(
                "⬇️ 엑셀 다운로드 (최근 5주 일평균)",
                data=_wk4_buf.getvalue(),
                file_name=f"최근5주일평균_{_wk4_abs_last.strftime('%Y%m%d')}{_wk_seg_sfx}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=_k,
            )

        # 규칙 기반 자동 인사이트 — 이미 계산된 _wk4_all_rows(거래액/Total 행)를 재사용해서
        # "최근 주차 실적" 한 줄 요약을 만든다.
        try:
            _wk4_gmv_total = next(
                (r for r in _wk4_all_rows if r["지표"] == "거래액" and r["구분"] == "Total"), None
            )
            if _wk4_gmv_total:
                _latest_wk_v = _wk4_gmv_total["값"][-1]
                _wow_v, _yoy_v = _wk4_gmv_total.get("전주비"), _wk4_gmv_total.get("전년비")
                _wk4_body = f"최신 주차({_wk4_labels[-1]}) 거래액 일평균 {_latest_wk_v:,.0f}"
                if _wow_v is not None:
                    _wk4_body += f" · 전주비 {format_delta_html(_wow_v)}"
                if _yoy_v is not None:
                    _wk4_body += f" · 전년비(동요일) {format_delta_html(_yoy_v)}"
                render_insight_panel([{"title": "① 최근 주차 실적은?", "body": _wk4_body}])
        except Exception:
            pass

        # ------------------------------------------------------------
        # 일자별 비교 (기준일 포함 최근 2일) — Total/자사/정상/이월/입점
        # ------------------------------------------------------------
        st.markdown("<div class='wk-anchor' id='wk-sec-daily'></div>", unsafe_allow_html=True)
        st.markdown("---")
        _wk_h4_l, _wk_h4_r = st.columns([3, 2], vertical_alignment="center")
        _wk_h4_l.markdown("#### 📆 일자별 비교 (최근 2일)" + _ad_tag(), unsafe_allow_html=True)
        _wk_dl_daily_ph = _wk_h4_r.empty()
        if df_traffic.empty:
            st.info("EP실적 데이터가 없어요.")
        else:
            _dc = compute_daily_compare(df_traffic, segment=_wk_seg)
            st.caption(
                f"기준일 {_dc['ref'].strftime('%Y-%m-%d')} · 세그먼트: {_wk_seg} · 전일비 = 기준일 vs 전날 · "
                f"전년동요일비 = vs {_dc['yoy_date'].strftime('%Y-%m-%d')}(364일 전) · "
                "CR/객단가는 합계 기준 재계산 · 자사=e-영업1+2, 정상=e-영업1, 이월=e-영업2, 입점=e-영업3+4"
            )
            _wk_dl_daily_ph.download_button(
                "⬇️ 일자별 비교 엑셀 다운로드",
                data=build_daily_compare_excel(_dc),
                file_name=f"일자별비교_{_dc['ref'].strftime('%Y%m%d')}{_wk_seg_sfx}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="wkdl_daily",
            )
            render_daily_compare_html(_dc)

            if not df_category.empty:
                st.markdown("<div class='wk-anchor' id='wk-sec-dailycat'></div>", unsafe_allow_html=True)
                st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
                _wk_h5_l, _wk_h5_r = st.columns([3, 2], vertical_alignment="center")
                _wk_h5_l.markdown("**카테고리별 (정상 / 이월 / 입점)**")
                _wk_dl_dailycat_ph = _wk_h5_r.empty()
                _dcc = compute_daily_category_compare(df_category, _wk_cat_segment, _wk_ff_exclude, df_traffic=df_traffic)
                st.caption(
                    f"기준일 {_dcc['ref'].strftime('%Y-%m-%d')} · 거래액 단위 백만원 · 세그먼트: {_wk_cat_segment}"
                    + (" · 핏플랍 제외" if _wk_ff_exclude else "")
                    + " (핏플랍 제외는 2번 페이지 설정) · 두 날짜 모두 실적이 없는 카테고리는 숨겨요 · "
                    "TOTAL은 위 표와 같은 전체 실적(EP실적) 기준이고, 카테고리 행은 카테고리 원본이라 "
                    "여러 카테고리에 걸친 구매가 중복 집계돼 합계가 TOTAL보다 클 수 있어요"
                )
                _wk_dl_dailycat_ph.download_button(
                    "⬇️ 카테고리별 일자 비교 엑셀 다운로드",
                    data=build_daily_category_compare_excel(_dcc),
                    file_name=f"카테고리별일자비교_{_dcc['ref'].strftime('%Y%m%d')}{_wk_seg_sfx}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="wkdl_dailycat",
                )
                _dcc_l, _dcc_r = st.columns(2)
                with _dcc_l:
                    st.markdown("**거래액 (백만)**" + _ad_tag(), unsafe_allow_html=True)
                    st.markdown(render_daily_category_compare_html(_dcc, "거래액"), unsafe_allow_html=True)
                with _dcc_r:
                    st.markdown("**트래픽**")
                    st.markdown(render_daily_category_compare_html(_dcc, "트래픽"), unsafe_allow_html=True)

        # ------------------------------------------------------------
        # 월별 실적 추이 (전체 vs EP) — 전체실적 원본(1_전체실적.xlsx) 기반
        # ------------------------------------------------------------
        st.markdown("<div class='wk-anchor' id='wk-sec-monthly'></div>", unsafe_allow_html=True)
        st.markdown("---")
        _wk_h6_l, _wk_h6_r = st.columns([3, 2], vertical_alignment="center")
        _wk_h6_l.markdown(f"#### 📈 월별 실적 추이 (전체 vs EP){'' if _wk_seg == '전체' else f' · {_wk_seg}'}" + _ad_tag(), unsafe_allow_html=True)
        _wk_dl_monthly_ph = _wk_h6_r.empty()
        # 페이지 위 세그먼트(전체/신규)를 따른다. 신규는 전체실적 원본의 신규 블록(ep_total_daily_seg.csv)
        # = '전사 신규 vs EP 신규'. 채널 보충(전체채널별실적)은 회원구분이 없어서 전체일 때만 쓴다.
        if _wk_seg == "전체":
            _tt_src = df_total_daily
        else:
            _tt_src = (
                df_total_daily_seg[df_total_daily_seg["회원구분"] == _wk_seg].drop(columns="회원구분")
                if not df_total_daily_seg.empty else df_total_daily_seg
            )
        if _tt_src.empty:
            st.info(
                "전체실적 데이터(ep_total_daily.csv)가 없어요. 1_전체실적.xlsx를 올린 뒤 convert_total.py를 실행해주세요."
                if _wk_seg == "전체" else
                f"전체실적 원본에 '{_wk_seg}' 구분 데이터가 없어요. 회원구분(신규 등) 블록이 있는 1_전체실적.xlsx를 올린 뒤 convert_total.py를 실행해주세요."
            )
        else:
            _tt_all = st.radio(
                "채널 보기", ["전체·EP", "전 채널"], horizontal=True, key="tt_channel_view",
                help="'전 채널'을 고르면 직접·광고·제휴·PUSH 등 다른 유입채널의 일평균 거래액/트래픽/트래픽당 거래액/비중/전년비까지 봐요.",
            ) == "전 채널"
            _tt = compute_total_monthly_trend(
                total_daily_with_channel_fallback(_tt_src, df_chall) if (_tt_all and _wk_seg == "전체") else _tt_src
            )
            st.caption(
                f"기준일 {_tt['ref'].strftime('%Y-%m-%d')} · 세그먼트: {_wk_seg}"
                + (" (전사 신규 vs EP 신규)" if _wk_seg == "신규" else "")
                + f" · 거래액 단위 백만원(일평균) · 진행 중인 {_tt['cur_month']}월은 "
                "올해 1일~기준일 vs 작년 동요일(364일 전) 동일 일수, 그 외 달은 달력 월 전체 · "
                "트래픽당 거래액은 거래액 합계/트래픽 합계"
            )
            # 작년 채널별 트래픽이 이미 들어와 있으면(1_전체실적_2025.xlsx) 안내 문구는 필요 없다
            _tt_prev_jan = _tt["table"][_tt["cur_year"] - 1].get(1) or {}
            if _tt_all and (_tt_prev_jan.get("tr") or {}).get("직접") is None:
                st.caption(
                    "ℹ️ 채널별 트래픽은 전체실적 원본에 올해(2026년)분만 있어서, 작년 채널별 트래픽·트래픽당 거래액·전년비는 비어 있어요. "
                    "작년 직접/광고/제휴/PUSH 거래액은 전체채널별실적 기준으로 채웠어요 (올해 전체실적과 약 0.1% 이내 차이)."
                )
            _wk_dl_monthly_ph.download_button(
                "⬇️ 월별 실적 추이 엑셀 다운로드",
                data=build_total_monthly_trend_excel(_tt, all_channels=_tt_all),
                file_name=f"월별실적추이{'_전채널' if _tt_all else ''}_{_tt['ref'].strftime('%Y%m%d')}{_wk_seg_sfx}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="wkdl_monthly",
            )
            render_total_monthly_trend_html(_tt, all_channels=_tt_all)


# ============================================================
# 페이지 7/8/9: 전체/회원/신규 실적 (주차별) — 25년 vs 26년 vs 25년(FF제외)
# 세 페이지가 트래픽 세그먼트만 다르고 나머지 구조는 완전히 동일해서 공유 함수로 처리.
# ============================================================
def _render_weekly_segment_page(page_title, traffic_segment):
    """page_title: 화면에 보일 이름(예: '전체 실적'). traffic_segment: 트래픽 섹션에 쓸
    회원구분('전체'/'회원'/'신규'). 거래액 섹션은 기존에 정한 대로 항상 '전체' 세그먼트를 쓴다
    (거래액은 세그먼트 구분보다 전체 기준으로 보는 게 맞다고 판단했던 부분 그대로 유지)."""
    st.markdown("---")
    st.markdown(f"### 📅 {page_title} · 주차별 25년 vs 26년")
    st.caption(
        "각 연도 1월 1일부터 월~일 단위로 주차를 매겨서(그 해의 1주차부터), "
        "올해/작년 같은 주차끼리 나란히 비교해요. 자사 정상=e-영업1, 자사 이월=e-영업2, "
        f"입점=e-영업3+e-영업4. 트래픽·거래액 둘 다 '{traffic_segment}' 세그먼트 기준이에요."
    )

    if df_traffic.empty:
        st.info("데이터가 없습니다. 사이드바에서 ep_traffic.csv를 업로드해주세요.")
        return

    # 최신(마지막) 주차의 정확한 날짜 범위를 26년/25년 둘 다 보여준다 — 부분주(진행중인
    # 주)일 때 "정확히 며칠까지 들어있는지" 헷갈리기 쉬워서 (방금 발견한 부분주 비교
    # 버그도 이런 확인 과정에서 나온 것).
    _wk_ref_total = df_traffic[(df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")]
    if not _wk_ref_total.empty:
        _wk_ref_26 = _wk_ref_total[_wk_ref_total["날짜"].dt.year == 2026]
        if not _wk_ref_26.empty:
            _wk_last_date_26 = _wk_ref_26["날짜"].max()
            _wk_mon0_26 = pd.Timestamp("2026-01-01") - pd.Timedelta(days=pd.Timestamp("2026-01-01").weekday())
            _wk_last_week_num = ((_wk_last_date_26 - _wk_mon0_26).days // 7) + 1
            _wk_week_start_26 = _wk_mon0_26 + pd.Timedelta(weeks=_wk_last_week_num - 1)
            _wk_actual_days_26 = _wk_ref_26[
                (_wk_ref_26["날짜"] >= _wk_week_start_26) & (_wk_ref_26["날짜"] <= _wk_week_start_26 + pd.Timedelta(days=6))
            ]["날짜"].sort_values()
            if not _wk_actual_days_26.empty:
                _wk_mon0_25 = pd.Timestamp("2025-01-01") - pd.Timedelta(days=pd.Timestamp("2025-01-01").weekday())
                _wk_week_start_25 = _wk_mon0_25 + pd.Timedelta(weeks=_wk_last_week_num - 1)
                _wk_weekday_positions = sorted(set(d.weekday() for d in _wk_actual_days_26))
                _wk_matching_25 = [_wk_week_start_25 + pd.Timedelta(days=wd) for wd in _wk_weekday_positions]

                def _md(d):
                    return f"{d.month}/{d.day}"

                _wk_26_rng = f"{_md(_wk_actual_days_26.min())}-{_md(_wk_actual_days_26.max())}"
                _wk_25_rng = f"{_md(min(_wk_matching_25))}-{_md(max(_wk_matching_25))}"
                _wk_partial_note = "" if len(_wk_actual_days_26) >= 7 else f" (진행 중 — {len(_wk_actual_days_26)}일치)"
                st.caption(
                    f"📅 최신 주차({week_start_label(_wk_week_start_26)}) 기준: 26년 {_wk_26_rng}{_wk_partial_note}"
                    f"  vs  25년(동요일) {_wk_25_rng}"
                )

    def _render_weekly_yearly_chart(title, s_by_label, wk_range, color_scheme=None, y_domain=None, week_labels=None):
        """s_by_label: {라벨: Series(주차 정수 인덱스)} — 라벨 순서대로 그린다.
        wk_range: (시작주차, 끝주차) — 이 범위만 잘라서 표시.
        color_scheme: {"25년":색, "26년":색, "25년(FF제외)":색} — 차트마다 다른 색 팔레트.
        y_domain: (최소,최대) 주어지면 y축을 이 값으로 고정한다(같은 섹션의 4개 차트가
        같은 y축 범위를 공유해서 서로 높이를 비교할 수 있게 하기 위함). 없으면 차트별로
        자동 확대(zero=False).
        week_labels: 주차 정수(1-based) -> 'N월 N주차' 라벨 리스트. 주면 x축에 숫자 대신
        이 라벨을 쓴다(상단 주차 범위 슬라이더와 동일한 라벨 체계)."""
        import altair as alt
        _colors = color_scheme or {"25년": "#2563eb", "26년": "#f97316", "25년(FF제외)": "#9ca3af"}
        frames = []
        for label, s in s_by_label.items():
            if s is not None and not s.empty:
                s = s[(s.index >= wk_range[0]) & (s.index <= wk_range[1])]
                if not s.empty:
                    frames.append(pd.DataFrame({"주차": s.index, "값": s.values, "구분": label}))
        if not frames:
            st.info("선택한 주차 범위에 데이터가 없습니다.")
            return
        long_df = pd.concat(frames, ignore_index=True)

        # "26년" 라인 위에 마우스 올렸을 때 전년비(%)도 같이 보이게 — 같은 주차의 "25년"
        # 값과 비교해서 계산한다. 26년이 아닌 행(25년/25년(FF제외))에는 안 채운다.
        long_df["전년비"] = pd.NA
        if "25년" in s_by_label and "26년" in s_by_label:
            _s25 = s_by_label["25년"]
            _s26_mask = long_df["구분"] == "26년"
            for idx in long_df[_s26_mask].index:
                _wk = long_df.at[idx, "주차"]
                if _s25 is not None and _wk in _s25.index and pd.notna(_s25.loc[_wk]) and _s25.loc[_wk] != 0:
                    long_df.at[idx, "전년비"] = pct_delta_safe(long_df.at[idx, "값"], _s25.loc[_wk])
        long_df["전년비_표시"] = long_df["전년비"].apply(
            lambda v: f"{'' if v >= 0 else '△'}{abs(v):.1f}%" if pd.notna(v) else "-"
        )

        _domain = [d for d in s_by_label.keys() if d in long_df["구분"].unique()]
        _range = [_colors.get(d, "#000000") for d in _domain]
        # "25년(FF제외)"만 점선으로 그려서 실제값(25/26년)과 구분되게 함
        _dash_range = [[1, 0] if d != "25년(FF제외)" else [5, 3] for d in _domain]
        _y_scale = alt.Scale(domain=list(y_domain)) if y_domain is not None else alt.Scale(zero=False)

        if week_labels:
            long_df["주차_라벨"] = long_df["주차"].apply(
                lambda w: week_labels[w - 1] if 0 <= w - 1 < len(week_labels) else str(w)
            )
            _wk_uniq = sorted(long_df["주차"].unique())
            _wk_sort = [week_labels[w - 1] if 0 <= w - 1 < len(week_labels) else str(w) for w in _wk_uniq]
            _x_field, _x_sort = "주차_라벨:O", _wk_sort
            _x_tooltip_field, _x_tooltip_title = "주차_라벨:N", "주차"
        else:
            _x_field, _x_sort = "주차:O", None
            _x_tooltip_field, _x_tooltip_title = "주차:O", "주차"

        chart = (
            alt.Chart(long_df)
            .mark_line(strokeWidth=3, point=alt.OverlayMarkDef(size=32, filled=True))
            .encode(
                x=alt.X(_x_field, title=None, sort=_x_sort, axis=alt.Axis(labelAngle=-90, labelFontSize=8, labelPadding=2)),
                y=alt.Y("값:Q", title=None, axis=alt.Axis(format="~s"), scale=_y_scale),
                color=alt.Color(
                    "구분:N", scale=alt.Scale(domain=_domain, range=_range),
                    legend=alt.Legend(orient="bottom", title=None),
                ),
                strokeDash=alt.StrokeDash(
                    "구분:N", scale=alt.Scale(domain=_domain, range=_dash_range), legend=None,
                ),
                tooltip=[
                    alt.Tooltip(_x_tooltip_field, title=_x_tooltip_title),
                    alt.Tooltip("구분:N", title="구분"),
                    alt.Tooltip("값:Q", title="값", format=",.0f"),
                    alt.Tooltip("전년비_표시:N", title="전년비"),
                ],
            )
            .properties(height=280)
            .interactive()  # 확대(fullscreen) 보기에서 휠 줌/드래그 팬 가능하게
        )
        st.markdown(f"**{title}**")
        st.altair_chart(chart, use_container_width=True)

    _has_ff_data = not df_category.empty and (df_category["브랜드"] == "FF").any()
    _tr_ff_adj = exclude_ff_from_traffic(df_traffic, df_category) if _has_ff_data else None

    # 차트(BPU)별로 다른 색 계열 — 25년=연한색, 26년=진한색, FF제외=같은 계열의 중간톤
    _charts_def = [
        ("전체", "single", "Total", {"25년": "#c7c7c7", "26년": "#7f7f7f", "25년(FF제외)": "#ffbb78"}),
        ("자사 정상", "single", "e-영업1", {"25년": "#aec7e8", "26년": "#1f77b4", "25년(FF제외)": "#ffbb78"}),
        ("자사 이월", "single", "e-영업2", {"25년": "#98df8a", "26년": "#2ca02c", "25년(FF제외)": "#ffbb78"}),
        ("입점", "multi", ["e-영업3", "e-영업4"], {"25년": "#c5b0d5", "26년": "#9467bd", "25년(FF제외)": "#ffbb78"}),
    ]

    # 주차 범위(wk_range)와 라벨(_wk7_labels)은 상단 고정 영역에서 이미 만들어져서 넘어온다.

    def _render_section(section_title, metric, segment_value, show_ff):
        """metric(트래픽/거래액), segment_value(세그먼트) 기준으로 4개 BPU 차트를 그린다.
        '전체'는 규모가 훨씬 커서 같이 묶으면 나머지가 다 눌려 보이므로 독자적인 y축을 쓰고,
        '자사 정상/자사 이월/입점' 3개는 서로 규모가 비슷해서 공통 y축을 공유해 흐름을
        비교할 수 있게 한다."""
        st.markdown(f"#### {section_title}" + _ad_tag(metric != "트래픽"), unsafe_allow_html=True)
        _base = df_traffic[df_traffic["회원구분"] == segment_value]
        _base_ff = None
        if show_ff and _tr_ff_adj is not None:
            _base_ff = _tr_ff_adj[_tr_ff_adj["회원구분"] == segment_value]

        # 1단계: 4개 차트 데이터를 먼저 만들면서, 화면에 실제로 표시될(주차 범위로 자른)
        # 값들의 최소/최대를 '전체' 따로, '정상/이월/입점' 따로 모은다.
        _chart_series = []
        _total_vals, _shared_vals = [], []
        for label, kind, bpu_sel, color_scheme in _charts_def:
            if kind == "single":
                _d = _base[_base["BPU"] == bpu_sel][["날짜", metric]]
            else:
                _d = _base[_base["BPU"].isin(bpu_sel)].groupby("날짜", as_index=False)[metric].sum()

            s2025 = _weekly_of_year(_d, metric, 2025)
            s2026 = _weekly_of_year(_d, metric, 2026)

            # 26년 마지막 주차가 아직 진행 중(부분)이면, 25년 같은 주차도 동일한 요일
            # 위치까지만 반영하도록 보정한다 (안 그러면 '26년 며칠치'를 '25년 7일 전체'와
            # 비교하는 불공정한 비교가 됨 — 2026-08-13에 실제로 이 문제가 있는 걸 확인함).
            _raw_target = _d.set_index("날짜")[metric].sort_index()
            s2025 = _correct_partial_week_yoy(s2026, s2025, _raw_target, _raw_target, 2026, 2025)

            s2025_ff = None
            if show_ff and kind == "single" and _base_ff is not None:
                _d_ff = _base_ff[_base_ff["BPU"] == bpu_sel][["날짜", metric]]
                s2025_ff = _weekly_of_year(_d_ff, metric, 2025)
                _raw_ff_ref = _d_ff.set_index("날짜")[metric].sort_index()
                s2025_ff = _correct_partial_week_yoy(s2026, s2025_ff, _raw_target, _raw_ff_ref, 2026, 2025)

            _series_map = {"25년": s2025, "26년": s2026}
            if s2025_ff is not None and not s2025_ff.empty:
                _series_map["25년(FF제외)"] = s2025_ff

            _chart_series.append((label, color_scheme, _series_map))
            _vals_bucket = _total_vals if label == "전체" else _shared_vals
            for s in _series_map.values():
                if s is not None and not s.empty:
                    _s_clip = s[(s.index >= wk_range[0]) & (s.index <= wk_range[1])]
                    if not _s_clip.empty:
                        _vals_bucket.append(float(_s_clip.min()))
                        _vals_bucket.append(float(_s_clip.max()))

        def _domain_from(vals):
            if not vals:
                return None
            _min, _max = min(vals), max(vals)
            _pad = (_max - _min) * 0.05 if _max > _min else (abs(_max) * 0.05 or 1)
            return (_min - _pad, _max + _pad)

        _total_domain = _domain_from(_total_vals)
        _shared_domain = _domain_from(_shared_vals)

        # '전체' 대비 비중(%) — 26년, 선택된 주차 범위의 합계 기준으로 계산해서 타이틀에 붙인다
        _total_26_sum = None
        for _label0, _cs0, _sm0 in _chart_series:
            if _label0 == "전체":
                _s26_total = _sm0.get("26년")
                if _s26_total is not None and not _s26_total.empty:
                    _s26_total_clip = _s26_total[(_s26_total.index >= wk_range[0]) & (_s26_total.index <= wk_range[1])]
                    if not _s26_total_clip.empty:
                        _total_26_sum = float(_s26_total_clip.sum())
                break

        # 2단계: '전체'는 자기 domain, 나머지 3개는 공유 domain으로 그린다
        _cols = st.columns(4)
        for i, (label, color_scheme, _series_map) in enumerate(_chart_series):
            with _cols[i]:
                _y_domain = _total_domain if label == "전체" else _shared_domain
                # "전체 실적" 페이지의 "전체"(Total) 차트처럼, label과 section_title이
                # 겹쳐서 "전체 전체 트래픽"같이 중복되는 경우 label을 또 붙이지 않는다.
                _title = section_title if section_title.startswith(label) else f"{label} {section_title}"
                if label != "전체" and _total_26_sum:
                    _s26 = _series_map.get("26년")
                    if _s26 is not None and not _s26.empty:
                        _s26_clip = _s26[(_s26.index >= wk_range[0]) & (_s26.index <= wk_range[1])]
                        if not _s26_clip.empty:
                            _share = float(_s26_clip.sum()) / _total_26_sum * 100
                            _title += f" (전체 중 {_share:.0f}%)"
                _render_weekly_yearly_chart(
                    _title, _series_map, wk_range, color_scheme,
                    y_domain=_y_domain, week_labels=_wk7_labels,
                )

    # 핏플랍(FF) 제외 비교선 on/off — 켜면 25년 선 외에 '25년(FF제외)' 점선을 같이 그린다.
    # (페이지마다 따로 기억되도록 세그먼트별 key 사용)
    _show_ff_line = st.toggle(
        "핏플랍 제외 비교선 표시 (25년 FF제외)", value=False,
        key=f"wk_show_ff_{traffic_segment}",
        help="켜면 25년 실적에서 핏플랍(FF) 브랜드를 뺀 점선을 같이 보여줘요. 끄면 25년/26년만 표시돼요 (기본: 끔).",
    ) if _has_ff_data else False

    _render_section(f"{traffic_segment} 트래픽", "트래픽", traffic_segment, show_ff=_show_ff_line)

    st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
    st.markdown("---")
    _render_section(f"{traffic_segment} 거래액", "거래액", traffic_segment, show_ff=_show_ff_line)

    st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
    st.markdown("---")
    _render_section(f"{traffic_segment} 구매객수", "구매객수", traffic_segment, show_ff=_show_ff_line)

    # 규칙 기반 자동 인사이트 — 최신 주차 기준, "주별" 단위로 compute_bpu_comparison_rows를
    # 새로 호출해서(위 차트들과는 별개 계산이지만 같은 함수라 기준이 항상 일치) 만든다.
    st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
    st.markdown("---")
    try:
        # 회원/신규 페이지는 df_traffic을 그 세그먼트로 필터링하고 '전체'로 재라벨링해서
        # 넘긴다 — compute_bpu_comparison_rows의 핵심 지표(거래액/트래픽/CR/객단가)들이
        # member='전체'로 고정돼 있어서, 그냥 넘기면 세그먼트와 무관하게 항상 '전체' 값만
        # 계산되는 버그가 있었음(회원/신규 페이지 인사이트가 서로 똑같이 나오던 원인).
        if traffic_segment == "전체":
            _wk_seg_df = df_traffic
        else:
            _wk_seg_df = df_traffic[df_traffic["회원구분"] == traffic_segment].copy()
            _wk_seg_df["회원구분"] = "전체"
        _wk_bpu_rows, _wk_bpu_cfg, _ = compute_bpu_comparison_rows(_wk_seg_df, "주별", df_traffic["날짜"].max())
        _wk_rb_sections = generate_rule_based_insights(_wk_bpu_rows, _wk_bpu_cfg)
        render_insight_panel(_wk_rb_sections)
    except Exception:
        pass  # 인사이트는 보조 기능이라, 계산 중 문제가 있어도 위 차트는 그대로 보여준다


if side["page"].startswith("6."):
    _render_weekly_segment_page("전체 실적", "전체")

if side["page"].startswith("7."):
    _render_weekly_segment_page("회원 실적", "회원")

if side["page"].startswith("8."):
    _render_weekly_segment_page("신규 실적", "신규")


# ============================================================
# 페이지 10: 종합 요약 — 여기저기 흩어진 핵심 지표를 한 화면에 모음
# (A: 핵심 지표 한눈에 + C: 카테고리×브랜드 피벗 테이블)
# ============================================================
if side["page"].startswith("3."):
    if df_traffic.empty:
        st.info("데이터가 없습니다. 사이드바에서 데이터를 업로드해주세요.")
    else:
        _sum_ref = sum_selected_period_date
        _sum_segment = sum_segment
        # unit은 위 스티키 헤더에서 이미 사이드바 전역값 그대로 쓰고 있어서 별도 지정 불필요

        # ── 섹션 1: 핵심 지표 (전체 BPU) ──
        st.markdown(f"#### 📊 핵심 지표 ({_sum_segment})" + _ad_tag(True, _sum_ref, unit), unsafe_allow_html=True)
        # 위 '세그먼트' 선택(전체/회원/신규)을 핵심 지표·BPU 표·인사이트에도 반영한다.
        # compute_bpu_comparison_rows는 회원구분='전체' 행만 보므로, 선택한 세그먼트 행만 추려서
        # '전체'로 재라벨링해 넘긴다(회원/신규 실적 주차별 페이지와 같은 방식).
        if _sum_segment == "전체":
            _sum_seg_df = df_traffic
        else:
            _sum_seg_df = df_traffic[df_traffic["회원구분"] == _sum_segment].copy()
            _sum_seg_df["회원구분"] = "전체"
        _sum_bpu_rows, _sum_cfg, _ = compute_bpu_comparison_rows(_sum_seg_df, unit, _sum_ref)
        _sum_total_metrics = {r["metric_label"]: r for r in _sum_bpu_rows if r["bpu"] == "Total" and r["stats"]}
        _sum_metric_order = ["EP UV", "거래액(순결제)", "구매객수", "구매전환율(%)", "객단가"]
        _sum_kpi_cols = st.columns(len(_sum_metric_order))
        for _i, _mlabel in enumerate(_sum_metric_order):
            with _sum_kpi_cols[_i]:
                _r = _sum_total_metrics.get(_mlabel)
                if _r is None:
                    st.markdown(f"<div style='color:#9ca3af;font-size:0.8rem;'>{_mlabel}: -</div>", unsafe_allow_html=True)
                    continue
                _stats = _r["stats"]
                _is_pct = _r["is_pct"]
                _val_str = f"{_stats['current']:.1f}%" if _is_pct else f"{_stats['current']:,.0f}"
                st.markdown(
                    f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 14px;min-height:118px;'>"
                    f"<div style='color:#6b7280;font-size:0.76rem;'>{_mlabel}</div>"
                    f"<div style='font-size:1.15rem;font-weight:700;color:#111827;'>{_val_str}</div>"
                    f"<div style='font-size:0.72rem;margin-top:4px;'>"
                    f"{_sum_cfg['prev_label']} {format_delta_html(_stats.get('prev_delta'))}<br/>"
                    f"{_sum_cfg['yoy_label']} {format_delta_html(_stats.get('yoy_delta'))}"
                    f"</div></div>", unsafe_allow_html=True,
                )

        st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

        # ── 섹션 2: BPU별 요약 실적 (전체 지표 x 전체 BPU 표, HTML 테이블로 증감률 색상 적용) ──
        st.markdown(f"#### 🏢 사업부(BPU)별 요약 실적 ({_sum_segment})" + _ad_tag(True, _sum_ref, unit), unsafe_allow_html=True)
        _sum_bpu_order = ["Total", "e-영업1", "e-영업2", "e-영업3", "e-영업4", "자사", "입점"]
        _sum_bpu_display = {"Total": "전체"}
        _sum_header_html = "<th>지표</th>" + "".join(
            f"<th>{_sum_bpu_display.get(b, b)}</th>" for b in _sum_bpu_order
        )
        _sum_body_rows = []
        for _mlabel in _sum_metric_order:
            _cells = [f"<td class='m'>{_mlabel}</td>"]
            for _bpu in _sum_bpu_order:
                _match = [r for r in _sum_bpu_rows if r["metric_label"] == _mlabel and r["bpu"] == _bpu]
                _r = _match[0] if _match else None
                if _r is None or _r["stats"] is None:
                    _cells.append("<td class='v'>-</td>")
                    continue
                _stats = _r["stats"]
                _is_pct = _r["is_pct"]
                _val_str = f"{_stats['current']:.1f}%" if _is_pct else f"{_stats['current']:,.0f}"
                _yoy_d = _stats.get("yoy_delta")
                _delta_html = format_delta_html(_yoy_d) if _yoy_d is not None else ""
                _cells.append(
                    f"<td class='v'>{_val_str}<br/><span style='font-size:0.78em;font-weight:400;'>{_delta_html}</span></td>"
                )
            _sum_body_rows.append(f"<tr>{''.join(_cells)}</tr>")
        st.markdown(
            f"<table class='summary-table'><thead><tr>{_sum_header_html}</tr></thead>"
            f"<tbody>{''.join(_sum_body_rows)}</tbody></table>",
            unsafe_allow_html=True,
        )
        st.caption(f"괄호 없이 아래 작은 글씨가 {_sum_cfg['yoy_label']}. 5개 지표 x 7개 BPU 구분 전체를 한 번에 봐요 — 상세 필터는 1번 페이지에서.")

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        st.markdown("---")

        # ── 섹션 2b: 정상·이월·입점 증감 요인 분해 (유입 x 전환율 x 객단가) — 전체 / 신규 나란히 ──
        st.markdown("#### 🔍 정상·이월·입점 증감 요인 (유입 × 전환율 × 객단가)" + _ad_tag(True, _sum_ref, unit), unsafe_allow_html=True)
        st.caption(
            f"거래액 전년비({_sum_cfg['yoy_label']})를 유입(UV)·전환율(CR)·객단가 기여(%p)로 나눴어요(로그 분해, 세 막대 합 = 거래액 전년비 ◆). "
            "정상 = e-영업1, 이월 = e-영업2, 입점 = e-영업3+4. 위 기준시점을 따르고, 왼쪽은 전체 고객, 오른쪽은 신규 고객이에요."
        )
        import altair as alt
        _dec_kinds = [("전체", "Total"), ("정상", "e-영업1"), ("이월", "e-영업2"), ("입점", "입점")]

        def _dec_rows(seg):
            if seg == "전체":
                _src = df_traffic
            else:
                _src = df_traffic[df_traffic["회원구분"] == seg].copy()
                _src["회원구분"] = "전체"
            _rows, _, _ = compute_bpu_comparison_rows(_src, unit, _sum_ref)
            _m = {(r["bpu"], r["metric_label"]): r["stats"] for r in _rows if r["stats"]}
            out = []
            for _lbl, _b in _dec_kinds:
                _g = [_m.get((_b, k)) for k in ["EP UV", "구매전환율(%)", "객단가", "거래액(순결제)"]]
                if any(x is None or not x.get("yoy_value") for x in _g):
                    continue
                _d = decompose_gmv_yoy(*[(x["current"], x["yoy_value"]) for x in _g])
                if _d is None:
                    continue
                out.append({"구분": _lbl, **_d,
                            "UV 전년비": (_g[0]["current"] / _g[0]["yoy_value"] - 1) * 100,
                            "CR": _g[1]["current"], "CR 전년": _g[1]["yoy_value"],
                            "객단가(원)": _g[2]["current"], "객단가 전년(원)": _g[2]["yoy_value"]})  # '객단가' 키는 기여(%p)라 이름을 달리 둔다
            return out

        _dec_cols = st.columns(2)
        _dec_xl = []
        for _ci, _seg in enumerate(["전체", "신규"]):
            _dr = _dec_rows(_seg)
            _dec_xl += [{"고객": _seg, **r} for r in _dr]
            with _dec_cols[_ci]:
                st.markdown(f"**{_seg} 고객**")
                if not _dr:
                    st.caption("데이터가 없어요.")
                    continue
                _ord = [r["구분"] for r in _dr]
                _long = pd.DataFrame([
                    {"구분": r["구분"], "요인": f, "기여(%p)": r[f]} for r in _dr for f in ["유입(UV)", "전환율(CR)", "객단가"]
                ])
                _bars = alt.Chart(_long).mark_bar(size=22).encode(
                    y=alt.Y("구분:N", sort=_ord, title=None, axis=alt.Axis(labelFontSize=13, labelFontWeight="bold")),
                    x=alt.X("기여(%p):Q", title="거래액 전년비 기여(%p)", stack="zero"),
                    color=alt.Color("요인:N", sort=["유입(UV)", "전환율(CR)", "객단가"],
                                    scale=alt.Scale(domain=["유입(UV)", "전환율(CR)", "객단가"], range=["#60a5fa", "#f97316", "#a78bfa"]),
                                    legend=alt.Legend(orient="top", title=None)),
                    tooltip=["구분", "요인", alt.Tooltip("기여(%p):Q", format="+.1f")],
                )
                _pts = alt.Chart(pd.DataFrame(_dr)).mark_point(shape="diamond", size=140, filled=True, color="#111827").encode(
                    y=alt.Y("구분:N", sort=_ord), x="거래액 전년비:Q",
                    tooltip=["구분", alt.Tooltip("거래액 전년비:Q", format="+.1f")],
                )
                _zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color="#6b7280").encode(x="x:Q")
                st.altair_chart((_bars + _zero + _pts).properties(height=60 * len(_dr) + 40), use_container_width=True)
                _tb = "".join(
                    f"<tr><td class='m'>{r['구분']}</td><td style='text-align:right;'>{format_delta_html(r['거래액 전년비'])}</td>"
                    f"<td style='text-align:right;'>{format_delta_html(r['UV 전년비'])}</td>"
                    f"<td style='text-align:right;'>{r['CR 전년']:.1f}% → {r['CR']:.1f}%</td>"
                    f"<td style='text-align:right;'>{r['객단가 전년(원)'] / 1000:,.0f} → {r['객단가(원)'] / 1000:,.0f}</td></tr>"
                    for r in _dr
                )
                st.markdown(
                    "<table class='summary-table'><thead><tr><th>구분</th><th style='text-align:right;'>거래액</th>"
                    "<th style='text-align:right;'>UV</th><th style='text-align:right;'>CR 전년→올해</th>"
                    "<th style='text-align:right;'>객단가(천원) 전년→올해</th></tr></thead>"
                    f"<tbody>{_tb}</tbody></table>",
                    unsafe_allow_html=True,
                )
        if _dec_xl:
            render_excel_download(pd.DataFrame(_dec_xl), f"정상이월입점_요인분해_{pd.Timestamp(_sum_ref):%Y%m%d}.xlsx", label="⬇️ 요인 분해 엑셀")
        st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

        # ── 섹션 3: 카테고리 하이라이트 (거래액 전년비 최대상승/하락, BPU별로 구분) ──
        st.markdown(f"#### 📈 카테고리 하이라이트 (거래액 전년비, BPU별 · {_sum_segment})" + _ad_tag(True, _sum_ref, unit), unsafe_allow_html=True)
        _sum_category_movers = []
        if df_category.empty:
            st.info("카테고리 데이터가 없습니다.")
        else:
            _hl_bpu_cols = st.columns(4)
            for _i, _hbpu in enumerate(["e-영업1", "e-영업2", "e-영업3", "e-영업4"]):
                with _hl_bpu_cols[_i]:
                    st.markdown(f"<div style='font-weight:600;font-size:0.85rem;margin-bottom:4px;'>{_hbpu}</div>", unsafe_allow_html=True)
                    _cat_base_b = df_category[
                        (df_category["BPU"] == _hbpu) & (df_category["카테고리"] != "전체") & (df_category["브랜드"] == "전체")
                        & (df_category.get("회원구분", _sum_segment) == _sum_segment if "회원구분" in df_category.columns else True)
                    ]
                    if _cat_base_b.empty:
                        st.caption("데이터 없음")
                        continue
                    _cat_daily_b = _cat_base_b.groupby(["날짜", "카테고리"], as_index=False)["거래액"].sum()
                    _movers_b = []
                    for _cat_name, _g in _cat_daily_b.groupby("카테고리"):
                        _s = _g.set_index("날짜")["거래액"].sort_index()
                        _series = _s.resample(UNIT_CONFIG[unit]["rule"]).agg("mean")
                        if unit == "주별":
                            _series.index = _series.index - pd.Timedelta(days=6)
                        _series = _series[_series.index <= _sum_ref]
                        _raw = _s[_s.index <= raw_cutoff_date(_sum_ref, unit)]
                        _stats = compute_kpi_deltas(_series, unit, raw_daily=_raw)
                        if _stats is None or not _stats["current"] or _stats.get("yoy_delta") is None:
                            continue
                        _movers_b.append({
                            "카테고리": _cat_name, "거래액": _stats["current"], "전년비": _stats["yoy_delta"],
                            "작년거래액": _stats.get("yoy_value"),
                        })
                    if len(_movers_b) < 2:
                        st.caption("전년비 계산 가능한 카테고리 부족")
                        continue
                    _movers_b.sort(key=lambda r: r["전년비"], reverse=True)
                    # 상위 2개(상승) + 하위 2개(하락) — 핏플랍 종료 영향으로 슈즈가 당분간
                    # 계속 '최대 하락' 1위일 수 있어서, 그 다음(2위) 하락 카테고리도 봐야
                    # 실제 이상 신호를 놓치지 않는다.
                    _n_each = min(2, len(_movers_b) // 2) if len(_movers_b) >= 4 else 1
                    _tops = _movers_b[:_n_each]
                    _bottoms = _movers_b[-_n_each:][::-1] if _n_each > 0 else []  # 1위 하락부터 순서대로
                    _cards_html = ""
                    for _rank, _r in enumerate(_tops, start=1):
                        _tag = "최대 상승" if _rank == 1 else f"상승 {_rank}위"
                        _cards_html += (
                            f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:8px 10px;margin-bottom:6px;'>"
                            f"<div style='font-size:0.68rem;color:#16a34a;font-weight:600;'>{_tag}</div>"
                            f"<div style='font-size:0.85rem;font-weight:700;'>{_r['카테고리']}</div>"
                            f"<div style='font-size:0.72rem;'>{_r['거래액']:,.0f} · {format_delta_html(_r['전년비'])}</div>"
                            f"</div>"
                        )
                    for _rank, _r in enumerate(_bottoms, start=1):
                        _tag = "최대 하락" if _rank == 1 else f"하락 {_rank}위"
                        _cards_html += (
                            f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:8px 10px;margin-bottom:6px;'>"
                            f"<div style='font-size:0.68rem;color:#dc2626;font-weight:600;'>{_tag}</div>"
                            f"<div style='font-size:0.85rem;font-weight:700;'>{_r['카테고리']}</div>"
                            f"<div style='font-size:0.72rem;'>{_r['거래액']:,.0f} · {format_delta_html(_r['전년비'])}</div>"
                            f"</div>"
                        )
                    st.markdown(_cards_html, unsafe_allow_html=True)
                    _sum_category_movers.append((_hbpu, _tops, _bottoms, _movers_b))

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        st.markdown("---")

        # 규칙 기반 자동 인사이트 — 이미 계산된 _sum_bpu_rows/_sum_cfg/카테고리 하이라이트를
        # 그대로 재사용해서 화면 숫자와 100% 일치하는 요약을 만든다(LLM 호출 없음).
        _sum_rb_sections = generate_rule_based_insights(_sum_bpu_rows, _sum_cfg, category_movers=_sum_category_movers)
        render_insight_panel(_sum_rb_sections)

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        st.markdown("---")

        # ── 섹션 4: 월별 실적 비교 (26년 | 전년비 | 25년) — Total/정상/이월/입점 구분별로
        # 각각 표를 만든다(render_monthly_comparison_table 재사용, 2번 페이지와 공통). ──
        st.markdown(f"#### 📆 월별 실적 비교 (26년 vs 25년 · {_sum_segment})" + _ad_tag(), unsafe_allow_html=True)
        if df_traffic.empty:
            st.info("데이터가 없습니다.")
        else:
            _mc_bpu_defs = [("Total", ["e-영업1", "e-영업2", "e-영업3", "e-영업4"]), ("정상", ["e-영업1"]), ("이월", ["e-영업2"]), ("입점", ["e-영업3", "e-영업4"])]
            for _mc_bpu_label, _mc_bpu_list in _mc_bpu_defs:
                _mc_base = df_traffic[(df_traffic["BPU"].isin(_mc_bpu_list)) & (df_traffic["회원구분"] == _sum_segment)]
                if _mc_base.empty:  # 세그먼트별 행이 없는 소스면 전체로 폴백
                    _mc_base = df_traffic[df_traffic["BPU"].isin(_mc_bpu_list)]
                if len(_mc_bpu_list) > 1:  # Total처럼 여러 BPU를 합쳐야 하면 날짜별로 먼저 합산
                    _mc_base = _mc_base.groupby("날짜", as_index=False)[["거래액", "트래픽", "구매객수"]].sum()
                render_monthly_comparison_table(_mc_base, _mc_bpu_label)
                st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        st.markdown("---")

        # ── 섹션 5: 쿠폰 비용 스냅샷 ──
        st.markdown("#### 🎟️ 쿠폰 비용 (이번 달)" + _ad_tag(True, _sum_ref, unit), unsafe_allow_html=True)
        if df_coupon_daily.empty:
            st.info("쿠폰 데이터가 없습니다.")
        else:
            _cp_month_start = _sum_ref.replace(day=1)
            _cp_this_month = df_coupon_daily[
                (df_coupon_daily["날짜"] >= _cp_month_start) & (df_coupon_daily["날짜"] <= _sum_ref)
            ]
            _cp_total = _cp_this_month["쿠폰할인"].sum()
            _cp_gmv_month = df_traffic[
                (df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체")
                & (df_traffic["날짜"] >= _cp_month_start) & (df_traffic["날짜"] <= _sum_ref)
            ]["거래액"].sum()
            _cp_rate = (_cp_total / _cp_gmv_month * 100) if _cp_gmv_month else None
            _cp_cols = st.columns(3)
            with _cp_cols[0]:
                st.markdown(
                    f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:10px 12px;'>"
                    f"<div style='font-size:0.76rem;color:#6b7280;'>쿠폰할인(이번달 누계)</div>"
                    f"<div style='font-size:1.05rem;font-weight:700;'>{_cp_total:,.0f}</div></div>",
                    unsafe_allow_html=True,
                )
            with _cp_cols[1]:
                st.markdown(
                    f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:10px 12px;'>"
                    f"<div style='font-size:0.76rem;color:#6b7280;'>거래액(이번달 누계)</div>"
                    f"<div style='font-size:1.05rem;font-weight:700;'>{_cp_gmv_month:,.0f}</div></div>",
                    unsafe_allow_html=True,
                )
            with _cp_cols[2]:
                _rate_str = f"{_cp_rate:.2f}%" if _cp_rate is not None else "-"
                st.markdown(
                    f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:10px 12px;'>"
                    f"<div style='font-size:0.76rem;color:#6b7280;'>비용률</div>"
                    f"<div style='font-size:1.05rem;font-weight:700;color:#7c3aed;'>{_rate_str}</div></div>",
                    unsafe_allow_html=True,
                )
            st.caption("자세한 쿠폰 분석은 9번 페이지에서 확인하세요.")


# ============================================================
# 페이지 11: 마감 예상 실적 — 진행 중인 달을 일할계산으로 마감까지 추정해서
# Total/자사/정상/이월/입점 x 1~12월 표로 보여준다.
# ============================================================
# 연도별 EP 거래액 목표 (원) — 마감 예상 실적 페이지의 달성률 계산에 사용
# (연도별 EP 거래액 목표는 home_page.EP_YEARLY_GMV_TARGET 에서 관리 — 홈 화면과 공용)

if side["page"].startswith("10."):
    st.markdown("### 📈 마감 예상 실적")
    st.caption(
        "진행 중인(아직 안 끝난) 달은 지금까지 실적을 경과일수로 나눠 이번 달 전체 일수만큼 "
        "곱한 '일할계산' 방식으로 마감 시점 예상치를 추정해요. 지나간 달은 실제 확정값 그대로예요. "
        "비율 지표(CR/객단가)는 분자/분모를 각각 예상한 뒤 나눠서 계산해요(단순 평균 아님)."
    )

    if df_traffic.empty:
        st.info("데이터가 없습니다. 사이드바에서 ep_traffic.csv를 업로드해주세요.")
    else:
        _fc_abs_last = df_traffic["날짜"].max()
        _fc_cur_month_start = _fc_abs_last.replace(day=1)
        _fc_cur_month_end = (_fc_cur_month_start + pd.offsets.MonthBegin(1)) - pd.Timedelta(days=1)
        _fc_is_partial_month = (_fc_abs_last.year == forecast_year) and (_fc_cur_month_end > _fc_abs_last) and (_fc_cur_month_start <= _fc_abs_last)
        _fc_cur_month_num = _fc_abs_last.month if _fc_abs_last.year == forecast_year else None

        if _fc_is_partial_month:
            _fc_days_elapsed = df_traffic[
                (df_traffic["날짜"] >= _fc_cur_month_start) & (df_traffic["날짜"] <= _fc_abs_last)
            ]["날짜"].nunique()
            st.caption(
                f"📅 마감예상 대상: {_fc_cur_month_num}월 (지금까지 {_fc_days_elapsed}일 실적 → "
                f"{_fc_cur_month_end.day}일 기준으로 환산)"
            )

        _fc_excel_bytes = build_forecast_excel(df_traffic, df_coupon_daily, df_ep, forecast_year, _fc_cur_month_num)
        st.download_button(
            "⬇️ 엑셀 다운로드 (마감예상 전체)",
            data=_fc_excel_bytes,
            file_name=f"마감예상실적_{forecast_year}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        # --- 연간 EP 거래액 목표 달성률 ---
        # 목표는 연도별로 여기서 관리한다 (26년 EP 거래액 목표 467.5억).
        _fc_target = EP_YEARLY_GMV_TARGET.get(forecast_year)
        if _fc_target:
            _fc_gmv_tbl = build_forecast_table(
                df_traffic, "거래액", "거래액", None, forecast_year, is_ratio=False, ratio_scale=1.0,
            )
            _fc_tot = _fc_gmv_tbl.loc["Total"] if "Total" in _fc_gmv_tbl.index else None
            _fc_base = df_traffic[
                (df_traffic["BPU"] == "Total") & (df_traffic["회원구분"] == "전체") & (df_traffic["날짜"].dt.year == forecast_year)
            ]
            if _fc_tot is not None and not _fc_base.empty:
                _fc_actual = float(_fc_base["거래액"].astype("float64").sum())          # 1/1~최신일 실제 누적
                _fc_forecast_total = float(_fc_tot["합계"])                            # 확정월 + 당월 마감예상
                _fc_last_actual = _fc_base["날짜"].max()
                _fc_months_left = 12 - _fc_last_actual.month
                _fc_remain = _fc_target - _fc_forecast_total
                _fc_closed = [c for c in _fc_tot.index if c != "합계" and _fc_tot[c] > 0 and
                              not (_fc_is_partial_month and c == f"{_fc_cur_month_num}월")]
                _fc_closed_avg = float(sum(_fc_tot[c] for c in _fc_closed) / len(_fc_closed)) if _fc_closed else None

                def _eok(v):
                    return f"{v / 1e8:,.1f}억"

                _rate_actual = _fc_actual / _fc_target * 100
                _rate_fc = _fc_forecast_total / _fc_target * 100
                st.markdown(f"#### 🎯 {forecast_year}년 EP 거래액 목표 달성률" + _ad_tag(forecast_year >= EP_AD_APP_START.year), unsafe_allow_html=True)
                _kc = st.columns(4)
                _kpis = [
                    ("연간 목표", _eok(_fc_target), f"{_fc_target:,.0f}원"),
                    (f"현재 누적 달성률 ({_fc_last_actual.month}/{_fc_last_actual.day}까지)", f"{_rate_actual:.1f}%", f"{_eok(_fc_actual)} ({_fc_actual:,.0f}원)"),
                    (f"당월 마감예상 반영 달성률", f"{_rate_fc:.1f}%", f"{_eok(_fc_forecast_total)} ({_fc_forecast_total:,.0f}원)"),
                    ("잔여 목표", _eok(max(_fc_remain, 0)) if _fc_remain > 0 else "달성 🎉",
                     (f"남은 {_fc_months_left}개월 월평균 {_eok(_fc_remain / _fc_months_left)} 필요" if (_fc_remain > 0 and _fc_months_left > 0)
                      else ("목표 초과" if _fc_remain <= 0 else "")) ),
                ]
                for _col, (_t, _v, _sub) in zip(_kc, _kpis):
                    with _col:
                        st.markdown(
                            "<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 12px;min-height:104px;'>"
                            f"<div style='color:#6b7280;font-size:0.78rem;margin-bottom:4px;'>{_t}</div>"
                            f"<div style='font-size:1.45rem;font-weight:700;color:#111827;'>{_v}</div>"
                            f"<div style='font-size:0.74rem;color:#6b7280;margin-top:6px;'>{_sub}</div></div>",
                            unsafe_allow_html=True,
                        )
                _bar_pct = max(0.0, min(_rate_fc, 100.0))
                _bar_act = max(0.0, min(_rate_actual, 100.0))
                st.markdown(
                    "<div style='margin:10px 0 2px;font-size:0.78rem;color:#6b7280;'>진행률 (진한색: 현재 누적 · 연한색: 당월 마감예상까지)</div>"
                    "<div style='position:relative;height:16px;background:#e5e7eb;border-radius:8px;overflow:hidden;'>"
                    f"<div style='position:absolute;left:0;top:0;height:100%;width:{_bar_pct:.1f}%;background:#93c5fd;'></div>"
                    f"<div style='position:absolute;left:0;top:0;height:100%;width:{_bar_act:.1f}%;background:#2563eb;'></div>"
                    "</div>",
                    unsafe_allow_html=True,
                )
                if _fc_closed_avg and _fc_months_left > 0 and _fc_remain > 0:
                    _need_avg = _fc_remain / _fc_months_left
                    st.caption(
                        f"ℹ️ 남은 {_fc_months_left}개월 필요 월평균 {_eok(_need_avg)} vs 올해 마감월 월평균 {_eok(_fc_closed_avg)} "
                        f"(필요액은 마감월 평균의 {_need_avg / _fc_closed_avg * 100:.0f}%). 당월 마감예상은 일할계산이라 실제와 다를 수 있어요."
                    )
                else:
                    st.caption("ℹ️ 당월 마감예상은 일할계산이라 실제와 다를 수 있어요.")
                st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

        def _style_forecast_table(df, is_pct=False, is_currency_like=False):
            """마감예상 달 컬럼은 배경을 살짝 강조하고, 0(아직 안 온 달)은 빈칸(-)으로 표시."""
            _month_cols = [c for c in df.columns if c != "합계"]

            def _fmt(v):
                if v is None or pd.isna(v):
                    return "-"
                if v == 0:
                    return "-"
                if is_pct:
                    return f"{v:.1f}%"
                return f"{v:,.0f}"

            def _style_func(data):
                out = pd.DataFrame("", index=data.index, columns=data.columns)
                if _fc_is_partial_month and f"{_fc_cur_month_num}월" in out.columns:
                    out[f"{_fc_cur_month_num}월"] = "background-color: #fef3c7; font-weight: 600;"
                return out

            return df.style.format(_fmt).apply(_style_func, axis=None)

        _fc_metric_defs = [
            ("거래액", "거래액", None, False, False),
            ("트래픽", "트래픽", None, False, False),
            ("구매객수", "구매객수", None, False, False),
            ("객단가", "거래액", "구매객수", True, False),
            ("구매전환율(CR)", "구매객수", "트래픽", True, True),
        ]

        def _render_gmv_prev_year_expander(cur_tbl):
            """거래액 표 아래에 접었다 펼 수 있는 '작년 월별 거래액 + 전년비' 영역."""
            with st.expander(f"📊 {forecast_year - 1}년 월별 거래액 · 전년비 (펼쳐 보기)", expanded=False):
                prev_tbl = build_forecast_table(
                    df_traffic, "거래액", "거래액", None, forecast_year - 1, is_ratio=False, ratio_scale=1.0,
                )
                month_cols = [c for c in cur_tbl.columns if c != "합계"]
                # 올해 값이 있는 달(확정월 + 당월 마감예상)만 전년비를 계산한다
                live_months = [c for c in month_cols if (cur_tbl[c] > 0).any()]

                st.markdown(f"**{forecast_year - 1}년 월별 거래액** (합계 = {forecast_year - 1}년 연간)")
                st.dataframe(
                    prev_tbl.style.format(lambda v: "-" if (v is None or pd.isna(v) or v == 0) else f"{v:,.0f}", na_rep="-"),
                    use_container_width=True,
                )

                cum_name = f"누적(1~{len(live_months)}월)"
                month_num = lambda c: int(c.replace("월", ""))

                # ① 달력월 기준: 작년 같은 달 실제 마감 금액과 비교
                yoy = pd.DataFrame(index=cur_tbl.index, columns=month_cols + [cum_name], dtype=object)
                for row in cur_tbl.index:
                    for c in month_cols:
                        cv, pv = cur_tbl.loc[row, c], prev_tbl.loc[row, c] if row in prev_tbl.index else None
                        yoy.loc[row, c] = pct_delta_safe(cv, pv) if (c in live_months and cv and pv) else None
                    cum_c = float(sum(cur_tbl.loc[row, c] for c in live_months))
                    cum_p = float(sum((prev_tbl.loc[row, c] if row in prev_tbl.index else 0) for c in live_months))
                    yoy.loc[row, cum_name] = pct_delta_safe(cum_c, cum_p) if (cum_c and cum_p) else None

                # ② 동요일 기준: 올해 그 달의 각 날짜를 364일 전(같은 요일)과 비교 — BI '전년비 실적'과 같은 기준
                base = df_traffic[(df_traffic["회원구분"] == "전체")]
                def _daily_gmv(row):
                    bpus = FORECAST_BPU_ROWS[row]
                    sub = base[base["BPU"] == "Total"] if bpus is None else base[base["BPU"].isin(bpus)]
                    return sub.groupby("날짜")["거래액"].sum().astype("float64")

                yoy_dow = pd.DataFrame(index=cur_tbl.index, columns=month_cols + [cum_name], dtype=object)
                for row in cur_tbl.index:
                    daily = _daily_gmv(row)
                    cum_c = cum_p = 0.0
                    for c in month_cols:
                        if c not in live_months:
                            continue
                        m_start = pd.Timestamp(forecast_year, month_num(c), 1)
                        days = pd.date_range(m_start, m_start + pd.offsets.MonthEnd(0))
                        pv = float(daily.reindex(days - pd.Timedelta(days=364)).sum())
                        cv = float(cur_tbl.loc[row, c])  # 당월은 마감예상 금액 (일할계산)
                        yoy_dow.loc[row, c] = pct_delta_safe(cv, pv) if (cv and pv) else None
                        cum_c += cv
                        cum_p += pv
                    yoy_dow.loc[row, cum_name] = pct_delta_safe(cum_c, cum_p) if (cum_c and cum_p) else None

                def _fmt_yoy(v):
                    if v is None or pd.isna(v):
                        return "-"
                    return f"△{abs(v):.1f}%" if v < 0 else f"{v:.1f}%"

                def _color_yoy(v):
                    if v is None or pd.isna(v):
                        return ""
                    return "color: #dc2626; font-weight: 600;" if v < 0 else "color: #16a34a; font-weight: 600;"

                def _show_yoy(df_yoy):
                    # 숫자 NaN은 Streamlit 표가 'None'으로 그려서, 표시 문자열을 미리 만들고 색만 따로 입힌다
                    yoy_f = df_yoy.astype(float)
                    yoy_txt = yoy_f.map(_fmt_yoy)
                    yoy_clr = yoy_f.map(_color_yoy)
                    st.dataframe(yoy_txt.style.apply(lambda _d: yoy_clr, axis=None), use_container_width=True)

                note_cur = "당월은 마감예상 기준, " if _fc_is_partial_month else ""
                st.markdown(
                    f"**① 전년비 · 월마감 기준** — {forecast_year}년 월 합계 vs {forecast_year - 1}년 같은 달 마감 금액. "
                    f"{note_cur}누적은 {forecast_year}년 값이 있는 달만 같은 달끼리 비교"
                )
                _show_yoy(yoy)
                st.markdown(
                    f"**② 전년비 · 동요일 기준** — 각 날짜를 364일 전 같은 요일과 비교해요(BI '전년비 실적' 보고서와 같은 기준). "
                    f"{note_cur}요일 구성 차이 때문에 ①(월마감 기준)과 몇 %p 다를 수 있어요."
                )
                _show_yoy(yoy_dow)

        for _label, _num_col, _den_col, _is_ratio, _is_pct in _fc_metric_defs:
            st.markdown(f"#### {_label}" + _ad_tag(_num_col != "트래픽" and forecast_year >= EP_AD_APP_START.year), unsafe_allow_html=True)
            _tbl = build_forecast_table(
                df_traffic, _label, _num_col, _den_col, forecast_year,
                is_ratio=_is_ratio, ratio_scale=100 if _is_pct else 1.0,
            )
            _styled = _style_forecast_table(_tbl, is_pct=_is_pct)
            st.dataframe(_styled, use_container_width=True)
            if _label == "거래액":
                _render_gmv_prev_year_expander(_tbl)
            st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)

        # --- 전년비 (마감예상 달 vs 작년 같은 달 실제값) ---
        if _fc_is_partial_month:
            st.markdown("---")
            st.markdown(f"#### 📊 {_fc_cur_month_num}월 마감예상 vs 작년 {_fc_cur_month_num}월" + _ad_tag(forecast_year >= EP_AD_APP_START.year), unsafe_allow_html=True)
            _fc_yoy_rows = []
            for _label, _num_col, _den_col, _is_ratio, _is_pct in _fc_metric_defs:
                _cur_tbl = build_forecast_table(
                    df_traffic, _label, _num_col, _den_col, forecast_year,
                    is_ratio=_is_ratio, ratio_scale=100 if _is_pct else 1.0,
                )
                _prev_tbl = build_forecast_table(
                    df_traffic, _label, _num_col, _den_col, forecast_year - 1,
                    is_ratio=_is_ratio, ratio_scale=100 if _is_pct else 1.0,
                )
                _col_name = f"{_fc_cur_month_num}월"
                for _row_name in FORECAST_BPU_ROWS.keys():
                    _cur_v = _cur_tbl.loc[_row_name, _col_name] if _col_name in _cur_tbl.columns else None
                    _prev_v = _prev_tbl.loc[_row_name, _col_name] if _col_name in _prev_tbl.columns else None
                    _yoy = pct_delta_safe(_cur_v, _prev_v) if (_cur_v is not None and _prev_v) else None
                    _fc_yoy_rows.append({
                        "지표": _label, "구분": _row_name,
                        "마감예상": _cur_v, "작년실적": _prev_v, "전년비": _yoy,
                    })
            _fc_yoy_df = pd.DataFrame(_fc_yoy_rows)

            # 거래액/트래픽/구매객수/객단가는 정수(원/건)라 소수점이 붙으면 어색한데
            # (예: "3,735,352,832.0"), 구매전환율(CR)만 %라서 소수점 1자리가 필요함 —
            # 지표별로 다른 포맷을 쓴다.
            def _fmt_yoy_val(v):
                return "-" if v is None or pd.isna(v) or v == 0 else f"{v:,.0f}"

            def _fmt_yoy_val_pct(v):
                return "-" if v is None or pd.isna(v) or v == 0 else f"{v:,.1f}%"

            def _fmt_yoy_pct(v):
                return format_delta_text(v) if v is not None else "-"

            _fc_cr_mask = _fc_yoy_df["지표"] == "구매전환율(CR)"
            _fc_yoy_styled = _fc_yoy_df.style.format(
                {"마감예상": _fmt_yoy_val, "작년실적": _fmt_yoy_val, "전년비": _fmt_yoy_pct}
            ).format(
                {"마감예상": _fmt_yoy_val_pct, "작년실적": _fmt_yoy_val_pct},
                subset=pd.IndexSlice[_fc_cr_mask, ["마감예상", "작년실적"]],
            ).map(
                lambda v: ("color:#16a34a;" if v >= 0 else "color:#dc2626;") if isinstance(v, (int, float)) and pd.notna(v) else "",
                subset=["전년비"],
            )
            st.dataframe(_fc_yoy_styled, use_container_width=True, height=400)

            # 규칙 기반 자동 인사이트 — 실제 수기 리포트 양식(전년 동기간비/마감예상/
            # 핏플랍 제외/전달 비용률)에 맞춘 전용 함수. 숫자는 이 페이지의 다른 표들과
            # 같은 원본(df_traffic/df_category/df_coupon_daily)에서 새로 계산해서 항상 일치.
            try:
                _fc_rb = generate_forecast_report_insight(
                    df_traffic, df_category, df_coupon_daily, forecast_year, _fc_cur_month_num,
                )
                render_insight_panel(_fc_rb)
            except Exception:
                pass

        # --- 비용/비용률 (쿠폰 데이터, df_coupon_daily) ---
        if not df_coupon_daily.empty:
            st.markdown("#### 비용 (쿠폰할인)")
            _tbl_cost = build_forecast_table(df_coupon_daily, "비용", "쿠폰할인", None, forecast_year)
            st.dataframe(_style_forecast_table(_tbl_cost), use_container_width=True)
            st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)

            # 비용률 = 비용(쿠폰할인) ÷ 거래액 — 분자(쿠폰)와 분모(거래액)가 서로 다른
            # 데이터소스(df_coupon_daily / df_traffic)라 build_forecast_table 하나로는 못
            # 만들고, 각각 예상한 뒤 행 단위로 나눠서 직접 합친다(단순 평균 아님 원칙 유지).
            st.markdown("#### 비용률" + _ad_tag(forecast_year >= EP_AD_APP_START.year), unsafe_allow_html=True)
            _rate_rows = []
            for _row_name, _bpu_list in FORECAST_BPU_ROWS.items():
                _cost_nums, _ = compute_monthly_forecast_series(df_coupon_daily, "쿠폰할인", None, forecast_year, _bpu_list)
                _gmv_nums, _ = compute_monthly_forecast_series(df_traffic, "거래액", None, forecast_year, _bpu_list)
                _row = {"구분": _row_name}
                for _m in range(1, 13):
                    _c, _g = _cost_nums[_m - 1], _gmv_nums[_m - 1]
                    _row[f"{_m}월"] = (_c / _g * 100) if _g else (0.0 if _c == 0 else None)
                _tot_c, _tot_g = sum(_cost_nums), sum(_gmv_nums)
                _row["합계"] = (_tot_c / _tot_g * 100) if _tot_g else 0.0
                _rate_rows.append(_row)
            _tbl_rate = pd.DataFrame(_rate_rows).set_index("구분")
            st.dataframe(_style_forecast_table(_tbl_rate, is_pct=True), use_container_width=True)
            st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
        else:
            st.info("쿠폰 데이터가 없어서 비용/비용률은 건너뛰었어요 (사이드바에서 ep_coupon_daily.csv를 업로드하면 나와요).")

        # --- 전시상품수 (EP채널 데이터, df_ep) ---
        # df_ep는 원부매칭여부/최저가여부라는 추가 필터 축이 있어서, '전체(Total/Total)'
        # 기준으로 먼저 좁혀야 df_traffic과 같은 방식(BPU만 보는)으로 다룰 수 있다.
        _ep_total_scope = df_ep[(df_ep[COL_MATCH] == "Total") & (df_ep[COL_LOWEST] == "Total")]
        if not _ep_total_scope.empty:
            st.markdown("#### 전시상품수 (평균)")
            _ep_scope_renamed = _ep_total_scope.rename(columns={COL_DATE: "날짜", COL_BPU: "BPU"})
            _tbl_disp = build_forecast_table(_ep_scope_renamed, "전시상품수 (평균)", "평균 EP 전시 상품수", None, forecast_year, agg="avg")
            st.dataframe(_style_forecast_table(_tbl_disp), use_container_width=True)
            st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
        else:
            st.info("EP채널 데이터가 없어서 전시상품수는 건너뛰었어요 (사이드바에서 ep_data_long.csv를 업로드하면 나와요).")

        # --- 담달 목표 수립 ---
        # 목표 '전년비 %'만 입력받으면, 작년 같은 달 실적에 그 %를 적용해 목표 총액·
        # 핏플랍 제외 성장률·주차별 배분(작년 주차별 비중 적용)까지 전부 자동 계산한다.
        # 캠페인 계획 문구는 여전히 사람이 정하는 영역이라 자동 생성하지 않음.
        if _fc_cur_month_num is not None:
            st.markdown("---")
            _nm_next_month = _fc_cur_month_num + 1
            _nm_next_year = forecast_year
            if _nm_next_month > 12:
                _nm_next_month = 1
                _nm_next_year += 1
            _nm_ref_year = _nm_next_year - 1
            st.markdown(f"### 🎯 {_nm_next_year % 100}년 {_nm_next_month}월 목표 수립")
            _nm_pct = st.number_input(
                "목표 전년비(%)", value=0.0, step=0.5, format="%.1f",
                key=f"nm_target_pct_{_nm_next_year}_{_nm_next_month}",
                help="작년 같은 달 실적 대비 몇 % 성장을 목표로 할지 입력하면 목표 총액과 주차별 배분이 자동 계산돼요.",
            )
            _nm_result = compute_next_month_target(df_traffic, df_category, _nm_ref_year, _nm_next_month, _nm_pct)
            if _nm_result:
                _nm_lines = (
                    f"- {_nm_ref_year}년 {_nm_next_month}월 마감 {_nm_result['prev_actual'] / 1e8:.1f}억"
                    + (
                        f" / 핏플랍 거래액 : {_nm_result['ff_prev'] / 1e8:.1f}억 "
                        f"(핏플랍 제외 시, {_nm_result['prev_ex_ff'] / 1e8:.1f}억)"
                        if _nm_result["ff_prev"] else ""
                    )
                    + f"<br>- {_nm_next_year}년 {_nm_next_month}월 목표 {_nm_result['target_gmv'] / 1e8:.1f}억 "
                    f"(전년비 {format_delta_html(_nm_result['yoy_pct'])})"
                    + (
                        f" / 핏플랍 제외 시, 전년비 {format_delta_html(_nm_result['ex_ff_yoy_pct'])}"
                        if _nm_result["ff_prev"] else ""
                    )
                )
                st.markdown(
                    f"<div style='font-size:0.85rem;color:#374151;line-height:1.8;margin-bottom:10px;'>{_nm_lines}</div>",
                    unsafe_allow_html=True,
                )
                st.markdown(f"**{_nm_next_year}년 {_nm_next_month}월 목표 주차별 배분** (단위: 백만원)")
                st.markdown(
                    render_next_month_target_table(_nm_result, _nm_next_month, "target_weeks", "목표 거래액"),
                    unsafe_allow_html=True,
                )
                st.caption(f"ℹ️ 전년 동요일(364일 전) 일별 흐름을 따라 {_nm_next_year}년 {_nm_next_month}월 날짜별로 배분한 값이에요(1일·말일이 낀 주차는 짧아요) — TOTAL이 위 '{_nm_next_year}년 {_nm_next_month}월 목표' 금액과 일치해요.")
                st.markdown(f"**{_nm_ref_year}년 {_nm_next_month}월 실제 주차별 실적** (단위: 백만원)")
                st.markdown(render_next_month_target_table(_nm_result, _nm_next_month), unsafe_allow_html=True)
                st.caption(f"ℹ️ 이 표는 목표 %와 무관한 {_nm_ref_year}년 {_nm_next_month}월 실제 실적이에요 — TOTAL이 위 '{_nm_ref_year}년 {_nm_next_month}월 마감' 금액과 항상 일치해요.")
                _nm_excel_bytes = build_next_month_target_excel(_nm_result, _nm_ref_year, _nm_next_month, _nm_next_year)
                st.download_button(
                    "⬇️ 엑셀 다운로드",
                    data=_nm_excel_bytes,
                    file_name=f"{_nm_next_year}년_{_nm_next_month}월_목표수립.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"nm_target_excel_{_nm_next_year}_{_nm_next_month}",
                )
            else:
                st.info(f"{_nm_ref_year}년 {_nm_next_month}월 데이터가 없어서 목표를 계산할 수 없어요.")


# ============================================================
# 페이지 12: 행사 기간 비교 — 임의의 두 구간(보통 작년 vs 올해 같은 행사)을 BPU별/
# 카테고리별로 비교. 조회단위(일별/주별/월별)나 364일 고정 오프셋의 '전년동요일'
# 로직과 무관하게, 완전히 자유로운 두 날짜 구간을 받아서 일평균 기준으로 맞대본다
# (L:Festa처럼 행사 날짜가 해마다 며칠씩 밀리는 경우를 위한 페이지).
# ============================================================
if side["page"].startswith("12."):
    st.markdown("---")
    st.markdown("### 🎉 행사 기간 비교")

    if df_traffic.empty or df_category.empty:
        st.info("데이터가 없습니다. 사이드바에서 EP실적/카테고리 CSV를 업로드해주세요.")
    else:
        _event_cal = load_event_calendar()
        _event_options = []
        if not _event_cal.empty:
            _event_cal["표시"] = _event_cal.apply(
                lambda r: f"{int(r['연도'])}.{int(r['월']):02d} · {r['행사명']} "
                          f"({r['시작일'].strftime('%m/%d')}~{r['종료일'].strftime('%m/%d')})",
                axis=1,
            )
            _event_options = _event_cal["표시"].tolist()
        else:
            st.warning("event_calendar.csv가 없어서 행사 목록을 못 불러왔어요 — 아래에서 직접 기간을 입력해주세요.")

        ec1, ec2 = st.columns(2)
        with ec1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>이번 행사</div>", unsafe_allow_html=True)
            # 기본값은 이미 시작한 행사 중 가장 최근 것 (아직 시작 전인 예정 행사는 데이터가 없음)
            _started = _event_cal.index[_event_cal["시작일"] <= df_traffic["날짜"].max()]
            _sel_b_default = (list(_event_cal.index).index(_started[-1]) if len(_started) else len(_event_options) - 1) if _event_options else 0
            _sel_b_label = st.selectbox(
                "이번 행사", _event_options, index=_sel_b_default,
                key="event_b_select", label_visibility="collapsed",
            ) if _event_options else None

        # 이번 행사와 같은 '월 슬롯'의 작년 행사를 자동으로 찾아서 비교 대상 기본값으로 제안
        _default_a_idx = 0
        if _sel_b_label is not None:
            _row_b = _event_cal.loc[_event_cal["표시"] == _sel_b_label].iloc[0]
            _match = _event_cal[(_event_cal["연도"] == _row_b["연도"] - 1) & (_event_cal["월"] == _row_b["월"])]
            # 캘린더에 '전년비교행사'가 지정된 행사는 그 전년 행사를 우선 제안
            if "전년비교행사" in _event_cal.columns and pd.notna(_row_b.get("전년비교행사")):
                _pref = _event_cal[(_event_cal["연도"] == _row_b["연도"] - 1) & (_event_cal["행사명"] == _row_b["전년비교행사"])]
                if not _pref.empty:
                    _match = _pref
            if not _match.empty:
                _default_a_idx = _match.index[0]

        with ec2:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>비교할 행사 (보통 작년)</div>", unsafe_allow_html=True)
            _sel_a_label = st.selectbox(
                "비교할 행사", _event_options, index=_default_a_idx,
                key="event_a_select", label_visibility="collapsed",
            ) if _event_options else None

        _default_range_a = (
            (_event_cal.loc[_event_cal["표시"] == _sel_a_label, "시작일"].iloc[0].date(),
             _event_cal.loc[_event_cal["표시"] == _sel_a_label, "종료일"].iloc[0].date())
            if _sel_a_label is not None else (_dt.date(2025, 1, 1), _dt.date(2025, 1, 1))
        )
        _default_range_b = (
            (_event_cal.loc[_event_cal["표시"] == _sel_b_label, "시작일"].iloc[0].date(),
             _event_cal.loc[_event_cal["표시"] == _sel_b_label, "종료일"].iloc[0].date())
            if _sel_b_label is not None else (_dt.date.today(), _dt.date.today())
        )

        st.markdown("<div style='height:6px;'></div>", unsafe_allow_html=True)
        st.caption("자동으로 채워진 기간이 실제 행사일과 다르면 아래에서 직접 조정할 수 있어요.")
        ed1, ed2 = st.columns(2)
        _tr_min_d = df_traffic["날짜"].min().date()
        _tr_max_d = df_traffic["날짜"].max().date()

        # 진행 중인 행사(종료일이 아직 데이터 마지막 날보다 뒤)면 date_input의 기본값이
        # max_value를 넘어 StreamlitValueAboveMaxError가 난다 — 데이터 범위 안으로 잘라서 넣는다.
        def _clamp_range(_rng):
            _s, _e = max(_rng[0], _tr_min_d), min(_rng[1], _tr_max_d)
            return (min(_s, _e), _e)

        _is_partial_b = _default_range_b[1] > _tr_max_d
        _default_range_a = _clamp_range(_default_range_a)
        _default_range_b = _clamp_range(_default_range_b)
        if _is_partial_b:
            st.caption(f"ℹ️ 이번 행사는 아직 진행 중이라 데이터가 있는 {_tr_max_d.strftime('%m/%d')}까지만 기본값으로 채웠어요.")
        # 날짜 칸의 key에 선택한 행사를 넣어서, 행사를 바꾸면 그 행사 기간으로 새로 채워지게 한다
        # (key가 고정이면 처음 값을 계속 기억해서 행사를 바꿔도 날짜가 안 따라옴).
        # 같은 행사를 보는 동안 직접 조정한 기간은 그대로 유지된다.
        # 위쪽 행사 선택과 같은 순서: 왼쪽 = 이번, 오른쪽 = 비교
        with ed1:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>이번 기간</div>", unsafe_allow_html=True)
            range_b_input = st.date_input(
                "이번 기간", value=_default_range_b, min_value=_tr_min_d, max_value=_tr_max_d,
                key=f"event_range_b::{_sel_b_label}", label_visibility="collapsed",
            )
        with ed2:
            st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin-bottom:1px;'>비교 기간</div>", unsafe_allow_html=True)
            range_a_input = st.date_input(
                "비교 기간", value=_default_range_a, min_value=_tr_min_d, max_value=_tr_max_d,
                key=f"event_range_a::{_sel_a_label}", label_visibility="collapsed",
            )

        st.markdown("<div style='font-size:0.78rem;color:#6b7280;margin:6px 0 1px;'>비교 기준</div>", unsafe_allow_html=True)
        _cmp_mode_label = st.radio(
            "비교 기준", ["행사 진행일 (N일차끼리)", "동요일 (같은 요일끼리)"], horizontal=True,
            key="event_cmp_mode", label_visibility="collapsed",
            help="행사 진행일: 행사 첫날부터 1일차·2일차…끼리 비교해요 (보통은 이 기준). "
                 "동요일: 행사 시작 요일이 작년과 다를 때(예: 올해 월\\~월 / 작년 금\\~금) 같은 요일끼리 맞춰 비교해요.",
        )
        _cmp_mode = "동요일" if _cmp_mode_label.startswith("동요일") else "진행일"

        if not (
            isinstance(range_a_input, tuple) and len(range_a_input) == 2
            and isinstance(range_b_input, tuple) and len(range_b_input) == 2
        ):
            st.info("두 기간 모두 시작일~종료일을 선택해주세요.")
        else:
            range_a = (pd.Timestamp(range_a_input[0]), pd.Timestamp(range_a_input[1]))
            range_b = (pd.Timestamp(range_b_input[0]), pd.Timestamp(range_b_input[1]))
            _have_ev = set(pd.to_datetime(df_traffic["날짜"].unique()))
            _days_a, _days_b = resolve_event_days(_have_ev, range_a, range_b, _cmp_mode)
            _ndays_a, _ndays_b = len(_days_a), len(_days_b)
            def _fmt_ev_days(_ds):
                """실제로 비교에 쓰는 날짜를 짧게: 이어진 날짜는 '11/21~11/23', 아니면 '11/24, 11/25'."""
                if not _ds:
                    return "-"
                _contig = all((_ds[i + 1] - _ds[i]).days == 1 for i in range(len(_ds) - 1))
                if _contig and len(_ds) > 1:
                    return f"{_ds[0]:%Y-%m-%d}~{_ds[-1]:%m-%d} ({len(_ds)}일)"
                return ", ".join(f"{d:%m/%d}" for d in _ds) + f" ({len(_ds)}일)"

            _label_a = _sel_a_label.split(" · ")[0] if _sel_a_label else range_a_input[0].strftime("%Y.%m")
            _label_b = _sel_b_label.split(" · ")[0] if _sel_b_label else range_b_input[0].strftime("%Y.%m")

            st.markdown(
                f"<div style='background:#f8fafc;border:1px solid #e5e7eb;border-radius:8px;padding:10px 14px;margin:8px 0;'>"
                f"<div style='font-size:0.85rem;color:#374151;'>📅 <b>{_label_b}</b> {_fmt_ev_days(_days_b)}"
                f" &nbsp;vs&nbsp; <b>{_label_a}</b> {_fmt_ev_days(_days_a)}"
                f" &nbsp;·&nbsp; <b>{'동요일' if _cmp_mode == '동요일' else '행사 진행일'}</b> 기준 {_ndays_b}일 비교</div>"
                f"<div style='font-size:0.76rem;color:#6b7280;margin-top:3px;'>선택한 기간: 이번 {range_b_input[0]}~{range_b_input[1]} · "
                f"비교 {range_a_input[0]}~{range_a_input[1]} 중 위 날짜만 사용</div>"
                f"<div style='font-size:0.76rem;color:#6b7280;margin-top:3px;'>대응 날짜(이번 ↔ 비교): "
                f"{describe_event_pairs(_days_a, _days_b, _cmp_mode)}</div>"
                f"<div style='font-size:0.76rem;color:#6b7280;margin-top:3px;'>모든 값은 일평균(비교한 날짜의 합계 ÷ 일수) 기준이에요.</div></div>",
                unsafe_allow_html=True,
            )
            if _cmp_mode == "동요일":
                _drop_b = [d for d in pd.date_range(range_b[0], range_b[1]) if d in _have_ev and d not in set(_days_b)]
                if _drop_b:
                    st.caption(
                        "ℹ️ 같은 요일 짝이 없어서 비교에서 뺀 이번 기간 날짜: "
                        + ", ".join(f"{d.month}/{d.day}({'월화수목금토일'[d.weekday()]})" for d in _drop_b)
                    )
            elif _ndays_a != _ndays_b:
                st.caption(f"⚠️ 비교 기간이 이번 기간보다 짧아요 ({_ndays_a}일 vs {_ndays_b}일) — 있는 날짜까지만 비교해요.")

            try:
                _result = compute_event_comparison(df_traffic, df_category, df_coupon_daily, range_a, range_b, mode=_cmp_mode)
                render_event_comparison_summary(_result, label_a=_label_a, label_b=_label_b, ad_badge=_ad_tag(True, range_b_input[1]))

                # --- 일자별 추이: 이번 행사 날짜별 값 vs 위 '비교 기준'에 맞춘 비교 행사의 대응 날짜 값 ---
                st.markdown("---")
                st.markdown("#### 📈 일자별 추이 (이번 행사 vs 비교 행사)" + _ad_tag(st.session_state.get("event_trend_metric", "거래액") != "트래픽", range_b_input[1]), unsafe_allow_html=True)
                _et_c1, _et_c2, _et_c3 = st.columns([3, 1, 1])
                with _et_c1:
                    _et_metric = st.radio(
                        "지표", ["트래픽", "거래액", "구매객수", "CR", "객단가"], index=1, horizontal=True,
                        key="event_trend_metric", label_visibility="collapsed",
                    )
                with _et_c2:
                    _et_bpu = st.selectbox(
                        "매체", ["전체", "e-영업1", "e-영업2", "e-영업3", "e-영업4", "자사", "입점"],
                        key="event_trend_bpu", label_visibility="collapsed",
                    )
                # 카테고리: 선택한 매체에 실제로 있는 카테고리만 보여준다 ('전체'는 EP실적 기준)
                _et_cat_src = df_category
                if "회원구분" in _et_cat_src.columns:
                    _et_cat_src = _et_cat_src[_et_cat_src["회원구분"] == "전체"]
                _et_cat_src = _et_cat_src[_et_cat_src["브랜드"] == "전체"]
                if _et_bpu in BPU_GROUPS:
                    _et_cat_src = _et_cat_src[_et_cat_src["BPU"].isin(BPU_GROUPS[_et_bpu])]
                elif _et_bpu != "전체":
                    _et_cat_src = _et_cat_src[_et_cat_src["BPU"] == _et_bpu]
                _et_cat_opts = ["전체"] + sorted(c for c in _et_cat_src["카테고리"].dropna().unique() if c != "전체")
                with _et_c3:
                    _et_cat = st.selectbox(
                        "카테고리", _et_cat_opts, key="event_trend_cat", label_visibility="collapsed",
                    )
                if not _days_b:
                    st.info("이번 기간에 데이터가 있는 날짜가 아직 없어요.")
                else:
                    if _et_cat != "전체":
                        # 카테고리 선택 시: 카테고리 데이터를 날짜별로 합산하고 CR/객단가는 합계/합계로 계산
                        _et_cs = _et_cat_src[_et_cat_src["카테고리"] == _et_cat].groupby("날짜", as_index=False)[
                            ["트래픽", "거래액", "구매객수"]
                        ].sum()
                        _et_cs["CR"] = (_et_cs["구매객수"] / _et_cs["트래픽"] * 100).where(_et_cs["트래픽"] > 0)
                        _et_cs["객단가"] = (_et_cs["거래액"] / _et_cs["구매객수"]).where(_et_cs["구매객수"] > 0)
                        _et_base = _et_cs
                    elif _et_bpu in BPU_GROUPS:
                        _et_base = aggregate_traffic(df_traffic, BPU_GROUPS[_et_bpu], "전체")
                    else:
                        _et_base = df_traffic[
                            (df_traffic["BPU"] == ("Total" if _et_bpu == "전체" else _et_bpu)) & (df_traffic["회원구분"] == "전체")
                        ]
                    _et_s = _et_base.set_index("날짜")[_et_metric].sort_index()
                    _et_s = _et_s[~_et_s.index.duplicated(keep="last")]
                    _pad = len(_days_b) - len(_days_a)
                    _et_prev = [_et_s.get(d) for d in _days_a] + [None] * max(_pad, 0)
                    _et_actual = list(_days_a) + list(_days_b[len(_days_a):])
                    _et_leg = (
                        f"{_label_a.split('.')[0][-2:]}년 행사 ({'같은 요일' if _cmp_mode == '동요일' else '같은 진행일'})"
                    )
                    _et_df = pd.DataFrame({_et_metric: [_et_s.get(d) for d in _days_b]}, index=pd.DatetimeIndex(_days_b))
                    _et_df[f"{_et_metric}(비교)"] = _et_prev
                    render_line_chart(
                        _et_df, height=350, unit="일별", yoy_actual_dates=_et_actual, yoy_legend_label=_et_leg,
                        period_notes=period_notes_for(_et_bpu, _et_cat),
                    )
                    st.caption(
                        f"{_et_bpu} · {_et_cat} · {_et_metric} · 파란 선 = 이번 행사 날짜별 값, 하늘색 선 = 비교 행사의 대응 날짜 값 "
                        f"({'같은 요일끼리' if _cmp_mode == '동요일' else '행사 N일차끼리'}). 점에 마우스를 올리면 실제 비교 날짜와 전년비가 나와요. "
                        "대응 날짜는 위 '대응 날짜(이번 ↔ 비교)'와 같아요."
                    )

                # --- 행사 상세 실적 (전년동요일): 올해 행사 기간 vs 364일 전 같은 요일 구간 ---
                st.markdown("---")
                _ev_name = _sel_b_label.split(" · ")[1].split(" (")[0] if (_sel_b_label and " · " in _sel_b_label) else "행사"
                st.markdown(f"#### 📑 {_ev_name} 상세 실적 (전년 행사기간 기준)" + _ad_tag(True, range_b_input[1]), unsafe_allow_html=True)
                _ev_agg_label = st.radio(
                    "집계 방식", ["기간 합계", "일평균"], horizontal=True, key="event_detail_agg",
                    label_visibility="collapsed",
                )
                _ev_detail = compute_event_detail(df_traffic, range_b, "mean" if _ev_agg_label == "일평균" else "sum", range_a=range_a, mode=_cmp_mode)
                if _ev_detail["cur"] is None:
                    st.info("이번 기간에 데이터가 있는 날짜가 아직 없어요.")
                else:
                    _ev_ya, _ev_yb = _ev_detail["prev"][0].year, _ev_detail["cur"][0].year
                    _ev_title = f"{_ev_name} 상세 실적"
                    _ev_pairs_txt = (
                        f"{_ev_yb}년 {_ev_detail['cur'][0].strftime('%m/%d')} – {_ev_detail['cur'][1].strftime('%m/%d')} vs "
                        f"{_ev_ya}년 행사 기간 {_ev_detail['prev'][0].strftime('%m/%d')} – {_ev_detail['prev'][1].strftime('%m/%d')} "
                        if _cmp_mode != "동요일" else
                        f"{_ev_yb}년 {_ev_detail['cur'][0].strftime('%m/%d')} – {_ev_detail['cur'][1].strftime('%m/%d')} vs "
                        f"{_ev_ya}년 같은 요일 날짜({', '.join(d.strftime('%m/%d') for d in _ev_detail['prev_days'])}) "
                    )
                    st.caption(
                        _ev_pairs_txt
                        + f"({_ev_detail['n']}일, {'동요일' if _cmp_mode == '동요일' else '행사 진행일'} 기준) · 거래액 단위 백만원 · CR/객단가는 합계 기준 재계산 · "
                        "비교 기간은 위에서 고른 '비교 기간'(작년 행사)을 그대로 써요"
                    )
                    _ev_cat = (
                        compute_event_category_detail(
                            df_category, range_b, "mean" if _ev_agg_label == "일평균" else "sum", range_a=range_a,
                            df_traffic=df_traffic, mode=_cmp_mode,
                        ) if not df_category.empty else None
                    )
                    _ev_xlsx = build_event_detail_excel(_ev_detail, _ev_title, _ev_ya, _ev_yb)
                    if _ev_cat is not None:
                        _ev_xlsx = add_event_category_sheet(_ev_xlsx, _ev_cat, _ev_name, _ev_ya, _ev_yb)
                    st.download_button(
                        "⬇️ 행사 상세 실적 엑셀 다운로드 (BPU별 + 카테고리별 시트)",
                        data=_ev_xlsx,
                        file_name=f"행사상세실적_{range_b_input[0].strftime('%Y%m%d')}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key="event_detail_dl",
                    )
                    render_event_detail_html(_ev_detail, _ev_title, _ev_ya, _ev_yb)

                    if _ev_cat is not None and _ev_cat["n"]:
                        st.markdown(f"##### 📋 {_ev_name} 카테고리별 상세 (정상 / 이월 / 입점)" + _ad_tag(True, range_b_input[1]), unsafe_allow_html=True)
                        st.caption(
                            "소계 행(전체 / 3BPU / 4BPU)은 위 BPU 표와 같은 전체 실적(EP실적) 기준이고, "
                            "카테고리 행은 카테고리 원본이라 여러 카테고리에 걸친 구매가 중복 집계돼 합계가 소계보다 클 수 있어요 · "
                            "증감 = 올해 − 작년(CR은 %p) · 거래액 단위 백만원"
                        )
                        _evc_metrics = ["거래액", "트래픽", "구매객수", "CR", "객단가"]
                        for _row_metrics in (_evc_metrics[:3], _evc_metrics[3:]):
                            _evc_cols = st.columns(3)
                            for _col, _m in zip(_evc_cols, _row_metrics):
                                with _col:
                                    st.markdown(
                                        render_event_category_table_html(
                                            _ev_cat, _m, f"{_ev_name} 카테고리별 {_m}", _ev_ya, _ev_yb
                                        ),
                                        unsafe_allow_html=True,
                                    )
                st.markdown("---")

                st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
                with st.expander("📋 상세 표 보기 (BPU별 전체 지표 · 카테고리별 전체 목록)", expanded=False):
                    render_event_comparison_tables(_result, label_a=_label_a, label_b=_label_b, ad_badge=_ad_tag(True, range_b_input[1]))

                _xlsx = build_event_comparison_excel(_result, label_a=_label_a, label_b=_label_b)
                st.download_button(
                    "⬇️ 엑셀 다운로드",
                    data=_xlsx,
                    file_name=f"행사비교_{range_b_input[0].strftime('%Y%m%d')}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            except Exception as _e:
                st.error(f"비교표 생성 중 문제가 발생했어요: {_e}")


# ============================================================
# 페이지 13: 명품 채널별 실적 — 유입채널(EP/직접/광고/제휴/PUSH)별 명품 거래액을 전년 동요일과 비교.
# 26년 9월부로 쥬얼리(순금+실버)가 잡화>명품으로 옮겨져 기존 카테고리 실적과 범위가 달라서, 별도
# raw(명품실적(순금제외)/(순금+실버).csv -> ep_luxury_channel.csv)로 '전체'와 '순금+실버 제외'를 나눠 본다.
# ============================================================
if side["page"].startswith("13."):
    st.markdown("---")
    st.markdown("### 💎 명품 채널별 실적")
    st.caption(
        "26년 9월부로 쥬얼리(순금+실버)가 잡화 > 명품 카테고리로 바뀌었어요. 여기 데이터는 25년 명품 기준으로 집계한 raw라 "
        "카테고리 실적과 조금 다를 수 있어요(단위: 거래액 백만원 · 주문고객수 명, 전년비는 위 '비교 기준'을 따라요: 동요일 = 364일 전 같은 요일, 동일 = 작년 같은 월·일)."
    )
    if df_lux.empty:
        st.info("명품 채널 데이터가 없어요. 명품실적 CSV 2개를 올리고 convert_luxury.py를 실행하면 나와요.")
    else:
        _lux_last = df_lux["날짜"].max().normalize()
        _lux_first = df_lux["날짜"].min().normalize()
        _lux_pd = _lux_agg == "일평균"
        _lux_in = stable_range("lux_range", _lux_in, (_lux_last.replace(day=1).date(), _lux_last.date()))
        if not (isinstance(_lux_in, tuple) and len(_lux_in) == 2):
            st.info("시작일~종료일을 선택해주세요.")
        else:
            _rc = (pd.Timestamp(_lux_in[0]), pd.Timestamp(_lux_in[1]))
            _rp = (shift_prev_year(_rc[0], _lux_basis), shift_prev_year(_rc[1], _lux_basis))
            st.caption(f"📅 올해 {_rc[0]:%Y-%m-%d} – {_rc[1]:%Y-%m-%d} vs 전년 {_lux_basis} {_rp[0]:%Y-%m-%d} – {_rp[1]:%Y-%m-%d} ({"364일 전, 같은 요일끼리 비교" if _lux_basis == "동요일" else "작년 같은 월·일 비교"})")

            # 객단가는 비율 지표라 거래액(분자)·주문고객수(분모) 일자표를 따로 들고 다니다가 기간 합계끼리 나눈다
            # (_n_* = 분모, 거래액/주문고객수 지표일 땐 None)
            _lux_ratio = _lux_metric == "객단가"
            _lux_num_m = "거래액" if _lux_ratio else _lux_metric

            def _lux_daily(kind_key, value):
                return luxury_daily_by_channel(df_lux, LUXURY_KIND_OPTIONS[kind_key], _lux_cust, value)

            _d_all, _d_ex, _d_sel = (_lux_daily(k, _lux_num_m) for k in ["전체 (순금+실버 포함)", "순금+실버 제외", _lux_view])
            _n_all, _n_ex, _n_sel = (
                (_lux_daily(k, "주문고객수") for k in ["전체 (순금+실버 포함)", "순금+실버 제외", _lux_view])
                if _lux_ratio else (None, None, None)
            )
            # 거래액은 백만원, 주문고객수는 명, 객단가는 원 단위로 보여준다
            _lux_div = 1e6 if _lux_metric == "거래액" else 1.0
            _lux_ul = {"거래액": "백만원", "주문고객수": "명"}.get(_lux_metric, "원")
            _lux_vf, _lux_pf = f"{_lux_metric}({_lux_ul})", f"전년({_lux_ul})"
            # 제목에 붙는 선택 표시 (예: "순금+실버 제외 · 신규 · 주문고객수")
            _lux_tag = _lux_view + ("" if _lux_cust == "전체" else f" · {_lux_cust}") + f" · {_lux_metric}"
            _lux_fsfx = ("" if _lux_cust == "전체" else f"_{_lux_cust}") + ("" if _lux_metric == "거래액" else f"_{_lux_metric}")
            if _lux_cust != "전체" or _lux_metric != "거래액":
                st.caption(
                    f"👥 고객: **{_lux_cust}**"
                    + (" (당년 신규 고객 = 원본 당년신규여부 Y)" if _lux_cust == "신규" else " (원본 당년신규여부 N)" if _lux_cust == "기존" else "")
                    + f" · 지표: **{_lux_metric}**"
                    + (" — 채널 '합계'는 채널별 주문고객수를 더한 값이라 여러 채널로 산 고객은 중복돼요." if _lux_metric == "주문고객수" else "")
                    + (" — 객단가 = 기간 거래액 합계 ÷ 주문고객수 합계(일평균/누적 구분 없음). '합계' 객단가의 고객수는 채널별 고객수를 더한 값이에요."
                       if _lux_ratio else "")
                )

            def _lux_m(v):
                if v is None or pd.isna(v):
                    return "-"
                return f"{v / _lux_div:,.1f}" if (_lux_pd and not _lux_ratio) else f"{v / _lux_div:,.0f}"

            def _lux_delta(v):
                return format_delta_html(v) if v is not None else "-"

            def _lux_card(title, daily, den=None):
                rows = {r["채널"]: r for r in compute_luxury_channel_compare(daily, _rc, _rp, _lux_pd, den=den)}

                def _line(label, r):
                    return (
                        "<div style='display:flex;justify-content:space-between;font-size:0.85rem;margin-top:3px;'>"
                        f"<span>{label}</span><span>{_lux_m(r['올해'])} "
                        f"<span style='color:#9ca3af;'>(전년 {_lux_m(r['전년'])})</span> {_lux_delta(r['전년비'])}</span></div>"
                    )
                ep_line = _line("EP 채널", rows["EP"]) if "EP" in rows else ""
                return (
                    "<div style='border:1px solid #e5e7eb;border-radius:8px;padding:12px 14px;background:#fafafa;'>"
                    f"<div style='font-weight:700;margin-bottom:4px;'>{title}</div>"
                    + _line("명품 합계", rows["합계"]) + ep_line + "</div>"
                )

            # 핵심 두 가지: ① 전체가 느는가 ② 순금+실버 빼고도 느는가
            _kc1, _kc2 = st.columns(2)
            with _kc1:
                st.markdown(_lux_card("① 전체 (순금+실버 포함)" + _ad_tag(True, _rc[1]), _d_all, _n_all), unsafe_allow_html=True)
            with _kc2:
                st.markdown(_lux_card("② 순금+실버 제외", _d_ex, _n_ex), unsafe_allow_html=True)

            if _ad_on:
                st.caption(
                    "쇼검 APP 원본에는 순금+실버 구분이 없어서 전체 (순금+실버 포함)에만 합산돼요. "
                    "순금+실버 제외·순금+실버만은 원본 그대로예요. 합산한 금액은 광고에서 EP로 옮긴 거라 명품 합계는 같아요."
                )

            # 채널별 비교표 (선택한 구분)
            st.markdown(f"#### 채널별 비교 · {_lux_tag} · {_lux_agg}" + _ad_tag(_lux_view.startswith("전체"), _rc[1]), unsafe_allow_html=True)
            _ch_rows = compute_luxury_channel_compare(_d_sel, _rc, _rp, _lux_pd, den=_n_sel)
            _hdr = "".join(f"<th style='text-align:right;'>{h}</th>" for h in ["올해", "전년", "증감", "전년비", "올해 비중", "전년 비중"])

            def _lux_diff(v):
                # 증감 금액: 감소(-)는 빨강, 증가(+)는 초록 — 전년비와 같은 색 규칙
                if v is None or pd.isna(v):
                    return "-"
                m = v / _lux_div
                txt = f"{m:+,.1f}" if (_lux_pd and not _lux_ratio) else f"{m:+,.0f}"
                if float(txt.replace(",", "")) == 0:
                    return "0"
                return f"<span class='delta {'up' if m > 0 else 'down'}'>{txt}</span>"

            def _lux_pct(v):
                return "-" if v is None else f"{v:.1f}%"

            _body = ""
            for r in _ch_rows:
                _bold = "font-weight:700;background:#f3f4f6;" if r["채널"] == "합계" else ""
                _body += (
                    f"<tr style='{_bold}'><td class='m'>{r['채널']}</td>"
                    f"<td style='text-align:right;'>{_lux_m(r['올해'])}</td><td style='text-align:right;'>{_lux_m(r['전년'])}</td>"
                    f"<td style='text-align:right;'>{_lux_diff(r['증감'])}</td>"
                    f"<td style='text-align:right;'>{_lux_delta(r['전년비'])}</td>"
                    f"<td style='text-align:right;'>{_lux_pct(r['비중'])}</td><td style='text-align:right;'>{_lux_pct(r['전년비중'])}</td></tr>"
                )
            st.markdown(
                f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr><th>채널</th>{_hdr}</tr></thead><tbody>{_body}</tbody></table></div>",
                unsafe_allow_html=True,
            )

            # 기간별 채널 거래액 (일자별/주차별/월별, 누적·일평균, 정렬) — 누적 데이터 화면과 같은 방식
            st.markdown(f"#### 기간별 채널 {_lux_metric} · {_lux_tag} · {_lux_agg}" + _ad_tag(_lux_view.startswith("전체"), _rc[1]), unsafe_allow_html=True)
            _rule = {"일자별": "D", "주차별": "W-SUN", "월별": "ME"}[_lux_unit]
            def _lux_period(num, den, rule):
                """기간별(rule=None이면 전체 기간 한 줄) 집계. 비율 지표면 합계끼리 나눔(분모 0 -> NaN)."""
                if den is None:
                    return num.resample(rule).agg("mean" if _lux_pd else "sum") if rule else (num.mean() if _lux_pd else num.sum())
                _nn = num.resample(rule).sum() if rule else num.sum()
                _dd = den.resample(rule).sum() if rule else den.sum()
                return _nn / _dd.where(_dd > 0)

            _per = _d_sel.loc[_rc[0]:_rc[1]]
            _per_den = _n_sel.loc[_rc[0]:_rc[1]] if _lux_ratio else None
            _per_res = _lux_period(_per, _per_den, _rule)
            _unit_key = {"일자별": "일별", "주차별": "주별", "월별": "월별"}[_lux_unit]
            _per_rows, _per_export = [], []
            _tot_row = _lux_period(_per, _per_den, None)
            for _idx in sorted(_per_res.index, reverse=(_lux_sort == "최신순")):
                _lbl_date = _idx - pd.Timedelta(days=6) if _lux_unit == "주차별" else _idx
                _lbl = make_period_label(_lbl_date, _unit_key)
                _per_rows.append(
                    f"<tr><td class='m'>{_lbl}</td>" + "".join(f"<td style='text-align:right;'>{_lux_m(_per_res.loc[_idx, c])}</td>" for c in _d_sel.columns) + "</tr>"
                )
                _per_export.append({"구분": _lbl, **{c: float(_per_res.loc[_idx, c]) for c in _d_sel.columns}})
            _tot_html = (
                "<tr style='background:#f3f4f6;font-weight:700;'><td class='m'>합계</td>"
                + "".join(f"<td style='text-align:right;'>{_lux_m(_tot_row[c])}</td>" for c in _d_sel.columns) + "</tr>"
            )
            _per_export.insert(0, {"구분": "합계", **{c: float(_tot_row[c]) for c in _d_sel.columns}})
            st.markdown(
                "<div style='overflow-x:auto;max-height:420px;overflow-y:auto;'><table class='summary-table'><thead><tr><th>구분</th>"
                + "".join(f"<th style='text-align:right;'>{c}</th>" for c in _d_sel.columns)
                + f"</tr></thead><tbody>{_tot_html}{''.join(_per_rows)}</tbody></table></div>",
                unsafe_allow_html=True,
            )
            render_excel_download(pd.DataFrame(_per_export), f"명품채널_기간별_{_lux_view.split(' ')[0]}{_lux_fsfx}_{_lux_unit}_{_lux_agg}.xlsx", label="⬇️ 기간별 엑셀")

            import altair as alt
            _LUX_COLORS = {"EP": "#2563eb", "직접": "#9ca3af", "광고": "#f59e0b", "제휴": "#10b981", "PUSH": "#a78bfa"}
            _ch_only = [c for c in _d_sel.columns if c != "합계"]
            _lab_chrono = [make_period_label(_i - pd.Timedelta(days=6) if _lux_unit == "주차별" else _i, _unit_key) for _i in _per_res.index]
            # 툴팁용 전년 값: 같은 기간을 선택한 비교 기준(동요일 364일 전 / 동일 1년 전)으로 옮겨서 같은 방식으로 집계
            _lux_shift = pd.Timedelta(days=364) if _lux_basis == "동요일" else pd.DateOffset(years=1)
            _prev_sh = _d_sel.copy()
            _prev_sh.index = _prev_sh.index + _lux_shift
            _prev_den = None
            if _lux_ratio:
                _prev_den = _n_sel.copy()
                _prev_den.index = _prev_den.index + _lux_shift
                _prev_den = _prev_den.loc[_rc[0]:_rc[1]]
            _prev_res = _lux_period(_prev_sh.loc[_rc[0]:_rc[1]], _prev_den, _rule).reindex(_per_res.index)

            def _yoy_pct(c_v, p_v):
                return ((c_v / p_v - 1) * 100) if (pd.notna(p_v) and p_v > 0) else None

            _bar_df = pd.DataFrame([
                {
                    "기간": _lab_chrono[_k], "채널": c, _lux_vf: float(_per_res.iloc[_k][c]) / _lux_div,
                    _lux_pf: (float(_prev_res.iloc[_k][c]) / _lux_div) if pd.notna(_prev_res.iloc[_k][c]) else None,
                    "전년비(%)": _yoy_pct(float(_per_res.iloc[_k][c]), _prev_res.iloc[_k][c]),
                }
                for _k in range(len(_per_res)) for c in _ch_only
            ])
            if not _bar_df.empty:
                st.markdown(f"**채널별 {_lux_metric} 추이 · {_lux_tag} · {_lux_unit} · {_lux_agg} ({_lux_ul})**")
                _bc1, _bc2 = st.columns([1, 3])
                with _bc1:
                    _bar_kind = st.radio("차트 형태", ["선", "묶음 막대", "누적 막대"], horizontal=True, key="lux_bar_kind", label_visibility="collapsed")
                with _bc2:
                    _bar_chs = st.multiselect("표시 채널", _ch_only, default=_ch_only, key="lux_bar_chs", label_visibility="collapsed")
                _bdf = _bar_df[_bar_df["채널"].isin(_bar_chs)]
                _ccolor = alt.Color("채널:N", sort=_ch_only, scale=alt.Scale(domain=_ch_only, range=[_LUX_COLORS.get(c, "#6b7280") for c in _ch_only]),
                                    legend=alt.Legend(orient="top", title=None))
                _xax = alt.X("기간:N", sort=_lab_chrono, title=None, axis=alt.Axis(labelAngle=-45, labelOverlap=True))
                _tip = ["기간", "채널", alt.Tooltip(f"{_lux_vf}:Q", format=",.1f"),
                        alt.Tooltip(f"{_lux_pf}:Q", format=",.1f"), alt.Tooltip("전년비(%):Q", format="+.1f")]
                _zero_b = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#9ca3af").encode(y="y:Q")
                if _bar_kind == "선":
                    _big = alt.Chart(_bdf).mark_line(point=alt.OverlayMarkDef(size=60)).encode(
                        x=_xax, y=alt.Y(f"{_lux_vf}:Q", title=_lux_vf), color=_ccolor,
                        strokeWidth=alt.condition(alt.datum.채널 == "EP", alt.value(4.5), alt.value(2)), tooltip=_tip,
                    )
                    _fig = _zero_b + _big
                elif _bar_kind == "묶음 막대":
                    _fig = alt.Chart(_bdf).mark_bar().encode(
                        x=_xax, xOffset=alt.XOffset("채널:N", sort=_ch_only), y=alt.Y(f"{_lux_vf}:Q", title=_lux_vf),
                        color=_ccolor, tooltip=_tip,
                    )
                else:
                    _fig = alt.Chart(_bdf).mark_bar().encode(
                        x=_xax, y=alt.Y(f"{_lux_vf}:Q", stack=True, title=_lux_vf), color=_ccolor, tooltip=_tip,
                    )
                st.altair_chart(_fig.properties(height=340), use_container_width=True)
                st.caption("EP를 굵은 선으로 강조했어요. 막대로 볼 때는 '묶음 막대'가 채널끼리 비교하기 좋아요. 취소가 먼저 잡힌 날은 값이 마이너스로 내려가요.")

            # 월별 전년비 (모든 달에 위에서 고른 비교 기준을 똑같이 적용)
            st.markdown(f"#### 월별 전년비 · {_lux_tag} · {_lux_agg}" + _ad_tag(_lux_view.startswith("전체")), unsafe_allow_html=True)
            _mon = compute_luxury_monthly_yoy(_d_sel, _lux_last.year, _lux_last, _lux_pd, _lux_basis, den=_n_sel)
            _cols = list(_d_sel.columns)
            _partial_note = f"<br><span style='font-weight:400;color:#9ca3af;font-size:0.72rem;'>(~{_lux_last.day}일 누계)</span>"
            _mh = "".join(
                f"<th style='text-align:right;'>{m}월{_partial_note if v['_partial'] else ''}</th>" for m, v in _mon.items()
            )
            _mb = ""
            for ch in _cols:
                _bold = "font-weight:700;background:#f3f4f6;" if ch == "합계" else ""
                _cells = "".join(f"<td style='text-align:right;'>{_lux_delta(v[ch][2])}</td>" for v in _mon.values())
                _mb += f"<tr style='{_bold}'><td class='m'>{ch}</td>{_cells}</tr>"
            st.markdown(
                f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr><th>채널</th>{_mh}</tr></thead><tbody>{_mb}</tbody></table></div>",
                unsafe_allow_html=True,
            )
            _z = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#9ca3af", strokeDash=[4, 4]).encode(y="y:Q")
            _mon_rows = [
                {"월": f"{m}월", "채널": ch, "전년비(%)": v[ch][2]}
                for m, v in _mon.items() for ch in _cols if v[ch][2] is not None
            ]
            if _mon_rows:
                _mon_order = [f"{m}월" for m in _mon]
                st.markdown(f"**채널별 월별 전년비 · {_lux_tag}** (EP 굵은 선)")
                _ln = alt.Chart(pd.DataFrame(_mon_rows)).mark_line(point=True).encode(
                    x=alt.X("월:N", sort=_mon_order, title=None, axis=alt.Axis(labelAngle=0)),
                    y=alt.Y("전년비(%):Q", title="전년비(%)"),
                    color=alt.Color("채널:N", sort=_cols, legend=alt.Legend(orient="top", title=None),
                                    scale=alt.Scale(domain=_cols, range=[_LUX_COLORS.get(c, "#111827") for c in _cols])),
                    strokeWidth=alt.condition(alt.datum.채널 == "EP", alt.value(4), alt.value(1.8)),
                    tooltip=["월", "채널", alt.Tooltip("전년비(%):Q", format=".1f")],
                )
                st.altair_chart((_z + _ln).properties(height=300), use_container_width=True)

            # 핵심 질문: 전체(순금+실버 포함) vs 순금+실버 제외 — 합계와 EP의 월별 전년비
            _mon_all = compute_luxury_monthly_yoy(_d_all, _lux_last.year, _lux_last, _lux_pd, _lux_basis, den=_n_all)
            _mon_ex = compute_luxury_monthly_yoy(_d_ex, _lux_last.year, _lux_last, _lux_pd, _lux_basis, den=_n_ex)
            _cmp_rows = []
            for _m in _mon_all:
                for _lbl, _src, _ch in [("전체 합계", _mon_all, "합계"), ("순금+실버 제외 합계", _mon_ex, "합계"),
                                        ("전체 EP", _mon_all, "EP"), ("순금+실버 제외 EP", _mon_ex, "EP")]:
                    _v = _src.get(_m, {}).get(_ch)
                    if _v is not None and _v[2] is not None:
                        _cmp_rows.append({"월": f"{_m}월", "구분": _lbl, "전년비(%)": _v[2]})
            if _cmp_rows:
                st.markdown(f"**전체 vs 순금+실버 제외 · 월별 전년비 (합계 / EP){'' if _lux_cust == '전체' else ' · ' + _lux_cust} · {_lux_metric}**" + _ad_tag(), unsafe_allow_html=True)
                _cmp_dom = ["전체 합계", "순금+실버 제외 합계", "전체 EP", "순금+실버 제외 EP"]
                _cmp = alt.Chart(pd.DataFrame(_cmp_rows)).mark_line(point=True).encode(
                    x=alt.X("월:N", sort=[f"{m}월" for m in _mon_all], title=None, axis=alt.Axis(labelAngle=0)),
                    y=alt.Y("전년비(%):Q", title="전년비(%)"),
                    color=alt.Color("구분:N", sort=_cmp_dom, legend=alt.Legend(orient="top", title=None),
                                    scale=alt.Scale(domain=_cmp_dom, range=["#111827", "#6b7280", "#2563eb", "#93c5fd"])),
                    strokeDash=alt.StrokeDash("구분:N", scale=alt.Scale(domain=_cmp_dom, range=[[1, 0], [5, 4], [1, 0], [5, 4]]), legend=None),
                    tooltip=["월", "구분", alt.Tooltip("전년비(%):Q", format=".1f")],
                )
                st.altair_chart((_z + _cmp).properties(height=300), use_container_width=True)

            with st.expander(f"월별 {_lux_metric} · {_lux_tag} · {_lux_agg} (올해 / 전년, 단위: {_lux_ul})"):
                _mv = "".join(
                    f"<tr><td class='m'>{ch}</td>" + "".join(
                        f"<td style='text-align:right;'>{_lux_m(v[ch][0])}<br>"
                        f"<span style='color:#9ca3af;font-size:0.72rem;'>{_lux_m(v[ch][1])}</span></td>"
                        for v in _mon.values()
                    ) + "</tr>"
                    for ch in _cols
                )
                st.markdown(
                    f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr><th>채널</th>{_mh}</tr></thead><tbody>{_mv}</tbody></table></div>",
                    unsafe_allow_html=True,
                )

            # 엑셀
            _xl_ch = pd.DataFrame([
                {"채널": r["채널"], "올해": r["올해"], "전년": r["전년"], "증감": r["증감"], "전년비(%)": r["전년비"],
                 "올해 비중(%)": r["비중"], "전년 비중(%)": r["전년비중"]} for r in _ch_rows
            ])
            _xl_mon = pd.DataFrame([
                {"월": f"{m}월", **{f"{ch} 올해": v[ch][0] for ch in _cols}, **{f"{ch} 전년": v[ch][1] for ch in _cols},
                 **{f"{ch} 전년비(%)": v[ch][2] for ch in _cols}} for m, v in _mon.items()
            ])
            _kind_name = _lux_view.split(" ")[0] + _lux_fsfx + ("_일평균" if _lux_pd else "_누적")
            _xc1, _xc2, _ = st.columns([1, 1, 4])
            with _xc1:
                render_excel_download(_xl_ch, f"명품채널_{_kind_name}_{_rc[0]:%Y%m%d}_{_rc[1]:%Y%m%d}.xlsx", label="⬇️ 채널별 엑셀")
            with _xc2:
                render_excel_download(_xl_mon, f"명품채널_월별_{_kind_name}.xlsx", label="⬇️ 월별 엑셀")

            _missing = pd.date_range(_lux_first, _lux_last).difference(df_lux[df_lux["구분"] == "순금+실버"]["날짜"])
            if len(_missing):
                st.caption(
                    f"ℹ️ 순금+실버 원본에 없는 날짜({', '.join(d.strftime('%m/%d') for d in _missing[:5])})는 0으로 처리했어요. "
                    "일부 일자는 취소가 먼저 잡혀 마이너스일 수 있어요."
                )


# ============================================================
# 페이지 14: 전체 채널별 전년비 — 유입채널(EP/직접/광고/제휴/PUSH) 전체의 전년비 흐름을 EP와 나란히 비교.
# 원본 전체채널별실적.csv(채널 x 카테고리 x 정상/이월/입점 일자별 거래액) -> ep_channel_all.csv.gz.
# 전년비는 일별·주별·월별 모두 위에서 고른 비교 기준(동요일 = 364일 전 / 동일 = 작년 같은 월·일)을 따른다.
# ============================================================
if side["page"].startswith("14."):
    st.markdown("---")
    st.markdown("### 📡 전체 채널별 전년비" + _ad_tag(True, _ch_in[1] if isinstance(_ch_in, tuple) and len(_ch_in) == 2 else None), unsafe_allow_html=True)
    st.caption(
        "채널별 거래액 전년비 흐름을 EP와 비교해요. 'EP 대비'는 그 채널 전년비에서 EP 전년비를 뺀 %p 차이예요 "
        "(플러스면 EP보다 잘 가는 채널, 마이너스면 EP보다 더 빠지는 채널). 전년비는 위 '비교 기준'을 따라요(동요일 = 364일 전 같은 요일, 동일 = 작년 같은 월·일)."
    )
    if df_chall.empty:
        st.info("전체 채널별 데이터가 없어요. 전체채널별실적.csv를 올리고 convert_channel_all.py를 실행하면 나와요.")
    else:
        import altair as alt
        _ch_last = df_chall["날짜"].max().normalize()
        _ch_first = df_chall["날짜"].min().normalize()
        _ch_daily = channel_all_daily(df_chall, None if _ch_kind == "전체" else [_ch_kind], _ch_cat)
        if _ch_daily.empty:
            st.info("선택한 조건에 데이터가 없어요.")
        else:
            _ch_cols = list(_ch_daily.columns)

            def _ch_delta(v):
                return format_delta_html(v) if v is not None else "-"

            def _ch_gap(v):
                if v is None:
                    return "-"
                return f"<span class='delta {'up' if v >= 0 else 'down'}'>{v:+.1f}%p</span>"

            # --- ① 선택 기간 요약 ---
            _sum_rows = []
            _ch_pd = _ch_agg == "일평균"
            _ch_in = stable_range("chall_range", _ch_in, (_ch_last.replace(day=1).date(), _ch_last.date()))

            def _ch_m(v):
                return f"{v / 1e6:,.1f}" if _ch_pd else f"{v / 1e6:,.0f}"

            if isinstance(_ch_in, tuple) and len(_ch_in) == 2:
                _rc2 = (pd.Timestamp(_ch_in[0]), pd.Timestamp(_ch_in[1]))
                _rp2 = (shift_prev_year(_rc2[0], _ch_basis), shift_prev_year(_rc2[1], _ch_basis))
                st.caption(f"📅 올해 {_rc2[0]:%Y-%m-%d} – {_rc2[1]:%Y-%m-%d} vs 전년 {_ch_basis} {_rp2[0]:%Y-%m-%d} – {_rp2[1]:%Y-%m-%d} ({"364일 전, 같은 요일끼리 비교" if _ch_basis == "동요일" else "작년 같은 월·일 비교"}) · 단위: 백만원" + (" (일평균)" if _ch_pd else " (누적)"))
                _sum_rows = compute_luxury_channel_compare(_ch_daily, _rc2, _rp2, _ch_pd)
                _ep_pct = next((r["전년비"] for r in _sum_rows if r["채널"] == "EP"), None)
                _sb = ""
                for r in _sum_rows:
                    _bold = "font-weight:700;background:#f3f4f6;" if r["채널"] == "합계" else ("background:#eff6ff;" if r["채널"] == "EP" else "")
                    _gap = None if (r["전년비"] is None or _ep_pct is None or r["채널"] == "EP") else r["전년비"] - _ep_pct
                    _sb += (
                        f"<tr style='{_bold}'><td class='m'>{r['채널']}</td>"
                        f"<td style='text-align:right;'>{_ch_m(r['올해'])}</td><td style='text-align:right;'>{_ch_m(r['전년'])}</td>"
                        f"<td style='text-align:right;'>{_ch_delta(r['전년비'])}</td>"
                        f"<td style='text-align:right;'>{'-' if r['채널'] == 'EP' else _ch_gap(_gap)}</td>"
                        f"<td style='text-align:right;'>{'-' if r['비중'] is None else format(r['비중'], '.1f') + '%'}</td>"
                        f"<td style='text-align:right;'>{'-' if r['전년비중'] is None else format(r['전년비중'], '.1f') + '%'}</td></tr>"
                    )
                st.markdown(
                    "<div style='overflow-x:auto;'><table class='summary-table'><thead><tr><th>채널</th>"
                    + "".join(f"<th style='text-align:right;'>{h}</th>" for h in ["올해", "전년", "전년비", "EP 대비", "올해 비중", "전년 비중"])
                    + f"</tr></thead><tbody>{_sb}</tbody></table></div>",
                    unsafe_allow_html=True,
                )

            # --- ② 전년비 흐름 (월별/주별) ---
            if _ch_unit == "월별":
                _mon14 = compute_luxury_monthly_yoy(_ch_daily, _ch_last.year, _ch_last, _ch_pd, _ch_basis)
                _periods = [
                    (f"{m}월" + (f" (~{_ch_last.day}일)" if v["_partial"] else ""), {ch: v[ch][2] for ch in _ch_cols})
                    for m, v in _mon14.items()
                ]
                _amt_periods = [
                    (f"{m}월" + (f" (~{_ch_last.day}일)" if v["_partial"] else ""), {ch: (v[ch][0], v[ch][1]) for ch in _ch_cols})
                    for m, v in _mon14.items()
                ]
            else:
                _wk14 = compute_channel_weekly_yoy(_ch_daily, _ch_last, 20, _ch_pd, _ch_basis)
                _periods = [
                    (week_start_label(_ws) + ("*" if part else ""), {ch: vals[ch][2] for ch in _ch_cols})
                    for _ws, vals, part in _wk14
                ]
                _amt_periods = [
                    (week_start_label(_ws) + ("*" if part else ""), {ch: (vals[ch][0], vals[ch][1]) for ch in _ch_cols})
                    for _ws, vals, part in _wk14
                ]
            render_insight_panel(generate_channel_page_insights(
                _sum_rows, _periods, "월" if _ch_unit == "월별" else "주", _ch_kind, _ch_cat, _ch_pd,
            ))
            st.markdown(f"#### 채널별 전년비 흐름 · {_ch_kind} · {_ch_cat} · {_ch_unit} · {_ch_agg}" + _ad_tag(), unsafe_allow_html=True)
            if _ch_unit == "주차별":
                st.caption("* 표시는 진행 중인 주(전년 동요일 같은 일수끼리 비교)예요.")
            _plot_rows = [
                {"기간": lbl, "채널": ch, "전년비(%)": pcts[ch]}
                for lbl, pcts in _periods for ch in _ch_cols if pcts.get(ch) is not None
            ]
            if _plot_rows:
                _order = [lbl for lbl, _ in _periods]
                _sel_chs = st.multiselect("차트에 표시할 채널", _ch_cols, default=[c for c in _ch_cols if c != "제휴"], key="chall_chart_chs")
                _pdf = pd.DataFrame(_plot_rows)
                _pdf = _pdf[_pdf["채널"].isin(_sel_chs)]
                _line = alt.Chart(_pdf).mark_line(point=True).encode(
                    x=alt.X("기간:N", sort=_order, title=None, axis=alt.Axis(labelAngle=-45 if _ch_unit == "주차별" else 0)),
                    y=alt.Y("전년비(%):Q", title="전년비(%)"),
                    color=alt.Color("채널:N", sort=_ch_cols, legend=alt.Legend(orient="top", title=None)),
                    strokeWidth=alt.condition(alt.datum.채널 == "EP", alt.value(4), alt.value(1.8)),
                    tooltip=["기간", "채널", alt.Tooltip("전년비(%):Q", format=".1f")],
                )
                _zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#9ca3af", strokeDash=[4, 4]).encode(y="y:Q")
                st.altair_chart((_zero + _line).properties(height=320), use_container_width=True)

            _th = "".join(f"<th style='text-align:right;'>{lbl}</th>" for lbl, _ in _periods)
            _tb = ""
            for ch in _ch_cols:
                _bold = "font-weight:700;background:#f3f4f6;" if ch == "합계" else ("background:#eff6ff;" if ch == "EP" else "")
                _tb += f"<tr style='{_bold}'><td class='m'>{ch}</td>" + "".join(
                    f"<td style='text-align:right;'>{_ch_delta(p.get(ch))}</td>" for _, p in _periods
                ) + "</tr>"
            st.markdown("**전년비**")
            st.markdown(
                f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr><th>채널</th>{_th}</tr></thead><tbody>{_tb}</tbody></table></div>",
                unsafe_allow_html=True,
            )
            _gb = ""
            for ch in [c for c in _ch_cols if c != "EP"]:
                _bold = "font-weight:700;background:#f3f4f6;" if ch == "합계" else ""
                _gb += f"<tr style='{_bold}'><td class='m'>{ch}</td>" + "".join(
                    f"<td style='text-align:right;'>{_ch_gap(None if (p.get(ch) is None or p.get('EP') is None) else p[ch] - p['EP'])}</td>"
                    for _, p in _periods
                ) + "</tr>"
            st.markdown("**EP 대비 격차 (채널 전년비 − EP 전년비)**")
            st.markdown(
                f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr><th>채널</th>{_th}</tr></thead><tbody>{_gb}</tbody></table></div>",
                unsafe_allow_html=True,
            )

            with st.expander(f"{_ch_unit} 거래액 · {_ch_agg} (올해 / 전년, 단위: 백만원)"):
                _ab = "".join(
                    f"<tr><td class='m'>{ch}</td>" + "".join(
                        f"<td style='text-align:right;'>{_ch_m(a[ch][0])}<br>"
                        f"<span style='color:#9ca3af;font-size:0.72rem;'>{_ch_m(a[ch][1])}</span></td>"
                        for _, a in _amt_periods
                    ) + "</tr>" for ch in _ch_cols
                )
                st.markdown(
                    f"<div style='overflow-x:auto;'><table class='summary-table'><thead><tr><th>채널</th>{_th}</tr></thead><tbody>{_ab}</tbody></table></div>",
                    unsafe_allow_html=True,
                )

            # --- 엑셀 ---
            _xl14 = pd.DataFrame([{"채널": ch, **{lbl: p.get(ch) for lbl, p in _periods}} for ch in _ch_cols])
            _xl14b = _xl14.copy()
            for lbl, p in _periods:
                _xl14b[lbl] = [None if (p.get(ch) is None or p.get("EP") is None) else p[ch] - p["EP"] for ch in _ch_cols]
            _xl14 = _xl14.rename(columns={lbl: f"{lbl} 전년비(%)" for lbl, _ in _periods})
            _xl14b = _xl14b.rename(columns={lbl: f"{lbl} EP대비(%p)" for lbl, _ in _periods})
            _xl_all = _xl14.merge(_xl14b, on="채널")
            render_excel_download(_xl_all, f"전체채널별_전년비_{_ch_kind}_{_ch_cat}_{_ch_unit}.xlsx", label="⬇️ 엑셀 다운로드")

            # --- ③ 정상·이월·입점 x 카테고리 히트맵: EP만 유독 빠지는/느는 칸 찾기 ---
            if isinstance(_ch_in, tuple) and len(_ch_in) == 2:
                st.markdown("---")
                st.markdown("#### 🧩 정상·이월·입점 × 카테고리 · EP vs 전사 전년비" + _ad_tag(True, _rc2[1]), unsafe_allow_html=True)
                st.caption(
                    f"정상 = e-영업1, 이월 = e-영업2, 입점 = e-영업3+4 · 위 조회 기간({_rc2[0]:%m/%d}~{_rc2[1]:%m/%d}) · "
                    f"비교 기준({_ch_basis}) 적용, 위 구분·카테고리 선택과는 무관하게 전부 보여줘요. "
                    "색 = EP 전년비 − 전사(전 채널) 전년비(%p): **빨강일수록 EP만 더 빠지는 칸**, 파랑은 EP가 더 잘 가는 칸. "
                    "칸 글자 = EP 전년비 / 전사 전년비, 아래 줄 = EP 증감(백만원). EP 전년 1백만원 미만 칸은 전년비를 비워요."
                )
                _hm = compute_kind_category_gap(df_chall, _rc2, _rp2)
                if _hm.empty:
                    st.info("선택한 기간에 데이터가 없어요.")
                else:
                    _hm_kinds = KIND_ORDER + ["합계"]
                    # 카테고리 순서: 합계 맨 위, 나머지는 EP 증감(합계 구분 기준)이 큰 감소부터
                    _cat_delta = _hm[_hm["구분"] == "합계"].set_index("카테고리")["EP 증감"]
                    _hm_cats = ["합계"] + [c for c in _cat_delta.drop("합계", errors="ignore").sort_values().index]
                    _hm = _hm.assign(
                        라벨=lambda d: [
                            ("-" if e is None or pd.isna(e) else f"{e:+.0f}%") + " / " + ("-" if a is None or pd.isna(a) else f"{a:+.0f}%")
                            for e, a in zip(d["EP 전년비"], d["전사 전년비"])
                        ],
                        증감라벨=lambda d: [f"{v / 1e6:+,.0f}" for v in d["EP 증감"]],
                        격차값=lambda d: d["격차"].astype(float).clip(-50, 50),
                        EP올해=lambda d: d["EP 올해"] / 1e6, EP전년=lambda d: d["EP 전년"] / 1e6,
                    )
                    _hm_base = alt.Chart(_hm).encode(
                        x=alt.X("구분:N", sort=_hm_kinds, title=None, axis=alt.Axis(orient="top", labelAngle=0, labelFontSize=13, labelFontWeight="bold")),
                        y=alt.Y("카테고리:N", sort=_hm_cats, title=None, axis=alt.Axis(labelFontSize=12)),
                    )
                    _hm_tip = [
                        "구분", "카테고리",
                        alt.Tooltip("EP올해:Q", title="EP 올해(백만원)", format=",.1f"),
                        alt.Tooltip("EP전년:Q", title="EP 전년(백만원)", format=",.1f"),
                        alt.Tooltip("EP 전년비:Q", format="+.1f"), alt.Tooltip("전사 전년비:Q", format="+.1f"),
                        alt.Tooltip("격차:Q", title="격차(%p)", format="+.1f"),
                        alt.Tooltip("EP 점유율:Q", title="EP 점유율(%)", format=".1f"),
                        alt.Tooltip("EP 점유율 전년:Q", title="EP 점유율 전년(%)", format=".1f"),
                    ]
                    _hm_rect = _hm_base.mark_rect(stroke="#ffffff", strokeWidth=2).encode(
                        color=alt.Color("격차값:Q", title="EP−전사(%p)",
                                        scale=alt.Scale(scheme="redblue", domain=[-50, 50], domainMid=0, clamp=True),
                                        legend=alt.Legend(orient="right", gradientLength=180)),
                        tooltip=_hm_tip,
                    )
                    # 진한 칸(격차 ±30%p 넘음)은 흰 글자로
                    _hm_dark = "abs(datum['격차값']) > 30"
                    _hm_t1 = _hm_base.mark_text(dy=-7, fontSize=12, fontWeight="bold").encode(
                        text="라벨:N", tooltip=_hm_tip, color=alt.condition(_hm_dark, alt.value("#ffffff"), alt.value("#111827")))
                    _hm_t2 = _hm_base.mark_text(dy=9, fontSize=10).encode(
                        text="증감라벨:N", tooltip=_hm_tip, color=alt.condition(_hm_dark, alt.value("#f3f4f6"), alt.value("#4b5563")))
                    st.altair_chart(
                        (_hm_rect + _hm_t1 + _hm_t2).properties(height=max(260, 42 * len(_hm_cats))),
                        use_container_width=True,
                    )
                    # 점유율 요약(구분 합계 행)
                    _sh = _hm[_hm["카테고리"] == "합계"].set_index("구분").reindex(_hm_kinds)
                    st.caption("EP 점유율(EP ÷ 전사) 전년 → 올해: " + " · ".join(
                        f"**{k}** {r['EP 점유율 전년']:.1f}% → {r['EP 점유율']:.1f}%"
                        for k, r in _sh.iterrows() if pd.notna(r.get("EP 점유율")) and pd.notna(r.get("EP 점유율 전년"))
                    ))
                    _hm_xl = _hm[["구분", "카테고리", "EP 올해", "EP 전년", "EP 증감", "EP 전년비", "전사 전년비", "격차", "EP 점유율", "EP 점유율 전년"]].rename(
                        columns={"격차": "격차(%p)", "EP 전년비": "EP 전년비(%)", "전사 전년비": "전사 전년비(%)", "EP 점유율": "EP 점유율(%)", "EP 점유율 전년": "EP 점유율 전년(%)"}
                    )
                    render_excel_download(_hm_xl, f"정상이월입점_카테고리_EP_vs_전사_{_rc2[0]:%Y%m%d}_{_rc2[1]:%Y%m%d}.xlsx", label="⬇️ 히트맵 엑셀")
