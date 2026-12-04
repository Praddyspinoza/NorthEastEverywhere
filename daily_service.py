"""CI: collect into a temporary directory, prepare the matching PDF, then publish.
The git commit and Pages artifact contain one consistent generation."""
import argparse, datetime as dt, json, shutil, subprocess, sys, tempfile
from pathlib import Path
from zoneinfo import ZoneInfo
from build_pdf import render
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
IST=ZoneInfo('Asia/Kolkata')
def load(p):return json.loads(p.read_text(encoding='utf-8'))
def main():
    p=argparse.ArgumentParser();p.add_argument('--collect-publish',action='store_true');p.parse_args()
    day=dt.datetime.now(IST).date().isoformat()
    with tempfile.TemporaryDirectory(prefix='northeast-') as tmp:
        stage=Path(tmp)/'data'
        shutil.copytree(DATA,stage)
        subprocess.run([sys.executable,str(ROOT/'collect.py'),'--edition',day,'--precollect','--output',str(stage),'--workers','8','--source-budget','130','--pages','55'],check=True,timeout=1100)
        edition=load(stage/'archive'/f'{day}.json')
        if edition['edition']!=day or not edition['articles']:raise RuntimeError('Empty or invalid edition')
        if load(stage/'latest.json')['edition']!=day:raise RuntimeError('Invalid edition pointer')
        render(edition,load(ROOT/'sources.json'),stage/'pdfs'/f'{day}.pdf')
        for date in load(stage/'manifest.json'):
            if not (stage/'archive'/f'{date}.json').exists() or not (stage/'pdfs'/f'{date}.pdf').read_bytes().startswith(b'%PDF-'):raise RuntimeError('Incomplete archive '+date)
        shutil.copytree(stage,DATA,dirs_exist_ok=True)
        print('Ready to publish',day,len(edition['articles']),'reports')
if __name__=='__main__':main()
