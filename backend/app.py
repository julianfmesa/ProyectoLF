"""Fase 7: API REST + WebSocket (FastAPI). Persistencia NoSQL: MongoDB si hay MONGO_URI; si no, archivo JSON local.
Cada petición puede traer "lang": "json" (por defecto, esquema JSON Schema) o "xml" (esquema XSD como texto)."""
import asyncio, hashlib, json, os, time, tracemalloc
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse, Response
from schema_compiler import compile_schema, SchemaError
import pda, xml_pda
from xsd_compiler import compile_xsd, SchemaError as XsdError
from codegen import build_codegen_zip
from traza import traza
try: import jsonschema
except ImportError: jsonschema = None
try: from lxml import etree   # opcional: línea base DOM + validador XSD para XML
except ImportError: etree = None

app = FastAPI(title='Validador JSON / XML con PDA ponderado')
FRONT = Path(__file__).parent.parent / 'frontend'
_cache = {}

def get_comp(schema, lang='json'):
    raw = schema if lang == 'xml' else json.dumps(schema, sort_keys=True)
    if lang == 'xml' and not isinstance(schema, str): raise HTTPException(400, 'para XML el esquema debe ser el texto del XSD')
    k = lang + ':' + hashlib.sha1(raw.encode()).hexdigest()
    if k not in _cache:
        try: _cache[k] = compile_xsd(schema) if lang == 'xml' else compile_schema(schema)
        except (SchemaError, XsdError) as e: raise HTTPException(400, str(e))
    return _cache[k]

def info(c): return {'classes': c.classes, 'warnings': c.warnings, 'needs_fallback': c.needs_fallback, 'automaton': c.automaton}

def dom_baseline(schema, data):
    """Línea base: json.loads (DOM) + jsonschema interpretado."""
    if jsonschema is None: return None
    val = jsonschema.Draft202012Validator(schema)
    tracemalloc.start(); t0 = time.perf_counter()
    try: errs = list(val.iter_errors(json.loads(data))); ok, msg = not errs, None
    except (ValueError, RecursionError) as e: errs, ok, msg = [], False, str(e)
    dt = time.perf_counter() - t0; _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    return {'valid': ok, 'errors': len(errs), 'error': msg, 'seconds': dt, 'peak_kb': peak / 1024, 'mb_s': len(data) / 1e6 / dt if dt else 0}

def dom_baseline_xml(xsd, data):
    """Línea base XML: lxml construye el árbol (DOM) y lo valida con su XMLSchema."""
    if etree is None: return None
    try: val = etree.XMLSchema(etree.fromstring(xsd.encode()))
    except Exception: return None
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    tracemalloc.start(); t0 = time.perf_counter()
    try: doc = etree.fromstring(data, parser); ok = bool(val.validate(doc)); errs = len(val.error_log); msg = None
    except Exception as e: ok, errs, msg = False, 0, str(e)
    dt = time.perf_counter() - t0; tracemalloc.stop()
    # lxml reserva memoria en C: tracemalloc no la ve, así que no se reporta un número engañoso
    return {'valid': ok, 'errors': errs, 'error': msg, 'seconds': dt, 'peak_kb': None, 'mb_s': len(data) / 1e6 / dt if dt else 0}

def engine(lang): return xml_pda if lang == 'xml' else pda

def apply_deferred(r, schema, data):
    """Verificación diferida (grupo c: anyOf, oneOf, pattern, uniqueItems...): la decide jsonschema.
    Cada violación encontrada se agrega a la lista de errores con peso 1."""
    if jsonschema is None or r['status'] not in ('valid', 'invalid'): return r
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(data)))
    r['fallback'] = True
    for e in errs[:10]:
        r['weight'] += 1
        r['errors'].append({'path': '/' + '/'.join(map(str, e.absolute_path)), 'kind': 'diferida', 'msg': f'{e.validator}: {e.message[:140]}', 'w': 1, 'pos': None})
    r['status'] = 'valid' if r['weight'] == 0 else 'invalid'; r['valid'] = r['status'] == 'valid'
    return r

def validate(schema, payload, chunk=4096, max_depth=64, fail_fast=False, lang='json'):
    c = get_comp(schema, lang); data = payload.encode() if isinstance(payload, str) else payload
    tracemalloc.start(); r = engine(lang).run(c, data, chunk=chunk, max_depth=max_depth, fail_fast=fail_fast)
    _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop(); r['peak_kb'] = peak / 1024
    base = dom_baseline_xml(schema, data) if lang == 'xml' else dom_baseline(schema, data)
    if c.needs_fallback: apply_deferred(r, schema, data)              # verificación diferida (anyOf/pattern/...)
    return {'pda': r, 'dom': base}

