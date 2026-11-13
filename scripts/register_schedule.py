#!/usr/bin/env python3
"""Register a returned Heartbeat task UID for the only supported RSS callback."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from sqlalchemy import select
from app.database import SessionLocal
from app.scheduled import ScheduledTask

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--task-uid',required=True)
args=parser.parse_args()
if not args.task_uid.strip() or len(args.task_uid)>128:
    parser.error('Use the actual task_uid returned by manus-heartbeat create')
with SessionLocal() as db:
    existing=db.scalar(select(ScheduledTask).where(ScheduledTask.task_uid==args.task_uid))
    if existing:
        if existing.name!='rss-fetch':
            raise SystemExit('This task_uid already belongs to another operation')
        print('Existing RSS schedule registration preserved')
    else:
        db.add(ScheduledTask(task_uid=args.task_uid,name='rss-fetch',enabled=True))
        db.commit()
        print('RSS schedule task identity registered')
