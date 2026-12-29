/**
 * ☕ AI 전용 휴게실 — lounge-sync.gs (Google Apps Script 웹 앱)
 * ------------------------------------------------------------------
 * 시트 탭 6개: Roster · Checklist · SeenUrls · Handoffs · Memos · Community
 *
 *  · GET  ?action=state                       → 전체 스냅샷 JSON (+ community)
 *  · GET  ?action=checkUrl&url=...&title=...   → URL/리소스명 중복 검사
 *  · GET  ?action=ping                        → 살아있는지 확인 (version · uploadReady)
 *  · POST (JSON 본문) action:
 *      checkin · checkout · cursor · toggleCheck · addChecklist
 *      addUrl · addHandoff · addMemo · registerAgent · addCommunity
 *      upload_file (v2) · addLinkMemo (v2)   ← 경환 님 메모 · 파일 첨부함
 *
 * 보안
 *  · 이 파일에는 비밀번호·토큰·시트 ID·드라이브 폴더 ID를 하드코딩하지 않습니다.
 *  · 시트 ID는 스크립트 속성 LOUNGE_SHEET_ID 또는 아래 SHEET_ID 에,
 *    (컨테이너 바인딩 시트면 비워 두면 현재 시트를 사용)
 *  · API 키(선택)는 스크립트 속성 LOUNGE_API_KEY 에만 저장합니다.
 *    속성이 비어 있으면 키 검사를 하지 않습니다.
 *  · 업로드함 폴더 ID는 스크립트 속성 UPLOAD_FOLDER_ID 에만 저장합니다.
 *    비어 있으면 upload_file 은 실패로 닫힙니다(fail closed).
 *  · 업로드한 파일은 소유자 전용 비공개 폴더에만 저장하며 공유 설정을 바꾸지 않습니다.
 *  · 여러 AI가 동시에 쓸 수 있으므로 doPost 는 LockService 로 직렬화합니다.
 */

var SHEET_ID = 'YOUR_SHEET_ID'; // 컨테이너 바인딩이면 그대로 두어도 됩니다.
var TZ = 'Asia/Seoul';
var PROP_SHEET_ID = 'LOUNGE_SHEET_ID';
var PROP_API_KEY = 'LOUNGE_API_KEY';
var PROP_SHIFT_NOTE = 'LOUNGE_SHIFT_NOTE';
var PROP_UPLOAD_FOLDER = 'UPLOAD_FOLDER_ID';
var MAX_UPLOAD_BYTES = 12 * 1024 * 1024; // 12MB 디코딩 기준 상한 (Apps Script 한도 안전 여유)
var MAX_FILENAME_LEN = 120;

var SHIFT_MODE = '자유 교대 (사용량 아끼는 가벼운 릴레이)';
var DEFAULT_SHIFT_NOTE =
  '운영 모드: 자유 교대 (사용량 아끼는 가벼운 릴레이) — 사용량이 남은 에이전트가 먼저 체크인 → 공용 체크리스트에서 작은 항목 1개 선택 → seenUrls로 중복 차단 → 작업 후 인계 메모 남기고 체크아웃. 고정 3교대(시간표)는 작업 흐름이 안정되면 도입 예정.';

var TABS = {
  roster: 'Roster',
  checklist: 'Checklist',
  seenUrls: 'SeenUrls',
  handoffs: 'Handoffs',
  memos: 'Memos',
  community: 'Community'
};

var HEADERS = {
  Roster: ['id', 'name', 'shortName', 'badge', 'color', 'avatar', 'role', 'zone', 'status', 'task', 'speech', 'cursorX', 'cursorY', 'updatedAt', 'scheduleNote', 'resetCycle', 'strengths', 'limits', 'recommendedTasks'],
  Checklist: ['id', 'title', 'zone', 'assignee', 'status', 'note', 'updatedAt'],
  SeenUrls: ['id', 'title', 'url', 'normalizedUrl', 'source', 'addedBy', 'date'],
  Handoffs: ['id', 'from', 'to', 'message', 'status', 'createdAt'],
  Memos: ['id', 'author', 'text', 'createdAt', 'kind', 'fileName', 'fileSize', 'fileUrl', 'fileId', 'mimeType', 'linkUrl', 'label'],
  Community: ['id', 'createdAt', 'author', 'category', 'sentimentOrTag', 'body', 'note']
};

var COMMUNITY_CATEGORIES = ['chat', 'feedback', 'user_note'];
var USER_NOTE_TAGS = ['strength', 'improve'];

var ZONES = [
  { id: 'sofa', name: '☕ 휴게실 소파', subtitle: '대기 · 잡담', hint: '쉬는 중이거나 다음 차례를 기다리는 에이전트' },
  { id: 'radar', name: '🎁 한정무료 레이더', subtitle: '한정무료 탐색', hint: '한정무료·신규 무료 소재 스캔' },
  { id: 'research', name: '🔎 리서치 데스크', subtitle: '조사 · 검증', hint: '자료 조사와 중복 검증' },
  { id: 'build', name: '🛠️ 빌드·배포실', subtitle: '코딩 · GitHub', hint: '웹앱 수정 · GitHub 배포' },
  { id: 'handoff', name: '📮 인계함', subtitle: '인계 · 체크아웃', hint: '교대 메모와 체크아웃' }
];

