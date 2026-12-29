#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""☕ AI 전용 휴게실 — Apps Script(lounge-sync.gs) 로직 하네스 점검.
가짜 SpreadsheetApp/PropertiesService/LockService/ContentService 로 doGet/doPost 를 그대로 실행해 검증한다.
실행: LD_LIBRARY_PATH=/workspace/.aptwork/jslibs/usr/lib/x86_64-linux-gnu python3 tools/gs_harness.py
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

GS = open(os.path.join(ROOT, 'apps-script', 'lounge-sync.gs'), encoding='utf-8').read()

HARNESS_JS = r"""
(gsCode) => {
  const out = [];
  const check = (name, ok, detail) => out.push({ name, ok: !!ok, detail: detail === undefined ? '' : String(detail) });

  function Sheet(name) { this.name = name; this.rows = []; }
  Sheet.prototype.getLastRow = function () { return this.rows.length; };
  Sheet.prototype.getLastColumn = function () { let m = 0; for (const r of this.rows) m = Math.max(m, r.length); return m; };
  Sheet.prototype.getRange = function (row, col, nr, nc) {
    if (nr === undefined) nr = 1;
    if (nc === undefined) nc = 1;
    const self = this;
    return {
      getValues() {
        const res = [];
        for (let r = 0; r < nr; r++) {
          const src = self.rows[row - 1 + r] || [];
          const line = [];
          for (let c = 0; c < nc; c++) { const v = src[col - 1 + c]; line.push(v === undefined ? null : v); }
          res.push(line);
        }
        return res;
      },
      setValues(vals) {
        for (let r = 0; r < vals.length; r++) {
          const ri = row - 1 + r;
          while (self.rows.length <= ri) self.rows.push([]);
          for (let c = 0; c < vals[r].length; c++) self.rows[ri][col - 1 + c] = vals[r][c];
        }
        return this;
      }
    };
  };
  Sheet.prototype.appendRow = function (arr) { this.rows.push(arr.slice()); };

  const sheets = {};
  const ss = {
    getSheetByName(n) { return sheets[n] || null; },
    insertSheet(n) { sheets[n] = new Sheet(n); return sheets[n]; },
    getSheets() { return Object.keys(sheets).map(k => sheets[k]); }
  };
  let props = {};
  // v2: DriveApp 업로드함 목 + base64 유틸
  const driveState = { files: [], sharingCalls: [], folders: { 'folder_test_123': true } };
  let fileSeq = 0;
  function makeDriveFile(blob) {
    fileSeq++;
    return {
      id: 'file_test_' + fileSeq, name: blob.name, mimeType: blob.contentType, bytes: blob.bytes,
      getId() { return this.id; },
      getUrl() { return 'https://drive.google.com/file/d/' + this.id + '/view'; },
      getSharingAccess() { return 'PRIVATE'; },
      setSharing(a, p) { driveState.sharingCalls.push([a, p]); }
    };
  }
  const mocks = {
    DriveApp: {
      Access: { PRIVATE: 'PRIVATE', ANYONE: 'ANYONE', ANYONE_WITH_LINK: 'ANYONE_WITH_LINK' },
      Permission: { NONE: 'NONE', VIEW: 'VIEW', EDIT: 'EDIT' },
      getFolderById(id) {
        if (!driveState.folders[id]) throw new Error('Folder not found: ' + id);
        return { id: id, createFile(blob) { const f = makeDriveFile(blob); driveState.files.push(f); return f; } };
      }
    },
    SpreadsheetApp: { openById() { return ss; }, getActiveSpreadsheet() { return ss; } },
    PropertiesService: { getScriptProperties() { return { getProperty(k) { return Object.prototype.hasOwnProperty.call(props, k) ? props[k] : null; }, setProperty(k, v) { props[k] = String(v); } }; } },
    LockService: { getScriptLock() { return { tryLock() { return true; }, releaseLock() {} }; } },
    ContentService: { MimeType: { JSON: 'application/json' }, createTextOutput(t) { return { _t: t, setMimeType() { return this; }, getContent() { return this._t; } }; } },
    Utilities: {
      base64Decode(s) {
        const bin = atob(String(s));
        const out = new Array(bin.length);
        for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
        return out;
      },
      newBlob(data, contentType, name) { return { bytes: data, contentType: contentType, name: name }; },
      formatDate(d, tz, fmt) {
        const kst = new Date(d.getTime() + 9 * 3600 * 1000);
        const p = n => String(n).padStart(2, '0');
        const date = kst.getUTCFullYear() + '-' + p(kst.getUTCMonth() + 1) + '-' + p(kst.getUTCDate());
        if (fmt.indexOf('yyyy-MM-dd') === 0 && fmt.indexOf("'T'") > 0) {
          return date + 'T' + p(kst.getUTCHours()) + ':' + p(kst.getUTCMinutes()) + ':' + p(kst.getUTCSeconds()) + '+09:00';
        }
        return date;
      }
    }
  };

  let api;
  try {
    const factory = new Function('SpreadsheetApp', 'PropertiesService', 'LockService', 'ContentService', 'Utilities', 'DriveApp',
      gsCode + '\n;return { doGet: doGet, doPost: doPost, setupLounge: setupLounge, normalizeUrl_: normalizeUrl_, checkUrl_: checkUrl_, buildState_: buildState_, sanitizeFilename_: sanitizeFilename_, safeLinkUrl_: safeLinkUrl_ };');
    api = factory(mocks.SpreadsheetApp, mocks.PropertiesService, mocks.LockService, mocks.ContentService, mocks.Utilities, mocks.DriveApp);
  } catch (e) {
    check('GS 로드', false, String(e));
    return out;
  }
  check('GS 로드(문법)', true);

  const get = (params) => JSON.parse(api.doGet({ parameter: params }).getContent());
  const post = (body) => JSON.parse(api.doPost({ postData: { contents: JSON.stringify(body) } }).getContent());

  // 1) setup
  const setupRes = api.setupLounge();
  check('setupLounge 실행', /^OK: Roster, Checklist, SeenUrls, Handoffs, Memos, Community$/.test(setupRes), setupRes);
  check('6개 탭 헤더 생성', ['Roster', 'Checklist', 'SeenUrls', 'Handoffs', 'Memos', 'Community'].every(n => sheets[n] && sheets[n].rows.length === 1));
  check('Community 헤더 7열', sheets.Community.rows[0].join(',') === 'id,createdAt,author,category,sentimentOrTag,body,note', sheets.Community.rows[0].join(','));
  check('Roster 헤더에 resetCycle·strengths·limits·recommendedTasks', ['resetCycle', 'strengths', 'limits', 'recommendedTasks'].every(h => sheets.Roster.rows[0].indexOf(h) >= 0), sheets.Roster.rows[0].join(','));

  // 2) initial state
  let s = get({ action: 'state' });
  check('GET state ok + 빈 컬렉션', s.ok === true && Array.isArray(s.agents) && s.agents.length === 0 && s.checklist.length === 0 && s.zones.length === 5 && Array.isArray(s.community) && s.community.length === 0, JSON.stringify(s).slice(0, 80));

  // 3) registerAgent
  let r = post({ action: 'registerAgent', id: 'momo', name: 'MOMO', color: '#d8b4fe', role: '자료 수집', zone: 'research', strengths: ['자료 수집', '일상 보조'], limits: ['제약 없음'], recommendedTasks: ['자료 수집'], resetCycle: '매일 4시 초기화 (AM/PM 확인 전)' });
  check('registerAgent 생성 + 배열 필드', r.ok === true && r.created === true && Array.isArray(r.agent.strengths) && r.agent.strengths.length === 2 && r.agent.resetCycle.indexOf('4시') >= 0, JSON.stringify(r.agent && r.agent.strengths));
  r = post({ action: 'registerAgent', id: 'hwani', name: '피클 (화니)', color: '#93c5fd', zone: 'radar' });
  check('registerAgent 두 번째', r.ok === true && r.created === true);
  r = post({ action: 'registerAgent', id: 'bad id!', name: 'x' });
  check('registerAgent 잘못된 id 거부', r.ok === false);

  // 4) checkin / cursor / checkout
  r = post({ action: 'checkin', id: 'momo', zone: 'research', task: '한정무료 스캔', cursor: { x: 13, y: 70 }, speech: '스캔 중' });
  check('checkin → working', r.ok === true && r.agent.status === 'working' && r.agent.zone === 'research' && r.agent.cursor.x === 13 && r.agent.cursor.y === 70 && r.agent.task === '한정무료 스캔');
  r = post({ action: 'cursor', id: 'momo', x: 150, y: -5 });
  check('cursor 클램프 0~100', r.ok === true && r.agent.cursor.x === 100 && r.agent.cursor.y === 0, JSON.stringify(r.agent.cursor));
  r = post({ action: 'cursor', id: 'momo', x: 30, y: 76, zone: 'radar' });
  check('cursor 이동 + zone 변경', r.agent.cursor.x === 30 && r.agent.zone === 'radar');
  r = post({ action: 'checkout', id: 'momo', status: 'done', summary: '스캔 완료 2건', handoff: { to: 'hwani', message: '신규 2건 확인 부탁' } });
  check('checkout done + 요약 + handoff', r.ok === true && r.agent.status === 'done' && r.agent.speech.indexOf('스캔 완료') >= 0 && r.handoff && r.handoff.from === 'momo' && r.handoff.to === 'hwani');
  r = post({ action: 'checkin', id: 'nobody' });
  check('없는 에이전트 checkin 거부', r.ok === false);

  // 5) checklist
  r = post({ action: 'addChecklist', id: 'c_test1', title: '클립스튜디오 무료 소재 확인', zone: 'research', assignee: 'momo', note: '변동 확인' });
  check('addChecklist', r.ok === true && r.item.id === 'c_test1' && r.item.status === 'todo');
  r = post({ action: 'toggleCheck', id: 'c_test1', status: 'done' });
  check('toggleCheck done', r.ok === true && r.item.status === 'done');
  r = post({ action: 'toggleCheck', id: 'c_test1', assignee: 'hwani', zone: 'radar' });
  check('toggleCheck 패치(담당·구역)', r.item.status === 'done' && r.item.assignee === 'hwani' && r.item.zone === 'radar');
  r = post({ action: 'toggleCheck', id: 'c_test1' });
  check('toggleCheck 토글(→todo)', r.item.status === 'todo');
  r = post({ action: 'addChecklist', title: '' });
  check('addChecklist 빈 제목 거부', r.ok === false);

  // 6) URL normalization + seenUrls
  const samples = [
    ['https://Fonts.Google.com/noto/?utm_source=x&subset=korean&ref=abc#top', 'https://fonts.google.com/noto?subset=korean'],
    ['http://Example.com:80/a/b/?b=2&a=1&fbclid=zz&igshid=1', 'http://example.com/a/b?a=1&b=2'],
    ['https://example.com', 'https://example.com'],
    ['example.com/path/', 'https://example.com/path'],
    ['https://tumblbug.com/discover?sort=popular&category=design&utm_source=lounge&fbclid=abc123', 'https://tumblbug.com/discover?category=design&sort=popular']
  ];
  for (const [inp, exp] of samples) {
    const got = api.normalizeUrl_(inp);
    check('GAS normalizeUrl: ' + inp.slice(0, 34), got === exp, got);
  }
  r = post({ action: 'addUrl', id: 'u_test1', url: samples[4][0], title: '텀블벅 디자인', source: '텀블벅', addedBy: 'momo', date: '2026-12-29' });
  check('addUrl 신규', r.ok === true && r.entry.normalizedUrl === samples[4][1] && r.entry.id === 'u_test1');
  r = post({ action: 'addUrl', url: 'https://tumblbug.com/discover?category=design&sort=popular&utm_medium=y&gclid=1', title: '중복시도' });
  check('addUrl 중복 거절', r.ok === false && r.duplicate === true && r.match && r.match.id === 'u_test1');
  const chk = get({ action: 'checkUrl', url: 'https://tumblbug.com/discover?utm_source=z&sort=popular&category=design&ref=q' });
  check('GET checkUrl 중복', chk.ok === true && chk.duplicate === true && chk.match.id === 'u_test1');
  const chk2 = get({ action: 'checkUrl', url: 'https://example.com/brand-new?utm_source=a' });
  check('GET checkUrl 신규', chk2.ok === true && chk2.duplicate === false && chk2.normalizedUrl === 'https://example.com/brand-new');
  const chk3 = get({ action: 'checkUrl', url: '텀블벅 디자인' });
  check('GET checkUrl 리소스명', chk3.ok === true && chk3.duplicate === true && chk3.match.id === 'u_test1');

  // 7) handoff / memo
  r = post({ action: 'addHandoff', id: 'h_test1', from: 'hwani', to: 'momo', message: '18시 스캔 시작' });
  check('addHandoff', r.ok === true && r.handoff.status === 'open' && r.handoff.id === 'h_test1');
  r = post({ action: 'toggleHandoff', id: 'h_test1' });
  check('toggleHandoff → done', r.ok === true && r.handoff.status === 'done');
  r = post({ action: 'addMemo', id: 'm_test1', author: 'momo', text: '오늘 교대 시작!' });
  check('addMemo', r.ok === true && r.memo.id === 'm_test1');
  r = post({ action: 'addMemo', text: '' });
  check('addMemo 빈 텍스트 거부', r.ok === false);

  // 7-1) community (수다 · 피드백 · 경환 님 노트)
  r = post({ action: 'addCommunity', id: 'cm_test1', author: 'momo', category: 'user_note', sentimentOrTag: 'strength', body: '빠르게 실행하고 결과를 바로 보여줘요. #빠른실행', note: '#빠른실행 #꼼꼼함' });
  check('addCommunity user_note(strength)', r.ok === true && r.post && r.post.id === 'cm_test1' && r.post.category === 'user_note' && r.post.sentimentOrTag === 'strength' && r.post.author === 'momo' && !!r.post.createdAt && r.post.note === '#빠른실행 #꼼꼼함', JSON.stringify(r.post || r));
  r = post({ action: 'addCommunity', author: 'muse', category: 'feedback', sentimentOrTag: '💡 개선점', body: '중복 URL 검사할 때 utm_source 먼저 빼기' });
  check('addCommunity feedback', r.ok === true && r.post.category === 'feedback' && r.post.id.indexOf('cm_') === 0 && r.post.sentimentOrTag === '💡 개선점');
  r = post({ action: 'addCommunity', author: 'bird', category: 'chat', body: '오늘 휴게실 커피 맛있다 ☕' });
  check('addCommunity chat', r.ok === true && r.post.category === 'chat' && r.post.author === 'bird');
  r = post({ action: 'addCommunity', author: 'muse', category: 'user_note', sentimentOrTag: 'improve', body: '열린 질문에는 답이 늦을 때가 있어요' });
  check('addCommunity user_note(improve)', r.ok === true && r.post.sentimentOrTag === 'improve');
  r = post({ action: 'addCommunity', author: 'bird', category: 'nope', body: 'x' });
  check('addCommunity 잘못된 category 거부', r.ok === false);
  r = post({ action: 'addCommunity', author: 'bird', category: 'user_note', sentimentOrTag: 'bad', body: 'x' });
  check('addCommunity 잘못된 user_note tag 거부', r.ok === false);
  r = post({ action: 'addCommunity', author: 'bird', category: 'chat', body: '   ' });
  check('addCommunity 빈 body 거부', r.ok === false);
  r = post({ action: 'addCommunity', author: 'momo', category: 'chat', body: '=HYPERLINK("http://evil","x") <script>alert(1)</script>' });
  check('addCommunity 수식·HTML 정제', r.ok === true && r.post.body.charAt(0) === "'" && r.post.body.indexOf('<') < 0 && r.post.body.indexOf('=') !== 0, JSON.stringify(r.post && r.post.body));

  // 8) 수식 인젝션 방어
  r = post({ action: 'addMemo', text: '=HYPERLINK("http://evil","x") <script>' });
  check('수식·HTML 정제', r.ok === true && r.memo.text.charAt(0) === "'" && r.memo.text.indexOf('<') < 0 && r.memo.text.indexOf('=') !== 0, JSON.stringify(r.memo.text));

  // 9) 알 수 없는 action & API 키 보호
  r = post({ action: 'nope' });
  check('알 수 없는 action 거부', r.ok === false);
  props['LOUNGE_API_KEY'] = 'secret-k';
  let g1 = get({ action: 'state' });
  check('API_KEY 설정 후 키 없이 GET 거부', g1.ok === false);
  let g2 = get({ action: 'state', apiKey: 'secret-k' });
  check('API_KEY 맞으면 GET 성공', g2.ok === true && g2.agents.length === 2);
  let p1 = post({ action: 'addMemo', text: '키 없음' });
  check('API_KEY 설정 후 키 없이 POST 거부', p1.ok === false);
  let p2 = post({ action: 'addMemo', text: '키 있음', apiKey: 'secret-k' });
  check('API_KEY 맞으면 POST 성공', p2.ok === true);
  const g3 = get({ action: 'ping' });
  check('ping 은 키 없이 허용', g3.ok === true && g3.service === 'ai-lounge');

  // 10) 전체 스냅샷
  s = get({ action: 'state', apiKey: 'secret-k' });
  check('state 스냅샷 6개 컬렉션', s.ok === true && s.agents.length === 2 && s.checklist.length === 1 && s.seenUrls.length === 1 && s.handoffs.length === 2 && s.memos.length >= 2 && Array.isArray(s.community) && s.community.length === 5 && s.shiftMode.indexOf('자유 교대') >= 0 && s.shiftNote.indexOf('3교대') >= 0, 'community=' + (s.community && s.community.length));
  const cmNote = s.community.filter(x => x.id === 'cm_test1')[0];
  check('state.community 에 user_note·note 포함', !!cmNote && cmNote.sentimentOrTag === 'strength' && cmNote.note === '#빠른실행 #꼼꼼함' && cmNote.author === 'momo');

  // 11) 시트 행 수
  check('시트 행 수', sheets.Roster.rows.length === 3 && sheets.Checklist.rows.length === 2 && sheets.SeenUrls.rows.length === 2 && sheets.Handoffs.rows.length === 3 && sheets.Memos.rows.length >= 4 && sheets.Community.rows.length === 6, [sheets.Roster.rows.length, sheets.Checklist.rows.length, sheets.SeenUrls.rows.length, sheets.Handoffs.rows.length, sheets.Memos.rows.length, sheets.Community.rows.length].join('/'));

  // ── 12) v2: 경환 님 파일 첨부함 (upload_file · addLinkMemo · ping) ──
  const ping0 = get({ action: 'ping' });
  check('v2 ping: version 2 · uploadReady false(폴더 미설정)', ping0.ok === true && ping0.version === 2 && ping0.uploadReady === false, JSON.stringify(ping0));
  let up0 = post({ action: 'upload_file', apiKey: 'secret-k', filename: 'a.txt', base64: 'aGVsbG8=' });
  check('v2 upload_file: UPLOAD_FOLDER_ID 없으면 fail closed', up0.ok === false && String(up0.error).indexOf('UPLOAD_FOLDER_ID') >= 0 && driveState.files.length === 0, JSON.stringify(up0));
  props['UPLOAD_FOLDER_ID'] = 'folder_test_123';
  const ping1 = get({ action: 'ping' });
  check('v2 ping: uploadReady true(폴더 설정 후)', ping1.version === 2 && ping1.uploadReady === true, JSON.stringify(ping1));
  let upNoKey = post({ action: 'upload_file', filename: 'a.txt', base64: 'aGVsbG8=' });
  check('v2 upload_file: API_KEY 없으면 거부', upNoKey.ok === false && driveState.files.length === 0, JSON.stringify(upNoKey));
  let upBadKey = post({ action: 'upload_file', apiKey: 'wrong', filename: 'a.txt', base64: 'aGVsbG8=' });
  check('v2 upload_file: 틀린 API_KEY 거부', upBadKey.ok === false && driveState.files.length === 0, JSON.stringify(upBadKey));
  let up1 = post({ action: 'upload_file', apiKey: 'secret-k', filename: '../드라이브 테스트.txt', mimeType: 'text/plain', base64: 'aGVsbG8gd29ybGQ=', note: '리뷰 초안 부탁' });
  check('v2 upload_file: 정상 업로드 → fileId·fileName·bytes·url·memoId', up1.ok === true && up1.fileName === '드라이브 테스트.txt' && up1.bytes === 11 && /^file_test_/.test(up1.fileId) && up1.url === 'https://drive.google.com/file/d/' + up1.fileId + '/view' && /^m_/.test(up1.memoId), JSON.stringify(up1));
  check('v2 upload_file: 비공개 유지(공유 호출 0회·PRIVATE)', driveState.files.length === 1 && driveState.sharingCalls.length === 0 && driveState.files[0].name === '드라이브 테스트.txt' && driveState.files[0].mimeType === 'text/plain' && driveState.files[0].bytes.length === 11, JSON.stringify(driveState.sharingCalls));
  const upMemoRow = sheets.Memos.rows[sheets.Memos.rows.length - 1];
  const mi = Object.fromEntries(sheets.Memos.rows[0].map((h, i) => [h, upMemoRow[i]]));
  check('v2 upload_file: Memos 에 user_upload 기록(파일명·크기·링크·메모·작성자 user)', mi.kind === 'user_upload' && mi.fileName === '드라이브 테스트.txt' && String(mi.fileSize) === '11' && mi.fileUrl === up1.url && mi.fileId === up1.fileId && mi.text === '리뷰 초안 부탁' && mi.author === 'user' && mi.mimeType === 'text/plain' && /^m_/.test(mi.id), JSON.stringify(mi));
  check('v2 Memos 헤더 12열 확장', sheets.Memos.rows[0].join(',') === 'id,author,text,createdAt,kind,fileName,fileSize,fileUrl,fileId,mimeType,linkUrl,label', sheets.Memos.rows[0].join(','));
  let up2 = post({ action: 'upload_file', apiKey: 'secret-k', filename: '메모만.txt', base64: 'aGVsbG8=', author: 'hwani' });
  check('v2 upload_file: 메모 없으면 기본 텍스트·mime 기본값·author 지정', up2.ok === true && up2.memo.mimeType === 'application/octet-stream' && up2.memo.author === 'hwani' && up2.memo.text.indexOf('메모만.txt') >= 0, JSON.stringify(up2.memo));
  const big = 'A'.repeat(Math.ceil((12 * 1024 * 1024 + 1) / 3) * 4);
  let upBig = post({ action: 'upload_file', apiKey: 'secret-k', filename: 'big.bin', base64: big });
  check('v2 upload_file: 12MB 초과 거부', upBig.ok === false && String(upBig.error).indexOf('너무 큽니다') >= 0 && driveState.files.length === 2, JSON.stringify(upBig));
  let upBad = post({ action: 'upload_file', apiKey: 'secret-k', filename: 'bad.bin', base64: '!!!not-base64!!!' });
  check('v2 upload_file: 잘못된 base64 거부', upBad.ok === false && driveState.files.length === 2, JSON.stringify(upBad));
  let upNoName = post({ action: 'upload_file', apiKey: 'secret-k', filename: '   ', base64: 'aGVsbG8=' });
  check('v2 upload_file: 빈 filename 거부', upNoName.ok === false && driveState.files.length === 2, JSON.stringify(upNoName));
  const longName = '가'.repeat(150) + '.zip';
  const upLong = post({ action: 'upload_file', apiKey: 'secret-k', filename: longName, base64: 'aGVsbG8=' });
  check('v2 upload_file: 파일명 120자 제한 + 확장자 유지', upLong.ok === true && upLong.fileName.length <= 120 && /\.zip$/.test(upLong.fileName), upLong.fileName.length + ' / ' + (upLong.fileName || '').slice(-8));
  check('v2 sanitizeFilename_: 경로·특수문자 제거', api.sanitizeFilename_('C:\\temp\\..\\a<b>c:d|*.png') === 'abcd.png' && api.sanitizeFilename_('../..') === '', api.sanitizeFilename_('C:\\temp\\..\\a<b>c:d|*.png'));
  check('v2 safeLinkUrl_: https 만 허용', api.safeLinkUrl_('https://www.dropbox.com/s/abc?dl=0') === 'https://www.dropbox.com/s/abc?dl=0' && api.safeLinkUrl_('http://example.com') === '' && api.safeLinkUrl_('javascript:alert(1)') === '', api.safeLinkUrl_('http://example.com'));
  let lmNoKey = post({ action: 'addLinkMemo', linkUrl: 'https://www.dropbox.com/s/abc', label: '영상' });
  check('v2 addLinkMemo: API_KEY 없으면 거부', lmNoKey.ok === false);
  let lmBad = post({ action: 'addLinkMemo', apiKey: 'secret-k', linkUrl: 'http://www.dropbox.com/s/abc' });
  check('v2 addLinkMemo: http 링크 거부', lmBad.ok === false && driveState.files.length === 3, JSON.stringify(lmBad));
  let lmJs = post({ action: 'addLinkMemo', apiKey: 'secret-k', linkUrl: 'javascript:alert(1)' });
  check('v2 addLinkMemo: javascript 링크 거부', lmJs.ok === false);
  let lm1 = post({ action: 'addLinkMemo', apiKey: 'secret-k', linkUrl: 'https://www.dropbox.com/s/abc?dl=0', label: '백룸 원본', note: '다운로드 만료 1/5 <script>' });
  check('v2 addLinkMemo: 정상 링크 메모(kind link·라벨·메모 정제)', lm1.ok === true && lm1.memo.kind === 'link' && lm1.memo.label === '백룸 원본' && lm1.memo.linkUrl === 'https://www.dropbox.com/s/abc?dl=0' && lm1.memo.author === 'user' && lm1.memo.text.indexOf('<') < 0 && /^m_/.test(lm1.memo.id), JSON.stringify(lm1.memo));
  let lm2 = post({ action: 'addLinkMemo', apiKey: 'secret-k', linkUrl: 'https://example.com/very/long' });
  check('v2 addLinkMemo: 라벨 없으면 호스트 이름 사용', lm2.ok === true && lm2.memo.label === 'example.com', JSON.stringify(lm2.memo && lm2.memo.label));
  const sV2 = get({ action: 'state', apiKey: 'secret-k' });
  const upInState = sV2.memos.filter(x => x.id === up1.memoId)[0];
  check('v2 state: 업로드 메모 kind·fileName·fileSize·fileUrl·note 포함 + uploadReady true', sV2.version === 2 && sV2.uploadReady === true && !!upInState && upInState.kind === 'user_upload' && upInState.fileName === '드라이브 테스트.txt' && upInState.fileSize === 11 && upInState.fileUrl === up1.url && upInState.text === '리뷰 초안 부탁', JSON.stringify(upInState));
  check('v2 state: 일반 메모는 kind 빈 문자열 유지(하위 호환)', sV2.memos.filter(x => x.id === 'm_test1')[0].kind === '', JSON.stringify(sV2.memos.filter(x => x.id === 'm_test1')[0]));

  return out;
}
"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def start_server():
    handler = functools.partial(Quiet, directory=ROOT)
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


def main():
    httpd, port = start_server()
    results = []
    with sync_playwright() as p:
        b = p.chromium.launch(args=['--no-sandbox'])
        pg = b.new_page()
        pg.set_content('<html><body></body></html>')
        for r in pg.evaluate(HARNESS_JS, GS):
            results.append((r['name'], bool(r['ok']), r['detail']))

        # 클라이언트 normalizeUrl == 서버 normalizeUrl_ 교차 확인
        pg2 = b.new_page()
        pg2.goto('http://127.0.0.1:%d/index.html' % port)
        pg2.wait_for_timeout(500)
        samples = [
            'https://Fonts.Google.com/noto/?utm_source=x&subset=korean&ref=abc#top',
            'http://Example.com:80/a/b/?b=2&a=1&fbclid=zz&igshid=1',
            'https://example.com',
            'example.com/path/',
            'https://tumblbug.com/discover?sort=popular&category=design&utm_source=lounge&fbclid=abc123',
            'https://www.irasutoya.com/?igshid=xyz',
            'https://assets.clip-studio.com/ko-kr/free?utm_source=lounge&utm_medium=share'
        ]
        client = pg2.evaluate("(arr) => arr.map(u => window.__AIL__.normalizeUrl(u))", samples)
        # browser-side GAS normalize
        gas = pg.evaluate("""(args) => {
          const [gsCode, arr] = args;
          function noop(){}
          const f = new Function('SpreadsheetApp','PropertiesService','LockService','ContentService','Utilities', gsCode + '; return normalizeUrl_;');
          const props = {};
          const fakeSs = { getSheetByName(){ return null; }, insertSheet(){ return null; } };
          const fn = f({ openById(){ return fakeSs; }, getActiveSpreadsheet(){ return fakeSs; } },
            { getScriptProperties(){ return { getProperty(){ return null; }, setProperty(){} }; } },
            { getScriptLock(){ return { tryLock(){ return true; }, releaseLock(){} }; } },
            { MimeType:{ JSON:'application/json' }, createTextOutput(t){ return { setMimeType(){ return this; }, getContent(){ return t; } }; } },
            { formatDate(){ return ''; } });
          return arr.map(u => fn(u));
        }""", [GS, samples])
        results.append(('클라이언트·서버 normalizeUrl 동일', client == gas, json.dumps({'client': client[:2], 'gas': gas[:2]}, ensure_ascii=False)))
        b.close()
    httpd.shutdown()

    for name, ok, detail in results:
        print(('PASS ' if ok else 'FAIL ') + name + ((' · ' + detail) if detail else ''))
    fails = [r for r in results if not r[1]]
    print('\n── 요약: %d PASS / %d FAIL (총 %d)' % (len(results) - len(fails), len(fails), len(results)))
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
