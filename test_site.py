import os, unittest
os.environ.update(ROKHSHO_OFFLINE='1',DATABASE_URL='sqlite://',PRODUCTION='0',SECRET_KEY='test-only')
if os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('TEST_LOCAL_POSTGRES') == '1':
    # Never point the destructive test fixture at a deployment URL.
    os.environ['DATABASE_URL'] = 'postgresql://postgres:local_ci_only@127.0.0.1:5432/rokhsho_ci'
from app import app,db,migrate,Game,limits

class Site(unittest.TestCase):
    def test_health_and_render_revision(self):
        from unittest.mock import patch
        with patch.dict(os.environ, RENDER_GIT_COMMIT='1234abcd' * 5):
            self.assertEqual(self.a.get('/version').get_json(), {'version':'1234abcd'})
        with patch.object(db.session, 'get', side_effect=AssertionError('unexpected database lookup')):
            response = self.a.get('/healthz')
            self.assertEqual(response.get_json(), {'status':'ok'})
            self.assertNotIn('Set-Cookie', response.headers)
            self.assertEqual(self.a.head('/healthz').status_code, 200)

    def test_public_version(self):
        from unittest.mock import patch
        with patch.dict(os.environ, VERCEL_GIT_COMMIT_SHA='abcd1234' * 5):
            response = self.a.get('/version')
            self.assertEqual(response.get_json(), {'version':'abcd1234'})
            self.assertNotIn('Set-Cookie',response.headers)

    def setUp(self):
        app.config.update(TESTING=True)
        limits.clear()
        with app.app_context():
            db.drop_all()
            migrate()
        self.a=app.test_client()
        self.b=app.test_client()

    def post(self,c,path,**data):
        with c.session_transaction() as s: data['csrf']=s['csrf']
        return c.post(path,data=data)

    def signup(self,c,name):
        self.assertEqual(c.get('/auth').status_code,200)
        r=self.post(c,'/auth',action='register',name=name,email=name+'@gmail.com',password='abcdefghijk',chess1='user1')
        self.assertIn(r.location,('/','/archive'))

    def test_pages(self):
        self.assertEqual(self.a.get('/').status_code,200)
        self.assertEqual(self.a.get('/archive').status_code,302)
        self.assertEqual(self.a.get('/missing').status_code,404)
        self.assertEqual(self.a.post('/auth').status_code,400)
        self.signup(self.a,'alpha')
        for path in ['/','/profile','/analysis','/board','/archive','/explore','/events','/piece/K','/archive?mode=saved']:
            with self.subTest(path=path):self.assertEqual(self.a.get(path).status_code,200)
        self.post(self.a,'/profile',name='new',chess1='account',chess2='other')
        self.assertIn(b'account',self.a.get('/profile').data)
        self.post(self.a,'/logout')
        self.a.get('/auth')
        self.assertEqual(self.post(self.a,'/auth',email='alpha@gmail.com',password='badpassword').location,'/auth')
        self.assertEqual(self.post(self.a,'/auth',email='alpha@gmail.com',password='abcdefghijk').location,'/')

    def test_games(self):
        a,b=self.a,self.b
        self.signup(a,'alpha')
        self.signup(b,'beta')
        self.assertEqual(self.post(a,'/import',pgn='nonsense').location,'/analysis')
        self.assertEqual(self.post(a,'/import',pgn='[Event "Test"]\n\n1. e4 e5 2. Nf3 *').location,'/analysis/1')
        self.assertEqual(b.get('/analysis/1').status_code,404)
        self.assertIn(b'e2e4',a.get('/analysis/1').data)
        self.post(a,'/game/1',action='public')
        self.assertNotIn(b'Test',b.get('/events').data)
        self.assertEqual(self.post(b,'/game/1',action='private').status_code,403)
        for action in ('star','save','comment'):
            self.assertEqual(self.post(b,'/game/1',action=action,body='<script>bad</script>').status_code,302)
        self.assertIn(b'&lt;script&gt;',a.get('/analysis/1').data)
        self.assertIn(b'Test',b.get('/archive?mode=saved').data)
        self.assertIn(b'Test',a.get('/').data)
        self.post(a,'/game/1',action='private')
        self.assertNotIn(b'Test',b.get('/archive?mode=saved').data)
        self.assertEqual(b.get('/analysis/1').status_code,404)

    def test_board(self):
        import chess
        self.signup(self.a,'alpha')
        data=dict(start=chess.STARTING_FEN,line='e2e4')
        self.assertIn('e7e5',self.post(self.a,'/api/position',**data).json['legal'])
        self.assertEqual(self.post(self.a,'/import',**data).status_code,302)
        self.assertEqual(self.post(self.a,'/api/position',start=chess.STARTING_FEN,line='e2e5').status_code,400)
        self.assertEqual(self.post(self.a,'/api/position',start='bad').status_code,400)
    def test_profile_failure_keeps_recent_games(self):
        from app import sync_worker, Remote, Member
        from unittest.mock import patch
        self.signup(self.a,'alpha')
        with app.app_context():
            uid=Member.query.one().id
        item=dict(rules='chess',url='https://www.chess.com/game/live/123',
                  pgn='[White "user1"]\n[Black "Opponent42"]\n\n1. e4 e5 *')
        responses=[{'archives':['https://api.chess.com/pub/player/user1/games/2026/12']},
                   {'games':[item]},TimeoutError(),{}]
        with patch('app.get_json',side_effect=responses*2):
            sync_worker(uid,'user1')
            sync_worker(uid,'user1')
        with app.app_context():
            self.assertEqual(Remote.query.one().info['errors'],['profile'])
            self.assertEqual(Game.query.count(),1)
        self.assertIn(b'Opponent42',self.a.get('/').data)
        self.assertIn(b'Opponent42',self.a.get('/archive').data)

    def test_broadcasts(self):
        from app import select_events
        url='https://lichess.org/broadcast/norway/abcD1234'
        tour=dict(name='Norway Chess',tier=4,url=url,dates=[1760000000000])
        events=select_events({'active':[{'tour':tour,'round':{'ongoing':True}},
            {'tour':dict(tour,name='Local Open',url=url[:-1]+'1')},
            {'tour':dict(tour,url='javascript:alert(1)')}],
            'past':{'currentPageResults':[{'tour':tour}]}})
        self.assertEqual([x['url'] for x in events],[url])
        self.assertEqual(events[0]['status'],'پخش زنده')
        self.assertEqual(self.a.get('/api/major-events').get_json()['events'],[])

    def test_import_and_limits(self):
        import io, json, chess
        from unittest.mock import patch
        from pathlib import Path
        self.signup(self.a,'alpha')
        with patch('app.engine_path',Path('missing-engine-test.exe')):
            self.assertEqual(self.post(self.a,'/api/position',evaluate='1',start=chess.STARTING_FEN).status_code,503)
        payload=json.dumps({'games':[{'rules':'chess','pgn':'[Event "Open (A)"]\n\n1. e4 e5 *'}]})
        with patch('app.urllib.request.urlopen',side_effect=lambda *a,**k:io.BytesIO(payload.encode())):
            for _ in range(2):
                self.assertEqual(self.post(self.a,'/import',account='user1',month='2025-01').location,'/archive')
            with app.app_context(): self.assertEqual(Game.query.count(),1)
        with patch('app.urllib.request.urlopen',side_effect=TimeoutError):
            self.assertEqual(self.post(self.a,'/import',account='user1',month='2025-01').location,'/analysis')
        self.b.get('/auth')
        for _ in range(10): r=self.post(self.b,'/auth',email='bad',password='bad')
        self.assertEqual(r.status_code,429)

    def test_signup_errors(self):
        self.a.get('/auth')
        for email,account in [('bad@example.com','valid'),('good@gmail.com','../bad')]:
            r=self.post(self.a,'/auth',action='register',email=email,name='test',password='1234567890',chess1=account)
            self.assertEqual(r.location,'/auth?mode=register')
        self.assertEqual(self.a.get('/profile').status_code,302)
        from app import error
        from werkzeug.exceptions import InternalServerError
        with app.test_request_context('/'):
            self.assertEqual(error(InternalServerError())[1],500)

if __name__=='__main__':unittest.main()



