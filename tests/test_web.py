import os
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db import db
from uuid import uuid4
pytestmark=pytest.mark.skipif(not os.getenv('DATABASE_URL'),reason='PostgreSQL required')
def test_signup_and_login():
    with TestClient(app) as client:
        assert client.get('/healthz').status_code==200
        assert client.get('/signup').status_code==200
        email=f'{uuid4()}@example.test'
        def post(path,data):
            return client.post(path,data={'csrf':client.cookies['csrf'],**data},follow_redirects=False)
        assert post('/signup',{'email':email,'password':'safe-test-password'}).status_code==303
        assert client.get('/profile').status_code==200
        data=dict(name='Демо',birth='2000-01-01',gender='m',goal='friends',size='3',preferred_gender='any',budget='2',districts=['north'],interests=['Кино','Музыка','Книги'],rules='on',privacy='on',consent='on')
        assert post('/profile',data).status_code==303
        assert client.get('/book').status_code==200
        with db() as c:
            assert c.execute('SELECT status FROM users WHERE email=%s',(email,)).fetchone()['status']=='active'
        assert post('/logout',{}).status_code==303
        assert post('/login',{'email':email.upper(),'password':'safe-test-password'}).status_code==303

def test_demo_payment_flow():
    from datetime import date,timedelta
    from argon2 import PasswordHasher
    from app.service import now,run,publish,tick
    from app.db import settings
    import secrets
    with TestClient(app) as client:
        with db() as c:
            slot=c.execute("INSERT INTO slots(starts_at,demo) VALUES (%s,true) RETURNING id",(now()+timedelta(days=20),)).fetchone()['id']
            ids=[]
            hashed=PasswordHasher().hash('demo-password')
            for i in range(10):
                u=c.execute("INSERT INTO users(email,password,status,name,birth,gender,goal,size,districts,budget,interests) VALUES (%s,%s,'active',%s,%s,%s,%s,%s,ARRAY['north'],2,ARRAY['Кино','Музыка','Книги']) RETURNING id",(f'{uuid4()}@example.test',hashed,f'Test {i}',date(2000,1,1),'m' if i%2 else 'f','friends' if i<6 else 'dating',3 if i<6 else 2)).fetchone()['id']
                ids.append(u)
                c.execute("INSERT INTO requests(user_id,slot_id,activity) VALUES (%s,%s,'Ужин')",(u,slot))
            result=run(c,slot)
            assert sorted(len(t['members']) for t in result['tables'])==[2,2,3,3]
            publish(c,slot)
            seats=c.execute("SELECT s.* FROM seats s JOIN tables t ON t.id=s.table_id WHERE t.slot_id=%s ORDER BY s.user_id",(slot,)).fetchall()
            assert len(seats)==10 and all(s['price']==settings(c)['first_seat_price'] for s in seats)
            tokens=[]
            for uid in ids[:2]:
                token=secrets.token_urlsafe(32);tokens.append(token)
                c.execute('INSERT INTO sessions VALUES (%s,%s,%s)',(token,uid,now()+timedelta(days=1)))
        client.cookies.set('session',tokens[0])
        assert client.get(f'/seat/{seats[0]["id"]}').status_code==200
        csrf=client.cookies['csrf']
        assert client.post(f'/seat/{seats[1]["id"]}/pay',data={'csrf':csrf},follow_redirects=False).status_code==404
        assert client.post(f'/seat/{seats[0]["id"]}/pay',data={'csrf':csrf},follow_redirects=False).status_code==303
        assert client.post(f'/seat/{seats[0]["id"]}/pay',data={'csrf':csrf},follow_redirects=False).status_code==303
        with db() as c:
            assert c.execute('SELECT status FROM seats WHERE id=%s',(seats[0]['id'],)).fetchone()['status']=='paid'
            assert c.execute("SELECT count(*) n FROM events WHERE user_id=%s AND name='seat_paid'",(ids[0],)).fetchone()['n']==1
            c.execute('UPDATE seats SET deadline=now()-interval \'1 minute\' WHERE table_id IN (SELECT id FROM tables WHERE slot_id=%s)',(slot,))
            tick(c)
            assert c.execute('SELECT status FROM seats WHERE id=%s',(seats[1]['id'],)).fetchone()['status']=='released'