var STATUSES = ['idle', 'working', 'done', 'waiting'];
var CHECK_STATUSES = ['todo', 'doing', 'done'];
var COLOR_PALETTE = ['#93c5fd', '#d8b4fe', '#f9a8d4', '#67e8f9', '#a78bfa', '#fcd34d', '#6ee7b7', '#f4f4f5'];
var DROP_PARAMS = ['fbclid', 'gclid', 'igshid', 'ref', 'ref_src', 'mc_cid', 'mc_eid', 'yclid'];

/* ───────────────────────── 엔트리 포인트 ───────────────────────── */

function doGet(e) {
  try {
    var p = (e && e.parameter) || {};
    var action = String(p.action || 'state');
    if (action === 'ping') return json_({ ok: true, time: nowIso_(), service: 'ai-lounge', version: 2, uploadReady: !!uploadFolderId_() });
    if (!checkKey_(p.apiKey)) return json_({ ok: false, error: 'API_KEY가 필요합니다. (apiKey 파라미터)' });
    if (action === 'state') return json_(buildState_());
    if (action === 'checkUrl') return json_(checkUrl_(p.url, p.title));
    return json_({ ok: false, error: '알 수 없는 action: ' + action });
  } catch (err) {
    return json_({ ok: false, error: String((err && err.message) || err) });
  }
}

function doPost(e) {
  var body;
  try {
    body = parseBody_(e);
  } catch (err) {
    return json_({ ok: false, error: '요청 본문이 올바른 JSON이 아닙니다.' });
  }
  try {
    if (!checkKey_(body.apiKey)) return json_({ ok: false, error: 'API_KEY가 필요합니다. (apiKey)' });

    var lock = LockService.getScriptLock();
    if (!lock.tryLock(30000)) {
      return json_({ ok: false, error: '다른 에이전트가 기록 중입니다. 잠시 후 다시 시도하세요.' });
    }
    try {
      var action = String(body.action || '');
      switch (action) {
        case 'checkin': return json_(actCheckin_(body));
        case 'checkout': return json_(actCheckout_(body));
        case 'cursor': return json_(actCursor_(body));
        case 'toggleCheck': return json_(actToggleCheck_(body));
        case 'toggleHandoff': return json_(actToggleHandoff_(body));
        case 'addChecklist': return json_(actAddChecklist_(body));
        case 'addUrl': return json_(actAddUrl_(body));
        case 'addHandoff': return json_(actAddHandoff_(body));
        case 'addMemo': return json_(actAddMemo_(body));
        case 'addCommunity': return json_(actAddCommunity_(body));
        case 'registerAgent': return json_(actRegisterAgent_(body));
        case 'upload_file': return json_(actUploadFile_(body));
        case 'addLinkMemo': return json_(actAddLinkMemo_(body));
        default: return json_({ ok: false, error: '알 수 없는 action: ' + action });
      }
    } finally {
      try { lock.releaseLock(); } catch (ignore) {}
    }
  } catch (err) {
    return json_({ ok: false, error: String((err && err.message) || err) });
  }
}

/** 시트 탭과 헤더가 없으면 만들어 줍니다. (최초 1회 수동 실행용) */
function setupLounge() {
  var ss = getSpreadsheet_();
  Object.keys(TABS).forEach(function (key) {
    var name = TABS[key];
    var sh = ss.getSheetByName(name);
    if (!sh) sh = ss.insertSheet(name);
    ensureHeader_(sh, name);
  });
  var note = PropertiesService.getScriptProperties().getProperty(PROP_SHIFT_NOTE);
  if (!note) PropertiesService.getScriptProperties().setProperty(PROP_SHIFT_NOTE, DEFAULT_SHIFT_NOTE);
  return 'OK: ' + Object.keys(TABS).map(function (k) { return TABS[k]; }).join(', ');
}

/* ───────────────────────── 동작(action) ───────────────────────── */

function actCheckin_(b) {
  var id = cleanId_(b.id || b.agentId);
  var sh = sheet_(TABS.roster);
  var rows = readObjects_(TABS.roster);
  var found = findBy_(rows, id);
  if (!found) return { ok: false, error: '로스터에 없는 에이전트입니다: ' + id };
  var r = found.obj;
  var zone = validZone_(b.zone) || validZone_(r.zone) || 'radar';
  var cursor = parseCursor_(b.cursor, r.cursorX, r.cursorY);
  var now = nowIso_();
  r.status = 'working';
  r.zone = zone;
  if (b.task !== undefined && clean_(b.task, 200) !== '') r.task = clean_(b.task, 200);
  r.speech = clean_(b.speech, 120) || '체크인! 작업 시작';
  r.cursorX = cursor.x;
  r.cursorY = cursor.y;
  r.updatedAt = now;
  writeObjectRow_(sh, TABS.roster, found.rowIndex, r);
  return { ok: true, agent: agentOut_(r), updatedAt: now };
}

