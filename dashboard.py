# -*- coding: utf-8 -*-
"""
경북교육 학교현황 상황판 v7.0
- 디자인: SGIS(통계지리정보서비스) 계열 밝은 화면 + 어둡게 보기 전환 버튼
- 상단바에 경상북도교육청 심볼
- 왼쪽: 색 머리띠 요약 카드 3장 + 비교 차트 / 오른쪽: 큰 지도 (좌우 분할)
- 교육지원청별 화면(?office=경주), 지도 시군 클릭 이동, 지역유형별 소규모 기준,
  특수학교 집계, 데이터·코드 갱신 자동 반영 (v6.x 기능 유지)

준비물 (저장소 최상위):
    dashboard.py, requirements.txt, .streamlit/config.toml, assets/gbe_symbol.png
    gyeongbuk_schools.csv, school_locations.csv, alimi_gyeongbuk_62.csv,
    gyeongbuk_sigungu.geojson, special_locations.csv
    Secrets: NEIS_KEY, ALIMI_KEY

실행:  python -m streamlit run dashboard.py
"""

import os
import re
import json
import time
import base64
import string
import datetime as dt

import numpy as np
import requests
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
import folium
from streamlit_folium import st_folium

# ══════════════════════════════════════════════════════════
# [1] 페이지 설정 + 상수
# ══════════════════════════════════════════════════════════
LOGO = "assets/gbe_symbol.png"   # 경상북도교육청 심볼 (투명 배경 PNG)

st.set_page_config(
    page_title="경북교육 학교현황 상황판",
    page_icon=LOGO if os.path.exists(LOGO) else "🏫",   # 브라우저 탭 아이콘도 교육청 심볼
    layout="wide",
    initial_sidebar_state="collapsed",
)

VERSION = "v7.3.1 (학교급 선택 태그 글자색 수정)"

try:
    API_KEY = st.secrets["NEIS_KEY"]
except Exception:
    API_KEY = ""
try:
    ALIMI_KEY = st.secrets["ALIMI_KEY"]
except Exception:
    ALIMI_KEY = ""

OFFICE_CODE = "R10"
GEO_CSV = "school_locations.csv"
ALIMI_CSV = "alimi_gyeongbuk_62.csv"
BOUNDARY_GEOJSON = "gyeongbuk_sigungu.geojson"
SPECIAL_CSV = "special_locations.csv"

ALL = "경북 전체"
SIGUN_ORDER = ["포항시", "경주시", "김천시", "안동시", "구미시", "영주시", "영천시",
               "상주시", "문경시", "경산시", "의성군", "청송군", "영양군", "영덕군",
               "청도군", "고령군", "성주군", "칠곡군", "예천군", "봉화군", "울진군", "울릉군"]

DEFAULT_TH = {
    "면": {"초등학교": 60, "중학교": 60, "고등학교": 60},
    "읍": {"초등학교": 120, "중학교": 180, "고등학교": 180},
    "도시(동)": {"초등학교": 240, "중학교": 300, "고등학교": 300},
}

# ── 색 원칙 (v7.3 남색 + 웜그레이) ──
#   기본은 채도를 낮춘 '남색 한 계열' + 따뜻한 회색 바탕, 보조 포인트는 웜브라운 하나.
#   눈길을 끌어야 하는 것(소규모·기준 근접)만 빨강·주황 → 빨강이 보이면 곧 '관리 필요'.
RAMP = ["#e4e8f0", "#c3cbdc", "#93a1bf", "#5f729b", "#2f4170"]   # 옅음 → 진함 (양·비율)

# 상태색: 상태에만 쓰고 항상 글자 라벨과 함께 (두 테마 공통). 적정은 파랑 계열로 '조용하게'
STATUS = {
    "소규모":   {"color": "#e5484d", "icon": "🔴"},
    "기준 근접": {"color": "#f59e0b", "icon": "🟠"},
    "적정":     {"color": "#93a1bf", "icon": "🔵"},
    "자료없음":  {"color": "#c2bcb0", "icon": "⚪"},
    "기준 미적용": {"color": "#c2bcb0", "icon": "▫️"},
}

# 지도 마커 안 글자 (이모지 대신 → 색이 한 톤으로 정리됨)
KIND_CHAR = {"초등학교": "초", "중학교": "중", "고등학교": "고", "특수학교": "특", "기타": "기"}
LEVELS = ["초등학교", "중학교", "고등학교", "특수학교"]
SIZE_LEVELS = ["초등학교", "중학교", "고등학교"]
ALIMI_ALIAS = {"청송여자종합고등학교": "청송여자고등학교"}

# ── 화면 테마 ──
# 밝게: SGIS 계열 (연회색 바탕 + 흰 카드 + 파랑 강조)
# 어둡게: 경북교육 안전하이 상황판 계열 (v6 디자인)
THEMES = {
    "light": dict(
        bg="#f4f1ea", panel="#fffdf9", line="#e6e0d4", text="#2b2a27", strong="#1c1b19",
        muted="#7a756c", sub="#57534b", head_bg="#fffdf9", accent="#2c3e6b", accent2="#8a7760",
        btn="#2c3e6b", btn_hover="#1f2d52",
        chip_bg="#e8ebf2", pill_bg="#faf8f3", pill_line="#e6e0d4", input_bg="#fffdf9",
        input_line="#d6cfc1", shadow="0 1px 3px rgba(60,45,20,.07)", grid="#efeae0",
        hover_bg="#fffdf9", hover_line="#d6cfc1", sel="#3a5288", other="#d8d2c6",
        vline="#7a756c", track="#efeae0", table_bg=None, table_text=None,
        mode_css="",   # 밝은 화면은 Streamlit 기본 안내 상자 색 그대로
        group={"도시형": "#257de0", "도농복합형": "#f47230", "농촌형": "#00b894"},
    ),
    "dark": dict(
        bg="#010e20", panel="#021730", line="#1a3d6d", text="#e6edf7", strong="#ffffff",
        muted="#8aa0bd", sub="#c9d6ea", head_bg="#002b6d", accent="#39c5ff", accent2="#39c5ff",
        btn="#1d5fd1", btn_hover="#174fb0",
        chip_bg="rgba(57,197,255,.14)", pill_bg="rgba(0,0,0,.2)", pill_line="rgba(255,255,255,.3)",
        input_bg="#06213f", input_line="#3a5a86", shadow="none", grid="#13325c",
        hover_bg="#0b2a55", hover_line="#1a3d6d", sel="#338ced", other="#2a3f5f",
        vline="#9fb3cc", track="#13325c", table_bg="#06213f", table_text="#e6edf7",
        # 안내 상자(st.info·warning·error): 원래 밝은 바탕 → 글자색(currentColor)을 14%만 섞은
        # 반투명 바탕으로 바꿔, 종류별 색(파랑·노랑·빨강)은 살리고 어두운 배경에 녹아들게 한다.
        mode_css=("[data-testid='stAlertContainer'] { background-color: "
                  "color-mix(in srgb, currentColor 16%, transparent) !important; }"),
        group={"도시형": "#338ced", "도농복합형": "#e76624", "농촌형": "#00a888"},
    ),
}
# 요약 카드 머리띠 색: 남색 두 단계 + 웜브라운 포인트
BAND = ["#24345c", "#3a5288", "#7a6a55"]
BAND_BAR_DARK = ["#8496c4", "#9fb1dc", "#bba88c"]   # 어두운 화면에서 카드 속 작은 막대는 밝게 띄운 같은 색
# 시군 음영: 소규모학교 비율 (막대그래프와 같은 남색 계열, 진할수록 높음)
CHORO = RAMP


def office_label(sg: str) -> str:
    return ALL if sg == ALL else sg[:-1] + "교육지원청"


