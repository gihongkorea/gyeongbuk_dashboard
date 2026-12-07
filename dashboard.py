# -*- coding: utf-8 -*-
"""
경북교육 학교현황 상황판 v6.0
- 교육지원청(교육장)별 화면: 주소에 ?office=경주 를 붙이면 해당 지원청으로 바로 열림
- 소규모학교: 교육부 적정규모학교 육성 권고기준(지역유형별) 적용, 기준값은 설정에서 변경 가능
- 유사 지원청 비교(도시형·도농복합형·농촌형), 기준 근접 학교 목록
- 지도에서 시·군을 클릭하면 해당 지원청으로 이동 (KPI·차트·목록이 함께 갱신)
- 디자인: 경북교육 안전하이 상황판 계열 (남색 배경, 둥근 패널, 색 띠, 파란 알약 버튼)

준비물 (저장소 최상위):
    dashboard.py, requirements.txt, .streamlit/config.toml
    gyeongbuk_schools.csv, school_locations.csv, alimi_gyeongbuk_62.csv,
    gyeongbuk_sigungu.geojson, (선택) special_locations.csv
    Secrets: NEIS_KEY, ALIMI_KEY

실행:  python -m streamlit run dashboard.py
"""

import os
import re
import json
import time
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
st.set_page_config(
    page_title="경북교육 학교현황 상황판",
    page_icon="🏫",
    layout="wide",
    initial_sidebar_state="collapsed",   # 설정은 숨겨두고 상황판을 넓게
)

VERSION = "v6.3 (코드 갱신 시 캐시 자동 초기화)"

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
# 교육지원청 공식 순서 (시 10곳 → 군 12곳)
SIGUN_ORDER = ["포항시", "경주시", "김천시", "안동시", "구미시", "영주시", "영천시",
               "상주시", "문경시", "경산시", "의성군", "청송군", "영양군", "영덕군",
               "청도군", "고령군", "성주군", "칠곡군", "예천군", "봉화군", "울진군", "울릉군"]

# 교육부 적정규모학교 육성 권고기준 (2016~) — 설정 화면에서 변경 가능
DEFAULT_TH = {
    "면": {"초등학교": 60, "중학교": 60, "고등학교": 60},
    "읍": {"초등학교": 120, "중학교": 180, "고등학교": 180},
    "도시(동)": {"초등학교": 240, "중학교": 300, "고등학교": 300},
}

# ── 색 체계 ──
# 화면 색: 벤치마크(안전하이 상황판)에서 추출한 값
C_BG, C_PANEL, C_LINE = "#010e20", "#021730", "#1a3d6d"
C_HEAD, C_BTN, C_ACCENT = "#002b6d", "#0168ff", "#39c5ff"
C_TEXT, C_MUTED = "#e6edf7", "#8aa0bd"
# 상태색: 상태(소규모/근접/적정)에만 쓰고 다른 의미로 재사용하지 않음, 항상 글자 라벨과 함께
STATUS = {
    "소규모":   {"color": "#dc3c3d", "icon": "🔴"},
    "기준 근접": {"color": "#fbb315", "icon": "🟠"},
    "적정":     {"color": "#0aac23", "icon": "🟢"},
    "자료없음":  {"color": "#5c6b80", "icon": "⚪"},
    "기준 미적용": {"color": "#6f86a6", "icon": "▫️"},   # 특수학교 등 (적정규모 기준 대상 아님)
}
# 비교 그룹 색 (범주색 고정 순서: 파랑 → 주황 → 청록)
GROUP_COLOR = {"도시형": "#338ced", "도농복합형": "#e76624", "농촌형": "#00a888"}
C_SELECTED, C_OTHER = "#338ced", "#2a3f5f"

KIND_EMOJI = {"초등학교": "🎒", "중학교": "📘", "고등학교": "🎓", "특수학교": "♿", "기타": "📚"}
MIXED_EMOJI = "🏫"
LEVELS = ["초등학교", "중학교", "고등학교", "특수학교"]
SIZE_LEVELS = ["초등학교", "중학교", "고등학교"]   # 적정규모 기준이 있는 학교급

ALIMI_ALIAS = {"청송여자종합고등학교": "청송여자고등학교"}


def office_label(sg: str) -> str:
    """'경주시' → '경주교육지원청'"""
    return ALL if sg == ALL else sg[:-1] + "교육지원청"


