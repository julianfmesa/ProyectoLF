"""Fases 4 y 6: DPDA ponderado (semianillo tropical min,+) que valida en una sola pasada.
Pila = marcos (nodo del esquema, estado). Peso w = suma de costos de violaciones; w=0 <=> válido."""
import time
from lexer import Lexer, LexError
W = {'type': 5, 'required': 3, 'additional': 1, 'enum': 2, 'const': 2, 'range': 1, 'length': 1, 'count': 1, 'never': 5}
class Malformed(Exception): pass
class Limit(Exception): pass
class EarlyFail(Exception): pass

class Frame:
    __slots__ = ('n', 'k', 'st', 'mask', 'key', 'cnt', 'cur')

def _type_ok(n, name, v=None):
    if not n.types or name in n.types: return True
    if name == 'integer' and 'number' in n.types: return True
    return name == 'number' and 'integer' in n.types and float(v).is_integer()

class StreamValidator:
    def __init__(s, comp, max_depth=64, max_errors=50, fail_fast=False):
        s.root = comp.root; s.stack = []; s.errors = []; s.weight = 0; s.done = False
        s.md = max_depth; s.me = max_errors; s.ff = fail_fast; s.peak = 0; s.tokens = 0; s.at = 0   # at: byte del token actual

    def path(s): return ''.join('/' + str(f.cur).replace('~', '~0').replace('/', '~1') for f in s.stack if f.cur is not None)
    def viol(s, kind, msg):
        s.weight += W[kind]
        if len(s.errors) < s.me: s.errors.append({'path': s.path() or '/', 'kind': kind, 'msg': msg, 'w': W[kind], 'pos': s.at})
        if s.ff: raise EarlyFail()

    def feed(s, evs):
        for t, v, s.at in evs: s.step(t, v)

    def step(s, t, v):
        s.tokens += 1
        if s.done: raise Malformed('contenido después del valor raíz')
        if not s.stack: return s.value(t, v, s.root)
        f = s.stack[-1]
        if f.k == 'o':
            if f.st in 'ak':
                if t == 'str': s.key(f, v)
                elif t == '}' and f.st == 'a': s.close()
                else: raise Malformed(f'se esperaba una clave y llegó {t!r}')
            elif f.st == 'c':
                if t != ':': raise Malformed("se esperaba ':'")
                f.st = 'v'
            elif f.st == 'v':
                n = f.n
                if n is None: c = None
                else:
                    c = n.props.get(f.key)
                    if c is None:
                        ad = n.add
                        if ad is False: s.viol('additional', f"propiedad no permitida '{f.key}'")
                        c = ad if not isinstance(ad, bool) else None
                s.value(t, v, c)
            else:
                if t == ',': f.st = 'k'
                elif t == '}': s.close()
                else: raise Malformed("se esperaba ',' o '}'")
        else:
            if f.st in 'av':
                if t == ']' and f.st == 'a': s.close()
                else:
                    f.cnt += 1; f.cur = f.cnt - 1
                    if f.n is not None and f.n.maxI is not None and f.cnt > f.n.maxI and f.cnt == f.n.maxI + 1:
                        s.viol('count', f'más de {f.n.maxI} elementos')
                    s.value(t, v, f.n.items if f.n is not None else None)
            else:
                if t == ',': f.st = 'v'
                elif t == ']': s.close()
                else: raise Malformed("se esperaba ',' o ']'")

    def key(s, f, k):
        if f.n is not None:
            i = f.n.bit.get(k)
            if i is not None:
                if (f.mask >> i) & 1: raise Malformed(f"clave duplicada '{k}'")
                f.mask |= 1 << i
        f.key = f.cur = k; f.st = 'c'

    def value(s, t, v, n):
        if t in '{[':
            k = 'o' if t == '{' else 'a'
            if n is not None: s.typecheck(n, 'object' if k == 'o' else 'array')
            if len(s.stack) >= s.md: raise Limit(f'profundidad máxima {s.md} excedida')
            fr = Frame(); fr.n, fr.k, fr.st, fr.mask, fr.key, fr.cnt, fr.cur = n, k, 'a', 0, None, 0, None
            s.stack.append(fr); s.peak = max(s.peak, len(s.stack)); return
        if t in ':,}]': raise Malformed(f'token inesperado {t!r}')
        if n is not None: s.scalar(n, t, v)
        s.after()

    def typecheck(s, n, name, v=None):
        if n.never: s.viol('never', 'esquema false: ningún valor es válido')
        elif not _type_ok(n, name, v): s.viol('type', f'se esperaba {"/".join(sorted(n.types))}, llegó {name}')

    def scalar(s, n, t, v):
        name = {'str': 'string', 'num': 'integer' if isinstance(v, int) else 'number'}.get(t) or ('boolean' if isinstance(v, bool) else 'null')
        s.typecheck(n, name, v)
        same = lambda x: x == v and type(x) == type(v)
        if n.enum is not None and not any(same(x) for x in n.enum): s.viol('enum', 'valor fuera del enum')
        if n.const is not None and not same(n.const[0]): s.viol('const', 'no coincide con const')
        if t == 'num':
            if n.mn is not None and v < n.mn: s.viol('range', f'{v} < minimum {n.mn}')
            if n.mx is not None and v > n.mx: s.viol('range', f'{v} > maximum {n.mx}')
        if t == 'str':
            if n.minL is not None and len(v) < n.minL: s.viol('length', f'longitud < {n.minL}')
            if n.maxL is not None and len(v) > n.maxL: s.viol('length', f'longitud > {n.maxL}')

    def close(s):
        f = s.stack.pop(); n = f.n
        if n is not None:
            if f.k == 'o':
                for k in n.req:
                    if not (f.mask >> n.bit[k]) & 1: s.viol('required', f"falta la propiedad obligatoria '{k}'")
            elif n.minI is not None and f.cnt < n.minI: s.viol('count', f'menos de {n.minI} elementos')
        s.after()

    def after(s):
        if s.stack: s.stack[-1].st = 'e'
        else: s.done = True

    def finish(s):
        if s.stack or not s.done: raise Malformed('JSON incompleto')

def stream(comp, data, chunk=4096, max_depth=64, max_bytes=1 << 26, fail_fast=False, max_time=5.0):
    """Generador: emite ('progress', {...}) por bloque y ('done', resultado) al final."""
    t0 = time.perf_counter()
    lx = Lexer(); v = StreamValidator(comp, max_depth, fail_fast=fail_fast); status, err, epos = 'ok', None, None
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