# ══════════════════════════════════════════════════════════
# [2] 디자인 — CSS
#   string.Template의 $이름 자리에 테마 색을 끼워 넣어, 같은 CSS로 두 테마를 만든다.
#   (CSS는 중괄호 { }를 쓰므로 f-string 대신 $ 방식이 안전하다)
#   st.container(key="p_map")처럼 key를 주면 'st-key-p_map' 클래스가 붙어 패널별 스타일 가능
# ══════════════════════════════════════════════════════════
CSS_TEMPLATE = string.Template("""
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');
html, body, [class*="css"], .stApp, button, input, select, textarea {
  font-family: Pretendard, 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif !important;
}
.stApp { background: $bg; color: $text; }
.stApp p, .stApp label, .stApp span, .stMarkdown, [data-testid="stWidgetLabel"] { color: $text; }
header[data-testid="stHeader"] { background: transparent; }
footer { visibility: hidden; }
[data-testid="stToolbarActions"], .stAppDeployButton { display: none !important; }
.block-container { padding-top: 1.1rem; padding-bottom: 2rem; max-width: 1720px; }
section[data-testid="stSidebar"] { background: $panel; border-right: 1px solid $line; }
section[data-testid="stSidebar"] * { color: $text; }

/* 입력 위젯 (테마에 맞춤) */
[data-baseweb="select"] > div, [data-baseweb="input"] > div, [data-baseweb="base-input"],
.stDateInput input, .stNumberInput input { background: $input_bg !important; color: $text !important;
  border-color: $input_line !important; }
[data-baseweb="select"] > div, [data-baseweb="select"] > div > div { background-color: $input_bg !important; }
[data-baseweb="select"] div, [data-baseweb="select"] input, [data-baseweb="select"] svg { color: $text !important; fill: $text; }
[data-baseweb="tag"] { background-color: $btn !important; }
[data-baseweb="tag"] span { color: #fff !important; }
/* Streamlit 1.5x+ 다중 선택 태그(span[data-tag]): 바탕은 강조색, 글자·x 표시는 흰색
   (페이지 공통 글자색 규칙이 태그 글자까지 진하게 덮어써서 남색 바탕에 묻혔음) */
[data-tag] { background-color: $btn !important; }
[data-tag], [data-tag] span, [data-tag] button { color: #fff !important; }
[data-baseweb="popover"] ul, [data-baseweb="menu"] { background: $panel !important; }
[data-baseweb="popover"] li { color: $text !important; }
/* Streamlit 1.5x+ 선택 상자는 react-aria ComboBox 구조 → 별도 지정 */
.react-aria-ComboBox [role="group"] { background-color: $input_bg !important;
  border-color: $input_line !important; }
.react-aria-ComboBox input, .react-aria-ComboBox button { color: $text !important; }
.react-aria-ComboBox button svg { fill: $text; color: $text; }
.react-aria-Popover, .react-aria-Popover [role="listbox"] { background: $panel !important; }
.react-aria-Popover [role="option"] { color: $text !important; }
/* 날짜·숫자·글자 입력칸: 바깥 틀(…Field / …Container)이 흰색으로 남는 문제 */
[data-testid="stDateInputField"], [data-testid="stNumberInputContainer"],
[data-testid="stTextInputRootElement"] { background-color: $input_bg !important;
  border-color: $input_line !important; }
[data-testid="stDateInputField"] input, [data-testid="stDateInputField"] [role="spinbutton"],
[data-testid="stDateInputField"] span, [data-testid="stDateInputField"] button,
[data-testid="stNumberInputContainer"] button { color: $text !important; }
[data-testid="stNumberInputContainer"] button { background-color: $input_bg !important; }
.react-aria-Popover [role="dialog"], .react-aria-Popover table { background: $panel !important; color: $text; }
.react-aria-Popover [role="gridcell"], .react-aria-Popover th, .react-aria-Popover button,
.react-aria-Popover h2 { color: $text !important; }
$mode_css
.react-aria-Popover [role="option"][data-focused], .react-aria-Popover [role="option"]:hover {
  background: $hover_bg !important; }
[data-testid="stExpander"] details { background: $panel; border-color: $line; }
.stDownloadButton button, .stButton button { background: $panel; color: $text; border-color: $input_line; }

/* ── 상단바 ── */
.st-key-gb_header { background: $head_bg; border-radius: 14px; padding: 10px 20px;
  border: 1px solid $line; border-top: 4px solid $accent; box-shadow: $shadow; }
.gb-head { display:flex; align-items:center; gap:18px; flex-wrap:wrap; min-height:48px; }
.gb-brand { display:flex; align-items:center; gap:10px; white-space:nowrap; }
.gb-symbol { width:38px; height:38px; }
.gb-logo { font-size: 22px; font-weight: 800; color: $strong; letter-spacing:-0.5px; }
.gb-logo span { color: $accent; }
.gb-office { font-size: 17px; font-weight: 700; color: $accent; white-space:nowrap;
  background:$chip_bg; padding:4px 12px; border-radius:8px; }
.gb-pills { display:flex; gap:8px; flex-wrap:wrap; }
.gb-pill { border:1px solid $pill_line; border-radius:8px; padding:5px 11px; color:$sub;
  font-size:14px; font-weight:600; white-space:nowrap; background:$pill_bg; }
.gb-pill i { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:6px; }
.gb-pill b { font-size:15px; margin-left:4px; color:$strong; }
.st-key-btn_all button { background:$btn !important; color:#fff !important; border:0 !important;
  border-radius:10px !important; font-weight:700 !important; height:44px; }
.st-key-btn_all button p { color:#fff !important; }
.st-key-btn_all button:hover { background:$btn_hover !important; }
.st-key-gb_header div[data-baseweb="select"] > div { border-radius:10px !important; min-height:44px;
  font-weight:700; }
.st-key-gb_header .react-aria-ComboBox [role="group"] { border-radius:10px !important; min-height:44px; }
.st-key-gb_header .react-aria-ComboBox input { font-weight:700; }
.st-key-dark_mode label p { font-weight:700; white-space:nowrap; }

.gb-ramp { display:inline-flex; vertical-align:middle; margin-right:4px; }
.gb-ramp i { width:16px; height:10px; display:inline-block; }
.gb-ramp i:first-child { border-radius:3px 0 0 3px; } .gb-ramp i:last-child { border-radius:0 3px 3px 0; }

/* ── 패널 ── */
[class*="st-key-p_"] { background: $panel; border: 1px solid $line; border-radius: 14px;
  padding: 16px 20px 14px 20px; box-shadow: $shadow; }
/* 패널 윗선: 모두 같은 보조색 하나 (밝게 = 웜브라운, 어둡게 = 하늘색) */
.st-key-p_map, .st-key-p_compare, .st-key-p_status, .st-key-p_table { border-top: 3px solid $accent2; }
.gb-ptitle { font-size: 17px; font-weight: 800; color:$strong; margin: 2px 0 6px 0; }
.gb-ptitle em { font-style:normal; color:$accent; }
.gb-ptitle small { font-size: 13px; font-weight: 500; color:$muted; margin-left:10px; }
.gb-note { font-size: 12.5px; color:$muted; margin-top: 4px; line-height:1.55; }

/* ── 요약 카드 (SGIS형: 색 머리띠 + 흰 본문 + 작은 막대) ── */
.kc-grid { display:grid; grid-template-columns: repeat(3, 1fr); gap:14px; }
.kc { border-radius: 14px; overflow:hidden; border:1px solid $line; background:$panel;
  box-shadow: $shadow; display:flex; flex-direction:column; }
.kc-top { background: var(--band); color:#fff; padding: 14px 18px 12px 18px; }
.kc-chip { display:inline-block; font-size:12px; font-weight:700; padding:2px 9px; border-radius:6px;
  background: rgba(255,255,255,.18); color:#fff !important; }
/* 진한 머리띠 위 글자는 항상 흰색 (페이지 공통 글자색 규칙이 span을 덮어써서 남색 카드에서 묻혔음) */
.kc-top span, .kc-top small { color:#fff !important; }
.kc-title { font-size:15px; font-weight:700; margin-top:8px; color:#fff; }
.kc-title small { font-weight:500; opacity:.85; margin-left:4px; }
.kc-val { font-size:32px; font-weight:800; line-height:1.15; margin-top:2px; color:#fff; }
.kc-val span { font-size:16px; font-weight:600; margin-left:3px; opacity:.9; }
.kc-body { padding: 12px 18px 14px 18px; flex:1; }
.kc-row { display:flex; align-items:center; gap:8px; font-size:13px; color:$sub; margin:5px 0; }
.kc-row .lb { width:34px; flex:none; font-weight:600; }
.kc-row .bar { flex:1; height:8px; background:$track; border-radius:4px; overflow:hidden; }
.kc-row .bar i { display:block; height:100%; border-radius:4px; }
.kc-row .v { width:64px; text-align:right; font-weight:700; color:$strong; flex:none; }
.kc-stack { display:flex; height:10px; border-radius:5px; overflow:hidden; background:$track; margin:6px 0 8px 0; }
.kc-stack i { display:block; height:100%; }
.kc-stack i + i { border-left:2px solid $panel; }
.kc-foot { font-size:12.5px; color:$muted; margin-top:6px; }
.kc-foot b { color:$strong; }
.kc-dot { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:5px; flex:none; }
.kc-st { display:flex; align-items:center; font-size:13px; color:$sub; margin:6px 0; white-space:nowrap; }
.kc-st .nm { width:62px; flex:none; }
.kc-st .vv { margin-left:auto; text-align:right; }
.kc-st .vv b { color:$strong; }
@media (max-width: 1100px) { .kc-grid { grid-template-columns: 1fr; } }

/* ── 하단 탭 ── */
.stTabs [data-baseweb="tab-list"] { gap: 6px; }
.stTabs [data-baseweb="tab"] { background:$panel; border:1px solid $line; border-radius:10px 10px 0 0;
  padding: 8px 16px; color:$text; }
.gb-foot { color:$muted; font-size:12.5px; text-align:center; margin-top: 18px; line-height:1.7; }
</style>
""")


# ══════════════════════════════════════════════════════════
# [3] 데이터 — 공통 유틸
# ══════════════════════════════════════════════════════════
def read_csv_any_encoding(path: str) -> pd.DataFrame:
    """공공데이터 CSV 인코딩(utf-8/cp949) 자동 시도."""
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            return pd.read_csv(path, encoding=enc)
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("csv", b"", 0, 1, "지원 인코딩 없음")


def file_version(path: str):
    """
    파일의 마지막 수정 시각. 캐시 함수의 인자로 넘겨 '캐시 열쇠'로 쓴다.
    원리: st.cache_data는 인자가 같으면 저장해 둔 결과를 그대로 돌려준다.
    인자가 없으면 파일이 바뀌어도 처음 읽은 내용을 계속 쓰게 되므로(v6.0 문제),
    수정 시각을 인자로 넘겨 파일이 갱신되면 열쇠가 바뀌어 다시 읽게 한다.
    """
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


# 캐시 열쇠 ②: 코드 버전.
# 파일은 그대로인데 '읽는 방법(코드)'만 바뀐 경우(v6.2 특수학교 학생수 보정),
# 수정 시각만으로는 예전 방법으로 읽은 결과를 계속 쓴다. VERSION을 함께 넘겨
# 새 버전이 배포되면 모든 데이터를 새 코드로 다시 읽게 한다.
CODE_VERSION = VERSION


def norm_addr(s: pd.Series) -> pd.Series:
    """주소 정규화: 괄호 이하 제거 + 공백 제거 (표기 차이 흡수)."""
    return (s.astype(str).str.split("(").str[0]
             .str.replace(" ", "", regex=False).str.strip())


