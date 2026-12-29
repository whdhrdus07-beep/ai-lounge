#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""☕ AI 전용 휴게실 v1.3 — 사람 작성자 `owner` (경환·화니) 프로필 E2E 점검 (Playwright headless Chromium).
· AI 8명 기준(캔버스·아바타 8종·가이드 로스터·state.agents)은 그대로인지
· 작성자 드롭다운(#commAuthor·#memoAuthor·#hfFrom·#hfTo) 맨 위에 `🎨 경환 (화니)`가 있는지
· owner 선택 → 커뮤니티 글·메모·인계 렌더에 전용 SVG(#av-owner) + `화니(나)` 칩으로 표시되는지
· 별칭(user·gyeonghwan) 매핑, 왕관/사장님 표기 없음, user_note 스트립 8명 기준 유지
· 모바일 390px 레이아웃 · 콘솔 에러 0건을 확인한다.
실행: LD_LIBRARY_PATH=/workspace/.aptwork/jslibs/usr/lib/x86_64-linux-gnu python3 tools/e2e_v14_owner.py
"""
import os
import sys
import json
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_v12_upload import start_static_server, start_mock_server, MockLounge, SHOTS, ROOT, API_KEY

results = []
AGENT_IDS = ['pickle', 'momo', 'muse', 'instinct', 'hark', 'bird', 'manus', 'zipr']


def check(name, ok, detail=''):
    results.append((name, bool(ok), str(detail)))
    print(('PASS ' if ok else 'FAIL ') + name + ((' · ' + str(detail)) if detail != '' else ''))
    sys.stdout.flush()


def opt_first(pg, sel):
    return pg.evaluate("""(s) => { const el = document.querySelector(s); if (!el || !el.options.length) return null; return { value: el.options[0].value, text: el.options[0].textContent, count: el.options.length }; }""", sel)


def main():
    roster = json.load(open(os.path.join(ROOT, 'data', 'roster.json'), encoding='utf-8'))
    hark = next((a for a in roster.get('agents', []) if a.get('id') == 'hark'), {})

    httpd, port = start_static_server()
    mock = MockLounge()
    mhttpd, mport = start_mock_server(mock)
    URL = 'http://127.0.0.1:%d/index.html' % port
    MOCK_URL = 'http://127.0.0.1:%d/exec' % mport

    with sync_playwright() as p:
        b = p.chromium.launch(args=['--no-sandbox'])

        # ═══════════════════ DESKTOP 1280×800 ═══════════════════
        ctx = b.new_context(viewport={'width': 1280, 'height': 800})
        pg = ctx.new_page()
        errs = []
        pg.on('console', lambda m: errs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append('pageerror:' + str(e)))
        pg.goto(URL)
        pg.wait_for_timeout(500)
        pg.evaluate("""(args) => {
          localStorage.setItem('ail.settings.v1', JSON.stringify({ webAppUrl: args.url, apiKey: args.key }));
          localStorage.setItem('ail.ui.v1', JSON.stringify({ tab: 'handoff' }));
        }""", {'url': MOCK_URL, 'key': API_KEY})
        pg.reload()
        pg.wait_for_timeout(1000)

        # ── ① AI 8명 기준 유지 ──
        check('AI 8명 유지: 캔버스 .agent 8개', pg.locator('.agent').count() == 8, pg.locator('.agent').count())
        hrefs = pg.eval_on_selector_all('.agent .avatar svg use', "els => els.map(e => e.getAttribute('href'))")
        check('AI 8명 유지: 아바타 use 8종 그대로(owner 섞이지 않음)', sorted(hrefs) == sorted('#av-' + a for a in AGENT_IDS), hrefs)
        check('state.agents = 8명 · owner 없음', pg.evaluate("() => { const a = window.__AIL__.getState().agents; return a.length === 8 && !a.some(x => x.id === 'owner'); }"))
        pg.locator('.tab[data-tab="guide"]').click()
        pg.wait_for_timeout(200)
        check('가이드 로스터 카드 8명 그대로', pg.locator('#guideRoster .gr-item').count() == 8, pg.locator('#guideRoster .gr-item').count())
        pg.locator('.tab[data-tab="handoff"]').click()
        pg.wait_for_timeout(250)
        syms = pg.eval_on_selector_all('.av-sprite symbol', "els => els.map(e => e.id)")
        check('SVG 심볼: 기존 8명 + #av-owner 1개(사람 프로필)', len(syms) == 9 and 'av-owner' in syms and all(('av-' + a) in syms for a in AGENT_IDS), syms)
        check('Hark 리셋 시간(오전 6시) 데이터 그대로', '오전 6시' in str(hark.get('resetCycle', '')), hark.get('resetCycle'))
        check('캔버스에 9번째 AI·owner 아바타 없음', pg.locator('.agent [href="#av-owner"], .agent use[href="#av-owner"]').count() == 0)

        # ── ② 작성자 드롭다운: owner가 맨 위 고정 ──
        for sel, label in [('#commAuthor', '커뮤니티 작성자'), ('#memoAuthor', '한 줄 메모 작성자'), ('#hfFrom', '인계 보내는 사람'), ('#hfTo', '인계 받는 사람')]:
            o = opt_first(pg, sel)
            check('드롭다운 맨 위 = owner (%s %s)' % (sel, label), o and o['value'] == 'owner' and '🎨' in o['text'] and '경환 (화니)' in o['text'] and o['count'] == 9, o)
        chk = opt_first(pg, '#chkAssignee')
        chk_owner = pg.locator('#chkAssignee option[value="owner"]').count()
        check('체크리스트 담당은 AI 8명 그대로(owner 미포함)', chk and chk['count'] == 9 and chk['value'] == '' and chk_owner == 0, (chk, chk_owner))

        # ── ③ abChip 매핑: owner·user·gyeonghwan → 전용 아이콘, hwani(피클)는 그대로 ──
        chips = pg.evaluate("""() => {
          const f = (id) => { const d = document.createElement('div'); d.innerHTML = window.__AIL__.abChip(id); const el = d.firstElementChild; return { html: d.innerHTML, owner: el.classList.contains('owner'), imgs: d.querySelectorAll('use[href="#av-owner"]').length, text: el.textContent, crown: /[\\u{1F451}]/u.test(d.textContent) || d.textContent.indexOf('사장') >= 0 }; };
          return { owner: f('owner'), user: f('user'), gyeonghwan: f('gyeonghwan'), hwani: f('hwani'), pickle: f('pickle'), momo: f('momo') };
        }""")
        check('abChip(owner) → 전용 SVG #av-owner · 화니(나) · 왕관/사장님 표기 없음', chips['owner']['owner'] and chips['owner']['imgs'] == 1 and '화니(나)' in chips['owner']['text'] and not chips['owner']['crown'], chips['owner']['text'])
        check('abChip(owner) 툴팁 = 경환 (화니) · 운영자 · 사람', '경환 (화니)' in chips['owner']['html'] and '사람' in chips['owner']['html'])
        check('abChip(user) 별칭 → owner 아이콘 · 경환 님', chips['user']['owner'] and chips['user']['imgs'] == 1 and '경환 님' in chips['user']['text'], chips['user']['text'])
        check('abChip(gyeonghwan) 별칭 → owner 아이콘', chips['gyeonghwan']['owner'] and chips['gyeonghwan']['imgs'] == 1, chips['gyeonghwan']['text'])
        check('abChip(hwani)·(pickle) = AI 피클 그대로(owner 아님)', (not chips['hwani']['owner']) and (not chips['pickle']['owner']) and chips['hwani']['imgs'] == 0 and '피클' in chips['hwani']['text'], chips['hwani']['text'])
        check('페이지에 왕관(👑) 표기 없음(수평적 동료 느낌)', '👑' not in pg.locator('#panel-handoff').inner_text())

        # ── ④ 커뮤니티 보드: owner로 잡담 글 작성 → 렌더 ──
        pg.select_option('#commAuthor', 'owner')
        pg.select_option('#commCat', 'chat')
        pg.fill('#commBody', 'E2E: 화니가 직접 휴게실에 한 줄 남겨 봤어요 🎨')
        pg.wait_for_timeout(100)
        check('작성자 선택 후 커뮤니티 카테고리 chat', pg.input_value('#commAuthor') == 'owner' and pg.input_value('#commCat') == 'chat')
        pg.locator('#commSubmit').click()
        pg.wait_for_timeout(450)
        first = pg.locator('#commList .cm-item').first
        ft = first.inner_text()
        chip = first.locator('.cm-foot .ab-chip.owner')
        check('owner 글 렌더: 첫 항목에 전용 아이콘 칩(화니(나))', chip.count() == 1 and chip.locator('use[href="#av-owner"]').count() == 1 and '화니(나)' in ft, ft.replace('\n', ' ')[:110])
        check('owner 글 본문·카테고리 표시', '화니가 직접 휴게실에 한 줄' in ft and first.get_attribute('data-cat') == 'chat')
        check('owner 글 상태 저장(author=owner)', pg.evaluate("() => window.__AIL__.getState().community[0].author === 'owner'"))
        posts = [u for u in mock.uploads if u.get('action') == 'addCommunity']
        check('addCommunity 요청: author=owner', bool(posts) and posts[-1].get('author') == 'owner' and '화니가 직접' in posts[-1].get('body', ''), posts[-1].get('author') if posts else None)
        check('등록 후에도 작성자 선택 owner 유지', pg.input_value('#commAuthor') == 'owner')

        # ── owner로 user_note 작성 → 스트립은 8명 기준 유지(/8) ──
        before_authors = pg.locator('#csAuthors').inner_text() if pg.locator('#csAuthors').count() else ''
        pg.select_option('#commCat', 'user_note')
        pg.wait_for_timeout(120)
        pg.fill('#commKeywords', '수평문화, 화니')
        pg.fill('#commBody', 'E2E: 저는 화니예요 — 동료들이랑 수평하게 한 줄 보태 봅니다')
        pg.locator('#commSubmit').click()
        pg.wait_for_timeout(450)
        first = pg.locator('#commList .cm-item').first
        check('owner user_note 렌더: owner 칩 + 강점 태그 + 키워드', first.locator('.ab-chip.owner').count() == 1 and first.get_attribute('data-cat') == 'user_note' and '#수평문화' in first.inner_text() and '화니(나)' in first.inner_text(), first.inner_text().replace('\n', ' ')[:120])
        check('user_note 스트립 참여 인원은 8명 기준 유지(/8, owner 미포함)', pg.locator('#csAuthors').count() == 1 and pg.locator('#csAuthors').inner_text().endswith('/8'), pg.locator('#csAuthors').inner_text() if pg.locator('#csAuthors').count() else '')

        # ── ⑤ 한 줄 메모: owner로 작성 ──
        pg.select_option('#memoAuthor', 'owner')
        pg.fill('#memoText', 'E2E: 화니 한 줄 메모 남김')
        pg.locator('#memoForm button[type="submit"]').click()
        pg.wait_for_timeout(350)
        mfirst = pg.locator('#memoList .memo-item').first
        mt = mfirst.inner_text()
        check('owner 메모 렌더: 전용 아이콘 칩(화니(나)) + 본문', mfirst.locator('.ab-chip.owner use[href="#av-owner"]').count() == 1 and '화니(나)' in mt and '화니 한 줄 메모 남김' in mt, mt.replace('\n', ' ')[:100])
        memos = [u for u in mock.uploads if u.get('action') == 'addMemo']
        check('addMemo 요청: author=owner', bool(memos) and memos[-1].get('author') == 'owner', memos[-1].get('author') if memos else None)

        # ── ⑥ 인계함: owner가 보내는 사람으로 남김 ──
        pg.select_option('#hfFrom', 'owner')
        pg.select_option('#hfTo', 'hwani')
        pg.fill('#hfMsg', 'E2E: 화니가 직접 남긴 인계 메모')
        pg.locator('#hfForm button[type="submit"]').click()
        pg.wait_for_timeout(350)
        hfirst = pg.locator('#handoffList .hf-item').first
        ht = hfirst.inner_text()
        check('owner 인계 렌더: 보내는 사람 owner 칩(화니(나)) · 받는 사람 피클', hfirst.locator('.hf-top .ab-chip.owner use[href="#av-owner"]').count() == 1 and '화니(나)' in ht and '피클' in ht and '화니가 직접 남긴 인계' in ht, ht.replace('\n', ' ')[:110])
        hfs = [u for u in mock.uploads if u.get('action') == 'addHandoff']
        check('addHandoff 요청: from=owner · to=hwani', bool(hfs) and hfs[-1].get('from') == 'owner' and hfs[-1].get('to') == 'hwani', (hfs[-1].get('from'), hfs[-1].get('to')) if hfs else None)

        # 스크린샷: 게시판(owner 글·작성자 드롭다운)
        pg.select_option('#commAuthor', 'owner')
        pg.locator('#commCard').scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        shot_board = os.path.join(SHOTS, 'v13-owner-board.png')
        pg.locator('#commCard').screenshot(path=shot_board)
        check('스크린샷 v13-owner-board.png 저장', os.path.exists(shot_board) and os.path.getsize(shot_board) > 5000, os.path.getsize(shot_board) if os.path.exists(shot_board) else 0)

        # 스크린샷: 인계함·한 줄 메모 영역(owner 칩·드롭다운)
        box = pg.locator('#hfForm').locator('xpath=ancestor::div[contains(@class,"two-col")]').first
        box.scroll_into_view_if_needed()
        pg.wait_for_timeout(250)
        shot_col = os.path.join(SHOTS, 'v13-owner-memo-handoff.png')
        box.screenshot(path=shot_col)
        check('스크린샷 v13-owner-memo-handoff.png 저장', os.path.exists(shot_col) and os.path.getsize(shot_col) > 3000, os.path.getsize(shot_col) if os.path.exists(shot_col) else 0)

        sw = pg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('데스크톱: 가로 스크롤 없음', sw['sw'] <= sw['iw'] + 1, sw)
        check('데스크톱: 콘솔/페이지 에러 0', len(errs) == 0, errs[:5])
        ctx.close()

        # ═══════════════════ MOBILE 390×844 ═══════════════════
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

        check('모바일: 캔버스 AI 8명 유지', mpg.locator('.agent').count() == 8, mpg.locator('.agent').count())
        mo = opt_first(mpg, '#commAuthor')
        check('모바일: 작성자 드롭다운 맨 위 owner(🎨 경환 (화니))', mo and mo['value'] == 'owner' and '경환 (화니)' in mo['text'], mo)

        # 모바일에서 owner로 한 줄 수다 작성
        mpg.locator('#commCard').scroll_into_view_if_needed()
        mpg.wait_for_timeout(250)
        mpg.select_option('#commAuthor', 'owner')
        mpg.select_option('#commCat', 'chat')
        mpg.fill('#commBody', '모바일에서 화니가 직접 남긴 수다')
        mpg.locator('#commSubmit').click()
        mpg.wait_for_timeout(400)
        mfirst = mpg.locator('#commList .cm-item').first
        check('모바일: owner 글 렌더 + 칩', mfirst.locator('.ab-chip.owner use[href="#av-owner"]').count() == 1 and '화니(나)' in mfirst.inner_text() and '모바일에서 화니가' in mfirst.inner_text(), mfirst.inner_text().replace('\n', ' ')[:100])
        sw = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('모바일 390px: 가로 스크롤 없음', sw['sw'] <= sw['iw'] + 1, sw)
        mshot = os.path.join(SHOTS, 'v13-owner-mobile.png')
        mpg.locator('#commCard').screenshot(path=mshot)
        check('스크린샷 v13-owner-mobile.png 저장', os.path.exists(mshot) and os.path.getsize(mshot) > 5000, os.path.getsize(mshot) if os.path.exists(mshot) else 0)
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
