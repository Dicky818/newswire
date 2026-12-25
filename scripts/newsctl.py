#!/usr/bin/env python3
"""HTTP client for the NewsWire pending-queue pipeline. Never invokes an LLM API."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import httpx
from app.config import get_settings
from app.schemas import AnalysisUpdate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='http://127.0.0.1:8000')
    sub = parser.add_subparsers(dest='command',required=True)
    fetch = sub.add_parser('fetch'); fetch.add_argument('--max-per-feed',type=int,default=5); fetch.add_argument('--feeds',nargs='+')
    pending = sub.add_parser('pending'); pending.add_argument('--output',type=Path,required=True); pending.add_argument('--page-size',type=int,default=100)
    update = sub.add_parser('apply'); update.add_argument('--file',type=Path,required=True)
    local = sub.add_parser('local'); local.add_argument('--limit',type=int,default=100)
    news = sub.add_parser('news'); news.add_argument('--category'); news.add_argument('--importance'); news.add_argument('--tag'); news.add_argument('--include-keywords'); news.add_argument('--exclude-keywords'); news.add_argument('--page',type=int,default=1); news.add_argument('--limit',type=int,default=20)
    sub.add_parser('trending')
    args = parser.parse_args()
    token = get_settings().pipeline_token
    def emit(data):
        print(json.dumps(data,ensure_ascii=False,indent=2))
    with httpx.Client(base_url=args.base_url,headers={'X-Pipeline-Token':token},timeout=300) as client:
        def request(method,path,**kwargs):
            r = client.request(method,path,**kwargs)
            if r.is_error:
                raise RuntimeError(f'HTTP {r.status_code}: {r.text}')
            return r.json()
        if args.command == 'fetch':
            emit(request('POST','/api/pipeline/fetch',json={'max_per_feed':args.max_per_feed,'feed_names':args.feeds}))
        elif args.command == 'pending':
            if not 1<=args.page_size<=500:
                raise ValueError('page-size must be 1..500')
            items, cursor = [], 0
            while True:
                page = request('GET','/api/pipeline/pending',params={'after_id':cursor,'limit':args.page_size})
                if not page: break
                items.extend(page); cursor = page[-1]['id']
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(items,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            emit({'exported':len(items),'file':str(args.output)})
        elif args.command == 'apply':
            raw = json.loads(args.file.read_text(encoding='utf-8'))
            if not isinstance(raw,list) or not 1<=len(raw)<=500:
                raise ValueError('JSON must be an array of 1..500 items; use separate explicit batches for larger queues')
            payload = [AnalysisUpdate.model_validate(item).model_dump(mode='json') for item in raw]
            if len({a['news_id'] for a in payload}) != len(payload):
                raise ValueError('Duplicate news_id')
            emit(request('POST','/api/pipeline/batch_update',json=payload))
        elif args.command == 'local':
            emit(request('POST','/api/pipeline/process_local',params={'limit':args.limit}))
        elif args.command == 'news':
            params = {k:v for k,v in vars(args).items() if k in {'category','importance','tag','include_keywords','exclude_keywords','page','limit'} and v is not None}
            emit(request('GET','/api/news',params=params))
        else:
            emit(request('GET','/api/tags/trending'))

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(1)
