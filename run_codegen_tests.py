"""Pruebas de la fase 5. Si gcc está disponible, compila y ejecuta el C generado."""
import json, shutil, subprocess, tempfile
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from codegen import generate_c, generate_rust, generate_payload_examples
from schema_compiler import compile_schema

schema = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 1},
        "age": {"type": "integer", "minimum": 0, "maximum": 150},
        "role": {"enum": ["admin", "user"]}
    },
    "required": ["name", "age"],
    "additionalProperties": False
}
compiled = compile_schema(schema)
examples = generate_payload_examples(schema)
assert json.loads(examples['payload_valid.json'])['name']
assert 'name' not in json.loads(examples['payload_invalid.json'])
assert generate_rust(schema, compiled).startswith('// Generado automáticamente')
print('OK: se genera código Rust y los ejemplos JSON.')
if not shutil.which('gcc'):
    print('OMITIDO: gcc no está instalado; no se compiló el código C.')
    raise SystemExit(0)
with tempfile.TemporaryDirectory() as d:
    d=Path(d)
    (d/'validator.c').write_text(generate_c(schema, compiled), encoding='utf-8')
    (d/'valid.json').write_text(examples['payload_valid.json'], encoding='utf-8')
    (d/'invalid.json').write_text(examples['payload_invalid.json'], encoding='utf-8')
    subprocess.run(['gcc','-std=c11','-O2',str(d/'validator.c'),'-lm','-o',str(d/'validator')],check=True)
    ok=subprocess.run([str(d/'validator'),str(d/'valid.json')],capture_output=True,text=True)
    bad=subprocess.run([str(d/'validator'),str(d/'invalid.json')],capture_output=True,text=True)
    assert ok.returncode == 0 and 'VALIDO' in ok.stdout, (ok.stdout,ok.stderr)
    assert bad.returncode == 1 and 'INVALIDO' in bad.stdout, (bad.stdout,bad.stderr)
print('OK: C generado compila con gcc y distingue payload válido e inválido.')
