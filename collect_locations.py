# -*- coding: utf-8 -*-
"""
특수학교·각종학교 등 좌표 자동 수집 (GitHub Actions용)

왜 필요한가:
    지도 좌표의 기본 출처인 「전국초중등학교위치표준데이터」는 초·중·고만 수록해서
    특수학교·각종학교·방송통신학교 등은 지도에 표시되지 않았다.
    학교알리미 「학교기본정보」(apiType=0)에는 전 학교급의 위도(LTTUD)·경도(LGTUD)가
    있으므로, 그 학교급만 골라 받아 special_locations.csv를 채운다.
    대시보드는 이 파일을 '3차 좌표 보정'으로 이미 사용하고 있다.

동작:
    - 22개 시군(포항 남·북구 포함 23코드) × 특수(05)·그외(06)·각종(07) 학교급 호출
    - 기존 special_locations.csv에서 사람이 직접 넣은 좌표는 API에 없을 때 보존
    - 품질 게이트: 좌표를 1곳도 못 얻으면 파일을 바꾸지 않고 실패 종료

로컬 테스트 (PowerShell):
    $env:ALIMI_KEY="인증키"; python collect_locations.py
"""

import os
import re
import sys
import time
import datetime as dt

import requests
import pandas as pd

API_KEY = os.environ.get("ALIMI_KEY", "")
BASE_URL = "https://www.schoolinfo.go.kr/openApi.do"
OUT_FILE = "special_locations.csv"
NEIS_FILE = "gyeongbuk_schools.csv"   # 지도에서 빠진 학교가 얼마나 채워지는지 보고용

# 학교급 코드: 05 특수 / 06 그외(방송통신 등) / 07 각종
KINDS = {"05": "특수학교", "06": "그외", "07": "각종학교"}

SGG_CODES = {
    "47111": "포항시남구", "47113": "포항시북구", "47130": "경주시", "47150": "김천시",
    "47170": "안동시", "47190": "구미시", "47210": "영주시", "47230": "영천시",
    "47250": "상주시", "47280": "문경시", "47290": "경산시", "47730": "의성군",
    "47750": "청송군", "47760": "영양군", "47770": "영덕군", "47820": "청도군",
    "47830": "고령군", "47840": "성주군", "47850": "칠곡군", "47900": "예천군",
    "47920": "봉화군", "47930": "울진군", "47940": "울릉군",
}

# 경북 좌표 범위 (울릉·독도 포함). 이 밖의 값은 잘못 입력된 좌표로 보고 버린다
LAT_RANGE, LNG_RANGE = (35.4, 37.6), (127.7, 132.0)


def call(year: str, kind: str, sgg: str, verbose: bool = False) -> list | None:
    params = {"apiKey": API_KEY, "apiType": "0", "pbanYr": year,
              "schulKndCode": kind, "sidoCode": "47", "sggCode": sgg}
    res = requests.get(BASE_URL, params=params, timeout=30)
    res.raise_for_status()
    try:
        data = res.json()
    except ValueError:
        if verbose:
            print("  [진단] JSON 아님:", res.text[:200].replace("\n", " "))
        return None
    if isinstance(data, dict) and "list" in data:
        return data["list"] or []
    if isinstance(data, list):
        return data
    if verbose:
        print("  [진단] 응답 구조:", {k: str(v)[:80] for k, v in data.items()})
    return None


def probe_year() -> str | None:
    """경주 특수학교(경희학교)로 유효한 공시연도를 확정."""
    this = dt.date.today().year
    for year in (str(this), str(this - 1)):
        if call(year, "05", "47130", verbose=True):
            print(f"공시연도 확정: {year}")
            return year
        print(f"{year}년 자료 없음 → 다음 후보")
    return None


