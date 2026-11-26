<<<<<<< HEAD
# Validador JSON / XML con PDA ponderado (Python + frontend web)

## Ejecutar la aplicación

Desde la carpeta raíz `pda/`:

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
cd backend
python -m uvicorn app:app --reload
```

Abre `http://127.0.0.1:8000`. En el editor de esquemas, pulsa **Generar C + Rust** para descargar un ZIP con los validadores generados, el esquema usado y ejemplos JSON válidos, inválidos y malformados.

## Base de datos (MongoDB Atlas) y despliegue en AWS

- Sin configurar nada, los casos se guardan en `backend/cases.json`.
- Con la variable `MONGO_URI` (cadena de MongoDB Atlas) se guardan en la colección `pda.cases`. Si Atlas no responde en 5 s, el servidor sigue funcionando con el archivo local y lo avisa.
- La página muestra arriba a la derecha dónde se están guardando (**● MongoDB Atlas** o **● Archivo local**). `GET /api/health` da la misma información.
- Al arrancar se agregan los casos semilla que falten (por nombre); nunca se borran los casos guardados.

Guía paso a paso para Atlas y AWS EC2: **[DESPLIEGUE.md](DESPLIEGUE.md)**. El script `deploy/setup_ec2.sh` instala todo en una instancia Ubuntu o Amazon Linux 2023 (servicio systemd + nginx con WebSocket).

## Parte XML

En la página, el selector **JSON / XML** (arriba a la derecha del editor de esquema) cambia de lenguaje. En modo XML el esquema es un **XSD** (texto) y el payload un documento XML.

- `backend/xml_lexer.py`: AFD del tokenizador XML en streaming (etiquetas, texto, entidades `&lt; &gt; &amp; &quot; &apos; &#n;`, comentarios, CDATA). Rechaza `<!DOCTYPE>` y entidades desconocidas (protección XXE / *billion laughs*).
- `backend/xsd_compiler.py`: subconjunto de XSD (`element`, `complexType`, `sequence`, `choice`, `minOccurs`/`maxOccurs`, `attribute`, `simpleType` con `enumeration`, `minInclusive`, `maxInclusive`, `minLength`, `maxLength`, `pattern`; tipos `string`, `integer`, `decimal`, `boolean`, `date`). El contenido de cada elemento se convierte en un **AFD** (Thompson + construcción de subconjuntos). Detecta modelos ambiguos (regla UPA) y tipos improductivos.
- `backend/xml_pda.py`: autómata de pila ponderado: `<x>` apila, `</x>` desapila solo si la cima es `x`; cada nivel guarda el estado del AFD de sus hijos.
- La línea base de comparación para XML es **lxml** (DOM + XMLSchema, escrito en C). Su memoria no se puede medir con `tracemalloc`, por eso la interfaz la muestra como "no medible".
- La generación de código C/Rust es solo para JSON.

Validar un archivo desde la terminal, leyéndolo por bloques (streaming real):

```bash
python validar_xml.py ejemplos_xml/persona.xsd ejemplos_xml/persona_valida.xml
python validar_xml.py ejemplos_xml/persona.xsd ejemplos_xml/persona_invalida.xml
python validar_xml.py ejemplos_xml/persona.xsd ejemplos_xml/persona_malformada.xml
python validar_xml.py ejemplos_xml/arbol.xsd ejemplos_xml/arbol_valido.xml
```

## Fase 5: generación de código

- `backend/codegen.py` genera un validador C11 sin dependencias externas y un proyecto Rust/Cargo que utiliza `serde_json`.
- El endpoint `POST /api/codegen` devuelve `pda_codigo_generado.zip` a partir del esquema enviado.
- Los ejemplos de entrada se guardan en `pda_codegen/examples/` dentro del ZIP descargado.

### Compilar y ejecutar C

Se requiere GCC o Clang:

```bash
gcc -std=c11 -O2 validator.c -lm -o validator
./validator examples/payload_valid.json
./validator examples/payload_invalid.json
```

En Windows, con GCC instalado, se puede usar `gcc -std=c11 -O2 validator.c -lm -o validator.exe` y luego `validator.exe examples/payload_valid.json`.

### Compilar y ejecutar Rust

Instala Rust y Cargo desde https://www.rust-lang.org/tools/install. Desde la carpeta `pda_codegen/` del ZIP:

```bash
cargo run -- examples/payload_valid.json
```

El primer uso requiere internet para descargar `serde_json`.

## Pruebas

Desde la carpeta raíz del proyecto:

```bash
python run_tests.py
python run_codegen_tests.py
python run_xml_tests.py
```

`run_xml_tests.py` compara cada resultado con lxml si está instalado.

La segunda prueba compila y ejecuta el C generado si encuentra `gcc`. La generación Rust se comprueba por estructura, pero debe compilarse con Cargo en un equipo que tenga Rust instalado.

## Alcance de la generación

La fase 5 genera código para tipos, `enum`, `const`, límites numéricos, longitud de cadenas, cantidad de elementos, propiedades, `required`, `additionalProperties`, `items` y referencias locales en Rust. No todas las palabras clave de JSON Schema están implementadas en el código nativo; las reglas complejas deben identificarse como pendientes o continuar mediante la verificación diferida del backend original. La parte XML valida contra un subconjunto de XSD (ver la sección "Parte XML").
=======
# ProyectoLF
>>>>>>> 5a3843b2c911de1c5da4ba5fa977dc00ebd78fd1
