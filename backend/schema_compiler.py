"""Fase 3: análisis semántico del esquema: $ref, ciclos improductivos, clasificación de palabras clave."""
class SchemaError(Exception): pass
DIRECT = {'type', 'properties', 'items', 'enum', 'const', 'minimum', 'maximum', 'minLength', 'maxLength', 'additionalProperties'}
COUNTERS = {'required', 'minItems', 'maxItems'}
DEFERRED = {'anyOf', 'oneOf', 'allOf', 'not', 'pattern', 'uniqueItems', 'dependentRequired', 'if'}

class Node:
    def __init__(s, i):
        s.id = i; s.types = set(); s.props = {}; s.req = []; s.bit = {}; s.add = True; s.items = None
        s.enum = None; s.const = None; s.mn = s.mx = s.minL = s.maxL = s.minI = s.maxI = None; s.never = False

class Compiled:
    pass

_TYPES = {'object', 'array', 'string', 'number', 'integer', 'boolean', 'null'}

def check_meta(schema):
    """Fase 3: el esquema debe cumplir el meta-esquema de JSON Schema 2020-12 (el "esquema de los esquemas").
    Con la librería jsonschema se usa el meta-esquema oficial; sin ella, se revisan las reglas básicas."""
    try:
        from jsonschema import Draft202012Validator, exceptions
        try: Draft202012Validator.check_schema(schema)
        except exceptions.SchemaError as e:
            where = '/' + '/'.join(map(str, e.absolute_path)) if e.absolute_path else '/'
            raise SchemaError(f'el esquema no cumple el meta-esquema 2020-12 en {where}: {e.message}')
        return
    except ImportError: pass
    def walk(s, where):
        if isinstance(s, bool): return
        if not isinstance(s, dict): raise SchemaError(f'en {where or "/"}: un subesquema debe ser objeto o booleano')
        t = s.get('type')
        for x in (t if isinstance(t, list) else [t] if t is not None else []):
            if x not in _TYPES: raise SchemaError(f"en {where or '/'}: tipo desconocido '{x}'")
        for k in ('minimum', 'maximum'):
            if k in s and not isinstance(s[k], (int, float)): raise SchemaError(f'en {where or "/"}: {k} debe ser número')
        for k in ('minLength', 'maxLength', 'minItems', 'maxItems'):
            if k in s and not (isinstance(s[k], int) and s[k] >= 0): raise SchemaError(f'en {where or "/"}: {k} debe ser entero >= 0')
        if 'required' in s and not (isinstance(s['required'], list) and all(isinstance(x, str) for x in s['required'])):
            raise SchemaError(f'en {where or "/"}: required debe ser una lista de textos')
        for k in ('properties', '$defs'):
            for n, sub in (s.get(k) or {}).items(): walk(sub, f'{where}/{k}/{n}')
        for k in ('items', 'additionalProperties', 'not'):
            if k in s: walk(s[k], f'{where}/{k}')
        for k in ('anyOf', 'oneOf', 'allOf'):
            for i, sub in enumerate(s.get(k) or []): walk(sub, f'{where}/{k}/{i}')
    walk(schema, '')

def compile_schema(schema):
    if not isinstance(schema, (dict, bool)): raise SchemaError('el esquema debe ser un objeto JSON')
    check_meta(schema)
    cache, nodes = {}, []
    kw = {'A_directas': set(), 'B_registros': set(), 'C_diferidas': set()}

    def resolve(s):
        seen = set()
        while isinstance(s, dict) and '$ref' in s:
            r = s['$ref']
            if r in seen: raise SchemaError(f'$ref cíclico sin consumir símbolos: {r}')
            seen.add(r)
            if not isinstance(r, str) or not r.startswith('#'): raise SchemaError('solo se admiten $ref locales')
            cur = schema
            for p in [x for x in r[1:].split('/') if x]:
                p = p.replace('~1', '/').replace('~0', '~')
                try: cur = cur[int(p)] if isinstance(cur, list) else cur[p]
                except (KeyError, IndexError, ValueError, TypeError): raise SchemaError(f'$ref no resuelto: {r}')
            s = cur
        return s

    def build(s):
        s = resolve(s)
        if id(s) in cache: return cache[id(s)]
        n = Node(len(nodes)); nodes.append(n); cache[id(s)] = n
        if s is True: return n
        if s is False: n.never = True; return n
        if not isinstance(s, dict): raise SchemaError('subesquema inválido')
        for k in s:
            if k in DIRECT: kw['A_directas'].add(k)
            elif k in COUNTERS: kw['B_registros'].add(k)
            elif k in DEFERRED: kw['C_diferidas'].add(k)
        t = s.get('type'); n.types = set([t] if isinstance(t, str) else (t or []))
        n.props = {k: build(v) for k, v in s.get('properties', {}).items()}
        n.req = list(s.get('required', []))
        n.bit = {k: i for i, k in enumerate(dict.fromkeys([*n.props, *n.req]))}  # máscara de bits
        ap = s.get('additionalProperties', True)
        n.add = build(ap) if isinstance(ap, dict) else bool(ap)
        it = s.get('items'); n.items = build(it) if isinstance(it, (dict, bool)) else None
        n.enum = s.get('enum'); n.const = (s['const'],) if 'const' in s else None
        n.mn, n.mx = s.get('minimum'), s.get('maximum')
        n.minL, n.maxL, n.minI, n.maxI = s.get('minLength'), s.get('maxLength'), s.get('minItems'), s.get('maxItems')
        return n

    c = Compiled(); c.root = build(schema); c.nodes = nodes

    # punto fijo: nodos productivos (existe al menos una instancia finita)
    prod, ch = set(), True
    while ch:
        ch = False
        for n in nodes:
            if n.id in prod or n.never: continue
            ok = True
            if (not n.types or 'object' in n.types) and any(k in n.props and n.props[k].id not in prod for k in n.req): ok = False
            if n.types == {'array'} and n.minI and n.items is not None and n.items.id not in prod: ok = False
            if ok: prod.add(n.id); ch = True
    if c.root.id not in prod: raise SchemaError('ciclo improductivo: el esquema no admite ninguna instancia finita')
    c.warnings = [f'nodo q{n.id} improductivo' for n in nodes if n.id not in prod]
    c.classes = {k: sorted(v) for k, v in kw.items()}
    c.needs_fallback = bool(kw['C_diferidas'])
    edges = []
    for n in nodes:
        for k, m in n.props.items(): edges.append({'from': n.id, 'to': m.id, 'label': k})
        if n.items is not None: edges.append({'from': n.id, 'to': n.items.id, 'label': '[ ]'})
        if isinstance(n.add, Node): edges.append({'from': n.id, 'to': n.add.id, 'label': '*'})
    c.automaton = {'nodes': [{'id': n.id, 'label': f"q{n.id}:" + ('|'.join(sorted(n.types)) or 'any')} for n in nodes], 'edges': edges,
                   'stats': {'Q_nodos': len(nodes), 'transiciones_esquema': len(edges), 'Gamma': len(nodes) + 1}}
    return c
