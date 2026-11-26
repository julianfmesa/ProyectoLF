"""Fase 4 en vivo: traza paso a paso del autómata de pila, con los mismos estados y reglas del informe.

JSON: autómata de 7 estados (q0..q5, qf), pila con Z0, O (objeto) y A (arreglo); reglas 1..16 de la tabla delta.
XML:  autómata de 3 estados (q0, q1, qf), pila con los nombres de las etiquetas; reglas 1..5.
El peso w de cada paso lo calcula el validador real (pda.py / xml_pda.py) procesando el mismo token,
así se ve que la tabla del informe y el programa hacen exactamente lo mismo.
"""
from lexer import Lexer, LexError
from xml_lexer import XmlLexer, LexError as XmlLexError
import pda, xml_pda
from pda import Malformed, Limit, EarlyFail

MAX_BYTES = 20000
MAX_STEPS = 400

# (estado, símbolo, cima) -> (regla, estado nuevo, acción sobre la pila)
# símbolo 'v' = valor simple (texto, número, true/false/null); 'STR' = una clave; 'X' = cualquier cima
DELTA = {
    ('q0', '{', 'X'): (1, 'q1', 'push O'), ('q0', '[', 'X'): (2, 'q5', 'push A'), ('q0', 'v', 'X'): (3, 'q3', ''),
    ('q1', 'STR', 'O'): (4, 'q2', ''), ('q1', '}', 'O'): (5, 'q3', 'pop'),
    ('q2', ':', 'O'): (6, 'q0', ''),
    ('q3', ',', 'O'): (7, 'q4', ''), ('q3', ',', 'A'): (8, 'q0', ''),
    ('q3', '}', 'O'): (9, 'q3', 'pop'), ('q3', ']', 'A'): (10, 'q3', 'pop'),
    ('q4', 'STR', 'O'): (12, 'q2', ''),
    ('q5', ']', 'A'): (13, 'q3', 'pop'), ('q5', '{', 'A'): (14, 'q1', 'push O'),
    ('q5', '[', 'A'): (15, 'q5', 'push A'), ('q5', 'v', 'A'): (16, 'q3', ''),
}


def _show(t, v):
    if t == 'str': s = '"' + v + '"'
    elif t == 'num': s = str(v)
    elif t == 'lit': s = {True: 'true', False: 'false', None: 'null'}[v]
    else: s = t
    return s if len(s) <= 24 else s[:21] + '…'


def _pila(stack): return ' '.join(reversed(stack))          # cima a la izquierda, como en el informe


def traza_json(comp, data):
    lx, val = Lexer(), pda.StreamValidator(comp, max_depth=10_000)
    state, stack, steps, status, err = 'q0', ['Z₀'], [], 'ok', None
    nerr = 0

    def row(tok, regla, antes, nota=''):
        nonlocal nerr
        new = val.errors[nerr:]; nerr = len(val.errors)
        extra = '; '.join(f"{e['path']}: {e['msg']} (+{e['w']})" for e in new)
        steps.append({'paso': len(steps) + 1, 'estado': antes, 'token': tok, 'regla': regla, 'nuevo': state,
                      'pila': _pila(stack), 'w': val.weight, 'nota': '; '.join(x for x in (nota, extra) if x)})
    try:
        toks = lx.feed(data) + lx.finish()
    except LexError as e:
        return {'steps': [], 'status': 'malformed', 'error': f'error léxico: {e}', 'truncated': False}
    for t, v, pos in toks:
        if len(steps) >= MAX_STEPS: return {'steps': steps, 'status': 'truncated', 'error': None, 'truncated': True}
        if state == 'qf':
            status, err = 'malformed', f'en q_f no hay transiciones: sobra {_show(t, v)} (byte {pos})'; break
        if t in ('str', 'num', 'lit'):
            sym = 'STR' if (t == 'str' and state in ('q1', 'q4')) else 'v'
        else: sym = t
        top = 'O' if stack[-1] == 'O' else 'A' if stack[-1] == 'A' else 'Z₀'
        rule = DELTA.get((state, sym, top)) or DELTA.get((state, sym, 'X'))
        antes = state
        if rule is None:
            status, err = 'malformed', f'no hay transición para ({state}, {_show(t, v)}, {top}) en el byte {pos}'
            steps.append({'paso': len(steps) + 1, 'estado': state, 'token': _show(t, v), 'regla': '—', 'nuevo': '—',
                          'pila': _pila(stack), 'w': '∞', 'nota': 'sin transición: documento mal escrito'}); break
        n, state, act = rule
        if act == 'push O': stack.append('O')
        elif act == 'push A': stack.append('A')
        elif act == 'pop': stack.pop()
        val.at = pos
        try: val.step(t, v)
        except Malformed as e:
            status, err = 'malformed', f'{e} (byte {pos})'
            steps.append({'paso': len(steps) + 1, 'estado': antes, 'token': _show(t, v), 'regla': '—', 'nuevo': '—',
                          'pila': _pila(stack), 'w': '∞', 'nota': str(e)}); break
        except (Limit, EarlyFail): pass
        row(_show(t, v), n, antes)
        if state == 'q3' and stack[-1] == 'Z₀':          # regla 11: transición vacía al terminar
            state = 'qf'; steps.append({'paso': len(steps) + 1, 'estado': 'q3', 'token': 'ε', 'regla': 11, 'nuevo': 'qf',
                                        'pila': _pila(stack), 'w': val.weight, 'nota': 'la pila quedó en Z₀: terminó'})
    else:
        if state != 'qf': status, err = 'malformed', 'el documento terminó antes de cerrar todo (no se llegó a q_f)'
    if status == 'ok': status = 'valid' if val.weight == 0 else 'invalid'
    return {'steps': steps, 'status': status, 'error': err, 'truncated': False, 'weight': val.weight}


