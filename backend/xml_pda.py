"""Fases 4 y 6 (XML): autómata de pila ponderado que valida XML contra un XSD en una sola pasada.

Pila: un marco por cada elemento abierto (nombre, tipo esperado, estado del AFD de sus hijos, texto).
  <x ...>  -> apila x   (antes avanza el AFD del padre con el símbolo x)
  </x>     -> desapila; solo es válido si la cima es x (si no: malformado, peso infinito)
  texto    -> se acumula si el elemento es de tipo simple
Peso w = suma de los costos de las violaciones (w = 0 <=> válido).
"""
import re, time
from xml_lexer import XmlLexer, LexError
from pda import Malformed, Limit, EarlyFail

W = {'type': 5, 'required': 3, 'unexpected': 3, 'enum': 2, 'range': 1, 'length': 1, 'additional': 1, 'text': 1, 'pattern': 1}
_INT = re.compile(r'[+-]?[0-9]+\Z')
_DEC = re.compile(r'[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?\Z')
_DATE = re.compile(r'[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])\Z')


class Frame:
    __slots__ = ('name', 't', 'st', 'text', 'counts', 'cur', 'warned')


class XmlStreamValidator:
    def __init__(s, comp, max_depth=64, max_errors=50, fail_fast=False, max_text=1 << 16):
        s.c = comp; s.stack = []; s.errors = []; s.weight = 0; s.done = False; s.started = False
        s.md = max_depth; s.me = max_errors; s.ff = fail_fast; s.peak = 0; s.tokens = 0; s.mt = max_text
        s.root_counts = {}; s.at = 0      # at: byte donde empieza el token actual

    def path(s):
        return ''.join(f'/{f.name}[{f.cur}]' for f in s.stack) or '/'

    def viol(s, kind, msg, path=None):
        s.weight += W[kind]
        if len(s.errors) < s.me: s.errors.append({'path': path or s.path(), 'kind': kind, 'msg': msg, 'w': W[kind], 'pos': s.at})
        if s.ff: raise EarlyFail()

    def feed(s, toks):
        for t, v, a, s.at in toks: s.step(t, v, a)

    def step(s, t, v, a):
        s.tokens += 1
        if t == 'text':
            if not s.stack:
                if v.strip(): raise Malformed('hay texto fuera del elemento raíz')
                return
            f = s.stack[-1]
            if f.t is None: return
            if f.t.kind == 'simple':
                f.text.append(v)
                if sum(map(len, f.text)) > s.mt: raise Limit('texto de un elemento demasiado largo')
            elif v.strip() and not f.warned:
                f.warned = True; s.viol('text', f'<{f.name}> no admite texto, solo elementos hijos')
            return
        if t == 'open': return s.open(v, a)
        return s.close(v)

    def open(s, name, attrs):
        if s.done: raise Malformed(f'<{name}>: el documento solo puede tener un elemento raíz')
        if not s.stack:
            e = s.c.roots.get(name)
            if e is None: s.viol('unexpected', f"<{name}> no es un elemento raíz del esquema (se esperaba {', '.join('<'+r+'>' for r in s.c.roots)})", '/')
            typ = e.type if e else None
            idx = 1
        else:
            p = s.stack[-1]
            p.counts[name] = idx = p.counts.get(name, 0) + 1
            typ = None
            if p.t is not None:
                if p.t.kind == 'simple':
                    s.viol('type', f'<{p.name}> es de tipo simple ({p.t.base}) y no puede tener el hijo <{name}>')
                else:
                    move = p.t.trans[p.st].get(name)
                    if move is None:
                        exp = sorted(p.t.trans[p.st])
                        s.viol('unexpected', f'<{name}> no está permitido aquí' + (f"; se esperaba {', '.join('<'+x+'>' for x in exp)}" if exp else f'; <{p.name}> no admite más hijos'))
                    else:
                        p.st, e = move; typ = e.type
        if len(s.stack) >= s.md: raise Limit(f'profundidad máxima {s.md} excedida')
        f = Frame(); f.name, f.t, f.st, f.text, f.counts, f.cur, f.warned = name, typ, 0, [], {}, idx, False
        s.stack.append(f); s.peak = max(s.peak, len(s.stack))
        if typ is not None: s.check_attrs(typ, attrs)

    def check_attrs(s, typ, attrs):
        decl = typ.attrs if typ.kind == 'complex' else {}
        for k, val in attrs.items():
            if k.startswith('xmlns') or k.startswith('xsi:') or k.startswith('xml:'): continue
            if k not in decl: s.viol('additional', f"atributo no permitido '{k}'"); continue
            s.check_value(decl[k][0], val, f'@{k}')
        for k, (_, req) in decl.items():
            if req and k not in attrs: s.viol('required', f"falta el atributo obligatorio '{k}'")

    def check_value(s, st, txt, what='valor'):
        v = txt.strip() if st.base != 'string' else txt
        num = None
        if st.base == 'integer':
            if not _INT.match(v): return s.viol('type', f"{what}: '{v[:30]}' no es un entero")
            num = int(v)
        elif st.base == 'number':
            if not _DEC.match(v): return s.viol('type', f"{what}: '{v[:30]}' no es un número")
            num = float(v)
        elif st.base == 'boolean':
            if v not in ('true', 'false', '1', '0'): return s.viol('type', f"{what}: '{v[:30]}' no es booleano (true/false)")
        elif st.base == 'date':
            if not _DATE.match(v): return s.viol('type', f"{what}: '{v[:30]}' no es una fecha AAAA-MM-DD")
        if st.enum is not None and v not in st.enum: s.viol('enum', f"{what}: '{v[:30]}' no está en la lista permitida")
        if num is not None:
            if st.mn is not None and num < st.mn: s.viol('range', f'{what}: {v} < mínimo {st.mn:g}')
            if st.mx is not None and num > st.mx: s.viol('range', f'{what}: {v} > máximo {st.mx:g}')
        if st.minL is not None and len(v) < st.minL: s.viol('length', f'{what}: longitud < {st.minL}')
        if st.maxL is not None and len(v) > st.maxL: s.viol('length', f'{what}: longitud > {st.maxL}')
        if st.pattern is not None and not st.pattern.fullmatch(v): s.viol('pattern', f'{what}: no cumple el patrón')

    def close(s, name):
        if not s.stack: raise Malformed(f'</{name}> no tiene etiqueta de apertura')
        f = s.stack[-1]
        if f.name != name: raise Malformed(f'</{name}> no coincide con <{f.name}> (la cima de la pila es {f.name})')
        if f.t is not None:
            if f.t.kind == 'simple': s.check_value(f.t, ''.join(f.text), f'<{name}>')
            elif f.st not in f.t.accept:
                exp = sorted(f.t.trans[f.st])
                s.viol('required', f"<{name}> está incompleto: falta {' o '.join('<'+x+'>' for x in exp) or 'un elemento'}")
        s.stack.pop()
        if not s.stack: s.done = True

    def finish(s):
        if s.stack: raise Malformed('faltan etiquetas de cierre: ' + ''.join(f'</{f.name}>' for f in reversed(s.stack)))
        if not s.done: raise Malformed('el documento no tiene elemento raíz')


