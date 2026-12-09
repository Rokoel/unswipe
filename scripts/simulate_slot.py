import argparse,random
from matching.engine import match
P=dict(group_min=3,group_max=6,age_spread=7,interest_weight=.6)
def main():
    p=argparse.ArgumentParser();p.add_argument('--users',type=int,default=60);p.add_argument('--seed',type=int,default=1);a=p.parse_args()
    rng=random.Random(a.seed)
    users=[dict(id=i,goal='friends',budget=2,activity='Ужин',age=rng.randint(20,27),size=rng.randint(2,6),gender=rng.choice(['m','f']),preferred_gender='any',districts=['north'],interests=rng.sample(['a','b','c','d','e'],3)) for i in range(a.users)]
    result=match(users,P); print(result); print('Fill rate:',sum(len(t['members']) for t in result['tables'])/max(1,a.users))
if __name__=='__main__': main()
