import sys; sys.path.insert(0, 'backend')
import pda, json
from schema_compiler import compile_schema, SchemaError
src = open('backend/app.py').read()
ns = {}; exec(src[src.index('\ndef seed():'):src.index('store = Store()')], ns)
bad = 0
try: import jsonschema
except ImportError: jsonschema = None
for c in ns['seed']():
    comp = compile_schema(c['schema']); r = pda.run(comp, c['payload'].encode(), chunk=7); extra = ''
    if comp.needs_fallback and r['status'] in ('valid', 'invalid'):        # igual que el servidor: verificación diferida
        if jsonschema is None: print('SKIP', c['name'], '(necesita jsonschema)'); continue
        n = len(list(jsonschema.Draft202012Validator(c['schema']).iter_errors(json.loads(c['payload']))))
        r['weight'] += n; r['status'] = 'valid' if r['weight'] == 0 else 'invalid'; extra = '(verificación diferida)'
    ok = r['status'] == c['expected']; bad += not ok
    print('OK ' if ok else 'FAIL', c['name'], r['status'], r['weight'], r['error'] or '', extra)
for s in [{"$ref": "#"}, {"$defs": {"a": {"$ref": "#/$defs/b"}, "b": {"$ref": "#/$defs/a"}}, "$ref": "#/$defs/a"},
          {"$defs": {"a": {"type": "object", "required": ["x"], "properties": {"x": {"$ref": "#/$defs/a"}}}}, "$ref": "#/$defs/a"}]:
    try: compile_schema(s); print('FAIL sin error'); bad += 1
    except SchemaError as e: print('OK  ciclo detectado:', e)
bad_meta = [{"type": "texto"}, {"type": "object", "required": "name"}, {"minimum": "cero"}]
for s in bad_meta:
    try: compile_schema(s); print('FAIL meta-esquema no detectado', s); bad += 1
    except SchemaError as e: print('OK  meta-esquema:', e)

# carga sostenida: muchos mensajes con el mismo esquema ya compilado; la memoria no debe crecer
import time, tracemalloc
P = ns['seed']()[0]['schema']; comp = compile_schema(P)
msgs = [json.dumps({"name": f"Ana{i}", "age": i % 150, "role": "user", "tags": ["a"]}).encode() for i in range(5000)]
tracemalloc.start(); t0 = time.perf_counter(); peaks = []
for i, m in enumerate(msgs):
    if pda.run(comp, m)['status'] != 'valid': bad += 1
    if i % 1000 == 999: peaks.append(tracemalloc.get_traced_memory()[0] / 1024)
dt = time.perf_counter() - t0; tracemalloc.stop()
print(f'OK  carga sostenida: {len(msgs)} mensajes en {dt:.2f} s ({len(msgs) / dt:.0f} msg/s); memoria en uso cada 1000 msg (KB):', [round(p, 1) for p in peaks])
sys.exit(bad)