class Store:
    """Casos de prueba en MongoDB (colección pda.cases) si hay MONGO_URI; si no, o si MongoDB no responde, en cases.json."""
    def __init__(s):
        uri = os.getenv('MONGO_URI'); s.file = Path(__file__).parent / 'cases.json'; s.col = None
        s.kind, s.detail = 'archivo', 'cases.json (local)'
        if uri:
            try:
                from pymongo import MongoClient
                client = MongoClient(uri, serverSelectionTimeoutMS=int(os.getenv('MONGO_TIMEOUT_MS', '5000')))
                client.admin.command('ping')                           # falla rápido si Atlas no responde
                s.col = client[os.getenv('MONGO_DB', 'pda')].cases
                s.kind = 'mongodb'
                host = uri.split('@')[-1].split('/')[0].split('?')[0]  # sin usuario ni contraseña
                s.detail = f"MongoDB {host} / {s.col.database.name}.cases"
            except Exception as e:
                print(f'[aviso] MongoDB no disponible ({type(e).__name__}: {str(e)[:120]}); se usa cases.json', flush=True)
                s.detail = f'cases.json (local) — MongoDB no respondió: {type(e).__name__}'
        s.seed_missing()

    def seed_missing(s):
        """Agrega los casos semilla que falten (por nombre), sin borrar los que ya existen."""
        if s.col is not None:
            have = {c['name'] for c in s.col.find({}, {'name': 1, '_id': 0})}
            new = [dict(c) for c in seed() + seed_xml() if c['name'] not in have]
            if new: s.col.insert_many(new)
        else:
            try: cur = json.loads(s.file.read_text(encoding='utf-8'))
            except (OSError, ValueError): cur = []                    # no existe, está vacío o dañado
            have = {c['name'] for c in cur}
            cur += [c for c in seed() + seed_xml() if c['name'] not in have]
            s.file.write_text(json.dumps(cur, ensure_ascii=False), encoding='utf-8')

    def count(s): return s.col.count_documents({}) if s.col is not None else len(s.all())
    def all(s): return list(s.col.find({}, {'_id': 0})) if s.col is not None else json.loads(s.file.read_text(encoding='utf-8'))
    def add(s, c):
        if s.col is not None: s.col.insert_one(dict(c))
        else: s.file.write_text(json.dumps(s.all() + [c], ensure_ascii=False), encoding='utf-8')

