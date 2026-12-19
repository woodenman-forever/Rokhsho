import base64
import os, re, io, json, time, secrets, threading, hashlib, urllib.request
from pathlib import Path
from datetime import timedelta
import chess, chess.pgn, chess.engine, chess.svg
from flask import Flask, request, render_template, session, redirect, abort, g, flash, Response
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash

root = Path(__file__).resolve().parent
app = Flask(__name__)
on_render = os.getenv('RENDER') == 'true'
prod = os.getenv('PRODUCTION') == '1' or os.getenv('VERCEL') == '1' or on_render
database = os.getenv('DATABASE_URL','sqlite:///games.db')
if database.startswith(('postgres://','postgresql://')):
    database = 'postgresql+psycopg://' + database.split('://',1)[1]
hosts = [h.strip() for h in os.getenv('SITE_HOST','').split(',') if h.strip()]
if on_render and os.getenv('RENDER_EXTERNAL_HOSTNAME'):
    hosts.append(os.environ['RENDER_EXTERNAL_HOSTNAME'])
if os.getenv('VERCEL') == '1':
    hosts.extend(os.environ[k] for k in ('VERCEL_URL','VERCEL_BRANCH_URL','VERCEL_PROJECT_PRODUCTION_URL') if os.getenv(k))
if on_render or os.getenv('VERCEL') == '1':
    if not database.startswith('postgresql+psycopg://'):
        raise RuntimeError('Configure PostgreSQL for cloud deployment')
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = dict(pool_pre_ping=True, pool_size=1, max_overflow=1)
if prod and not hosts:
    raise RuntimeError('Set SITE_HOST to the deployment hostname')
key = os.getenv('SECRET_KEY')
if prod and (not key or len(key)<40 or not os.getenv('DATABASE_URL')):
    raise RuntimeError('Set SECRET_KEY and DATABASE_URL')
if not key:
    path = Path(app.instance_path)/'session.key'
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        with path.open('x') as f:
            f.write(secrets.token_hex(48))
    key = path.read_text()
app.config.update(SECRET_KEY=key, SQLALCHEMY_DATABASE_URI=database,
    MAX_CONTENT_LENGTH=160000, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=prod, PERMANENT_SESSION_LIFETIME=timedelta(days=14),
    TRUSTED_HOSTS=hosts if prod else ['localhost','127.0.0.1'])
db = SQLAlchemy(app)
C,I,S = db.Column, db.Integer, db.String

class Member(db.Model):
    id=C(I,primary_key=True)
    email=C(S(100),unique=True,nullable=False)
    password=C(S(255),nullable=False)
    name=C(S(50),nullable=False)
    accounts=C(S(100),nullable=False)
    version=C(I,default=1)

class Game(db.Model):
    id=C(I,primary_key=True)
    owner=C(I,db.ForeignKey('member.id'),nullable=False)
    title=C(S(170),nullable=False)
    event=C(S(100),nullable=False)
    public=C(db.Boolean,default=False,nullable=False)
    digest=C(S(64),nullable=False)
    pgn=db.deferred(C(db.Text,nullable=False))
    __table_args__=(db.UniqueConstraint('owner','digest'), db.Index('my_games','owner','id'),
                    db.Index('feed','public','id'),db.Index('events','public','event','id'))

class Reaction(db.Model):
    game=C(I,db.ForeignKey('game.id'),primary_key=True)
    member=C(I,db.ForeignKey('member.id'),primary_key=True)
    kind=C(S(10),primary_key=True)
    __table_args__=(db.Index('saved','member','kind','game'),)

class Comment(db.Model):
    id=C(I,primary_key=True)
    game=C(I,db.ForeignKey('game.id'),nullable=False)
    member=C(I,db.ForeignKey('member.id'),nullable=False)
    body=C(S(800),nullable=False)
    __table_args__=(db.Index('discussion','game','id'),)

class Revision(db.Model):
    id=C(I,primary_key=True)

from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit,unquote
from types import SimpleNamespace

class Detail(db.Model):
    game=C(I,db.ForeignKey('game.id'),primary_key=True)
    source=C(S(32),index=True)
    stamp=C(db.BigInteger,index=True)
    speed=C(S(24),index=True)
    opening=C(S(250))
    eco=C(S(12))
    info=C(db.JSON)
    views=C(I,default=0)

class Settings(db.Model):
    member=C(I,db.ForeignKey('member.id'),primary_key=True)
    info=C(db.JSON)

class Remote(db.Model):
    member=C(I,db.ForeignKey('member.id'),primary_key=True)
    account=C(S(32),primary_key=True)
    info=C(db.JSON)
    retry=C(db.BigInteger)
    updated=C(db.BigInteger)

class Vote(db.Model):
    comment=C(I,db.ForeignKey('comment.id'),primary_key=True)
    member=C(I,db.ForeignKey('member.id'),primary_key=True)

def pref():
    row=db.session.get(Settings,g.user.id)
    return row.info if row else {}

