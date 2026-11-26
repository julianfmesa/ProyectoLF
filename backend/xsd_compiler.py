"""Fase 3 (XML): análisis semántico de un subconjunto de XSD.

Soportado:
  xs:element (name, type, minOccurs, maxOccurs, complexType/simpleType en línea)
  xs:complexType (con nombre o en línea) con xs:sequence / xs:choice anidados y xs:attribute
  xs:simpleType con xs:restriction: enumeration, minInclusive, maxInclusive, minLength, maxLength, pattern
  tipos base: string, integer (int, long, short, nonNegativeInteger, positiveInteger), decimal (float, double),
              boolean, date
Idea principal: el contenido permitido de cada elemento complejo (por ejemplo "nombre, edad, telefono*")
es una EXPRESIÓN REGULAR sobre los nombres de los hijos. Se convierte en un AFN (Thompson) y luego en un
AFD con la construcción de subconjuntos. El autómata de pila (xml_pda.py) guarda un estado de ese AFD por
cada elemento abierto.
"""
import re
from xml_lexer import XmlLexer, LexError

class SchemaError(Exception): pass

MAX_COPIES = 100          # límite al expandir minOccurs/maxOccurs (evita explosión de estados)
MAX_DFA = 2000            # límite de estados del AFD de un modelo de contenido

BUILTIN = {'string': 'string', 'normalizedString': 'string', 'token': 'string', 'anyURI': 'string', 'ID': 'string',
           'integer': 'integer', 'int': 'integer', 'long': 'integer', 'short': 'integer',
           'nonNegativeInteger': 'integer', 'positiveInteger': 'integer',
           'decimal': 'number', 'float': 'number', 'double': 'number', 'boolean': 'boolean', 'date': 'date'}
DIRECT = {'element', 'complexType', 'simpleType', 'attribute', 'restriction', 'enumeration', 'minInclusive',
          'maxInclusive', 'minLength', 'maxLength', 'schema', 'annotation', 'documentation'}
COUNTERS = {'sequence', 'choice', 'minOccurs', 'maxOccurs', 'use'}
DEFERRED = {'pattern'}


# ---------------------------------------------------------------- árbol del XSD (solo en compilación)
class X:
    __slots__ = ('tag', 'attrs', 'kids')
    def __init__(s, tag, attrs): s.tag = tag; s.attrs = attrs; s.kids = []

def _local(n): return n.split(':', 1)[1] if ':' in n else n

def parse_xsd(text):
    lx = XmlLexer(); data = text.encode('utf-8') if isinstance(text, str) else text
    try: toks = lx.feed(data) + lx.finish()
    except LexError as e: raise SchemaError(f'el XSD no es XML bien formado: {e}')
    stack, root = [], None
    for t, v, a, _ in toks:
        if t == 'open':
            x = X(_local(v), a)
            if stack: stack[-1].kids.append(x)
            elif root is None: root = x
            else: raise SchemaError('el XSD tiene más de un elemento raíz')
            stack.append(x)
        elif t == 'close':
            if not stack or stack[-1].tag != _local(v): raise SchemaError(f'el XSD tiene etiquetas que no cierran bien (</{v}>)')
            stack.pop()
    if stack or root is None: raise SchemaError('el XSD está incompleto')
    if root.tag != 'schema': raise SchemaError('la raíz del XSD debe ser xs:schema')
    return root


# ---------------------------------------------------------------- nodos que usa el autómata
class Simple:
    kind = 'simple'
    def __init__(s, i, base):
        s.id = i; s.base = base; s.enum = None; s.mn = s.mx = s.minL = s.maxL = None; s.pattern = None; s.label = base

class Complex:
    kind = 'complex'
    def __init__(s, i, label):
        s.id = i; s.label = label; s.attrs = {}; s.trans = [{}]; s.accept = {0}; s.children = {}

class Elem:
    def __init__(s, name, typ): s.name = name; s.type = typ


