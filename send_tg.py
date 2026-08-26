"""
텔레그램 전송기 (self-contained, 의존성 없음)
================================================================
Claude가 작성한 메시지 파일을 텔레그램 채널로 전송.
- 토큰/채널: 환경변수 TELEGRAM_BOT_TOKEN, TELEGRAM_XTRACK_CHAT_ID
- 인증서: 클라우드 TLS 가로채기 프록시 우회 (검증 비활성 컨텍스트)
- 4096자 초과 시 빈 줄(\n\n) 경계로 분할 전송
- parse_mode=HTML, disable_web_page_preview=true

사용:
    python send_tg.py message.txt
"""
import json
import os
import ssl
import sys
import urllib.parse
import urllib.request

MAX = 4000  # 4096 여유


def normalize_chat_id(raw: str) -> str:
    """t.me/X 또는 @X → @X. -100... 숫자면 그대로."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if raw.lstrip("-").isdigit():
        return raw  # 숫자 채널 ID
    if "t.me/" in raw:
        raw = raw.split("t.me/")[-1]
    raw = raw.lstrip("@").strip("/")
    return "@" + raw


def _pack(blocks: list) -> list:
    """블록 리스트를 MAX 안에서 \n\n 로 이어붙여 청크로 묶는다."""
    chunks, cur = [], ""
    for b in blocks:
        add = (("\n\n" if cur else "") + b)
        if len(cur) + len(add) > MAX and cur:
            chunks.append(cur)
            cur = b
        else:
            cur += add
    if cur:
        chunks.append(cur)
    return chunks


def split_blocks(text: str) -> list:
    """항목(<b> 로 시작) 경계 우선 분할.

    항목 본문에 빈 줄이 들어 있어도 <blockquote> 같은 태그가 잘리지 않도록
    '\n\n<b>' 앞에서만 끊는다. 항목 하나가 MAX 를 넘을 때만 그 항목 내부를
    다시 빈 줄로 쪼갠다(그 경우에만 태그가 잘릴 수 있음).
    """
    items, cur = [], []
    for line in text.split("\n"):
        if line.startswith("<b>") and cur and "".join(cur).strip():
            items.append("\n".join(cur).strip())
            cur = [line]
        else:
            cur.append(line)
    if cur and "\n".join(cur).strip():
        items.append("\n".join(cur).strip())

    out = []
    for it in items:
        if len(it) <= MAX:
            out.append(it)
            continue
        for part in _pack(it.split("\n\n")):
            # 빈 줄조차 없는 초장문 항목은 최후 수단으로 길이로 자른다.
            while len(part) > MAX:
                out.append(part[:MAX])
                part = part[MAX:]
            if part:
                out.append(part)
    return out


def split_message(text: str) -> list:
    """4096자 제한 고려, 항목 경계 우선으로 청크 분할."""
    return _pack(split_blocks(text))


def send_chunk(token: str, chat_id: str, text: str, ctx) -> tuple:
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    req = urllib.request.Request(url, data=data)
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            body = r.read().decode()
            ok = json.loads(body).get("ok", False)
            return ok, body[:200]
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode()[:200]}"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:200]}"


def main():
    msg_path = sys.argv[1] if len(sys.argv) > 1 else "message.txt"
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = normalize_chat_id(os.environ.get("TELEGRAM_XTRACK_CHAT_ID", ""))

    if not token:
        print("ERROR: TELEGRAM_BOT_TOKEN 없음")
        sys.exit(2)
    if not chat_id:
        print("채널 미설정(TELEGRAM_XTRACK_CHAT_ID 비어있음) → 전송 생략")
        sys.exit(0)

    with open(msg_path, encoding="utf-8") as f:
        text = f.read().strip()
    if not text:
        print("메시지 비어있음 → 전송 생략")
        sys.exit(0)

    # 프록시 인증서 우회용 비검증 SSL 컨텍스트
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    chunks = split_message(text)
    print(f"채널 {chat_id} 로 {len(chunks)}개 청크 전송...")
    ok_all = True
    for i, ch in enumerate(chunks, 1):
        ok, info = send_chunk(token, chat_id, ch, ctx)
        print(f"  청크 {i}/{len(chunks)}: {'OK' if ok else 'FAIL ' + info}")
        if not ok:
            ok_all = False
    print("전송 완료" if ok_all else "일부 전송 실패")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
