# -*- coding: utf-8 -*-
"""
학교알리미 학생수 자동 수집 (GitHub Actions용)
- alimi_api_test.py의 검증된 로직을 무인 실행에 맞게 변환한 버전
- 차이점:
    1) 인증키를 코드가 아닌 환경변수 ALIMI_KEY 에서 읽음 (GitHub Secrets 연동)
    2) 공시연도 후보를 오늘 날짜로 자동 계산 (몇 년 뒤에도 수정 없이 동작)
    3) 품질 게이트: 수집 결과가 비정상이면 기존 CSV를 덮어쓰지 않고 실패 종료

로컬 테스트:
    (PowerShell)  $env:ALIMI_KEY="인증키"; python collect_alimi.py
"""

import os
import re
import sys
import time
import datetime as dt

import requests
import pandas as pd

# ──────────────────────────────────────────────
# 1. 설정
# ──────────────────────────────────────────────
# 환경변수에서 키 읽기: os.environ.get(이름, 기본값)
# GitHub Actions가 Secrets의 값을 환경변수로 주입해준다
API_KEY = os.environ.get("ALIMI_KEY", "")

BASE_URL = "https://www.schoolinfo.go.kr/openApi.do"
API_TYPE = "62"       # 학교 현황(62): 학급수계 + 학생수계
OUT_FILE = "alimi_gyeongbuk_62.csv"

MIN_ROWS = 800        # 품질 게이트: 경북 초중고는 900여 개교
                      # → 이보다 적으면 부분 실패로 판단, 저장하지 않음

SCHOOL_KINDS = {"02": "초등학교", "03": "중학교", "04": "고등학교", "05": "특수학교"}

SGG_CODES = {
    "47111": "포항시남구", "47113": "포항시북구",
    "47130": "경주시",   "47150": "김천시",   "47170": "안동시",
    "47190": "구미시",   "47210": "영주시",   "47230": "영천시",
    "47250": "상주시",   "47280": "문경시",   "47290": "경산시",
    "47730": "의성군",   "47750": "청송군",   "47760": "영양군",
    "47770": "영덕군",   "47820": "청도군",   "47830": "고령군",
    "47840": "성주군",   "47850": "칠곡군",   "47900": "예천군",
    "47920": "봉화군",   "47930": "울진군",   "47940": "울릉군",
}

# 공시연도 후보를 실행 시점 기준으로 자동 생성
# 원리: 하드코딩("2026")하면 내년에 스크립트가 낡는다.
#       올해와 작년을 후보로 하면 몇 년 뒤에도 수정 없이 최신 공시를 잡는다.
_this_year = dt.date.today().year
YEAR_CANDIDATES = [str(_this_year), str(_this_year - 1)]


# ──────────────────────────────────────────────
# 2. 호출·파싱 (검증 완료된 로직 그대로)
# ──────────────────────────────────────────────
def call_alimi(year: str, kind: str, sgg: str, verbose: bool = False) -> list | None:
    params = {
        "apiKey": API_KEY,
        "apiType": API_TYPE,
        "pbanYr": year,
        "schulKndCode": kind,
        "sidoCode": "47",
        "sggCode": sgg,
    }
    res = requests.get(BASE_URL, params=params, timeout=30)
    res.raise_for_status()
    try:
        data = res.json()
    except ValueError:
        if verbose:
            print("  [진단] JSON 아님:", res.text[:200].replace("\n", " "))
        return None
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if "list" in data:
            return data["list"] or []
        for k, v in data.items():
            if isinstance(v, list):
                return v
        if verbose:
            print("  [진단] 응답 구조:", {k: str(v)[:80] for k, v in data.items()})
    return None


def probe_year() -> str | None:
    """대표 1건(경주 초등)으로 유효한 공시연도를 확정."""
    for year in YEAR_CANDIDATES:
        rows = call_alimi(year, "02", "47130", verbose=True)
        if rows:
            print(f"공시연도 확정: {year}")
            return year
        print(f"{year}년 공시분 없음 → 다음 후보")
    return None


