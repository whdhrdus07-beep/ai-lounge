#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""☕ AI 전용 휴게실 v1.5 — 사람 동료 `owner` (경환 (화니)·화니(나)) 캔버스 아바타 + 자유 드래그 E2E.
① 캔버스에 AI 8명 + owner 표시(초기 소파 빈 슬롯 · 겹침 없음 · AI 카운트 8명 기준 유지)
② owner 마우스 드래그 이동 (5px 클릭 임계값 · dragging/grabbing 효과 · 소파→빌드실 구역 판별 · 클램프 · 토스트)
   + 라이브 연동: 서버(lounge-sync.gs)가 owner 커서를 거절해도 조용히 로컬 위치 유지 (실제 gs와 같은 거절 응답 모의)
③ 새로고침 후 위치 유지 (syncNow 병합 후에도 owner 자리 그대로)
④ owner 클릭 → 미니 상세 카드 (현재 구역 · 한 줄 말풍선 실시간 수정 · 상태 idle/working/done · 새로고침 유지)
   AI 아바타 클릭 → 기존 상세 카드 동작 그대로
⑤ AI 8명 카운트/로스터/가이드/스트립 N/8 유지 · 체크리스트 담당 AI 8명만
⑥ 모바일 390px 가로 스크롤 0 · 터치(CDP touch) 드래그 이동 · 탭으로 미니 카드 열기
⑦ 콘솔/페이지 에러 0건 (데스크톱·모바일)
실행: LD_LIBRARY_PATH=/workspace/.aptwork/jslibs/usr/lib/x86_64-linux-gnu python3 tools/e2e_v15_owner_drag.py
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


class StrictLounge(MockLounge):
    """실제 apps-script/lounge-sync.gs 처럼 로스터에 없는 owner 커서는 거절(ok:false)하는 모의 서버."""
    def post(self, body):
        if body.get('action') == 'cursor' and str(body.get('id')) == 'owner':
            with self.lock:
                self.uploads.append(body)
            if body.get('apiKey') != API_KEY:
                return {'ok': False, 'error': 'API_KEY가 필요합니다. (apiKey)'}
            return {'ok': False, 'error': '로스터에 없는 에이전트입니다: owner'}
        return super().post(body)


def opt_first(pg, sel):
    return pg.evaluate("""(s) => { const el = document.querySelector(s); if (!el || !el.options.length) return null; return { value: el.options[0].value, text: el.options[0].textContent, count: el.options.length }; }""", sel)


def owner_center(pg):
    b = pg.locator('#ownerPeer .avatar').bounding_box()
    return (b['x'] + b['width'] / 2.0, b['y'] + b['height'] / 2.0)


