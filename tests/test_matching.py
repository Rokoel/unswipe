from matching.engine import match,valid,score
P=dict(group_min=3,group_max=6,age_spread=7,interest_weight=.6)
def user(i,size=3):
    return dict(id=i,goal='friends',budget=2,activity='dinner',age=23,size=size,gender='m' if i%2 else 'f',preferred_gender='any',districts=['north'],interests=['a','b','c'])
def test_demo():
    users=[user(i,3 if i<6 else 2) for i in range(10)]
    result=match(users,P)
    assert sorted(len(t['members']) for t in result['tables'])==[2,2,3,3]
    assert not result['standby']
    assert all(valid([users[i] for i in t['members']],P) for t in result['tables'])
def test_block():
    a,b=user(0,2),user(1,2);a['excluded']=[1]
    assert not match([a,b],P)['tables']
def test_constraints():
    a,b=user(0,2),user(1,2)
    assert valid([a,b],P)
    assert score([a,b],P)==1
    for key,value in [('age',50),('districts',['west']),('budget',3),('goal','dating'),('activity','games'),('preferred_gender','m')]:
        assert not valid([a,dict(b,**{key:value})],P)