def active():
    names=g.user.accounts.split(',')
    a=pref().get('active')
    return a if a in names else names[0]

def remote():
    r=db.session.get(Remote,(g.user.id,active()))
    return r.info if r else {}

def localdate(epoch):
    if not isinstance(epoch,(int,float)) or not 0<epoch<4102444800:return ''
    return datetime.fromtimestamp(epoch,timezone(timedelta(hours=3,minutes=30))).strftime('%Y-%m-%d')

def get_json(path):
    if not re.fullmatch('[A-Za-z0-9_/-]+',path):raise ValueError()
    req=urllib.request.Request('https://api.chess.com/pub/'+path,headers={'User-Agent':'Rokhsho/1.0 (https://github.com/woodenman-forever/Rokhsho)'})
    with urllib.request.urlopen(req,timeout=9) as resp:
        return json.loads(resp.read(24_000_000))

MAJOR = re.compile(
    r'\b(world (?:\w+ ){0,3}(?:championships?|cup)|candidates|olympiad|tata steel|'
    r'norway chess|grand chess tour|sinquefield|saint louis rapid|gashimov memorial|'
    r'sunway sitges|grenke|freestyle chess grand slam|fide grand swiss|'
    r'wijk aan zee|prague chess festival|wr chess masters)\b',re.I)
event_cache = (0, [], False)
event_lock = threading.Lock()

def select_events(data):
    result=[]
    seen=set()
    for key,group,status in [('active','in_progress','در جریان'),('upcoming','registered','به‌زودی'),('past','finished','پایان‌یافته')]:
        entries=data.get(key,[])
        if isinstance(entries,dict):entries=entries.get('currentPageResults',[])
        for entry in entries:
            tour=entry.get('tour',{})
            name=tour.get('name','')
            tier=tour.get('tier') or 0
            link=tour.get('url','')
            if not re.fullmatch(r'https://lichess\.org/broadcast/[\w-]+/[A-Za-z0-9]{8}',link):continue
            if tier<5 and not (tier==4 and MAJOR.search(name)):continue
            if re.search(r'\b(junior|youth|amateur|school|qualifier|u-?\d{1,2}|group [b-z])\b',name,re.I):continue
            if link in seen:continue
            seen.add(link)
            dates=[localdate(d/1000) for d in tour.get('dates',[]) if isinstance(d,(int,float))]
            info=tour.get('info') or {}
            live=group=='in_progress' and (entry.get('round') or {}).get('ongoing')
            result.append(dict(name=name,url=link,status='پخش زنده' if live else status,
                group=group,date=' – '.join(dict.fromkeys(dates)),speed=info.get('fideTC',''),
                players=info.get('players',''),tier=tier))
    return sorted(result,key=lambda e:(['in_progress','registered','finished'].index(e['group']),-e['tier']))[:24]

def major_events():
    global event_cache
    if os.getenv('ROKHSHO_OFFLINE')=='1':return [],False
    with event_lock:
        if event_cache[0]<=time.monotonic():
            try:
                req=urllib.request.Request('https://lichess.org/api/broadcast/top',
                    headers={'Accept':'application/json','User-Agent':'Rokhsho/1.0 (https://rokhsho.onrender.com)'})
                with urllib.request.urlopen(req,timeout=6) as response:
                    events=select_events(json.loads(response.read(3000000)))
                event_cache=(time.monotonic()+300,events,False)
            except (OSError,ValueError,TypeError,AttributeError):
                event_cache=(time.monotonic()+60,event_cache[1],True)
        return event_cache[1:]

@app.get('/api/major-events')
def broadcasts():
    events,stale=major_events()
    return dict(events=events,stale=stale)

def metadata(row,game,source='',item=None):
    item=item or {}
    h=game.headers
    def head(k):return str(h.get(k,'')).replace('?','')[:100]
    opening=head('Opening') or unquote((head('ECOUrl') or item.get('eco','')).split('/')[-1]).replace('-',' ')
    clock=head('TimeControl') or item.get('time_control','')
    if re.fullmatch(r'\d{1,6}(\+\d+)?',clock):
        first,sep,incr=clock.partition('+')
        clock=('%g'%(int(first)/60))+sep+incr
    if re.fullmatch(r'1/\d{1,9}',clock):
        clock='%g روز برای هر حرکت'%(int(clock.split('/')[1])/86400)
    end=item.get('end_time',0)
    date=localdate(end) or head('Date').strip('.')
    info=dict(white=head('White') or 'سفید',black=head('Black') or 'سیاه',wr=head('WhiteElo') or item.get('white',{}).get('rating',''),
        br=head('BlackElo') or item.get('black',{}).get('rating',''),result=head('Result') or '*',clock=clock,date=date,
        gm=any(head(side+'Title')=='GM' for side in ('White','Black')),endgame=len(game.end().board().piece_map())<=10)
    old=db.session.get(Detail,row.id)
    if not old:
        old=Detail(game=row.id);db.session.add(old)
    elif old.source or not source:return
    old.info=info;old.source=source;old.stamp=end or int(time.time())
    old.speed=item.get('time_class','')[:24];old.eco=head('ECO')[:12];old.opening=opening[:250]
    db.session.commit()

