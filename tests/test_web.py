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
