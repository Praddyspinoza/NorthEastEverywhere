"""Daily public-metadata collector. Publisher feeds, state/regional sections and
article metadata; no paywall or robots bypass. Uncertain state attribution is reviewed."""
import argparse, concurrent.futures, datetime as dt, json, os, re, time, urllib.robotparser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo
import requests, feedparser
from bs4 import BeautifulSoup
from dateutil.parser import parse
ROOT=Path(__file__).resolve().parent
IST=ZoneInfo('Asia/Kolkata')
UA='NorthEastDailyNewsMonitor/1.0 (public headline metadata; contact: '+os.getenv('MONITOR_CONTACT','repository owner')+')'
SOURCES=json.loads((ROOT/'sources.json').read_text(encoding='utf-8'))
ALIASES={
'Arunachal Pradesh':['arunachal pradesh','arunachal','itanagar','tawang','pasighat','namsai','ziro','shi yomi','shi-yomi','kamle','keyi panyor','upper subansiri','chongkham','deomali','bomdila','west siang','east siang','upper siang'],
'Assam':['assam','guwahati','silchar','dibrugarh','jorhat','tezpur','dispur','barak valley','kokrajhar','lakhimpur','majuli','cachar','nalbari','karbi anglong','sonitpur','sivasagar','nagaon','barpeta','dehing patkai','hailakandi','dhubri'],
'Manipur':['manipur','imphal','ukhrul','churachandpur','kangpokpi','kamjong','bishnupur','senapati','tamenglong','chandel','thoubal','tengnoupal','jiribam','kakching'],
'Meghalaya':['meghalaya','shillong','tura','garo hills','khasi hills','jaintia hills','ri bhoi','ri-bhoi','jowai','sohra','cherrapunji','mawkyrwat','nongstoin','mawlai','khasi','pynursla','baghmara'],
'Mizoram':['mizoram','aizawl','lunglei','champhai','saiha','kolasib','lawngtlai','serchhip','mamit'],
'Nagaland':['nagaland','kohima','dimapur','mokokchung','tuensang','wokha','mon district','phek','hornbill festival','kiphire','zunheboto','kisama','chumoukedima','peren','longleng','shamator','niuland','meluri','tseminyu'],
'Sikkim':['sikkim','gangtok','namchi','pakyong','gyalshing','mangan','soreng','rangpo'],
'Tripura':['tripura','agartala','dharmanagar','udaipur tripura','kailashahar','dhalai','sepahijala','khowai','unakoti','sonamura','ambassa','belonia','amarpur']}
EXCLUDE=re.compile(r'/(?:tag|tags|author|authors|search|contact|about|privacy|terms|login|subscribe|category|categories|page|wp-json|advertise|epaper|e-paper|feed)(?:/|$)',re.I)
REGIONAL=re.compile(r'\b(?:north[ -]?east(?:ern)?(?: india)?|regional news|around ne|seven sisters)\b',re.I)
LOCAL_TAG=re.compile(r'\b(?:local|state news|tualchhung|state desk)\b',re.I)
def norm(s):return re.sub(r'[-_/]+',' ',str(s)).lower()
def has_alias(text,alias):return bool(re.search(r'(?<!\w)'+re.escape(norm(alias))+r'(?!\w)',norm(text)))
def classify(title,url,tags,src,section=''):
    evidence=' '.join(tags)+' '+title
    states=[s for s in ALIASES if any(has_alias(evidence,a) for a in ALIASES[s])]
    if not states:states=[s for s in ALIASES if any(has_alias(urlsplit(url).path,a) for a in ALIASES[s])]
    if not states and section in ALIASES:states=[section]
    if not states and src['group']=='local' and (LOCAL_TAG.search(' '.join(tags)) or section=='local'):states=src['states']
    return states
def canonical(url):
    p=urlsplit(url);q=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith(('utm_','fbclid','gclid'))]
    return urlunsplit((p.scheme,p.netloc,p.path.rstrip('/') or '/',urlencode(q),''))
def host(url):return (urlsplit(url).hostname or '').lower().removeprefix('www.')
def same_site(a,b):
    ha,hb=host(a),host(b)
    return bool(ha and hb and (ha==hb or ha.endswith('.'+hb) or hb.endswith('.'+ha)))
