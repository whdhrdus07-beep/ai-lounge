#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""☕ AI 전용 휴게실 v1.3 — Ctrl+V 스크린샷(클립보드 이미지) 바로 붙여넣기 E2E 점검 (Playwright headless Chromium).
실제 PNG/JPEG File + DataTransfer 로 paste 이벤트를 시뮬레이션해
① 이미지 붙이기 감지·파일명·미리보기 ② 텍스트 전용 paste 미간섭 ③ 12MB 초과 차단
④ 모바일 390px 레이아웃 ⑤ 콘솔 에러 0건을 확인한다.
실행: LD_LIBRARY_PATH=/workspace/.aptwork/jslibs/usr/lib/x86_64-linux-gnu python3 tools/e2e_v13_paste.py
"""
import os
import sys
import re
import base64
import struct
import zlib
import datetime
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_v12_upload import start_static_server, start_mock_server, MockLounge, SHOTS, MAX_UPLOAD_BYTES, API_KEY

results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), str(detail)))
    print(('PASS ' if ok else 'FAIL ') + name + ((' · ' + str(detail)) if detail != '' else ''))
    sys.stdout.flush()


def make_png(w=160, h=90, seed=0):
    raw = b''
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            r = min(255, 30 + (x * 180 // max(1, w - 1)) + seed * 20)
            g = min(255, 70 + (y * 130 // max(1, h - 1)))
            b = min(255, 140 + ((x + y) % 80))
            row += bytes((r, g, b))
        raw += bytes(row)

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)

    ihdr = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b'')


PASTE_JS = r"""
(args) => {
  const dt = new DataTransfer();
  for (const im of (args.images || [])) {
    const bin = atob(im.b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    dt.items.add(new File([arr], im.name || 'clip.png', { type: im.mime || 'image/png' }));
  }
  for (const f of (args.files || [])) {
    dt.items.add(new File([f.text || ''], f.name, { type: f.mime }));
  }
  if (args.text !== undefined && args.text !== null) dt.setData('text/plain', args.text);
  const target = args.target ? document.querySelector(args.target) : document.body;
  if (args.blur) { try { document.activeElement && document.activeElement.blur(); } catch (e) {} }
  if (!args.blur && target && target.focus) { try { target.focus(); } catch (e) {} }
  let ev = null;
  try { ev = new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt }); } catch (e) {}
  if (!ev || !ev.clipboardData || !ev.clipboardData.items || ev.clipboardData.items.length === 0) {
    ev = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(ev, 'clipboardData', { value: dt });
  }
  const notPrevented = target.dispatchEvent(ev);
  return {
    notPrevented: notPrevented,
    prevented: ev.defaultPrevented,
    target: target ? (target.id || target.tagName) : null,
    flashed: document.getElementById('uploadCard').classList.contains('paste-flash'),
    itemsTypes: Array.from(dt.items).map(it => it.kind + ':' + it.type)
  };
}
"""


def paste(pg, b64=None, mime='image/png', target=None, text=None, images=None, files=None, blur=False):
    args = {'images': images if images is not None else ([{'b64': b64, 'mime': mime}] if b64 is not None else []),
            'text': text, 'files': files or [], 'target': target, 'blur': blur}
    return pg.evaluate(PASTE_JS, args)


def main():
    httpd, port = start_static_server()
    mock = MockLounge()
    mhttpd, mport = start_mock_server(mock)
    URL = 'http://127.0.0.1:%d/index.html' % port
    MOCK_URL = 'http://127.0.0.1:%d/exec' % mport

    png1 = make_png(160, 90, seed=0)
    png2 = make_png(120, 70, seed=1)
    png3 = make_png(90, 50, seed=2)
    b64_1 = base64.b64encode(png1).decode()
    b64_2 = base64.b64encode(png2).decode()
    b64_3 = base64.b64encode(png3).decode()
    name_re = re.compile(r'^screenshot-\d{8}-\d{6}\.(png|jpg|webp|gif)$')

    with sync_playwright() as p:
        b = p.chromium.launch(args=['--no-sandbox'])

        # ═══════════════════ DESKTOP 1280×800 ═══════════════════
        ctx = b.new_context(viewport={'width': 1280, 'height': 800})
        try:
            ctx.grant_permissions(['clipboard-read', 'clipboard-write'], origin='http://127.0.0.1:%d' % port)
        except Exception:
            pass
        pg = ctx.new_page()
        errs = []
        pg.on('console', lambda m: errs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append('pageerror:' + str(e)))
        pg.goto(URL)
        pg.wait_for_timeout(500)

        # 설정 저장 + 04 탭으로 (v1 미배포 상태 먼저)
        mock.mode = 'v1'
        pg.evaluate("""(args) => {
          localStorage.setItem('ail.settings.v1', JSON.stringify({ webAppUrl: args.url, apiKey: args.key }));
          localStorage.setItem('ail.ui.v1', JSON.stringify({ tab: 'handoff' }));
        }""", {'url': MOCK_URL, 'key': API_KEY})
        pg.reload()
        pg.wait_for_timeout(900)

        check('사전: 04 탭 · 업로드 카드 표시', pg.locator('#panel-handoff').is_visible() and pg.locator('#uploadCard').is_visible())
        st = pg.locator('#upStatus').inner_text()
        check('사전: v1 미배포 경고 상태', '아직 배포되지 않았어' in st, st[:60])
        check('드롭존 안내에 Ctrl+V 스크린샷 힌트', 'Ctrl' in pg.locator('#upDrop').inner_text() and '붙여넣기' in pg.locator('#upDrop').inner_text(), pg.locator('#upDrop').inner_text().replace('\n', ' '))

        # ── ① v1(미배포·잠금) 상태에서도 붙여넣기 감지 + 미리보기 + 안내 토스트 ──
        r = paste(pg, b64_1, 'image/png', target='#upDrop')
        pg.wait_for_timeout(350)
        check('① paste 이벤트 가로채기(preventDefault)', r['prevented'] is True and r['notPrevented'] is False, r)
        info = pg.locator('#upFileInfo').inner_text()
        ui = pg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, type: u.file && u.file.type, size: u.file && u.file.size, previewUrl: u.previewUrl }; }")
        check('① 파일명 screenshot-YYYYMMDD-HHmmss.png', bool(name_re.match(ui['name'] or '')) and ui['name'].endswith('.png'), ui['name'])
        check('① File = image/png · 원본 바이트 크기 일치', ui['type'] == 'image/png' and ui['size'] == len(png1), (ui['type'], ui['size'], len(png1)))
        check('① 미리보기 표시: 파일명 · OK · 크기', ui['name'] in info and 'OK ✔' in info and ('%d B' % len(png1) in info or ' KB' in info), info.replace('\n', ' '))
        thumb_ok = pg.evaluate("() => { const im = document.querySelector('#upFileInfo img.up-thumb'); return !!im && im.getAttribute('src').indexOf('blob:') === 0 && im.complete && im.naturalWidth > 0; }")
        check('① 썸네일 미리보기(blob URL, 실제 로드)', thumb_ok and (ui['previewUrl'] or '').startswith('blob:'), ui['previewUrl'][:24])
        toast = pg.locator('#toast').inner_text()
        check('① v1 잠금: 붙여넣음 토스트 + 미리보기만 안내', '스크린샷을 붙였어' in toast and ui['name'] in toast and '미리보기만' in toast, toast)
        check('① v1 잠금: 올리기 버튼 비활성 유지(서버 호출 잠금)', pg.locator('#upSend').is_disabled())
        check('① v1 잠금: 카드 강조 플래시 적용', r['flashed'] is True)

        # ── v2 배포됨으로 전환 ──
        mock.mode = 'v2'
        pg.locator('#syncBtn').click()
        pg.wait_for_timeout(900)
        check('v2 배포: 상태 ok · 붙여둔 파일로 올리기 활성', '업로드 준비 완료' in pg.locator('#upStatus').inner_text() and pg.locator('#upSend').is_enabled(), pg.locator('#upStatus').inner_text()[:50])

        # ── ② 연속 붙여넣기: 메모 입력칸(#upNote)에서 → 최신 이미지로 교체 + 토스트 ──
        first_name = ui['name']
        pg.wait_for_timeout(1150)
        r = paste(pg, b64_2, 'image/png', target='#upNote')
        pg.wait_for_timeout(350)
        ui2 = pg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, size: u.file && u.file.size, previewUrl: u.previewUrl }; }")
        toast = pg.locator('#toast').inner_text()
        check('② 메모 입력칸 안에서도 이미지 paste 감지', r['prevented'] is True, r)
        check('② 단일 파일 UI: 최신 이미지로 교체(이름·크기)', ui2['size'] == len(png2) and ui2['name'] != first_name and bool(name_re.match(ui2['name'])), (first_name, ui2['name']))
        check('② 교체 토스트 안내', '새 스크린샷으로 교체했어' in toast and ui2['name'] in toast and '미리보기만' not in toast, toast)
        check('② 미리보기 1개만 유지(중복 없음)', pg.locator('#upFileInfo img.up-thumb').count() == 1 and pg.locator('#upFileInfo .up-fname').count() == 1)

        # 스크린샷 저장(붙여넣은 스크린샷 미리보기 상태)
        pg.locator('#uploadCard').scroll_into_view_if_needed()
        pg.wait_for_timeout(250)
        shot_path = os.path.join(SHOTS, 'v13-paste-preview.png')
        pg.screenshot(path=shot_path)
        check('스크린샷 v13-paste-preview.png 저장', os.path.exists(shot_path) and os.path.getsize(shot_path) > 5000, os.path.getsize(shot_path) if os.path.exists(shot_path) else 0)

        # ── 붙여넣은 스크린샷 그대로 업로드(기존 v1.2 업로드 로직 재사용) ──
        pg.fill('#upNote', '이 스샷 참고해')
        pg.locator('#upSend').click()
        pg.wait_for_timeout(900)
        ups = [u for u in mock.uploads if u.get('action') == 'upload_file']
        last = ups[-1] if ups else {}
        try:
            sent = base64.b64decode(last.get('base64', ''), validate=True)
        except Exception:
            sent = b''
        check('업로드 요청: 붙여넣은 파일명 · image/png · 메모 · author', last.get('filename') == ui2['name'] and last.get('mimeType') == 'image/png' and last.get('note') == '이 스샷 참고해' and last.get('author') == 'user', {k: last.get(k) for k in ('filename', 'mimeType', 'note')})
        check('업로드 요청: base64 = 원본 PNG 바이트', sent == png2, len(sent))
        item = pg.locator('#upList .up-item').first
        it = item.inner_text()
        check('업로드 목록: 🖼️ 아이콘 · 파일명 · 메모 표시', '🖼️' in it and ui2['name'] in it and '이 스샷 참고해' in it and item.get_attribute('data-upkind') == 'file', it.replace('\n', ' ')[:110])
        check('업로드 후: 미리보기 숨김 · previewUrl 해제 · 입력 초기화', pg.locator('#upFileInfo').is_hidden() and pg.evaluate("() => window.__AIL__.getUploadUi().previewUrl === ''") and pg.input_value('#upNote') == '')

        # ── 한 번의 paste 에 이미지 2장 → 마지막 1장 선택 + 안내 ──
        r = paste(pg, target='#upDrop', images=[{'b64': b64_1, 'mime': 'image/png'}, {'b64': b64_3, 'mime': 'image/png'}])
        pg.wait_for_timeout(300)
        ui3 = pg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, size: u.file && u.file.size }; }")
        toast = pg.locator('#toast').inner_text()
        check('② 여러 장 paste: 마지막 이미지 1장 선택', r['prevented'] is True and ui3['size'] == len(png3), (ui3['size'], len(png3)))
        check('② 여러 장 paste 토스트: "2장 중 마지막 1장"', '2장 중 마지막 1장만' in toast and ui3['name'] in toast, toast)

        # ── 포커스가 다른 입력창에 없을 때(body) 붙여넣기 → 카드 열려 있으면 감지 ──
        pg.wait_for_timeout(1100)
        r = paste(pg, b64_1, 'image/png', blur=True, target='body')
        pg.wait_for_timeout(300)
        uib = pg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, size: u.file && u.file.size }; }")
        check('② 다른 입력창 포커스 없음(body) + 카드 열림 → 이미지 paste 감지', r['prevented'] is True and uib['size'] == len(png1) and bool(name_re.match(uib['name'] or '')), uib)

        # ── ③ 텍스트 전용 paste 는 기본 동작 유지 ──
        before_name = uib['name']
        r = paste(pg, target='#upDrop', text='그냥 메모 텍스트')
        pg.wait_for_timeout(200)
        after = pg.evaluate("() => window.__AIL__.getUploadUi().file.name")
        check('③ 드롭존에 텍스트만 paste → preventDefault 안 함 · 파일 유지', r['notPrevented'] is True and r['prevented'] is False and after == before_name, r)

        r = paste(pg, target='#upNote', text='메모 텍스트 입력')
        pg.wait_for_timeout(200)
        after = pg.evaluate("() => window.__AIL__.getUploadUi().file.name")
        check('③ 메모 입력칸에 텍스트만 paste → preventDefault 안 함 · 파일 유지', r['notPrevented'] is True and after == before_name, r)

        # 실제 키보드 Ctrl+V 텍스트 붙여넣기(클립보드 API 가능하면)
        real_ok = True
        try:
            wrote = pg.evaluate("""async () => { try { await navigator.clipboard.writeText('실제 텍스트 붙여넣기'); return true; } catch (e) { return String(e); } }""")
            if wrote is True:
                pg.locator('#upNote').click()
                pg.fill('#upNote', '')
                pg.keyboard.press('Control+V')
                pg.wait_for_timeout(350)
                val = pg.input_value('#upNote')
                after = pg.evaluate("() => window.__AIL__.getUploadUi().file.name")
                check('③ 실제 Ctrl+V 텍스트: 메모 입력칸에 그대로 들어감 · 파일 유지', '실제 텍스트 붙여넣기' in val and after == before_name, repr(val))
            else:
                real_ok = False
                print('SKIP 실제 Ctrl+V 텍스트 테스트 (clipboard API: %s)' % wrote)
        except Exception as e:
            real_ok = False
            print('SKIP 실제 Ctrl+V 텍스트 테스트 (%s)' % e)

        # 텍스트 + 이미지 함께(Word·브라우저 복사처럼) → 이미지 첨부 처리
        pg.wait_for_timeout(1100)
        r = paste(pg, b64_2, 'image/png', target='#upNote', text='함께 딸린 텍스트')
        pg.wait_for_timeout(300)
        uim = pg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, size: u.file && u.file.size }; }")
        check('③ 텍스트+이미지 혼합 paste → 이미지 항목 처리(preventDefault)', r['prevented'] is True and uim['size'] == len(png2) and bool(name_re.match(uim['name'] or '')), r)

        # ── 다른 입력창(#commBody) 포커스에서 이미지 paste → 가로채지 않음(기본 유지) ──
        before_name = uim['name']
        pg.locator('#commBody').click()
        r = paste(pg, b64_1, 'image/png', target='#commBody')
        pg.wait_for_timeout(200)
        after = pg.evaluate("() => window.__AIL__.getUploadUi().file.name")
        check('③ 다른 입력창(휴게실 글) 포커스 + 이미지 paste → 미가로채기 · 파일 유지', r['notPrevented'] is True and after == before_name, r)

        # ── 다른 탭(라이브) 활성: 카드 안 보임 → 미가로채기 ──
        pg.locator('.tab[data-tab="live"]').click()
        pg.wait_for_timeout(200)
        r = paste(pg, b64_1, 'image/png', blur=True, target='body')
        pg.wait_for_timeout(200)
        after = pg.evaluate("() => window.__AIL__.getUploadUi().file.name")
        check('③ 카드가 안 보이는 탭(라이브)에서 body paste → 미가로채기', r['notPrevented'] is True and after == before_name, r)
        pg.locator('.tab[data-tab="handoff"]').click()
        pg.wait_for_timeout(200)

        # ── 링크 탭에서 이미지 paste → 파일 탭으로 전환하고 첨부 ──
        pg.locator('#upTabLink').click()
        pg.wait_for_timeout(150)
        pg.wait_for_timeout(1100)
        r = paste(pg, b64_1, 'image/png', target='#upLinkUrl')
        pg.wait_for_timeout(300)
        uil = pg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, size: u.file && u.file.size, tab: u.tab }; }")
        check('② 링크 탭 입력칸에서 이미지 paste → 파일 탭 전환 + 첨부', r['prevented'] is True and uil['tab'] == 'file' and pg.locator('#upPaneFile').is_visible() and uil['size'] == len(png1), uil)

        # ── ④ 12MB 초과 이미지 paste 차단 ──
        big = pg.evaluate("""(n) => {
          const dt = new DataTransfer();
          dt.items.add(new File([new Uint8Array(n)], 'huge.png', { type: 'image/png' }));
          const target = document.getElementById('upDrop');
          let ev = null;
          try { ev = new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt }); } catch (e) {}
          if (!ev || !ev.clipboardData || !ev.clipboardData.items || ev.clipboardData.items.length === 0) {
            ev = new Event('paste', { bubbles: true, cancelable: true });
            Object.defineProperty(ev, 'clipboardData', { value: dt });
          }
          const notPrevented = target.dispatchEvent(ev);
          return { prevented: ev.defaultPrevented, notPrevented: notPrevented };
        }""", MAX_UPLOAD_BYTES + 1)
        pg.wait_for_timeout(350)
        info = pg.locator('#upFileInfo').inner_text()
        toast = pg.locator('#toast').inner_text()
        check('④ 12MB 초과 paste: 경고 표시 + 12.0 MB', big['prevented'] is True and '12MB 초과 ✖' in info and '12.0 MB' in info, info.replace('\n', ' '))
        check('④ 12MB 초과 paste: 올리기 비활성 + 토스트 경고', pg.locator('#upSend').is_disabled() and '12MB 이하만' in toast, toast)
        check('④ 12MB 초과 paste: 썸네일 미생성(previewUrl 없음)', pg.locator('#upFileInfo img.up-thumb').count() == 0 and pg.evaluate("() => window.__AIL__.getUploadUi().previewUrl === ''"))
        n_up = len([u for u in mock.uploads if u.get('action') == 'upload_file'])
        pg.evaluate("() => { document.getElementById('upSend').click(); }")
        pg.wait_for_timeout(300)
        check('④ 12MB 초과: 업로드 요청 미전송', len([u for u in mock.uploads if u.get('action') == 'upload_file']) == n_up)
        pg.locator('#upClear').click()
        pg.wait_for_timeout(200)
        check('④ 빼기 → 미리보기 숨김', pg.locator('#upFileInfo').is_hidden())

        # ── MIME 별 확장자 매핑 (png/jpg/webp/gif) ──
        names = pg.evaluate("""() => {
          const d = new Date(2026, 11, 29, 9, 5, 7);
          return {
            png: window.__AIL__.screenshotName('image/png', d),
            jpg: window.__AIL__.screenshotName('image/jpeg', d),
            webp: window.__AIL__.screenshotName('image/webp', d),
            gif: window.__AIL__.screenshotName('image/gif', d),
            bmp: window.__AIL__.screenshotName('image/bmp', d)
          };
        }""")
        check('파일명 형식: screenshot-20261229-090507.{png,jpg,webp,gif}', names['png'] == 'screenshot-20261229-090507.png' and names['jpg'] == 'screenshot-20261229-090507.jpg' and names['webp'] == 'screenshot-20261229-090507.webp' and names['gif'] == 'screenshot-20261229-090507.gif', names)
        check('기타 image MIME → png fallback', names['bmp'].endswith('.png'), names['bmp'])
        r = paste(pg, base64.b64encode(b'\xff\xd8\xff\xe0' + b'0' * 40).decode(), 'image/jpeg', target='#upDrop')
        pg.wait_for_timeout(300)
        uj = pg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, type: u.file && u.file.type }; }")
        check('image/jpeg paste → .jpg 확장자 · mime 유지', r['prevented'] is True and (uj['name'] or '').endswith('.jpg') and uj['type'] == 'image/jpeg', uj)
        pg.locator('#upClear').click()
        pg.wait_for_timeout(150)

        # ── 이미지 아닌 파일 paste → 미가로채기 ──
        r = paste(pg, target='#upDrop', files=[{'name': 'note.txt', 'mime': 'text/plain', 'text': 'plain file'}])
        pg.wait_for_timeout(200)
        check('이미지 아닌 파일 paste → 미가로채기(파일 선택 없음)', r['notPrevented'] is True and pg.evaluate("() => window.__AIL__.getUploadUi().file === null"), r)

        check('데스크톱: 콘솔/페이지 에러 0', len(errs) == 0, errs[:5])
        ctx.close()

        # ═══════════════════ MOBILE 390×844 ═══════════════════
        mock.mode = 'v2'
        mctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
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

        check('모바일: 04 탭 · 업로드 카드 · 준비 완료', mpg.locator('#panel-handoff').is_visible() and mpg.locator('#uploadCard').is_visible() and '업로드 준비 완료' in mpg.locator('#upStatus').inner_text(), mpg.locator('#upStatus').inner_text()[:40])

        r = paste(mpg, b64_1, 'image/png', target='#upDrop')
        mpg.wait_for_timeout(400)
        ui_m = mpg.evaluate("() => { const u = window.__AIL__.getUploadUi(); return { name: u.file && u.file.name, size: u.file && u.file.size }; }")
        info_m = mpg.locator('#upFileInfo').inner_text()
        check('모바일: 이미지 paste 감지 · 파일명 · 미리보기', r['prevented'] is True and bool(name_re.match(ui_m['name'] or '')) and ui_m['size'] == len(png1) and ui_m['name'] in info_m and 'OK ✔' in info_m, info_m.replace('\n', ' '))
        check('모바일: 썸네일 로드', mpg.evaluate("() => { const im = document.querySelector('#upFileInfo img.up-thumb'); return !!im && im.complete && im.naturalWidth > 0; }"))
        sw = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        box = mpg.evaluate("() => { const r = document.getElementById('upFileInfo').getBoundingClientRect(); return { left: r.left, right: r.right, iw: window.innerWidth }; }")
        check('모바일 390px: 가로 스크롤 없음 · 미리보기 박스가 화면 안', sw['sw'] <= sw['iw'] + 1 and box['right'] <= box['iw'] + 1 and box['left'] >= 0, (sw, box))

        mpg.locator('#uploadCard').scroll_into_view_if_needed()
        mpg.wait_for_timeout(200)
        mshot = os.path.join(SHOTS, 'v13-paste-mobile.png')
        mpg.screenshot(path=mshot)
        check('스크린샷 v13-paste-mobile.png 저장', os.path.exists(mshot) and os.path.getsize(mshot) > 5000, os.path.getsize(mshot) if os.path.exists(mshot) else 0)

        mpg.locator('#upSend').click()
        mpg.wait_for_timeout(900)
        ups = [u for u in mock.uploads if u.get('action') == 'upload_file']
        check('모바일: 붙여넣은 스크린샷 업로드 성공(요청 filename 일치)', bool(ups) and ups[-1].get('filename') == ui_m['name'] and ups[-1].get('mimeType') == 'image/png', ups[-1].get('filename') if ups else None)
        t = mpg.locator('#upList .up-item').first.inner_text()
        check('모바일: 업로드 목록 항목 표시', ui_m['name'] in t and '🖼️' in t, t.replace('\n', ' ')[:100])
        sw2 = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('모바일 390px: 항목 추가 후에도 가로 스크롤 없음', sw2['sw'] <= sw2['iw'] + 1, sw2)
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
