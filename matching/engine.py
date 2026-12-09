from itertools import combinations

def pair(a,b,params):
    if a['goal'] != b['goal'] or a['budget'] != b['budget'] or a['activity'] != b['activity']:
        return False
    if abs(a['age']-b['age']) > params['age_spread']:
        return False
    return b['id'] not in a.get('excluded',[]) and a['id'] not in b.get('excluded',[])

def valid(group,params):
    n=len(group)
    if n != 2 and not params['group_min'] <= n <= params['group_max']:
        return False
    if not all(pair(a,b,params) for a,b in combinations(group,2)):
        return False
    if not set.intersection(*(set(a['districts']) for a in group)):
        return False
    if n == 2:
        if group[0]['goal']=='networking':
            return False
        return all(a['preferred_gender'] in ('any',b['gender']) for a,b in (group,group[::-1]))
    return True

def score(group,params):
    values=[]
    for a,b in combinations(group,2):
        x,y=set(a['interests']),set(b['interests'])
        values.append(params['interest_weight'] * len(x&y)/max(1,len(x|y))+(1-params['interest_weight'])*max(0,1-abs(a['age']-b['age'])/15))
    return sum(values)/max(1,len(values))

def match(candidates,params):
    pool=sorted(candidates,key=lambda a:(not a.get('priority',False),a['id']))
    tables=[]
    while pool:
        a=pool.pop(0)
        best=None
        for n in sorted(range(2,params['group_max']+1),key=lambda n:abs(n-a['size'])):
            compatible=[b for b in pool if pair(a,b,params) and abs(b['size']-n)<=1]
            compatible.sort(key=lambda b:(not b.get('priority',False),-score([a,b],params),b['id']))
            group=[a]
            while compatible and len(group)<n:
                if n>=3 and a['goal'] in ('friends','dating'):
                    compatible.sort(key=lambda b:(sum(x['gender']==b['gender'] for x in group),not b.get('priority',False),-score([a,b],params),b['id']))
                b=compatible.pop(0)
                trial=group+[b]
                if all(pair(x,y,params) for x,y in combinations(trial,2)) and set.intersection(*(set(x['districts']) for x in trial)):
                    group=trial
                if len(group)==n:
                    break
            if len(group)==n and valid(group,params) and all(abs(x['size']-n)<=1 for x in group):
                best=group
                break
        if best:
            ids={x['id'] for x in best}
            pool=[x for x in pool if x['id'] not in ids]
            tables.append({'members':sorted(ids),'score':round(score(best,params),3),'district':sorted(set.intersection(*(set(x['districts']) for x in best)))[0],'budget':a['budget'],'activity':a['activity'],'goal':a['goal']})
    seated={i for t in tables for i in t['members']}
    return {'tables':tables,'standby':[{'id':a['id'],'reason':'Нет совместимой компании'} for a in candidates if a['id'] not in seated]}
