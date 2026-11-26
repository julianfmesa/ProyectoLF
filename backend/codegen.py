"""Fase 5: generación de validadores nativos C y Rust desde JSON Schema."""
import io, json, zipfile
from pathlib import Path
from schema_compiler import compile_schema, SchemaError, Node


def _json_c(s):
    return json.dumps(s, ensure_ascii=True)

def _json_literal_c(value):
    # C string whose contents are a complete JSON literal.
    return _json_c(json.dumps(value, ensure_ascii=True, separators=(',', ':')))


def generate_c(schema, compiled=None):
    c = compiled or compile_schema(schema)
    # C parser: compact recursive-descent JSON parser plus schema-specialized validators.
    parts = [r'''/* Generado automáticamente por PDA Validador. C11, sin bibliotecas externas. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <math.h>

typedef enum { JNULL, JBOOL, JNUM, JSTR, JARR, JOBJ } JType;
typedef struct JVal JVal;
typedef struct Pair { char *key; JVal *value; struct Pair *next; } Pair;
struct JVal { JType type; char *s; double num; int boolean; JVal **items; int count; Pair *pairs; };
static const char *P; static char parse_error[256];
static void ws(void){ while(*P && isspace((unsigned char)*P)) P++; }
static JVal *newv(JType t){ JVal *v=(JVal*)calloc(1,sizeof(JVal)); if(!v){fprintf(stderr,"sin memoria\n");exit(2);} v->type=t; return v; }
static char *strdup0(const char *s){ size_t n=strlen(s); char *p=(char*)malloc(n+1); if(!p) exit(2); memcpy(p,s,n+1); return p; }
static void pututf8(char *out, size_t *n, unsigned x){ if(x<0x80) out[(*n)++]=(char)x; else if(x<0x800){out[(*n)++]=(char)(0xC0|(x>>6));out[(*n)++]=(char)(0x80|(x&63));} else {out[(*n)++]=(char)(0xE0|(x>>12));out[(*n)++]=(char)(0x80|((x>>6)&63));out[(*n)++]=(char)(0x80|(x&63));} }
static char *parse_string(void){ if(*P!='"') return NULL; P++; size_t cap=64,n=0; char *o=(char*)malloc(cap); if(!o)exit(2); while(*P && *P!='"'){ unsigned char ch=(unsigned char)*P++; if(ch=='\\'){ char e=*P++; if(!e){strcpy(parse_error,"escape incompleto");free(o);return NULL;} if(e=='"'||e=='\\'||e=='/') ch=e; else if(e=='b')ch='\b'; else if(e=='f')ch='\f'; else if(e=='n')ch='\n'; else if(e=='r')ch='\r'; else if(e=='t')ch='\t'; else if(e=='u'){ unsigned x=0; for(int i=0;i<4;i++){char h=*P++; if(!isxdigit((unsigned char)h)){strcpy(parse_error,"escape Unicode inválido");free(o);return NULL;} x=x*16+(isdigit((unsigned char)h)?h-'0':tolower((unsigned char)h)-'a'+10);} ch=(unsigned char)x; if(n+4>=cap){cap*=2;o=(char*)realloc(o,cap);} pututf8(o,&n,x); continue;} else {strcpy(parse_error,"escape inválido");free(o);return NULL;} } if(n+5>=cap){cap*=2;o=(char*)realloc(o,cap);if(!o)exit(2);} o[n++]=(char)ch; } if(*P!='"'){strcpy(parse_error,"cadena sin cerrar");free(o);return NULL;} P++; o[n]=0; return o; }
static JVal *parse_value(int depth);
static JVal *parse_value(int depth){ if(depth>512){strcpy(parse_error,"profundidad JSON excesiva");return NULL;} ws(); if(*P=='"'){char*s=parse_string();if(!s)return NULL;JVal*v=newv(JSTR);v->s=s;return v;} if(*P=='{'){P++;JVal*v=newv(JOBJ);ws();if(*P=='}'){P++;return v;} for(;;){ws();char*k=parse_string();if(!k){strcpy(parse_error,"se esperaba clave de objeto");return NULL;}ws();if(*P++!=':'){strcpy(parse_error,"se esperaba ':'");return NULL;}JVal*x=parse_value(depth+1);if(!x)return NULL;Pair*q=(Pair*)calloc(1,sizeof(Pair));q->key=k;q->value=x;if(!v->pairs)v->pairs=q;else{Pair*t=v->pairs;while(t->next)t=t->next;t->next=q;}v->count++;ws();if(*P=='}'){P++;return v;}if(*P++!=','){strcpy(parse_error,"se esperaba ',' o '}'");return NULL;}}} if(*P=='['){P++;JVal*v=newv(JARR);ws();if(*P==']'){P++;return v;}for(;;){JVal*x=parse_value(depth+1);if(!x)return NULL;v->items=(JVal**)realloc(v->items,sizeof(JVal*)*(v->count+1));v->items[v->count++]=x;ws();if(*P==']'){P++;return v;}if(*P++!=','){strcpy(parse_error,"se esperaba ',' o ']'");return NULL;}}} if(!strncmp(P,"true",4)){P+=4;JVal*v=newv(JBOOL);v->boolean=1;return v;}if(!strncmp(P,"false",5)){P+=5;return newv(JBOOL);}if(!strncmp(P,"null",4)){P+=4;return newv(JNULL);} const char *start=P; if(*P=='-')P++; if(*P=='0'){P++;if(isdigit((unsigned char)*P)){strcpy(parse_error,"cero inicial no permitido en número JSON");return NULL;}}else if(*P>='1'&&*P<='9'){while(isdigit((unsigned char)*P))P++;}else{P=start;strcpy(parse_error,"valor JSON inválido");return NULL;} if(*P=='.'){P++;if(!isdigit((unsigned char)*P)){strcpy(parse_error,"fracción JSON sin dígitos");return NULL;}while(isdigit((unsigned char)*P))P++;} if(*P=='e'||*P=='E'){P++;if(*P=='+'||*P=='-')P++;if(!isdigit((unsigned char)*P)){strcpy(parse_error,"exponente JSON inválido");return NULL;}while(isdigit((unsigned char)*P))P++;} char *numtext=(char*)malloc((size_t)(P-start)+1);memcpy(numtext,start,(size_t)(P-start));numtext[P-start]=0;double d=strtod(numtext,NULL);free(numtext);JVal*v=newv(JNUM);v->num=d;return v; }
static JVal *parse_doc(const char*s){P=s;parse_error[0]=0;JVal*v=parse_value(0);ws();if(v&&*P){strcpy(parse_error,"contenido después del valor JSON");return NULL;}return v;}
static JVal *getkey(const JVal*v,const char*k){if(!v||v->type!=JOBJ)return NULL;for(Pair*p=v->pairs;p;p=p->next)if(!strcmp(p->key,k))return p->value;return NULL;}
static int haskey(const JVal*v,const char*k){return getkey(v,k)!=NULL;}
static int utf8len(const char*s){int n=0;for(const unsigned char*p=(const unsigned char*)s;*p;p++)if((*p&0xC0)!=0x80)n++;return n;}
static int equalv(const JVal*a,const JVal*b){if(!a||!b||a->type!=b->type)return 0;switch(a->type){case JNULL:return 1;case JBOOL:return a->boolean==b->boolean;case JNUM:return a->num==b->num;case JSTR:return !strcmp(a->s,b->s);case JARR:if(a->count!=b->count)return 0;for(int i=0;i<a->count;i++)if(!equalv(a->items[i],b->items[i]))return 0;return 1;case JOBJ:if(a->count!=b->count)return 0;for(Pair*p=a->pairs;p;p=p->next){JVal*x=getkey(b,p->key);if(!x||!equalv(p->value,x))return 0;}return 1;}return 0;}
static int eq_literal(const JVal*v,const char*s){JVal*x=parse_doc(s);return x&&equalv(v,x);}
static int errors=0; static void violation(const char*s){errors++;fprintf(stderr,"- %s\n",s);}
''']
    # prototypes before definitions support recursive schema refs
    parts.append('\n'.join(f'static int validate_{n.id}(const JVal *v);' for n in c.nodes))
    for n in c.nodes:
        body=[f'static int validate_{n.id}(const JVal *v){{ int ok=1; if(!v){{violation("valor ausente");return 0;}}']
        if n.never:
            body.append('violation("el esquema false no admite valores"); return 0;')
        types=sorted(n.types)
        if types:
            tests=[]
            for t in types:
                tests += {'object':['v->type==JOBJ'],'array':['v->type==JARR'],'string':['v->type==JSTR'],'number':['v->type==JNUM'],'integer':['v->type==JNUM && floor(v->num)==v->num'],'boolean':['v->type==JBOOL'],'null':['v->type==JNULL']}.get(t,[])
            if tests: body.append('if(!('+' || '.join(tests)+')){violation("tipo incorrecto");ok=0;}')
        if n.enum is not None:
            lits=', '.join(_json_c(x) for x in n.enum)
            body.append('if(!('+' || '.join(f'eq_literal(v,{_json_literal_c(x)})' for x in n.enum)+')){violation("valor fuera de enum");ok=0;}')
        if n.const is not None:
            body.append(f'if(!eq_literal(v,{_json_literal_c(n.const[0])})){{violation("valor distinto de const");ok=0;}}')
        if n.mn is not None: body.append(f'if(v->type==JNUM && v->num < ({float(n.mn)})){{violation("valor menor que minimum");ok=0;}}')
        if n.mx is not None: body.append(f'if(v->type==JNUM && v->num > ({float(n.mx)})){{violation("valor mayor que maximum");ok=0;}}')
        if n.minL is not None: body.append(f'if(v->type==JSTR && utf8len(v->s) < {int(n.minL)}){{violation("cadena demasiado corta");ok=0;}}')
        if n.maxL is not None: body.append(f'if(v->type==JSTR && utf8len(v->s) > {int(n.maxL)}){{violation("cadena demasiado larga");ok=0;}}')
        if n.minI is not None: body.append(f'if(v->type==JARR && v->count < {int(n.minI)}){{violation("menos elementos que minItems");ok=0;}}')
        if n.maxI is not None: body.append(f'if(v->type==JARR && v->count > {int(n.maxI)}){{violation("más elementos que maxItems");ok=0;}}')
        if n.props:
            body.append('if(v->type==JOBJ){')
            for key, child in n.props.items():
                idx = len(body)
                body.append(f'JVal *p_{child.id}_{idx}=getkey(v,{_json_c(key)}); if(p_{child.id}_{idx} && !validate_{child.id}(p_{child.id}_{idx})) ok=0;')
            body.append('}')
        if n.req:
            body.append('if(v->type==JOBJ){')
            for key in n.req: body.append(f'if(!haskey(v,{_json_c(key)})){{violation("falta propiedad obligatoria");ok=0;}}')
            body.append('}')
        if n.add is False and n.props:
            allowed=list(n.props)
            cond=' && '.join(f'strncmp(p->key,{_json_c(k)},strlen({ _json_c(k)}))!=0' for k in allowed) or '1'
            # safer exact comparison through generated disjunction
            cond=' && '.join(f'strcmp(p->key,{_json_c(k)})!=0' for k in allowed) or '1'
            body.append(f'if(v->type==JOBJ) for(Pair*p=v->pairs;p;p=p->next) if({cond}){{violation("propiedad adicional no permitida");ok=0;}}')
        elif isinstance(n.add, Node):
            body.append('if(v->type==JOBJ) for(Pair*p=v->pairs;p;p=p->next){')
            known=' || '.join(f'!strcmp(p->key,{_json_c(k)})' for k in n.props) or '0'
            body.append(f'if(!({known}) && !validate_{n.add.id}(p->value))ok=0;')
            body.append('}')
        if isinstance(n.items, Node): body.append(f'if(v->type==JARR) for(int i=0;i<v->count;i++) if(!validate_{n.items.id}(v->items[i]))ok=0;')
        body.append('return ok; }')
        parts.append('\n'.join(body))
    parts.append(f'''int main(int argc,char**argv){{if(argc<2){{fprintf(stderr,"Uso: %s archivo.json\\n",argv[0]);return 2;}}FILE*f=fopen(argv[1],"rb");if(!f){{perror(argv[1]);return 2;}}fseek(f,0,SEEK_END);long z=ftell(f);rewind(f);char*buf=(char*)malloc((size_t)z+1);if(!buf)return 2;size_t nr=fread(buf,1,(size_t)z,f);fclose(f);buf[nr]=0;JVal*v=parse_doc(buf);if(!v){{fprintf(stderr,"JSON malformado: %s\\n",parse_error);return 1;}}int ok=validate_{c.root.id}(v);if(ok&&errors==0){{puts("VALIDO");return 0;}}printf("INVALIDO: %d incumplimiento(s)\\n",errors);return 1;}}''')
    return '\n\n'.join(parts)


