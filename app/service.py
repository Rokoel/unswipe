from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
from psycopg.types.json import Jsonb
from app.db import settings
from matching.engine import match,valid
UTC=timezone.utc
MSK=ZoneInfo('Europe/Moscow')
def now(): return datetime.now(UTC)
def event(c,u,name,props=None):
    c.execute('INSERT INTO events(user_id,name,props) VALUES (%s,%s,%s)',(u,name,Jsonb(props or {})))
def notify(c,u,key,text,link='/meetings'):
    c.execute('INSERT INTO notifications(user_id,key,text,link) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',(u,key,text,link))
def weekly(c):
    d=now().astimezone(MSK)
    for i in range(15):
        day=d+timedelta(days=i)
        if day.weekday() in (3,5):
            t=day.replace(hour=19,minute=30 if day.weekday()==3 else 0,second=0,microsecond=0)
            if t>now(): c.execute('INSERT INTO slots(starts_at) VALUES (%s) ON CONFLICT DO NOTHING',(t,))
def candidates(c,slot):
    rows=c.execute("SELECT u.*,r.activity FROM requests r JOIN users u ON u.id=r.user_id WHERE r.slot_id=%s AND r.status='open' AND u.status='active'",(slot,)).fetchall()
    for u in rows:
        today=now().date(); birth=u['birth']
        u['age']=today.year-birth.year-((today.month,today.day)<(birth.month,birth.day))
        u['priority']=bool(u['priority_until'] and u['priority_until']>now())
        u['excluded']=[r['id'] for r in c.execute("SELECT to_id AS id FROM blocks WHERE from_id=%s UNION SELECT from_id FROM blocks WHERE to_id=%s UNION SELECT b.user_id FROM seats a JOIN seats b ON a.table_id=b.table_id WHERE a.user_id=%s AND a.status='attended' AND b.status='attended'",(u['id'],)*3)]
    return rows
def run(c,slot):
    result=match(candidates(c,slot),settings(c))
    for t in result['tables']:
        v=c.execute('SELECT id FROM venues WHERE active AND district=%s AND budget=%s AND activity=%s AND max_size >= %s ORDER BY id LIMIT 1',(t['district'],t['budget'],t['activity'],len(t['members']))).fetchone()
        t['venue']=v['id'] if v else None
    c.execute("UPDATE slots SET result=%s,status='matching' WHERE id=%s AND status IN ('open','matching')",(Jsonb(result),slot))
    return result
def publish(c,slot):
    s=c.execute('SELECT * FROM slots WHERE id=%s FOR UPDATE',(slot,)).fetchone()
    if not s or s['status']!='matching': return
    p=settings(c)
    lookup={u['id']:u for u in candidates(c,slot)}
    for t in s['result']['tables']:
        if not t['venue']: raise ValueError('Назначьте место встречи')
        if any(i not in lookup for i in t['members']) or not valid([lookup[i] for i in t['members']],p): raise ValueError('Нарушены ограничения подбора')
        v=c.execute('SELECT * FROM venues WHERE id=%s AND active',(t['venue'],)).fetchone()
        if not v or v['max_size']<len(t['members']) or any(v['district'] not in lookup[i]['districts'] or v['budget']!=lookup[i]['budget'] or v['activity']!=lookup[i]['activity'] for i in t['members']): raise ValueError('Место не подходит')
    for t in s['result']['tables']:
        tid=c.execute('INSERT INTO tables(slot_id,venue_id,goal,activity) VALUES (%s,%s,%s,%s) RETURNING id',(slot,t['venue'],t['goal'],t['activity'])).fetchone()['id']
        for u in t['members']:
            price=p['seat_price'] if c.execute('SELECT 1 FROM seats WHERE user_id=%s AND paid_at IS NOT NULL',(u,)).fetchone() else p['first_seat_price']
            deadline=max(now()+timedelta(minutes=5),s['starts_at']-timedelta(hours=p['publish_hours']-p['pay_window_hours']))
            sid=c.execute('INSERT INTO seats(table_id,user_id,price,deadline) VALUES (%s,%s,%s,%s) RETURNING id',(tid,u,price,deadline)).fetchone()['id']
            c.execute("UPDATE requests SET status='matched' WHERE user_id=%s AND slot_id=%s",(u,slot))
            notify(c,u,f'match:{sid}',f'Мы нашли вам компанию! Участников: {len(t["members"])}. Стоимость: {price} ₽.',f'/seat/{sid}')
            event(c,u,'match_published')
    c.execute("UPDATE requests SET status='standby' WHERE slot_id=%s AND status='open'",(slot,))
    c.execute("UPDATE slots SET status='published' WHERE id=%s",(slot,))
def tick(c):
    weekly(c)
    p=settings(c)
    for s in c.execute("SELECT * FROM slots WHERE status='open' AND starts_at <= now()+%s",(timedelta(hours=p['cutoff_hours']),)).fetchall(): run(c,s['id'])
    for s in c.execute("SELECT s.*,t.activity,t.status AS table_status,l.starts_at,v.name,v.address FROM seats s JOIN tables t ON t.id=s.table_id JOIN slots l ON l.id=t.slot_id JOIN venues v ON v.id=t.venue_id").fetchall():
        sid,u=s['id'],s['user_id']
        hours=(s['starts_at']-now()).total_seconds()/3600
        if s['status']=='awaiting_payment' and s['deadline']<=now():
            c.execute("UPDATE seats SET status='released' WHERE id=%s",(sid,))
            event(c,u,'seat_released')
            notify(c,u,f'release:{sid}','Срок оплаты истёк.')
        if s['table_status']!='cancelled' and s['status'] in ('paid','attended','no_show'):
            if hours<=p['reveal_hours']: notify(c,u,f'reveal:{sid}',f'Место встречи: {s["name"]}, {s["address"]}.',f'/seat/{sid}')
            if hours<=p['reminder_hours'] and hours>0: notify(c,u,f'remind:{sid}','Сегодня встреча! Вопрос для знакомства: какое хобби вы хотели бы попробовать?',f'/seat/{sid}')
            if hours<=-p['feedback_hours']: notify(c,u,f'feedback:{sid}','Как прошла встреча?',f'/seat/{sid}')

    for t in c.execute("SELECT t.id,t.slot_id,count(*) FILTER (WHERE s.status IN ('paid','awaiting_payment')) remaining,count(*) total FROM tables t JOIN seats s ON s.table_id=t.id JOIN slots l ON l.id=t.slot_id WHERE t.status='published' AND l.starts_at>now() GROUP BY t.id,t.slot_id").fetchall():
        if t['remaining'] < (2 if t['total']==2 else p['group_min']):
            for operator in c.execute("SELECT id FROM users WHERE role IN ('admin','operator') AND status='active'"):
                notify(c,operator['id'],f'underfilled:{t["id"]}','Стол требует внимания: недостаточно участников.',f'/admin/slot/{t["slot_id"]}')
