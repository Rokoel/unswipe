import argparse
from datetime import timedelta,date
from argon2 import PasswordHasher
from app.db import db,init
from app.service import now,run,weekly
VENUES=[
("J’PAN","Мясницкая, 22с1","north",2,"Ужин"),
("J’PAN","Пятницкая, 6/1","south",2,"Ужин"),
("Cream Soda","Мясницкая, 15","north",1,"Ужин"),
("Beluga","Моховая, 15/1с1","west",3,"Ужин"),
("Убежище","Архангельский переулок, 7с1","north",1,"Настольные игры"),
("Гнездо","Лялин переулок, 8с2","north",1,"Настольные игры"),
("FFA House","Краснопролетарская, 8с1","west",1,"Настольные игры"),
("Убежище","Архангельский переулок, 7с1","north",1,"TTRPG"),
("FFA House","Краснопролетарская, 8с1","west",1,"Совместные хобби"),
]
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--users',type=int,default=10); args=parser.parse_args()
    init()
    password='DemoPassword123'; hashed=PasswordHasher().hash(password)
    with db() as c:
        weekly(c)
        for v in VENUES:
            c.execute('INSERT INTO venues(name,address,district,budget,activity) SELECT %s,%s,%s,%s,%s WHERE NOT EXISTS(SELECT 1 FROM venues WHERE name=%s AND address=%s AND activity=%s)',v+(v[0],v[1],v[4]))
        slot=c.execute("SELECT id FROM slots WHERE status='open' AND starts_at>now()+interval '52 hours' ORDER BY starts_at LIMIT 1").fetchone()['id']
        for i in range(args.users):
            size=3 if i%10<6 else 2
            goal='friends' if size==3 else 'dating'
            u=c.execute("INSERT INTO users(email,password,status,name,birth,gender,goal,size,districts,budget,interests) VALUES (%s,%s,'active',%s,%s,%s,%s,%s,ARRAY['north'],2,ARRAY['Кино','Музыка','Книги']) ON CONFLICT(email) DO UPDATE SET password=excluded.password RETURNING id",(f'demo{i+1:02}@unswipe.test',hashed,f'Демо {i+1}',date(2002,1,1),'m' if i%2 else 'f',goal,size)).fetchone()['id']
            c.execute("INSERT INTO requests(user_id,slot_id,activity) VALUES (%s,%s,'Ужин') ON CONFLICT DO NOTHING",(u,slot))
        result=run(c,slot)
        print(f'Slot {slot}: {len(result["tables"])} tables, {len(result["standby"])} standby')
    print(f'Demo password: {password}')
if __name__=='__main__': main()