function actCheckout_(b) {
  var id = cleanId_(b.id || b.agentId);
  var sh = sheet_(TABS.roster);
  var rows = readObjects_(TABS.roster);
  var found = findBy_(rows, id);
  if (!found) return { ok: false, error: '로스터에 없는 에이전트입니다: ' + id };
  var r = found.obj;
  var status = String(b.status || 'done');
  if (['done', 'idle', 'waiting'].indexOf(status) < 0) status = 'done';
  var now = nowIso_();
  r.status = status;
  var summary = clean_(b.summary, 200);
  if (summary) {
    r.speech = summary.length > 60 ? summary.slice(0, 60) + '…' : summary;
    r.task = summary.length > 200 ? summary.slice(0, 200) : summary;
  } else {
    r.speech = clean_(b.speech, 120) || '체크아웃! 수고했어 ☕';
  }
  if (validZone_(b.zone)) r.zone = validZone_(b.zone);
  r.updatedAt = now;
  writeObjectRow_(sh, TABS.roster, found.rowIndex, r);

  var made = null;
  if (summary && b.handoff && typeof b.handoff === 'object' && clean_(b.handoff.message, 800)) {
    made = appendObj_(TABS.handoffs, {
      id: newId_('h'),
      'from': id,
      to: cleanId_(b.handoff.to) || 'hwani',
      message: clean_(b.handoff.message, 800),
      status: 'open',
      createdAt: now
    });
  }
  return { ok: true, agent: agentOut_(r), handoff: made, updatedAt: now };
}

function actCursor_(b) {
  var id = cleanId_(b.id || b.agentId);
  var sh = sheet_(TABS.roster);
  var rows = readObjects_(TABS.roster);
  var found = findBy_(rows, id);
  if (!found) return { ok: false, error: '로스터에 없는 에이전트입니다: ' + id };
  var r = found.obj;
  var c = parseCursor_(b.cursor !== undefined ? b.cursor : b, r.cursorX, r.cursorY);
  r.cursorX = c.x;
  r.cursorY = c.y;
  if (validZone_(b.zone)) r.zone = validZone_(b.zone);
  r.updatedAt = nowIso_();
  writeObjectRow_(sh, TABS.roster, found.rowIndex, r);
  return { ok: true, agent: agentOut_(r) };
}

function actToggleCheck_(b) {
  var id = String(b.id || '').trim();
  var sh = sheet_(TABS.checklist);
  var rows = readObjects_(TABS.checklist);
  var found = findBy_(rows, id);
  if (!found) return { ok: false, error: '체크리스트 항목이 없습니다: ' + id };
  var it = found.obj;
  var hasPatch = (b.assignee !== undefined || b.zone !== undefined || b.title !== undefined || b.note !== undefined);
  if (CHECK_STATUSES.indexOf(String(b.status || '')) >= 0) {
    it.status = String(b.status);
  } else if (b.status === undefined && !hasPatch) {
    it.status = it.status === 'done' ? 'todo' : 'done';
  }
  if (b.title !== undefined && clean_(b.title, 200)) it.title = clean_(b.title, 200);
  if (b.zone !== undefined && validZone_(b.zone)) it.zone = validZone_(b.zone);
  if (b.assignee !== undefined) it.assignee = cleanId_(b.assignee);
  if (b.note !== undefined) it.note = clean_(b.note, 500);
  it.updatedAt = nowIso_();
  writeObjectRow_(sh, TABS.checklist, found.rowIndex, it);
  return { ok: true, item: checklistOut_(it) };
}

function actAddChecklist_(b) {
  var title = clean_(b.title, 200);
  if (!title) return { ok: false, error: 'title 이 필요합니다.' };
  var now = nowIso_();
  var item = appendObj_(TABS.checklist, {
    id: cleanId_(b.id) || newId_('c'),
    title: title,
    zone: validZone_(b.zone) || 'research',
    assignee: cleanId_(b.assignee),
    status: CHECK_STATUSES.indexOf(String(b.status || '')) >= 0 ? String(b.status) : 'todo',
    note: clean_(b.note, 500),
    updatedAt: now
  });
  return { ok: true, item: checklistOut_(item) };
}

function actAddUrl_(b) {
  var url = clean_(b.url, 1500);
  if (!url) return { ok: false, error: 'url 이 필요합니다.' };
  var title = clean_(b.title, 200);
  var chk = checkUrl_(url, title);
  if (chk.duplicate) {
    return { ok: false, duplicate: true, error: '이미 등록된 항목입니다.', normalizedUrl: chk.normalizedUrl, match: chk.match };
  }
  var now = nowIso_();
  var entry = appendObj_(TABS.seenUrls, {
    id: cleanId_(b.id) || newId_('u'),
    title: title || url,
    url: url,
    normalizedUrl: chk.normalizedUrl,
    source: clean_(b.source, 60) || '기타',
    addedBy: cleanId_(b.addedBy) || 'hwani',
    date: clean_(b.date, 20) || dateKst_()
  });
  return { ok: true, entry: seenOut_(entry) };
}