# ── 나이스 학교기본정보: 실시간 우선, 저장본 예비 ──
def _derive_neis(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["시군"] = df["ORG_RDNMA"].astype(str).str.split().str[1]
    main_kinds = ["초등학교", "중학교", "고등학교", "특수학교"]
    df["학교급"] = df["SCHUL_KND_SC_NM"].where(df["SCHUL_KND_SC_NM"].isin(main_kinds), "기타")
    fond = pd.to_datetime(df["FOND_YMD"], format="%Y%m%d", errors="coerce")
    df["개교예정"] = fond > pd.Timestamp.today()
    junk = df["HMPG_ADRES"].astype(str).str.strip().isin(["http://", "https://"])
    df.loc[junk, "HMPG_ADRES"] = pd.NA
    return df


@st.cache_data(ttl=86400, show_spinner="나이스에서 학교 기본정보 수집 중...")
def _fetch_neis_live(code=None) -> pd.DataFrame:
    """나이스 실시간 수집(하루 1회). 800건 미만이면 예외 → 캐시 안 됨(실패 비캐시)."""
    rows, page = [], 1
    while True:
        params = {"Type": "json", "pIndex": page, "pSize": 1000, "ATPT_OFCDC_SC_CODE": OFFICE_CODE}
        if API_KEY:
            params["KEY"] = API_KEY
        res = requests.get("https://open.neis.go.kr/hub/schoolInfo", params=params, timeout=15)
        res.raise_for_status()
        data = res.json()
        if "schoolInfo" not in data:
            if data.get("RESULT", {}).get("CODE") == "INFO-200":
                break
            raise RuntimeError(f"나이스 API 오류: {data.get('RESULT')}")
        chunk = data["schoolInfo"][1]["row"]
        rows.extend(chunk)
        if len(chunk) < 1000:
            break
        page += 1
    df = pd.DataFrame(rows)
    if len(df) < 800:
        raise RuntimeError(f"나이스 수집 {len(df)}건 — 부분 응답 의심")
    return df


@st.cache_data
def _read_neis_csv(version=None, code=None) -> pd.DataFrame:
    return read_csv_any_encoding("gyeongbuk_schools.csv")


def load_neis() -> tuple[pd.DataFrame, str]:
    try:
        return _derive_neis(_fetch_neis_live(CODE_VERSION)), "나이스 API 실시간"
    except Exception:
        return _derive_neis(_read_neis_csv(file_version("gyeongbuk_schools.csv"), CODE_VERSION)), "나이스 저장본"


# ── 위치표준데이터(좌표) ──
@st.cache_data
def _load_geo_impl(version=None, code=None) -> pd.DataFrame:
    geo = read_csv_any_encoding(GEO_CSV)
    lat_col = next(c for c in geo.columns if "위도" in c)
    lng_col = next(c for c in geo.columns if "경도" in c)
    name_col = next(c for c in geo.columns if "학교명" in c)
    kind_col = next((c for c in geo.columns if "학교급" in c), None)
    addr_col = next((c for c in geo.columns if "도로명주소" in c), None)
    sido_col = next((c for c in geo.columns if "시도교육청" in c and "코드" not in c), None)
    if sido_col:
        geo = geo[geo[sido_col].astype(str).str.contains("경상북도", na=False)]
    keep = [name_col, lat_col, lng_col] + [c for c in (kind_col, addr_col) if c]
    out = geo[keep].copy()
    rename = {name_col: "학교명", lat_col: "위도", lng_col: "경도"}
    if kind_col:
        rename[kind_col] = "geo학교급"
    if addr_col:
        rename[addr_col] = "geo주소"
    out = out.rename(columns=rename)
    out["위도"] = pd.to_numeric(out["위도"], errors="coerce")
    out["경도"] = pd.to_numeric(out["경도"], errors="coerce")
    out = out.dropna(subset=["위도", "경도"])
    if "geo주소" in out.columns:
        out["주소키"] = norm_addr(out["geo주소"])
        out["시군"] = out["geo주소"].astype(str).str.split().str[1]
    # 동명이교(옥산초 경주/상주 등)가 지워지지 않도록 학교명+시군 기준 중복 제거
    keys = ["학교명", "시군"] if "시군" in out.columns else ["학교명"]
    return out.drop_duplicates(subset=keys, keep="first")


def load_geo() -> pd.DataFrame | None:
    try:
        return _load_geo_impl(file_version(GEO_CSV), CODE_VERSION)
    except (FileNotFoundError, StopIteration):
        return None


def match_coords(view: pd.DataFrame, geo: pd.DataFrame) -> pd.DataFrame:
    """좌표 매칭 3단계: ①학교명+시군 ②주소+학교급(개명 학교) ③보정 파일(특수학교 등)."""
    if "시군" in geo.columns:
        merged = view.merge(geo[["학교명", "시군", "위도", "경도"]],
                            left_on=["SCHUL_NM", "시군"], right_on=["학교명", "시군"],
                            how="left").drop(columns=["학교명"])
    else:
        merged = view.merge(geo[["학교명", "위도", "경도"]], left_on="SCHUL_NM",
                            right_on="학교명", how="left").drop(columns=["학교명"])

    if "주소키" in geo.columns and "geo학교급" in geo.columns:
        miss = merged["위도"].isna()
        if miss.any():
            keys = norm_addr(merged.loc[miss, "ORG_RDNMA"])
            geo2 = (geo.dropna(subset=["주소키"])
                       .drop_duplicates(subset=["주소키", "geo학교급"])
                    )[["주소키", "geo학교급", "위도", "경도"]]
            retry = pd.DataFrame({"주소키": keys.values,
                                  "학교급": merged.loc[miss, "학교급"].values}).merge(
                geo2, left_on=["주소키", "학교급"], right_on=["주소키", "geo학교급"], how="left")
            merged.loc[miss, "위도"] = retry["위도"].values
            merged.loc[miss, "경도"] = retry["경도"].values

    special = load_special()
    if special is not None:
        miss = merged["위도"].isna()
        if miss.any():
            fill = merged.loc[miss, ["SCHUL_NM"]].merge(special, on="SCHUL_NM", how="left")
            merged.loc[miss, "위도"] = fill["위도"].values
            merged.loc[miss, "경도"] = fill["경도"].values
    return merged


@st.cache_data
def _read_boundaries(version=None, code=None) -> dict:
    with open(BOUNDARY_GEOJSON, encoding="utf-8") as f:
        return json.load(f)


def load_boundaries() -> dict | None:
    try:
        return _read_boundaries(file_version(BOUNDARY_GEOJSON), CODE_VERSION)
    except FileNotFoundError:
        return None


@st.cache_data
def _load_special_impl(version=None, code=None) -> pd.DataFrame:
    sp = read_csv_any_encoding(SPECIAL_CSV)
    sp["위도"] = pd.to_numeric(sp["위도"], errors="coerce")
    sp["경도"] = pd.to_numeric(sp["경도"], errors="coerce")
    return sp.dropna(subset=["위도", "경도"])[["SCHUL_NM", "위도", "경도"]].drop_duplicates("SCHUL_NM")


def load_special() -> pd.DataFrame | None:
    try:
        return _load_special_impl(file_version(SPECIAL_CSV), CODE_VERSION)
    except FileNotFoundError:
        return None


# ── 학교알리미 학생수: 실시간(토글) 또는 저장본 ──
ALIMI_SGG = {
    "47111": "포항시남구", "47113": "포항시북구", "47130": "경주시", "47150": "김천시",
    "47170": "안동시", "47190": "구미시", "47210": "영주시", "47230": "영천시",
    "47250": "상주시", "47280": "문경시", "47290": "경산시", "47730": "의성군",
    "47750": "청송군", "47760": "영양군", "47770": "영덕군", "47820": "청도군",
    "47830": "고령군", "47840": "성주군", "47850": "칠곡군", "47900": "예천군",
    "47920": "봉화군", "47930": "울진군", "47940": "울릉군",
}
ALIMI_KIND = {"02": "초등학교", "03": "중학교", "04": "고등학교", "05": "특수학교"}


def _split_paren(s):
    """알리미 표기 '42(2)' → (42, 2)."""
    m = re.match(r"^\s*(\d+)\s*(?:\((\d+)\))?\s*$", str(s))
    if not m:
        return pd.NA, pd.NA
    return int(m.group(1)), int(m.group(2) or 0)


def _mask_key(msg: str) -> str:
    """오류 문구에 요청 주소(apiKey 포함)가 섞여 나오므로 키를 가린다."""
    msg = str(msg)
    if ALIMI_KEY:
        msg = msg.replace(ALIMI_KEY, "***")
    return re.sub(r"apiKey=[^&\s]+", "apiKey=***", msg)[:300]


def _call_alimi_once(year: str, kind: str, sgg: str) -> list:
    """
    한 번 호출. 일시 오류(시간초과·5xx)는 1번 더 시도.
    실패하면 '왜' 실패했는지 담은 예외를 던진다 (예전엔 None만 돌려줘서 원인을 알 수 없었음).
    """
    params = {"apiKey": ALIMI_KEY, "apiType": "62", "pbanYr": year,
              "schulKndCode": kind, "sidoCode": "47", "sggCode": sgg}
    err = None
    for attempt in range(2):
        try:
            res = requests.get("https://www.schoolinfo.go.kr/openApi.do", params=params, timeout=30)
            res.raise_for_status()
            break
        except requests.RequestException as e:
            err = e
            time.sleep(1.5)
    else:
        raise RuntimeError(f"접속 실패 ({type(err).__name__}): {_mask_key(err)}")
    try:
        data = res.json()
    except ValueError:
        raise RuntimeError("JSON이 아닌 응답: " + _mask_key(res.text[:150].replace("\n", " ")))
    if isinstance(data, dict):
        if "list" in data:
            return data["list"] or []
        for v in data.values():
            if isinstance(v, list):
                return v
        raise RuntimeError("예상 밖 응답 구조: " + _mask_key(str(data)[:150]))
    if isinstance(data, list):
        return data
    raise RuntimeError("예상 밖 응답 형식")


def _fill_special_counts(al: pd.DataFrame) -> pd.DataFrame:
    """
    특수학교는 학생수·학급수 합계를 COL_SUM_FGR4·COL_SUM_4에 담아 준다
    (일반 학교의 COL_FGR_SUM·COL_SUM 칸은 비어 있음) → 빈 칸을 총계 칸으로 채운다.
    """
    al = al.copy()
    def first_number(s):
        return pd.to_numeric(s.astype(str).str.extract(r"^\s*(\d+(?:\.\d+)?)")[0], errors="coerce")
    for target, src in (("학생수", "COL_SUM_FGR4"), ("학급수", "COL_SUM_4")):
        if src in al.columns:
            if target not in al.columns:
                al[target] = np.nan
            al[target] = pd.to_numeric(al[target], errors="coerce").fillna(first_number(al[src]))
    return al


def _finish_alimi(al: pd.DataFrame) -> pd.DataFrame:
    al = _fill_special_counts(al)
    al["SCHUL_NM"] = al["SCHUL_NM"].replace(ALIMI_ALIAS)
    al["시군"] = al["_시군구"].str.replace("남구", "", regex=False).str.replace("북구", "", regex=False)
    keep = ["SCHUL_NM", "_학교급", "시군", "학생수", "학급수"]
    keep += [c for c in ("특수학급학생수", "ADRCD_CD", "_공시연도") if c in al.columns]
    return al[keep]


@st.cache_data(ttl=86400, show_spinner=False)
def _fetch_alimi_live(code=None) -> pd.DataFrame:
    year, probe_err = None, "공시 자료 없음"
    for y in (str(dt.date.today().year), str(dt.date.today().year - 1)):
        try:
            if _call_alimi_once(y, "02", "47130"):
                year = y
                break
        except RuntimeError as e:
            probe_err = str(e)
    if year is None:
        raise RuntimeError(f"공시연도 확인 단계 실패 — {probe_err}")
    jobs = [(s, k) for s in ALIMI_SGG for k in ALIMI_KIND]
    prog = st.progress(0.0, text=f"학교알리미 {year}년 공시 수집 중... (최초 1회, 약 1분)")
    rows = []
    failed = []
    for i, (sgg, kind) in enumerate(jobs):
        try:
            got = _call_alimi_once(year, kind, sgg)
        except RuntimeError as e:
            failed.append(f"{ALIMI_SGG[sgg]} {ALIMI_KIND[kind]}: {e}")
            if len(failed) > 3:      # 여러 번 연속 실패면 더 기다리지 않고 중단
                prog.empty()
                raise RuntimeError(f"호출 실패 {len(failed)}건 — 첫 오류: {failed[0]}")
            got = []
        for r in got:
            r["_학교급"], r["_시군구"], r["_공시연도"] = ALIMI_KIND[kind], ALIMI_SGG[sgg], year
            rows.append(r)
        prog.progress((i + 1) / len(jobs))
        time.sleep(0.1)
    prog.empty()
    al = pd.DataFrame(rows)
    al[["학생수", "특수학급학생수"]] = al["COL_FGR_SUM"].apply(lambda s: pd.Series(_split_paren(s)))
    al[["학급수", "특수학급수"]] = al["COL_SUM"].apply(lambda s: pd.Series(_split_paren(s)))
    al = _fill_special_counts(al)
    n_fail = int(al["학생수"].isna().sum())
    if len(al) < 800 or n_fail > len(al) * 0.05:
        raise RuntimeError(f"수집 결과 부족({len(al)}개교, 학생수 해석 실패 {n_fail}건, 호출 실패 {len(failed)}건)")
    return _finish_alimi(al)


@st.cache_data
def _load_alimi_impl(version=None, code=None) -> pd.DataFrame | None:
    al = read_csv_any_encoding(ALIMI_CSV)
    if not {"SCHUL_NM", "_학교급", "_시군구", "학생수", "학급수"} <= set(al.columns):
        return None
    return _finish_alimi(al)


def load_alimi() -> pd.DataFrame | None:
    try:
        return _load_alimi_impl(file_version(ALIMI_CSV), CODE_VERSION)
    except FileNotFoundError:
        return None


# ══════════════════════════════════════════════════════════
# [4] 분석 — 지역유형 · 기준 판정 · 비교 그룹
# ══════════════════════════════════════════════════════════
def region_type_from_code(code) -> str | None:
    """
    법정동코드 10자리 = 시군구 5 + 읍면동 3 + 리 2.
    가운데 3자리가 1xx면 동(도시), 25x면 읍, 3xx면 면.
    (주소 문자열 판별과 대조해 99.0% 일치 확인)
    """
    try:
        emd = int(str(int(float(code)))[5:8])
    except (ValueError, TypeError):
        return None
    if emd < 250:
        return "도시(동)"
    return "읍" if emd < 300 else "면"


def region_type_from_addr(addr) -> str:
    """주소의 3~4번째 단어가 '○○읍'/'○○면'인지로 판별 (코드가 없을 때 예비)."""
    for t in str(addr).split()[2:4]:
        if t.endswith("읍"):
            return "읍"
        if t.endswith("면"):
            return "면"
    return "도시(동)"


def build_master(neis: pd.DataFrame, alimi: pd.DataFrame | None) -> pd.DataFrame:
    """나이스 + 알리미 병합 후 지역유형 부여."""
    df = neis
    if alimi is not None:
        df = df.merge(alimi, left_on=["SCHUL_NM", "학교급", "시군"],
                      right_on=["SCHUL_NM", "_학교급", "시군"], how="left"
                      ).drop(columns=["_학교급"], errors="ignore")
    else:
        df = df.assign(학생수=np.nan, 학급수=np.nan)
    by_code = df["ADRCD_CD"].map(region_type_from_code) if "ADRCD_CD" in df.columns else None
    by_addr = df["ORG_RDNMA"].map(region_type_from_addr)
    df["지역유형"] = by_code.fillna(by_addr) if by_code is not None else by_addr
    df.loc[df["시군"] == "울릉군", "지역유형"] = "면"   # 도서 지역 → 면·도서벽지 기준
    return df


def classify(df: pd.DataFrame, th: dict, near_pct: int) -> pd.DataFrame:
    """학교별 기준 학생수와 상태(소규모/기준 근접/적정/자료없음) 판정."""
    df = df.copy()
    base = [th.get(rt, {}).get(lv) for rt, lv in zip(df["지역유형"], df["학교급"])]
    df["기준"] = pd.to_numeric(pd.Series(base, index=df.index), errors="coerce")
    df["기준대비"] = df["학생수"] / df["기준"] * 100
    df["상태"] = np.select(
        [~df["학교급"].isin(SIZE_LEVELS),          # 특수·기타: 적정규모 기준 대상이 아님
         df["학생수"].isna() | df["기준"].isna(),
         df["기준대비"] <= 100, df["기준대비"] <= near_pct],
        ["기준 미적용", "자료없음", "소규모", "기준 근접"], default="적정")
    return df


def office_table(df: pd.DataFrame, levels: list) -> pd.DataFrame:
    """지원청(시군)별 요약 + 비교 그룹."""
    sub = df[df["학교급"].isin(levels) & df["학생수"].notna() & df["기준"].notna()]
    t = sub.groupby("시군").agg(학교수=("SCHUL_NM", "size"),
                               소규모=("상태", lambda s: (s == "소규모").sum()),
                               근접=("상태", lambda s: (s == "기준 근접").sum()),
                               학생수=("학생수", "sum"), 학급수=("학급수", "sum"))
    t["소규모비율"] = t["소규모"] / t["학교수"] * 100
    # 비교 그룹: 군 → 농촌형 / 초중 학생 1.4만 명 이상 시 → 도시형(포항·구미·경산·경주) / 나머지 시 → 도농복합형
    total_std = df[df["학교급"].isin(["초등학교", "중학교"])].groupby("시군")["학생수"].sum()

    def grp(sg):
        if sg.endswith("군"):
            return "농촌형"
        return "도시형" if total_std.get(sg, 0) >= 14000 else "도농복합형"
    t["그룹"] = [grp(sg) for sg in t.index]
    t["지원청"] = [office_label(sg) for sg in t.index]
    return t


# ══════════════════════════════════════════════════════════
# [5] 지도 보조 — 경계 범위 · 클릭 위치 판정
# ══════════════════════════════════════════════════════════
def _rings(geom):
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    return polys


def feature_bounds(boundaries, sg):
    pts = [pt for f in boundaries["features"] if f["properties"]["시군"] == sg
           for poly in _rings(f["geometry"]) for pt in poly[0]]
    if not pts:
        return None
    lngs, lats = zip(*pts)
    return [[min(lats), min(lngs)], [max(lats), max(lngs)]]


def feature_center(boundaries, sg):
    """
    시군 이름표 위치: 가장 큰 조각(본토)의 면적 중심.
    다각형 넓이 공식(신발끈 공식)으로 무게중심을 구하고, 혹시 경계 밖이면 꼭짓점 평균으로.
    """
    best, best_a = None, 0
    for f in boundaries["features"]:
        if f["properties"]["시군"] != sg:
            continue
        for poly in _rings(f["geometry"]):
            ring = poly[0]
            a = cx = cy = 0.0
            for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
                cr = x1 * y2 - x2 * y1
                a += cr
                cx += (x1 + x2) * cr
                cy += (y1 + y2) * cr
            if abs(a) > best_a:
                best_a, best = abs(a), (ring, cx / (3 * a), cy / (3 * a))
    if not best:
        return None
    ring, x, y = best
    if not _point_in_ring(x, y, ring):
        x, y = sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)
    return [y, x]


