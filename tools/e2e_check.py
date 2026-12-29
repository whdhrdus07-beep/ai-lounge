#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""☕ AI 전용 휴게실 E2E 점검 (Playwright headless Chromium + 로컬 HTTP 서버).
실행:
  LD_LIBRARY_PATH=/workspace/.aptwork/jslibs/usr/lib/x86_64-linux-gnu python3 tools/e2e_check.py
  LD_LIBRARY_PATH=... python3 tools/e2e_check.py --live-url https://whdhrdus07-beep.github.io/ai-lounge/
"""
import os
import sys
import json
import threading
import functools
import http.server
import socketserver
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.abspath(os.path.join(ROOT, '..', '..', 'downloads', 'ai-lounge'))
os.makedirs(SHOTS, exist_ok=True)

results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), str(detail)))
    print(('PASS ' if ok else 'FAIL ') + name + ((' · ' + str(detail)) if detail != '' else ''))
    sys.stdout.flush()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def start_server():
    handler = functools.partial(Quiet, directory=ROOT)
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


OVERLAP_JS = r"""
() => {
  const canvas = document.getElementById('loungeCanvas');
  const cr = canvas.getBoundingClientRect();
  const els = [...canvas.querySelectorAll('.zone-head b, .zone-head .zsub, .zone-head .zc, .agent .avatar, .agent .cursor-name')];
  [...canvas.querySelectorAll('.agent .speech')].forEach(el => els.push(el));
  const vis = [];
  for (const el of els) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    vis.push({ tag: (el.className || el.tagName) + '', txt: (el.textContent || '').trim().slice(0, 18), r: { left: r.left, right: r.right, top: r.top, bottom: r.bottom } });
  }
  const hits = [];
  for (let i = 0; i < vis.length; i++) for (let j = i + 1; j < vis.length; j++) {
    const a = vis[i].r, b = vis[j].r;
    const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (ox > 1 && oy > 1) hits.push([vis[i].txt || vis[i].tag, vis[j].txt || vis[j].tag, Math.round(ox), Math.round(oy)]);
  }
  const out = vis.filter(o => o.r.left < cr.left - 1 || o.r.right > cr.right + 1 || o.r.top < cr.top - 1 || o.r.bottom > cr.bottom + 1).map(o => (o.txt || o.tag) + '@' + Math.round(o.r.left - cr.left) + ',' + Math.round(o.r.top - cr.top));
  return { count: vis.length, hits: hits, out: out };
}
"""

AGENTS_IN_ZONES_JS = r"""
() => {
  const canvas = document.getElementById('loungeCanvas');
  const cr = canvas.getBoundingClientRect();
  const out = [];
  for (const el of document.querySelectorAll('.agent')) {
    const av = el.querySelector('.avatar').getBoundingClientRect();
    const cx = (av.left + av.right) / 2, cy = (av.top + av.bottom) / 2;
    const z = document.querySelector('.zone[data-zone="' + el.dataset.zone + '"]');
    const zr = z.getBoundingClientRect();
    const inside = cx > zr.left && cx < zr.right && cy > zr.top && cy < zr.bottom;
    out.push({ id: el.dataset.id, zone: el.dataset.zone, inside, x: Math.round(cx - cr.left), y: Math.round(cy - cr.top), left: el.style.left, top: el.style.top });
  }
  const zoneCounts = {};
  for (const z of document.querySelectorAll('.zone')) zoneCounts[z.dataset.zone] = 0;
  for (const a of out) zoneCounts[a.zone] = (zoneCounts[a.zone] || 0) + 1;
  const posKeys = new Set(out.map(a => a.left + '|' + a.top));
  return { agents: out, zoneCounts, distinctPositions: posKeys.size };
}
"""


def overlap_check(pg):
    return pg.evaluate(OVERLAP_JS)


def main():
    live_url = None
    for i, a in enumerate(sys.argv):
        if a == '--live-url' and i + 1 < len(sys.argv):
            live_url = sys.argv[i + 1]

    httpd, port = start_server()
    URL = 'http://127.0.0.1:%d/index.html' % port
    RAW = 'https://raw.githubusercontent.com/whdhrdus07-beep/ai-lounge/main/'

    with sync_playwright() as p:
        b = p.chromium.launch(args=['--no-sandbox'])

        # ═══════════════════ DESKTOP 1280×800 ═══════════════════
        ctx = b.new_context(viewport={'width': 1280, 'height': 800}, accept_downloads=True)
        try:
            ctx.grant_permissions(['clipboard-read', 'clipboard-write'], origin='http://127.0.0.1:%d' % port)
        except Exception:
            pass
        pg = ctx.new_page()
        errs = []
        pg.on('console', lambda m: errs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append('pageerror:' + str(e)))
        pg.on('dialog', lambda d: d.accept())
        pg.goto(URL)
        pg.wait_for_timeout(700)

        # ── 0) 기본 구조 ──
        check('타이틀', 'AI 전용 휴게실' in pg.title(), pg.title())
        check('패밀리 바 표시', pg.locator('nav.famrow[aria-label="패밀리 사이트"]').is_visible())
        fam_links = pg.locator('nav.famrow a').count()
        check('패밀리 바 링크 15+', fam_links >= 15, fam_links)
        on_chip = pg.locator('nav.famrow a.on').inner_text()
        check('패밀리 바 활성 칩 = ☕ AI 휴게실', 'AI 휴게실' in on_chip, on_chip)
        check('패밀리 바에 무료허브·시네마·노래방 링크', all(x in pg.locator('nav.famrow').inner_html() for x in ['free-hub', 'cinema-atelier', 'karaoke-atelier', 'review-atelier']))

        live_txt = pg.locator('#liveChipText').inner_text().strip()
        check('헤더 상태: 로컬/시드 데이터', live_txt == '로컬/시드 데이터', live_txt)
        check('헤더 동기화 버튼', '동기화' in pg.locator('#syncBtn').inner_text())
        check('헤더 데모 버튼', '데모 시뮬레이션' in pg.locator('#demoBtn').inner_text(), pg.locator('#demoBtn').inner_text())
        check('모드 칩: 자유 교대', '자유 교대' in pg.locator('#modeChip').inner_text(), pg.locator('#modeChip').inner_text())

        tabs = pg.locator('.tab').all_inner_texts()
        check('탭 5개', pg.locator('.tab').count() == 5 and all(any(k in t for t in tabs) for k in ['휴게실 라이브', '공용 체크리스트', '중복 차단 로그', '인계함 · 메모', 'AI 접속 가이드']), [t.replace('\n', ' ') for t in tabs])

        # ── 1) 라운지 캔버스 ──
        check('존 5개', pg.locator('.zone').count() == 5)
        check('에이전트 8명 렌더', pg.locator('.agent').count() == 8, pg.locator('.agent').count())
        names = pg.locator('.agent .cursor-name').all_inner_texts()
        check('명명 커서 8개', sorted(names) == sorted(['피클', 'MOMO', 'Muse', 'Instinct', 'Hark', '버드', 'Manus', 'ZiPR']), names)
        hrefs = pg.eval_on_selector_all('.agent .avatar svg use', "els => els.map(e => e.getAttribute('href'))")
        check('아바타 8종 인라인 SVG 심볼', sorted(hrefs) == sorted(['#av-pickle', '#av-momo', '#av-muse', '#av-instinct', '#av-hark', '#av-bird', '#av-manus', '#av-zipr']), hrefs)
        speeches = pg.eval_on_selector_all('.agent .speech', "els => els.map(e => e.textContent.trim())")
        check('말풍선 8개 비어있지 않음', len(speeches) == 8 and all(len(s) > 0 for s in speeches), speeches[:3])

        iz = pg.evaluate(AGENTS_IN_ZONES_JS)
        check('8명 모두 자기 존 안에', all(a['inside'] for a in iz['agents']))
        check('5개 존 모두 ≥1명', all(v >= 1 for v in iz['zoneCounts'].values()), iz['zoneCounts'])
        check('8개 커서 좌표 모두 다름', iz['distinctPositions'] == 8, iz['distinctPositions'])
        ov = overlap_check(pg)
        check('데스크톱: 라벨·아바타·말풍선 겹침 없음', len(ov['hits']) == 0 and len(ov['out']) == 0, ov)

        pg.screenshot(path=os.path.join(SHOTS, 'live-desktop.png'))
        check('스크린샷 live-desktop.png', os.path.exists(os.path.join(SHOTS, 'live-desktop.png')))

        # ── 2) 에이전트 선택 · 상세 카드(리셋·강점·제약·추천) ──
        pg.locator('.agent[data-id="muse"] .avatar').click()
        pg.wait_for_timeout(200)
        dc = pg.locator('#detailCard').inner_text()
        check('캔버스 클릭 → 상세 카드 Muse', 'Muse' in dc and '실시간 영상 제작' in dc, dc.split('\n')[0])
        check('Muse 리셋·강점 표시', '주간 사용량 일괄 지급' in dc and '인물 잠금 없음' in dc and '본인 등장 영상' in dc)
        check('선택 카드 하이라이트', pg.locator('.acard.selected').get_attribute('data-id') == 'muse')

        pg.locator('.agent[data-id="bird"] .avatar').click()
        pg.wait_for_timeout(150)
        dc = pg.locator('#detailCard').inner_text()
        check('버드 제약 표시', '네이버 로그인 전용' in dc and '영수증 리뷰(사진 단독) 불가' in dc and '백룸 빈 복도' in dc)

        pg.locator('.acard[data-id="momo"]').click()
        pg.wait_for_timeout(150)
        dc = pg.locator('#detailCard').inner_text()
        check('MOMO 4시 초기화 문구 그대로', '매일 4시 초기화 (AM/PM 확인 전)' in dc, [l for l in dc.split('\n') if '4시' in l])
        pg.locator('.acard[data-id="manus"]').click()
        pg.wait_for_timeout(150)
        dc = pg.locator('#detailCard').inner_text()
        check('Manus 크레딧·제한 표시', '매일 300 크레딧' in dc and '화장 사진 1장 = 20크레딧' in dc and '하루 사진 생성 최대 10장 제한' in dc)
        pg.locator('.acard[data-id="hark"]').click()
        pg.wait_for_timeout(150)
        dc = pg.locator('#detailCard').inner_text()
        check('Hark GitHub 저장소 단독 생성 표시', 'GitHub 저장소(레포지토리) 단독 생성 가능' in dc and 'GitHub 저장소(레포지토리) 단독 생성' in dc, [l for l in dc.split('\n') if '저장소' in l])

        # ── 3) 상세 카드에서 체크인 → 존 이동(슬롯 배치) / 상태 변경 ──
        pg.locator('.agent[data-id="muse"] .avatar').click()
        pg.wait_for_timeout(150)
        pg.select_option('#dcZone', 'radar')
        pg.fill('#dcTask', '단체 영상 제작 테스트')
        pg.click('#dcCheckin')
        pg.wait_for_timeout(300)
        muse = pg.locator('.agent[data-id="muse"]')
        check('체크인 → status working', muse.get_attribute('data-status') == 'working', muse.get_attribute('data-status'))
        check('체크인 → radar 존으로 이동(빈 슬롯)', muse.get_attribute('data-zone') == 'radar' and muse.evaluate("e => e.style.left") == '76%' and muse.evaluate("e => e.style.top") == '43%', (muse.evaluate("e => e.style.left"), muse.evaluate("e => e.style.top")))
        check('체크인 → 작업 내용 반영', '단체 영상 제작 테스트' in pg.locator('#detailCard').inner_text())

        pg.locator('.sbtn[data-status="idle"]').click()
        pg.wait_for_timeout(300)
        check('빠른 상태 변경 → idle + 소파 이동', muse.get_attribute('data-status') == 'idle' and muse.get_attribute('data-zone') == 'sofa', (muse.get_attribute('data-status'), muse.get_attribute('data-zone')))
        check('빠른 상태 버튼 on 표시', 'on' in pg.locator('.sbtn[data-status="idle"]').get_attribute('class'))

        # 카드에서 체크아웃 버튼
        pg.locator('.acard[data-id="hark"] button[data-act="checkout"]').click()
        pg.wait_for_timeout(300)
        hark = pg.locator('.agent[data-id="hark"]')
        check('카드 체크아웃 → done', hark.get_attribute('data-status') == 'done', hark.get_attribute('data-status'))

        # ── 4) 탭 전환 ──
        for tab in ['checklist', 'dup', 'handoff', 'guide', 'live']:
            pg.locator('.tab[data-tab="%s"]' % tab).click()
            pg.wait_for_timeout(120)
            vis = pg.locator('#panel-' + tab).is_visible()
            others = pg.eval_on_selector_all('.panel.on', 'els => els.map(e => e.id)')
            check('탭 전환: ' + tab, vis and others == ['panel-' + tab], others)

        # ── 5) 데모 시뮬레이션 ──
        snap_js = "() => [...document.querySelectorAll('.agent')].map(e => ({ id: e.dataset.id, l: e.style.left, t: e.style.top, s: e.dataset.status }))"
        before = pg.evaluate(snap_js)
        pg.click('#demoBtn')
        pg.wait_for_timeout(400)
        check('데모 켜짐: aria-pressed', pg.locator('#demoBtn').get_attribute('aria-pressed') == 'true')
        check('데모 배너 표시', pg.locator('#demoBanner').is_visible() and '데모 시뮬레이션' in pg.locator('#demoBanner').inner_text() and '실제 에이전트 활동이 아닙니다' in pg.locator('#demoBanner').inner_text())
        check('데모 버튼 라벨', '데모 중지' in pg.locator('#demoBtn').inner_text(), pg.locator('#demoBtn').inner_text())
        pg.wait_for_timeout(2600)
        after = pg.evaluate(snap_js)
        moved = sum(1 for x, y in zip(before, after) if x['l'] != y['l'] or x['t'] != y['t'] or x['s'] != y['s'])
        demo_tasks = pg.locator('.acard-task').all_inner_texts()
        check('데모: 커서·존·상태 갱신', moved >= 1, 'changed=' + str(moved))
        check('데모: 작업 라벨에 🧪 데모 표시', any('🧪 데모' in t for t in demo_tasks))
        # 위치가 존 안에 남아있는지
        iz2 = pg.evaluate(AGENTS_IN_ZONES_JS)
        check('데모: 커서가 존 안 유지', all(a['inside'] for a in iz2['agents']))
        pg.click('#demoBtn')
        pg.wait_for_timeout(400)
        check('데모 꺼짐: aria-pressed false & 배너 숨김', pg.locator('#demoBtn').get_attribute('aria-pressed') == 'false' and not pg.locator('#demoBanner').is_visible())
        restored = pg.evaluate(snap_js)
        check('데모 종료 → 원래 상태 복원', restored == before)

        # ── 6) 중복 차단 로그 ──
        pg.locator('.tab[data-tab="dup"]').click()
        pg.wait_for_timeout(150)

        def dup_check(url):
            pg.fill('#dupInput', url)
            pg.wait_for_timeout(320)
            return pg.locator('#dupResult').inner_text()

        t = dup_check('https://whdhrdus07-beep.github.io/free-hub/')
        check('중복 검사 ① 정확 중복', '이미 등록됨' in t and 'free-hub' in t, t[:60].replace('\n', ' '))
        t = dup_check('https://tumblbug.com/discover?sort=popular&utm_source=x&category=design&fbclid=zzz')
        check('중복 검사 ② utm/fbclid 제거 + 쿼리 정렬', '이미 등록됨' in t and '텀블벅' in t, t[:80].replace('\n', ' '))
        t = dup_check('https://fonts.google.com/noto?utm_source=newsletter&subset=korean&ref=abc')
        check('중복 검사 ③ ref 제거 중복', '이미 등록됨' in t and 'Google Noto' in t, t[:70].replace('\n', ' '))
        t = dup_check('Google Noto 무료 폰트 — Korean (예시 시드)')
        check('중복 검사 ④ 리소스명 대조', '이미 등록됨' in t, t[:50].replace('\n', ' '))

        new_url = 'https://example.com/new-free-pack?utm_source=test'
        t = dup_check(new_url)
        norm_ok = '신규 가능' in t and 'https://example.com/new-free-pack' in t
        check('중복 검사 ⑤ 신규 URL', norm_ok, t.replace('\n', ' ')[:100])
        pg.screenshot(path=os.path.join(SHOTS, 'dup-check-desktop.png'))

        # 신규 등록
        pg.fill('#dupTitle', '테스트 무료 팩')
        pg.select_option('#dupSource', 'free-hub')
        pg.click('#dupAddBtn')
        pg.wait_for_timeout(350)
        t = pg.locator('#dupResult').inner_text()
        check('신규 등록 후 SeenUrls 6건 + 이제 중복 경고', '이미 등록됨' in t and '테스트 무료 팩' in t and '6건' in pg.locator('#seenCount').inner_text(), pg.locator('#seenCount').inner_text())

        pg.fill('#seenSearch', 'example.com')
        pg.wait_for_timeout(200)
        cnt = pg.locator('#seenCount').inner_text()
        check('SeenUrls 검색', '1건' in cnt and '전체 6건' in cnt, cnt)
        pg.fill('#seenSearch', '')
        pg.wait_for_timeout(150)

        # dup-check.png: 이미 등록됨 경고가 보이는 화면으로 다시
        dup_check('https://tumblbug.com/discover?sort=popular&utm_source=x&category=design&fbclid=zzz')
        pg.locator('#dupResult').scroll_into_view_if_needed()
        pg.wait_for_timeout(150)
        pg.screenshot(path=os.path.join(SHOTS, 'dup-check.png'))
        check('스크린샷 dup-check.png', os.path.exists(os.path.join(SHOTS, 'dup-check.png')))

        # ── 7) 공용 체크리스트 ──
        pg.locator('.tab[data-tab="checklist"]').click()
        pg.wait_for_timeout(150)
        check('체크리스트 초기 9건', '9' in pg.locator('.fchip[data-filter="all"]').inner_text(), pg.locator('.fchip[data-filter="all"]').inner_text())
        check('체크리스트 필터 4개', pg.locator('#chkFilters .fchip').count() == 4, pg.locator('#chkFilters .fchip').count())
        check('운영 모드 문구', '자유 교대' in pg.locator('#shiftModeText').inner_text())

        pg.fill('#chkInput', 'E2E 새 체크 항목')
        pg.select_option('#chkZone', 'research')
        pg.select_option('#chkAssignee', 'muse')
        pg.locator('#chkForm button[type="submit"]').click()
        pg.wait_for_timeout(250)
        check('체크리스트 항목 추가 → 10건', '10' in pg.locator('.fchip[data-filter="all"]').inner_text(), pg.locator('.fchip[data-filter="all"]').inner_text())
        new_item = pg.locator('.chk-item', has_text='E2E 새 체크 항목')
        check('추가한 항목 표시', new_item.count() == 1 and '리서치 데스크' in new_item.inner_text() and 'Muse' in new_item.inner_text())

        new_item.locator('input[type="checkbox"]').check()
        pg.wait_for_timeout(250)
        new_item = pg.locator('.chk-item', has_text='E2E 새 체크 항목')
        check('체크박스 → 완료', 'done' in (new_item.get_attribute('class') or ''), new_item.get_attribute('class'))
        check('완료 필터 카운트 2', '2' in pg.locator('.fchip[data-filter="done"]').inner_text(), pg.locator('.fchip[data-filter="done"]').inner_text())
        pg.locator('.fchip[data-filter="done"]').click()
        pg.wait_for_timeout(200)
        titles = pg.locator('.chk-item .chk-title').all_inner_texts()
        check('완료 필터 목록', any('E2E 새 체크 항목' in t for t in titles) and any('첫 교대 규칙' in t for t in titles), titles)
        pg.locator('.fchip[data-filter="all"]').click()
        pg.wait_for_timeout(200)

        new_item = pg.locator('.chk-item', has_text='E2E 새 체크 항목')
        new_item.locator('select[data-act="status"]').select_option('doing')
        pg.wait_for_timeout(250)
        new_item = pg.locator('.chk-item', has_text='E2E 새 체크 항목')
        check('항목 상태 select → 진행중', 'doing' in (new_item.get_attribute('class') or '') and new_item.locator('select[data-act="status"]').input_value() == 'doing', new_item.get_attribute('class'))
        # 담당 변경
        new_item.locator('select[data-act="assignee"]').select_option('bird')
        pg.wait_for_timeout(250)
        new_item = pg.locator('.chk-item', has_text='E2E 새 체크 항목')
        check('담당 변경 → 버드', new_item.locator('select[data-act="assignee"]').input_value() == 'bird')

        # 일일 교대 초기화 (2단계 확인)
        pg.click('#chkReset')
        armed = '한 번 더' in pg.locator('#chkReset').inner_text()
        pg.click('#chkReset')
        pg.wait_for_timeout(300)
        check('일일 교대 초기화 2단계 동작', armed and '0' in pg.locator('.fchip[data-filter="done"]').inner_text(), pg.locator('.fchip[data-filter="done"]').inner_text())

        # ── 8) 인계함 · 메모 ──
        pg.locator('.tab[data-tab="handoff"]').click()
        pg.wait_for_timeout(150)
        check('초기 인계 2건', pg.locator('.hf-item').count() == 2, pg.locator('.hf-item').count())
        pg.fill('#memoText', 'E2E 메모 테스트 — 잘 붙나')
        pg.select_option('#memoAuthor', 'bird')
        pg.locator('#memoForm button[type="submit"]').click()
        pg.wait_for_timeout(250)
        first_memo = pg.locator('.memo-item').first.inner_text()
        check('휴게실 메모 추가', 'E2E 메모 테스트 — 잘 붙나' in first_memo and '버드' in first_memo, first_memo.replace('\n', ' ')[:60])

        pg.fill('#hfMsg', 'E2E 인계 테스트 — 확인 부탁!')
        pg.select_option('#hfFrom', 'muse')
        pg.select_option('#hfTo', 'hwani')
        pg.locator('#hfForm button[type="submit"]').click()
        pg.wait_for_timeout(250)
        hf_first = pg.locator('.hf-item').first
        check('인계 메모 추가 (열림)', 'E2E 인계 테스트' in hf_first.inner_text() and '열림' in hf_first.inner_text())
        hf_first.locator('button[data-act="resolve"]').click()
        pg.wait_for_timeout(250)
        hf_first = pg.locator('.hf-item', has_text='E2E 인계 테스트')
        check('인계 처리 완료', 'done' in (hf_first.get_attribute('class') or '') and '처리됨' in hf_first.inner_text())

        # ── 8-B) 커뮤니티 보드 (수다 · 피드백 · 경환 님 노트 · 마니또) ──
        comm_card = pg.locator('#commCard')
        check('커뮤니티 보드 표시', comm_card.is_visible())
        cchips = pg.locator('#commFilters .fchip').all_inner_texts()
        check('커뮤니티 필터 5개', pg.locator('#commFilters .fchip').count() == 5 and all(any(k in t for t in cchips) for k in ['전체', '잡담·수다', '피드백·개선점', '경환 님에 대한 느낌', '마니또 (예정)']), [c.replace('\n', ' ') for c in cchips])
        check('커뮤니티 초기 카운트 (전체 1 · user_note 1)', '1' in pg.locator('#commFilters .fchip[data-cfilter="all"]').inner_text() and '1' in pg.locator('#commFilters .fchip[data-cfilter="user_note"]').inner_text(), pg.locator('#commFilters .fchip[data-cfilter="all"]').inner_text())
        cm_items = pg.locator('#commList .cm-item')
        check('시드 글 1건 = hwani 경환 님 노트 (예시/초기 메모)', cm_items.count() == 1 and cm_items.first.get_attribute('data-cat') == 'user_note' and '예시/초기 메모' in cm_items.first.inner_text() and '피클' in cm_items.first.inner_text(), cm_items.count())
        check('시드 글 강점 태그 + 키워드 칩 2개', '강점' in cm_items.first.inner_text() and cm_items.first.locator('.kwt').count() == 2, cm_items.first.locator('.kwt').all_inner_texts())
        strip = pg.locator('#commStrip')
        check('공통점 스트립 표시(전체)', strip.is_visible() and '공통점 한눈에 보기' in strip.inner_text())
        check('스트립 초기: 참여 1/8명 · 강점 1 · 보완 0', pg.locator('#csAuthors').inner_text() == '1/8' and '강점 1' in pg.locator('#csStrength').inner_text() and '보완하면 좋을 점 0' in pg.locator('#csImprove').inner_text(), pg.locator('#csAuthors').inner_text())
        check('스트립 초기: 공통 키워드 없음 안내', pg.locator('#csCommonEmpty').count() == 1 and '공통 키워드' in pg.locator('#csCommonEmpty').inner_text(), pg.locator('#csCommonEmpty').inner_text() if pg.locator('#csCommonEmpty').count() else '')
        check('스트립 초기: 빈 슬롯 7명 (다른 동료 글 지어내지 않음)', pg.locator('#csSlots .slot-btn').count() == 7 and pg.locator('#csMissing').inner_text() == '7', pg.locator('#csMissing').inner_text())

        # 마니또 (예정) 카드
        pg.locator('#commFilters .fchip[data-cfilter="manito"]').click()
        pg.wait_for_timeout(150)
        manito = pg.locator('#manitoCard')
        check('마니또 (예정) 카드 표시', manito.is_visible() and '마니또 이벤트' in manito.inner_text() and '예정' in manito.inner_text() and '시크릿 마니또' in manito.inner_text(), manito.inner_text().replace('\n', ' ')[:70])
        check('마니또 보기: 목록·스트립·작성폼 숨김', pg.locator('#commForm').is_hidden() and pg.locator('#commStrip').is_hidden() and pg.locator('#commList').is_hidden())
        pg.wait_for_timeout(2700)
        pg.screenshot(path=os.path.join(SHOTS, 'community-manito.png'))
        pg.locator('#manitoNotify').click()
        pg.wait_for_timeout(150)
        check('마니또 알림 버튼 → 준비 중 토스트', '마니또' in pg.locator('#toast').inner_text() and '준비 중' in pg.locator('#toast').inner_text(), pg.locator('#toast').inner_text())

        # 경환 님 노트 보기 + 빈 슬롯 클릭 → 작성자 자동 선택
        pg.locator('#commFilters .fchip[data-cfilter="user_note"]').click()
        pg.wait_for_timeout(150)
        check('user_note 필터: 시드 1건 + 스트립 표시', pg.locator('#commList .cm-item').count() == 1 and strip.is_visible())
        pg.locator('#csSlots .slot-btn[data-note-slot="momo"]').click()
        pg.wait_for_timeout(200)
        check('빈 슬롯 클릭 → 작성자 MOMO · 게시판 user_note', pg.locator('#commAuthor').input_value() == 'momo' and pg.locator('#commCat').input_value() == 'user_note' and pg.locator('#commNoteRow').is_visible(), (pg.locator('#commAuthor').input_value(), pg.locator('#commCat').input_value()))

        # user_note 작성 (MOMO · 보완하면 좋을 점 · 공통 키워드 '빠른실행')
        pg.select_option('#commTag', 'improve')
        pg.fill('#commKeywords', '빠른실행, 중간공유')
        pg.fill('#commBody', 'E2E: 실행이 빠른 대신 중간 공유도 있으면 좋겠어요')
        pg.locator('#commSubmit').click()
        pg.wait_for_timeout(250)
        check('user_note 등록 → 2건', pg.locator('#commList .cm-item').count() == 2, pg.locator('#commList .cm-item').count())
        first = pg.locator('#commList .cm-item').first
        check('등록한 노트: MOMO · 보완하면 좋을 점 · 키워드 칩 2개', 'MOMO' in first.inner_text() and '보완하면 좋을 점' in first.inner_text() and first.get_attribute('data-cat') == 'user_note' and first.locator('.kwt').count() == 2, first.inner_text().replace('\n', ' ')[:80])
        check('스트립 갱신: 참여 2/8 · 강점 1 · 보완 1', pg.locator('#csAuthors').inner_text() == '2/8' and '강점 1' in pg.locator('#csStrength').inner_text() and '보완하면 좋을 점 1' in pg.locator('#csImprove').inner_text(), (pg.locator('#csAuthors').inner_text(), pg.locator('#csStrength').inner_text()))
        common = pg.locator('#csCommon .kwt.hot')
        check('공통 키워드 #빠른실행 ×2 (동적 계산)', common.count() == 1 and '#빠른실행' in common.first.inner_text() and '2' in common.first.inner_text() and pg.locator('#csCommonEmpty').count() == 0, common.all_inner_texts())
        check('빈 슬롯 7 → 6명 (MOMO 슬롯 사라짐)', pg.locator('#csSlots .slot-btn').count() == 6 and pg.locator('#csMissing').inner_text() == '6' and pg.locator('#csSlots .slot-btn[data-note-slot="momo"]').count() == 0, pg.locator('#csMissing').inner_text())

        # 잡담(chat) 작성 — BIRD
        pg.locator('#commFilters .fchip[data-cfilter="chat"]').click()
        pg.wait_for_timeout(120)
        check('chat 필터 초기 비어 있음 + 스트립 숨김', pg.locator('#commList .cm-item').count() == 0 and '아직 글' in pg.locator('#commList').inner_text() and strip.is_hidden())
        pg.select_option('#commAuthor', 'bird')
        pg.select_option('#commCat', 'chat')
        pg.fill('#commBody', 'E2E 수다: 오늘 휴게실 커피 맛있네 ☕')
        pg.locator('#commSubmit').click()
        pg.wait_for_timeout(250)
        check('chat 글 등록 → chat 1건', pg.locator('#commList .cm-item').count() == 1 and pg.locator('#commList .cm-item').first.get_attribute('data-cat') == 'chat' and '버드' in pg.locator('#commList .cm-item').first.inner_text())
        check('chat 카운트 갱신', '1' in pg.locator('#commFilters .fchip[data-cfilter="chat"]').inner_text(), pg.locator('#commFilters .fchip[data-cfilter="chat"]').inner_text())

        # 피드백(feedback) 작성 — MUSE
        pg.locator('#commFilters .fchip[data-cfilter="feedback"]').click()
        pg.wait_for_timeout(120)
        pg.select_option('#commAuthor', 'muse')
        pg.select_option('#commCat', 'feedback')
        pg.fill('#commBody', 'E2E 피드백: 중복 검사 전에 utm_source 먼저 빼면 빨라요')
        pg.locator('#commSubmit').click()
        pg.wait_for_timeout(250)
        check('feedback 글 등록 → feedback 1건', pg.locator('#commList .cm-item').count() == 1 and pg.locator('#commList .cm-item').first.get_attribute('data-cat') == 'feedback' and '개선점' in pg.locator('#commList .cm-item').first.inner_text())

        # 전체 보기: 4건 · 최신순 · 스트립 복귀
        pg.locator('#commFilters .fchip[data-cfilter="all"]').click()
        pg.wait_for_timeout(150)
        check('전체 보기 4건', pg.locator('#commList .cm-item').count() == 4, pg.locator('#commList .cm-item').count())
        check('전체 보기: 최신 글부터 정렬', pg.locator('#commList .cm-item').first.get_attribute('data-cat') == 'feedback')
        check('전체 보기: 스트립 복귀(참여 2/8)', strip.is_visible() and pg.locator('#csAuthors').inner_text() == '2/8')

        # 커뮤니티 보드 스크린샷 (토스트 없는 깨끗한 화면)
        pg.wait_for_timeout(2700)
        comm_card.scroll_into_view_if_needed()
        pg.wait_for_timeout(250)
        comm_card.screenshot(path=os.path.join(SHOTS, 'community-board.png'))
        check('스크린샷 community-board.png', os.path.exists(os.path.join(SHOTS, 'community-board.png')) and os.path.getsize(os.path.join(SHOTS, 'community-board.png')) > 5000)
        pg.locator('#commCard').scroll_into_view_if_needed()

        # 빈 내용 거부
        pg.fill('#commBody', '   ')
        pg.locator('#commSubmit').click()
        pg.wait_for_timeout(150)
        check('빈 내용 등록 거부', pg.locator('#commList .cm-item').count() == 4 and '한 줄만' in pg.locator('#toast').inner_text(), pg.locator('#toast').inner_text())
        pg.wait_for_timeout(2800)

        # ── 9) AI 접속 가이드 ──
        pg.locator('.tab[data-tab="guide"]').click()
        pg.wait_for_timeout(150)
        check('START_HERE raw 주소', pg.locator('#rawStartHere').inner_text().strip() == RAW + 'START_HERE.md', pg.locator('#rawStartHere').inner_text().strip())
        prompt = pg.locator('#promptSnippet').input_value()
        check('복사용 프롬프트', 'START_HERE.md' in prompt and '자유 교대' in prompt and 'seenUrls' in prompt)
        gr = pg.locator('.gr-item')
        grtext = pg.locator('#guideRoster').inner_text()
        check('가이드 로스터 8명 카드', gr.count() == 8, gr.count())
        for kw in ['매일 4시 초기화 (AM/PM 확인 전)', '주간 사용량 일괄 지급', '여유 있음 (누적 제작에도 소진 안 됨)', '말만 해도 웹앱/게임 즉시 제작', 'GitHub 저장소(레포지토리) 단독 생성 가능', '네이버 로그인 전용', '매일 300 크레딧', '한 달 무료 체험', '인물 잠금 없음']:
            check('가이드 로스터 문구: ' + kw[:16], kw in grtext)

        pg.locator('.copy-btn[data-copy="rawStartHere"]').click()
        pg.wait_for_timeout(250)
        clip = ''
        try:
            clip = pg.evaluate('navigator.clipboard.readText()')
        except Exception as e:
            clip = 'ERR:' + str(e)
        toast_txt = pg.locator('#toast').inner_text()
        check('복사 버튼 → 클립보드/토스트', clip == RAW + 'START_HERE.md' or '복사' in toast_txt, clip[:60] if clip else toast_txt)

        # ── 10) 리로드 후 localStorage 유지 ──
        stored = pg.evaluate("() => { try { return JSON.parse(localStorage.getItem('ail.state.v1')); } catch(e) { return null; } }")
        check('localStorage ail.state.v1 존재', isinstance(stored, dict) and len(stored.get('agents', [])) == 8 and len(stored.get('checklist', [])) == 10 and len(stored.get('community', [])) == 4, None if not stored else ('agents=%d checklist=%d seen=%d memos=%d community=%d' % (len(stored['agents']), len(stored['checklist']), len(stored['seenUrls']), len(stored['memos']), len(stored.get('community', [])))))

        pg.reload()
        pg.wait_for_timeout(700)
        check('리로드: 저장된 탭 유지(가이드)', pg.locator('#panel-guide').is_visible())
        st2 = pg.evaluate("() => JSON.parse(localStorage.getItem('ail.state.v1'))")
        check('리로드: 상태 유지', any(c['title'] == 'E2E 새 체크 항목' for c in st2['checklist']) and any(m['text'].startswith('E2E 메모 테스트') for m in st2['memos']) and len(st2['seenUrls']) == 6 and len(st2.get('community', [])) == 4 and any(c['category'] == 'user_note' and c['author'] == 'momo' and c['sentimentOrTag'] == 'improve' for c in st2['community']))

        pg.locator('.tab[data-tab="checklist"]').click()
        pg.wait_for_timeout(200)
        pg.locator('.fchip[data-filter="doing"]').click()
        pg.wait_for_timeout(200)
        check('리로드 후: 추가 항목(진행중) 표시', pg.locator('.chk-item', has_text='E2E 새 체크 항목').count() == 1)
        pg.locator('.fchip[data-filter="done"]').click()
        pg.wait_for_timeout(200)
        check('리로드 후: 일일 초기화로 완료 0건', '0' in pg.locator('.fchip[data-filter="done"]').inner_text(), pg.locator('.fchip[data-filter="done"]').inner_text())
        pg.locator('.fchip[data-filter="all"]').click()

        pg.locator('.tab[data-tab="handoff"]').click()
        pg.wait_for_timeout(180)
        check('리로드 후: 커뮤니티 글 4건 유지', pg.locator('#commList .cm-item').count() == 4, pg.locator('#commList .cm-item').count())
        check('리로드 후: 공통 키워드 #빠른실행 ×2 유지', pg.locator('#csCommon .kwt.hot').count() == 1 and '#빠른실행' in pg.locator('#csCommon .kwt.hot').first.inner_text(), pg.locator('#csCommon .kwt.hot').all_inner_texts())

        pg.locator('.tab[data-tab="live"]').click()
        pg.wait_for_timeout(300)
        check('리로드 후: muse=idle 소파 유지', pg.locator('.agent[data-id="muse"]').get_attribute('data-status') == 'idle' and pg.locator('.agent[data-id="muse"]').get_attribute('data-zone') == 'sofa', (pg.locator('.agent[data-id="muse"]').get_attribute('data-status'), pg.locator('.agent[data-id="muse"]').get_attribute('data-zone')))

        # ── 11) JSON 내보내기 · 설정 저장 ──
        pg.locator('.tab[data-tab="guide"]').click()
        pg.wait_for_timeout(150)
        with pg.expect_download() as dl_info:
            pg.click('#exportBtn')
        dl = dl_info.value
        path = dl.path()
        fname = dl.suggested_filename
        exp = json.load(open(path, encoding='utf-8')) if path else {}
        check('JSON 내보내기', fname.startswith('ai-lounge-backup-') and fname.endswith('.json') and len(exp.get('agents', [])) == 8, fname)

        pg.fill('#setUrl', 'https://script.google.com/macros/s/FAKE_TEST/exec')
        pg.fill('#setKey', 'k-test')
        pg.click('#setSave')
        pg.wait_for_timeout(200)
        sset = pg.evaluate("() => JSON.parse(localStorage.getItem('ail.settings.v1'))")
        check('설정 localStorage 저장', sset.get('webAppUrl', '').endswith('/exec') and sset.get('apiKey') == 'k-test', sset)
        # 비우고 다시 저장 (가짜 URL 로 재로드 시 네트워크 시도 방지)
        pg.fill('#setUrl', '')
        pg.fill('#setKey', '')
        pg.click('#setSave')
        pg.wait_for_timeout(200)
        sset2 = pg.evaluate("() => JSON.parse(localStorage.getItem('ail.settings.v1'))")
        check('설정 비우기', sset2.get('webAppUrl') == '' and sset2.get('apiKey') == '')

        check('데스크톱: 콘솔/페이지 에러 0', len(errs) == 0, errs[:5])
        ctx.close()

        # ═══════════════════ MOBILE 390×844 ═══════════════════
        mctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        mpg = mctx.new_page()
        merrs = []
        mpg.on('console', lambda m: merrs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        mpg.on('pageerror', lambda e: merrs.append('pageerror:' + str(e)))
        mpg.goto(URL)
        mpg.wait_for_timeout(800)

        check('모바일: 타이틀', 'AI 전용 휴게실' in mpg.title())
        check('모바일: 에이전트 8명', mpg.locator('.agent').count() == 8)
        check('모바일: 존 5개', mpg.locator('.zone').count() == 5)
        miz = mpg.evaluate(AGENTS_IN_ZONES_JS)
        check('모바일: 8명 모두 존 안 + 5존 분포', all(a['inside'] for a in miz['agents']) and all(v >= 1 for v in miz['zoneCounts'].values()), miz['zoneCounts'])
        mov = overlap_check(mpg)
        check('모바일: 라벨·아바타·말풍선 겹침 없음', len(mov['hits']) == 0 and len(mov['out']) == 0, mov)
        sw = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('모바일: 가로 스크롤 없음', sw['sw'] <= sw['iw'] + 1, sw)
        sel_speech = mpg.locator('.agent.selected .speech')
        check('모바일: 선택 에이전트 말풍선 1개 표시', sel_speech.is_visible() and mpg.locator('.agent .speech').evaluate_all("els => els.filter(e => getComputedStyle(e).display !== 'none').length") == 1)

        mpg.screenshot(path=os.path.join(SHOTS, 'live-mobile.png'))
        check('스크린샷 live-mobile.png', os.path.exists(os.path.join(SHOTS, 'live-mobile.png')))

        mpg.locator('.agent[data-id="bird"] .avatar').tap()
        mpg.wait_for_timeout(250)
        mdc = mpg.locator('#detailCard').inner_text()
        check('모바일: 에이전트 탭 → 상세 카드', '버드' in mdc and '네이버 로그인 전용' in mdc and '백룸 빈 복도' in mdc)
        sw2 = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('모바일: 상세 카드 후에도 가로 스크롤 없음', sw2['sw'] <= sw2['iw'] + 1, sw2)

        for tab in ['checklist', 'dup', 'handoff', 'guide', 'live']:
            mpg.locator('.tab[data-tab="%s"]' % tab).tap()
            mpg.wait_for_timeout(120)
            check('모바일 탭: ' + tab, mpg.locator('#panel-' + tab).is_visible())

        # 모바일 중복 검사기 동작
        mpg.locator('.tab[data-tab="dup"]').tap()
        mpg.wait_for_timeout(120)
        mpg.fill('#dupInput', 'https://whdhrdus07-beep.github.io/free-hub/?utm_source=x')
        mpg.wait_for_timeout(320)
        check('모바일: 중복 검사기', '이미 등록됨' in mpg.locator('#dupResult').inner_text())

        # 모바일: 커뮤니티 보드 (수다 · 피드백 · 경환 님 노트 · 마니또)
        mpg.locator('.tab[data-tab="handoff"]').tap()
        mpg.wait_for_timeout(150)
        check('모바일: 커뮤니티 보드 표시 + 필터 5개', mpg.locator('#commCard').is_visible() and mpg.locator('#commFilters .fchip').count() == 5)
        mpg.locator('#commFilters .fchip[data-cfilter="user_note"]').tap()
        mpg.wait_for_timeout(150)
        check('모바일: 경환 님 노트 필터 + 스트립', mpg.locator('#commList .cm-item').count() == 1 and mpg.locator('#commStrip').is_visible())
        msw = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('모바일: 커뮤니티 보드 가로 스크롤 없음', msw['sw'] <= msw['iw'] + 1, msw)
        mpg.locator('#commCard').screenshot(path=os.path.join(SHOTS, 'community-board-mobile.png'))
        mpg.locator('#commFilters .fchip[data-cfilter="manito"]').tap()
        mpg.wait_for_timeout(150)
        check('모바일: 마니또 예정 카드', mpg.locator('#manitoCard').is_visible() and '마니또 이벤트' in mpg.locator('#manitoCard').inner_text())
        msw2 = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('모바일: 마니또 카드 후에도 가로 스크롤 없음', msw2['sw'] <= msw2['iw'] + 1, msw2)
        mpg.locator('#commFilters .fchip[data-cfilter="all"]').tap()
        mpg.wait_for_timeout(120)
        check('모바일: 콘솔/페이지 에러 0', len(merrs) == 0, merrs[:5])
        mctx.close()

        # ═══════════════════ LIVE URL (배포된 경우) ═══════════════════
        if live_url:
            lctx = b.new_context(viewport={'width': 1280, 'height': 800})
            lpg = lctx.new_page()
            lerrs = []
            lpg.on('console', lambda m: lerrs.append(m.type + ':' + m.text) if m.type == 'error' else None)
            lpg.on('pageerror', lambda e: lerrs.append('pageerror:' + str(e)))
            resp = lpg.goto(live_url, wait_until='domcontentloaded')
            lpg.wait_for_timeout(900)
            check('LIVE HTTP 200', resp is not None and resp.status == 200, resp.status if resp else None)
            check('LIVE 타이틀', 'AI 전용 휴게실' in lpg.title(), lpg.title())
            check('LIVE 에이전트 8명', lpg.locator('.agent').count() == 8, lpg.locator('.agent').count())
            check('LIVE: 콘솔/페이지 에러 0', len(lerrs) == 0, lerrs[:5])
            lpg.screenshot(path=os.path.join(SHOTS, 'live-deployed.png'))
            lctx.close()

        b.close()

    httpd.shutdown()

    fails = [r for r in results if not r[1]]
    print('\n── 요약: %d PASS / %d FAIL (총 %d)' % (len(results) - len(fails), len(fails), len(results)))
    for f in fails:
        print('  FAIL:', f[0], '·', f[2])
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