def traza_xml(comp, data):
    lx, val = XmlLexer(), xml_pda.XmlStreamValidator(comp, max_depth=10_000)
    state, steps, status, err, nerr = 'q0', [], 'ok', None, 0

    def pila():
        parts = []
        for f in reversed(val.stack):
            parts.append(f"{f.name}(s{f.st})" if (f.t is not None and f.t.kind == 'complex') else f.name)
        return ' '.join(parts + ['Z₀'])
    try:
        toks = lx.feed(data) + lx.finish()
    except XmlLexError as e:
        return {'steps': [], 'status': 'malformed', 'error': f'error léxico: {e}', 'truncated': False}
    for t, v, a, pos in toks:
        if t == 'text' and not v.strip():
            val.at = pos
            try: val.step(t, v, a)
            except Malformed: pass
            continue
        if len(steps) >= MAX_STEPS: return {'steps': steps, 'status': 'truncated', 'error': None, 'truncated': True}
        antes, depth = state, len(val.stack)
        tok = f'<{v}>' if t == 'open' else f'</{v}>' if t == 'close' else (v if len(v) <= 24 else v[:21] + '…')
        if t == 'open': regla = 1 if depth == 0 else 2
        elif t == 'close': regla = 5 if depth == 1 else 4
        else: regla = 3
        val.at = pos
        try: val.step(t, v, a)
        except Malformed as e:
            status, err = 'malformed', f'{e} (byte {pos})'
            steps.append({'paso': len(steps) + 1, 'estado': antes, 'token': tok, 'regla': '—', 'nuevo': '—',
                          'pila': pila(), 'w': '∞', 'nota': str(e)}); break
        except (Limit, EarlyFail): pass
        state = 'qf' if (t == 'close' and not val.stack) else 'q1'
        new = val.errors[nerr:]; nerr = len(val.errors)
        nota = '; '.join(f"{e['msg']} (+{e['w']})" for e in new)
        if t == 'open' and depth > 0 and val.stack[-2].t is not None and val.stack[-2].t.kind == 'complex':
            nota = (f'AFD de <{val.stack[-2].name}> pasa a s{val.stack[-2].st}' + ('; ' + nota if nota else ''))
        steps.append({'paso': len(steps) + 1, 'estado': antes, 'token': tok, 'regla': regla, 'nuevo': state,
                      'pila': pila(), 'w': val.weight, 'nota': nota})
    else:
        try: val.finish()
        except Malformed as e: status, err = 'malformed', str(e)
    if status == 'ok': status = 'valid' if val.weight == 0 else 'invalid'
    return {'steps': steps, 'status': status, 'error': err, 'truncated': False, 'weight': val.weight}


def traza(comp, data, lang='json'):
    if len(data) > MAX_BYTES:
        return {'steps': [], 'status': 'limit', 'error': f'la traza es para documentos pequeños (máximo {MAX_BYTES} bytes)', 'truncated': False}
    return traza_xml(comp, data) if lang == 'xml' else traza_json(comp, data)
