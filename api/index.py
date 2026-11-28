# -*- coding: utf-8 -*-
import base64
import hashlib
import json
import os
import random
import re
import sys
import time

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# 기존 data.py 및 추출된 데이터, 매핑 딕셔너리 임포트
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data import RADIO_DATA  # noqa: E402
from api.advice_data import ADVICE_DATA  # noqa: E402
from api.youtube_mapping import YOUTUBE_MAP  # noqa: E402

app = FastAPI(title="오늘따라 신승태 라디오 아카이브 API")

class VercelPathMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.startswith("/api/index.py"):
                scope["path"] = path.replace("/api/index.py", "/api", 1)
        await self.app(scope, receive, send)

app.add_middleware(VercelPathMiddleware)

# 교차 출처 리소스 공유(CORS) 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def redirect_to_index():
    """루트 경로 접속 시 /index.html 정적 파일로 리다이렉트합니다."""
    return RedirectResponse(url="/index.html")

def format_clean_title(title_str: str, episode_num: int) -> str:
    """사용자에게 보여줄 정돈된 타이틀로 포맷합니다."""
    # 예: '오늘따라 신승태 001.txt' -> '오늘따라 신승태 1회'
    if episode_num > 0:
        return f"오늘따라 신승태 {episode_num}회"
    return title_str.replace(".txt", "")