def split_paren(s):
    """'42(2)' → (42, 2): 본체와 괄호 속(특수학급)을 분해."""
    m = re.match(r"^\s*(\d+)\s*(?:\((\d+)\))?\s*$", str(s))
    if not m:
        return pd.NA, pd.NA
    return int(m.group(1)), int(m.group(2) or 0)


# ──────────────────────────────────────────────
# 3. 메인
# ──────────────────────────────────────────────
def main() -> int:
    """반환값이 종료 코드가 됨: 0=성공, 1=실패 (Actions가 빨간불로 표시)"""
    if not API_KEY:
        print("::error::환경변수 ALIMI_KEY가 없습니다. GitHub Secrets를 확인하세요.")
        return 1

    year = probe_year()
    if year is None:
        print("::error::공시연도 탐침 실패")
        return 1

    all_rows = []
    for sgg, sgg_name in SGG_CODES.items():
        for kind, kind_name in SCHOOL_KINDS.items():
            rows = call_alimi(year, kind, sgg) or []
            for r in rows:
                r["_학교급"] = kind_name
                r["_시군구"] = sgg_name
                r["_공시연도"] = year   # 대시보드에 "2026년 공시" 기준일 표시용
            all_rows.extend(rows)
            time.sleep(0.2)
        print(f"  {sgg_name} 완료 (누적 {len(all_rows)}개교)")

    df = pd.DataFrame(all_rows)

    # ── 정제: 괄호 표기 분해 ──
    if "COL_FGR_SUM" in df.columns:
        df[["학생수", "특수학급학생수"]] = df["COL_FGR_SUM"].apply(
            lambda s: pd.Series(split_paren(s)))
    if "COL_SUM" in df.columns:
        df[["학급수", "특수학급수"]] = df["COL_SUM"].apply(
            lambda s: pd.Series(split_paren(s)))

    # ── 특수학교 보정 ──
    # 특수학교는 학생수·학급수를 부(유초등·중등·고등·전공과)별로 주고 합계를
    # COL_SUM_FGR4(학생수 총계)·COL_SUM_4(학급수 총계)에 담는다 (명세서 55~56번).
    # 일반 학교 칸(COL_FGR_SUM)이 비어 있으면 총계 칸으로 채운다.
    def first_number(s):
        return pd.to_numeric(s.astype(str).str.extract(r"^\s*(\d+(?:\.\d+)?)")[0], errors="coerce")
    for target, src in (("학생수", "COL_SUM_FGR4"), ("학급수", "COL_SUM_4")):
        if src in df.columns and target in df.columns:
            df[target] = pd.to_numeric(df[target], errors="coerce").fillna(first_number(df[src]))

    # ── 품질 게이트: 이상하면 저장하지 않고 실패 ──
    # 원리: 무인 자동화에서 가장 위험한 것은 '조용히 나쁜 데이터로 교체'되는 것.
    #       부분 수집(서버 장애 등)이나 파싱 전멸이면 기존 CSV를 지키는 게 낫다.
    n_fail = int(df["학생수"].isna().sum()) if "학생수" in df.columns else 10**9
    if len(df) < MIN_ROWS:
        print(f"::error::수집 {len(df)}건 < 기준 {MIN_ROWS}건. 부분 실패로 판단, 저장 안 함")
        return 1
    if n_fail > len(df) * 0.05:
        print(f"::error::학생수 파싱 실패 {n_fail}건(5% 초과). 형식 변경 의심, 저장 안 함")
        return 1

    df.to_csv(OUT_FILE, index=False, encoding="utf-8-sig")
    print(f"\n저장 완료: {OUT_FILE}")
    print(f"수집 {len(df)}개교 / {year}년 공시 / 파싱 실패 {n_fail}건")
    print(f"경북 전체 학생수: {int(df['학생수'].sum()):,}명")
    return 0


if __name__ == "__main__":
    sys.exit(main())   # 종료 코드를 OS에 전달 → Actions 성공/실패 판정 근거