def generate_rust(schema, compiled=None):
    # Standalone Cargo program, with serde_json as the only dependency.
    schema_text=json.dumps(schema, ensure_ascii=False, separators=(',', ':'))
    raw = 'r###"' + schema_text + '"###'
    return r'''// Generado automáticamente por PDA Validador. Ejecutar: cargo run -- archivo.json
use serde_json::{Value, json};
use std::{env, fs};
const SCHEMA_TEXT: &str = ''' + raw + r''';
fn resolve_ref<'a>(root: &'a Value, r: &str) -> Option<&'a Value> {
    if !r.starts_with("#/") { return None; }
    let mut cur=root;
    for part in r[2..].split('/') { let p=part.replace("~1","/").replace("~0","~"); cur=cur.get(&p)?; }
    Some(cur)
}
fn check(schema:&Value, value:&Value, root:&Value, path:&str, errs:&mut Vec<String>, chain:&mut Vec<String>, depth:usize) {
    if depth>256 { errs.push(format!("{}: profundidad de esquema excedida",path)); return; }
    if schema==&Value::Bool(true) { return; }
    if schema==&Value::Bool(false) { errs.push(format!("{}: el esquema false no admite valores",path)); return; }
    if let Some(r)=schema.get("$ref").and_then(Value::as_str) {
        if chain.iter().any(|x|x==r) { errs.push(format!("{}: referencia cíclica sin consumir datos: {}",path,r)); return; }
        if let Some(target)=resolve_ref(root,r) { chain.push(r.to_string()); check(target,value,root,path,errs,chain,depth+1); chain.pop(); }
        else { errs.push(format!("{}: referencia no resuelta {}",path,r)); }
        return;
    }
    if let Some(t)=schema.get("type") {
        let types:Vec<&str>=if let Some(s)=t.as_str(){vec![s]}else{t.as_array().map(|a|a.iter().filter_map(Value::as_str).collect()).unwrap_or_default()};
        if !types.is_empty() && !types.iter().any(|x| match *x {"object"=>value.is_object(),"array"=>value.is_array(),"string"=>value.is_string(),"integer"=>value.as_i64().is_some()||value.as_u64().is_some(),"number"=>value.is_number(),"boolean"=>value.is_boolean(),"null"=>value.is_null(),_=>false}) { errs.push(format!("{}: tipo incorrecto; se esperaba {:?}",path,types)); return; }
    }
    if let Some(e)=schema.get("enum").and_then(Value::as_array) { if !e.contains(value) { errs.push(format!("{}: valor fuera de enum",path)); } }
    if let Some(c)=schema.get("const") { if c!=value { errs.push(format!("{}: valor distinto de const",path)); } }
    if let Some(n)=value.as_f64() { for (key,cmp) in [("minimum",0),("maximum",1)] { if let Some(lim)=schema.get(key).and_then(Value::as_f64) { if (cmp==0&&n<lim)||(cmp==1&&n>lim) { errs.push(format!("{}: incumple {}",path,key)); } } } }
    if let Some(s)=value.as_str() { let len=s.chars().count() as u64; for (key,low) in [("minLength",true),("maxLength",false)] { if let Some(l)=schema.get(key).and_then(Value::as_u64) { if (low&&len<l)||(!low&&len>l) { errs.push(format!("{}: incumple {}",path,key)); } } } }
    if let Some(a)=value.as_array() { for (key,low) in [("minItems",true),("maxItems",false)] { if let Some(l)=schema.get(key).and_then(Value::as_u64) { if (low && (a.len() as u64) < l) || (!low && (a.len() as u64) > l) { errs.push(format!("{}: incumple {}",path,key)); } } } if let Some(it)=schema.get("items") { for (i,v) in a.iter().enumerate() { check(it,v,root,&format!("{}/{}",path,i),errs,&mut Vec::new(),depth+1); } } }
    if let Some(o)=value.as_object() {
        if let Some(req)=schema.get("required").and_then(Value::as_array) { for k in req.iter().filter_map(Value::as_str) { if !o.contains_key(k) { errs.push(format!("{}: falta propiedad obligatoria {}",path,k)); } } }
        let props=schema.get("properties").and_then(Value::as_object);
        for (k,v) in o { if let Some(sub)=props.and_then(|p|p.get(k)) { check(sub,v,root,&format!("{}/{}",path,k),errs,&mut Vec::new(),depth+1); } else if schema.get("additionalProperties")==Some(&Value::Bool(false)) { errs.push(format!("{}/{}: propiedad adicional no permitida",path,k)); } else if let Some(sub)=schema.get("additionalProperties").filter(|x|x.is_object()) { check(sub,v,root,&format!("{}/{}",path,k),errs,&mut Vec::new(),depth+1); } }
    }
}
fn main() {
    let args:Vec<String>=env::args().collect(); if args.len()<2 { eprintln!("Uso: cargo run -- archivo.json"); std::process::exit(2); }
    let data=match fs::read_to_string(&args[1]) {Ok(s)=>s,Err(e)=>{eprintln!("No se pudo leer {}: {}",args[1],e);std::process::exit(2)}};
    let value:Value=match serde_json::from_str(&data) {Ok(v)=>v,Err(e)=>{eprintln!("JSON malformado: {}",e);std::process::exit(1)}};
    let schema:Value=serde_json::from_str(SCHEMA_TEXT).expect("esquema generado inválido"); let mut errs=Vec::new(); check(&schema,&value,&schema,"",&mut errs,&mut Vec::new(),0);
    if errs.is_empty(){println!("VALIDO");}else{for e in &errs{eprintln!("- {}",e);}println!("INVALIDO: {} incumplimiento(s)",errs.len());std::process::exit(1);}
}
'''



