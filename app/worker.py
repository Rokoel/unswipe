import os,time,logging
import httpx
from app.db import db,init
from app.service import tick
logging.basicConfig(level=logging.INFO)
TOKEN=os.getenv('TELEGRAM_TOKEN','')
BASE=os.getenv('PUBLIC_URL','http://localhost:8000').rstrip('/')
def api(method,**data):
    response=httpx.post(f'https://api.telegram.org/bot{TOKEN}/{method}',json=data,timeout=15)
    response.raise_for_status()
    result=response.json()
    if not result['ok']: raise RuntimeError('Telegram error')
    return result['result']
def telegram(offset):
    if not TOKEN: return offset
    for update in api('getUpdates',offset=offset,timeout=0,allowed_updates=['message']):
        offset=update['update_id']+1
        msg=update.get('message',{}); text=msg.get('text',''); chat=msg.get('chat',{})
        if chat.get('type')!='private' or not text.startswith('/start link_'): continue
        with db() as c:
            code=c.execute('DELETE FROM codes WHERE code=%s AND expires>now() RETURNING user_id',(text.removeprefix('/start link_'),)).fetchone()
            if code:
                c.execute('UPDATE users SET chat_id=NULL WHERE chat_id=%s',(chat['id'],))
                c.execute("UPDATE users SET chat_id=%s WHERE id=%s AND status='active'",(chat['id'],code['user_id']))
        if code: api('sendMessage',chat_id=chat['id'],text='Telegram подключён к Unswipe.')
    with db() as c:
        for n in c.execute("SELECT n.*,u.chat_id FROM notifications n JOIN users u ON u.id=n.user_id WHERE NOT n.sent AND u.chat_id IS NOT NULL AND u.status='active' ORDER BY n.id LIMIT 30"):
            api('sendMessage',chat_id=n['chat_id'],text=n['text']+'\n'+BASE+n['link'])
            c.execute('UPDATE notifications SET sent=true WHERE id=%s',(n['id'],))
    return offset
def main():
    init(); offset=0
    while True:
        try:
            with db() as c:
                c.execute('SELECT pg_advisory_xact_lock(9012)')
                tick(c)
            offset=telegram(offset)
        except Exception as exc:
            logging.warning('Worker error: %s',type(exc).__name__)
        time.sleep(10)
if __name__=='__main__': main()