def plain(s):return ' '.join(BeautifulSoup(str(s or ''),'html.parser').get_text(' ',strip=True).split())
def date_value(raw):
    if not raw:return None,None
    v=str(raw).strip()
    # Never infer a current year for undated timestamps.
    if not re.search(r'\b(?:19|20)\d{2}\b',v):return None,None
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',v):return dt.date.fromisoformat(v),'date'
        if not re.search(r'\d{1,2}:\d{2}|T\d{2}',v):return parse(v,fuzzy=False).date(),'date'
        x=parse(v,fuzzy=False,tzinfos={'IST':IST})
        return (x.replace(tzinfo=IST) if x.tzinfo is None else x.astimezone(IST)),'time'
    except (ValueError,TypeError,OverflowError):return None,None
def within(raw,start,end):
    d,precision=date_value(raw)
    if not d:return None
    if precision=='date':
        return (d.isoformat(),precision) if start.date()<=d<=end.date() else None
    return (d.isoformat(),precision) if start<d<=end else None
class Reader:
    def __init__(self,budget=130):
        self.s=requests.Session();self.s.headers['User-Agent']=UA;self.robots={};self.last={};self.errors=[];self.deadline=time.monotonic()+budget
    def get(self,url):
        if time.monotonic()>=self.deadline:
            self.errors.append('source time budget reached');return None
        if not url.startswith(('http://','https://')):return None
        p=urlsplit(url);h=p.netloc
        if h not in self.robots:
            rp=urllib.robotparser.RobotFileParser();rp.set_url(f'{p.scheme}://{p.netloc}/robots.txt')
            try:
                r=self.s.get(rp.url,timeout=8)
                if r.status_code==200:rp.parse(r.text.splitlines());self.robots[h]=rp
                elif r.status_code in (404,410):self.robots[h]=True
                else:self.robots[h]=False
            except requests.RequestException:self.robots[h]=False
        rp=self.robots[h]
        if rp is False or (rp is not True and not rp.can_fetch(UA,url)):
            self.errors.append('robots unavailable or disallows URL');return None
        delay=max(1.0,float((rp.crawl_delay(UA) or rp.crawl_delay('*') or 1) if rp is not True else 1))
        wait=max(0,delay-(time.monotonic()-self.last.get(h,0)))
        if time.monotonic()+wait>=self.deadline:return None
        time.sleep(wait)
        try:
            r=self.s.get(url,timeout=(6,15));self.last[h]=time.monotonic()
            if r.status_code!=200:self.errors.append(f'HTTP {r.status_code}');return None
            if not same_site(r.url,url):self.errors.append('redirected to different site');return None
            if len(r.content)>8_000_000:self.errors.append('response too large');return None
            return r
        except requests.RequestException as e:self.errors.append(type(e).__name__);return None
def ld_nodes(soup):
    def walk(o):
        if isinstance(o,list):
            for item in o:yield from walk(item)
        elif isinstance(o,dict):
            yield o
            if '@graph' in o:yield from walk(o['@graph'])
    for node in soup.find_all('script',type='application/ld+json'):
        try:yield from walk(json.loads(node.string or node.get_text()))
        except (ValueError,TypeError):continue
def metadata(soup):
    def meta(*names):
        for name in names:
            x=soup.find('meta',attrs={'property':name}) or soup.find('meta',attrs={'name':name}) or soup.find('meta',attrs={'itemprop':name})
            if x and x.get('content'):return x['content']
        return ''
    for n in ld_nodes(soup):
        types=n.get('@type',[]);types=[types] if isinstance(types,str) else types or []
        if any(t in ('NewsArticle','Article','ReportageNewsArticle','BlogPosting','AnalysisNewsArticle') for t in types) and n.get('headline') and n.get('datePublished'):
            tags=n.get('articleSection',[]);tags=[tags] if isinstance(tags,str) else tags or []
            return n['headline'],n['datePublished'],tags
    date=meta('article:published_time','datePublished','publishdate','pubdate','dc.date.issued')
    title=meta('og:title','twitter:title') or (soup.h1.get_text(' ',strip=True) if soup.h1 else '')
    if not date:
        t=soup.select_one('time[itemprop="datePublished"], time.published, .entry-date time, time[datetime]')
        if t:date=t.get('datetime') or t.get_text(' ',strip=True)
    if date and title:return title,date,[meta('article:section')]
    return None