def _resolve_raw_ref(schema, node):
    seen=set()
    while isinstance(node, dict) and '$ref' in node:
        ref=node['$ref']
        if ref in seen or not isinstance(ref,str) or not ref.startswith('#/'):
            return node
        seen.add(ref); cur=schema
        try:
            for part in ref[2:].split('/'):
                part=part.replace('~1','/').replace('~0','~')
                cur=cur[int(part)] if isinstance(cur,list) else cur[part]
            node=cur
        except (KeyError,IndexError,ValueError,TypeError): return node
    return node


def generate_payload_examples(schema):
    """Devuelve ejemplos JSON reproducibles: válido, inválido por esquema y malformado."""
    def sample(node, depth=0):
        if depth>20: return None
        node=_resolve_raw_ref(schema,node)
        if node is True: return None
        if node is False: return None
        if not isinstance(node,dict): return None
        if 'const' in node: return node['const']
        if isinstance(node.get('enum'),list) and node['enum']: return node['enum'][0]
        t=node.get('type')
        if isinstance(t,list): t=next((x for x in t if x!='null'),t[0] if t else None)
        if t=='object' or 'properties' in node or 'required' in node:
            props=node.get('properties',{}) if isinstance(node.get('properties',{}),dict) else {}
            keys=list(dict.fromkeys(node.get('required',[])))
            # Include a few optional properties as a useful demonstration.
            keys += [k for k in props if k not in keys][:2]
            return {k:sample(props.get(k,{}),depth+1) for k in keys}
        if t=='array' or 'items' in node:
            count=max(0,int(node.get('minItems',0) or 0)); count=min(count,5)
            return [sample(node.get('items',{}),depth+1) for _ in range(count)]
        if t=='string': return 'x'*min(max(int(node.get('minLength',0) or 0),1),20)
        if t=='integer': return int(node.get('minimum',0) if isinstance(node.get('minimum',0),(int,float)) else 0)
        if t=='number': return float(node.get('minimum',0) if isinstance(node.get('minimum',0),(int,float)) else 0)
        if t=='boolean': return True
        if t=='null': return None
        return {}
    valid=sample(schema)
    root=_resolve_raw_ref(schema,schema)
    invalid=valid
    if isinstance(root,dict) and isinstance(valid,dict) and root.get('required'):
        invalid=dict(valid); invalid.pop(root['required'][0],None)
    else:
        t=root.get('type') if isinstance(root,dict) else None
        if isinstance(t,list): t=next((x for x in t if x!='null'),t[0] if t else None)
        invalid={'object':None,'array':None,'string':123,'integer':'not-an-integer','number':'not-a-number','boolean':'yes','null':False}.get(t, None)
        if invalid == valid: invalid={'__invalid_pda_sample__':True}
    return {'payload_valid.json':json.dumps(valid,ensure_ascii=False,indent=2),
            'payload_invalid.json':json.dumps(invalid,ensure_ascii=False,indent=2),
            'payload_malformed.json':'{ "dato": '}