def _point_in_ring(x, y, ring):
    """레이캐스팅: 점에서 오른쪽으로 쏜 선이 경계를 홀수 번 지나면 안쪽."""
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def sigun_at(boundaries, lat, lng):
    """클릭한 좌표가 어느 시군 경계 안인지 찾는다 (바다·도 밖이면 None)."""
    for f in boundaries["features"]:
        for poly in _rings(f["geometry"]):
            if _point_in_ring(lng, lat, poly[0]) and not any(
                    _point_in_ring(lng, lat, h) for h in poly[1:]):
                return f["properties"]["시군"]
    return None


# ══════════════════════════════════════════════════════════
# [6] 나이스 실시간 (급식·학사일정)
# ══════════════════════════════════════════════════════════
def _call_neis(service: str, extra: dict) -> list | None:
    params = {"KEY": API_KEY, "Type": "json", "pIndex": 1, "pSize": 100,
              "ATPT_OFCDC_SC_CODE": OFFICE_CODE, **extra}
    try:
        res = requests.get(f"https://open.neis.go.kr/hub/{service}", params=params, timeout=10)
        res.raise_for_status()
        data = res.json()
    except requests.RequestException:
        return None
    if service in data:
        return data[service][1]["row"]
    if data.get("RESULT", {}).get("CODE") == "INFO-200":
        return []
    return None