def collect_source(src,start,end,max_pages,budget=130):
    if src['mode']!='web':return [],[],{'status':'manual review','detail':src.get('note','Manual source; not automatically collected.')}
    reader=Reader(budget);accepted={};unknown={};valid_dates=0;outside=0
    def accept(title,url,rawdate,tags,method,section=''):
        nonlocal valid_dates,outside
        if not url or not same_site(url,src['url']) or not title:return
        url=canonical(url);title=plain(title)[:300]
        if len(title)<10 or url in accepted or url in unknown:return
        d,precision=date_value(rawdate)
        if d is None:return
        valid_dates+=1;w=within(rawdate,start,end)
        if not w:outside+=1;return
        tags=[str(t) for t in tags if t];st=classify(title,url,tags,src,section)
        region=section=='regional' or bool(REGIONAL.search(' '.join(tags)+' '+title))
        article=dict(source=src['id'],states=st,title=title,url=url,published=w[0],precision=w[1],summary='',method=method,scope='state' if st else 'regional' if region else 'unassigned')
        (accepted if st or region else unknown)[url]=article
    landing=reader.get(src['url']);soup=BeautifulSoup(landing.content,'html.parser') if landing else None
    feeds=[]
    for l in (soup.find_all('link',href=True) if soup else []):
        if 'rss' in str(l.get('type','')).lower() or 'atom' in str(l.get('type','')).lower():feeds.append(urljoin(landing.url,l['href']))
    root=urlsplit(src['url']);feeds+=[f'{root.scheme}://{root.netloc}/feed/',f'{root.scheme}://{root.netloc}/rss']
    for feed in dict.fromkeys(feeds):
        if not same_site(feed,src['url']):continue
        r=reader.get(feed)
        if not r:continue
        for item in feedparser.parse(r.content).entries[:150]:
            tags=[t.get('term','') for t in item.get('tags',[])]
            accept(item.get('title',''),urljoin(r.url,item.get('link','')),item.get('published') or item.get('created'),tags,'publisher feed')
    landing_pages=[(landing.url,soup,'')] if soup else []
    section_urls={}
    for st,sec in src.get('sections',{}).items():
        if same_site(sec,src['url']) and sec!=src['url']:section_urls[sec]=st
    for a in (soup.select('nav a[href], header a[href], .menu a[href], a[href*="category"], a[href*="/section/"]') if soup else []):
        label=plain(a.get_text(' ',strip=True));u=urljoin(landing.url,a['href'])
        if not same_site(u,src['url']) or len(label)>80 or u in section_urls or u==landing.url:continue
        hint='regional' if REGIONAL.search(label) else 'local' if LOCAL_TAG.search(label) else next((st for st in ALIASES if has_alias(label,st)),None)
        if hint:section_urls[u]=hint
    for sec,hint in list(section_urls.items())[:12]:
        rr=reader.get(sec)
        if rr:landing_pages.append((rr.url,BeautifulSoup(rr.content,'html.parser'),hint))
    buckets=[];hints={}
    for base,doc,hint in landing_pages:
        bucket=[]
        for a in doc.select('article a[href], h1 a[href], h2 a[href], h3 a[href], h4 a[href], a[href]:has(h2), a[href]:has(h3)'):
            u=canonical(urljoin(base,a['href']));p=urlsplit(u)
            if not same_site(u,src['url']) or EXCLUDE.search(p.path) or u in accepted or u in unknown or u==canonical(base) or (len(p.path)<10 and not p.query):continue
            if len(plain(a.get_text(' ',strip=True)))<12:continue
            bucket.append(u);hints.setdefault(u,hint)
        buckets.append(list(dict.fromkeys(bucket)))
    candidates=[]
    for i in range(max(map(len,buckets),default=0)):
        for b in buckets:
            if i<len(b):candidates.append(b[i])
    for u in list(dict.fromkeys(candidates))[:max_pages]:
        r=reader.get(u)
        if not r:continue
        m=metadata(BeautifulSoup(r.content,'html.parser'))
        if m:accept(m[0],r.url,m[1],m[2],'publisher article metadata',hints.get(u,''))
    if not landing and not valid_dates:status='unavailable';detail='Landing page and feeds not accessible: '+', '.join(sorted(set(reader.errors))[:3])
    elif not valid_dates:status='needs review';detail='No parseable publication timestamps found; manual verification required.'
    elif accepted:status='collected (partial)';detail=f'{len(accepted)} attributed, {len(unknown)} pending state review; bounded public crawl.'
    elif unknown:status='needs state review';detail=f'{len(unknown)} dated items await state attribution.'
    else:status='none found in crawl';detail=f'{outside} dated items outside the window; not proof that nothing was published.'
    return list(accepted.values()),list(unknown.values()),dict(status=status,detail=detail,checked_at=dt.datetime.now(IST).isoformat(timespec='seconds'),dated_metadata=valid_dates,errors=sorted(set(reader.errors))[:6])