def fetch_recent(a):
    base='player/'+a+'/games/'
    months=[m[-7:] for m in get_json(base+'archives').get('archives',[]) if re.search(r'/20\d\d/(0[1-9]|1[0-2])$',m)]
    items=[]
    for month in reversed(months[-6:]):
        try:batch=get_json(base+month).get('games',[])
        except urllib.error.HTTPError as e:
            if e.code in (403,429):raise
            continue
        except (OSError,ValueError):continue
        items.extend(x for x in reversed(batch) if x.get('rules')=='chess' and x.get('pgn'))
        if len(items)>=24:break
    if months and not items:raise ValueError()
    imported=set()
    for x in sorted(items[:24],key=lambda x:x.get('end_time',0)):
        try:imported.add(save(parse(x['pgn']),a,x))
        except (ValueError,IndexError,TypeError,KeyError,RecursionError):db.session.rollback()
    if items and not imported:raise ValueError()
    return len(imported)

jobs=set()
pool=ThreadPoolExecutor(max_workers=1)
def sync_worker(uid,a):
    try:
        with app.app_context():
            g.user=db.session.get(Member,uid)
            if not g.user or a not in g.user.accounts.split(','):return
            row=db.session.get(Remote,(uid,a))
            info=dict(row.info) if row else {}
            db.session.commit()
            errors=[]
            for k,fetch in [('games',lambda:fetch_recent(a)),('profile',lambda:get_json('player/'+a)),('stats',lambda:get_json('player/'+a+'/stats'))]:
                try:
                    value=fetch()
                    if k=='profile':value={key:value.get(key) for key in ['name','username','title','country','avatar']}
                    if k=='stats':
                        value={v:value.get('chess_'+v,{}).get('last',{}).get('rating') for v in ('rapid','blitz','bullet','daily')}
                    if k=='profile' and value.get('title')=='GM':
                        for row in Detail.query.join(Game).filter(Game.owner==uid,Detail.source==a).order_by(Detail.stamp.desc()).limit(24):
                            row.info={**row.info,'gm':True}
                        db.session.commit()
                    info[k]=value
                    if k=='games':
                        info['games_at']=int(time.time())
                        info.pop('games_error',None)
                except Exception as e:
                    db.session.rollback()
                    errors.append(k)
                    if k=='games':
                        info['games_error']={404:'شناسهٔ Chess.com پیدا نشد.',429:'محدودیت درخواست Chess.com؛ کمی بعد تلاش کنید.',403:'Chess.com دسترسی سرور را رد کرد.'}.get(getattr(e,'code',0),'دریافت بازی‌ها کامل نشد. دوباره تلاش کنید.')
                    if getattr(e,'code',0) in (404,429,403):break
            now=int(time.time())
            info['errors']=errors
            info['failures']=min(6,info.get('failures',0)+1) if errors else 0
            db.session.merge(Remote(member=uid,account=a,info=info,updated=now,retry=now+(min(3600,60*2**info['failures']) if errors else 900)))
            db.session.commit()
    finally:
        with lock:jobs.discard((uid,a))

def start_sync(force=False):
    if os.getenv('ROKHSHO_OFFLINE')=='1':return False
    key=(g.user.id,active())
    with lock:
        if key in jobs:return True
        row=db.session.get(Remote,key)
        if (row and row.retry>time.time() and not (force and time.time()-row.updated>=60)) or len(jobs)>=20:return False
        jobs.add(key)
    pool.submit(sync_worker,*key)
    return True

@app.get('/api/sync')
def sync_status():
    return {'busy':(g.user.id,active()) in jobs}

@app.context_processor
def common():
    if not getattr(g,'user',None) or request.endpoint is None or getattr(g,'render_error',False):return dict(display='رخ شو',rating='—')
    r=remote()
    rating=next((v for v in r.get('stats',{}).values() if v),None)
    return dict(account=active(),prefs=pref(),rating=rating or '—',remote=r,
        display=r.get('profile',{}).get('name') or g.user.name,engine=engine_path.is_file(),busy=(g.user.id,active()) in jobs)