@st.cache_data(ttl=3600)
def fetch_meal(code: str, ymd: str):
    return _call_neis("mealServiceDietInfo", {"SD_SCHUL_CODE": code, "MLSV_YMD": ymd})


@st.cache_data(ttl=3600)
def fetch_schedule(code: str, f: str, t: str):
    return _call_neis("SchoolSchedule", {"SD_SCHUL_CODE": code, "AA_FROM_YMD": f, "AA_TO_YMD": t})


def clean_menu(raw: str) -> str:
    text = raw.replace("<br/>", "\n").replace("<br>", "\n")
    return re.sub(r"\s*\([0-9.\s]+\)", "", text).strip()


# ══════════════════════════════════════════════════════════
# [7] 테마 결정 + 공통 스타일
#   어둡게 보기 버튼(dark_mode)은 상단바에 있지만, CSS는 화면 맨 처음에 넣어야 하므로
#   버튼의 현재 값을 먼저 읽어 테마를 정한다. 주소창 ?theme=dark 로도 시작할 수 있다.
# ══════════════════════════════════════════════════════════
_qp_dark = st.query_params.get("theme") == "dark"
MODE = "dark" if st.session_state.get("dark_mode", _qp_dark) else "light"
T = THEMES[MODE]
st.markdown(CSS_TEMPLATE.safe_substitute(T), unsafe_allow_html=True)


@st.cache_data
def _logo_b64(version=None) -> str:
    with open(LOGO, "rb") as f:
        return base64.b64encode(f.read()).decode()


def logo_html() -> str:
    """심볼을 base64로 HTML에 직접 넣는다 (별도 이미지 서버 없이 표시)."""
    try:
        return (f'<img class="gb-symbol" alt="경상북도교육청" '
                f'src="data:image/png;base64,{_logo_b64(file_version(LOGO))}">')
    except FileNotFoundError:
        return ""


def style_fig(fig, height):
    fig.update_layout(
        height=height, margin=dict(l=6, r=18, t=34, b=6),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Pretendard, 'Malgun Gothic', sans-serif", color=T["sub"], size=13),
        hoverlabel=dict(bgcolor=T["hover_bg"], bordercolor=T["hover_line"], font_color=T["strong"]),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, bgcolor="rgba(0,0,0,0)",
                    font=dict(size=12.5, color=T["sub"])),
        bargap=0.35,
    )
    fig.update_xaxes(gridcolor=T["grid"], zeroline=False, tickfont_color=T["muted"], title=None)
    fig.update_yaxes(showgrid=False, tickfont_color=T["sub"], title=None)
    return fig


def themed(df: pd.DataFrame, fmt: dict | None = None):
    """어둡게 보기에서는 표 칸에도 어두운 색을 입힌다 (표는 Streamlit 기본 테마를 따르므로)."""
    if MODE != "dark":
        return df
    sty = df.style.set_properties(**{"background-color": T["table_bg"], "color": T["table_text"]})
    return sty.format(fmt, na_rep="") if fmt else sty


PLOT_CFG = {"displayModeBar": False}

# ══════════════════════════════════════════════════════════
# [8] 데이터 준비 + 설정(사이드바)
# ══════════════════════════════════════════════════════════
neis, neis_src = load_neis()
geo = load_geo()
boundaries = load_boundaries()

with st.sidebar:
    st.markdown("### ⚙️ 상황판 설정")
    st.caption(f"코드 버전: {VERSION}")
    alimi, alimi_src = None, "없음"
    if ALIMI_KEY:
        if st.toggle("학생수 실시간 조회 (학교알리미 API)", value=False,
                     help="켜면 최신 공시를 직접 수집합니다. 최초 1회 약 1분, 이후 24시간 캐시. "
                          "저장본도 매월 2일 자동 갱신되므로 평소에는 꺼 두셔도 됩니다."):
            # 원리: st.cache_data는 '실패'를 캐시하지 않는다 → 그대로 두면 클릭할 때마다
            #       1분짜리 수집을 다시 시도한다. 실패 사유를 세션에 기억해 재시도를 막는다.
            live_err = st.session_state.get("alimi_live_err")
            if live_err is None:
                try:
                    alimi, alimi_src = _fetch_alimi_live(CODE_VERSION), "학교알리미 API 실시간"
                except Exception as e:
                    live_err = _mask_key(f"{e}")
                    st.session_state["alimi_live_err"] = live_err
            if live_err:
                st.warning(f"실시간 수집 실패 — 저장본으로 대체합니다.\n\n**원인:** {live_err}")
                if st.button("다시 시도", key="alimi_retry"):
                    del st.session_state["alimi_live_err"]
                    st.rerun()
    if alimi is None:
        alimi = load_alimi()
        alimi_src = "학교알리미 저장본" if alimi is not None else "없음"

    levels = st.multiselect("집계 학교급", LEVELS, default=["초등학교", "중학교"],
                            help="교육지원청 소관은 초·중학교입니다. 고등·특수학교는 본청 소관(참고용). "
                                 "특수학교는 적정규모 기준 대상이 아니라 소규모 판정에서 제외됩니다.")
    if not levels:
        levels = ["초등학교", "중학교"]
    levels = [lv for lv in LEVELS if lv in levels]

    with st.expander("소규모학교 기준 (학생수 이하)", expanded=False):
        st.caption("기본값: 교육부 적정규모학교 육성 권고기준. 경북 자체 기준이 정해지면 바꿔 쓰세요.")
        th_myeon = st.number_input("면·도서벽지 (전 학교급)", 1, 2000, DEFAULT_TH["면"]["초등학교"], 10)
        c1, c2 = st.columns(2)
        th_eup_e = c1.number_input("읍 · 초", 1, 2000, DEFAULT_TH["읍"]["초등학교"], 10)
        th_eup_m = c2.number_input("읍 · 중고", 1, 2000, DEFAULT_TH["읍"]["중학교"], 10)
        th_city_e = c1.number_input("도시 · 초", 1, 3000, DEFAULT_TH["도시(동)"]["초등학교"], 10)
        th_city_m = c2.number_input("도시 · 중고", 1, 3000, DEFAULT_TH["도시(동)"]["중학교"], 10)
        near_pct = st.slider("기준 근접 범위 (기준의 %)", 101, 150, 110, 1)
    TH = {
        "면": {lv: th_myeon for lv in LEVELS},
        "읍": {"초등학교": th_eup_e, "중학교": th_eup_m, "고등학교": th_eup_m},
        "도시(동)": {"초등학교": th_city_e, "중학교": th_city_m, "고등학교": th_city_m},
    }
    include_planned = st.checkbox("개교 예정 학교 포함", value=False)

master = classify(build_master(neis, alimi), TH, near_pct)
if not include_planned:
    master = master[~master["개교예정"]]
offices = office_table(master, levels)

year_txt = ""
if alimi is not None and "_공시연도" in alimi.columns and alimi["_공시연도"].notna().any():
    year_txt = f"{alimi['_공시연도'].dropna().iloc[0]}년 "
data_badge = f"학생수: 학교알리미 {year_txt}정보공시 ({alimi_src}) · 학교정보: {neis_src}"

# ══════════════════════════════════════════════════════════
# [9] 지원청 선택 상태 (?office=경주 링크, 지도 클릭은 pending으로 다음 실행에 반영)
# ══════════════════════════════════════════════════════════
OPTIONS = [ALL] + [s for s in SIGUN_ORDER if s in set(master["시군"])]


def parse_office(q):
    if not q:
        return None
    q = str(q).replace("교육지원청", "").strip()
    for cand in (q, q + "시", q + "군"):
        if cand in OPTIONS:
            return cand
    return None


if "office_select" not in st.session_state:
    st.session_state["office_select"] = parse_office(st.query_params.get("office")) or ALL
if "pending_office" in st.session_state:
    st.session_state["office_select"] = st.session_state.pop("pending_office")


def go_all():
    st.session_state["office_select"] = ALL


# ══════════════════════════════════════════════════════════
# [10] 상단바: 심볼 · 제목 · 지원청 · 요약 알약 | 경북 전체 | 지원청 선택 | 어둡게 보기
# ══════════════════════════════════════════════════════════
with st.container(key="gb_header"):
    col_a, col_b, col_c, col_d = st.columns([5.2, 1.2, 1.5, 1.0], vertical_alignment="center")
    with col_c:
        selected = st.selectbox("교육지원청 선택", OPTIONS, key="office_select",
                                format_func=office_label, label_visibility="collapsed")
    with col_b:
        st.button("경상북도 전체 ›", key="btn_all", on_click=go_all, width="stretch")
    with col_d:
        dark_on = st.toggle("🌙 어둡게", value=_qp_dark, key="dark_mode",
                            help="화면을 어둡게 봅니다. 링크에 ?theme=dark를 붙여도 어둡게 열립니다.")

    # 주소창 동기화: 지금 보는 지원청·테마를 링크로 공유할 수 있게
    if selected == ALL:
        st.query_params.pop("office", None)
    else:
        st.query_params["office"] = selected[:-1]
    if dark_on:
        st.query_params["theme"] = "dark"
    else:
        st.query_params.pop("theme", None)

    scope = master if selected == ALL else master[master["시군"] == selected]
    target = scope[scope["학교급"].isin(levels)]
    n_small = int((target["상태"] == "소규모").sum())
    n_near = int((target["상태"] == "기준 근접").sum())
    with col_a:
        pills = (
            f'<span class="gb-pill"><i style="background:{T["muted"]}"></i>학교<b>{len(target)}</b>교</span>'
            f'<span class="gb-pill"><i style="background:{STATUS["소규모"]["color"]}"></i>소규모<b>{n_small}</b>교</span>'
            f'<span class="gb-pill"><i style="background:{STATUS["기준 근접"]["color"]}"></i>기준 근접<b>{n_near}</b>교</span>'
        )
        st.markdown(
            f'<div class="gb-head"><div class="gb-brand">{logo_html()}'
            f'<div class="gb-logo">경북교육 <span>학교현황</span></div></div>'
            f'<div class="gb-office">{office_label(selected)}</div>'
            f'<div class="gb-pills">{pills}</div></div>', unsafe_allow_html=True)

