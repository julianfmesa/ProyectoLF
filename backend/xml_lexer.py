"""Fase 1 (XML): AFD del tokenizador XML en streaming (bytes UTF-8, sin árbol).

Modos del autómata (se conservan entre bloques):
  T  texto entre etiquetas                    ->  '<' pasa a L
  L  inicio de marcado (después de '<')       ->  decide si es etiqueta, comentario, CDATA, <?...?> o DOCTYPE
  G  dentro de una etiqueta  <a x="1"> o </a> ->  '>' fuera de comillas cierra la etiqueta
  C  comentario  <!-- ... -->
  D  sección CDATA  <![CDATA[ ... ]]>
  P  instrucción de procesamiento  <?xml ... ?>

Tokens que entrega:
  ('open',  nombre, {atributos})   etiqueta de apertura  <a x="1">
  ('close', nombre, None)          etiqueta de cierre    </a>
  ('text',  texto,  None)          texto (con entidades ya reemplazadas)
Una etiqueta vacía <a/> se entrega como 'open' seguido de 'close'.
"""
import re

class LexError(Exception): pass

NAME = r'[^\W\d][\w.\-:]*'                       # nombre XML (versión simplificada)
_OPEN = re.compile(r'(' + NAME + r')((?:\s+' + NAME + r'\s*=\s*(?:"[^"<]*"|\'[^\'<]*\'))*)\s*(/?)\Z', re.S)
_ATTR = re.compile(r'(' + NAME + r')\s*=\s*(?:"([^"<]*)"|\'([^\'<]*)\')')
_CLOSE = re.compile(r'/(' + NAME + r')\s*\Z')
_ENT = {'lt': '<', 'gt': '>', 'amp': '&', 'quot': '"', 'apos': "'"}
_REF = re.compile(r'&(#x[0-9A-Fa-f]+|#[0-9]+|[A-Za-z]+);')


def decode_entities(s, where):
    """Reemplaza &lt; &gt; &amp; &quot; &apos; &#n; &#xh;. Cualquier otra entidad es un error
    (así no hay expansión de entidades: protege contra 'billion laughs' y XXE)."""
    if '&' not in s: return s
    out, i = [], 0
    for m in _REF.finditer(s):
        if '&' in s[i:m.start()]: raise LexError(f"'&' sin referencia válida {where}")
        out.append(s[i:m.start()]); r = m.group(1)
        if r.startswith('#'):
            cp = int(r[2:], 16) if r[1] in 'xX' else int(r[1:])
            if cp == 0 or cp > 0x10FFFF: raise LexError(f'referencia de carácter inválida &{r}; {where}')
            out.append(chr(cp))
        elif r in _ENT: out.append(_ENT[r])
        else: raise LexError(f"entidad no permitida &{r}; {where} (no se expanden entidades externas)")
        i = m.end()
    if '&' in s[i:]: raise LexError(f"'&' sin referencia válida {where}")
    out.append(s[i:]); return ''.join(out)


class XmlLexer:
    def __init__(s, max_text=1 << 16, max_tag=1 << 14):
        s.mode = 'T'; s.buf = bytearray(); s.pos = 0; s.quote = 0; s.start = 1; s.tstart = 1   # bytes donde empezaron la etiqueta / el texto
        s.mt = max_text; s.mg = max_tag

    def _txt(s, b, what):
        try: return bytes(b).decode('utf-8')
        except UnicodeDecodeError: raise LexError(f'UTF-8 inválido en {what} cerca del byte {s.pos}')

    def _emit_text(s, out):
        if s.buf:
            out.append(('text', decode_entities(s._txt(s.buf, 'el texto'), f'cerca del byte {s.pos}'), None, s.tstart))
            s.buf.clear()

    def _tag(s, out):
        t = s._txt(s.buf, 'la etiqueta'); s.buf.clear(); s.mode = 'T'
        m = _CLOSE.match(t)
        if m: out.append(('close', m.group(1), None, s.start)); return
        m = _OPEN.match(t)
        if not m: raise LexError(f'etiqueta mal formada <{t[:40]}> cerca del byte {s.pos}')
        attrs = {}
        for a in _ATTR.finditer(m.group(2)):
            k = a.group(1)
            if k in attrs: raise LexError(f"atributo repetido '{k}' cerca del byte {s.pos}")
            v = a.group(2) if a.group(2) is not None else a.group(3)
            attrs[k] = decode_entities(v, f'cerca del byte {s.pos}')
        out.append(('open', m.group(1), attrs, s.start))
        if m.group(3): out.append(('close', m.group(1), None, s.start))

    def feed(s, data):
        out = []
        for b in data:
            s.pos += 1
            md = s.mode
            if md == 'T':
                if b == 60:                       # '<'
                    s._emit_text(out); s.mode = 'L'; s.start = s.pos
                else:
                    if not s.buf: s.tstart = s.pos
                    s.buf.append(b)
                    if len(s.buf) > s.mt: raise LexError('texto demasiado largo')
                continue
            s.buf.append(b)
            if md == 'L':                         # todavía no se sabe qué tipo de marcado es
                k = bytes(s.buf)
                if k == b'!--': s.mode = 'C'; s.buf.clear()
                elif k == b'![CDATA[': s.mode = 'D'; s.buf.clear()
                elif k == b'?': s.mode = 'P'; s.buf.clear()
                elif k.upper() == b'!DOCTYPE': raise LexError(f'DOCTYPE no permitido (protección XXE) en el byte {s.pos}')
                elif b'!--'.startswith(k) or b'![CDATA['.startswith(k) or b'!DOCTYPE'.startswith(k.upper()): pass
                elif k[:1] == b'!': raise LexError(f'declaración no soportada <{k.decode(errors="replace")} en el byte {s.pos}')
                else:
                    s.mode = 'G'; s.quote = 0
                    if b == 62: s.buf.pop(); s._tag(out)     # '<>' u otra etiqueta de un carácter
                    elif b in (34, 39): s.quote = b
                continue
            if md == 'G':
                if s.quote:
                    if b == s.quote: s.quote = 0
                elif b in (34, 39): s.quote = b
                elif b == 60: raise LexError(f"'<' dentro de una etiqueta en el byte {s.pos}")
                elif b == 62: s.buf.pop(); s._tag(out); continue
                if len(s.buf) > s.mg: raise LexError('etiqueta demasiado larga')
                continue
            if md == 'C':
                if s.buf.endswith(b'-->'): s.buf.clear(); s.mode = 'T'
                elif s.buf.endswith(b'--'):
                    pass
                elif len(s.buf) >= 3 and s.buf[-3:-1] == b'--': raise LexError("'--' dentro de un comentario")
                if len(s.buf) > s.mt: raise LexError('comentario demasiado largo')
                continue
            if md == 'D':
                if s.buf.endswith(b']]>'):
                    out.append(('text', s._txt(s.buf[:-3], 'CDATA'), None, s.start)); s.buf.clear(); s.mode = 'T'
                elif len(s.buf) > s.mt: raise LexError('CDATA demasiado largo')
                continue
            if md == 'P':
                if s.buf.endswith(b'?>'): s.buf.clear(); s.mode = 'T'
                elif len(s.buf) > s.mg: raise LexError('instrucción <?...?> demasiado larga')
        return out

    def finish(s):
        if s.mode != 'T': raise LexError('el documento termina dentro de una etiqueta, comentario o CDATA')
        out = []; s._emit_text(out); return out
