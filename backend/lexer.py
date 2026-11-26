"""Fase 1: AFD del tokenizador JSON en streaming (bytes UTF-8, sin AST)."""
import json, re
class LexError(Exception): pass
_NUM = re.compile(rb'-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?\Z')
_LIT = {b'true': True, b'false': False, b'null': None}
_WS = b' \t\n\r'; _SYM = b'{}[],:'

class Lexer:
    # modos del AFD: V (entre tokens), S (dentro de cadena), A (número/literal)
    def __init__(s, max_str=1 << 16, max_atom=400):
        s.mode = 'V'; s.buf = bytearray(); s.esc = False; s.pos = 0; s.start = 0   # start: byte donde empezó el token
        s.ms = max_str; s.ma = max_atom

    def _atom(s):
        a = bytes(s.buf); s.buf.clear()
        if a in _LIT: return ('lit', _LIT[a], s.start)
        if _NUM.match(a): return ('num', int(a) if a.lstrip(b'-').isdigit() else float(a), s.start)
        raise LexError(f'token inválido en el byte {s.pos}')

    def feed(s, data):
        out = []
        for b in data:
            s.pos += 1
            if s.mode == 'S':
                if s.esc: s.esc = False; s.buf.append(b)
                elif b == 92: s.esc = True; s.buf.append(b)
                elif b == 34:
                    try: out.append(('str', json.loads(b'"' + bytes(s.buf) + b'"'), s.start))
                    except ValueError: raise LexError(f'cadena/UTF-8 inválido cerca del byte {s.pos}')
                    s.buf.clear(); s.mode = 'V'
                elif b < 32: raise LexError(f'carácter de control en el byte {s.pos}')
                else: s.buf.append(b)
                if len(s.buf) > s.ms: raise LexError('cadena demasiado larga')
                continue
            if s.mode == 'A':
                if b in _WS or b in _SYM: out.append(s._atom()); s.mode = 'V'
                else:
                    s.buf.append(b)
                    if len(s.buf) > s.ma: raise LexError('número/literal demasiado largo')
                    continue
            if b in _WS: continue
            if b in _SYM: out.append((chr(b), None, s.pos))
            elif b == 34: s.mode = 'S'; s.start = s.pos
            else: s.mode = 'A'; s.buf.append(b); s.start = s.pos
        return out

    def finish(s):
        if s.mode == 'S': raise LexError('cadena sin cerrar')
        return [s._atom()] if s.mode == 'A' else []