st.write("")

# ══════════════════════════════════════════════════════════
# [11] 지표 계산
# ══════════════════════════════════════════════════════════
lvl_txt = "·".join(l[0] for l in levels)
known = target[target["학생수"].notna()]
all_known = master[master["학교급"].isin(levels) & master["학생수"].notna()]
known_th = known[known["기준"].notna()]
all_known_th = all_known[all_known["기준"].notna()]


def pct(a, b):
    return a / b * 100 if b else 0


std_sum, cls_sum = known["학생수"].sum(), known["학급수"].sum()
per_cls = std_sum / cls_sum if cls_sum else 0
dom_per_cls = all_known["학생수"].sum() / all_known["학급수"].sum() if len(all_known) else 0
small_rate = pct(n_small, len(known_th))
dom_small_rate = pct((all_known_th["상태"] == "소규모").sum(), len(all_known_th))
cmp_cls = "" if selected == ALL else f" (경북 {dom_per_cls:.1f}명)"
cmp_small = "" if selected == ALL else f" (경북 {dom_small_rate:.0f}%)"


def bar_rows(values: dict, color: str, unit: str) -> str:
    """요약 카드 안의 작은 가로 막대 (HTML). 가장 큰 값을 100%로."""
    top = max(values.values()) if values and max(values.values()) else 1
    rows = []
    for k, v in values.items():
        rows.append(f'<div class="kc-row"><span class="lb">{k}</span>'
                    f'<span class="bar"><i style="width:{v / top * 100:.0f}%;background:{color}"></i></span>'
                    f'<span class="v">{v:,.0f}{unit}</span></div>')
    return "".join(rows)


short = {"초등학교": "초", "중학교": "중", "고등학교": "고", "특수학교": "특수"}
cnt_by = {short[l]: int((target["학교급"] == l).sum()) for l in levels}
std_by = {short[l]: float(known.loc[known["학교급"] == l, "학생수"].sum()) for l in levels}
st_counts = {s: int((target["상태"] == s).sum()) for s in ["소규모", "기준 근접", "적정"]}
area_txt = " · ".join(f"{k.replace('(동)', '')} <b>{int((target['지역유형'] == k).sum())}</b>"
                      for k in ["도시(동)", "읍", "면"] if (target["지역유형"] == k).any())
st_total = sum(st_counts.values()) or 1
stack = "".join(f'<i style="width:{c / st_total * 100:.1f}%;background:{STATUS[s]["color"]}"></i>'
                for s, c in st_counts.items() if c)

bar_col = BAND if MODE == "light" else BAND_BAR_DARK
cards_html = f"""
<div class="kc-grid">
  <div class="kc" style="--band:{BAND[0]}">
    <div class="kc-top"><span class="kc-chip">학교</span>
      <div class="kc-title">관내 학교 <small>{lvl_txt}</small></div>
      <div class="kc-val">{len(target):,}<span>개교</span></div></div>
    <div class="kc-body">{bar_rows(cnt_by, bar_col[0], "교")}
      <div class="kc-foot">지역유형 {area_txt}</div></div>
  </div>
  <div class="kc" style="--band:{BAND[1]}">
    <div class="kc-top"><span class="kc-chip">학생</span>
      <div class="kc-title">학생수 <small>{year_txt}공시</small></div>
      <div class="kc-val">{int(std_sum):,}<span>명</span></div></div>
    <div class="kc-body">{bar_rows(std_by, bar_col[1], "명")}
      <div class="kc-foot">학급당 <b>{per_cls:.1f}명</b>{cmp_cls}</div></div>
  </div>
  <div class="kc" style="--band:{BAND[2]}">
    <div class="kc-top"><span class="kc-chip">규모</span>
      <div class="kc-title">소규모학교 <small>지역유형별 기준</small></div>
      <div class="kc-val">{n_small}<span>개교</span></div></div>
    <div class="kc-body">
      <div class="kc-stack">{stack}</div>
      <div class="kc-st"><span class="kc-dot" style="background:{STATUS['소규모']['color']}"></span><span class="nm">소규모</span>
        <span class="vv"><b>{n_small}교</b> · {small_rate:.0f}%{cmp_small}</span></div>
      <div class="kc-st"><span class="kc-dot" style="background:{STATUS['기준 근접']['color']}"></span><span class="nm">기준 근접</span>
        <span class="vv"><b>{n_near}교</b></span></div>
      <div class="kc-st"><span class="kc-dot" style="background:{STATUS['적정']['color']}"></span><span class="nm">적정</span>
        <span class="vv"><b>{st_counts['적정']}교</b></span></div>
      <div class="kc-foot">기준 근접 = 기준의 {near_pct}% 이내</div>
    </div>
  </div>
</div>
"""

# ══════════════════════════════════════════════════════════
# [12] 본문: 왼쪽(요약 카드·비교·규모) | 오른쪽(큰 지도)  — SGIS형 좌우 분할
# ══════════════════════════════════════════════════════════
left, right = st.columns([1, 1.05], gap="medium")

with left:
    st.markdown(cards_html, unsafe_allow_html=True)
    st.markdown(f'<div class="gb-note">※ {data_badge}</div>', unsafe_allow_html=True)
    st.write("")

    with st.container(key="p_compare"):
        if selected == ALL:
            # 22개 막대를 한꺼번에 보이면 눈이 갈 곳이 없다 → '상위 5곳'만 크게, 나머지는 펼치기
            TOP_N = 5
            dom_avg = offices["소규모"].sum() / offices["학교수"].sum() * 100
            st.markdown(f'<div class="gb-ptitle">📊 소규모학교 비율 <em>상위 {TOP_N}개</em> 교육지원청'
                        f'<small>{lvl_txt} 기준 · 점선 = 경북 평균 {dom_avg:.0f}%</small></div>',
                        unsafe_allow_html=True)

            def ratio_chart(t, height, show_text):
                """비율 막대 (한 가지 파랑). 지역유형은 색 대신 이름 아래 작은 글씨로."""
                t = t.sort_values("소규모비율")
                labels = [f"<b>{sg.replace('교육지원청', '')}</b><br><span style='font-size:10px'>{g}</span>"
                          for sg, g in zip(t["지원청"], t["그룹"])] if show_text else \
                         list(t["지원청"].str.replace("교육지원청", ""))
                fig = go.Figure(go.Bar(
                    x=t["소규모비율"], y=labels, orientation="h",
                    marker=dict(color=T["sel"], cornerradius=4),
                    text=[f"{v:.0f}%  ({s}/{n}교)" for v, s, n in zip(t["소규모비율"], t["소규모"], t["학교수"])]
                    if show_text else None,
                    textposition="outside", textfont=dict(color=T["strong"], size=13), cliponaxis=False,
                    customdata=np.c_[t["소규모"], t["학교수"], t["그룹"]],
                    hovertemplate="%{customdata[2]} · 소규모 %{customdata[0]}/%{customdata[1]}교 "
                                  "(%{x:.0f}%)<extra></extra>"))
                fig.add_vline(x=dom_avg, line_dash="dash", line_color=T["vline"], line_width=1.5)
                fig.update_xaxes(ticksuffix="%", range=[0, 118 if show_text else 100])
                fig.update_layout(bargap=0.35)
                return style_fig(fig, height)

            top = offices.nlargest(TOP_N, "소규모비율")
            st.plotly_chart(ratio_chart(top, 60 + 56 * TOP_N, True), width="stretch", config=PLOT_CFG)
            with st.expander(f"나머지 {len(offices) - TOP_N}개 지원청까지 전체 보기"):
                st.plotly_chart(ratio_chart(offices, 40 + 24 * len(offices), False),
                                width="stretch", config=PLOT_CFG, key="ratio_all")
                st.markdown('<div class="gb-note">막대에 마우스를 올리면 지역유형·학교 수가 보입니다. '
                            '지역유형: 군 = 농촌형 · 초중 학생 1.4만 명 이상 시 = 도시형 · 그 외 시 = 도농복합형</div>',
                            unsafe_allow_html=True)
        else:
            my_grp = offices.loc[selected, "그룹"] if selected in offices.index else None
            st.markdown(f'<div class="gb-ptitle">📊 비슷한 지원청과 비교 <em>({my_grp})</em>'
                        f'<small>소규모학교 비율 · {lvl_txt} 기준</small></div>', unsafe_allow_html=True)
            if my_grp:
                peers = offices[offices["그룹"] == my_grp].sort_values("소규모비율")
                names = peers["지원청"].str.replace("교육지원청", "")
                colors = [T["sel"] if sg == selected else T["other"] for sg in peers.index]
                texts = [f"{v:.0f}% ({s}/{n}교)" if sg == selected else ""
                         for sg, v, s, n in zip(peers.index, peers["소규모비율"], peers["소규모"], peers["학교수"])]
                fig = go.Figure(go.Bar(
                    x=peers["소규모비율"], y=names, orientation="h",
                    marker=dict(color=colors, cornerradius=4),
                    text=texts, textposition="outside", textfont=dict(color=T["strong"], size=13),
                    customdata=np.c_[peers["소규모"], peers["학교수"]],
                    hovertemplate="%{y}: 소규모 %{customdata[0]}/%{customdata[1]}교 (%{x:.0f}%)<extra></extra>"))
                avg = peers["소규모"].sum() / peers["학교수"].sum() * 100
                fig.add_vline(x=avg, line_dash="dash", line_color=T["vline"], line_width=1.5,
                              annotation_text=f"그룹 평균 {avg:.0f}%", annotation_position="top",
                              annotation_font=dict(color=T["vline"], size=12))
                fig.update_xaxes(ticksuffix="%", range=[0, max(100, peers["소규모비율"].max() * 1.25)])
                st.plotly_chart(style_fig(fig, max(190, 40 + 34 * len(peers))), width="stretch", config=PLOT_CFG)
                st.markdown('<div class="gb-note">비교 그룹: 군 지역 = 농촌형 · 초중 학생 1.4만 명 이상 시 = 도시형 · '
                            '그 외 시 = 도농복합형</div>', unsafe_allow_html=True)

    if selected != ALL:
        st.write("")
        with st.container(key="p_status"):
            st.markdown('<div class="gb-ptitle">🏫 학교 규모 현황<small>학교급별 · 기준 대비 상태</small></div>',
                        unsafe_allow_html=True)
            fig = go.Figure()
            for stt in ["소규모", "기준 근접", "적정", "자료없음", "기준 미적용"]:
                cnt = [int(((target["학교급"] == lv) & (target["상태"] == stt)).sum()) for lv in levels]
                if stt in ("자료없음", "기준 미적용") and sum(cnt) == 0:
                    continue
                fig.add_bar(y=[short[lv] for lv in levels], x=cnt, orientation="h", name=stt,
                            marker=dict(color=STATUS[stt]["color"], line=dict(color=T["panel"], width=2)),
                            text=[c if c else "" for c in cnt], textposition="inside",
                            insidetextanchor="middle", textfont=dict(color="#fff", size=13),
                            hovertemplate="%{y} " + stt + ": %{x}교<extra></extra>")
            fig.update_layout(barmode="stack", legend_traceorder="normal")
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(style_fig(fig, 70 + 52 * len(levels)), width="stretch", config=PLOT_CFG)