def build_codegen_zip(schema):
    compiled=compile_schema(schema)
    csrc=generate_c(schema,compiled)
    rsrc=generate_rust(schema,compiled)
    manifest='''[package]\nname = "pda_generated_validator"\nversion = "0.1.0"\nedition = "2021"\n\n[dependencies]\nserde_json = "1"\n'''
    readme='''# Validador generado por PDA\n\nEste paquete contiene dos validadores generados a partir del esquema `schema.json` y tres ejemplos para pruebas.\n\n## C (C11, sin bibliotecas externas)\n\n```bash\ngcc -std=c11 -O2 validator.c -lm -o validator\n./validator payload.json\n```\n\nEl programa imprime `VALIDO` o `INVALIDO` y devuelve código 0 si es válido, 1 si el JSON o el contenido no es válido y 2 si hay un error de uso/lectura.\n\n## Rust (Cargo)\n\nColoca `validator.rs` en `src/main.rs` (ya se incluye así en el ZIP) y ejecuta:\n\n```bash\ncargo run -- payload.json\n```\n\nLa primera compilación necesita acceso a crates.io para descargar `serde_json`.\n\n## Alcance\n\nLos ejemplos están en `examples/`: uno válido de muestra, uno inválido según una restricción detectable y uno con JSON malformado. En esquemas complejos deben revisarse manualmente antes de usarlos como evidencia.\n\nLa generación cubre tipos, `enum`, `const`, límites numéricos, longitud de cadenas, cantidad de elementos, propiedades, `required`, `additionalProperties`, `items` y referencias locales en Rust. No todas las palabras clave de JSON Schema se convierten todavía a código nativo; el compilador original las clasifica y algunas requieren verificación diferida.\n'''
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('pda_codegen/schema.json',json.dumps(schema,ensure_ascii=False,indent=2))
        for filename, payload in generate_payload_examples(schema).items():
            z.writestr('pda_codegen/examples/' + filename, payload)
        z.writestr('pda_codegen/validator.c',csrc)
        z.writestr('pda_codegen/Cargo.toml',manifest)
        z.writestr('pda_codegen/src/main.rs',rsrc)
        z.writestr('pda_codegen/README.md',readme)
    b.seek(0); return b.getvalue()
