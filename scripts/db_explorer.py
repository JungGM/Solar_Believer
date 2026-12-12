"""Local, read-only PostgreSQL explorer. No password is read or displayed."""
import json
import subprocess
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

CAT = {}
TABLES = {}

def query(sql):
    # Local Unix socket uses the running container's configured account, no credential extraction.
    p = subprocess.run(['docker', 'exec', '-i', 'solar-db-postgres', 'sh', '-c',
        'psql -X -A -t -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'],
        input="BEGIN READ ONLY; SET LOCAL statement_timeout='5s';\n" + sql + '\nCOMMIT;\n',
        text=True, encoding='utf-8', capture_output=True, timeout=15,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if p.returncode:
        raise RuntimeError('조회 실패 또는 시간 제한 초과. Docker 실행 상태를 확인하세요.')
    return json.loads(p.stdout.strip())

CATALOG_SQL = """SELECT json_build_object(
 'revision',(SELECT version_num FROM public.alembic_version),
 'captured_at',now(),
 'tables',(SELECT coalesce(json_agg(t),'[]'::json) FROM
   (SELECT table_schema,table_name,table_type,coalesce((SELECT relispartition FROM pg_class WHERE oid=to_regclass(quote_ident(table_schema)||'.'||quote_ident(table_name))),false) AS is_partition FROM information_schema.tables
    WHERE table_schema NOT IN ('pg_catalog','information_schema') AND table_schema NOT LIKE 'test_%' AND table_schema NOT LIKE 'tcol_%'
    ORDER BY table_schema,table_name) t),
 'columns',(SELECT coalesce(json_agg(t),'[]'::json) FROM
   (SELECT table_schema,table_name,column_name,data_type,udt_name,is_nullable,column_default,
           character_maximum_length,numeric_precision,numeric_scale
    FROM information_schema.columns WHERE table_schema NOT IN ('pg_catalog','information_schema')
      AND table_schema NOT LIKE 'test_%' AND table_schema NOT LIKE 'tcol_%'
    ORDER BY table_schema,table_name,ordinal_position) t),
 'constraints',(SELECT coalesce(json_agg(t),'[]'::json) FROM
   (SELECT n.nspname AS schema,c.relname AS table_name,f.conname,f.contype,pg_get_constraintdef(f.oid) AS definition
    FROM pg_constraint f JOIN pg_class c ON c.oid=f.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'test_%' AND n.nspname NOT LIKE 'tcol_%'
    ORDER BY n.nspname,c.relname,f.conname) t),
 'indexes',(SELECT coalesce(json_agg(t),'[]'::json) FROM
   (SELECT schemaname,tablename,indexname,indexdef FROM pg_indexes WHERE schemaname NOT IN ('pg_catalog','information_schema')
      AND schemaname NOT LIKE 'test_%' AND schemaname NOT LIKE 'tcol_%' ORDER BY schemaname,tablename,indexname) t));"""


def refresh_catalog():
    global CAT, TABLES
    CAT = query(CATALOG_SQL)
    TABLES = {}
    for column in CAT['columns']:
        TABLES.setdefault(column['table_schema']+'.'+column['table_name'],[]).append(column)
    return CAT


SAFE_TEXT = set('id source kind scope_id status version name slug smp_zone generation_source job_type rule_version model model_id mode input_mode state artifact_format family value_unit service_source api_source stream_id collection_mode path namespace object_name variable location_id task_id request_id experiment_id plant_id day at tm stn resource coordinate_status content_type version_num'.split())
SAFE_TYPES = {'int2','int4','int8','numeric','float4','float8','bool','timestamp','timestamptz','date','time'}

def rows(table):
    cols = TABLES[table]
    fields = []
    for c in cols:
        name = c['column_name']
        quoted = '"' + name.replace('"', '""') + '"'
        if c['udt_name'] in SAFE_TYPES or name in SAFE_TEXT:
            fields.append(quoted)
        elif c['udt_name'] == 'bytea':
            fields.append(f"octet_length({quoted}) AS {quoted}")
        else:
            fields.append(f"'[내용 비표시]'::text AS {quoted}")
    schema, name = table.split('.')
    ident = '"' + schema.replace('"','""') + '"."' + name.replace('"','""') + '"'
    # Identifiers come exclusively from captured PostgreSQL catalog, never raw SQL input.
    return query('SELECT coalesce(json_agg(t),\'[]\'::json) FROM (SELECT ' + ','.join(fields) + ' FROM ' + ident + ' LIMIT 30) t;')

HTML = r'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>Solar Believer · PostgreSQL</title>
<style>*{box-sizing:border-box}body{margin:0;background:#f3f5f8;color:#142435;font:14px system-ui}header{background:#102a43;color:white;padding:20px 28px}header b{font-size:24px}header small{display:block;color:#b8d9ee;margin-top:8px}main{display:grid;grid-template-columns:300px 1fr;height:calc(100vh - 100px)}aside{padding:16px;overflow:auto;background:white;border-right:1px solid #ddd}input{padding:10px;width:100%;border:1px solid #bbb;border-radius:6px}.table{display:block;width:100%;text-align:left;background:white;border:0;padding:9px;cursor:pointer;overflow-wrap:anywhere}.table:hover,.selected{background:#dceefb}section{padding:24px;overflow:auto}h1{margin-top:0}h2{font-size:18px;margin-top:26px}.box{background:white;border:1px solid #d8e0e8;border-radius:10px;padding:18px;margin-bottom:16px;overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}td,th{text-align:left;padding:8px;border-bottom:1px solid #e6ebf0}th{background:#f0f5fa}code{white-space:pre-wrap;overflow-wrap:anywhere}button.action{padding:10px 18px;background:#1264a3;color:white;border:0;border-radius:5px;cursor:pointer}.muted{color:#526879}.rel{line-height:1.9;font-size:16px}#data{max-height:430px;overflow:auto}.badge{color:#1264a3;font-weight:700}a{color:#1264a3}</style>
<header><b>Solar Believer · 실제 PostgreSQL</b><small>solar-db-postgres · solar_believer · PostgreSQL 17.7 · 127.0.0.1:5433 · 읽기 전용</small></header>
<main><aside><input id="filter" placeholder="테이블 이름 검색"><p id="count" class="muted"></p><label><input type="checkbox" id="partitions" style="width:auto"> 원본 파티션 펼치기</label><div id="list"></div></aside><section>
<div class="box"><span class="badge" id="revision">실시간 DB 구조</span><h2>구조와 데이터 흐름</h2><div class="rel">api.measurements · 발전량 실측<br>api.prices · SMP<br>api.service_forecasts · 서비스 예보<br>api.api_observations · 위 실측·예보와 데모를 합친 읽기 전용 뷰<br>api.providers / assets / api_resources · 원천과 발전소 연결<br>prediction.forecast_auto_inputs → runs → outputs · 자동 예측</div><p class="muted">위 화살표 중 첫 줄은 업무 흐름이며, 아래 관계는 실제 FK입니다. scope_id 등 이름이 같아도 FK가 없는 연결은 DB가 강제하지 않습니다.</p></div>
<h1 id="title">테이블 선택</h1><p id="desc" class="muted"></p><div class="box"><h2>컬럼</h2><div id="columns"></div></div><div class="box"><h2>PK · FK · UNIQUE · CHECK</h2><div id="constraints"></div></div><div class="box"><h2>인덱스</h2><div id="indexes"></div></div>
<div class="box"><h2>실제 데이터 · 최대 30행</h2><button class="action" id="refresh">DB에서 다시 조회</button><p class="muted">조회 시점의 실제 데이터입니다. 순서 미지정 표본이며 전체 건수가 아닙니다. 자유 텍스트·JSON은 내용 비표시, BYTEA는 바이트 수로 표시합니다. SQL 실행·수정 기능은 없습니다.</p><p id="status"></p><div id="data"></div></div></section></main>
<script>
let cat,tables,current;const $=s=>document.getElementById(s);const esc=x=>String(x??'NULL').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function grid(head,rows){return '<table><thead><tr>'+head.map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>'<td>'+esc(x)+'</td>').join('')+'</tr>').join('')+'</tbody></table>'}
function list(){let q=$('filter').value.toLowerCase();$('list').innerHTML='';Object.keys(tables).sort((a,b)=>(a.startsWith('public.')?0:1)-(b.startsWith('public.')?0:1)||a.localeCompare(b)).filter(k=>k.includes(q)&&($('partitions').checked||!cat.tables.find(t=>t.table_schema+'.'+t.table_name===k)?.is_partition)).forEach(k=>{let b=document.createElement('button');b.className='table'+(k===current?' selected':'');b.textContent=k;b.onclick=()=>select(k);$('list').append(b)})}
function select(k){current=k;list();$('title').textContent=k;$('desc').textContent='컬럼·제약·인덱스: 실제 DB 카탈로그 스냅샷. 데이터 버튼은 현재 DB를 다시 조회합니다.';let [s,t]=k.split('.');$('columns').innerHTML=grid(['컬럼','타입','NULL 허용','DB 기본값'],tables[k].map(c=>[c.column_name,c.data_type+(c.character_maximum_length?'('+c.character_maximum_length+')':c.udt_name==='numeric'?'('+c.numeric_precision+','+c.numeric_scale+')':''),c.is_nullable,c.column_default]));$('constraints').innerHTML=cat.constraints.filter(c=>c.schema===s&&c.table_name===t).map(c=>'<p><b>'+esc(c.contype.toUpperCase())+'</b> · '+esc(c.conname)+'<br><code>'+esc(c.definition)+'</code></p>').join('')||'등록된 제약 없음 (뷰에는 PK/FK가 없을 수 있습니다)';$('indexes').innerHTML=cat.indexes.filter(c=>c.schemaname===s&&c.tablename===t).map(c=>'<p><code>'+esc(c.indexdef)+'</code></p>').join('')||'없음';load()}
async function load(){let k=current;$('status').textContent='Docker PostgreSQL 조회 중…';$('data').innerHTML='';try{let r=await fetch('/api/rows?table='+encodeURIComponent(k));let data=await r.json();if(k!==current)return;if(!r.ok)throw Error(data.error);$('data').innerHTML=grid(tables[k].map(c=>c.column_name),data.map(r=>tables[k].map(c=>r[c.column_name])));$('status').textContent=new Date().toLocaleString('ko-KR')+' · '+data.length+'행'}catch(e){$('status').textContent=e.message}}
fetch('/api/catalog').then(r=>r.json()).then(d=>{cat=d;tables={};d.columns.forEach(c=>(tables[c.table_schema+'.'+c.table_name]??=[]).push(c));$('count').textContent=d.tables.filter(t=>t.table_type==='BASE TABLE').length+'개 테이블 · '+d.tables.filter(t=>t.table_type==='VIEW').length+'개 뷰 · '+d.columns.length+'개 컬럼 · 원본 파티션 '+d.tables.filter(t=>t.is_partition).length+'개';$('revision').textContent='DB '+d.revision+' · '+new Date(d.captured_at).toLocaleString('ko-KR');list();select('api.measurements')});$('filter').oninput=list;$('partitions').onchange=list;$('refresh').onclick=load;
</script></html>'''

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get('Host') not in ('127.0.0.1:8765','localhost:8765'):
            self.send_error(403); return
        u = urlparse(self.path)
        try:
            if u.path == '/':
                payload, mime = HTML.encode('utf-8'), 'text/html; charset=utf-8'
            elif u.path == '/api/catalog':
                payload, mime = json.dumps(refresh_catalog(), ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8'
            elif u.path == '/api/rows':
                key = parse_qs(u.query).get('table', [''])[0]
                if key not in TABLES:
                    self.send_error(400); return
                payload, mime = json.dumps(rows(key), ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8'
            else:
                self.send_error(404); return
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Length',str(len(payload)))
            self.end_headers(); self.wfile.write(payload)
        except Exception:
            self.send_response(503); self.send_header('Content-Type','application/json'); self.end_headers()
            self.wfile.write(json.dumps({'error':'DB 조회 실패 또는 5초 제한 초과. Docker 상태를 확인하세요.'},ensure_ascii=False).encode('utf-8'))
    def log_message(self, *_): pass

if __name__ == '__main__':
    refresh_catalog()
    ThreadingHTTPServer(('127.0.0.1', 8765), Handler).serve_forever()