def cards(items):
    if not items:return items
    ids=[x.id for x in items]
    details={d.game:d for d in Detail.query.filter(Detail.game.in_(ids))}
    stars=dict(db.session.query(Reaction.game,db.func.count()).filter(Reaction.game.in_(ids),Reaction.kind=='star').group_by(Reaction.game).all())
    comments=dict(db.session.query(Comment.game,db.func.count()).filter(Comment.game.in_(ids)).group_by(Comment.game).all())
    marks={(r.game,r.kind) for r in Reaction.query.filter(Reaction.game.in_(ids),Reaction.member==g.user.id)}
    profiles=dict(db.session.query(Settings.member,Settings.info).filter(Settings.member.in_([x.owner for x in items])).all())
    people=dict(db.session.query(Member.id,Member.name).filter(Member.id.in_([x.owner for x in items])).all())
    for x in items:
        d=details.get(x.id)
        x.meta=d.info if d else {}
        x.eco=d.eco if d else ''
        x.opening=d.opening if d else ''
        x.views=d.views if d else 0
        x.speed=d.speed if d else ''
        x.stars=stars.get(x.id,0);x.comments=comments.get(x.id,0)
        x.starred=(x.id,'star') in marks;x.saved=(x.id,'save') in marks
        x.author=people[x.owner] if x.owner==g.user.id or profiles.get(x.owner,{}).get('visible') else 'عضو رخ شو'
        x.color=('سفید' if x.meta.get('white','').lower()==d.source else 'سیاه') if d and d.source else ''
    return items

def my_recent(n):
    return cards(Game.query.outerjoin(Detail).filter(Game.owner==g.user.id,db.or_(Detail.source==active(),Detail.source=='',Detail.source==None)).order_by(Detail.stamp.desc().nullslast(),Game.id.desc()).limit(n).all())

@app.post('/settings')
def settings():
    u=g.user
    v=dict(pref())
    ids=u.accounts.split(',')
    try:
        action=field('action',20)
        if action=='piece':
            piece=field('piece',1)
            if piece not in 'NBRQKP':raise ValueError
            v['piece']=piece
        elif action=='board':
            depth=field('depth',2);theme=field('theme',12)
            if depth not in ['18','20','24'] or theme not in ['green','wood','gray']:raise ValueError
            v.update(theme=theme,depth=depth)
        elif action=='privacy':v['visible']=field('value',1)=='1'
        elif action in ('connect','activate','remove','sync'):
            idx=int(field('index',1))
            if idx<0 or idx>2:raise ValueError
            if action=='connect':
                name=field('account',25).lower()
                if not re.fullmatch('[a-z0-9][a-z0-9_-]{1,24}',name) or name in ids:raise ValueError
                if idx==0:ids[0]=name;v['active']=name
                elif len(ids)<3:ids.append(name)
                else:raise ValueError
            elif action=='activate':v['active']=ids[idx]
            elif action=='remove' and idx>0:ids.pop(idx)
            elif action!='sync':raise ValueError
            u.accounts=','.join(ids)
        else:raise ValueError
    except (ValueError,IndexError):abort(400)
    db.session.merge(Settings(member=u.id,info=v));db.session.commit()
    if action in ('activate','sync','connect','remove'):
        return {'ok':True,'busy':start_sync(force=action=='sync')}
    return {'ok':True}

@app.post('/bulk')
def bulk():
    ids=request.form.getlist('ids')
    if not 1<=len(ids)<=20 or not all(re.fullmatch('[0-9]{1,9}',i) for i in ids):abort(400)
    if request.form.get('action') not in ('public','private'):abort(400)
    rows=Game.query.filter(Game.id.in_([int(i) for i in ids]),Game.owner==g.user.id).all()
    if len(rows)!=len(ids):abort(403)
    for row in rows:row.public=request.form['action']=='public'
    db.session.commit()
    return {'ok':True}

@app.post('/vote/<int:i>')
def vote(i):
    c=db.get_or_404(Comment,i)
    if not allowed(c.game).public:abort(403)
    key=(i,g.user.id)
    v=db.session.get(Vote,key)
    if v:db.session.delete(v)
    else:db.session.add(Vote(comment=i,member=g.user.id))
    db.session.commit()
    return {'votes':Vote.query.filter_by(comment=i).count()}



def migrate():
    db.create_all()
    if Revision.query.filter(Revision.id>2).first(): raise RuntimeError('Upgrade application first')
    if not db.session.get(Revision,2):
        db.session.add(Revision(id=2))
        db.session.commit()

engine_path=Path(os.getenv('STOCKFISH_PATH') or root/'stockfish'/('stockfish.exe' if os.name=='nt' else 'stockfish'))
lock=threading.Lock()
engine_slot=threading.Semaphore(1)
limits={}
dummy=generate_password_hash(secrets.token_hex())
def limit(name,n):
    with lock:
        now=time.monotonic()
        k=(name,request.remote_addr)
        if len(limits)>5000:
            for old in list(limits):
                if limits[old][0]<now: del limits[old]
        if k not in limits or limits[k][0]<now: limits[k]=[now+60,0]
        limits[k][1]+=1
        if limits[k][1]>n: abort(429)

@app.cli.command('init-db')
def init_db():
    """Initialize an empty database once before serving traffic."""
    migrate()

@app.get('/version')
def version():
    sha = os.getenv('RENDER_GIT_COMMIT') or os.getenv('VERCEL_GIT_COMMIT_SHA','')
    return {'version': sha[:8] if re.fullmatch('[a-f0-9]{40}',sha) else 'unknown'}