@app.get("/api/search")
async def search_episodes(
    q: str = Query(None, description="검색할 키워드"),
    window: int = Query(300, description="중복 제거 시간 윈도우(초 단위, 기본값 5분, 0 입력 시 전체 출력)")
):
    """
    라디오 스크립트 검색 엔진 API
    키워드(q)를 받아 매칭되는 에피소드 및 정확한 타임라인 목록을 반환합니다.
    동일 에피소드 내에서 인접한 시간(window 초 이하)에 중복 검출될 경우 첫 멘트 시점만 남겨두고 배제합니다.
    """
    if not q or not q.strip():
        raise HTTPException(
            status_code=400, 
            detail="검색어(q)를 입력해주세요."
        )
        
    query = q.strip().lower()
    search_results = []
    
    # [수동 명장면 핀포인트 매핑 검색 분기]
    if query.startswith("static:"):
        # 형식 예: q=static:1-4047-스카이라운지,7-2031-로라,14-775-여장,125-512-고무신
        static_items = query.replace("static:", "").split(",")
        for item_str in static_items:
            parts = item_str.split("-")
            if len(parts) >= 2:
                try:
                    target_ep = int(parts[0])
                    target_time = int(parts[1])
                    highlight_word = parts[2] if len(parts) > 2 else ""
                except ValueError:
                    continue
                
                # RADIO_DATA에서 해당 에피소드 및 타임라인 탐색
                for episode in RADIO_DATA:
                    ep_num = episode.get("episode", 0)
                    if ep_num == target_ep:
                        timeline = episode.get("timeline", [])
                        title = episode.get("title", "")
                        date_str = episode.get("date", "")
                        video_id = YOUTUBE_MAP.get(ep_num, f"YOUTUBE_ID_OF_EPISODE_{ep_num:03d}")
                        clean_title = format_clean_title(title, ep_num)
                        
                        # 5초 내외의 타임라인 오차 허용으로 정확한 초 검색
                        for idx, time_item in enumerate(timeline):
                            time_sec = time_item.get("time", 0)
                            if abs(time_sec - target_time) <= 5:
                                prev_text = timeline[idx - 1].get("text", "") if idx > 0 else ""
                                next_text = timeline[idx + 1].get("text", "") if idx < len(timeline) - 1 else ""
                                combined_text = f"{prev_text} {time_item.get('text', '')} {next_text}".strip()
                                
                                # 예외 규칙: 128회 4311초 봉피양 대목의 경우 특정 어구 기준으로 앞뒤를 적절히 잘라냄
                                if ep_num == 128 and abs(time_sec - 4311) <= 5 and highlight_word == "봉피양":
                                    # 앞부분 사담 절단 후 말줄임표 붙임
                                    start_phrase = "평양냉면 먹을 거면은"
                                    idx_start = combined_text.find(start_phrase)
                                    if idx_start != -1:
                                        combined_text = "..." + combined_text[idx_start:]
                                    
                                    # 뒷부분 절단 후 말줄임표 붙임
                                    cut_phrase = "그 완전 평양 냉면을 좋아하는 사람들 사이에서는"
                                    idx_phrase = combined_text.find(cut_phrase)
                                    if idx_phrase != -1:
                                        combined_text = combined_text[:idx_phrase + len(cut_phrase)] + "..."
                                
                                search_results.append({
                                    "episode": ep_num,
                                    "video_id": video_id,
                                    "title": clean_title,
                                    "date": date_str,
                                    "time": time_sec,
                                    "text": combined_text,
                                    "keywords": [highlight_word] if highlight_word else []
                                })
                                break
        return search_results
    
    for episode in RADIO_DATA:
        title = episode.get("title", "")
        keywords = episode.get("keywords", [])
        timeline = episode.get("timeline", [])
        date_str = episode.get("date", "")
        ep_num = episode.get("episode", 0) # 새로 추가된 명시적인 회차 번호 사용
        
        video_id = YOUTUBE_MAP.get(ep_num, f"YOUTUBE_ID_OF_EPISODE_{ep_num:03d}")
        clean_title = format_clean_title(title, ep_num)
        
        # 같은 에피소드 내에서 직전에 매치된 타임라인 시간
        last_match_time = None
        
        # 대사 본문에서 정밀 매칭이 이루어지는 타임라인만 콕 집어 출력합니다.
        for i, item in enumerate(timeline):
            text = item.get("text", "")
            time_sec = item.get("time", 0)
            
            # 쉼표(,) 구분자를 기준으로 다중 검색어(OR 검색)를 처리합니다.
            sub_queries = [word.strip() for word in query.split(",") if word.strip()]
            if not sub_queries:
                continue
                
            text_match = False
            for sub_q in sub_queries:
                match_sub = sub_q in text.lower()
                
                # [버그 해결]: '장구' 검색 시 '승승장구' 또는 '승승 장구' 노이즈 멘트 필터 차단
                if match_sub and sub_q == "장구":
                    clean_text = text.lower().replace(" ", "")
                    if "승승장구" in clean_text:
                        match_sub = False
                
                if match_sub:
                    text_match = True
                    break # 하나라도 일치하면 매칭 성공
            
            if text_match:
                # 윈도우 기능이 활성화(window > 0)되어 있고, 직전 매칭 시간과의 간격이 윈도우 이하인 경우 중복 대화로 간주해 스킵
                if window > 0 and last_match_time is not None and (time_sec - last_match_time) <= window:
                    continue
                
                # 3단 샌드위치 텍스트 바인딩 (이전 멘트와 다음 멘트 결합)
                prev_text = timeline[i - 1].get("text", "") if i > 0 else ""
                next_text = timeline[i + 1].get("text", "") if i < len(timeline) - 1 else ""
                combined_text = f"{prev_text} {text} {next_text}".strip()
                
                search_results.append({
                    "episode": ep_num,
                    "video_id": video_id,
                    "title": clean_title,
                    "date": date_str,
                    "time": time_sec,
                    "text": combined_text,
                    "keywords": keywords
                })
                # 마지막 매치 시점 업데이트
                last_match_time = time_sec
                
    # 100건 잘림 해제 상태는 유지
    return search_results

@app.get("/api/advice")
async def get_random_advice():
    """
    '오늘 하루 마도사의 조언' API
    엄선된 촌철살인 조언 멘트와 매핑된 실제/가상 유튜브 영상 ID를 무작위로 반환합니다.
    """
    if not ADVICE_DATA:
        raise HTTPException(
            status_code=500,
            detail="조언 데이터가 구축되지 않았습니다."
        )
        
    advice = random.choice(ADVICE_DATA)
    ep_num = advice.get("episode", 0)
    
    # youtube_mapping 파일의 맵을 거쳐 실시간 연동
    video_id = YOUTUBE_MAP.get(ep_num, advice.get("video_id"))
    
    return {
        "id": advice.get("id"),
        "episode": ep_num,
        "video_id": video_id,
        "text": advice.get("text")
    }