def _occurs(x):
    try:
        mn = int(x.attrs.get('minOccurs', '1'))
        mx = x.attrs.get('maxOccurs', '1'); mx = None if mx == 'unbounded' else int(mx)
    except ValueError: raise SchemaError('minOccurs/maxOccurs deben ser números o "unbounded"')
    if mn < 0 or (mx is not None and mx < mn): raise SchemaError('minOccurs/maxOccurs inválidos')
    if mn > MAX_COPIES or (mx or 0) > MAX_COPIES: raise SchemaError(f'minOccurs/maxOccurs mayores que {MAX_COPIES} no se admiten (explosión de estados)')
    return mn, mx


def compile_xsd(text):
    root = parse_xsd(text)
    used = {'A_directas': set(), 'B_registros': set(), 'C_diferidas': set()}
    def mark(x):
        for k in [x.tag, *x.attrs]:
            if k in DIRECT: used['A_directas'].add(k)
            elif k in COUNTERS: used['B_registros'].add(k)
            elif k in DEFERRED: used['C_diferidas'].add(k)
        for y in x.kids: mark(y)
    mark(root)

    named_ct = {x.attrs['name']: x for x in root.kids if x.tag == 'complexType' and 'name' in x.attrs}
    named_st = {x.attrs['name']: x for x in root.kids if x.tag == 'simpleType' and 'name' in x.attrs}
    nodes, cache = [], {}

    def new(cls, *a):
        n = cls(len(nodes), *a); nodes.append(n); return n

    # --- tipos simples
    def simple_from(x):
        r = next((k for k in x.kids if k.tag == 'restriction'), None)
        if r is None: raise SchemaError('xs:simpleType necesita xs:restriction')
        b = _local(r.attrs.get('base', 'xs:string'))
        if b not in BUILTIN:
            if b in named_st: base = type_ref(b)
            else: raise SchemaError(f'tipo base desconocido: {b}')
            n = new(Simple, base.base); n.enum, n.mn, n.mx, n.minL, n.maxL, n.pattern = base.enum, base.mn, base.mx, base.minL, base.maxL, base.pattern
        else: n = new(Simple, BUILTIN[b])
        enum = [k.attrs.get('value', '') for k in r.kids if k.tag == 'enumeration']
        if enum: n.enum = enum
        for k in r.kids:
            v = k.attrs.get('value')
            try:
                if k.tag == 'minInclusive': n.mn = float(v)
                elif k.tag == 'maxInclusive': n.mx = float(v)
                elif k.tag == 'minLength': n.minL = int(v)
                elif k.tag == 'maxLength': n.maxL = int(v)
                elif k.tag == 'pattern': n.pattern = re.compile(v)
            except (TypeError, ValueError, re.error): raise SchemaError(f'valor inválido en xs:{k.tag}')
        n.label = n.base + (' enum' if n.enum else '')
        return n

    def type_ref(name):
        name = _local(name)
        if name in BUILTIN:
            key = ('builtin', name)
            if key not in cache: cache[key] = new(Simple, BUILTIN[name])
            return cache[key]
        key = ('named', name)
        if key in cache: return cache[key]
        if name in named_st: cache[key] = simple_from(named_st[name]); return cache[key]
        if name in named_ct: return complex_from(named_ct[name], key)
        raise SchemaError(f'tipo no definido: {name}')

    # --- tipos complejos: modelo de contenido -> AFN -> AFD
    def complex_from(x, key=None):
        n = new(Complex, x.attrs.get('name', 'anónimo'))
        if key: cache[key] = n                    # se registra ANTES de recorrer los hijos: permite tipos recursivos
        if x.attrs.get('mixed') == 'true': raise SchemaError('contenido mixto (mixed="true") no soportado')
        model = None
        for k in x.kids:
            if k.tag in ('sequence', 'choice'):
                if model is not None: raise SchemaError('xs:complexType solo puede tener un xs:sequence o xs:choice')
                model = k
            elif k.tag == 'attribute':
                an = k.attrs.get('name')
                if not an: raise SchemaError('xs:attribute necesita name')
                st = next((y for y in k.kids if y.tag == 'simpleType'), None)
                at = simple_from(st) if st is not None else type_ref(k.attrs.get('type', 'xs:string'))
                if at.kind != 'simple': raise SchemaError(f'el atributo {an} debe tener tipo simple')
                n.attrs[an] = (at, k.attrs.get('use') == 'required')
            elif k.tag in ('annotation',): pass
            else: raise SchemaError(f'xs:{k.tag} dentro de xs:complexType no está soportado')
        build_dfa(n, model)
        return n

    elem_cache = {}
    def elem_from(x):
        if id(x) in elem_cache: return elem_cache[id(x)]
        elem_cache[id(x)] = e = _elem_from(x); return e

    def _elem_from(x):
        name = x.attrs.get('name')
        if not name:
            if 'ref' in x.attrs: raise SchemaError('xs:element ref="..." no está soportado; use type="..."')
            raise SchemaError('xs:element necesita name')
        inline = next((k for k in x.kids if k.tag in ('complexType', 'simpleType')), None)
        if inline is not None: t = complex_from(inline) if inline.tag == 'complexType' else simple_from(inline)
        else: t = type_ref(x.attrs.get('type', 'xs:string'))
        return Elem(name, t)

    def build_dfa(n, model):
        # AFN de Thompson: estados = enteros, eps[s] = transiciones vacías, sym[s] = [(nombre, Elem, destino)]
        eps, sym = [], []
        def st():
            eps.append([]); sym.append([]); return len(eps) - 1
        def frag(x):                              # devuelve (inicio, fin)
            if x.tag == 'element':
                mn, mx = _occurs(x); e = elem_from(x)
                def one():
                    a, b = st(), st(); sym[a].append((e.name, e, b)); return a, b
                return repeat(one, mn, mx)
            if x.tag in ('sequence', 'choice'):
                mn, mx = _occurs(x); parts = [k for k in x.kids if k.tag in ('element', 'sequence', 'choice')]
                if len(parts) != len([k for k in x.kids if k.tag != 'annotation']):
                    raise SchemaError(f'dentro de xs:{x.tag} solo se admiten element, sequence y choice')
                def one():
                    a, b = st(), st()
                    if x.tag == 'sequence':
                        cur = a
                        for p in parts:
                            s0, s1 = frag(p); eps[cur].append(s0); cur = s1
                        eps[cur].append(b)
                    else:
                        if not parts: eps[a].append(b)
                        for p in parts:
                            s0, s1 = frag(p); eps[a].append(s0); eps[s1].append(b)
                    return a, b
                return repeat(one, mn, mx)
            raise SchemaError(f'xs:{x.tag} no soportado en un modelo de contenido')
        def repeat(one, mn, mx):                  # r{mn,mx} = r r ... r (r)? ... o r*
            a = st(); cur = a
            for _ in range(mn):
                s0, s1 = one(); eps[cur].append(s0); cur = s1
            if mx is None:                        # estrella de Kleene: r*
                loop = st(); eps[cur].append(loop)
                s0, s1 = one(); eps[loop].append(s0); eps[s1].append(loop); cur = loop
            else:
                end = st()
                for _ in range(mx - mn):
                    s0, s1 = one(); eps[cur].append(s0); eps[cur].append(end); cur = s1
                eps[cur].append(end); cur = end
            return a, cur
        if model is None: n.trans = [{}]; n.accept = {0}; return
        start, final = frag(model)

        def closure(S):
            S, todo = set(S), list(S)
            while todo:
                q = todo.pop()
                for r in eps[q]:
                    if r not in S: S.add(r); todo.append(r)
            return frozenset(S)
        # construcción de subconjuntos
        d0 = closure({start}); index = {d0: 0}; order = [d0]; trans = []
        i = 0
        while i < len(order):
            S = order[i]; i += 1; moves = {}
            for q in S:
                for name, e, r in sym[q]:
                    moves.setdefault(name, ([], set()))
                    moves[name][0].append(e); moves[name][1].add(r)
            row = {}
            for name, (elems, dest) in moves.items():
                types = {id(e.type) for e in elems}
                if len(types) > 1:
                    raise SchemaError(f"modelo de contenido ambiguo: '{name}' puede tener dos tipos distintos (regla UPA de XSD)")
                D = closure(dest)
                if D not in index:
                    if len(order) >= MAX_DFA: raise SchemaError('el AFD del contenido tiene demasiados estados')
                    index[D] = len(order); order.append(D)
                row[name] = (index[D], elems[0])
                n.children[name] = elems[0]
            trans.append(row)
        n.trans = trans; n.accept = {k for k, S in enumerate(order) if final in S}

    roots = {}
    for x in root.kids:
        if x.tag == 'element':
            e = elem_from(x); roots[e.name] = e
        elif x.tag in ('complexType', 'simpleType'): type_ref(x.attrs['name']) if 'name' in x.attrs else None
        elif x.tag in ('annotation', 'import', 'include'):
            if x.tag != 'annotation': raise SchemaError(f'xs:{x.tag} no soportado (solo esquemas locales)')
        else: raise SchemaError(f'xs:{x.tag} no soportado en la raíz del esquema')
    if not roots: raise SchemaError('el XSD no declara ningún xs:element global')

    # punto fijo: tipos productivos (existe al menos un documento finito)
    prod, ch = set(), True
    while ch:
        ch = False
        for n in nodes:
            if n.id in prod: continue
            if n.kind == 'simple': prod.add(n.id); ch = True; continue
            # ¿hay camino del estado 0 a un estado de aceptación usando solo hijos productivos?
            seen, todo, ok = {0}, [0], False
            while todo:
                s = todo.pop()
                if s in n.accept: ok = True; break
                for name, (d, e) in n.trans[s].items():
                    if e.type.id in prod and d not in seen: seen.add(d); todo.append(d)
            if ok: prod.add(n.id); ch = True
    bad = [e.name for e in roots.values() if e.type.id not in prod]
    if len(bad) == len(roots): raise SchemaError('tipo improductivo: ningún documento finito cumple el esquema (elemento obligatorio recursivo)')

    c = type('CompiledXSD', (), {})()
    c.lang = 'xml'; c.roots = roots; c.nodes = nodes
    c.warnings = [f"elemento raíz '{b}' improductivo" for b in bad]
    c.classes = {k: sorted(v) for k, v in used.items()}
    c.needs_fallback = False
    # grafo para la interfaz: un nodo por tipo, flechas = elementos hijos
    gnodes, edges = [], []
    TMAP = {'string': 'string', 'integer': 'integer', 'number': 'number', 'boolean': 'boolean', 'date': 'string'}
    gnodes.append({'id': 'doc', 'label': 'q_doc:object'})          # estado inicial: "documento"
    for e in roots.values(): edges.append({'from': 'doc', 'to': e.type.id, 'label': '<' + e.name + '>'})
    for n in nodes:
        if n.kind == 'complex':
            for name, e in n.children.items(): edges.append({'from': n.id, 'to': e.type.id, 'label': '<' + name + '>'})
    reach = {e['to'] for e in edges}                                 # solo tipos usados por elementos
    for n in nodes:
        if n.id in reach:
            gnodes.append({'id': n.id, 'label': f'q{n.id}:' + ('object' if n.kind == 'complex' else TMAP.get(n.base, 'any'))})
    dfa_states = sum(len(n.trans) for n in nodes if n.kind == 'complex')
    c.automaton = {'nodes': gnodes, 'edges': edges,
                   'stats': {'Q_nodos': len(nodes), 'transiciones_esquema': len(edges), 'Gamma': len(nodes) + 1, 'estados_AFD_contenido': dfa_states}}
    return c
