"""Create the edition PDF with publisher links from the same data as the terminal."""
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from html import escape
from pathlib import Path
import json, re
from urllib.parse import urlparse
from weasyprint import HTML
ROOT=Path(__file__).resolve().parent
STATES=['Arunachal Pradesh','Assam','Manipur','Meghalaya','Mizoram','Nagaland','Sikkim','Tripura']
IST=timezone(timedelta(hours=5,minutes=30))
CSS='''@page {size:A4; margin:17mm; @top-left{content:"NORTH EAST / DAILY";font:700 8pt "DejaVu Sans";letter-spacing:1.1pt;color:#244b42} @top-right{content:string(edition);font:8pt "DejaVu Sans";color:#53605d} @bottom-left{content:"PUBLICATION-LINKED NEWS EDITION";font:7pt "DejaVu Sans";color:#53605d} @bottom-right{content:"Page " counter(page) " / " counter(pages);font:8pt "DejaVu Sans";color:#53605d}}
*{box-sizing:border-box}body{font:10pt/1.34 "Noto Sans","Noto Sans Bengali","Noto Sans Devanagari","DejaVu Sans",sans-serif;color:#172723;margin:0}h1{font:700 27pt/1.1 "Noto Serif","DejaVu Serif",serif;margin:0 0 6pt;color:#163d34}.eyebrow{font-weight:700;font-size:8pt;letter-spacing:1.6pt;text-transform:uppercase;color:#926d32;margin-bottom:7pt}.edition{font-weight:600;font-size:11pt;color:#385b52;string-set:edition content();margin:0 0 8pt}.meta{margin:0 0 9pt;font-size:10pt}.notice{padding:9pt 11pt;background:#f4f4ef;border-left:2pt solid #a98547;font-size:9pt;color:#40514b;margin:9pt 0 12pt}.coverage{font-size:9pt;color:#40514b;margin:0 0 12pt}.state{font:700 18pt/1.2 "Noto Serif","DejaVu Serif",serif;color:#163d34;border-bottom:1pt solid #a98547;margin:13pt 0 7pt;padding-bottom:4pt;break-after:avoid}.state span{font:9pt "Noto Sans","DejaVu Sans",sans-serif;color:#53605d}.pub{font:700 10.5pt "Noto Sans","DejaVu Sans",sans-serif;color:#244b42;margin:9pt 0 4pt;break-after:avoid}.report{break-inside:avoid;padding:5pt 0 6pt;border-bottom:.4pt solid #d9e2dd}.report:last-child{border-bottom:none}.headline{font-weight:650;font-size:10.5pt;margin:0 0 2pt}.details{font-size:8.5pt;color:#53605d;margin:0}.summary{font-size:9.5pt;margin:4pt 0 2pt;color:#283e37}a{color:#245f52;text-decoration:underline}.empty{font-size:9pt;color:#53605d;margin:5pt 0 7pt}.report .details a{white-space:nowrap}.num{color:#707d76;font-size:8.5pt;font-weight:400;margin-right:5pt}'''
def human_date(s):
    if not s:return 'Unknown date'
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):return datetime.fromisoformat(s).strftime('%d %b %Y')+' (time unknown)'
        d=datetime.fromisoformat(s.replace('Z','+00:00'))
        if d.tzinfo is None:return d.strftime('%d %b %Y, %H:%M')+' (timezone unknown)'
        return d.astimezone(IST).strftime('%d %b %Y, %H:%M IST')
    except (ValueError,TypeError):return str(s)
def render(data,sources,target):
    articles=data['articles'];by=defaultdict(lambda:defaultdict(list));names={s['id']:s['name'] for s in sources}
    for n,a in enumerate(articles,1):
        loc=[s for s in a.get('states',[]) if s in STATES];section=loc[0] if loc else 'Wider Northeast / regional'
        by[section][a['source']].append((n,a))
    n_src=len({a['source'] for a in articles})
    mode={'snapshot':'Partial snapshot','preview':'Preview'}.get(data.get('mode'),'Daily collection (partial)')
    d=datetime.strptime(data['edition'],'%Y-%m-%d').strftime('%d %B %Y')
    window=data.get('window') or 'Reports in the selected edition.'
    parts=[f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>North East / Daily - {escape(d)}</title><style>{CSS}</style></head><body>',f'<div class="eyebrow">Regional news terminal</div><h1>North East / Daily</h1><p class="edition">{escape(d)} | {escape(mode)}</p>',f'<p class="meta"><b>{len(articles)} reports</b> | {n_src} of {len(sources)} publication groups with reports | Eight states</p>',f'<div class="notice">{escape(window)}<br/>This PDF contains every report in the selected terminal edition, not full publisher articles. Open the source links for original reporting.</div>','<p class="coverage">Cross-state reports are listed once under their first indexed state, with all indexed states noted. Dates without a publication time remain flagged. Regional stories are in the final section.</p>']
    for st in STATES+['Wider Northeast / regional']:
        pubs=by[st];count=sum(len(x) for x in pubs.values())
        if st not in STATES and not count:continue
        parts.append(f'<h2 class="state">{escape(st)} <span> / {count} reports</span></h2>')
        if not count:parts.append('<p class="empty">No reports assigned to this section in this edition.</p>')
        for pub,rows in sorted(pubs.items(),key=lambda x:names.get(x[0],x[0]).casefold()):
            parts.append(f'<h3 class="pub">{escape(names.get(pub,pub))} <span>({len(rows)})</span></h3>')
            for n,a in rows:
                date=human_date(a.get('published'));loc=' / '.join(a.get('states') or []) or 'Regional / multi-state';url=a.get('url','')
                link=f'<a href="{escape(url,quote=True)}">Open original report</a>' if urlparse(url).scheme in ('https','http') else 'Original link unavailable'
                parts.append(f'<div class="report"><p class="headline"><span class="num">{n:03d}</span>{escape(a.get("title") or "Untitled report")}</p><p class="details">{escape(date)} | {escape(loc)} | {link}</p>')
                if a.get('summary'):parts.append(f'<p class="summary">{escape(a["summary"])}</p>')
                parts.append('</div>')
    parts.append('</body></html>');target.parent.mkdir(parents=True,exist_ok=True)
    HTML(string=''.join(parts)).write_pdf(target)
    if not target.read_bytes().startswith(b'%PDF-'):raise RuntimeError('Invalid PDF')
    print(f'{target.name}: {len(articles)} reports, {n_src} publications')
