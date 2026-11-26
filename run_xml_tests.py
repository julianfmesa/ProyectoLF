"""Pruebas de la parte XML: casos semilla, casos de borde, esquemas inválidos y bombeo.
Si lxml está instalado, compara cada resultado contra el validador XSD de lxml."""
import sys; sys.path.insert(0, 'backend')
import xml_pda
from xsd_compiler import compile_xsd, SchemaError
try: from lxml import etree
except ImportError: etree = None

src = open('backend/app.py', encoding='utf-8').read(); ns = {}
exec(src[src.index('XSD_PERSONA = '):src.index('store = Store()')], ns)
bad = 0

print('--- Casos semilla XML (bloques de 3 bytes) ---')
for c in ns['seed_xml']():
    r = xml_pda.run(compile_xsd(c['schema']), c['payload'].encode(), chunk=3)
    ok = r['status'] == c['expected']; bad += not ok
    print('OK ' if ok else 'FAIL', f"{c['name']:38s} {r['status']:9s} w={r['weight']}", r['error'] or '')

print('--- Casos de borde del lexer XML ---')
P = compile_xsd(ns['XSD_PERSONA'])
edge = [('entidades &amp; &#233;', '<persona id="7"><nombre>A &amp; B &#233;</nombre><edad>3</edad></persona>', 'valid'),
        ('CDATA y comentario', '<persona id="7"><nombre><![CDATA[<hola>]]></nombre><edad>3</edad><!-- ok --></persona>', 'valid'),
        ('etiqueta vacía <tag/>', '<persona id="7"><nombre>A</nombre><edad>3</edad><tag/></persona>', 'valid'),
        ('entidad desconocida', '<persona id="7"><nombre>&x;</nombre><edad>3</edad></persona>', 'malformed'),
        ('& suelto', '<persona id="7"><nombre>A & B</nombre><edad>3</edad></persona>', 'malformed'),
        ('atributo repetido', '<persona id="7" id="8"><nombre>A</nombre><edad>3</edad></persona>', 'malformed'),
        ('dos raíces', '<persona id="7"><nombre>A</nombre><edad>3</edad></persona><persona/>', 'malformed'),
        ('UTF-8 inválido', b'<persona id="7"><nombre>\xff</nombre><edad>3</edad></persona>', 'malformed'),
        ('texto fuera de la raíz', 'hola<persona id="7"><nombre>A</nombre><edad>3</edad></persona>', 'malformed'),
        ('atributo con tipo malo', '<persona id="x"><nombre>A</nombre><edad>3</edad></persona>', 'invalid'),
        ('más de 3 <tag>', '<persona id="7"><nombre>A</nombre><edad>3</edad><tag>a</tag><tag>b</tag><tag>c</tag><tag>d</tag></persona>', 'invalid'),
        ('raíz desconocida', '<gente/>', 'invalid')]
ref_schema = etree.XMLSchema(etree.fromstring(ns['XSD_PERSONA'].encode())) if etree else None
for name, d, exp in edge:
    data = d if isinstance(d, bytes) else d.encode()
    r = xml_pda.run(P, data); ok = r['status'] == exp
    ref = ''
    if ref_schema is not None:
        try: ref = 'valid' if ref_schema.validate(etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))) else 'invalid'
        except Exception: ref = 'malformed'
        ok = ok and ref == exp
    bad += not ok
    print('OK ' if ok else 'FAIL', f'{name:26s} {r["status"]:9s} lxml={ref:9s}', r['error'] or (r['errors'][0]['msg'] if r['errors'] else ''))

print('--- Esquemas XSD que deben rechazarse ---')
X = 'xmlns:xs="http://www.w3.org/2001/XMLSchema"'
for name, s in [('modelo ambiguo (UPA)', f'<xs:schema {X}><xs:element name="r"><xs:complexType><xs:choice><xs:element name="a" type="xs:string"/><xs:element name="a" type="xs:integer"/></xs:choice></xs:complexType></xs:element></xs:schema>'),
                ('tipo improductivo', f'<xs:schema {X}><xs:complexType name="T"><xs:sequence><xs:element name="t" type="T"/></xs:sequence></xs:complexType><xs:element name="t" type="T"/></xs:schema>'),
                ('tipo no definido', f'<xs:schema {X}><xs:element name="a" type="Nada"/></xs:schema>'),
                ('XSD mal formado', '<xs:schema><xs:element name="a">')]:
    try: compile_xsd(s); print('FAIL', name, 'no fue rechazado'); bad += 1
    except SchemaError as e: print('OK  ', f'{name:22s}', e)

print('--- Bombeo u v^k x y^k z (árbol XML) ---')
T = compile_xsd(ns['XSD_ARBOL'])
for k in (0, 1, 10, 50, 200):
    d = ('<nodo>' + '<valor>1</valor><hijo>' * k + '<valor>2</valor>' + '</hijo>' * k + '</nodo>').encode()
    r = xml_pda.run(T, d, max_depth=100000); ok = r['status'] == 'valid' and r['peak_stack'] == k + 2; bad += not ok
    print('OK ' if ok else 'FAIL', f'k={k:<4d} {r["status"]} pila máxima={r["peak_stack"]} (esperado k+2={k + 2})')

print('FALLAS:', bad); sys.exit(bad)