# ══════════════════════════════════════════════════════════
# [2] 디자인 — CSS 주입
#   원리: Streamlit은 색·글꼴 기본값을 .streamlit/config.toml(테마)로 정하고,
#   그 이상(패널 모양, 상단바, 카드)은 <style>을 페이지에 넣어 덮어쓴다.
#   st.container(key="p_map")처럼 key를 주면 그 영역에 'st-key-p_map'
#   CSS 클래스가 붙어서, 패널마다 다른 스타일을 줄 수 있다.
# ══════════════════════════════════════════════════════════
CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');
html, body, [class*="css"], .stApp, button, input, select, textarea {
  font-family: Pretendard, 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif !important;
}
.stApp { background: #010e20; }
header[data-testid="stHeader"] { background: transparent; }
footer { visibility: hidden; }
.block-container { padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1680px; }

/* ── 상단바 ── */
.st-key-gb_header {
  background: #002b6d; border-radius: 16px; padding: 12px 22px 12px 22px;
  border: 1px solid #1a3d6d;
}
.gb-head { display:flex; align-items:center; gap:22px; flex-wrap:wrap; min-height:46px; }
.gb-logo { font-size: 22px; font-weight: 800; color: #fff; letter-spacing:-0.5px; white-space:nowrap; }
.gb-logo span { background: linear-gradient(90deg,#ffe066,#ffb300); -webkit-background-clip:text;
  -webkit-text-fill-color:transparent; }
.gb-office { font-size: 18px; font-weight: 700; color: #39c5ff; white-space:nowrap; }
.gb-pills { display:flex; gap:8px; flex-wrap:wrap; }
.gb-pill { border:1px solid rgba(255,255,255,.35); border-radius:6px; padding:5px 11px;
  color:#fff; font-size:14px; font-weight:600; white-space:nowrap; background: rgba(0,0,0,.18); }
.gb-pill i { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:6px; }
.gb-pill b { font-size:15px; margin-left:4px; }
.st-key-btn_all button { background:#0168ff !important; color:#fff !important; border:0 !important;
  border-radius:25px !important; font-weight:700 !important; height:44px; }
.st-key-btn_all button:hover { background:#2a82ff !important; }
.st-key-gb_header div[data-baseweb="select"] > div { background: transparent !important;
  border: 1px solid #fff !important; border-radius: 25px !important; color:#fff !important;
  min-height:44px; font-weight:700; }

/* ── 패널 ── */
[class*="st-key-p_"] {
  background: #021730; border: 1px solid #1a3d6d; border-radius: 18px;
  padding: 16px 20px 14px 20px;
}
.st-key-p_map     { border-top: 3px solid #0168ff; }
.st-key-p_compare { border-top: 3px solid #0aac23; }
.st-key-p_status  { border-top: 3px solid #e24d8b; }
.st-key-p_table   { border-top: 3px solid #fbb315; }
.gb-ptitle { font-size: 18px; font-weight: 800; color:#fff; margin: 2px 0 6px 0; }
.gb-ptitle em { font-style:normal; color:#39c5ff; }
.gb-ptitle small { font-size: 13px; font-weight: 500; color:#8aa0bd; margin-left:10px; }
.gb-note { font-size: 12.5px; color:#8aa0bd; margin-top: 4px; line-height:1.55; }

/* ── KPI 카드 ── */
.kpi-grid { display:grid; grid-template-columns: repeat(5, 1fr); gap:14px; }
.kpi { background: linear-gradient(to right, #012d9a, #000826 75%); border:2px solid #1a3d6d;
  border-radius: 18px; padding: 16px 20px; position:relative; overflow:hidden; }
.kpi .k-label { color:#c9d6ea; font-size:14.5px; font-weight:600; }
.kpi .k-label small { color:#8aa0bd; font-weight:500; margin-left:4px; }
.kpi .k-val { color:#fff; font-size:34px; font-weight:800; line-height:1.15; margin-top:6px; }
.kpi .k-val span { font-size:16px; font-weight:600; color:#c9d6ea; margin-left:3px; }
.kpi .k-sub { color:#8aa0bd; font-size:13px; margin-top:6px; }
.kpi .k-sub b { color:#e6edf7; font-weight:700; }
.kpi .k-badge { position:absolute; top:14px; right:16px; font-size:12.5px; font-weight:700;
  padding:3px 9px; border-radius:20px; background:rgba(0,0,0,.35); color:#fff; }
.kpi .k-badge i { display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:5px; }
@media (max-width: 1100px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }

/* ── 하단 탭 ── */
.stTabs [data-baseweb="tab-list"] { gap: 6px; }
.stTabs [data-baseweb="tab"] { background:#021730; border:1px solid #1a3d6d; border-radius:10px 10px 0 0;
  padding: 8px 16px; }
.gb-foot { color:#5f7594; font-size:12.5px; text-align:center; margin-top: 18px; line-height:1.7; }
</style>
"""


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


def _call_alimi_once(year: str, kind: str, sgg: str) -> list | None:
    params = {"apiKey": ALIMI_KEY, "apiType": "62", "pbanYr": year,
              "schulKndCode": kind, "sidoCode": "47", "sggCode": sgg}
    res = requests.get("https://www.schoolinfo.go.kr/openApi.do", params=params, timeout=30)
    res.raise_for_status()
    try:
        data = res.json()
    except ValueError:
        return None
    if isinstance(data, dict) and "list" in data:
        return data["list"] or []
    return data if isinstance(data, list) else None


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
    year = None
    for y in (str(dt.date.today().year), str(dt.date.today().year - 1)):
        if _call_alimi_once(y, "02", "47130"):
            year = y
            break
    if year is None:
        raise RuntimeError("알리미 공시연도 탐침 실패")
    jobs = [(s, k) for s in ALIMI_SGG for k in ALIMI_KIND]
    prog = st.progress(0.0, text=f"학교알리미 {year}년 공시 수집 중... (최초 1회, 약 1분)")
    rows = []
    for i, (sgg, kind) in enumerate(jobs):
        for r in (_call_alimi_once(year, kind, sgg) or []):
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
        raise RuntimeError(f"알리미 수집 품질 미달({len(al)}건/실패{n_fail})")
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
# [7] 차트 공통 스타일
# ══════════════════════════════════════════════════════════
def style_fig(fig, height):
    fig.update_layout(
        height=height, margin=dict(l=6, r=18, t=34, b=6),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Pretendard, 'Malgun Gothic', sans-serif", color="#c9d6ea", size=13),
        hoverlabel=dict(bgcolor="#0b2a55", bordercolor=C_LINE, font_color="#fff"),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, bgcolor="rgba(0,0,0,0)",
                    font=dict(size=12.5)),
        bargap=0.35,
    )
    fig.update_xaxes(gridcolor="#13325c", zeroline=False, tickfont_color=C_MUTED, title=None)
    fig.update_yaxes(showgrid=False, tickfont_color="#c9d6ea", title=None)
    return fig


PLOT_CFG = {"displayModeBar": False}


# ══════════════════════════════════════════════════════════
# [8] 데이터 준비
# ══════════════════════════════════════════════════════════
st.markdown(CSS, unsafe_allow_html=True)

neis, neis_src = load_neis()
geo = load_geo()
boundaries = load_boundaries()

# ── 사이드바: 설정 (기본 접힘) ──
with st.sidebar:
    st.markdown("### ⚙️ 상황판 설정")
    st.caption(f"코드 버전: {VERSION}")

    alimi, alimi_src = None, "없음"
    if ALIMI_KEY:
        if st.toggle("학생수 실시간 조회 (학교알리미 API)", value=False,
                     help="켜면 최신 공시를 직접 수집합니다. 최초 1회 약 1분, 이후 24시간 캐시."):
            try:
                alimi, alimi_src = _fetch_alimi_live(CODE_VERSION), "학교알리미 API 실시간"
            except Exception:
                st.warning("실시간 수집 실패 — 저장본으로 대체합니다.")
    if alimi is None:
        alimi = load_alimi()
        alimi_src = "학교알리미 저장본" if alimi is not None else "없음"

    levels = st.multiselect("집계 학교급", LEVELS, default=["초등학교", "중학교"],
                            help="교육지원청 소관은 초·중학교입니다. 고등·특수학교는 본청 소관(참고용). "
                                 "특수학교는 적정규모 기준 대상이 아니라 소규모 판정에서 제외됩니다.")
    if not levels:
        levels = ["초등학교", "중학교"]
    levels = [lv for lv in LEVELS if lv in levels]   # 선택 순서와 상관없이 초→중→고→특수 순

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
has_students = master["학생수"].notna().any()
offices = office_table(master, levels)

year_txt = ""
if alimi is not None and "_공시연도" in alimi.columns and alimi["_공시연도"].notna().any():
    year_txt = f"{alimi['_공시연도'].dropna().iloc[0]}년 "
data_badge = f"학생수: 학교알리미 {year_txt}정보공시 ({alimi_src}) · 학교정보: {neis_src}"

# ══════════════════════════════════════════════════════════
# [9] 지원청 선택 상태
#   - 주소창 ?office=경주 → 해당 지원청으로 시작 (교육장님별 즐겨찾기 링크)
#   - 지도 클릭은 '다음 실행에 반영할 값(pending)'으로 넘긴다:
#     위젯이 이미 그려진 뒤에는 그 위젯의 값을 바꿀 수 없기 때문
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
# [10] 상단바
# ══════════════════════════════════════════════════════════
with st.container(key="gb_header"):
    col_a, col_b, col_c = st.columns([6.2, 1.25, 1.55], vertical_alignment="center")
    with col_c:
        selected = st.selectbox("교육지원청 선택", OPTIONS, key="office_select",
                                format_func=office_label, label_visibility="collapsed")
    with col_b:
        st.button("경상북도 전체 ›", key="btn_all", on_click=go_all, width="stretch")

    # 주소창 동기화: 지금 보고 있는 지원청을 링크로 공유할 수 있게
    if selected == ALL:
        if "office" in st.query_params:
            del st.query_params["office"]
    else:
        st.query_params["office"] = selected[:-1]

    scope = master if selected == ALL else master[master["시군"] == selected]
    target = scope[scope["학교급"].isin(levels)]
    n_small = int((target["상태"] == "소규모").sum())
    n_near = int((target["상태"] == "기준 근접").sum())
    with col_a:
        pills = (
            f'<span class="gb-pill"><i style="background:#c9d6ea"></i>학교<b>{len(target)}</b>교</span>'
            f'<span class="gb-pill"><i style="background:{STATUS["소규모"]["color"]}"></i>소규모<b>{n_small}</b>교</span>'
            f'<span class="gb-pill"><i style="background:{STATUS["기준 근접"]["color"]}"></i>기준 근접<b>{n_near}</b>교</span>'
        )
        st.markdown(
            f'<div class="gb-head"><div class="gb-logo">경북교육 <span>학교현황</span></div>'
            f'<div class="gb-office">{office_label(selected)}</div>'
            f'<div class="gb-pills">{pills}</div></div>', unsafe_allow_html=True)

st.write("")

# ══════════════════════════════════════════════════════════
# [11] KPI 카드
# ══════════════════════════════════════════════════════════
lvl_txt = "·".join(l[0] for l in levels)          # 초·중
known = target[target["학생수"].notna()]
all_known = master[master["학교급"].isin(levels) & master["학생수"].notna()]
known_th = known[known["기준"].notna()]          # 소규모 비율 분모: 기준이 있는 학교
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
kind_counts = " · ".join(f"{l[0]} <b>{(target['학교급'] == l).sum()}</b>" for l in levels)

if selected == ALL:
    grp_card = ('<div class="kpi"><div class="k-label">교육지원청</div>'
                f'<div class="k-val">{len(offices)}<span>곳</span></div>'
                f'<div class="k-sub">도시형 {(offices["그룹"] == "도시형").sum()} · '
                f'도농복합형 {(offices["그룹"] == "도농복합형").sum()} · '
                f'농촌형 {(offices["그룹"] == "농촌형").sum()}</div></div>')
else:
    my_grp = offices.loc[selected, "그룹"] if selected in offices.index else "-"
    peers = offices[offices["그룹"] == my_grp].sort_values("소규모비율", ascending=False)
    rank = list(peers.index).index(selected) + 1 if selected in peers.index else "-"
    grp_card = ('<div class="kpi"><div class="k-label">비교 그룹</div>'
                f'<div class="k-val">{my_grp}</div>'
                f'<div class="k-sub">그룹 {len(peers)}곳 중 소규모 비율 <b>{rank}위</b></div></div>')

kpi_html = f"""
<div class="kpi-grid">
  <div class="kpi"><div class="k-label">관내 학교 <small>{lvl_txt}</small></div>
    <div class="k-val">{len(target):,}<span>개교</span></div>
    <div class="k-sub">{kind_counts}</div></div>
  <div class="kpi"><div class="k-label">학생수</div>
    <div class="k-val">{int(std_sum):,}<span>명</span></div>
    <div class="k-sub">학급당 <b>{per_cls:.1f}명</b>{cmp_cls}</div></div>
  <div class="kpi"><div class="k-badge"><i style="background:{STATUS['소규모']['color']}"></i>소규모</div>
    <div class="k-label">소규모학교</div>
    <div class="k-val">{n_small}<span>개교</span></div>
    <div class="k-sub">{"경북" if selected == ALL else "관내"}의 <b>{small_rate:.0f}%</b>{cmp_small}</div></div>
  <div class="kpi"><div class="k-badge"><i style="background:{STATUS['기준 근접']['color']}"></i>근접</div>
    <div class="k-label">기준 근접 학교</div>
    <div class="k-val">{n_near}<span>개교</span></div>
    <div class="k-sub">기준의 {near_pct}% 이내 · 곧 소규모가 될 수 있음</div></div>
  {grp_card}
</div>
"""
st.markdown(kpi_html, unsafe_allow_html=True)
st.markdown(f'<div class="gb-note">※ {data_badge} · 소규모 기준: 지역유형별(면 {TH["면"]["초등학교"]}명 / '
            f'읍 초{TH["읍"]["초등학교"]}·중고{TH["읍"]["중학교"]}명 / 도시 초{TH["도시(동)"]["초등학교"]}·'
            f'중고{TH["도시(동)"]["중학교"]}명 이하)</div>', unsafe_allow_html=True)
st.write("")

# ══════════════════════════════════════════════════════════
# [12] 지도 + 비교 차트
# ══════════════════════════════════════════════════════════
left, right = st.columns([1.15, 1], gap="medium")

with left:
    with st.container(key="p_map"):
        place = "경상북도 전역" if selected == ALL else selected
        st.markdown(f'<div class="gb-ptitle">🗺️ <em>{place}</em> 지도'
                    f'<small>시·군을 클릭하면 해당 교육지원청으로 이동합니다</small></div>',
                    unsafe_allow_html=True)
        if geo is None:
            st.info(f"지도 표시에는 `{GEO_CSV}` 파일이 필요합니다.")
        else:
            mapped_src = match_coords(scope.reset_index(drop=True), geo)
            mapped = mapped_src.dropna(subset=["위도", "경도"]).copy()

            m = folium.Map(location=[36.35, 128.75], zoom_start=8, tiles="OpenStreetMap",
                           control_scale=True)

            if boundaries is not None:
                rate = offices["소규모비율"]
                grade = (pd.qcut(rate, 5, labels=False, duplicates="drop") if len(rate) >= 5
                         else pd.Series(0, index=rate.index))
                ramp = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#1b64be"]   # 파랑 한 계열(순차)

                def bstyle(feature):
                    sg = feature["properties"]["시군"]
                    if selected == ALL:
                        g = int(grade.get(sg, 0)) if sg in grade.index else 0
                        return {"fillColor": ramp[g], "fillOpacity": 0.55,
                                "color": "#36506f", "weight": 1}
                    if sg == selected:   # 선택 지역: 벤치마크처럼 주황 테두리 + 옅은 주황
                        return {"fillColor": "#ff8a3d", "fillOpacity": 0.10,
                                "color": "#ff6a00", "weight": 3}
                    return {"fillColor": "#ffffff", "fillOpacity": 0.0,
                            "color": "#5c7080", "weight": 1, "dashArray": "4"}

                folium.GeoJson(
                    boundaries, style_function=bstyle,
                    # 마우스를 올리면 테두리만 밝게: 클릭할 수 있다는 신호 (툴팁 없음)
                    highlight_function=lambda f: {"color": "#39c5ff", "weight": 3},
                ).add_to(m)
                if selected != ALL:
                    b = feature_bounds(boundaries, selected)
                    if b:
                        m.fit_bounds(b, padding=(10, 10))

            # ── 학교 마커: 이모지(학교급) + 상태 점 + 크기(학생수) ──
            mapped["_g위"], mapped["_g경"] = mapped["위도"].round(4), mapped["경도"].round(4)
            sev = {"소규모": 3, "기준 근접": 2, "적정": 1, "자료없음": 0, "기준 미적용": 0}
            markers = []
            for _, grp in mapped.groupby(["_g위", "_g경"]):
                lat, lng = grp["위도"].mean(), grp["경도"].mean()
                n_std = grp["학생수"].sum(min_count=1)
                worst = max(grp["상태"], key=lambda s: sev.get(s, 0))
                emoji = KIND_EMOJI.get(grp.iloc[0]["학교급"], "📚") if len(grp) == 1 else MIXED_EMOJI
                size = 16 if pd.isna(n_std) else int(min(14 + (n_std ** 0.5) / 2.4, 32))
                if selected == ALL:
                    size = max(12, size - 6)   # 도 전체 화면은 아이콘을 작게
                names = " · ".join(grp["SCHUL_NM"])
                std_txt = "" if pd.isna(n_std) else f" · {int(n_std):,}명"
                tip = f"{names}{std_txt}" + ("" if worst in ("기준 미적용", "자료없음") else f" · {worst}")
                lines = []
                for r in grp.itertuples():
                    extra = "" if pd.isna(r.학생수) else f" · {int(r.학생수):,}명/{int(r.학급수)}학급"
                    base = "" if pd.isna(r.기준) else f" · 기준 {int(r.기준)}명({r.지역유형})"
                    lines.append(f"<b>{r.SCHUL_NM}</b> <small>({r.학교급}{extra}{base})</small>"
                                 f" — {STATUS[r.상태]['icon']} {r.상태}<br>")
                popup = "".join(lines) + f"<small>{grp.iloc[0]['ORG_RDNMA']}</small>"
                dot = ""
                if worst in ("소규모", "기준 근접"):
                    dot = (f'<span style="position:absolute;top:-3px;right:-5px;width:10px;height:10px;'
                           f'border-radius:50%;background:{STATUS[worst]["color"]};'
                           f'border:1.5px solid #fff;"></span>')
                markers.append((size, lat, lng, emoji, dot, popup, tip))

            # 큰 아이콘이 작은 아이콘을 가리지 않도록: 작을수록 위(z_index_offset)
            for size, lat, lng, emoji, dot, popup, tip in sorted(markers, key=lambda t: -t[0]):
                folium.Marker(
                    [lat, lng],
                    icon=folium.DivIcon(
                        html=(f'<div style="position:relative;font-size:{size}px;line-height:1;'
                              f'text-shadow:0 0 3px #fff,0 0 5px #fff;">{emoji}{dot}</div>'),
                        icon_size=(size, size), icon_anchor=(size // 2, size // 2)),
                    z_index_offset=int((40 - size) * 100),
                    popup=folium.Popup(popup, max_width=320), tooltip=tip,
                ).add_to(m)

            # returned_objects=["last_clicked"]: 지도를 클릭한 좌표만 파이썬으로 돌려받는다
            # (이동·확대는 돌려받지 않아 불필요한 재실행이 없음)
            out = st_folium(m, height=560, use_container_width=True,
                            returned_objects=["last_clicked"], key="gb_map")

            # ── 지도 클릭 → 지원청 이동 ──
            # 클릭 좌표가 어느 시군 경계 안인지 직접 판정한다. 마커 클릭은 지도
            # 클릭으로 전달되지 않으므로(팝업만 열림) 이동이 일어나지 않는다.
            clicked = (out or {}).get("last_clicked")
            if clicked and boundaries is not None:
                sig = (round(clicked["lat"], 6), round(clicked["lng"], 6))
                if sig != st.session_state.get("_last_click"):
                    st.session_state["_last_click"] = sig
                    sg = sigun_at(boundaries, clicked["lat"], clicked["lng"])
                    if sg and sg != selected and sg in OPTIONS:
                        st.session_state["pending_office"] = sg
                        st.rerun()

            legend = "&nbsp;&nbsp;".join(f"{e} {k}" for k, e in KIND_EMOJI.items())
            legend += (f"&nbsp;&nbsp;{MIXED_EMOJI} 병설 &nbsp;|&nbsp; "
                       f'<span style="color:{STATUS["소규모"]["color"]}">●</span> 소규모 '
                       f'<span style="color:{STATUS["기준 근접"]["color"]}">●</span> 기준 근접 '
                       "(아이콘 오른쪽 위 점) &nbsp;|&nbsp; 아이콘 크기 = 학생수")
            if selected == ALL:
                legend += " &nbsp;|&nbsp; 시군 색 = 소규모학교 비율(진할수록 높음, 5단계)"
            n_miss = len(mapped_src) - len(mapped)
            if n_miss:
                legend += f" &nbsp;|&nbsp; 좌표 없는 학교 {n_miss}곳(특수·각종학교 등)"
            st.markdown(f'<div class="gb-note">{legend}</div>', unsafe_allow_html=True)

with right:
    # ── 유사 지원청 비교 ──
    with st.container(key="p_compare"):
        if selected == ALL:
            st.markdown('<div class="gb-ptitle">📊 교육지원청별 소규모학교 비율'
                        f'<small>{lvl_txt} 기준 · 막대 위에 마우스를 올리면 상세</small></div>',
                        unsafe_allow_html=True)
            t = offices.sort_values("소규모비율")
            fig = go.Figure()
            for g, col in GROUP_COLOR.items():
                d = t[t["그룹"] == g]
                fig.add_bar(x=d["소규모비율"], y=d["지원청"].str.replace("교육지원청", ""),
                            orientation="h", name=g, marker=dict(color=col, cornerradius=4),
                            customdata=np.c_[d["소규모"], d["학교수"]],
                            hovertemplate="%{y}: 소규모 %{customdata[0]}/%{customdata[1]}교 "
                                          "(%{x:.0f}%)<extra>" + g + "</extra>")
            fig.update_yaxes(categoryorder="array",
                             categoryarray=list(t["지원청"].str.replace("교육지원청", "")))
            fig.update_xaxes(ticksuffix="%")
            st.plotly_chart(style_fig(fig, 520), width="stretch", config=PLOT_CFG)
        else:
            my_grp = offices.loc[selected, "그룹"] if selected in offices.index else None
            st.markdown(f'<div class="gb-ptitle">📊 비슷한 지원청과 비교 <em>({my_grp})</em>'
                        f'<small>소규모학교 비율 · {lvl_txt} 기준</small></div>',
                        unsafe_allow_html=True)
            if my_grp:
                peers = offices[offices["그룹"] == my_grp].sort_values("소규모비율")
                names = peers["지원청"].str.replace("교육지원청", "")
                colors = [C_SELECTED if sg == selected else C_OTHER for sg in peers.index]
                texts = [f"{v:.0f}% ({s}/{n}교)" if sg == selected else ""
                         for sg, v, s, n in zip(peers.index, peers["소규모비율"],
                                                peers["소규모"], peers["학교수"])]
                fig = go.Figure(go.Bar(
                    x=peers["소규모비율"], y=names, orientation="h",
                    marker=dict(color=colors, cornerradius=4),
                    text=texts, textposition="outside", textfont=dict(color="#fff", size=13),
                    customdata=np.c_[peers["소규모"], peers["학교수"]],
                    hovertemplate="%{y}: 소규모 %{customdata[0]}/%{customdata[1]}교 (%{x:.0f}%)<extra></extra>"))
                avg = peers["소규모"].sum() / peers["학교수"].sum() * 100
                fig.add_vline(x=avg, line_dash="dash", line_color="#9fb3cc", line_width=1.5,
                              annotation_text=f"그룹 평균 {avg:.0f}%", annotation_position="top",
                              annotation_font=dict(color="#9fb3cc", size=12))
                fig.update_xaxes(ticksuffix="%", range=[0, max(100, peers["소규모비율"].max() * 1.25)])
                st.plotly_chart(style_fig(fig, max(190, 40 + 34 * len(peers))),
                                width="stretch", config=PLOT_CFG)
                st.markdown('<div class="gb-note">비교 그룹: 군 지역 = 농촌형 · 초중 학생 1.4만 명 이상 시 = 도시형 · '
                            '그 외 시 = 도농복합형</div>', unsafe_allow_html=True)

    st.write("")
    # ── 학교 규모 현황 (상태별) ──
    if selected != ALL:
        with st.container(key="p_status"):
            st.markdown('<div class="gb-ptitle">🏫 학교 규모 현황<small>학교급별 · 기준 대비 상태</small></div>',
                        unsafe_allow_html=True)
            fig = go.Figure()
            for stt in ["소규모", "기준 근접", "적정", "자료없음", "기준 미적용"]:
                cnt = [int(((target["학교급"] == lv) & (target["상태"] == stt)).sum()) for lv in levels]
                if stt in ("자료없음", "기준 미적용") and sum(cnt) == 0:
                    continue
                fig.add_bar(y=[lv.replace("학교", "") for lv in levels], x=cnt, orientation="h",
                            name=stt,   # 범례는 색 네모 + 글자 (이모지를 겹치지 않음)
                            marker=dict(color=STATUS[stt]["color"], line=dict(color=C_PANEL, width=2)),
                            text=[c if c else "" for c in cnt], textposition="inside",
                            insidetextanchor="middle", textfont=dict(color="#fff", size=13),
                            hovertemplate="%{y} " + stt + ": %{x}교<extra></extra>")
            fig.update_layout(barmode="stack", legend_traceorder="normal")
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(style_fig(fig, 70 + 52 * len(levels)), width="stretch", config=PLOT_CFG)

st.write("")

# ══════════════════════════════════════════════════════════
# [13] 관리 대상 학교 목록
# ══════════════════════════════════════════════════════════
with st.container(key="p_table"):
    watch = target[target["상태"].isin(["소규모", "기준 근접"])].sort_values("기준대비")
    st.markdown(f'<div class="gb-ptitle">⚠️ 관리 대상 학교 <em>{len(watch)}곳</em>'
                f'<small>소규모 + 기준 근접 · 기준 대비 학생수가 적은 순</small></div>',
                unsafe_allow_html=True)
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
            tbl, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(tbl)),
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
                    st.dataframe(ev, hide_index=True, width="stretch")

with tab_list:
    cols = {"SCHUL_NM": "학교명", "학교급": "학교급", "시군": "시군", "지역유형": "지역유형",
            "학생수": "학생수", "학급수": "학급수", "기준": "기준", "상태": "상태",
            "FOND_SC_NM": "설립", "ORG_RDNMA": "주소", "ORG_TELNO": "전화번호", "HMPG_ADRES": "홈페이지"}
    cols = {k: v for k, v in cols.items() if k in scope.columns}
    full = scope[list(cols)].rename(columns=cols)
    st.dataframe(full, hide_index=True, width="stretch", height=420,
                 column_config={"홈페이지": st.column_config.LinkColumn("홈페이지")})
    st.download_button("📥 전체 목록 CSV", full.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"학교목록_{office_label(selected)}.csv", mime="text/csv")

with tab_src:
    st.markdown(f"""
| 항목 | 출처 | 갱신 |
|---|---|---|
| 학생수·학급수 | 학교알리미 정보공시 「학교 현황」 (Open API, apiType=62) | 연 1회 공시 · 현재 **{alimi_src}** |
| 학교 기본정보 | 나이스 교육정보 개방포털 「학교기본정보」 | 하루 1회 자동 · 현재 **{neis_src}** |
| 학교 좌표 | 공공데이터포털 「전국초중등학교위치표준데이터」 | 수시 |
| 시군 경계 | 통계청 행정구역 경계 (공개 GeoJSON) | 행정구역 변경 시 |
| 지역유형(도시·읍·면) | 학교 소재지 법정동코드 (가운데 3자리: 1xx 동 · 25x 읍 · 3xx 면) | 자동 판별 |

**소규모학교 기준** — 교육부 적정규모학교 육성 권고기준(지역유형별 학생수 이하)을 기본값으로 사용합니다.
2026년부터 시도교육청이 자체 기준을 정할 수 있으므로, 좌측 상단 › 설정에서 값을 바꿀 수 있습니다.
울릉군은 도서 지역으로 보아 면·도서벽지 기준을 적용합니다.

**교육장님별 바로가기 링크** — 주소 끝에 `?office=경주`처럼 지원청 이름을 붙이면 해당 화면으로 바로 열립니다.
""")

st.markdown(f'<div class="gb-foot">경북교육 학교현황 상황판 · {VERSION}<br>'
            f'{data_badge}</div>', unsafe_allow_html=True)