def main() -> int:
    if not API_KEY:
        print("::error::환경변수 ALIMI_KEY가 없습니다.")
        return 1
    year = probe_year()
    if year is None:
        print("::error::공시연도 탐침 실패")
        return 1

    rows = []
    for sgg, sgg_name in SGG_CODES.items():
        for kind, kind_name in KINDS.items():
            for r in (call(year, kind, sgg) or []):
                rows.append({
                    "SCHUL_NM": r.get("SCHUL_NM"),
                    "학교급": kind_name,
                    "시군": sgg_name.replace("남구", "").replace("북구", ""),
                    "주소(참고용)": r.get("SCHUL_RDNMA") or r.get("ADRES_BRKDN"),
                    "위도": r.get("LTTUD"),
                    "경도": r.get("LGTUD"),
                    "폐교여부": r.get("ABSCH_YN"),
                })
            time.sleep(0.15)
    api = pd.DataFrame(rows)
    if api.empty:
        print("::error::수집 결과 0건 — 파일을 바꾸지 않음")
        return 1

    # 폐교 제외, 좌표 숫자 변환·범위 검사
    api = api[api["폐교여부"].astype(str).str.upper() != "Y"].drop(columns=["폐교여부"])
    api["위도"] = pd.to_numeric(api["위도"], errors="coerce")
    api["경도"] = pd.to_numeric(api["경도"], errors="coerce")
    ok = api["위도"].between(*LAT_RANGE) & api["경도"].between(*LNG_RANGE)
    bad = api[~ok]
    api = api[ok].drop_duplicates(subset=["SCHUL_NM", "시군"])
    print(f"\nAPI 수집 {len(rows)}건 → 좌표 정상 {len(api)}곳"
          + (f" (좌표 없음·범위 밖 {len(bad)}곳: {', '.join(bad['SCHUL_NM'].astype(str))})" if len(bad) else ""))

    if len(api) == 0:
        print("::error::좌표를 1곳도 얻지 못함 — 파일을 바꾸지 않음")
        return 1

    # 사람이 직접 넣은 좌표 보존 (API에 없는 학교만)
    try:
        old = pd.read_csv(OUT_FILE, encoding="utf-8-sig")
        old["위도"] = pd.to_numeric(old["위도"], errors="coerce")
        old["경도"] = pd.to_numeric(old["경도"], errors="coerce")
        manual = old[old["위도"].notna() & ~old["SCHUL_NM"].isin(api["SCHUL_NM"])]
        if len(manual):
            print(f"수기 입력 좌표 {len(manual)}곳 보존: {', '.join(manual['SCHUL_NM'])}")
            api = pd.concat([api, manual[api.columns.intersection(manual.columns)]],
                            ignore_index=True)
    except FileNotFoundError:
        pass

    # 같은 캠퍼스의 과정별 학교 보완: 나이스에는 '한동글로벌학교(중)'처럼 과정이
    # 붙은 이름이 따로 있지만 알리미에는 본교 이름만 있는 경우, 본교 좌표를 쓴다
    try:
        neis_names = pd.read_csv(NEIS_FILE, encoding="utf-8-sig")["SCHUL_NM"]
        have = set(api["SCHUL_NM"])
        extra = []
        for nm in neis_names[~neis_names.isin(have)]:
            base = re.sub(r"\((초|중|고)\)$", "", str(nm))
            if base != nm and base in have:
                row = api[api["SCHUL_NM"] == base].iloc[0].copy()
                row["SCHUL_NM"] = nm
                extra.append(row)
        if extra:
            print(f"같은 캠퍼스 과정별 학교 {len(extra)}곳 본교 좌표 적용: "
                  + ", ".join(r["SCHUL_NM"] for r in extra))
            api = pd.concat([api, pd.DataFrame(extra)], ignore_index=True)
    except FileNotFoundError:
        pass

    api = api.sort_values(["학교급", "시군", "SCHUL_NM"])
    api.to_csv(OUT_FILE, index=False, encoding="utf-8-sig")
    print(f"저장 완료: {OUT_FILE} ({len(api)}곳)")
    print(api.groupby("학교급").size().to_string())

    # 보고: 나이스 학교 중 학교급이 특수·기타인 학교가 몇 곳 채워졌는지
    try:
        neis = pd.read_csv(NEIS_FILE, encoding="utf-8-sig")
        target = neis[~neis["SCHUL_KND_SC_NM"].isin(["초등학교", "중학교", "고등학교"])]
        got = target["SCHUL_NM"].isin(api["SCHUL_NM"])
        print(f"\n지도 보정 대상(특수·각종 등) {len(target)}곳 중 {int(got.sum())}곳 좌표 확보")
        if (~got).any():
            print("  아직 좌표 없음:", ", ".join(target.loc[~got, "SCHUL_NM"]))
    except FileNotFoundError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
