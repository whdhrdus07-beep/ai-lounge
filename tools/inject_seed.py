#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""data/roster.json · data/status.json 을 index.html 의 seed 스크립트 자리에 주입한다."""
import json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
idx = os.path.join(ROOT, 'index.html')
html = open(idx, encoding='utf-8').read()
roster = json.load(open(os.path.join(ROOT, 'data', 'roster.json'), encoding='utf-8'))
status = json.load(open(os.path.join(ROOT, 'data', 'status.json'), encoding='utf-8'))

def safe(obj):
    return json.dumps(obj, ensure_ascii=False).replace('</', '<\\/')

html2 = re.sub(r'(<script id="seedRoster" type="application/json">).*?(</script>)',
               lambda m: m.group(1) + safe(roster) + m.group(2), html, flags=re.S)
html2 = re.sub(r'(<script id="seedStatus" type="application/json">).*?(</script>)',
               lambda m: m.group(1) + safe(status) + m.group(2), html2, flags=re.S)
open(idx, 'w', encoding='utf-8').write(html2)
print('injected roster(%d agents) + status(%d checklist)' % (len(roster['agents']), len(status['checklist'])))