def _parse_asn1_der(data: bytes, offset: int = 0):
    """ASN.1 DER 바이너리에서 태그, 값, 다음 오프셋을 순수 파이썬으로 파싱합니다."""
    tag = data[offset]
    offset += 1
    length = data[offset]
    offset += 1
    if length & 0x80:
        num_bytes = length & 0x7F
        length = int.from_bytes(data[offset:offset + num_bytes], "big")
        offset += num_bytes
    value = data[offset:offset + length]
    return tag, value, offset + length


def _extract_rsa_n_d_from_pem(pem_str: str):
    """PKCS#8 또는 PKCS#1 PEM 개인키에서 RSA 모듈러스(n)와 개인지수(d)를 추출합니다."""
    lines = [line.strip() for line in pem_str.strip().splitlines() if not line.strip().startswith("-----")]
    der = base64.b64decode("".join(lines))

    tag, seq_bytes, _ = _parse_asn1_der(der, 0)
    if tag != 0x30:
        raise ValueError("유효하지 않은 PEM ASN.1 구조입니다.")

    # 첫 번째 요소(version) 파싱 후 다음 요소 확인
    _, _, pos = _parse_asn1_der(seq_bytes, 0)
    next_tag, next_val, pos = _parse_asn1_der(seq_bytes, pos)

    if next_tag == 0x30:
        # PKCS#8: version, algorithmIdentifier(SEQUENCE), privateKey(OCTET STRING)
        oct_tag, pkcs1_der, _ = _parse_asn1_der(seq_bytes, pos)
        if oct_tag != 0x04:
            raise ValueError("PKCS#8 privateKey OCTET STRING을 찾을 수 없습니다.")
        _, rsa_seq, _ = _parse_asn1_der(pkcs1_der, 0)
    else:
        # PKCS#1: 이미 RSAPrivateKey SEQUENCE 내부
        rsa_seq = seq_bytes

    # RSAPrivateKey: version(0), n(1), e(2), d(3)
    p = 0
    integers = []
    for _ in range(4):
        t, v, p = _parse_asn1_der(rsa_seq, p)
        if t != 0x02:
            raise ValueError("RSA 개인키 INTEGER 필드가 아닙니다.")
        integers.append(int.from_bytes(v, "big"))

    return integers[1], integers[3]