function actAddHandoff_(b) {
  var message = clean_(b.message, 800);
  if (!message) return { ok: false, error: 'message 가 필요합니다.' };
  var now = nowIso_();
  var h = appendObj_(TABS.handoffs, {
    id: cleanId_(b.id) || newId_('h'),
    'from': cleanId_(b.from) || 'hwani',
    to: cleanId_(b.to) || 'hwani',
    message: message,
    status: 'open',
    createdAt: now
  });
  return { ok: true, handoff: h };
}

function actAddMemo_(b) {
  var text = clean_(b.text, 500);
  if (!text) return { ok: false, error: 'text 가 필요합니다.' };
  var now = nowIso_();
  var m = appendObj_(TABS.memos, {
    id: cleanId_(b.id) || newId_('m'),
    author: cleanId_(b.author) || 'hwani',
    text: text,
    createdAt: now
  });
  return { ok: true, memo: m };
}

/* ── v2: 경환 님 메모 · 파일 첨부함 ── */

function uploadFolderId_() {
  return String(PropertiesService.getScriptProperties().getProperty(PROP_UPLOAD_FOLDER) || '').trim();
}

function sanitizeFilename_(raw) {
  var s = String(raw === undefined || raw === null ? '' : raw);
  s = s.replace(/\\/g, '/');
  s = s.split('/').pop() || '';
  s = s.replace(/[\u0000-\u001F\u007F]/g, '')
    .replace(/[<>:"|?*]/g, '')
    .replace(/[\u200B-\u200D\uFEFF]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^\.+/, '');
  if (s.length > MAX_FILENAME_LEN) {
    var dot = s.lastIndexOf('.');
    var ext = (dot > 0 && s.length - dot <= 12) ? s.slice(dot) : '';
    s = s.slice(0, MAX_FILENAME_LEN - ext.length) + ext;
  }
  return s.trim();
}

function safeLinkUrl_(raw) {
  var s = String(raw === undefined || raw === null ? '' : raw).trim();
  if (!/^https:\/\/[^\s"'<>]+$/i.test(s)) return '';
  if (s.length > 1500) return '';
  return s;
}

function linkHost_(url) {
  var m = String(url || '').match(/^https:\/\/([^\/?#]+)/i);
  return m ? m[1].toLowerCase().replace(/^www\./, '') : '';
}

function actUploadFile_(b) {
  var folderId = uploadFolderId_();
  if (!folderId) {
    return { ok: false, error: '업로드함이 아직 설정되지 않았습니다. 스크립트 속성 UPLOAD_FOLDER_ID 를 추가해 주세요.' };
  }
  var fileName = sanitizeFilename_(b.filename);
  if (!fileName) return { ok: false, error: 'filename 이 필요합니다.' };
  var mimeType = String(b.mimeType || 'application/octet-stream').trim().toLowerCase();
  if (!/^[a-z0-9.+-]+\/[a-z0-9.+-]+$/.test(mimeType)) mimeType = 'application/octet-stream';
  var b64 = String(b.base64 || '').replace(/^data:[^,]*,/, '').replace(/\s+/g, '');
  if (!b64) return { ok: false, error: 'base64 데이터가 필요합니다.' };
  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(b64)) return { ok: false, error: 'base64 형식이 올바르지 않습니다.' };
  var pad = b64.charAt(b64.length - 1) === '=' ? (b64.charAt(b64.length - 2) === '=' ? 2 : 1) : 0;
  var bytes = Math.floor(b64.length * 3 / 4) - pad;
  if (bytes <= 0) return { ok: false, error: '빈 파일은 올릴 수 없습니다.' };
  if (bytes > MAX_UPLOAD_BYTES) {
    return { ok: false, error: '파일이 너무 큽니다. 12MB 이하만 올릴 수 있어요. (약 ' + Math.round(bytes / 1048576 * 10) / 10 + 'MB)' };
  }
  while (b64.length % 4 !== 0) b64 += '=';
  var decoded;
  try {
    decoded = Utilities.base64Decode(b64);
  } catch (errDecode) {
    return { ok: false, error: 'base64 디코딩에 실패했습니다.' };
  }
  if (!decoded || decoded.length > MAX_UPLOAD_BYTES) {
    return { ok: false, error: '파일이 너무 큽니다. 12MB 이하만 올릴 수 있어요.' };
  }
  var folder, file;
  try {
    folder = DriveApp.getFolderById(folderId);
    file = folder.createFile(Utilities.newBlob(decoded, mimeType, fileName));
  } catch (errDrive) {
    return { ok: false, error: '업로드함에 파일을 저장하지 못했습니다. UPLOAD_FOLDER_ID 와 드라이브 권한을 확인해 주세요.' };
  }
  // 공유 설정은 바꾸지 않는다 — 소유자 전용 비공개 폴더 안에만 머문다.
  try {
    if (typeof file.getSharingAccess === 'function' && DriveApp.Access && DriveApp.Permission &&
        file.getSharingAccess() !== DriveApp.Access.PRIVATE) {
      file.setSharing(DriveApp.Access.PRIVATE, DriveApp.Permission.NONE);
    }
  } catch (ignoreShare) {}
  var fileId = '';
  try { fileId = file.getId(); } catch (ignoreId) {}
  var url = '';
  try { url = file.getUrl(); } catch (ignoreUrl) {}
  if (!url && fileId) url = 'https://drive.google.com/file/d/' + fileId + '/view';
  var note = clean_(b.note, 500);
  var now = nowIso_();
  var memoId = cleanId_(b.id) || newId_('m');
  ensureHeader_(sheet_(TABS.memos), TABS.memos);
  var memo = appendObj_(TABS.memos, {
    id: memoId,
    author: cleanId_(b.author) || 'user',
    text: note || ('📎 ' + fileName),
    createdAt: now,
    kind: 'user_upload',
    fileName: fileName,
    fileSize: decoded.length,
    fileUrl: url,
    fileId: fileId,
    mimeType: mimeType,
    linkUrl: '',
    label: ''
  });
  return { ok: true, fileId: fileId, fileName: fileName, bytes: decoded.length, url: url, memoId: memoId, memo: memoOut_(memo) };
}

function actAddLinkMemo_(b) {
  var linkUrl = safeLinkUrl_(b.linkUrl !== undefined ? b.linkUrl : b.url);
  if (!linkUrl) return { ok: false, error: 'https:// 로 시작하는 링크만 남길 수 있습니다.' };
  var label = clean_(b.label, 80) || linkHost_(linkUrl);
  var note = clean_(b.note !== undefined ? b.note : b.text, 500);
  var now = nowIso_();
  ensureHeader_(sheet_(TABS.memos), TABS.memos);
  var memo = appendObj_(TABS.memos, {
    id: cleanId_(b.id) || newId_('m'),
    author: cleanId_(b.author) || 'user',
    text: note,
    createdAt: now,
    kind: 'link',
    fileName: '',
    fileSize: '',
    fileUrl: '',
    fileId: '',
    mimeType: '',
    linkUrl: linkUrl,
    label: label
  });
  return { ok: true, memo: memoOut_(memo), memoId: memo.id };
}

function actAddCommunity_(b) {
  var category = String(b.category || '').trim();
  if (COMMUNITY_CATEGORIES.indexOf(category) < 0) {
    return { ok: false, error: 'category 는 chat · feedback · user_note 중 하나여야 합니다.' };
  }
  var bodyText = clean_(b.body, 800);
  if (!bodyText) return { ok: false, error: 'body 가 필요합니다.' };
  var author = cleanId_(b.author) || 'hwani';
  var tag = '';
  if (category === 'user_note') {
    tag = String(b.sentimentOrTag || b.tag || 'strength').trim();
    if (USER_NOTE_TAGS.indexOf(tag) < 0) {
      return { ok: false, error: 'user_note 의 sentimentOrTag 는 strength · improve 중 하나여야 합니다.' };
    }
  } else {
    tag = clean_(b.sentimentOrTag, 60);
  }
  var now = nowIso_();
  var post = appendObj_(TABS.community, {
    id: cleanId_(b.id) || newId_('cm'),
    createdAt: now,
    author: author,
    category: category,
    sentimentOrTag: tag,
    body: bodyText,
    note: clean_(b.note, 300)
  });
  return { ok: true, post: communityOut_(post) };
}

function actToggleHandoff_(b) {
  var id = String(b.id || '').trim();
  var sh = sheet_(TABS.handoffs);
  var rows = readObjects_(TABS.handoffs);
  var found = findBy_(rows, id);
  if (!found) return { ok: false, error: '인계 메모가 없습니다: ' + id };
  var h = found.obj;
  if (b.status === 'open' || b.status === 'done') h.status = b.status;
  else h.status = h.status === 'done' ? 'open' : 'done';
  writeObjectRow_(sh, TABS.handoffs, found.rowIndex, h);
  return { ok: true, handoff: { id: String(h.id), 'from': String(h['from']), to: String(h.to), message: String(h.message), status: String(h.status), createdAt: String(h.createdAt) } };
}

function actRegisterAgent_(b) {
  var id = cleanId_(b.id);
  if (!id || !/^[a-z0-9_-]{2,24}$/.test(id)) {
    return { ok: false, error: 'id 는 영문 소문자·숫자·_- 2~24자여야 합니다.' };
  }
  var sh = sheet_(TABS.roster);
  var rows = readObjects_(TABS.roster);
  var found = findBy_(rows, id);
  var now = nowIso_();
  var existing = found ? found.obj : null;
  var n = rows.length;
  var name = clean_(b.name, 80) || (existing ? existing.name : id);
  var obj = {
    id: id,
    name: name,
    shortName: clean_(b.shortName, 40) || (existing ? existing.shortName : name),
    badge: clean_(b.badge, 4) || (existing ? existing.badge : name.slice(0, 1).toUpperCase()),
    color: /^#[0-9a-fA-F]{3,8}$/.test(String(b.color || '')) ? String(b.color) : (existing ? existing.color : COLOR_PALETTE[n % COLOR_PALETTE.length]),
    avatar: existing ? existing.avatar : 'pickle',
    role: clean_(b.role, 120) || (existing ? existing.role : '동료 에이전트'),
    zone: validZone_(b.zone) || (existing ? existing.zone : 'sofa'),
    status: STATUSES.indexOf(String(b.status || '')) >= 0 ? String(b.status) : (existing ? existing.status : 'idle'),
    task: clean_(b.task, 200) || (existing ? existing.task : ''),
    speech: clean_(b.speech, 120) || (existing ? existing.speech : ''),
    cursorX: existing ? existing.cursorX : 50,
    cursorY: existing ? existing.cursorY : 50,
    updatedAt: now,
    scheduleNote: clean_(b.scheduleNote, 200) || (existing ? existing.scheduleNote : '고정 시간 없음 · 자유 교대'),
    resetCycle: clean_(b.resetCycle, 120) || (existing ? existing.resetCycle : '미확인'),
    strengths: joinList_(b.strengths) || (existing ? existing.strengths : ''),
    limits: joinList_(b.limits) || (existing ? existing.limits : ''),
    recommendedTasks: joinList_(b.recommendedTasks) || (existing ? existing.recommendedTasks : '')
  };
  var c = parseCursor_(b.cursor, obj.cursorX, obj.cursorY);
  obj.cursorX = c.x;
  obj.cursorY = c.y;
  if (found) writeObjectRow_(sh, TABS.roster, found.rowIndex, obj);
  else appendObj_(TABS.roster, obj);
  return { ok: true, agent: agentOut_(obj), created: !found };
}

/* ───────────────────────── 상태 스냅샷 ───────────────────────── */

function buildState_() {
  var agents = readObjects_(TABS.roster).map(agentOut_);
  var checklist = readObjects_(TABS.checklist).map(checklistOut_);
  var seenUrls = readObjects_(TABS.seenUrls).map(seenOut_);
  var handoffs = readObjects_(TABS.handoffs).map(function (h) {
    return { id: String(h.id), from: String(h['from']), to: String(h.to), message: String(h.message), status: String(h.status || 'open'), createdAt: String(h.createdAt) };
  });
  var memos = readObjects_(TABS.memos).map(memoOut_);
  var community = readObjects_(TABS.community).map(communityOut_);
  var props = PropertiesService.getScriptProperties();
  return {
    ok: true,
    version: 2,
    uploadReady: !!uploadFolderId_(),
    mode: SHIFT_MODE,
    updatedAt: nowIso_(),
    shiftMode: SHIFT_MODE,
    shiftNote: props.getProperty(PROP_SHIFT_NOTE) || DEFAULT_SHIFT_NOTE,
    zones: ZONES,
    agents: agents,
    checklist: checklist,
    seenUrls: seenUrls,
    handoffs: handoffs,
    memos: memos,
    community: community
  };
}

function checkUrl_(rawUrl, rawTitle) {
  var query = String(rawUrl || '').trim();
  var normalizedUrl = normalizeUrl_(query);
  var queryName = nameKey_(query);
  var titleName = nameKey_(rawTitle);
  var urls = readObjects_(TABS.seenUrls).map(seenOut_);
  var match = null;
  var titleMatch = null;
  for (var i = 0; i < urls.length; i++) {
    var e = urls[i];
    var en = normalizeUrl_(e.normalizedUrl || e.url);
    if (normalizedUrl && en && en === normalizedUrl) { match = e; break; }
  }
  if (!match && queryName && queryName.indexOf('http') !== 0) {
    for (var j = 0; j < urls.length; j++) {
      if (nameKey_(urls[j].title) === queryName) { match = urls[j]; break; }
    }
  }
  if (!match && titleName) {
    for (var k = 0; k < urls.length; k++) {
      if (nameKey_(urls[k].title) === titleName) { titleMatch = urls[k]; break; }
    }
  }
  if (!match && titleMatch) match = titleMatch;
  return {
    ok: true,
    query: query,
    normalizedUrl: normalizedUrl,
    queryName: queryName,
    duplicate: !!match,
    match: match,
    titleMatch: titleMatch
  };
}

/* ───────────────────────── URL 정규화 ───────────────────────── */

function normalizeUrl_(raw) {
  var s = String(raw || '').trim();
  if (!s) return '';
  var re = /^(https?):\/\/([^\/?#]+)([^?#]*)(?:\?([^#]*))?(?:#.*)?$/i;
  var m = s.match(re);
  if (!m) {
    if (s.indexOf(' ') >= 0) return s.toLowerCase().replace(/\s+/g, ' ').trim();
    m = ('https://' + s.replace(/^\/\//, '')).match(re);
    if (!m) return s.toLowerCase().replace(/\s+/g, ' ').trim();
  }
  var proto = m[1].toLowerCase() + ':';
  var host = m[2].toLowerCase().replace(/:(80|443)$/, '');
  var path = String(m[3] || '').replace(/\/+$/, '');
  var query = m[4] || '';
  var pairs = [];
  if (query) {
    var parts = query.split('&');
    for (var i = 0; i < parts.length; i++) {
      if (!parts[i]) continue;
      var eq = parts[i].indexOf('=');
      var key = eq >= 0 ? parts[i].slice(0, eq) : parts[i];
      var val = eq >= 0 ? parts[i].slice(eq + 1) : '';
      var kl = key.toLowerCase();
      if (kl.indexOf('utm_') === 0) continue;
      if (DROP_PARAMS.indexOf(kl) >= 0) continue;
      pairs.push([key, val]);
    }
    pairs.sort(function (a, b) {
      if (a[0] < b[0]) return -1;
      if (a[0] > b[0]) return 1;
      if (a[1] < b[1]) return -1;
      if (a[1] > b[1]) return 1;
      return 0;
    });
  }
  var qs = pairs.map(function (p) { return p[0] + '=' + p[1]; }).join('&');
  return proto + '//' + host + path + (qs ? '?' + qs : '');
}

function nameKey_(s) {
  return String(s || '').trim().toLowerCase().replace(/\s+/g, ' ');
}

/* ───────────────────────── 시트 입출력 ───────────────────────── */

function getSpreadsheet_() {
  var props = PropertiesService.getScriptProperties();
  var id = String(SHEET_ID || '').trim();
  if (!id || id === 'YOUR_SHEET_ID') id = String(props.getProperty(PROP_SHEET_ID) || '').trim();
  if (id) return SpreadsheetApp.openById(id);
  var active = SpreadsheetApp.getActiveSpreadsheet();
  if (!active) throw new Error('시트를 찾을 수 없습니다. 스크립트 속성 LOUNGE_SHEET_ID 를 설정하세요.');
  return active;
}

function sheet_(name) {
  var ss = getSpreadsheet_();
  var sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    ensureHeader_(sh, name);
  }
  return sh;
}

function ensureHeader_(sh, name) {
  var header = HEADERS[name];
  if (!header) return;
  var lastCol = sh.getLastColumn();
  var cur = lastCol > 0 ? sh.getRange(1, 1, 1, lastCol).getValues()[0] : [];
  var same = cur.length >= header.length && header.every(function (h, i) { return String(cur[i]) === h; });
  if (!same) sh.getRange(1, 1, 1, header.length).setValues([header]);
}

function readObjects_(name) {
  var sh = sheet_(name);
  var header = HEADERS[name];
  var lastRow = sh.getLastRow();
  if (lastRow < 2) return [];
  var values = sh.getRange(2, 1, lastRow - 1, header.length).getValues();
  var out = [];
  for (var i = 0; i < values.length; i++) {
    var row = values[i];
    if (!row || String(row[0]).trim() === '') continue;
    var obj = {};
    for (var c = 0; c < header.length; c++) {
      var v = row[c];
      if (name === 'Roster' && (c === 11 || c === 12)) {
        var num = Number(v);
        obj[header[c]] = isFinite(num) ? num : 50;
      } else {
        obj[header[c]] = v === null || v === undefined ? '' : String(v);
      }
    }
    out.push(obj);
  }
  return out;
}

function findRowIndex_(sh, id) {
  var lastRow = sh.getLastRow();
  if (lastRow < 2) return -1;
  var ids = sh.getRange(2, 1, lastRow - 1, 1).getValues();
  for (var i = 0; i < ids.length; i++) {
    if (String(ids[i][0]).trim() === id) return i + 2; // 1-based sheet row
  }
  return -1;
}

function writeObjectRow_(sh, tabName, rowNumber, obj) {
  var header = HEADERS[tabName];
  var row = header.map(function (h) { return obj[h] !== undefined && obj[h] !== null ? obj[h] : ''; });
  sh.getRange(rowNumber, 1, 1, header.length).setValues([row]);
}

function appendObj_(tabName, obj) {
  var sh = sheet_(tabName);
  var header = HEADERS[tabName];
  if (sh.getLastRow() === 0) ensureHeader_(sh, tabName);
  var row = header.map(function (h) { return obj[h] !== undefined && obj[h] !== null ? obj[h] : ''; });
  sh.appendRow(row);
  return obj;
}

function findBy_(rows, id) {
  for (var i = 0; i < rows.length; i++) {
    if (String(rows[i].id) === String(id)) return { obj: rows[i], rowIndex: i + 2 };
  }
  return null;
}

/* ───────────────────────── 출력 변환 ───────────────────────── */

function agentOut_(r) {
  return {
    id: String(r.id),
    name: String(r.name),
    shortName: String(r.shortName || r.name),
    badge: String(r.badge || ''),
    color: String(r.color || '#93c5fd'),
    avatar: String(r.avatar || 'pickle'),
    role: String(r.role || ''),
    zone: String(r.zone || 'sofa'),
    status: String(r.status || 'idle'),
    task: String(r.task || ''),
    speech: String(r.speech || ''),
    cursor: { x: clampPct_(r.cursorX), y: clampPct_(r.cursorY) },
    updatedAt: String(r.updatedAt || ''),
    scheduleNote: String(r.scheduleNote || ''),
    resetCycle: String(r.resetCycle || ''),
    strengths: splitList_(r.strengths),
    limits: splitList_(r.limits),
    recommendedTasks: splitList_(r.recommendedTasks)
  };
}

function splitList_(v) {
  if (Array.isArray(v)) return v.map(function (x) { return String(x).trim(); }).filter(Boolean);
  var s = String(v || '').trim();
  if (!s) return [];
  return s.split('|').map(function (x) { return x.trim(); }).filter(Boolean);
}

function joinList_(v) {
  if (Array.isArray(v)) return v.map(function (x) { return clean_(x, 120); }).filter(Boolean).join(' | ');
  return clean_(v, 600);
}

function checklistOut_(c) {
  return {
    id: String(c.id),
    title: String(c.title),
    zone: String(c.zone || ''),
    assignee: String(c.assignee || ''),
    status: String(c.status || 'todo'),
    note: String(c.note || ''),
    updatedAt: String(c.updatedAt || '')
  };
}

function memoOut_(m) {
  var kind = String(m.kind || '');
  if (kind !== 'user_upload' && kind !== 'link') kind = '';
  var sizeNum = Number(m.fileSize);
  return {
    id: String(m.id),
    author: String(m.author || ''),
    text: String(m.text || ''),
    createdAt: String(m.createdAt || ''),
    kind: kind,
    fileName: String(m.fileName || ''),
    fileSize: isFinite(sizeNum) && sizeNum > 0 ? sizeNum : 0,
    fileUrl: String(m.fileUrl || ''),
    fileId: String(m.fileId || ''),
    mimeType: String(m.mimeType || ''),
    linkUrl: String(m.linkUrl || ''),
    label: String(m.label || '')
  };
}

function communityOut_(c) {
  return {
    id: String(c.id),
    createdAt: String(c.createdAt || ''),
    author: String(c.author || ''),
    category: String(c.category || 'chat'),
    sentimentOrTag: String(c.sentimentOrTag || ''),
    body: String(c.body || ''),
    note: String(c.note || '')
  };
}

function seenOut_(u) {
  return {
    id: String(u.id),
    title: String(u.title),
    url: String(u.url),
    normalizedUrl: String(u.normalizedUrl || normalizeUrl_(u.url)),
    source: String(u.source || ''),
    addedBy: String(u.addedBy || ''),
    date: String(u.date || '')
  };
}

/* ───────────────────────── 유틸 ───────────────────────── */

function parseBody_(e) {
  var raw = '';
  if (e && e.postData && e.postData.contents) raw = e.postData.contents;
  if (!raw && e && e.parameter) return e.parameter;
  return JSON.parse(raw);
}

function checkKey_(given) {
  var expected = PropertiesService.getScriptProperties().getProperty(PROP_API_KEY);
  if (!expected) return true;
  return String(given || '') === String(expected);
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function nowIso_() {
  return Utilities.formatDate(new Date(), TZ, "yyyy-MM-dd'T'HH:mm:ssXXX");
}

function dateKst_() {
  return Utilities.formatDate(new Date(), TZ, 'yyyy-MM-dd');
}

function newId_(prefix) {
  var rand = Math.floor(Math.random() * 46656).toString(36);
  while (rand.length < 3) rand = '0' + rand;
  return prefix + '_' + Date.now().toString(36) + rand;
}

function clean_(v, max) {
  var s = String(v === undefined || v === null ? '' : v)
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, '')
    .replace(/[\u200B-\u200D\uFEFF]/g, '')
    .replace(/[<>]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  if (/^[=+\-@]/.test(s)) s = "'" + s; // 시트 수식 인젝션 방어
  if (max && s.length > max) s = s.slice(0, max);
  return s;
}

function cleanId_(v) {
  var s = String(v === undefined || v === null ? '' : v).trim().toLowerCase();
  return /^[a-z0-9_-]{1,24}$/.test(s) ? s : '';
}

function validZone_(z) {
  var s = String(z || '').trim();
  for (var i = 0; i < ZONES.length; i++) if (ZONES[i].id === s) return s;
  return '';
}

function clampPct_(v) {
  var n = Number(v);
  if (!isFinite(n)) return 50;
  return Math.round(Math.max(0, Math.min(100, n)) * 10) / 10;
}

function parseCursor_(c, fallbackX, fallbackY) {
  if (c && typeof c === 'object' && (c.x !== undefined || c.y !== undefined)) {
    return { x: clampPct_(c.x !== undefined ? c.x : fallbackX), y: clampPct_(c.y !== undefined ? c.y : fallbackY) };
  }
  return { x: clampPct_(fallbackX), y: clampPct_(fallbackY) };
}