@app.get('/healthz')
def health():
    available=engine_path.is_file() and os.access(engine_path,os.X_OK)
    return {'status': 'ok'},200,{'X-Stockfish': 'installed' if available else 'missing'}

@app.before_request
def prepare():
    if request.endpoint in ('static','piece','version','health','broadcasts'): return
    session.setdefault('csrf',secrets.token_hex(32))
    if request.method=='POST':
        if request.form.get('csrf')!=session['csrf']: abort(400)
        limit('position',480) if request.endpoint=='api' else limit('post',120)
    g.user=db.session.get(Member,session['uid']) if session.get('uid') else None
    if g.user and g.user.version!=session.get('version'): g.user=None
    if not g.user and request.endpoint not in (None,'home','auth','piece'):
        if request.method=='POST': abort(403)

        return redirect('/auth')

@app.after_request
def headers(r):
    r.headers.update({'X-Content-Type-Options':'nosniff','Referrer-Policy':'same-origin',
        'Content-Security-Policy':"default-src 'self'; img-src 'self' data: https://lh3.googleusercontent.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    if request.endpoint not in ('static','piece'): r.headers['Cache-Control']='no-store'
    return r

@app.errorhandler(500)
@app.errorhandler(404)
@app.errorhandler(403)
@app.errorhandler(400)
@app.errorhandler(413)
@app.errorhandler(429)
@app.errorhandler(405)
def error(e):
    g.render_error=True
    db.session.rollback()
    if request.path.startswith('/api/'): return {'error':'درخواست نامعتبر یا بیش از حد مجاز'},e.code
    return render_template('10.html' if e.code==500 else '9.html',status=e.code),e.code

def field(k,n,optional=False):
    v=request.form.get(k,'').strip()
    if len(v)>n or (not v and not optional) or re.search(r'[\x00-\x1f\u202a-\u202e\u2066-\u2069]',v):
        raise ValueError
    return v

def details():
    ids=[field('chess'+str(i),25,i>1).lower() for i in (1,2,3)]
    ids=list(filter(bool,ids))
    if len(set(ids))!=len(ids) or any(not re.fullmatch('[a-z0-9][a-z0-9_-]{1,24}',v) for v in ids):
        raise ValueError
    return field('name',50),','.join(ids)

@app.route('/auth',methods=['GET','POST'])
def auth():
    if g.user: return redirect('/')
    if request.method=='GET': return render_template('12.html')
    limit('auth',10)
    register=request.form.get('action')=='register'
    try:
        email=field('email',100).lower()
        password=request.form.get('password','')
        if not re.fullmatch(r'[a-z0-9]+(?:\.[a-z0-9]+)*@gmail\.com',email) or not 10<=len(password)<=128 or not password.strip():
            raise ValueError
        email=email.split('@')[0].replace('.','')+'@gmail.com'
        u=Member.query.filter_by(email=email).first()
        if register:
            name,accounts=details()
            if u: raise ValueError
            u=Member(name=name,accounts=accounts,email=email,password=generate_password_hash(password))
            db.session.add(u)
            db.session.commit()
        elif not check_password_hash(u.password if u else dummy,password) or not u:
            raise ValueError
    except (ValueError,IntegrityError):
        db.session.rollback()
        flash('Gmail، رمز ۱۰ تا ۱۲۸ نویسه‌ای و نام‌های متفاوت Chess.com را بررسی کنید. ممکن است قبلاً عضو شده باشید.' if register else 'نشانی Gmail یا رمز رخ شو درست نیست.')
        return redirect('/auth?mode=register' if register else '/auth')
    g.user=u
    session.clear()
    session.update(csrf=secrets.token_hex(32),uid=u.id,version=u.version)
    session.permanent='remember' in request.form
    start_sync()
    return redirect('/')

@app.post('/logout')
def logout():
    g.user.version+=1
    db.session.commit()
    session.clear()
    return redirect('/')

@app.route('/profile',methods=['GET','POST'])
def profile():
    u=g.user
    if request.method=='POST':
        try:
            name=field('name',50)
            accounts=details()[1] if 'chess1' in request.form else u.accounts
            v=dict(pref())
            if 'country' in request.form:
                country=field('country',2)
                if country not in ('IR','DE','CA','--'):raise ValueError
                v.update(country=country,bio=field('bio',240,True),username=field('username',32))
            pw=request.form.get('new','')
            if pw:
                limit('password',6)
                if not 10<=len(pw)<=128 or not pw.strip() or not check_password_hash(u.password,request.form.get('old','')[:129]): raise ValueError
                u.password=generate_password_hash(pw)
                u.version+=1
                session['version']=u.version
            db.session.merge(Settings(member=u.id,info=v))
            u.name,u.accounts=name,accounts
            db.session.commit()
            flash('تغییرات ذخیره شد.')
        except ValueError: flash('نام، شناسه‌ها یا رمز را بررسی کنید.')
        return redirect('/profile')
    return render_template('3.html',recent=my_recent(5),saved=Reaction.query.join(Game,Game.id==Reaction.game).filter(Reaction.member==u.id,Reaction.kind=='save',db.or_(Game.public,Game.owner==u.id)).count(),count=Game.query.filter_by(owner=u.id).count(),ids=u.accounts.split(',')+['',''])

@app.get('/')
def home():
    if not g.user: return render_template('11.html')
    busy=start_sync()
    feed=Game.query.filter_by(public=True)
    period=request.args.get('period','all')
    ranked=feed.join(Reaction).filter(Reaction.kind=='star')
    days={'today':1,'week':7,'month':30,'year':365}.get(period)
    if days:ranked=ranked.join(Detail).filter(Detail.stamp>=int(time.time())-days*86400)
    top=ranked.group_by(Game.id).order_by(db.func.count().desc(),Game.id.desc()).limit(5).all()
    gm=feed.join(Detail).filter(Detail.info['gm'].as_boolean()==True).order_by(Game.id.desc()).limit(5).all()
    return render_template('2.html',recent=my_recent(10),feed=cards(feed.order_by(Game.id.desc()).limit(5).all()),busy=busy,
        gm=cards(gm),top=cards(top),period=period)

def last_included_id():
    v=request.args.get('before','2147483648')
    if not re.fullmatch('[0-9]{1,10}',v): abort(400)
    # Keep the inclusive bound within PostgreSQL INTEGER even on page one.
    return min(int(v)-1, 2147483647)

@app.get('/archive')
@app.get('/explore')
@app.get('/events')
def listing():
    page={'/archive':4,'/explore':5,'/events':8}[request.path]
    q=request.args.get('q','').strip()
    mode=request.args.get('mode','')
    if len(q)>80 or '\0' in q: abort(400)
    if page==8:
        events,stale=major_events()
        return render_template('8.html',events=events,feature=events[0] if events else None,stale=stale)
    rows=Game.query.outerjoin(Detail)
    cat=request.args.get('cat','all')
    speed=request.args.get('speed','all')
    period=request.args.get('period','all')
    sort=request.args.get('sort','new')
    days={'today':1,'week':7,'month':30,'year':365}.get(period)
    if days:rows=rows.filter(Detail.stamp>=int(time.time())-days*86400)
    if speed in ('rapid','blitz','classical','bullet','daily'):rows=rows.filter(Detail.speed==speed)
    if cat=='gm':rows=rows.filter(Detail.info['gm'].as_boolean()==True)
    if cat=='endgame':rows=rows.filter(Detail.info['endgame'].as_boolean()==True)
    if cat=='openings':rows=rows.filter(Detail.eco!='')
    if cat in ('mistakes','tactics'):rows=rows.filter(False)
    if sort in ('stars','comments'):
        model=Comment if sort=='comments' else Reaction
        score=db.select(db.func.count()).where(model.game==Game.id)
        if model==Reaction:score=score.where(Reaction.kind=='star')
        rows=rows.order_by(score.correlate(Game).scalar_subquery().desc())

    else:rows=rows.filter(Game.id<=last_included_id())
    if page==4 and mode!='saved':
        rows=rows.filter(Game.owner==g.user.id)
        if mode in ('public','private'): rows=rows.filter(Game.public==(mode=='public'))
    else:
        rows=rows.filter(Game.public.is_(True))
    
        if mode=='saved': rows=rows.join(Reaction,Reaction.game==Game.id).filter(Reaction.member==g.user.id,Reaction.kind=='save')
    if q: rows=rows.filter(db.or_(Detail.eco.icontains(q,autoescape=True),Detail.opening.icontains(q,autoescape=True),Game.title.icontains(q,autoescape=True),Game.event.icontains(q,autoescape=True)))
    offset=request.args.get('offset',0,type=int)
    if not 0<=offset<=100000:abort(400)
    items=rows.order_by(Game.id.desc()).offset(offset).limit(21).all()
    from urllib.parse import urlencode
    params=dict(q=q,mode=mode,cat=cat,period=period,sort=sort,speed=speed)
    if len(items)>20:
        if sort in ('stars','comments'):params['offset']=offset+20
        else:params['before']=items[19].id
    openings=[];leaders=[]
    if page==5:
        openings=db.session.query(Detail.eco,db.func.count()).join(Game,Game.id==Detail.game).filter(Game.public,Detail.eco!='').group_by(Detail.eco).order_by(db.func.count().desc()).limit(4).all()
        leaders=db.session.query(Member.name,db.func.count()).join(Game,Member.id==Game.owner).join(Reaction,Reaction.game==Game.id).join(Settings,Settings.member==Member.id).filter(Game.public,Reaction.kind=='star',Settings.info['visible'].as_boolean()==True).group_by(Member.id,Member.name).order_by(db.func.count().desc()).limit(3).all()
    counts={}
    if page==4:
        counts=dict(db.session.query(Game.public,db.func.count(Game.id)).filter(Game.owner==g.user.id).group_by(Game.public).all())
    return render_template(str(page)+'.html',counts=counts,rows=cards(items[:20]),openings=openings,leaders=leaders,params=params,nexturl='?'+urlencode(params),more=len(items)>20,q=q,mode=mode)

def allowed(i):
    if i>2147483647: abort(404)
    game=db.session.get(Game,i)
    if not game or (not game.public and game.owner!=g.user.id): abort(404)
    return game

@app.post('/game/<int:i>')
def change(i):
    game=allowed(i)
    action=request.form.get('action')
    if action in ('public','private'):
        if game.owner!=g.user.id: abort(403)
        game.public=action=='public'
    elif not game.public and action not in ('star','save'): abort(403)
    elif action=='comment':
        try: body=field('body',800)
        except ValueError: abort(400)
        db.session.add(Comment(game=i,member=g.user.id,body=body))
    elif action in ('star','save'):
        row=db.session.get(Reaction,(i,g.user.id,action))
        if row: db.session.delete(row)
        else: db.session.add(Reaction(game=i,member=g.user.id,kind=action))
    else: abort(400)
    try: db.session.commit()
    except IntegrityError: db.session.rollback()
    if request.headers.get('X-Requested-With')=='fetch':
        return {'ok':True,'stars':Reaction.query.filter_by(game=i,kind='star').count(),'on':bool(db.session.get(Reaction,(i,g.user.id,action)))}
    return redirect('/archive' if request.form.get('back')=='archive' else '/analysis/'+str(i))

def parse(raw):
    if not 1<=len(raw)<=60000 or '\0' in raw or re.search(r'[()]', re.sub(r'(?m)^\[.*?\]$|\{[^}]*\}', '', raw.replace('\r',''))):
        raise ValueError
    stream=io.StringIO(raw.strip())
    game=chess.pgn.read_game(stream)
    if not game or game.errors or stream.read().strip() or game.headers.get('Variant','Standard') not in ('Standard','Chess'):
        raise ValueError
    board=game.board()
    if not board.is_valid() or board.fullmove_number>10000 or board.halfmove_clock>10000: raise ValueError
    moves=list(game.mainline_moves())
    if len(moves)>600 or not moves and 'FEN' not in game.headers: raise ValueError
    for m in moves:
        if m not in board.legal_moves: raise ValueError
        board.push(m)
    return game

def save(game,source='',item=None):
    h=game.headers
    def clean(k,default):
        v=h.get(k,'?').strip()
        if not v or v=='?' or re.search(r'["\\\x00-\x1f\u202a-\u202e\u2066-\u2069]',v): return default
        return v[:70]
    safe=chess.pgn.Game()
    safe.setup(game.board())
    safe.add_line(list(game.mainline_moves()))
    safe.headers.update(White=clean('White','سفید'),Black=clean('Black','سیاه'),Event=clean('Event','?'))
    if h.get('Result') in ('1-0','0-1','1/2-1/2'): safe.headers['Result']=h['Result']
    pgn=str(safe)
    digest=hashlib.sha256(pgn.encode()).hexdigest()
    if item and item.get('url'):
        digest=hashlib.sha256(('chess:'+item['url']).encode()).hexdigest()
    keys=dict(owner=g.user.id,digest=digest)
    if source:
        legacy=Game.query.filter_by(owner=g.user.id,digest=hashlib.sha256(pgn.encode()).hexdigest()).first()
        if legacy and not db.session.get(Detail,legacy.id):
            legacy.digest=digest
            db.session.commit()
    row=Game.query.filter_by(**keys).first()
    if not row:
        row=Game(**keys,pgn=pgn,title=safe.headers['White']+' — '+safe.headers['Black'],event=clean('Event',''))
        db.session.add(row)
        try: db.session.commit()
        except IntegrityError:
            db.session.rollback()
            row=Game.query.filter_by(**keys).one()
    metadata(row,game,source,item)
    return row.id

@app.post('/import')
def ingest():
    limit('import',12)
    try:
        if 'account' in request.form:
            name=field('account',25)
            month=field('month',7)
            if name not in g.user.accounts.split(',') or not re.fullmatch(r'20[0-9]{2}-(0[1-9]|1[012])',month): raise ValueError
            data=get_json('player/'+name+'/games/'+month.replace('-','/'))
            ids=[]
            for item in data['games'][-20:]:
                if item.get('rules')!='chess': continue
                try: ids.append(save(parse(item['pgn']),name,item))
                except (ValueError,KeyError): continue
            flash(f'{len(ids)} بازی قابل دریافت بود. بازی تکراری دوباره ذخیره نمی‌شود.')
            return redirect('/archive')
        if 'start' in request.form:
            b=position()
            game=chess.pgn.Game.from_board(b)
        else:
            game=parse(request.form.get('pgn',''))
        return redirect('/analysis/'+str(save(game)))
    except (ValueError,KeyError,IndexError,OSError,TypeError,UnicodeError,RecursionError):
        flash('دریافت انجام نشد. اتصال و شناسه یا متن یک بازی استاندارد بدون شاخه را بررسی کنید.')
        return redirect('/analysis')

def position():
    b=chess.Board(request.form.get('start',''))
    if not b.is_valid() or b.fullmove_number>10000 or b.halfmove_clock>10000: raise ValueError
    moves=request.form.get('line','').split()
    if len(moves)>600: raise ValueError
    for m in moves:
        if m=='0000' or m=='@@@@': raise ValueError
        move=b.parse_uci(m)
        if not move: raise ValueError
        b.push(move)
    return b

pieces={s:'data:image/svg+xml;base64,'+base64.b64encode(chess.svg.piece(chess.Piece.from_symbol(s)).encode()).decode() for s in 'kqrbnpKQRBNP'}

@app.get('/board')
@app.get('/analysis')
@app.get('/analysis/<int:i>')
def board(i=None):
    if request.args.get('mode')=='mistakes' and i is None:
        latest=my_recent(1)
        if latest: return redirect('/analysis/'+str(latest[0].id)+'?mode=mistakes')
        flash('برای مرور ابتدا بازی وارد کنید.')
    game=allowed(i) if i is not None else None
    p=parse(game.pgn) if game else chess.pgn.Game()
    comments=[]
    marks=[]
    if game and game.public:
        comments=db.session.query(Comment,Member.name).join(Member).filter(Comment.game==i,Comment.id<=last_included_id()).order_by(Comment.id.desc()).limit(21).all()
        marks=[r.kind for r in Reaction.query.filter_by(game=i,member=g.user.id)]
    counts={}
    if game:
        if not db.session.get(Detail,game.id):metadata(game,p)
        cards([game])
        Detail.query.filter_by(game=i).update({Detail.views:Detail.views+1})
        db.session.commit()
        if comments:counts=dict(db.session.query(Vote.comment,db.func.count()).filter(Vote.comment.in_([c.id for c,_ in comments])).group_by(Vote.comment).all())
    return render_template('7.html' if request.path=='/board' else '6.html',game=game,votes=counts,
        pieces=pieces,start=p.board().fen(),line=' '.join(m.uci() for m in p.mainline_moves()),engine=engine_path.is_file(),
        comments=comments,marks=marks,stars=Reaction.query.filter_by(game=i,kind='star').count() if game else 0,
        month=time.strftime('%Y-%m'))

@app.get('/piece/<symbol>')
def piece(symbol):
    if len(symbol)!=1 or symbol not in 'kqrbnpKQRBNP': abort(404)
    return Response(chess.svg.piece(chess.Piece.from_symbol(symbol)),mimetype='image/svg+xml')

@app.post('/api/position')
def api():
    try:
        b=position()
        if 'evaluate' in request.form:
            limit('engine',65)
            if not engine_path.is_file() or not engine_slot.acquire(False): return {'error':'موتور در دسترس نیست یا مشغول است.'},503
            try:
                with chess.engine.SimpleEngine.popen_uci(str(engine_path),timeout=15) as sf:
                    sf.configure({'Threads':1,'Hash':16})
                    depth=int(request.form.get('depth','18'))
                    if not 8<=depth<=30:raise ValueError
                    lines=sf.analyse(b,chess.engine.Limit(time=1.2 if depth>18 else .5,depth=depth),multipv=3)
                    result=[dict(score=str(x['score'].white()),cp=x['score'].white().score(mate_score=10000),
                        pv=b.variation_san(x.get('pv',[])[:8]),moves=[m.uci() for m in x.get('pv',[])[:8]],depth=x.get('depth')) for x in lines]
                    return {'lines':result}
            except (OSError,chess.engine.EngineError,TimeoutError,KeyError): return {'error':'اجرای موتور ممکن نشد.'},503
            finally: engine_slot.release()
        outcome=b.outcome()
        rootboard=b.root()
        san=[]
        full=request.form.get('full')
        if full is not None:
            if len(full.split())>600:raise ValueError
            for code in full.split():
                m=rootboard.parse_uci(code)
                if not m:raise ValueError
                san.append(rootboard.san(m));rootboard.push(m)
        else:
            for m in b.move_stack:
                san.append(rootboard.san(m));rootboard.push(m)
        return {'moves':san,'fen':b.fen(),'legal':[m.uci() for m in b.legal_moves],
            'san':b.root().variation_san(b.move_stack),'result':outcome.result() if outcome else ''}
    except (ValueError,IndexError): return {'error':'موقعیت یا حرکت نامعتبر است.'},400


if __name__=='__main__':
    from waitress import serve
    with app.app_context(): migrate()
    print('http://127.0.0.1:5050',flush=True)
    serve(app,host='127.0.0.1',port=5050,max_request_body_size=160000)





