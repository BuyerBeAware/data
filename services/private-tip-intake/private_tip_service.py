"""Private BBA tip intake. Never writes consumer feeds or public research artifacts."""
import base64,hashlib,hmac,io,json,math,os,sqlite3,time,uuid
from pathlib import Path
from urllib.parse import urlsplit
MAX_BODY=8_000_000

def validate(raw):
    if not isinstance(raw,dict) or raw.get('schemaVersion')!=1 or raw.get('researchConsent') is not True:raise ValueError('schema')
    ident=str(uuid.UUID(raw['id']))
    for key,limit in [('name',140),('description',6000)]:
        if not isinstance(raw.get(key),str) or not raw[key].strip() or len(raw[key])>limit:raise ValueError(key)
    for key,limit in [('latitude',90),('longitude',180)]:
        v=raw.get(key)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or abs(v)>limit:raise ValueError(key)
    urls=raw.get('websites',[])
    if not isinstance(urls,list) or len(urls)>10:raise ValueError('websites')
    for value in urls:
        if not isinstance(value,str) or len(value)>2048:raise ValueError('website')
        u=urlsplit(value)
        if u.scheme!='https' or not u.hostname or u.username or u.password:raise ValueError('website')
    photos=raw.get('photos',[])
    if not isinstance(photos,list) or len(photos)>6:raise ValueError('photos')
    clean_photos=[];total=0
    for photo in photos:
        from PIL import Image
        data=base64.b64decode(photo['jpeg'],validate=True);total+=len(data)
        if total>4_000_000 or len(data)>650_000:raise ValueError('photo budget')
        with Image.open(io.BytesIO(data)) as image:
            if image.format!='JPEG' or image.width*image.height>4_000_000:raise ValueError('photo type/size')
            # Re-encode only pixels, excluding EXIF/GPS and other input metadata.
            buf=io.BytesIO();image.convert('RGB').save(buf,format='JPEG',quality=80)
        clean_photos.append({'id':str(uuid.UUID(photo['id'])),'jpeg':base64.b64encode(buf.getvalue()).decode()})
    return {'schemaVersion':1,'id':ident,'name':raw['name'].strip(),'description':raw['description'].strip(),
      'latitude':raw['latitude'],'longitude':raw['longitude'],'websites':urls,'photos':clean_photos,
      'status':'pending_research','publicationAllowed':False}

def create_app(db_path,review_token,clock=time.time):
    if not isinstance(review_token,str) or len(review_token)<32:raise ValueError('Review token required; configure on server only')
    path=Path(db_path);path.parent.mkdir(parents=True,exist_ok=True);path.touch(mode=0o600,exist_ok=True);path.chmod(0o600)
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE IF NOT EXISTS tips(id TEXT PRIMARY KEY, received REAL, digest TEXT, payload TEXT, status TEXT, review TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS limits(key TEXT PRIMARY KEY, window INTEGER, count INTEGER)')
    def app(env,start):
        def reply(code,value):
            body=json.dumps(value,separators=(',',':')).encode();start(str(code)+' '+{200:'OK',201:'Created',400:'Bad Request',401:'Unauthorized',404:'Not Found',409:'Conflict',413:'Payload Too Large',429:'Too Many Requests',503:'Service Unavailable'}[code], [('Content-Type','application/json'),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Content-Length',str(len(body)))]);return [body]
        route=env.get('PATH_INFO','');method=env.get('REQUEST_METHOD','GET')
        if method=='GET' and route=='/health':return reply(200,{'status':'ok'})
        auth=env.get('HTTP_AUTHORIZATION','')
        authorized=hmac.compare_digest(auth,'Bearer '+review_token)
        if not(method=='POST' and route=='/tips') and not authorized:return reply(401,{'error':'unauthorized'})
        try:
            with sqlite3.connect(path,timeout=15) as db:
                db.execute('DELETE FROM tips WHERE received < ?', (clock()-30*86400,))
                if method=='GET' and route in ('/tips','/reviews'):
                    sql='SELECT payload,status,review FROM tips'+(" WHERE status='pending_research'" if route=='/tips' else '')+' ORDER BY received LIMIT 20'
                    rows=[dict(tip=json.loads(p),status=s,review=json.loads(r) if r else None) for p,s,r in db.execute(sql)]
                    return reply(200,{'items':rows,'publicationAllowed':False})
                if method!='POST' or not(route=='/tips' or route.startswith('/reviews/')):return reply(404,{'error':'not_found'})
                size=int(env.get('CONTENT_LENGTH','0'))
                if not 0<size<=MAX_BODY:return reply(413,{'error':'body_size'})
                body=env['wsgi.input'].read(size)
                if len(body)!=size:return reply(400,{'error':'body_incomplete'})
                raw=json.loads(body)
                if route=='/tips':
                    ident=str(uuid.UUID(raw['id']));digest=hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                    if env.get('HTTP_IDEMPOTENCY_KEY','').lower()!=ident:return reply(400,{'error':'idempotency_key'})
                    old=db.execute('SELECT digest FROM tips WHERE id=?',(ident,)).fetchone()
                    if old:return reply(200 if hmac.compare_digest(old[0],digest) else 409, {'id':ident} if hmac.compare_digest(old[0],digest) else {'error':'id_conflict'})
                    key=hmac.new(review_token.encode(),env.get('REMOTE_ADDR','unknown').encode(),hashlib.sha256).hexdigest();window=int(clock()//3600)
                    db.execute('BEGIN IMMEDIATE') if not db.in_transaction else None
                    prior=db.execute('SELECT window,count FROM limits WHERE key=?',(key,)).fetchone();count=prior[1] if prior and prior[0]==window else 0
                    if count>=10:return reply(429,{'error':'rate_limit'})
                    if db.execute('SELECT count(*) FROM tips').fetchone()[0]>=500:return reply(503,{'error':'queue_full'})
                    tip=validate(raw)
                    db.execute('INSERT OR REPLACE INTO limits VALUES(?,?,?)',(key,window,count+1))
                    db.execute('DELETE FROM limits WHERE window < ?',(window-24,))
                    db.execute('INSERT INTO tips VALUES(?,?,?,?,?,NULL)',(ident,clock(),digest,json.dumps(tip),tip['status']))
                    return reply(201,{'id':ident,'status':'received_for_research'})
                ident=str(uuid.UUID(route.rsplit('/',1)[-1]))
                if not isinstance(raw,dict) or raw.get('publicationAllowed') is not False or raw.get('status') not in ('needs_research','candidate_review','rejected'):raise ValueError('review')
                if len(body)>500_000:raise ValueError('review size')
                result=db.execute('UPDATE tips SET status=?,review=? WHERE id=?',(raw['status'],json.dumps(raw),ident))
                return reply(200 if result.rowcount else 404,{'id':ident,'status':raw['status']})
        except (ValueError,KeyError,TypeError,OverflowError,OSError):return reply(400,{'error':'invalid_tip'})
        except sqlite3.Error:return reply(503,{'error':'storage_unavailable'})
    return app

def create_app_from_env():
    return create_app(os.environ.get('BBA_TIP_DB_PATH','/data/tips.sqlite'),os.environ['BBA_TIP_REVIEW_TOKEN'])