def mouse_drag(pg, sx, sy, tx, ty, steps=12, mid_check=None):
    pg.mouse.move(sx, sy)
    pg.mouse.down()
    pg.wait_for_timeout(30)
    for i in range(1, steps + 1):
        x = sx + (tx - sx) * i / steps
        y = sy + (ty - sy) * i / steps
        pg.mouse.move(x, y)
        pg.wait_for_timeout(14)
        if mid_check and i == max(1, steps // 2):
            mid_check()
    pg.mouse.up()
    pg.wait_for_timeout(140)


def owner_local(pg):
    return pg.evaluate("() => { try { return JSON.parse(localStorage.getItem('ail.owner.v1') || 'null'); } catch(e){ return null; } }")


OVERLAP_JS = r"""
() => {
  const canvas = document.getElementById('loungeCanvas');
  const cr = canvas.getBoundingClientRect();
  const groupOf = (el) => el.closest('#ownerPeer') ? 'owner' : (el.closest('.agent') ? 'agent' : 'zone');
  const els = [];
  const push = (sel, label) => document.querySelectorAll(sel).forEach(el => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return;
    els.push({ group: groupOf(el), label: label, r: { l: r.left, t: r.top, r: r.right, b: r.bottom } });
  });
  push('#ownerPeer .avatar', 'owner-av'); push('#ownerPeer .cursor-name', 'owner-cursor'); push('#ownerPeer .speech', 'owner-speech');
  push('.agent .avatar', 'agent-av'); push('.agent .cursor-name', 'agent-cursor'); push('.agent .speech', 'agent-speech');
  push('.zone-head b', 'zone-head'); push('.zone-head .zsub', 'zone-sub'); push('.zone-head .zc', 'zone-count');
  const hits = [];
  for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) {
    const a = els[i], b = els[j];
    if (a.group === b.group && a.group === 'owner') continue;   // 같은 owner의 아바타·이름표·말풍선끼리
    if (a.group === b.group && a.group === 'agent') continue;   // 기존 AI 말풍선·아바타끼리 (e2e_check 담당)
    const ox = Math.min(a.r.r, b.r.r) - Math.max(a.r.l, b.r.l);
    const oy = Math.min(a.r.b, b.r.b) - Math.max(a.r.t, b.r.t);
    if (ox > 1 && oy > 1) hits.push([a.label, b.label, Math.round(ox), Math.round(oy)]);
  }
  const out = els.filter(o => o.group === 'owner' && (o.r.l < cr.left - 1 || o.r.r > cr.right + 1 || o.r.t < cr.top - 1 || o.r.b > cr.bottom + 1)).map(o => o.label);
  return { hits: hits, out: out };
}
"""


def main():
    roster = json.load(open(os.path.join(ROOT, 'data', 'roster.json'), encoding='utf-8'))
    zone_names = {z['id']: z['name'] for z in roster.get('zones', [])}

    httpd, port = start_static_server()
    mock = StrictLounge()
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
          localStorage.setItem('ail.ui.v1', JSON.stringify({ tab: 'live' }));
        }""", {'url': MOCK_URL, 'key': API_KEY})
        pg.reload()
        pg.wait_for_timeout(1100)

        # ── ① 캔버스에 AI 8명 + owner 표시 (초기 소파 빈 슬롯 · 겹침 없음) ──
        check('AI 8명 유지: 캔버스 .agent 8개', pg.locator('.agent').count() == 8, pg.locator('.agent').count())
        check('AI 8명 유지: #agentLayer 자식 8개(owner 섞이지 않음)', pg.locator('#agentLayer > .agent').count() == 8, pg.locator('#agentLayer > .agent').count())
        check('owner 아바타 표시: #ownerPeer 1개 · #av-owner · 사람 동료(왕관 없음)',
              pg.locator('#loungeCanvas > #ownerPeer').count() == 1 and pg.locator('#ownerPeer .avatar svg use[href="#av-owner"]').count() == 1 and '👑' not in pg.locator('#loungeCanvas').inner_text())
        check('owner 는 .agent 가 아니다(9번째 AI 아님)', pg.evaluate("() => { const o = document.getElementById('ownerPeer'); return !!o && !o.classList.contains('agent') && !o.closest('.agent'); }"))
        check('owner 이름표 커서 = 화니(나)', pg.locator('#ownerPeer .cursor-name').inner_text().strip() == '화니(나)', pg.locator('#ownerPeer .cursor-name').inner_text())
        check('owner 말풍선 비어있지 않음', len(pg.locator('#ownerPeer .speech').inner_text().strip()) > 0, pg.locator('#ownerPeer .speech').inner_text())
        op0 = pg.evaluate("() => { const o = document.getElementById('ownerPeer'); return { left: o.style.left, top: o.style.top, zone: o.dataset.zone, status: o.dataset.status }; }")
        check('owner 초기 위치 = sofa 빈 슬롯(12%, 34%) · zone=sofa', op0['left'] == '12%' and op0['top'] == '34%' and op0['zone'] == 'sofa', op0)
        zj = pg.evaluate("() => ({ at: window.__AIL__.ownerZoneAt(12, 34), build: window.__AIL__.ownerZoneAt(48.75, 74.5), handoff: window.__AIL__.ownerZoneAt(98, 98), radar: window.__AIL__.ownerZoneAt(75, 25) })")
        check('ownerZoneAt: (12,34)=sofa · (48.75,74.5)=build · (98,98)=handoff · (75,25)=radar', zj == {'at': 'sofa', 'build': 'build', 'handoff': 'handoff', 'radar': 'radar'}, zj)
        ov = pg.evaluate(OVERLAP_JS)
        check('owner ↔ AI 8명·구역 헤더 겹침 없음 (데스크톱)', ov['hits'] == [] and ov['out'] == [], ov)
        counts = pg.eval_on_selector_all('.zone [data-count]', "els => Object.fromEntries(els.map(e => [e.closest('.zone').dataset.zone, e.textContent.trim()]))")
        check('구역 인원 카운트는 AI 8명 기준 그대로 (owner 미포함)', counts == {'sofa': '1명', 'radar': '2명', 'research': '2명', 'build': '2명', 'handoff': '1명'}, counts)
        check('state.agents 8명 · owner 없음', pg.evaluate("() => { const a = window.__AIL__.getState().agents; return a.length === 8 && !a.some(x => x.id === 'owner'); }"))
        check('owner 는 state.agents / ail.state.v1 에 섞이지 않음', pg.evaluate("() => { const s = JSON.parse(localStorage.getItem('ail.state.v1') || '{}'); return !(s.agents || []).some(x => x.id === 'owner'); }"))

        # 스크린샷 ①: 데스크톱 초기 라이브 캔버스
        shot_desktop = os.path.join(SHOTS, 'v14-owner-live-desktop.png')
        pg.screenshot(path=shot_desktop)
        check('스크린샷 v14-owner-live-desktop.png 저장', os.path.exists(shot_desktop) and os.path.getsize(shot_desktop) > 8000, os.path.getsize(shot_desktop) if os.path.exists(shot_desktop) else 0)

        # ── ② 마우스 드래그: 소파 → 빌드·배포실 ──
        pg.evaluate("() => window.scrollTo(0, 0)")
        pg.wait_for_timeout(120)
        cv = pg.locator('#loungeCanvas').bounding_box()
        sx, sy = owner_center(pg)
        tx, ty = cv['x'] + cv['width'] * 0.4875, cv['y'] + cv['height'] * 0.745

        # 5px 임계값: 2px 움직임은 아직 클릭(드래그 아님)
        pg.mouse.move(sx, sy)
        pg.mouse.down()
        pg.mouse.move(sx + 2, sy + 1)
        pg.wait_for_timeout(40)
        tiny = pg.evaluate("() => { const o = document.getElementById('ownerPeer'); return { dragging: o.classList.contains('dragging'), body: document.body.classList.contains('owner-dragging'), left: o.style.left, top: o.style.top, detailHidden: document.getElementById('ownerDetail').hidden }; }")
        check('드래그 임계값 5px: 2px 움직임은 아직 dragging 아님·위치 그대로·카드 안 열림', (not tiny['dragging']) and (not tiny['body']) and tiny['left'] == '12%' and tiny['top'] == '34%' and tiny['detailHidden'], tiny)
        pg.mouse.up()
        pg.wait_for_timeout(120)
        short_click = pg.evaluate("() => ({ cardOpen: !document.getElementById('ownerDetail').hidden, dragging: document.getElementById('ownerPeer').classList.contains('dragging') })")
        check('짧은 클릭(<5px)은 클릭으로 인식 → owner 미니 카드 열림', short_click['cardOpen'] and not short_click['dragging'], short_click)
        pg.locator('#odClose').click()
        pg.wait_for_timeout(160)
        pg.evaluate("() => window.scrollTo(0, 0)")
        pg.wait_for_timeout(120)
        cv = pg.locator('#loungeCanvas').bounding_box()
        sx, sy = owner_center(pg)
        tx, ty = cv['x'] + cv['width'] * 0.4875, cv['y'] + cv['height'] * 0.745
        pg.mouse.move(sx, sy)
        pg.mouse.down()
        pg.wait_for_timeout(30)

        mid = {}
        def mid_check():
            mid.update(pg.evaluate("""() => {
              const el = document.getElementById('ownerPeer');
              const av = el.querySelector('.avatar');
              const cs = getComputedStyle(av);
              const m = /matrix\\(([^)]+)\\)/.exec(cs.transform);
              const scale = m ? parseFloat(m[1].split(',')[0]) : 1;
              return {
                bodyDragging: document.body.classList.contains('owner-dragging'),
                dragging: el.classList.contains('dragging'),
                bodyCursor: getComputedStyle(document.body).cursor,
                avatarCursor: cs.cursor,
                scale: scale,
                left: parseFloat(el.style.left), top: parseFloat(el.style.top),
                cardOpen: !document.getElementById('ownerDetail').hidden
              };
            }"""))
        for i in range(1, 13):
            x = sx + (tx - sx) * i / 12.0
            y = sy + (ty - sy) * i / 12.0
            pg.mouse.move(x, y)
            pg.wait_for_timeout(14)
            if i == 6:
                mid_check()
        check('드래그 중: .dragging + body.owner-dragging · 커서 grabbing', mid.get('dragging') and mid.get('bodyDragging') and mid.get('bodyCursor') == 'grabbing' and mid.get('avatarCursor') == 'grabbing', mid)
        check('드래그 중: 아바타 살짝 확대(scale ≈ 1.22) · 카드는 안 열림', abs(mid.get('scale', 1) - 1.22) < 0.06 and mid.get('cardOpen') is False, mid.get('scale'))
        exp_l = 12 + (48.75 - 12) / 2.0
        exp_t = 34 + (74.5 - 34) / 2.0
        check('드래그 중: 실시간으로 따라옴 (중간 지점 ≈ 30.4%, 54.3%)', abs(mid.get('left', 0) - exp_l) < 1.2 and abs(mid.get('top', 0) - exp_t) < 1.2, (mid.get('left'), mid.get('top')))
        pg.mouse.up()
        pg.wait_for_timeout(200)
        after = pg.evaluate("""() => {
          const el = document.getElementById('ownerPeer');
          return { dragging: el.classList.contains('dragging'), body: document.body.classList.contains('owner-dragging'), cursor: getComputedStyle(el).cursor,
                   left: el.style.left, top: el.style.top, zone: el.dataset.zone,
                   toast: document.getElementById('toast').textContent, toastOn: document.getElementById('toast').classList.contains('on') };
        }""")
        lo = owner_local(pg)
        check('드래그 끝: dragging 해제 · 커서 grab 복귀', (not after['dragging']) and (not after['body']) and after['cursor'] == 'grab', (after['dragging'], after['body'], after['cursor']))
        check('소파→빌드실: zone=build · 토스트 "🛠️ 빌드·배포실로 이동했어!"', after['zone'] == 'build' and after['toast'] == zone_names['build'] + '로 이동했어!' and after['toastOn'], (after['zone'], after['toast']))
        check('좌표 저장: cursor ≈ (48.8, 74.5) · left/top % 일치', lo and abs(lo['cursor']['x'] - 48.8) <= 0.3 and abs(lo['cursor']['y'] - 74.5) <= 0.3 and after['left'] == str(lo['cursor']['x']) + '%' and after['top'] == str(lo['cursor']['y']) + '%', lo)
        check('localStorage ail.owner.v1 저장: zone=build · status/speech 포함', lo and lo['zone'] == 'build' and lo.get('status') == 'idle' and bool(lo.get('speech')), lo)
        owner_pushes = [u for u in mock.uploads if u.get('action') == 'cursor' and u.get('id') == 'owner']
        check('라이브 연동: pushAction cursor(owner) 전송 (apiKey 포함 · zone=build)', len(owner_pushes) == 1 and owner_pushes[0].get('apiKey') == API_KEY and owner_pushes[0].get('zone') == 'build' and abs(owner_pushes[0].get('cursor', {}).get('x', 0) - 48.8) <= 0.3, owner_pushes[-1] if owner_pushes else None)
        pg.wait_for_timeout(450)
        t2 = pg.evaluate("() => document.getElementById('toast').textContent")
        check('서버가 owner 커서를 거절해도 에러 토스트 없음(조용히 로컬 유지)', '실패' not in t2 and '로스터' not in t2 and t2 == zone_names['build'] + '로 이동했어!', t2)
        check('거절 후에도 로컬 위치 유지 (build)', owner_local(pg)['zone'] == 'build' and pg.evaluate("() => document.getElementById('ownerPeer').dataset.zone") == 'build')

        # ── 클램프: 캔버스 밖(오른쪽·아래)으로 크게 끌어도 2~98% 안에 머문다 ──
        pg.evaluate("() => window.scrollTo(0, 0)")
        pg.wait_for_timeout(120)
        cv = pg.locator('#loungeCanvas').bounding_box()
        vp = pg.viewport_size
        sx, sy = owner_center(pg)
        mouse_drag(pg, sx, sy, vp['width'] - 4, vp['height'] - 4, steps=10)
        cl = pg.evaluate("() => { const el = document.getElementById('ownerPeer'); return { left: el.style.left, top: el.style.top, zone: el.dataset.zone, toast: document.getElementById('toast').textContent }; }")
        loc = owner_local(pg)
        check('클램프: 캔버스 밖 드래그 → 98%, 98% 로 제한', cl['left'] == '98%' and cl['top'] == '98%' and loc['cursor'] == {'x': 98, 'y': 98}, (cl, loc['cursor'] if loc else None))
        check('클램프 위치 구역 판별: handoff · 토스트 "📮 인계함으로 이동했어!"', cl['zone'] == 'handoff' and cl['toast'] == zone_names['handoff'] + '으로 이동했어!', (cl['zone'], cl['toast']))
        pg.wait_for_timeout(150)

        # 다시 빌드실 자리로 (새로고침 유지용 + 스크린샷)
        cv = pg.locator('#loungeCanvas').bounding_box()
        sx, sy = owner_center(pg)
        tx, ty = cv['x'] + cv['width'] * 0.4875, cv['y'] + cv['height'] * 0.745
        mouse_drag(pg, sx, sy, tx, ty, steps=10)
        saved = owner_local(pg)
        check('빌드실로 다시 이동 · 저장 cursor ≈ (48.8, 74.5)', saved['zone'] == 'build' and abs(saved['cursor']['x'] - 48.8) <= 0.3 and abs(saved['cursor']['y'] - 74.5) <= 0.3, (saved['zone'], saved['cursor']))

        # ── ③ 새로고침 후 위치 유지 (syncNow 병합 후에도) ──
        pg.reload()
        pg.wait_for_timeout(1300)
        rl = pg.evaluate("() => { const el = document.getElementById('ownerPeer'); return { left: el.style.left, top: el.style.top, zone: el.dataset.zone, cursor: getComputedStyle(el).cursor }; }")
        check('새로고침 후 owner 위치 유지 (build · 48.8% / 74.5%)', rl['zone'] == 'build' and rl['left'] == str(saved['cursor']['x']) + '%' and rl['top'] == str(saved['cursor']['y']) + '%', rl)
        check('새로고침 후 syncNow 병합에도 owner 는 그대로 · AI 8명 유지', pg.evaluate("() => { const a = window.__AIL__.getState().agents; const o = window.__AIL__.getOwner(); return a.length === 8 && o.zone === 'build' && Math.abs(o.cursor.x - " + str(saved['cursor']['x']) + ") < 0.01; }"))
        check('새로고침 후 owner 로 .agent 9명으로 늘지 않음', pg.locator('.agent').count() == 8 and pg.locator('#ownerPeer').count() == 1, (pg.locator('.agent').count(), pg.locator('#ownerPeer').count()))
        check('새로고침 후에는 AI 상세 카드 기본 표시(owner 카드 닫힘)', pg.locator('#detailCard').is_visible() and pg.locator('#ownerDetail').is_hidden())

        # ── ④ owner 클릭 → 미니 상세 카드 (현재 구역 · 말풍선 · 상태) ──
        pg.locator('#ownerPeer .avatar').click()
        pg.wait_for_timeout(250)
        od_open = pg.evaluate("""() => {
          const box = document.getElementById('ownerDetail');
          return { hidden: box.hidden, dcHidden: document.getElementById('detailCard').hidden, text: box.innerText,
                   zone: (document.getElementById('odZoneVal') || {}).textContent || '',
                   speech: (document.getElementById('odSpeech') || {}).value || '',
                   btns: [...box.querySelectorAll('[data-od-status]')].map(b => b.dataset.odStatus),
                   onBtn: (box.querySelector('.sbtn.on') || { dataset: {} }).dataset.odStatus || '',
                   selected: document.getElementById('ownerPeer').classList.contains('selected') };
        }""")
        check('owner 클릭 → 미니 카드 열림 (+ AI 상세 카드 숨김 · selected 표시)', (not od_open['hidden']) and od_open['dcHidden'] and od_open['selected'], od_open['hidden'])
        check('미니 카드: 경환 (화니) · 화니(나) · 현재 구역 = 🛠️ 빌드·배포실', '경환 (화니)' in od_open['text'] and '화니(나)' in od_open['text'] and od_open['zone'] == zone_names['build'], od_open['zone'])
        check('미니 카드: 한 줄 말풍선 입력칸(현재 값) · 상태 버튼 3개(idle/working/done · 현재 idle)', od_open['btns'] == ['idle', 'working', 'done'] and od_open['onBtn'] == 'idle' and len(od_open['speech']) > 0, (od_open['btns'], od_open['onBtn'], od_open['speech']))

        # 말풍선 실시간 수정
        pg.fill('#odSpeech', '빌드실에서 같이 고쳐 보자!')
        pg.wait_for_timeout(150)
        bub = pg.locator('#ownerPeer .speech').inner_text().strip()
        loc = owner_local(pg)
        check('말풍선 입력 즉시 캔버스 말풍선 반영', bub == '빌드실에서 같이 고쳐 보자!', bub)
        check('말풍선 입력 즉시 localStorage 저장', loc['speech'] == '빌드실에서 같이 고쳐 보자!', loc['speech'])
        pg.press('#odSpeech', 'Enter')
        pg.wait_for_timeout(150)
        tj = pg.evaluate("() => ({ text: document.getElementById('toast').textContent, on: document.getElementById('toast').classList.contains('on') })")
        check('말풍선 적용(Enter) → 토스트 "💬 말풍선을 바꿨어!"', tj['text'] == '💬 말풍선을 바꿨어!' and tj['on'], tj)
        pg.fill('#odSpeech', '가' * 45)
        pg.wait_for_timeout(120)
        bub2 = pg.locator('#ownerPeer .speech').inner_text().strip()
        check('말풍선 40자 제한', len(bub2) == 40, len(bub2))
        final_speech = '☕ 빌드실에서 커피 한 모금!'
        pg.fill('#odSpeech', final_speech)
        pg.wait_for_timeout(120)
        pg.press('#odSpeech', 'Enter')
        pg.wait_for_timeout(120)

        # 상태 변경 (working → done → idle → working)
        pg.locator('#ownerDetail [data-od-status="working"]').click()
        pg.wait_for_timeout(160)
        st1 = pg.evaluate("() => { const o = document.getElementById('ownerPeer'); return { st: o.dataset.status, sp: o.querySelector('.speech').className, pill: document.querySelector('#ownerDetail .pill').textContent.trim(), toast: document.getElementById('toast').textContent }; }")
        check('상태 working: ownerPeer status=working · 말풍선 st-working · pill "작업 중"', st1['st'] == 'working' and 'st-working' in st1['sp'] and st1['pill'] == '작업 중' and '작업 중' in st1['toast'], st1)
        pg.locator('#ownerDetail [data-od-status="done"]').click()
        pg.wait_for_timeout(120)
        check('상태 done 전환', pg.evaluate("() => document.getElementById('ownerPeer').dataset.status === 'done' && document.querySelector('#ownerDetail .pill').textContent.trim() === '완료'"))
        pg.locator('#ownerDetail [data-od-status="idle"]').click()
        pg.wait_for_timeout(120)
        check('상태 idle 전환', pg.evaluate("() => document.getElementById('ownerPeer').dataset.status === 'idle' && document.querySelector('#ownerDetail .pill').textContent.trim() === '대기'"))
        pg.locator('#ownerDetail [data-od-status="working"]').click()
        pg.wait_for_timeout(160)

        # 새로고침 후 말풍선·상태도 유지
        pg.reload()
        pg.wait_for_timeout(1200)
        persisted = pg.evaluate("""() => { const o = document.getElementById('ownerPeer'); return { zone: o.dataset.zone, status: o.dataset.status, speech: o.querySelector('.speech').textContent.trim(), left: o.style.left, top: o.style.top }; }""")
        loc = owner_local(pg)
        check('새로고침 후 말풍선·상태·위치 모두 유지', persisted['speech'] == final_speech and persisted['status'] == 'working' and persisted['zone'] == 'build' and loc['speech'] == final_speech and loc['status'] == 'working', persisted)
        pg.locator('#ownerPeer .avatar').click()
        pg.wait_for_timeout(250)
        re_speech = pg.input_value('#odSpeech')
        re_pill = pg.locator('#ownerDetail .pill').inner_text().strip()
        check('다시 click → 카드에 수정한 말풍선·상태 반영', re_speech == final_speech and re_pill == '작업 중', (re_speech, re_pill))

        # 스크린샷 ②: 드래그 후 (빌드실 · 말풍선/상태 변경 · 미니 카드 열림)
        pg.evaluate("() => { const c = document.querySelector('.canvas-card'); window.scrollTo(0, Math.max(0, c.getBoundingClientRect().top + window.scrollY - 6)); }")
        pg.wait_for_timeout(350)
        shot_drag = os.path.join(SHOTS, 'v14-owner-live-dragged.png')
        pg.screenshot(path=shot_drag)
        check('스크린샷 v14-owner-live-dragged.png 저장', os.path.exists(shot_drag) and os.path.getsize(shot_drag) > 8000, os.path.getsize(shot_drag) if os.path.exists(shot_drag) else 0)
        shot_od = os.path.join(SHOTS, 'v15-owner-detail.png')
        pg.locator('#ownerDetail').screenshot(path=shot_od)
        check('스크린샷 v15-owner-detail.png 저장', os.path.exists(shot_od) and os.path.getsize(shot_od) > 4000, os.path.getsize(shot_od) if os.path.exists(shot_od) else 0)

        # 닫기 → AI 상세 카드 복귀
        pg.locator('#odClose').click()
        pg.wait_for_timeout(200)
        check('닫기 → 미니 카드 숨김 · AI 상세 카드 복귀', pg.locator('#ownerDetail').is_hidden() and pg.locator('#detailCard').is_visible() and not pg.evaluate("() => document.getElementById('ownerPeer').classList.contains('selected')"))

        # AI 8명 클릭 → 기존 상세 카드 동작 그대로
        pg.locator('.agent[data-id="muse"] .avatar').click()
        pg.wait_for_timeout(250)
        dc = pg.locator('#detailCard').inner_text()
        check('AI 아바타 클릭 → 기존 상세 카드 정상 (Muse) · owner 카드 안 열림', ('Muse' in dc) and pg.locator('#ownerDetail').is_hidden() and pg.evaluate("() => document.querySelector('.agent.selected').dataset.id === 'muse'"), dc[:60].replace('\n', ' '))
        pg.locator('#ownerPeer .avatar').click()
        pg.wait_for_timeout(220)
        pg.locator('.agent[data-id="bird"] .avatar').click()
        pg.wait_for_timeout(220)
        check('owner 카드 열린 상태에서 AI 클릭 → AI 상세로 전환', pg.locator('#ownerDetail').is_hidden() and ('버드' in pg.locator('#detailCard').inner_text()) and pg.evaluate("() => document.querySelector('.agent.selected').dataset.id === 'bird'"))
        pg.locator('#ownerPeer .avatar').click()
        pg.wait_for_timeout(200)
        check('AI 선택 후에도 owner 클릭 → 미니 카드 다시 열림', pg.locator('#ownerDetail').is_visible())
        pg.locator('#odClose').click()
        pg.wait_for_timeout(120)

        # ── ⑤ AI 8명 카운트/로스터/가이드/스트립 N/8 유지 ──
        pg.locator('.tab[data-tab="guide"]').click()
        pg.wait_for_timeout(250)
        check('가이드 로스터 카드 8명 그대로', pg.locator('#guideRoster .gr-item').count() == 8, pg.locator('#guideRoster .gr-item').count())
        pg.locator('.tab[data-tab="live"]').click()
        pg.wait_for_timeout(200)
        check('교대 현황 카드 8명 (.acard 8)', pg.locator('.acard').count() == 8, pg.locator('.acard').count())
        hrefs = pg.eval_on_selector_all('.agent .avatar svg use', "els => els.map(e => e.getAttribute('href'))")
        names = pg.locator('.agent .cursor-name').all_inner_texts()
        check('AI 아바타 8종 · 이름표 8개 그대로', sorted(hrefs) == sorted('#av-' + a for a in AGENT_IDS) and sorted(names) == sorted(['피클', 'MOMO', 'Muse', 'Instinct', 'Hark', '버드', 'Manus', 'ZiPR']), names)
        pg.locator('.tab[data-tab="handoff"]').click()
        pg.wait_for_timeout(250)
        cs = pg.locator('#csAuthors').inner_text() if pg.locator('#csAuthors').count() else ''
        check('user_note 스트립 참여 인원 8명 기준 유지 (/8, owner 미포함)', cs.endswith('/8'), cs)
        chk = opt_first(pg, '#chkAssignee')
        chk_owner = pg.locator('#chkAssignee option[value="owner"]').count()
        check('체크리스트 담당 = AI 8명 + 미지정 그대로 (owner 미포함)', chk and chk['count'] == 9 and chk_owner == 0, (chk, chk_owner))
        pg.locator('.tab[data-tab="live"]').click()
        pg.wait_for_timeout(200)
        counts2 = pg.eval_on_selector_all('.zone [data-count]', "els => Object.fromEntries(els.map(e => [e.closest('.zone').dataset.zone, e.textContent.trim()]))")
        check('owner 이동 후에도 구역 인원 카운트는 AI 기준 그대로', counts2 == {'sofa': '1명', 'radar': '2명', 'research': '2명', 'build': '2명', 'handoff': '1명'}, counts2)
        sw = pg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('데스크톱: 가로 스크롤 없음', sw['sw'] <= sw['iw'] + 1, sw)
        check('데스크톱: 콘솔/페이지 에러 0', len(errs) == 0, errs[:5])
        ctx.close()

        # ═══════════════════ MOBILE 390×844 (터치 드래그) ═══════════════════
        mctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        mpg = mctx.new_page()
        merrs = []
        mpg.on('console', lambda m: merrs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        mpg.on('pageerror', lambda e: merrs.append('pageerror:' + str(e)))
        mpg.goto(URL)
        mpg.wait_for_timeout(500)
        mpg.evaluate("""(args) => {
          localStorage.setItem('ail.settings.v1', JSON.stringify({ webAppUrl: args.url, apiKey: args.key }));
          localStorage.setItem('ail.ui.v1', JSON.stringify({ tab: 'live' }));
        }""", {'url': MOCK_URL, 'key': API_KEY})
        mpg.reload()
        mpg.wait_for_timeout(1200)

        check('모바일: AI 8명 + owner 1개 표시', mpg.locator('.agent').count() == 8 and mpg.locator('#ownerPeer').count() == 1, (mpg.locator('.agent').count(), mpg.locator('#ownerPeer').count()))
        ta = mpg.evaluate("() => { const o = document.getElementById('ownerPeer'); return { op: getComputedStyle(o).touchAction, av: getComputedStyle(o.querySelector('.avatar')).touchAction, avz: getComputedStyle(o.querySelector('.avatar')).zIndex }; }")
        check('모바일: owner touch-action: none (터치 드래그 시 스크롤 방지)', ta['op'] == 'none' and ta['av'] == 'none', ta)
        mov = mpg.evaluate("""() => {
          const cr = document.getElementById('loungeCanvas').getBoundingClientRect();
          const op = document.getElementById('ownerPeer');
          const B = (el) => el.getBoundingClientRect();
          const oa = B(op.querySelector('.avatar'));
          const hits = [];
          document.querySelectorAll('.agent .avatar, .agent .cursor-name').forEach(e => {
            const r = B(e);
            if (Math.min(oa.right, r.right) - Math.max(oa.left, r.left) > 1 && Math.min(oa.bottom, r.bottom) - Math.max(oa.top, r.top) > 1) hits.push(e.closest('.agent').dataset.id);
          });
          return { hits, inside: oa.left >= cr.left - 1 && oa.right <= cr.right + 1 && oa.top >= cr.top - 1 && oa.bottom <= cr.bottom + 1,
                   w: Math.round(oa.width), left: Math.round(oa.left - cr.left), top: Math.round(oa.top - cr.top) };
        }""")
        check('모바일: owner 초기 소파 자리 · AI 아바타와 겹침 없음 · 캔버스 안', mov['hits'] == [] and mov['inside'] and mov['w'] <= 40, mov)
        sw = mpg.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        check('모바일 390px: 가로 스크롤 없음', sw['sw'] <= sw['iw'] + 1, sw)

        # 터치 드래그 (CDP Input.dispatchTouchEvent → pointerType touch)
        mpg.locator('#loungeCanvas').scroll_into_view_if_needed()
        mpg.wait_for_timeout(200)
        cv = mpg.locator('#loungeCanvas').bounding_box()
        ab = mpg.locator('#ownerPeer .avatar').bounding_box()
        sx, sy = ab['x'] + ab['width'] / 2.0, ab['y'] + ab['height'] / 2.0
        tx, ty = cv['x'] + cv['width'] * 0.1675, cv['y'] + cv['height'] * 0.745   # research 구역 중앙
        scroll_before = mpg.evaluate("() => window.scrollY")
        cdp = mctx.new_cdp_session(mpg)
        cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': sx, 'y': sy, 'id': 1, 'radiusX': 4, 'radiusY': 4, 'force': 1}]})
        mpg.wait_for_timeout(40)
        for i in range(1, 11):
            x = sx + (tx - sx) * i / 10.0
            y = sy + (ty - sy) * i / 10.0
            cdp.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': x, 'y': y, 'id': 1, 'radiusX': 4, 'radiusY': 4, 'force': 1}]})
            mpg.wait_for_timeout(20)
        midm = mpg.evaluate("() => { const o = document.getElementById('ownerPeer'); return { dragging: o.classList.contains('dragging'), body: document.body.classList.contains('owner-dragging') }; }")
        cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
        mpg.wait_for_timeout(220)
        scroll_after = mpg.evaluate("() => window.scrollY")
        tm = mpg.evaluate("() => { const o = document.getElementById('ownerPeer'); return { left: o.style.left, top: o.style.top, zone: o.dataset.zone, toast: document.getElementById('toast').textContent, dragging: o.classList.contains('dragging') }; }")
        mloc = owner_local(mpg)
        check('모바일 터치 드래그: 중간에 dragging 상태', midm['dragging'] and midm['body'], midm)
        check('모바일 터치 드래그: 소파→리서치 데스크 이동 · 토스트 "🔎 리서치 데스크로 이동했어!"', tm['zone'] == 'research' and tm['toast'] == zone_names['research'] + '로 이동했어!' and not tm['dragging'], tm)
        check('모바일 터치 드래그: cursor ≈ (16.8, 74.5) 저장', mloc and abs(mloc['cursor']['x'] - 16.8) <= 0.6 and abs(mloc['cursor']['y'] - 74.5) <= 0.6 and mloc['zone'] == 'research', mloc)
        check('모바일 터치 드래그 중 페이지 스크롤 없음 (scrollY 유지)', scroll_before == scroll_after, (scroll_before, scroll_after))

        # 터치 탭 → 미니 카드 열림 + 말풍선 수정
        ab = mpg.locator('#ownerPeer .avatar').bounding_box()
        cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': ab['x'] + ab['width'] / 2.0, 'y': ab['y'] + ab['height'] / 2.0, 'id': 2}]})
        mpg.wait_for_timeout(40)
        cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
        mpg.wait_for_timeout(300)
        m_od = mpg.evaluate("() => { const b = document.getElementById('ownerDetail'); return { hidden: b.hidden, zone: (document.getElementById('odZoneVal') || {}).textContent || '', text: b.innerText.slice(0, 120) }; }")
        check('모바일 탭 → owner 미니 카드 열림 · 현재 구역 = 🔎 리서치 데스크', (not m_od['hidden']) and m_od['zone'] == zone_names['research'], m_od)
        mpg.fill('#odSpeech', '모바일에서도 끌어서 이동!')
        mpg.wait_for_timeout(150)
        check('모바일 말풍선 즉시 반영', mpg.locator('#ownerPeer .speech').inner_text().strip() == '모바일에서도 끌어서 이동!')
        check('모바일: 카드 열림 상태에서도 가로 스크롤 없음', mpg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        mshot = os.path.join(SHOTS, 'v15-owner-mobile.png')
        mpg.screenshot(path=mshot)
        check('스크린샷 v15-owner-mobile.png 저장', os.path.exists(mshot) and os.path.getsize(mshot) > 8000, os.path.getsize(mshot) if os.path.exists(mshot) else 0)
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