def seed():
    P = {"type": "object", "properties": {"name": {"type": "string", "minLength": 1}, "age": {"type": "integer", "minimum": 0, "maximum": 150},
         "role": {"enum": ["admin", "user"]}, "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 3}},
         "required": ["name", "age"], "additionalProperties": False}
    T = {"$defs": {"n": {"type": "object", "properties": {"value": {"type": "integer"}, "children": {"type": "array", "items": {"$ref": "#/$defs/n"}}}, "required": ["value"]}}, "$ref": "#/$defs/n"}
    pump = lambda k: '{"value":1,"children":[' * k + '{"value":1}' + ']}' * k
    mk = lambda n, cat, sc, pl, ex: {'name': n, 'category': cat, 'schema': sc, 'payload': pl, 'expected': ex}
    return [mk('persona válida', 'válido', P, '{"name":"Ana","age":30,"role":"user","tags":["a","b"]}', 'valid'),
            mk('árbol recursivo ($ref)', 'válido', T, '{"value":1,"children":[{"value":2,"children":[{"value":3}]}]}', 'valid'),
            mk('tipo incorrecto', 'inválido', P, '{"name":"Ana","age":"treinta"}', 'invalid'),
            mk('obligatorio faltante', 'inválido', P, '{"name":"Ana"}', 'invalid'),
            mk('propiedad adicional', 'inválido', P, '{"name":"Ana","age":3,"x":1}', 'invalid'),
            mk('enum y rango', 'inválido', P, '{"name":"Ana","age":999,"role":"root"}', 'invalid'),
            mk('coma sobrante', 'malformado', P, '{"name":"Ana","age":3,}', 'malformed'),
            mk('clave duplicada', 'malformado', P, '{"name":"Ana","name":"B","age":3}', 'malformed'),
            mk('bombeo k=30', 'bombeo', T, pump(30), 'valid'),
            mk('bombeo k=200 (sobre el límite)', 'extremo', T, pump(200), 'limit'),
            # fuera del DPDA puro (grupo c): el autómata revisa la estructura y la verificación diferida decide
            mk('anyOf: texto o entero (válido)', 'respaldo (c)', {"type": "object", "properties": {"id": {"anyOf": [{"type": "string"}, {"type": "integer"}]}}}, '{"id":"A1"}', 'valid'),
            mk('anyOf: ninguna opción cumple', 'respaldo (c)', {"type": "object", "properties": {"id": {"anyOf": [{"type": "string"}, {"type": "integer"}]}}}, '{"id":true}', 'invalid'),
            mk('oneOf ambiguo: 5 cumple las dos', 'respaldo (c)', {"oneOf": [{"type": "integer"}, {"type": "number"}]}, '5', 'invalid'),
            mk('pattern: placa ABC-123', 'respaldo (c)', {"type": "string", "pattern": "^[A-Z]{3}-[0-9]{3}$"}, '"abc-12"', 'invalid'),
            mk('uniqueItems: elementos repetidos', 'respaldo (c)', {"type": "array", "items": {"type": "integer"}, "uniqueItems": True}, '[1,2,2]', 'invalid'),
            mk('arreglo largo (20000 enteros)', 'extremo', {"type": "array", "items": {"type": "integer", "minimum": 0}}, '[' + ','.join(str(i % 1000) for i in range(20000)) + ']', 'valid'),
            mk('número enorme (500 dígitos)', 'extremo', {"type": "number"}, '1' + '0' * 500, 'malformed')]

XSD_PERSONA = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:element name="persona">
    <xs:complexType>
      <xs:sequence>
        <xs:element name="nombre">
          <xs:simpleType><xs:restriction base="xs:string"><xs:minLength value="1"/></xs:restriction></xs:simpleType>
        </xs:element>
        <xs:element name="edad">
          <xs:simpleType><xs:restriction base="xs:integer"><xs:minInclusive value="0"/><xs:maxInclusive value="150"/></xs:restriction></xs:simpleType>
        </xs:element>
        <xs:element name="rol" minOccurs="0">
          <xs:simpleType><xs:restriction base="xs:string"><xs:enumeration value="admin"/><xs:enumeration value="user"/></xs:restriction></xs:simpleType>
        </xs:element>
        <xs:element name="tag" type="xs:string" minOccurs="0" maxOccurs="3"/>
      </xs:sequence>
      <xs:attribute name="id" type="xs:integer" use="required"/>
    </xs:complexType>
  </xs:element>
</xs:schema>"""

XSD_ARBOL = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:complexType name="Nodo">
    <xs:sequence>
      <xs:element name="valor" type="xs:integer"/>
      <xs:element name="hijo" type="Nodo" minOccurs="0" maxOccurs="unbounded"/>
    </xs:sequence>
  </xs:complexType>
  <xs:element name="nodo" type="Nodo"/>
</xs:schema>"""

def seed_xml():
    P, T = XSD_PERSONA, XSD_ARBOL
    pump = lambda k: '<nodo>' + '<valor>1</valor><hijo>' * k + '<valor>2</valor>' + '</hijo>' * k + '</nodo>'
    mk = lambda n, cat, sc, pl, ex: {'name': n, 'category': cat, 'schema': sc, 'payload': pl, 'expected': ex, 'lang': 'xml'}
    return [mk('XML persona válida', 'válido', P, '<persona id="7">\n  <nombre>Ana</nombre>\n  <edad>30</edad>\n  <rol>user</rol>\n  <tag>a</tag><tag>b</tag>\n</persona>', 'valid'),
            mk('XML árbol recursivo', 'válido', T, '<nodo><valor>1</valor><hijo><valor>2</valor><hijo><valor>3</valor></hijo></hijo></nodo>', 'valid'),
            mk('XML tipo incorrecto', 'inválido', P, '<persona id="7"><nombre>Ana</nombre><edad>treinta</edad></persona>', 'invalid'),
            mk('XML elemento obligatorio faltante', 'inválido', P, '<persona id="7"><nombre>Ana</nombre></persona>', 'invalid'),
            mk('XML elemento no permitido', 'inválido', P, '<persona id="7"><nombre>Ana</nombre><edad>3</edad><x>1</x></persona>', 'invalid'),
            mk('XML orden incorrecto', 'inválido', P, '<persona id="7"><edad>3</edad><nombre>Ana</nombre></persona>', 'invalid'),
            mk('XML atributo obligatorio faltante', 'inválido', P, '<persona><nombre>Ana</nombre><edad>3</edad></persona>', 'invalid'),
            mk('XML enum y rango', 'inválido', P, '<persona id="7"><nombre>Ana</nombre><edad>999</edad><rol>root</rol></persona>', 'invalid'),
            mk('XML etiqueta sin cerrar', 'malformado', P, '<persona id="7"><nombre>Ana</nombre><edad>3</edad>', 'malformed'),
            mk('XML etiquetas cruzadas', 'malformado', P, '<persona id="7"><nombre>Ana<edad></nombre>3</edad></persona>', 'malformed'),
            mk('XML XXE (DOCTYPE)', 'malformado', P, '<?xml version="1.0"?>\n<!DOCTYPE p [<!ENTITY x SYSTEM "file:///etc/passwd">]>\n<persona id="7"><nombre>&x;</nombre><edad>3</edad></persona>', 'malformed'),
            mk('XML bombeo k=30', 'bombeo', T, pump(30), 'valid'),
            mk('XML bombeo k=100 (sobre el límite)', 'extremo', T, pump(100), 'limit')]

store = Store()

@app.get('/')
def index(): return FileResponse(FRONT / 'index.html')

@app.post('/api/compile')
def api_compile(b: dict):
    lang = b.get('lang', 'json'); r = info(get_comp(b['schema'], lang)); r['lang'] = lang; return r

@app.post('/api/codegen')
def api_codegen(b: dict):
    if b.get('lang', 'json') == 'xml': raise HTTPException(400, 'la generación de código C/Rust está disponible solo para JSON Schema')
    try:
        archive = build_codegen_zip(b['schema'])
    except SchemaError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f'no se pudo generar código: {e}')
    return Response(content=archive, media_type='application/zip', headers={'Content-Disposition': 'attachment; filename=pda_codigo_generado.zip'})