def stream(comp, data, chunk=4096, max_depth=64, max_bytes=1 << 26, fail_fast=False, max_time=5.0):
    """Generador: emite ('progress', {...}) por bloque y ('done', resultado) al final (igual que pda.stream)."""
    t0 = time.perf_counter()
    lx = XmlLexer(); v = XmlStreamValidator(comp, max_depth, fail_fast=fail_fast); status, err, epos = 'ok', None, None
    try:
        if len(data) > max_bytes: raise Limit('payload excede el tamaño máximo')
        for i in range(0, len(data), chunk):
            v.feed(lx.feed(data[i:i + chunk]))
            yield 'progress', {'pos': min(i + chunk, len(data)), 'total': len(data), 'depth': len(v.stack), 'weight': v.weight, 'errors': len(v.errors)}
            if time.perf_counter() - t0 > max_time: raise Limit('tiempo máximo excedido')
        v.feed(lx.finish()); v.finish()
    except EarlyFail: status = 'invalid'
    except LexError as e: status, err, epos = 'malformed', str(e), lx.pos
    except Malformed as e: status, err, epos = 'malformed', f'{e} (byte {v.at})', v.at
    except Limit as e: status, err = 'limit', str(e)
    dt = time.perf_counter() - t0
    if status == 'ok': status = 'valid' if v.weight == 0 else 'invalid'
    yield 'done', {'status': status, 'valid': status == 'valid', 'error': err, 'error_pos': epos, 'weight': v.weight, 'errors': v.errors,
                   'bytes': len(data), 'tokens': v.tokens, 'peak_stack': v.peak, 'seconds': dt,
                   'mb_s': (len(data) / 1e6 / dt) if dt else 0, 'ns_per_byte': (dt * 1e9 / len(data)) if data else 0}


def run(comp, data, **kw):
    r = None
    for k, r in stream(comp, data, **kw): pass
    return r
