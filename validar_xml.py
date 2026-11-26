"""Valida un archivo XML contra un XSD leyendo el archivo por bloques (streaming real, sin cargarlo completo).

Uso:  python validar_xml.py esquema.xsd documento.xml [tamaño_de_bloque]
"""
import sys, time
sys.path.insert(0, 'backend')
from xsd_compiler import compile_xsd, SchemaError
from xml_lexer import XmlLexer, LexError
from xml_pda import XmlStreamValidator
from pda import Malformed, Limit

if len(sys.argv) < 3: print(__doc__); sys.exit(2)
xsd_path, xml_path = sys.argv[1], sys.argv[2]
chunk = int(sys.argv[3]) if len(sys.argv) > 3 else 4096
try: comp = compile_xsd(open(xsd_path, 'rb').read())
except SchemaError as e: print('Esquema inválido:', e); sys.exit(2)

lx, v = XmlLexer(), XmlStreamValidator(comp, max_depth=10_000)
t0, n, status, err = time.perf_counter(), 0, None, None
try:
    with open(xml_path, 'rb') as f:
        while True:
            block = f.read(chunk)
            if not block: break
            n += len(block); v.feed(lx.feed(block))
    v.feed(lx.finish()); v.finish()
    status = 'VALIDO' if v.weight == 0 else 'INVALIDO'
except LexError as e: status, err = 'MALFORMADO', str(e)
except Malformed as e: status, err = 'MALFORMADO', f'{e} (byte {v.at})'
except Limit as e: status, err = 'LIMITE', str(e)
dt = time.perf_counter() - t0
print(f'{status}  w = {"inf" if status == "MALFORMADO" else v.weight}' + (f'  ({err})' if err else ''))
for e in v.errors[:10]: print(f"  - byte {e['pos']}: {e['path']}  [{e['kind']}, w={e['w']}]  {e['msg']}")
print(f'{n} bytes, {v.tokens} tokens, pila máxima {v.peak}, {dt * 1e3:.1f} ms')
try:
    import resource
    print(f'memoria máxima del proceso: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.1f} MB')
except ImportError: pass
sys.exit(0 if status == 'VALIDO' else 1)
