#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""☕ AI 전용 휴게실 v1.5 — 인계함 UX 패치 E2E (Playwright headless Chromium).
① 인계함 완료 버튼 문구: '완료로 표시' (열림 배지 vs 액션 버튼 구분 · 처리됨/되살리기 토글)
② 보관함(#uploadCard) 메모만 써도 안건 등록: v1(미배포)에서도 addMemo로 즉시 등록 · 파일 첨부 시에만 upload_file/v2 가드
③ 브라우저별 마지막 작성자 기억: ail.lastAuthor.v1 · #hfFrom/#memoAuthor/#commAuthor 복원 · #hfTo 제외 · 잘못된 값 fallback
④ 올리기 버튼 컴팩트 · 메모 칸 슬림 · Enter 등록 / Shift+Enter 줄바꿈 / 한글 IME(isComposing·keyCode 229) 방어
⑤ 회귀 가드: AI 8명 로스터·N/8·owner 아바타·START_HERE · 콘솔 에러 0 · 모바일 390 가로 스크롤 0
실행: LD_LIBRARY_PATH=/workspace/.aptwork/jslibs/usr/lib/x86_64-linux-gnu python3 tools/e2e_v16_ux.py
"""
import os
import sys
import json
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_v12_upload import start_static_server, start_mock_server, MockLounge, clean_text, SHOTS, API_KEY

results = []
AGENT_IDS = ['pickle', 'momo', 'muse', 'instinct', 'hark', 'bird', 'manus', 'zipr']
LS_AUTHOR = 'ail.lastAuthor.v1'


def check(name, ok, detail=''):
    results.append((name, bool(ok), str(detail)))
    print(('PASS ' if ok else 'FAIL ') + name + ((' · ' + str(detail)) if detail != '' else ''))
    sys.stdout.flush()


class UxLounge(MockLounge):
    """실제 lounge-sync 처럼 addMemo · addHandoff · toggleHandoff · addCommunity 를 state에 반영하는 모의 서버."""

    def __init__(self):
        super().__init__()
        self.handoffs = [dict(h) for h in self.status.get('handoffs', [])]
        self.community = [dict(c) for c in self.status.get('community', [])]

    def state(self, api_key):
        st = super().state(api_key)
        if st.get('ok'):
            with self.lock:
                st['handoffs'] = [dict(h) for h in self.handoffs]
                st['community'] = [dict(c) for c in self.community]
                st['memos'] = [dict(m) for m in self.memos]
        return st

    def post(self, body):
        action = body.get('action')
        if action in ('addMemo', 'addHandoff', 'toggleHandoff', 'addCommunity'):
            with self.lock:
                self.uploads.append(body)
                if body.get('apiKey') != API_KEY:
                    return {'ok': False, 'error': 'API_KEY가 필요합니다. (apiKey)'}
                now = self.now_iso()
                if action == 'addMemo':
                    text = clean_text(body.get('text'), 500)
                    if not text:
                        return {'ok': False, 'error': 'text 가 필요합니다.'}
                    self.next_memo += 1
                    m = {'id': str(body.get('id') or ('m_ux_%d' % self.next_memo)),
                         'author': clean_text(body.get('author') or 'hwani', 24) or 'hwani',
                         'text': text, 'createdAt': now}
                    self.memos.append(m)
                    return {'ok': True, 'memo': m}
                if action == 'addHandoff':
                    msg = clean_text(body.get('message'), 800)
                    if not msg:
                        return {'ok': False, 'error': 'message 가 필요합니다.'}
                    self.handoffs.append({'id': str(body.get('id') or ''), 'from': str(body.get('from') or 'hwani'),
                                          'to': str(body.get('to') or 'hwani'), 'message': msg,
                                          'status': 'open', 'createdAt': now})
                    return {'ok': True}
                if action == 'toggleHandoff':
                    for h in self.handoffs:
                        if str(h.get('id')) == str(body.get('id')):
                            h['status'] = 'done' if body.get('status') == 'done' else 'open'
                    return {'ok': True, 'status': body.get('status')}
                if action == 'addCommunity':
                    self.community.append({'id': str(body.get('id') or ''), 'createdAt': now,
                                           'author': str(body.get('author') or ''),
                                           'category': str(body.get('category') or 'chat'),
                                           'sentimentOrTag': str(body.get('sentimentOrTag') or ''),
                                           'body': clean_text(body.get('body'), 500),
                                           'note': str(body.get('note') or '')})
                    return {'ok': True, 'post': self.community[-1]}
        return super().post(body)


def acts(mock, action):
    return [u for u in mock.uploads if u.get('action') == action]


def sel_val(pg, sel):
    return pg.input_value(sel)


def ls_author(pg):
    return pg.evaluate("() => localStorage.getItem('ail.lastAuthor.v1')")


def composing_enter(pg, sel, mode):
    """IME 조합 중 Enter 모의 — mode='composing' (isComposing:true) / 'keycode229' (keyCode 229)."""
    return pg.evaluate("""(args) => {
      const el = document.querySelector(args.sel);
      const init = { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true };
      let ev;
      if (args.mode === 'composing') {
        init.isComposing = true; init.keyCode = 229; init.which = 229;
        ev = new KeyboardEvent('keydown', init);
      } else {
        init.isComposing = false; init.keyCode = 229; init.which = 229;
        ev = new KeyboardEvent('keydown', init);
        try { Object.defineProperty(ev, 'keyCode', { get: () => 229 }); } catch (e) {}
        try { Object.defineProperty(ev, 'which', { get: () => 229 }); } catch (e) {}
      }
      el.dispatchEvent(ev);
      return { prevented: ev.defaultPrevented, isComposing: ev.isComposing, keyCode: ev.keyCode || 0 };
    }""", {'sel': sel, 'mode': mode})


def sizes(pg, sels):
    return pg.evaluate("""(sels) => {
      const out = {};
      for (const s of sels) {
        const el = document.querySelector(s);
        if (!el) { out[s] = null; continue; }
        const b = el.getBoundingClientRect(); const cs = getComputedStyle(el);
        out[s] = { w: Math.round(b.width), h: Math.round(b.height), r: Math.round(b.right),
                   font: parseFloat(cs.fontSize), pad: cs.padding, radius: cs.borderRadius,
                   bgImage: cs.backgroundImage, bgColor: cs.backgroundColor };
      }
      return out;
    }""", sels)


def hscroll(pg):
    return pg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")


def no_hscroll(v):
    return v['sw'] <= v['iw'] + 1


def main():
    httpd, port = start_static_server()
    mock = UxLounge()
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
        mock.mode = 'v2'
        pg.goto(URL)
        pg.wait_for_timeout(500)
        pg.evaluate("""(args) => {
          localStorage.setItem('ail.settings.v1', JSON.stringify({ webAppUrl: args.url, apiKey: args.key }));
          localStorage.setItem('ail.ui.v1', JSON.stringify({ tab: 'handoff' }));
          localStorage.removeItem('ail.lastAuthor.v1');
        }""", {'url': MOCK_URL, 'key': API_KEY})
        pg.reload()
        pg.wait_for_timeout(1200)

        check('사전: 04 인계함 탭 · 서버 v2 연결', pg.locator('#panel-handoff').is_visible() and '업로드 준비 완료' in pg.locator('#upStatus').inner_text(), pg.locator('#upStatus').inner_text()[:40])

        # ── ① 회귀 가드 (AI 8명 · owner · START_HERE) ──
        check('회귀: 캔버스 AI 8명 유지', pg.locator('.agent').count() == 8, pg.locator('.agent').count())
        check('회귀: state.agents 8명 · owner 미포함', pg.evaluate("() => { const a = window.__AIL__.getState().agents; return a.length === 8 && !a.some(x => x.id === 'owner'); }"))
        check('회귀: START_HERE raw 주소 유지', 'START_HERE.md' in pg.locator('#rawStartHere').inner_text())
        check('회귀: 화니(나) owner 아바타 요소 존재(v1.4)', pg.locator('#ownerPeer').count() == 1 and pg.evaluate("() => window.__AIL__.OWNER.id === 'owner'"))
        check('회귀: 커뮤니티 참여 N/8 유지', pg.locator('#csAuthors').count() == 1 and pg.locator('#csAuthors').inner_text().endswith('/8'), pg.locator('#csAuthors').inner_text() if pg.locator('#csAuthors').count() else '')
        for sel in ['#commAuthor', '#memoAuthor', '#hfFrom', '#hfTo']:
            cnt = pg.locator(sel + ' option').count()
            first = pg.locator(sel + ' option').first.get_attribute('value')
            check('회귀: %s 옵션 9개 · 맨 위 owner' % sel, cnt == 9 and first == 'owner', (cnt, first))

        # ── ③ 마지막 작성자 기억: 초기 상태 & 변경 저장 ──
        check('③ 초기: ail.lastAuthor.v1 없음', ls_author(pg) is None, ls_author(pg))
        check('③ 초기: 기본값 = 피클(hwani) 3개 선택칸 · #hfTo=hwani',
              sel_val(pg, '#hfFrom') == 'hwani' and sel_val(pg, '#memoAuthor') == 'hwani' and sel_val(pg, '#commAuthor') == 'hwani' and sel_val(pg, '#hfTo') == 'hwani',
              (sel_val(pg, '#hfFrom'), sel_val(pg, '#memoAuthor'), sel_val(pg, '#commAuthor'), sel_val(pg, '#hfTo')))

        pg.select_option('#hfFrom', 'muse')
        pg.wait_for_timeout(120)
        check('③ #hfFrom 변경 → ail.lastAuthor.v1 = muse', ls_author(pg) == 'muse', ls_author(pg))
        pg.select_option('#memoAuthor', 'bird')
        pg.wait_for_timeout(120)
        check('③ #memoAuthor 변경 → lastAuthor = bird', ls_author(pg) == 'bird', ls_author(pg))
        pg.select_option('#commAuthor', 'owner')
        pg.wait_for_timeout(120)
        check('③ #commAuthor 변경 → lastAuthor = owner', ls_author(pg) == 'owner', ls_author(pg))
        pg.select_option('#hfTo', 'zipr')
        pg.wait_for_timeout(120)
        check('③ #hfTo 변경은 기억하지 않음 (lastAuthor = owner 유지)', ls_author(pg) == 'owner', ls_author(pg))
        check('③ 한 칸에서 고른 작성자가 나머지 작성자 칸에도 바로 반영 · #hfTo 는 그대로',
              sel_val(pg, '#hfFrom') == 'owner' and sel_val(pg, '#memoAuthor') == 'owner' and sel_val(pg, '#commAuthor') == 'owner' and sel_val(pg, '#hfTo') == 'zipr',
              (sel_val(pg, '#hfFrom'), sel_val(pg, '#memoAuthor'), sel_val(pg, '#commAuthor'), sel_val(pg, '#hfTo')))

        # ── ① 인계함: Enter 등록 / Shift+Enter 줄바꿈 / 완료로 표시 버튼 ──
        n0 = pg.locator('#handoffList .hf-item').count()
        seed_open = pg.locator('#handoffList .hf-item').first
        check('① 열림 배지 vs 액션 버튼: 열림 인계의 버튼 문구 = "완료로 표시"', seed_open.locator('.pill.waiting').inner_text() == '열림' and seed_open.locator('button[data-act="resolve"]').inner_text().strip() == '완료로 표시', seed_open.locator('button[data-act="resolve"]').inner_text())
        check('① 기존 "✅ 처리 완료" 문구 제거', '처리 완료' not in pg.locator('#handoffList').inner_text() and '✅' not in pg.locator('#handoffList').inner_text())

        pg.fill('#hfMsg', '첫 줄')
        pg.press('#hfMsg', 'Shift+Enter')
        pg.wait_for_timeout(200)
        v_shift = pg.input_value('#hfMsg')
        check('④ #hfMsg Shift+Enter = 줄바꿈 (등록 안 됨)', v_shift == '첫 줄\n' and pg.locator('#handoffList .hf-item').count() == n0, repr(v_shift))
        pg.keyboard.type('둘째 줄')
        pg.wait_for_timeout(120)
        check('④ #hfMsg 두 줄 입력값 유지', pg.input_value('#hfMsg') == '첫 줄\n둘째 줄', repr(pg.input_value('#hfMsg')))
        pg.press('#hfMsg', 'Enter')
        pg.wait_for_timeout(450)
        n1 = pg.locator('#handoffList .hf-item').count()
        first = pg.locator('#handoffList .hf-item').first
        ft = first.inner_text()
        check('④ #hfMsg Enter = 바로 인계 등록', n1 == n0 + 1 and '첫 줄' in ft and '둘째 줄' in ft, n1)
        hid = first.get_attribute('data-id')
        check('④ 인계 등록 후 입력칸 비움 · 높이 복귀', pg.input_value('#hfMsg') == '' and pg.evaluate("() => document.getElementById('hfMsg').getBoundingClientRect().height") <= 32)
        hfs = acts(mock, 'addHandoff')
        check('④ Enter 등록 addHandoff 요청 전송 (from=owner · to=zipr · apiKey)', bool(hfs) and hfs[-1].get('from') == 'owner' and hfs[-1].get('to') == 'zipr' and hfs[-1].get('apiKey') == API_KEY, {k: hfs[-1].get(k) for k in ('from', 'to')} if hfs else None)
        check('③ renderHandoffs 후 #hfFrom·#memoAuthor 이 lastAuthor(owner)로 복원 · #hfTo 유지',
              sel_val(pg, '#hfFrom') == 'owner' and sel_val(pg, '#memoAuthor') == 'owner' and sel_val(pg, '#hfTo') == 'zipr', (sel_val(pg, '#hfFrom'), sel_val(pg, '#memoAuthor'), sel_val(pg, '#hfTo')))

        # 상태 배지와 액션 버튼 시각 구분
        sty = pg.evaluate("""() => {
          const item = [...document.querySelectorAll('#handoffList .hf-item')].find(el => el.querySelector('.pill.waiting'));
          const pill = item.querySelector('.pill.waiting'); const btn = item.querySelector('.hf-foot button[data-act="resolve"]');
          const foot = item.querySelector('.hf-foot');
          const pc = getComputedStyle(pill); const bc = getComputedStyle(btn); const fc = getComputedStyle(foot);
          const before = getComputedStyle(pill, '::before');
          return { pillRadius: pc.borderRadius, pillInTop: !!pill.closest('.hf-top'), pillDot: before.width + '|' + before.borderRadius,
                   btnRadius: bc.borderRadius, btnInFoot: !!btn.closest('.hf-foot'), btnFont: parseFloat(bc.fontSize),
                   footBorder: fc.borderTopStyle + ' ' + fc.borderTopWidth, btnBg: bc.backgroundImage, btnClass: btn.className };
        }""")
        check('① 상태 배지(열림)는 상단 둥근 pill + 점(dot) · 액션 버튼은 하단 각진 버튼(border-radius 8px)으로 구분',
              sty['pillRadius'] in ('999px', '9999px') and sty['pillInTop'] and sty['pillDot'].startswith('6px|50%') and sty['btnRadius'] == '8px' and sty['btnInFoot'] and sty['btnBg'] == 'none' and 'hf-act' in sty['btnClass'],
              sty)
        check('① 인계 카드 하단 액션 영역 분리선(점선 상단 테두리)', sty['footBorder'].startswith('dashed'), sty['footBorder'])

        first.locator('button[data-act="resolve"]').click()
        pg.wait_for_timeout(400)
        first_done = pg.locator('#handoffList .hf-item[data-id="%s"]' % hid)
        check('① 완료로 표시 클릭 → 처리됨 배지 + done · 되살리기 버튼 · 완료 항목은 목록 아래로 정렬', 'done' in (first_done.get_attribute('class') or '') and '처리됨' in first_done.inner_text() and first_done.locator('button[data-act="reopen"]').inner_text().strip() == '↩ 되살리기', first_done.inner_text().replace('\n', ' ')[:80])
        check('① toggleHandoff(done) 서버 요청 전송', bool(acts(mock, 'toggleHandoff')) and acts(mock, 'toggleHandoff')[-1].get('status') == 'done')
        first_done.locator('button[data-act="reopen"]').click()
        pg.wait_for_timeout(400)
        first_open = pg.locator('#handoffList .hf-item[data-id="%s"]' % hid)
        check('① 되살리기 클릭 → 다시 열림 배지 · "완료로 표시" 버튼', 'done' not in (first_open.get_attribute('class') or '') and '열림' in first_open.inner_text() and first_open.locator('button[data-act="resolve"]').inner_text().strip() == '완료로 표시')

        # IME 방어 (#hfMsg)
        pg.fill('#hfMsg', 'IME 조합 테스트')
        r1 = composing_enter(pg, '#hfMsg', 'composing')
        pg.wait_for_timeout(200)
        r2 = composing_enter(pg, '#hfMsg', 'keycode229')
        pg.wait_for_timeout(200)
        check('④ #hfMsg IME 조합 중 Enter(isComposing) → 제출 안 됨 · preventDefault 안 함', r1['isComposing'] is True and r1['prevented'] is False and pg.locator('#handoffList .hf-item').count() == n1, r1)
        check('④ #hfMsg keyCode 229 Enter → 제출 안 됨', r2['keyCode'] == 229 and r2['prevented'] is False and pg.locator('#handoffList .hf-item').count() == n1 and pg.input_value('#hfMsg') == 'IME 조합 테스트', r2)
        pg.press('#hfMsg', 'Enter')
        pg.wait_for_timeout(400)
        check('④ IME 조합이 끝난 뒤 Enter → 정상 등록', pg.locator('#handoffList .hf-item').count() == n1 + 1 and 'IME 조합 테스트' in pg.locator('#handoffList .hf-item').first.inner_text() and pg.input_value('#hfMsg') == '')

        # ── ④ 커뮤니티 본문: Enter / Shift+Enter / IME ──
        pg.select_option('#commAuthor', 'hwani')
        pg.wait_for_timeout(120)
        check('③ #commAuthor 변경 → lastAuthor = hwani', ls_author(pg) == 'hwani', ls_author(pg))
        c0 = pg.locator('#commList .cm-item').count()
        pg.fill('#commBody', 'Shift 줄바꿈')
        pg.press('#commBody', 'Shift+Enter')
        pg.wait_for_timeout(200)
        cv = pg.input_value('#commBody')
        check('④ #commBody Shift+Enter = 줄바꿈 (등록 안 됨)', cv == 'Shift 줄바꿈\n' and pg.locator('#commList .cm-item').count() == c0, repr(cv))
        pg.keyboard.type('둘째 줄')
        pg.press('#commBody', 'Enter')
        pg.wait_for_timeout(450)
        check('④ #commBody Enter = 바로 등록', pg.locator('#commList .cm-item').count() == c0 + 1 and 'Shift 줄바꿈' in pg.locator('#commList .cm-item').first.inner_text() and '둘째 줄' in pg.locator('#commList .cm-item').first.inner_text())
        check('④ 커뮤니티 등록 후 입력칸 비움 · 토스트', pg.input_value('#commBody') == '' and '수다를 남겼어' in pg.locator('#toast').inner_text(), pg.locator('#toast').inner_text())
        cps = acts(mock, 'addCommunity')
        check('④ addCommunity 요청 author=hwani · body 포함', bool(cps) and cps[-1].get('author') == 'hwani' and 'Shift 줄바꿈' in cps[-1].get('body', ''))

        pg.fill('#commBody', 'IME 커뮤니티')
        cr1 = composing_enter(pg, '#commBody', 'composing')
        pg.wait_for_timeout(150)
        cr2 = composing_enter(pg, '#commBody', 'keycode229')
        pg.wait_for_timeout(150)
        check('④ #commBody IME 조합 중 Enter 2종 → 제출 안 됨', cr1['prevented'] is False and cr2['prevented'] is False and pg.locator('#commList .cm-item').count() == c0 + 1, (cr1, cr2))
        pg.press('#commBody', 'Enter')
        pg.wait_for_timeout(400)
        check('④ #commBody IME 끝난 뒤 Enter → 등록', pg.locator('#commList .cm-item').count() == c0 + 2 and 'IME 커뮤니티' in pg.locator('#commList .cm-item').first.inner_text())

        # ── ④ 한 줄 메모(#memoText): Enter / IME ──
        m0 = pg.locator('#memoList .memo-item').count()
        pg.fill('#memoText', 'Enter 한 줄 메모')
        pg.press('#memoText', 'Enter')
        pg.wait_for_timeout(400)
        check('④ #memoText Enter = 바로 등록', pg.locator('#memoList .memo-item').count() == m0 + 1 and 'Enter 한 줄 메모' in pg.locator('#memoList .memo-item').first.inner_text() and pg.input_value('#memoText') == '')
        mm = acts(mock, 'addMemo')
        check('④ addMemo 요청 author=hwani · text', bool(mm) and mm[-1].get('author') == 'hwani' and mm[-1].get('text') == 'Enter 한 줄 메모', mm[-1] if mm else None)
        pg.fill('#memoText', 'IME 메모')
        mr1 = composing_enter(pg, '#memoText', 'composing')
        pg.wait_for_timeout(150)
        check('④ #memoText IME 조합 중 Enter → 제출 안 됨', mr1['prevented'] is False and pg.locator('#memoList .memo-item').count() == m0 + 1, mr1)
        pg.press('#memoText', 'Enter')
        pg.wait_for_timeout(400)
        check('④ #memoText IME 끝난 뒤 Enter → 등록', pg.locator('#memoList .memo-item').count() == m0 + 2 and 'IME 메모' in pg.locator('#memoList .memo-item').first.inner_text())

        # ── ② 보관함 메모만 등록 (v1 미배포 상태에서도 addMemo) ──
        pg.locator('#upTabFile').click()
        pg.wait_for_timeout(150)
        mock.mode = 'v1'
        pg.locator('#syncBtn').click()
        pg.wait_for_timeout(1000)
        st_v1 = pg.locator('#upStatus').inner_text()
        check('② v1(미배포) 상태: 경고 + 메모만은 addMemo로 바로 등록 안내', '아직 배포되지 않았어' in st_v1 and 'addMemo' in st_v1 and '한 줄 보드에 바로 등록' in st_v1, st_v1[:90])

        check('② v1: 파일 없음·메모 빈칸 → 버튼 비활성 · "📝 메모 올리기"', pg.locator('#upSend').is_disabled() and pg.locator('#upSend').inner_text().strip() == '📝 메모 올리기' and 'memo-only' in (pg.locator('#upSend').get_attribute('class') or ''), (pg.locator('#upSend').inner_text(), pg.locator('#upSend').get_attribute('class')))
        pg.fill('#upNote', 'v1에서도 메모만 등록돼')
        pg.wait_for_timeout(150)
        check('② v1: 메모만 입력 → 올리기 버튼 활성', pg.locator('#upSend').is_enabled())
        m1 = pg.locator('#memoList .memo-item').count()
        mm_before = len(acts(mock, 'addMemo'))
        up_before = len(acts(mock, 'upload_file'))
        pg.locator('#upSend').click()
        pg.wait_for_timeout(550)
        mm2 = acts(mock, 'addMemo')
        check('② v1 메모만 전송 → POST action=addMemo (author=user · text · apiKey)', len(mm2) == mm_before + 1 and mm2[-1].get('author') == 'user' and mm2[-1].get('text') == 'v1에서도 메모만 등록돼' and mm2[-1].get('apiKey') == API_KEY, mm2[-1] if mm2 else None)
        check('② v1 메모만 전송 → upload_file 호출 없음', len(acts(mock, 'upload_file')) == up_before)
        mfirst = pg.locator('#memoList .memo-item').first
        check('② 메모가 휴게실 한 줄 보드에 경환 님 칩으로 등록', pg.locator('#memoList .memo-item').count() == m1 + 1 and 'v1에서도 메모만 등록돼' in mfirst.inner_text() and '경환 님' in mfirst.inner_text(), mfirst.inner_text().replace('\n', ' ')[:70])
        check('② 등록 후 토스트 · 입력칸 비움 · 버튼 다시 비활성', '한 줄 보드' in pg.locator('#toast').inner_text() and pg.input_value('#upNote') == '' and pg.locator('#upSend').is_disabled(), pg.locator('#toast').inner_text())
        check('② 파일 첨부 목록(#upList)에는 섞이지 않음', 'v1에서도 메모만 등록돼' not in pg.locator('#upList').inner_text())

        # v1에서도 파일이 첨부되면 기존 v2 가드 유지
        pg.set_input_files('#upFile', files=[{'name': 'v15_파일.txt', 'mimeType': 'text/plain', 'buffer': b'v1 file gate test'}])
        pg.wait_for_timeout(300)
        pg.fill('#upNote', '파일과 함께 메모')
        pg.wait_for_timeout(150)
        check('② v1: 파일 첨부 시 버튼 "⬆️ 올리기" · v2 미배포 가드로 비활성 유지', pg.locator('#upSend').is_disabled() and pg.locator('#upSend').inner_text().strip() == '⬆️ 올리기' and 'memo-only' not in (pg.locator('#upSend').get_attribute('class') or ''), (pg.locator('#upSend').inner_text(), pg.locator('#upSend').get_attribute('class')))
        pg.locator('#upClear').click()
        pg.wait_for_timeout(200)
        check('② 파일 빼면 같은 메모로 다시 "📝 메모 올리기" 활성', pg.locator('#upSend').is_enabled() and pg.locator('#upSend').inner_text().strip() == '📝 메모 올리기')
        pg.fill('#upNote', '')
        pg.wait_for_timeout(150)
        check('② 메모도 비우면 다시 비활성', pg.locator('#upSend').is_disabled())

        # ── ② v2: 메모만 Enter 등록 + 기존 파일 업로드 흐름 보존 ──
        mock.mode = 'v2'
        pg.locator('#syncBtn').click()
        pg.wait_for_timeout(1000)
        check('② v2 연결: 업로드 준비 완료(ok)', '업로드 준비 완료' in pg.locator('#upStatus').inner_text() and 'ok' in (pg.locator('#upStatus').get_attribute('class') or ''), pg.locator('#upStatus').inner_text()[:60])

        up_before = len(acts(mock, 'upload_file'))
        mm_before = len(acts(mock, 'addMemo'))
        pg.fill('#upNote', 'v2 메모만 Enter로 등록')
        pg.wait_for_timeout(120)
        pg.press('#upNote', 'Enter')
        pg.wait_for_timeout(550)
        mm3 = acts(mock, 'addMemo')
        check('② v2: #upNote Enter → 메모만 등록(addMemo · upload_file 미호출)', len(mm3) == mm_before + 1 and mm3[-1].get('text') == 'v2 메모만 Enter로 등록' and len(acts(mock, 'upload_file')) == up_before and 'v2 메모만 Enter로 등록' in pg.locator('#memoList .memo-item').first.inner_text())
        check('② v2 메모-only 버튼은 보조 스타일(memo-only) · 등록 후 비활성', pg.locator('#upSend').is_disabled() and 'memo-only' in (pg.locator('#upSend').get_attribute('class') or ''))

        pg.set_input_files('#upFile', files=[{'name': 'v15_파일.txt', 'mimeType': 'text/plain', 'buffer': b'v15 normal upload flow'}])
        pg.wait_for_timeout(300)
        check('② v2: 파일 첨부 → "⬆️ 올리기" 활성 (메모 비어도)', pg.locator('#upSend').is_enabled() and pg.locator('#upSend').inner_text().strip() == '⬆️ 올리기')
        pg.locator('#upSend').click()
        pg.wait_for_timeout(950)
        uf = acts(mock, 'upload_file')
        check('② v2 파일 업로드: 기존 upload_file 흐름 그대로', len(uf) == up_before + 1 and uf[-1].get('filename') == 'v15_파일.txt' and uf[-1].get('author') == 'user' and 'v15_파일.txt' in pg.locator('#upList .up-item').first.inner_text(), uf[-1].get('filename') if uf else None)
        check('② 파일 업로드 후 파일 정보 비움 · 메모-only 버튼으로 복귀', pg.locator('#upFileInfo').is_hidden() and pg.locator('#upSend').inner_text().strip() == '📝 메모 올리기' and pg.locator('#upSend').is_disabled())

        # ── ④ 링크 탭: Enter 전송 + 컴팩트 측정 ──
        pg.locator('#upTabLink').click()
        pg.wait_for_timeout(150)
        pg.fill('#upLinkUrl', 'https://www.dropbox.com/s/v15link/file.zip?dl=0')
        pg.fill('#upLinkLabel', 'v15 링크')
        pg.fill('#upLinkNote', 'Enter로 링크 메모')
        link_before = len(acts(mock, 'addLinkMemo'))
        with ctx.expect_page() as pop_info:
            pg.press('#upLinkNote', 'Enter')
        pop = pop_info.value
        pop.close()
        pg.wait_for_timeout(450)
        lms = acts(mock, 'addLinkMemo')
        check('④ #upLinkNote Enter → 링크 메모 등록(addLinkMemo) + 새 창', len(lms) == link_before + 1 and lms[-1].get('linkUrl') == 'https://www.dropbox.com/s/v15link/file.zip?dl=0' and 'v15 링크' in pg.locator('#upList .up-item').first.inner_text(), lms[-1].get('label') if lms else None)

        size_link = sizes(pg, ['#upLinkSend', '#upLinkUrl', '#upLinkNote'])
        pg.locator('#upTabFile').click()
        pg.wait_for_timeout(150)
        size_file = sizes(pg, ['#upSend', '#upNote', '#hfMsg', '#commBody', '#memoText'])
        print('  [sizes desktop]', json.dumps({'upSend': size_file['#upSend'], 'upLinkSend': size_link['#upLinkSend'], 'upNote': size_file['#upNote'], 'upLinkNote': size_link['#upLinkNote'], 'hfMsg': size_file['#hfMsg'], 'commBody': size_file['#commBody']}, ensure_ascii=False))
        check('④ 컴팩트: #upSend 높이 ≤ 28px · 글꼴 ≤ 12px (기존 34px/12.5px)', size_file['#upSend'] and size_file['#upSend']['h'] <= 28 and size_file['#upSend']['font'] <= 12, size_file['#upSend'])
        check('④ 컴팩트: #upLinkSend 높이 ≤ 28px', size_link['#upLinkSend'] and size_link['#upLinkSend']['h'] <= 28 and size_link['#upLinkSend']['font'] <= 12, size_link['#upLinkSend'])
        check('④ 슬림: #upNote · #upLinkUrl · #upLinkNote 높이 ≤ 27px (기존 32px)', all([size_file['#upNote']['h'] <= 27, size_link['#upLinkUrl'] and size_link['#upLinkUrl']['h'] <= 27, size_link['#upLinkNote'] and size_link['#upLinkNote']['h'] <= 27]), (size_file['#upNote']['h'], size_link['#upLinkUrl']['h'], size_link['#upLinkNote']['h']))
        check('④ 슬림: #hfMsg · #commBody 높이 ≤ 32px (기존 46px)', size_file['#hfMsg']['h'] <= 32 and size_file['#commBody']['h'] <= 32, (size_file['#hfMsg']['h'], size_file['#commBody']['h']))

        # textarea 자동 높이 (여러 줄이면 늘어나고 지우면 복귀)
        grow = pg.evaluate("""() => {
          const el = document.getElementById('hfMsg');
          el.value = 'a\\nb\\nc\\nd'; el.dispatchEvent(new Event('input', { bubbles: true }));
          const grown = Math.round(el.getBoundingClientRect().height);
          el.value = ''; el.dispatchEvent(new Event('input', { bubbles: true }));
          const back = Math.round(el.getBoundingClientRect().height);
          return { grown, back };
        }""")
        check('④ #hfMsg 여러 줄 입력 시 자동으로 늘어나고 비우면 슬림 높이로 복귀', 50 <= grow['grown'] <= 145 and grow['back'] <= 32, grow)

        # ── ③ 마지막 작성자: 새로고침 복원 · render*() 복원 · #hfTo 제외 · 잘못된 값 fallback ──
        pg.select_option('#memoAuthor', 'instinct')
        pg.wait_for_timeout(150)
        check('③ #memoAuthor=instinct → lastAuthor 저장', ls_author(pg) == 'instinct', ls_author(pg))
        pg.reload()
        pg.wait_for_timeout(1200)
        check('③ 새로고침 후: #hfFrom · #memoAuthor · #commAuthor 모두 instinct 복원',
              sel_val(pg, '#hfFrom') == 'instinct' and sel_val(pg, '#memoAuthor') == 'instinct' and sel_val(pg, '#commAuthor') == 'instinct',
              (sel_val(pg, '#hfFrom'), sel_val(pg, '#memoAuthor'), sel_val(pg, '#commAuthor')))
        check('③ 새로고침 후: #hfTo 는 기억하지 않고 기본 hwani', sel_val(pg, '#hfTo') == 'hwani', sel_val(pg, '#hfTo'))
        pg.evaluate("() => { document.getElementById('commAuthor').value = 'bird'; document.getElementById('memoAuthor').value = 'manus'; }")
        pg.locator('#syncBtn').click()
        pg.wait_for_timeout(950)
        check('③ render*() 실행(동기화) → 저장된 lastAuthor(instinct)로 기본값 복원 · 저장값 유지',
              sel_val(pg, '#hfFrom') == 'instinct' and sel_val(pg, '#memoAuthor') == 'instinct' and sel_val(pg, '#commAuthor') == 'instinct' and ls_author(pg) == 'instinct',
              (sel_val(pg, '#hfFrom'), sel_val(pg, '#memoAuthor'), sel_val(pg, '#commAuthor'), ls_author(pg)))
        pg.select_option('#hfTo', 'zipr')
        pg.wait_for_timeout(150)
        pg.reload()
        pg.wait_for_timeout(1100)
        check('③ #hfTo=zipr 로 바꿔도 새로고침 후 hfTo=hwani · lastAuthor=instinct 유지', sel_val(pg, '#hfTo') == 'hwani' and ls_author(pg) == 'instinct' and sel_val(pg, '#hfFrom') == 'instinct', (sel_val(pg, '#hfTo'), ls_author(pg)))
        pg.evaluate("() => localStorage.setItem('ail.lastAuthor.v1', 'ghost')")
        pg.reload()
        pg.wait_for_timeout(1100)
        check('③ 저장값이 유효하지 않으면(ghost) 기존 기본값(hwani) 유지',
              sel_val(pg, '#hfFrom') == 'hwani' and sel_val(pg, '#memoAuthor') == 'hwani' and sel_val(pg, '#commAuthor') == 'hwani' and ls_author(pg) == 'ghost',
              (sel_val(pg, '#hfFrom'), sel_val(pg, '#memoAuthor'), sel_val(pg, '#commAuthor'), ls_author(pg)))
        pg.evaluate("() => localStorage.removeItem('ail.lastAuthor.v1')")
        pg.wait_for_timeout(150)

        # ── 데스크톱 스크린샷 ──
        pg.locator('#panel-handoff').scroll_into_view_if_needed()
        pg.wait_for_timeout(200)
        shot_d = os.path.join(SHOTS, 'v15-ux-desktop.png')
        pg.screenshot(path=shot_d, full_page=True)
        check('스크린샷 v15-ux-desktop.png 저장(전체 04 탭)', os.path.exists(shot_d) and os.path.getsize(shot_d) > 5000, os.path.getsize(shot_d) if os.path.exists(shot_d) else 0)
        sw = hscroll(pg)
        check('데스크톱: 가로 스크롤 없음', no_hscroll(sw), sw)
        check('데스크톱: 콘솔/페이지 에러 0', len(errs) == 0, errs[:5])
        ctx.close()

        # ═══════════════════ MOBILE 390×844 ═══════════════════
        mctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        mctx.route('https://www.dropbox.com/**', lambda r: r.fulfill(status=200, content_type='text/html', body='<html><body>dropbox mock</body></html>'))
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

        check('모바일: 04 탭 · 업로드 카드 · 준비 완료 안내', mpg.locator('#panel-handoff').is_visible() and mpg.locator('#uploadCard').is_visible() and '업로드 준비 완료' in mpg.locator('#upStatus').inner_text(), mpg.locator('#upStatus').inner_text()[:50])
        check('모바일: 가로 스크롤 없음(파일 탭)', no_hscroll(hscroll(mpg)), hscroll(mpg))
        mo = mpg.locator('#handoffList .hf-item').first
        check('모바일: 열린 인계 버튼 문구 "완료로 표시"', mo.locator('button[data-act="resolve"]').inner_text().strip() == '완료로 표시' or '처리됨' in mo.inner_text())

        # 모바일에서도 마지막 작성자 기억 (별도 브라우저 저장소)
        check('모바일: 새 브라우저 저장소 → lastAuthor 없음 · 기본 hwani', ls_author(mpg) is None and sel_val(mpg, '#memoAuthor') == 'hwani', ls_author(mpg))
        mpg.select_option('#memoAuthor', 'muse')
        mpg.wait_for_timeout(150)
        check('모바일: #memoAuthor=muse → lastAuthor=muse', ls_author(mpg) == 'muse', ls_author(mpg))
        mpg.reload()
        mpg.wait_for_timeout(1200)
        check('모바일: 새로고침 후 3개 선택칸 모두 muse 복원', sel_val(mpg, '#hfFrom') == 'muse' and sel_val(mpg, '#memoAuthor') == 'muse' and sel_val(mpg, '#commAuthor') == 'muse', (sel_val(mpg, '#hfFrom'), sel_val(mpg, '#memoAuthor'), sel_val(mpg, '#commAuthor')))

        # 모바일 메모만 등록
        mm_before = len(acts(mock, 'addMemo'))
        mpg.fill('#upNote', '모바일 메모만 올리기')
        mpg.wait_for_timeout(150)
        check('모바일: 메모 입력 → 올리기 활성 · "📝 메모 올리기"', mpg.locator('#upSend').is_enabled() and mpg.locator('#upSend').inner_text().strip() == '📝 메모 올리기')
        mpg.locator('#upSend').click()
        mpg.wait_for_timeout(600)
        mm_m = acts(mock, 'addMemo')
        check('모바일: 메모만 전송 → addMemo(author=user) · 한 줄 보드에 등록', len(mm_m) == mm_before + 1 and mm_m[-1].get('author') == 'user' and mm_m[-1].get('text') == '모바일 메모만 올리기' and '모바일 메모만 올리기' in mpg.locator('#memoList .memo-item').first.inner_text(), mm_m[-1] if mm_m else None)

        msz = sizes(mpg, ['#upSend', '#upNote', '#hfMsg', '#commBody', '#memoText'])
        print('  [sizes mobile]', json.dumps(msz, ensure_ascii=False))
        check('모바일 컴팩트/슬림: #upSend ≤ 28px · #upNote ≤ 27px · #hfMsg/#commBody ≤ 32px',
              msz['#upSend']['h'] <= 28 and msz['#upNote']['h'] <= 27 and msz['#hfMsg']['h'] <= 32 and msz['#commBody']['h'] <= 32,
              (msz['#upSend']['h'], msz['#upNote']['h'], msz['#hfMsg']['h'], msz['#commBody']['h']))
        mpg.locator('#upTabLink').click()
        mpg.wait_for_timeout(150)
        check('모바일: 가로 스크롤 없음(링크 탭)', no_hscroll(hscroll(mpg)), hscroll(mpg))
        msize_link = sizes(mpg, ['#upLinkSend'])
        check('모바일: #upLinkSend 높이 ≤ 28px', msize_link['#upLinkSend']['h'] <= 28, msize_link['#upLinkSend'])
        mpg.locator('#upTabFile').click()
        mpg.wait_for_timeout(150)
        mpg.wait_for_timeout(2700)   # 토스트가 사라진 뒤 스크린샷
        mpg.locator('#uploadCard').scroll_into_view_if_needed()
        mpg.wait_for_timeout(250)
        shot_m = os.path.join(SHOTS, 'v15-ux-mobile.png')
        mpg.screenshot(path=shot_m)
        check('스크린샷 v15-ux-mobile.png 저장', os.path.exists(shot_m) and os.path.getsize(shot_m) > 5000, os.path.getsize(shot_m) if os.path.exists(shot_m) else 0)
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