def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.tmp');temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--edition');ap.add_argument('--pages',type=int,default=55);ap.add_argument('--workers',type=int,default=8);ap.add_argument('--output',type=Path,default=ROOT/'data');ap.add_argument('--precollect',action='store_true');ap.add_argument('--source-budget',type=int,default=130);a=ap.parse_args()
    now=dt.datetime.now(IST);day=dt.date.fromisoformat(a.edition) if a.edition else (now.date() if a.precollect or now.hour>=14 else now.date()-dt.timedelta(days=1));cutoff=dt.datetime.combine(day,dt.time(14),IST);start=cutoff-dt.timedelta(days=1)
    if cutoff>now and not a.precollect:raise SystemExit('Future cutoff; use --precollect.')
    end=min(now,cutoff);articles=[];unknown=[];statuses={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(a.workers,8))) as pool:
        jobs={pool.submit(collect_source,s,start,end,max(0,min(a.pages,120)),max(20,a.source_budget)):s for s in SOURCES}
        for f in concurrent.futures.as_completed(jobs):
            src=jobs[f]
            try:ar,un,st=f.result()
            except Exception as e:ar,un,st=[],[],dict(status='error',detail=type(e).__name__+': '+str(e)[:160])
            articles.extend(ar);unknown.extend(un);statuses[src['id']]=st;print(src['name'],st['status'],len(ar),flush=True)
    if not any(s['status'] in ('collected (partial)','none found in crawl','needs state review') for s in statuses.values()):
        raise SystemExit('No dated publisher metadata collected; prior edition preserved.')
    prior_path=a.output/'archive'/f'{day.isoformat()}.json'
    if prior_path.exists():
        prior=json.loads(prior_path.read_text(encoding='utf-8'));seen={(x['source'],canonical(x['url'])) for x in articles}
        for item in prior.get('articles',[]):
            if within(item.get('published'),start,end) and (item['source'],canonical(item['url'])) not in seen:
                articles.append(item);seen.add((item['source'],canonical(item['url'])))
        for sid,st in statuses.items():
            n=sum(x['source']==sid for x in articles)
            if n:st['detail']+=f' {n} retained in edition, including earlier checked links.'
    if not articles:raise SystemExit('No attributed articles; previous edition retained.')
    articles.sort(key=lambda x:x['published'],reverse=True)
    data=dict(edition=day.isoformat(),mode='collected',generated_at=dt.datetime.now(IST).isoformat(timespec='seconds'),cutoff=cutoff.isoformat(),collected_through=end.isoformat(),window=f'{start:%d %b %Y %H:%M} to {end:%d %b %Y %H:%M} IST (collection window checked; target cutoff {cutoff:%H:%M} IST). Date-only reports from either boundary date are flagged; exact eligibility unknown. Partial bounded crawl; not exhaustive.',articles=articles,unassigned=unknown,status=statuses)
    atomic(a.output/'archive'/f'{day.isoformat()}.json',data)
    atomic(a.output/'manifest.json',sorted([p.stem for p in (a.output/'archive').glob('????-??-??.json')],reverse=True))
    latest=a.output/'latest.json'
    if not latest.exists() or json.loads(latest.read_text(encoding='utf-8')).get('edition','')<=day.isoformat():atomic(latest,data)
    print(f'Collected {len(articles)} records; {len(unknown)} pending review.')
if __name__=='__main__':main()
