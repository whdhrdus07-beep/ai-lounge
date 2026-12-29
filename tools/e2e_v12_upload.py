#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""☕ AI 전용 휴게실 v1.2 — 경환 님 메모 · 파일 첨부함 E2E 점검 (Playwright headless Chromium).
로컬 정적 서버 + 가짜 Apps Script(lounge-sync v2) HTTP 모의 서버로 업로드·링크 메모·XSS·반응형을 확인한다.
실행: LD_LIBRARY_PATH=/workspace/.aptwork/jslibs/usr/lib/x86_64-linux-gnu python3 tools/e2e_v12_upload.py
"""
import os
import sys
import json
import base64
import datetime
import threading
import functools
import http.server
import socketserver
import urllib.parse
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.abspath(os.path.join(ROOT, '..', '..', 'downloads', 'ai-lounge'))
os.makedirs(SHOTS, exist_ok=True)

API_KEY = 'k-v12'
MAX_UPLOAD_BYTES = 12 * 1024 * 1024

results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), str(detail)))
    print(('PASS ' if ok else 'FAIL ') + name + ((' · ' + str(detail)) if detail != '' else ''))
    sys.stdout.flush()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def start_static_server():
    handler = functools.partial(Quiet, directory=ROOT)
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


# ───────────────── 가짜 Apps Script (lounge-sync v2) ─────────────────

def sanitize_filename(raw):
    s = str(raw or '').replace('\\', '/').split('/')[-1]
    for ch in '<>:"|?*':
        s = s.replace(ch, '')
    s = ''.join(c for c in s if ord(c) >= 32 and ord(c) != 127)
    s = ' '.join(s.split()).strip().lstrip('.')
    if len(s) > 120:
        dot = s.rfind('.')
        ext = s[dot:] if 0 < dot and len(s) - dot <= 12 else ''
        s = s[:120 - len(ext)] + ext
    return s.strip()


def clean_text(v, maxlen):
    s = str(v if v is not None else '')
    s = ''.join(c for c in s if ord(c) >= 32 and ord(c) != 127)
    s = s.replace('<', '').replace('>', '')
    s = ' '.join(s.split()).strip()
    if s[:1] in ('=', '+', '-', '@'):
        s = "'" + s
    return s[:maxlen] if maxlen else s


def host_of(url):
    try:
        u = urllib.parse.urlparse(url)
        h = (u.hostname or '').lower()
        return h[4:] if h.startswith('www.') else h
    except Exception:
        return ''


class MockLounge:
    def __init__(self):
        self.lock = threading.Lock()
        self.mode = 'v2'  # v1 | v2-nofolder | v2
        roster = json.load(open(os.path.join(ROOT, 'data', 'roster.json'), encoding='utf-8'))
        status = json.load(open(os.path.join(ROOT, 'data', 'status.json'), encoding='utf-8'))
        self.roster = roster
        self.status = status
        self.memos = [dict(m, kind=m.get('kind', '')) for m in status.get('memos', [])]
        self.uploads = []
        self.next_file = 0
        self.next_memo = 0
        self.pings = 0

    def now_iso(self):
        kst = datetime.timezone(datetime.timedelta(hours=9))
        return datetime.datetime.now(kst).isoformat(timespec='seconds')

    def ping(self):
        with self.lock:
            self.pings += 1
            if self.mode == 'v1':
                return {'ok': True, 'time': self.now_iso(), 'service': 'ai-lounge'}
            return {'ok': True, 'time': self.now_iso(), 'service': 'ai-lounge', 'version': 2, 'uploadReady': self.mode == 'v2'}

    def state(self, api_key):
        if api_key != API_KEY:
            return {'ok': False, 'error': 'API_KEY가 필요합니다. (apiKey 파라미터)'}
        with self.lock:
            return {
                'ok': True, 'version': 2, 'uploadReady': self.mode == 'v2',
                'mode': self.roster.get('mode', ''), 'shiftMode': self.status.get('shiftMode', ''),
                'shiftNote': self.status.get('shiftNote', ''), 'updatedAt': self.now_iso(),
                'zones': self.roster.get('zones', []), 'agents': self.roster.get('agents', []),
                'checklist': self.status.get('checklist', []), 'seenUrls': self.status.get('seenUrls', []),
                'handoffs': self.status.get('handoffs', []), 'memos': list(self.memos),
                'community': self.status.get('community', [])
            }

    def post(self, body):
        with self.lock:
            self.uploads.append(body)
            if body.get('apiKey') != API_KEY:
                return {'ok': False, 'error': 'API_KEY가 필요합니다. (apiKey)'}
            action = body.get('action')
            if action == 'upload_file':
                if self.mode == 'v1':
                    return {'ok': False, 'error': '알 수 없는 action: upload_file'}
                if self.mode == 'v2-nofolder':
                    return {'ok': False, 'error': '업로드함이 아직 설정되지 않았습니다. 스크립트 속성 UPLOAD_FOLDER_ID 를 추가해 주세요.'}
                fn = sanitize_filename(body.get('filename'))
                if not fn:
                    return {'ok': False, 'error': 'filename 이 필요합니다.'}
                b64 = str(body.get('base64') or '').replace(' ', '')
                try:
                    data = base64.b64decode(b64, validate=True)
                except Exception:
                    return {'ok': False, 'error': 'base64 형식이 올바르지 않습니다.'}
                if len(data) == 0:
                    return {'ok': False, 'error': '빈 파일은 올릴 수 없습니다.'}
                if len(data) > MAX_UPLOAD_BYTES:
                    return {'ok': False, 'error': '파일이 너무 큽니다. 12MB 이하만 올릴 수 있어요.'}
                self.next_file += 1
                self.next_memo += 1
                fid = 'file_mock_%d' % self.next_file
                mid = 'm_mock_%d' % self.next_memo
                mime = str(body.get('mimeType') or 'application/octet-stream').lower()
                note = clean_text(body.get('note'), 500)
                memo = {
                    'id': mid, 'author': clean_text(body.get('author') or 'user', 24) or 'user',
                    'text': note or ('📎 ' + fn), 'createdAt': self.now_iso(), 'kind': 'user_upload',
                    'fileName': fn, 'fileSize': len(data),
                    'fileUrl': 'https://drive.google.com/file/d/%s/view' % fid, 'fileId': fid,
                    'mimeType': mime, 'linkUrl': '', 'label': ''
                }
                self.memos.append(memo)
                return {'ok': True, 'fileId': fid, 'fileName': fn, 'bytes': len(data),
                        'url': memo['fileUrl'], 'memoId': mid, 'memo': memo}
            if action == 'addLinkMemo':
                if self.mode == 'v1':
                    return {'ok': False, 'error': '알 수 없는 action: addLinkMemo'}
                url = str(body.get('linkUrl') or '').strip()
                if not url.lower().startswith('https://') or any(c in url for c in ' "<>\''):
                    return {'ok': False, 'error': 'https:// 로 시작하는 링크만 남길 수 있습니다.'}
                self.next_memo += 1
                mid = 'm_mock_%d' % self.next_memo
                label = clean_text(body.get('label'), 80) or host_of(url)
                memo = {
                    'id': mid, 'author': clean_text(body.get('author') or 'user', 24) or 'user',
                    'text': clean_text(body.get('note'), 500), 'createdAt': self.now_iso(), 'kind': 'link',
                    'fileName': '', 'fileSize': 0, 'fileUrl': '', 'fileId': '', 'mimeType': '',
                    'linkUrl': url, 'label': label
                }
                self.memos.append(memo)
                return {'ok': True, 'memo': memo, 'memoId': mid}
            return {'ok': True}


def start_mock_server(mock):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _cors(self):
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')

        def _json(self, obj, status=200):
            data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self._cors()
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            action = (q.get('action') or ['state'])[0]
            if action == 'ping':
                return self._json(mock.ping())
            if action == 'state':
                return self._json(mock.state((q.get('apiKey') or [''])[0]))
            return self._json({'ok': False, 'error': '알 수 없는 action: ' + action})

        def do_POST(self):
            length = int(self.headers.get('Content-Length') or 0)
            raw = self.rfile.read(length).decode('utf-8') if length else '{}'
            try:
                body = json.loads(raw)
            except Exception:
                return self._json({'ok': False, 'error': '요청 본문이 올바른 JSON이 아닙니다.'})
            return self._json(mock.post(body))

    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', 0), Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


def no_xss(pg):
    return pg.evaluate("() => window.__xss === undefined") and pg.locator('#upList img, #upList script').count() == 0


def main():
    httpd, port = start_static_server()
    mock = MockLounge()
    mhttpd, mport = start_mock_server(mock)
    URL = 'http://127.0.0.1:%d/index.html' % port
    MOCK_URL = 'http://127.0.0.1:%d/exec' % mport

    with sync_playwright() as p:
        b = p.chromium.launch(args=['--no-sandbox'])

        # ═══════════════════ DESKTOP 1280×800 ═══════════════════
        ctx = b.new_context(viewport={'width': 1280, 'height': 800})
        ctx.route('https://www.dropbox.com/**', lambda r: r.fulfill(status=200, content_type='text/html', body='<html><body>dropbox mock</body></html>'))
        ctx.route('https://drive.google.com/**', lambda r: r.fulfill(status=200, content_type='text/html', body='<html><body>drive mock</body></html>'))
        pg = ctx.new_page()
        errs = []
        pg.on('console', lambda m: errs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append('pageerror:' + str(e)))
        pg.goto(URL)
        pg.wait_for_timeout(700)

        # ── 기존 화면 무회귀 ──
        check('타이틀', 'AI 전용 휴게실' in pg.title(), pg.title())
        check('탭 5개', pg.locator('.tab').count() == 5, pg.locator('.tab').count())
        check('존 5개 · 에이전트 8명', pg.locator('.zone').count() == 5 and pg.locator('.agent').count() == 8, (pg.locator('.zone').count(), pg.locator('.agent').count()))
        hrefs = pg.eval_on_selector_all('.agent .avatar svg use', "els => els.map(e => e.getAttribute('href'))")
        check('아바타 8종 SVG', sorted(hrefs) == sorted(['#av-pickle', '#av-momo', '#av-muse', '#av-instinct', '#av-hark', '#av-bird', '#av-manus', '#av-zipr']), hrefs)
        names = pg.locator('.agent .cursor-name').all_inner_texts()
        check('명명 커서 8개', sorted(names) == sorted(['피클', 'MOMO', 'Muse', 'Instinct', 'Hark', '버드', 'Manus', 'ZiPR']), names)
        check('공용 체크리스트 항목 있음', pg.locator('#chkList .chk-item').count() >= 9, pg.locator('#chkList .chk-item').count())
        check('START_HERE raw 주소 표시', 'START_HERE.md' in pg.locator('#rawStartHere').inner_text())

        # ── 04 인계함 · 메모: 업로드 카드 ──
        pg.locator('.tab[data-tab="handoff"]').click()
        pg.wait_for_timeout(200)
        card = pg.locator('#uploadCard')
        check('업로드 카드가 04 탭 맨 위에 표시', card.is_visible() and '경환 님 메모 · 파일 첨부함' in card.locator('.sec-head h3').inner_text(), card.locator('.sec-head h3').inner_text())
        check('첨부 방식 탭 2개', pg.locator('.up-tab').count() == 2 and '파일 올리기' in pg.locator('#upTabFile').inner_text() and 'Dropbox' in pg.locator('#upTabLink').inner_text())
        check('기본 탭 = 파일 올리기', pg.locator('#upPaneFile').is_visible() and pg.locator('#upPaneLink').is_hidden())
        check('초기: URL 없음 안내', 'Apps Script 주소' in pg.locator('#upStatus').inner_text(), pg.locator('#upStatus').inner_text())
        check('초기: 올리기 비활성', pg.locator('#upSend').is_disabled())
        check('초기: 빈 목록 안내', '아직 올린 파일' in pg.locator('#upList').inner_text(), pg.locator('#upList').inner_text())

        # ── 설정 저장 (가짜 Apps Script 연결) ──
        pg.locator('.tab[data-tab="guide"]').click()
        pg.fill('#setUrl', MOCK_URL)
        pg.fill('#setKey', API_KEY)
        pg.locator('#setSave').click()
        pg.wait_for_timeout(700)

        # v1(미배포) 안내
        mock.mode = 'v1'
        pg.locator('#setTest').click()
        pg.wait_for_timeout(800)
        pg.locator('.tab[data-tab="handoff"]').click()
        pg.wait_for_timeout(200)
        st = pg.locator('#upStatus').inner_text()
        check('v1 미배포: 명확한 안내 문구(warn)', '아직 배포되지 않았어' in st and 'warn' in (pg.locator('#upStatus').get_attribute('class') or ''), st)
        check('v1 미배포: 올리기 비활성 유지', pg.locator('#upSend').is_disabled())

        # v2지만 폴더 미설정 안내
        mock.mode = 'v2-nofolder'
        pg.locator('#syncBtn').click()
        pg.wait_for_timeout(900)
        st = pg.locator('#upStatus').inner_text()
        check('v2 폴더 미설정 안내', 'UPLOAD_FOLDER_ID' in st, st)

        # v2 정상
        mock.mode = 'v2'
        pg.locator('#syncBtn').click()
        pg.wait_for_timeout(900)
        st = pg.locator('#upStatus').inner_text()
        check('v2 배포됨: 업로드 준비 완료 안내(ok)', '업로드 준비 완료' in st and 'ok' in (pg.locator('#upStatus').get_attribute('class') or ''), st)

        # ── 파일 업로드 (정상) ──
        payload = b'hello ai lounge v1.2 upload test'
        pg.set_input_files('#upFile', files=[{'name': '리뷰_초안.txt', 'mimeType': 'text/plain', 'buffer': payload}])
        pg.wait_for_timeout(250)
        info = pg.locator('#upFileInfo').inner_text()
        check('파일 선택: 이름·크기·OK 표시', '리뷰_초안.txt' in info and 'OK ✔' in info and '32 B' in info, info.replace('\n', ' '))
        check('파일 선택: 올리기 활성', pg.locator('#upSend').is_enabled())
        pg.fill('#upNote', '이 자료로 리뷰 초안 부탁해')
        pg.locator('#upSend').click()
        pg.wait_for_timeout(900)
        ups = [u for u in mock.uploads if u.get('action') == 'upload_file']
        last = ups[-1] if ups else {}
        check('업로드 요청: action upload_file · filename · mime · note · author · apiKey',
              last.get('filename') == '리뷰_초안.txt' and last.get('mimeType') == 'text/plain' and last.get('note') == '이 자료로 리뷰 초안 부탁해' and last.get('author') == 'user' and last.get('apiKey') == API_KEY,
              {k: last.get(k) for k in ('action', 'filename', 'mimeType', 'note', 'author')})
        try:
            sent = base64.b64decode(last.get('base64', ''), validate=True)
        except Exception:
            sent = b''
        check('업로드 요청: base64 원본과 일치', sent == payload, len(sent))
        item = pg.locator('#upList .up-item').first
        t = item.inner_text()
        check('업로드 항목 표시: 파일 배지·이름·메모·크기·경환 님·열기',
              item.get_attribute('data-upkind') == 'file' and '리뷰_초안.txt' in t and '이 자료로 리뷰 초안 부탁해' in t and '32 B' in t and '경환 님' in t and item.locator('button[data-open-url]').count() == 1,
              t.replace('\n', ' ')[:120])
        check('업로드 항목 열기 URL = 드라이브 링크', item.locator('button[data-open-url]').get_attribute('data-open-url') == 'https://drive.google.com/file/d/file_mock_1/view')
        check('업로드 후 토스트', '📎 파일을 올렸어' in pg.locator('#toast').inner_text(), pg.locator('#toast').inner_text())
        check('업로드 후 입력 초기화', pg.locator('#upFileInfo').is_hidden() and pg.input_value('#upNote') == '')
        check('업로드 메모는 한 줄 보드에 중복 표시되지 않음', '리뷰 초안 부탁해' not in pg.locator('#memoList').inner_text())

        # ── 파일 업로드 (12MB 초과 차단) ──
        big = b'x' * (MAX_UPLOAD_BYTES + 1)
        pg.set_input_files('#upFile', files=[{'name': '너무큰파일.zip', 'mimeType': 'application/zip', 'buffer': big}])
        pg.wait_for_timeout(400)
        info = pg.locator('#upFileInfo').inner_text()
        check('12MB 초과: 파일 정보에 경고', '12MB 초과 ✖' in info and '12.0 MB' in info, info.replace('\n', ' '))
        check('12MB 초과: 올리기 비활성', pg.locator('#upSend').is_disabled())
        check('12MB 초과: 토스트 경고', '12MB 이하만' in pg.locator('#toast').inner_text(), pg.locator('#toast').inner_text())
        before = len([u for u in mock.uploads if u.get('action') == 'upload_file'])
        pg.locator('#upClear').click()
        pg.wait_for_timeout(200)
        check('파일 빼기 → 정보 숨김 · 요청 미전송', pg.locator('#upFileInfo').is_hidden() and len([u for u in mock.uploads if u.get('action') == 'upload_file']) == before)

        # ── 드래그드롭 ──
        pg.evaluate("""() => {
          const drop = document.getElementById('upDrop');
          const dt = new DataTransfer();
          dt.items.add(new File(['drag drop content'], '드래그드롭.txt', { type: 'text/plain' }));
          drop.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt }));
          window.__dropOver = drop.classList.contains('over');
          drop.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
        }""")
        pg.wait_for_timeout(300)
        check('드래그드롭: over 하이라이트 + 파일 선택', pg.evaluate('() => window.__dropOver === true') and '드래그드롭.txt' in pg.locator('#upFileInfo').inner_text() and not pg.locator('#upDrop').evaluate("e => e.classList.contains('over')"), pg.locator('#upFileInfo').inner_text().replace('\n', ' '))
        pg.locator('#upClear').click()
        pg.wait_for_timeout(200)
        check('드래그드롭 파일 빼기', pg.locator('#upFileInfo').is_hidden())

        # ── Dropbox · 외부 링크 탭 ──
        pg.locator('#upTabLink').click()
        pg.wait_for_timeout(150)
        check('링크 탭 전환', pg.locator('#upPaneLink').is_visible() and pg.locator('#upPaneFile').is_hidden())
        n_items = pg.locator('#upList .up-item').count()

        pg.fill('#upLinkUrl', 'http://example.com/not-https')
        pg.locator('#upLinkSend').click()
        pg.wait_for_timeout(250)
        check('http:// 링크 거부', 'https://' in pg.locator('#toast').inner_text() and pg.locator('#upList .up-item').count() == n_items, pg.locator('#toast').inner_text())
        pg.fill('#upLinkUrl', 'javascript:alert(1)')
        pg.locator('#upLinkSend').click()
        pg.wait_for_timeout(250)
        check('javascript: 링크 거부', pg.locator('#upList .up-item').count() == n_items and len([u for u in mock.uploads if u.get('action') == 'addLinkMemo']) == 0)

        pg.fill('#upLinkUrl', 'https://www.dropbox.com/s/demo123/original.zip?dl=0')
        pg.fill('#upLinkLabel', '백룸 원본 영상')
        pg.fill('#upLinkNote', '<img src=x onerror="window.__xss=1">다운로드 만료 1/5')
        with ctx.expect_page() as pop_info:
            pg.locator('#upLinkSend').click()
        pop = pop_info.value
        check('링크 메모 남기기 → 새 창으로 URL 열기', 'dropbox.com/s/demo123/original.zip' in pop.url, pop.url)
        pop.close()
        pg.wait_for_timeout(400)
        lms = [u for u in mock.uploads if u.get('action') == 'addLinkMemo']
        lm = lms[-1] if lms else {}
        check('addLinkMemo 요청 전송(linkUrl·label·note·author·apiKey)',
              lm.get('linkUrl') == 'https://www.dropbox.com/s/demo123/original.zip?dl=0' and lm.get('label') == '백룸 원본 영상' and lm.get('note') == '<img src=x onerror="window.__xss=1">다운로드 만료 1/5' and lm.get('author') == 'user' and lm.get('apiKey') == API_KEY,
              {k: lm.get(k) for k in ('action', 'linkUrl', 'label', 'author')})
        item = pg.locator('#upList .up-item').first
        t = item.inner_text()
        check('링크 메모 항목 표시: 링크 배지·라벨·메모·호스트·열기',
              item.get_attribute('data-upkind') == 'link' and '백룸 원본 영상' in t and '다운로드 만료 1/5' in t and 'dropbox.com' in t and '경환 님' in t and item.locator('button[data-open-url]').count() == 1,
              t.replace('\n', ' ')[:120])
        check('링크 메모 XSS 무력화(주입 없음)', no_xss(pg))
        check('링크 메모 입력 초기화', pg.input_value('#upLinkUrl') == '' and pg.input_value('#upLinkLabel') == '' and pg.input_value('#upLinkNote') == '')

        with ctx.expect_page() as pop2_info:
            item.locator('button[data-open-url]').click()
        pop2 = pop2_info.value
        check('링크 항목 열기 버튼 → 새 창', 'dropbox.com/s/demo123/original.zip' in pop2.url, pop2.url)
        pop2.close()

        item_file = pg.locator('#upList .up-item[data-upkind="file"]').first
        with ctx.expect_page() as pop3_info:
            item_file.locator('button[data-open-url]').click()
        pop3 = pop3_info.value
        check('업로드 항목 열기 버튼 → 드라이브 새 창', 'drive.google.com/file/d/file_mock_1/view' in pop3.url, pop3.url)
        pop3.close()

        # ── XSS: 악성 파일명 ──
        pg.locator('#upTabFile').click()
        pg.wait_for_timeout(120)
        pg.set_input_files('#upFile', files=[{'name': 'a<img src=x onerror=window.__xss=2>.txt', 'mimeType': 'text/plain', 'buffer': b'x'}])
        pg.wait_for_timeout(250)
        check('파일명 HTML 이스케이프(선택 정보)', pg.locator('#upFileInfo img').count() == 0 and '<img' in pg.locator('#upFileInfo').inner_text())
        pg.locator('#upSend').click()
        pg.wait_for_timeout(800)
        t = pg.locator('#upList .up-item').first.inner_text()
        check('파일명 HTML 이스케이프(목록) + 서버 정리 이름', pg.locator('#upList img').count() == 0 and 'a' in t and 'txt' in t and no_xss(pg), t.replace('\n', ' ')[:100])

        # ── 새로고침 후 유지 (가짜 서버 state 기준) ──
        pg.reload()
        pg.wait_for_timeout(1100)
        check('새로고침 후 04 탭·업로드 카드 유지', pg.locator('#panel-handoff').is_visible() and pg.locator('#uploadCard').is_visible())
        check('새로고침 후 업로드·링크 항목 유지', pg.locator('#upList .up-item').count() == 3 and pg.locator('#upList .up-item[data-upkind="link"]').count() == 1, pg.locator('#upList .up-item').count())
        check('새로고침 후 서버 state 왕복: uploadReady 유지', '업로드 준비 완료' in pg.locator('#upStatus').inner_text())

        # ── 데스크톱 스크린샷 ──
        pg.locator('#uploadCard').scroll_into_view_if_needed()
        pg.wait_for_timeout(250)
        pg.screenshot(path=os.path.join(SHOTS, 'v12-upload-desktop.png'))
        check('스크린샷 v12-upload-desktop.png', os.path.exists(os.path.join(SHOTS, 'v12-upload-desktop.png')) and os.path.getsize(os.path.join(SHOTS, 'v12-upload-desktop.png')) > 5000)
        check('데스크톱: 콘솔/페이지 에러 0', len(errs) == 0, errs[:5])
        ctx.close()

        # ═══════════════════ MOBILE 390×844 ═══════════════════
        mctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        mctx.route('https://www.dropbox.com/**', lambda r: r.fulfill(status=200, content_type='text/html', body='<html><body>dropbox mock</body></html>'))
        mctx.route('https://drive.google.com/**', lambda r: r.fulfill(status=200, content_type='text/html', body='<html><body>drive mock</body></html>'))
        mpg = mctx.new_page()
        merrs = []
        mpg.on('console', lambda m: merrs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        mpg.on('pageerror', lambda e: merrs.append('pageerror:' + str(e)))
        mpg.goto(URL)
        mpg.wait_for_timeout(500)
        mpg.evaluate("""(args) => {
          localStorage.setItem('ail.settings.v1', JSON.stringify({ webAppUrl: args.url, apiKey: args.key }));
          localStorage.setItem('ail.ui.v1', JSON.stringify({ tab: 'handoff' }));
        }""", {'url': MOCK_URL, 'key': API_KEY})
        mpg.reload()
        mpg.wait_for_timeout(1200)

        check('모바일: 04 인계함 · 메모 탭 열림', mpg.locator('#panel-handoff').is_visible())
        check('모바일: 업로드 카드 표시 + 준비 완료 안내', mpg.locator('#uploadCard').is_visible() and '업로드 준비 완료' in mpg.locator('#upStatus').inner_text(), mpg.locator('#upStatus').inner_text())
        check('모바일: 기존 항목 3개 표시', mpg.locator('#upList .up-item').count() == 3, mpg.locator('#upList .up-item').count())
        sw = mpg.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth})")
        check('모바일: 가로 스크롤 없음(파일 탭)', sw['sw'] <= sw['iw'] + 1, sw)

        # 모바일에서 파일 업로드
        mpg.set_input_files('#upFile', files=[{'name': '모바일_메모.png', 'mimeType': 'image/png', 'buffer': b'\x89PNG\r\n\x1a\n' + b'0' * 40}])
        mpg.wait_for_timeout(250)
        check('모바일: 파일 선택 정보 표시', '모바일_메모.png' in mpg.locator('#upFileInfo').inner_text() and 'OK ✔' in mpg.locator('#upFileInfo').inner_text())
        mpg.fill('#upNote', '모바일에서 올림')
        mpg.locator('#upSend').click()
        mpg.wait_for_timeout(900)
        t = mpg.locator('#upList .up-item').first.inner_text()
        check('모바일: 업로드 항목 표시(🖼️ 아이콘·이름·메모)', '모바일_메모.png' in t and '모바일에서 올림' in t and '🖼️' in t, t.replace('\n', ' ')[:100])

        # 모바일에서 링크 메모
        mpg.locator('#upTabLink').click()
        mpg.wait_for_timeout(150)
        mpg.fill('#upLinkUrl', 'https://www.dropbox.com/s/mobile1/clip.mp4?dl=0')
        mpg.fill('#upLinkLabel', '모바일 링크')
        mpg.fill('#upLinkNote', '용량 커서 링크로')
        with mctx.expect_page() as mp_info:
            mpg.locator('#upLinkSend').click()
        mp = mp_info.value
        check('모바일: 링크 메모 → 새 창 열림', 'dropbox.com/s/mobile1/clip.mp4' in mp.url, mp.url)
        mp.close()
        mpg.wait_for_timeout(400)
        t = mpg.locator('#upList .up-item').first.inner_text()
        check('모바일: 링크 메모 항목 표시', '모바일 링크' in t and '용량 커서 링크로' in t and mpg.locator('#upList .up-item').count() == 5, t.replace('\n', ' ')[:100])

        sw2 = mpg.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth})")
        check('모바일: 가로 스크롤 없음(항목 추가 후)', sw2['sw'] <= sw2['iw'] + 1, sw2)

        mpg.locator('#uploadCard').scroll_into_view_if_needed()
        mpg.wait_for_timeout(250)
        mpg.screenshot(path=os.path.join(SHOTS, 'v12-upload-mobile.png'))
        check('스크린샷 v12-upload-mobile.png', os.path.exists(os.path.join(SHOTS, 'v12-upload-mobile.png')) and os.path.getsize(os.path.join(SHOTS, 'v12-upload-mobile.png')) > 5000)
        check('모바일: 콘솔/페이지 에러 0', len(merrs) == 0, merrs[:5])
        mctx.close()

        b.close()
    httpd.shutdown()
    mhttpd.shutdown()

    fails = [r for r in results if not r[1]]
    print('\n── 요약: %d PASS / %d FAIL (총 %d)' % (len(results) - len(fails), len(fails), len(results)))
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