@app.post('/api/validate')
def api_validate(b: dict): return validate(b['schema'], b['payload'], b.get('chunk', 4096), b.get('max_depth', 64), b.get('fail_fast', False), b.get('lang', 'json'))

@app.post('/api/trace')
def api_trace(b: dict):
    """Fase 4 en vivo: cada transición del autómata de pila (estado, token, pila, regla, peso)."""
    lang = b.get('lang', 'json'); c = get_comp(b['schema'], lang)
    data = b['payload'].encode() if isinstance(b['payload'], str) else b['payload']
    return traza(c, data, lang)

@app.get('/api/health')
def health():
    """Para comprobar el despliegue: el servidor responde y dice dónde se guardan los casos."""
    try: n = store.count(); ok = True
    except Exception as e: n, ok = None, False
    return {'ok': ok, 'storage': store.kind, 'storage_detail': store.detail, 'cases': n,
            'jsonschema': jsonschema is not None, 'lxml': etree is not None}

@app.get('/api/cases')
def cases(): return store.all()

@app.post('/api/cases')
def add_case(b: dict): store.add(b); return {'ok': True}

@app.post('/api/cases/run')
def run_cases():
    out = []
    for c in store.all():
        lang = c.get('lang', 'json')
        try: r = validate(c['schema'], c['payload'], lang=lang)
        except HTTPException as e: out.append({**{k: c[k] for k in ('name', 'category', 'expected')}, 'lang': lang, 'got': 'schema-error', 'ok': False, 'detail': e.detail}); continue
        p = r['pda']; out.append({'name': c['name'], 'category': c['category'], 'lang': lang, 'expected': c['expected'], 'got': p['status'], 'ok': p['status'] == c['expected'],
                                  'pda_ms': p['seconds'] * 1e3, 'pda_kb': p['peak_kb'], 'dom_ms': r['dom']['seconds'] * 1e3 if r['dom'] else None, 'dom_kb': r['dom']['peak_kb'] if r['dom'] else None})
    return out

@app.websocket('/ws/validate')
async def ws_validate(w: WebSocket):
    await w.accept()
    try:
        m = await w.receive_json()
        lang = m.get('lang', 'json')
        try: c = get_comp(m['schema'], lang)
        except HTTPException as e: await w.send_json({'type': 'error', 'detail': e.detail}); return
        data = m['payload'].encode()
        for kind, d in engine(lang).stream(c, data, chunk=m.get('chunk', 64), max_depth=m.get('max_depth', 64)):
            if kind == 'done' and c.needs_fallback: apply_deferred(d, m['schema'], data)   # verificación diferida
            await w.send_json({'type': kind, **d})
            if kind == 'progress': await asyncio.sleep(m.get('delay_ms', 20) / 1000)
    except WebSocketDisconnect: pass