with right:
    with st.container(key="p_map"):
        place = "경상북도 전역" if selected == ALL else selected
        # 전체 화면은 이름표 숫자가 무엇인지 제목 옆에 짧게 안내
        map_hint = (f"숫자 = 소규모학교 비율({lvl_txt}) · 시·군을 누르면 해당 지원청으로 이동"
                    if selected == ALL else "시·군을 클릭하면 해당 교육지원청으로 이동합니다")
        st.markdown(f'<div class="gb-ptitle">🗺️ <em>{place}</em> 지도<small>{map_hint}</small></div>',
                    unsafe_allow_html=True)
        if geo is None:
            st.info(f"지도 표시에는 `{GEO_CSV}` 파일이 필요합니다.")
        else:
            mapped_src = match_coords(scope.reset_index(drop=True), geo)
            mapped = mapped_src.dropna(subset=["위도", "경도"]).copy()
            # zoom_snap=0.25: 확대 단계를 1/4씩 → 경북이 지도 칸에 꽉 차게 맞춰진다
            m = folium.Map(location=[36.35, 128.75], zoom_start=8, tiles="OpenStreetMap",
                           control_scale=True, zoom_snap=0.25)
            # 지도는 별도 iframe 안에서 그려짐 → 페이지 CSS가 안 닿으므로 지도 안에 직접 스타일을 넣는다
            m.get_root().header.add_child(folium.Element("""<style>
              .gb-lbl { position:absolute; transform:translate(-50%,-50%); white-space:nowrap;
                font:600 11px 'Pretendard','Noto Sans KR',sans-serif; color:#24345c; text-align:center;
                text-shadow:0 0 3px #fff,0 0 3px #fff,0 0 4px #fff; line-height:1.15; pointer-events:none; }
              .gb-lbl b { display:block; font-size:13px; font-weight:800; }
              .gb-lbl.hi { color:#fff; text-shadow:0 0 3px rgba(10,30,70,.85),0 0 5px rgba(10,30,70,.6); }
              .gb-mk { display:flex; align-items:center; justify-content:center; border-radius:999px;
                color:#fff; font:800 12px 'Pretendard','Noto Sans KR',sans-serif; letter-spacing:-.5px;
                border:2px solid #fff; box-shadow:0 1px 4px rgba(15,35,70,.35); box-sizing:border-box; }
            </style>"""))

            if boundaries is not None:
                rate = offices["소규모비율"]
                grade = (pd.qcut(rate, 5, labels=False, duplicates="drop") if len(rate) >= 5
                         else pd.Series(0, index=rate.index))

                def bstyle(feature):
                    sg = feature["properties"]["시군"]
                    if selected == ALL:   # 도 전체: 소규모 비율 5단계 (파랑 계열, 진할수록 높음)
                        g = int(grade.get(sg, 0)) if sg in grade.index else 0
                        return {"fillColor": CHORO[g], "fillOpacity": 0.78, "color": "#ffffff", "weight": 1.5}
                    if sg == selected:    # 선택 지역: 채우기 없이 진한 파랑 테두리만
                        return {"fillOpacity": 0.0, "color": RAMP[4], "weight": 3.5}
                    return {"fillOpacity": 0.0, "color": "#8a9bb3", "weight": 1, "dashArray": "4"}

                if selected == ALL:
                    # 시군에 마우스를 올리면 요약 (경계 데이터 복사본에 설명 글을 붙여 툴팁으로)
                    bnd = json.loads(json.dumps(boundaries))
                    for f in bnd["features"]:
                        sg = f["properties"]["시군"]
                        if sg in offices.index:
                            o = offices.loc[sg]
                            f["properties"]["요약"] = (f"{office_label(sg)} · 소규모 {int(o['소규모'])}/"
                                                     f"{int(o['학교수'])}교 ({o['소규모비율']:.0f}%) · 클릭하면 상세")
                        else:
                            f["properties"]["요약"] = sg
                    folium.GeoJson(bnd, style_function=bstyle,
                                   highlight_function=lambda f: {"color": RAMP[4], "weight": 3, "fillOpacity": 0.9},
                                   tooltip=folium.GeoJsonTooltip(fields=["요약"], labels=False)).add_to(m)
                    # 첫 화면은 육지 경북에 맞춤 (울릉까지 넣으면 지도가 한반도 전체로 작아짐)
                    pts = [feature_bounds(boundaries, sg) for sg in offices.index if sg != "울릉군"]
                    pts = [b for b in pts if b]
                    if pts:
                        m.fit_bounds([[min(b[0][0] for b in pts), min(b[0][1] for b in pts)],
                                      [max(b[1][0] for b in pts), max(b[1][1] for b in pts)]], padding=(8, 8))
                    # 시군마다 '이름 + 비율' 이름표 하나씩 = 전체 화면의 '큰 데이터'
                    # interactive=False → 이름표를 눌러도 아래 지도 클릭으로 전달되어 지원청 이동이 된다
                    for sg in offices.index:
                        c = feature_center(boundaries, sg)
                        if not c:
                            continue
                        hi = int(grade.get(sg, 0)) >= 3   # 진한 칸 위에는 흰 글씨
                        folium.Marker(c, interactive=False, icon=folium.DivIcon(
                            html=(f'<div class="gb-lbl{" hi" if hi else ""}">{sg[:-1]}'
                                  f'<b>{offices.loc[sg, "소규모비율"]:.0f}%</b></div>'),
                            icon_size=(0, 0), icon_anchor=(0, 0))).add_to(m)
                else:
                    folium.GeoJson(boundaries, style_function=bstyle,
                                   highlight_function=lambda f: {"color": RAMP[4], "weight": 3}).add_to(m)
                    b = feature_bounds(boundaries, selected)
                    if b:
                        m.fit_bounds(b, padding=(10, 10))

            # ── 학교 마커: 지원청을 고른 뒤에만 (전체 화면 733개는 점이 너무 빽빽함) ──
            #    원 색 = 상태(소규모 빨강·근접 주황·적정 파랑), 원 안 글자 = 학교급, 원 크기 = 학생수
            if selected != ALL:
                mapped["_g위"], mapped["_g경"] = mapped["위도"].round(4), mapped["경도"].round(4)
                sev = {"소규모": 3, "기준 근접": 2, "적정": 1, "자료없음": 0, "기준 미적용": 0}
                markers = []
                for _, grp in mapped.groupby(["_g위", "_g경"]):
                    lat, lng = grp["위도"].mean(), grp["경도"].mean()
                    n_std = grp["학생수"].sum(min_count=1)
                    worst = max(grp["상태"], key=lambda s: sev.get(s, 0))
                    chars = "".join(dict.fromkeys(KIND_CHAR.get(k, "기") for k in grp["학교급"]))
                    size = 20 if pd.isna(n_std) else int(min(18 + (n_std ** 0.5) / 2.2, 38))
                    names = " · ".join(grp["SCHUL_NM"])
                    std_txt = "" if pd.isna(n_std) else f" · {int(n_std):,}명"
                    tip = f"{names}{std_txt}" + ("" if worst in ("기준 미적용", "자료없음") else f" · {worst}")
                    lines = []
                    for r in grp.itertuples():
                        extra = "" if pd.isna(r.학생수) else f" · {int(r.학생수):,}명/{int(r.학급수)}학급"
                        base = "" if pd.isna(r.기준) else f"기준 {int(r.기준)}명({r.지역유형}) · "
                        # 상태는 학교 이름 아래 별도 줄로 (줄바꿈이 글자 중간에서 끊기지 않게)
                        lines.append(f'<div style="margin-bottom:6px"><b>{r.SCHUL_NM}</b> '
                                     f'<small>({r.학교급}{extra})</small><br>'
                                     f'<small style="color:#555">{base}'
                                     f'<span style="color:{STATUS[r.상태]["color"]}">●</span> {r.상태}</small></div>')
                    popup = "".join(lines) + f"<small style='color:#777'>{grp.iloc[0]['ORG_RDNMA']}</small>"
                    markers.append((size, lat, lng, chars, STATUS[worst]["color"], sev.get(worst, 0), popup, tip))

                # 큰 원부터 그리고, 주의 대상(빨강·주황)은 위로 올려 가려지지 않게
                for size, lat, lng, chars, col, sv, popup, tip in sorted(markers, key=lambda t: -t[0]):
                    w = size + (len(chars) - 1) * size * 0.45
                    fs = max(10, int(size * (0.5 if len(chars) == 1 else 0.42)))
                    folium.Marker(
                        [lat, lng],
                        icon=folium.DivIcon(
                            html=(f'<div class="gb-mk" style="width:{w:.0f}px;height:{size}px;'
                                  f'background:{col};font-size:{fs}px;">{chars}</div>'),
                            icon_size=(int(w), size), icon_anchor=(int(w) // 2, size // 2)),
                        z_index_offset=sv * 1000 + int((40 - size) * 10),
                        popup=folium.Popup(popup, max_width=340), tooltip=tip,
                    ).add_to(m)

            map_h = 860 if selected == ALL else 820
            out = st_folium(m, height=map_h, use_container_width=True,
                            returned_objects=["last_clicked"], key="gb_map")

            clicked = (out or {}).get("last_clicked")
            if clicked and boundaries is not None:
                sig = (round(clicked["lat"], 6), round(clicked["lng"], 6))
                if sig != st.session_state.get("_last_click"):
                    st.session_state["_last_click"] = sig
                    sg = sigun_at(boundaries, clicked["lat"], clicked["lng"])
                    if sg and sg != selected and sg in OPTIONS:
                        st.session_state["pending_office"] = sg
                        st.rerun()

            if selected == ALL:
                edges = rate.quantile([0, .2, .4, .6, .8, 1]).round().astype(int).tolist()
                chips = "".join(f'<i style="background:{c}"></i>' for c in CHORO)
                legend = (f'<span class="gb-ramp">{chips}</span> 소규모학교 비율 '
                          f'{edges[0]}% → {edges[-1]}% (진할수록 높음, 5단계) &nbsp;|&nbsp; '
                          '시군을 누르면 학교별 위치가 나타납니다')
                if "울릉군" in offices.index:   # 첫 화면은 육지에 맞췄으므로 울릉은 글로 안내
                    legend += f" &nbsp;|&nbsp; 울릉 {offices.loc['울릉군', '소규모비율']:.0f}%(동쪽 바다, 지도 밖)"
            else:
                dots = " ".join(f'<span style="color:{STATUS[k]["color"]}">●</span> {k}'
                                for k in ["소규모", "기준 근접", "적정"])
                legend = f"원 색: {dots} &nbsp;|&nbsp; 원 안 글자 = 학교급(초·중·고·특) &nbsp;|&nbsp; 원 크기 = 학생수"
            n_miss = len(mapped_src) - len(mapped)
            if n_miss and selected != ALL:
                legend += f" &nbsp;|&nbsp; 좌표 없는 학교 {n_miss}곳"
            st.markdown(f'<div class="gb-note">{legend}</div>', unsafe_allow_html=True)

st.write("")

# ══════════════════════════════════════════════════════════
# [13] 관리 대상 학교 목록
# ══════════════════════════════════════════════════════════
with st.container(key="p_table"):
    watch = target[target["상태"].isin(["소규모", "기준 근접"])].sort_values("기준대비")
    st.markdown(f'<div class="gb-ptitle">⚠️ 관리 대상 학교 <em>{len(watch)}곳</em>'
                f'<small>소규모 + 기준 근접 · 기준 대비 학생수가 적은 순</small></div>', unsafe_allow_html=True)
    if watch.empty:
        st.caption("해당 학교가 없습니다.")
    else:
        tbl = pd.DataFrame({
            "상태": [f"{STATUS[s]['icon']} {s}" for s in watch["상태"]],
            "학교명": watch["SCHUL_NM"].values,
            "학교급": watch["학교급"].values,
            "지원청": [office_label(s).replace("교육지원청", "") for s in watch["시군"]],
            "지역유형": watch["지역유형"].values,
            "학생수": watch["학생수"].astype(int).values,
            "기준": watch["기준"].astype(int).values,
            "기준 대비": watch["기준대비"].round(0).values,
            "학급수": watch["학급수"].astype(int).values,
        })
        if selected != ALL:
            tbl = tbl.drop(columns=["지원청"])
        st.dataframe(
            themed(tbl, {"학생수": "{:,}명", "기준": "{:,}명"}),
            hide_index=True, width="stretch", height=min(420, 38 + 35 * len(tbl)),
            column_config={
                "기준 대비": st.column_config.ProgressColumn(
                    "기준 대비(%)", format="%d%%", min_value=0, max_value=near_pct,
                    help="학생수 ÷ 기준 학생수. 100% 이하면 소규모"),
                "학생수": st.column_config.NumberColumn(format="%d명"),
                "기준": st.column_config.NumberColumn("기준(명)", format="%d명"),
            })
        st.download_button("📥 관리 대상 목록 CSV", tbl.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"관리대상학교_{office_label(selected)}.csv", mime="text/csv")

st.write("")

# ══════════════════════════════════════════════════════════
# [14] 하단 탭: 학교 상세 · 전체 목록 · 데이터 출처
# ══════════════════════════════════════════════════════════
tab_detail, tab_list, tab_src = st.tabs(["🍽 학교 상세 (급식·일정)", "📋 전체 학교 목록", "ℹ️ 데이터 출처·기준"])

with tab_detail:
    if not API_KEY:
        st.info("Secrets에 NEIS_KEY를 등록하면 급식·학사일정을 조회할 수 있습니다.")
    else:
        selectable = scope[scope["SD_SCHUL_CODE"].astype(str).str.strip() != ""]
        if selectable.empty:
            st.caption("조회 가능한 학교가 없습니다.")
        else:
            name = st.selectbox("학교 선택", selectable["SCHUL_NM"].sort_values().tolist())
            code = str(selectable[selectable["SCHUL_NM"] == name].iloc[0]["SD_SCHUL_CODE"]).strip()
            cm, cs = st.columns(2)
            with cm:
                picked = st.date_input("급식 날짜", dt.date.today())
                meals = fetch_meal(code, picked.strftime("%Y%m%d"))
                if meals is None:
                    st.error("급식 조회 실패 (인증키 또는 네트워크 확인)")
                elif not meals:
                    st.info("해당 날짜의 급식 정보가 없습니다. (주말·방학·미등록)")
                else:
                    for meal in meals:
                        st.markdown(f"**{meal['MMEAL_SC_NM']}** · {meal.get('CAL_INFO', '')}")
                        st.text(clean_menu(meal["DDISH_NM"]))
            with cs:
                st.markdown("**학사일정 (오늘부터 30일)**")
                today = dt.date.today()
                events = fetch_schedule(code, today.strftime("%Y%m%d"),
                                        (today + dt.timedelta(days=30)).strftime("%Y%m%d"))
                if events is None:
                    st.error("학사일정 조회 실패")
                elif not events:
                    st.info("향후 30일간 등록된 학사일정이 없습니다.")
                else:
                    ev = pd.DataFrame(events)[["AA_YMD", "EVENT_NM"]]
                    ev.columns = ["날짜", "행사명"]
                    ev["날짜"] = pd.to_datetime(ev["날짜"], format="%Y%m%d").dt.strftime("%m/%d")
                    st.dataframe(themed(ev), hide_index=True, width="stretch")

with tab_list:
    cols = {"SCHUL_NM": "학교명", "학교급": "학교급", "시군": "시군", "지역유형": "지역유형",
            "학생수": "학생수", "학급수": "학급수", "기준": "기준", "상태": "상태",
            "FOND_SC_NM": "설립", "ORG_RDNMA": "주소", "ORG_TELNO": "전화번호", "HMPG_ADRES": "홈페이지"}
    cols = {k: v for k, v in cols.items() if k in scope.columns}
    full = scope[list(cols)].rename(columns=cols)
    st.dataframe(themed(full, {"학생수": "{:,.0f}", "학급수": "{:,.0f}", "기준": "{:,.0f}"}),
                 hide_index=True, width="stretch", height=420,
                 column_config={"홈페이지": st.column_config.LinkColumn("홈페이지")})
    st.download_button("📥 전체 목록 CSV", full.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"학교목록_{office_label(selected)}.csv", mime="text/csv")

with tab_src:
    st.markdown(f"""
| 항목 | 출처 | 갱신 |
|---|---|---|
| 학생수·학급수 | 학교알리미 정보공시 「학교 현황」 (Open API, apiType=62) | 매월 자동 확인 · 현재 **{alimi_src}** |
| 학교 기본정보 | 나이스 교육정보 개방포털 「학교기본정보」 | 하루 1회 자동 · 현재 **{neis_src}** |
| 학교 좌표 | 공공데이터포털 「전국초중등학교위치표준데이터」 + 학교알리미 「학교기본정보」(특수·각종학교) | 매월 자동 확인 |
| 시군 경계 | 통계청 행정구역 경계 (공개 GeoJSON) | 행정구역 변경 시 |
| 지역유형(도시·읍·면) | 학교 소재지 법정동코드 (가운데 3자리: 1xx 동 · 25x 읍 · 3xx 면) | 자동 판별 |

**소규모학교 기준** — 교육부 적정규모학교 육성 권고기준(지역유형별 학생수 이하)을 기본값으로 사용합니다.
2026년부터 시도교육청이 자체 기준을 정할 수 있으므로, 좌측 상단 › 설정에서 값을 바꿀 수 있습니다.
울릉군은 도서 지역으로 보아 면·도서벽지 기준을, 특수학교는 기준 미적용으로 처리합니다.

**바로가기 링크** — 주소 끝에 `?office=경주`를 붙이면 해당 교육지원청 화면으로, `&theme=dark`를 더하면 어두운 화면으로 열립니다.
""")

st.markdown(f'<div class="gb-foot">경북교육 학교현황 상황판 · {VERSION}<br>{data_badge}</div>',
            unsafe_allow_html=True)