def _create_google_jwt(client_email: str, private_key_pem: str, scope: str) -> str:
    """외부 C 확장 없이 순수 파이썬으로 Google OAuth2 서비스 계정용 RS256 JWT를 생성합니다."""
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    payload = {
        "iss": client_email,
        "scope": scope,
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }

    def b64url(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")

    signing_input = f"{b64url(json.dumps(header).encode())}.{b64url(json.dumps(payload).encode())}"
    digest = hashlib.sha256(signing_input.encode("ascii")).digest()

    # SHA-256 ASN.1 DigestInfo prefix
    digest_info = bytes.fromhex("3031300d060960864801650304020105000420") + digest
    n, d = _extract_rsa_n_d_from_pem(private_key_pem)
    k = (n.bit_length() + 7) // 8

    pad_len = k - len(digest_info) - 3
    em = b"\x00\x01" + (b"\xff" * pad_len) + b"\x00" + digest_info
    sig_int = pow(int.from_bytes(em, "big"), d, n)
    signature = sig_int.to_bytes(k, "big")

    return f"{signing_input}.{b64url(signature)}"


def _load_ga_credentials():
    """환경변수 GA_CREDENTIALS_JSON 또는 루트의 ga_credentials.json 파일에서 서비스 계정 키를 읽습니다."""
    raw_env = os.environ.get("GA_CREDENTIALS_JSON", "").strip()
    if raw_env:
        try:
            return json.loads(raw_env)
        except Exception:
            try:
                decoded = base64.b64decode(raw_env).decode("utf-8")
                return json.loads(decoded)
            except Exception:
                return None

    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    local_path = os.path.join(root_dir, "ga_credentials.json")
    if os.path.exists(local_path):
        try:
            with open(local_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    # 루트 폴더에 다운로드된 서비스 계정 JSON 파일이 있는 경우 자동 탐색
    for fname in os.listdir(root_dir):
        if fname.endswith(".json") and fname not in ("vercel.json", "keywords.json", "target_words.json", "corrections.json", "embargoes.json", "package.json"):
            fpath = os.path.join(root_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("type") == "service_account":
                    return data
            except Exception:
                continue
    return None


@app.get("/api/stats")
async def get_ga4_stats(key: str = Query(None, description="비밀 통계 페이지 접속 비밀번호")):
    """
    나만의 비밀 통계 대시보드용 GA4 Data API 연동 엔드포인트
    """
    expected_key = os.environ.get("STATS_PASSWORD", "master")
    if not key or key != expected_key:
        raise HTTPException(status_code=401, detail="비밀번호가 일치하지 않습니다.")

    property_id = os.environ.get("GA4_PROPERTY_ID", "566110230")
    creds = _load_ga_credentials()

    if not creds or "client_email" not in creds or "private_key" not in creds:
        return {
            "configured": False,
            "property_id": property_id,
            "measurement_id": "G-BGGZBK2KGN",
            "message": "GA4 서비스 계정 JSON 키가 아직 등록되지 않았습니다. Vercel 환경변수(GA_CREDENTIALS_JSON) 또는 프로젝트 폴더의 ga_credentials.json 파일로 등록해 주세요."
        }

    try:
        jwt_assertion = _create_google_jwt(
            creds["client_email"],
            creds["private_key"],
            "https://www.googleapis.com/auth/analytics.readonly"
        )

        async with httpx.AsyncClient(timeout=15.0) as http_client:
            token_res = await http_client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": jwt_assertion,
                }
            )
            if token_res.status_code != 200:
                return {
                    "configured": False,
                    "property_id": property_id,
                    "measurement_id": "G-BGGZBK2KGN",
                    "message": f"구글 인증 토큰 발급 실패: {token_res.text}"
                }

            access_token = token_res.json().get("access_token")
            headers = {"Authorization": f"Bearer {access_token}"}
            base_url = f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id}"

            # 배치 리포트 (기간별 요약, 최근 14일 일별 추이, 이벤트별 카운트, 인기 검색어)
            batch_res = await http_client.post(
                f"{base_url}:batchRunReports",
                headers=headers,
                json={
                    "requests": [
                        # (0) 기간별 방문자 및 페이지뷰 요약 (오늘, 7일, 30일, 누적)
                        {
                            "dateRanges": [
                                {"name": "today", "startDate": "today", "endDate": "today"},
                                {"name": "7days", "startDate": "7daysAgo", "endDate": "today"},
                                {"name": "30days", "startDate": "28daysAgo", "endDate": "today"},
                                {"name": "total", "startDate": "2024-01-01", "endDate": "today"}
                            ],
                            "metrics": [
                                {"name": "activeUsers"},
                                {"name": "screenPageViews"}
                            ]
                        },
                        # (1) 최근 14일 일별 추이
                        {
                            "dateRanges": [{"startDate": "13daysAgo", "endDate": "today"}],
                            "dimensions": [{"name": "date"}],
                            "metrics": [
                                {"name": "activeUsers"},
                                {"name": "screenPageViews"}
                            ],
                            "orderBys": [{"dimension": {"dimensionName": "date"}, "desc": False}]
                        },
                        # (2) 주요 이벤트 횟수 (검색, 포춘쿠키, 태그 클릭 등)
                        {
                            "dateRanges": [{"startDate": "2024-01-01", "endDate": "today"}],
                            "dimensions": [{"name": "eventName"}],
                            "metrics": [{"name": "eventCount"}]
                        },
                        # (3) 인기 검색어 TOP 15
                        {
                            "dateRanges": [{"startDate": "2024-01-01", "endDate": "today"}],
                            "dimensions": [{"name": "searchTerm"}],
                            "metrics": [{"name": "eventCount"}],
                            "orderBys": [{"metric": {"metricName": "eventCount"}, "desc": True}],
                            "limit": 15
                        }
                    ]
                }
            )

            if batch_res.status_code != 200:
                return {
                    "configured": False,
                    "property_id": property_id,
                    "measurement_id": "G-BGGZBK2KGN",
                    "message": f"GA4 리포트 조회 실패 (권한 또는 속성 ID 확인 필요): {batch_res.text}"
                }

            reports = batch_res.json().get("reports", [])

            # (0) 요약 파싱
            summary = {
                "today": {"users": 0, "views": 0},
                "7days": {"users": 0, "views": 0},
                "30days": {"users": 0, "views": 0},
                "total": {"users": 0, "views": 0},
            }
            range_keys = ["today", "7days", "30days", "total"]
            if len(reports) > 0:
                for row in reports[0].get("rows", []):
                    dims = row.get("dimensionValues", [])
                    vals = row.get("metricValues", [])
                    r_key = dims[0]["value"] if dims else "today"
                    if r_key.startswith("date_range_"):
                        idx = int(r_key.replace("date_range_", ""))
                        r_key = range_keys[idx] if idx < len(range_keys) else r_key
                    if r_key in summary:
                        summary[r_key] = {
                            "users": int(vals[0]["value"]) if len(vals) > 0 else 0,
                            "views": int(vals[1]["value"]) if len(vals) > 1 else 0,
                        }

            # (1) 일별 추이 파싱
            daily = []
            if len(reports) > 1:
                for row in reports[1].get("rows", []):
                    raw_d = row["dimensionValues"][0]["value"]  # YYYYMMDD
                    fmt_d = f"{raw_d[4:6]}/{raw_d[6:8]}" if len(raw_d) == 8 else raw_d
                    daily.append({
                        "date": fmt_d,
                        "users": int(row["metricValues"][0]["value"]),
                        "views": int(row["metricValues"][1]["value"]),
                    })

            # (2) 이벤트 횟수 파싱
            events = {}
            if len(reports) > 2:
                for row in reports[2].get("rows", []):
                    ev_name = row["dimensionValues"][0]["value"]
                    ev_cnt = int(row["metricValues"][0]["value"])
                    events[ev_name] = ev_cnt

            # (3) 인기 검색어 파싱
            top_searches = []
            if len(reports) > 3:
                for row in reports[3].get("rows", []):
                    term = row["dimensionValues"][0]["value"].strip()
                    cnt = int(row["metricValues"][0]["value"])
                    if term and term != "(not set)":
                        top_searches.append({"term": term, "count": cnt})

            return {
                "configured": True,
                "property_id": property_id,
                "measurement_id": "G-BGGZBK2KGN",
                "summary": summary,
                "daily": daily,
                "events": {
                    "search": events.get("search", 0),
                    "open_fortune_cookie": events.get("open_fortune_cookie", 0),
                    "select_tag": events.get("select_tag", 0),
                },
                "top_searches": top_searches,
            }

    except Exception as e:
        return {
            "configured": False,
            "property_id": property_id,
            "measurement_id": "G-BGGZBK2KGN",
            "message": f"GA4 데이터 조회 중 오류 발생: {str(e)}"
        }

# 로컬 단독 구동 시 정적 파일(HTML/CSS/JS)을 함께 서빙하기 위한 정적 파일 마운트
# Vercel 환경이 아니거나, 실제 static_dir이 존재하는 경우에만 마운트합니다.
static_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public")
if not os.environ.get("VERCEL") and os.path.exists(static_dir) and os.path.isdir(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="public")

