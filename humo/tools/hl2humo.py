#!/usr/bin/env python3
"""Convierte un programa en sintaxis limpia (.hl) a Humo ejecutable.

Uso: hl2humo.py programa.hl tools/oop-runtime.humo > programa.humo

El resultado se ejecuta con TrieArrayInterpreter (rama lsp) despues de
quitarle espacios, tabs y saltos de linea.

Sintaxis:
    class X extends Y { prop a, b   method m(p, q) { ... }   static s native { humo } }
    rule a:b { ... }                    regla nombrada (tabla de despacho)
    main { ... }
Sentencias:
    var x = new C
    this.p = EXPR          obj.p = EXPR
    obj.m(EXPR, ...)
    if (EXPR == EXPR) { ... } else { ... }      tambien !=
Expresiones:
    literal | parametro | this.p | obj.p | EXPR + EXPR
"""
import re
import sys

ID = r'[A-Za-z_]\w*'


def strip_comment(line):
    i = line.find('//')
    return line if i < 0 else line[:i]


def split_args(s):
    """Separa por comas de primer nivel. Un argumento final vacio se conserva."""
    s = s.strip()
    if not s:
        return []
    out, depth, cur = [], 0, ''
    for ch in s:
        if ch == ',' and depth == 0:
            out.append(cur.strip())
            cur = ''
            continue
        depth += ch == '('
        depth -= ch == ')'
        cur += ch
    out.append(cur.strip())
    return out


# ---------------------------------------------------------------- parser

class Parser:
    def __init__(self, text):
        self.lines = [strip_comment(l).strip() for l in text.split('\n')]
        self.i = 0

    def next(self):
        while self.i < len(self.lines) and not self.lines[self.i]:
            self.i += 1
        if self.i >= len(self.lines):
            return None
        l = self.lines[self.i]
        self.i += 1
        return l

    def error(self, l):
        raise SyntaxError(f'linea {self.i}: {l}')

    def block(self):
        """Lee sentencias hasta la llave de cierre. Devuelve (sentencias, linea_de_cierre)."""
        body = []
        while True:
            l = self.next()
            if l is None:
                self.error('fin de archivo dentro de un bloque')
            if l.startswith('}'):
                return body, l
            m = re.match(r'if \((.+?)\s*(==|!=)\s*(.+)\) \{$', l)
            if m:
                then, close = self.block()
                other = []
                if re.match(r'\}\s*else \{$', close):
                    other, close = self.block()
                if m.group(2) == '!=':
                    then, other = other, then
                body.append(('if', m.group(1), m.group(3), then, other))
                continue
            body.append(('stmt', l))


def parse(text):
    p = Parser(text)
    prog = {'classes': [], 'rules': [], 'main': []}
    while True:
        l = p.next()
        if l is None:
            return prog
        m = re.match(rf'class ({ID})(?: extends ({ID}))? \{{$', l)
        if m:
            cls = {'name': m.group(1), 'parent': m.group(2), 'props': [],
                   'methods': [], 'statics': []}
            while True:
                l = p.next()
                if l == '}':
                    break
                if l.startswith('prop '):
                    cls['props'] += split_args(l[5:])
                    continue
                m = re.match(rf'static ({ID})\s+native (\{{.*\}})$', l)
                if m:
                    cls['statics'].append((m.group(1), m.group(2)))
                    continue
                m = re.match(rf'method ({ID})\((.*)\) \{{$', l)
                if m:
                    body, _ = p.block()
                    cls['methods'].append((m.group(1), split_args(m.group(2)), body))
                    continue
                p.error(l)
            prog['classes'].append(cls)
            continue
        m = re.match(r'rule (\S+?)\s*\{(.*)\}$', l)
        if m:
            prog['rules'].append((m.group(1), [('stmt', m.group(2).strip())]))
            continue
        m = re.match(r'rule (\S+?)\s*\{$', l)
        if m:
            prog['rules'].append((m.group(1), p.block()[0]))
            continue
        if l == 'main {':
            prog['main'] = p.block()[0]
            continue
        p.error(l)


# ------------------------------------------------------------- generador

def has_if(body):
    return any(s[0] == 'if' for s in body)


class Gen:
    def __init__(self):
        self.vars = ['cm']
        self.instantiated = []
        self.rules = []        # reglas generadas por los if
        self.nif = 0

    # Contexto: diccionario parametro -> texto con que se lee
    def operand(self, e, ctx):
        e = e.strip()
        if e in ctx:
            return ctx[e]
        return e

    def expr(self, e, ctx, out, slot):
        """Devuelve el texto de un valor; si hace falta calcularlo, agrega
        las sentencias a out y deja el resultado en el registro h:slot."""
        parts = [x.strip() for x in e.split('+')]
        if len(parts) == 1:
            return self.operand(parts[0], ctx)
        acc = self.operand(parts[0], ctx)
        for p in parts[1:]:
            out.append(f'[run]{{ sys.add ({{{acc}}}, {{{self.operand(p, ctx)}}}) }}')
            acc = 'sys.result'
        out.append(f'[run]{{ sys.put ({{h:}}, {{{slot}}}, {{sys.result}}) }}')
        return f'h:{slot}.'

    def args(self, raw, ctx, out):
        items = split_args(raw) if raw.strip() else ['']
        vals = [self.expr(a, ctx, out, k + 1) if a else '' for k, a in enumerate(items)]
        return ', '.join('{' + v + '}' for v in vals)

    def stmt(self, s, ctx, out):
        if s[0] == 'if':
            _, left, right, then, other = s
            self.nif += 1
            name = f'if{self.nif}:'
            a = self.expr(left, ctx, out, 1)
            b = self.expr(right, ctx, out, 2)
            out.append(f'[run]{{ sys.put ({{eq:}}, {{{a}}}, {{no}}) }}')
            out.append(f'[run]{{ sys.put ({{eq:}}, {{{b}}}, {{yes}}) }}')
            out.append(f'[run]{{ sys.get ({{eq:}}, {{{a}}}) }}')
            out.append(f'[run]{{ sys.rule ({{{name}}}, {{sys.result}}, {{}}) }}')
            self.rules.append((name + 'yes', self.body(then, ctx)))
            if other:
                self.rules.append((name + 'no', self.body(other, ctx)))
            return
        l = s[1]
        m = re.match(rf'var ({ID}) = new ({ID})$', l)
        if m:
            v, c = m.groups()
            if v not in self.vars:
                self.vars.append(v)
            if c not in self.instantiated:
                self.instantiated.append(c)
            out.append(f'[run]{{ var {{{v}}} = new {c} }}')
            return
        m = re.match(rf'({ID})\.({ID}) = (.+)$', l)
        if m:
            o, p, v = m.groups()
            val = self.expr(v, ctx, out, 1)
            out.append(f'[run]{{ {o}.set_{p} ({{{val}}}) }}')
            return
        m = re.match(rf'({ID})\.({ID})\((.*)\)$', l)
        if m:
            o, f, a = m.groups()
            out.append(f'[run]{{ {o}.{f} ({self.args(a, ctx, out)}) }}')
            return
        raise SyntaxError(f'sentencia desconocida: {l}')

    def body(self, stmts, ctx):
        out = []
        for s in stmts:
            self.stmt(s, ctx, out)
        return out

    def generate(self, prog, runtime):
        main_code = self.body(prog['main'], {})
        classes = []
        for c in prog['classes']:
            props = list(c['props'])
            methods = []
            for name, params, body in c['methods']:
                pre = []
                if params:
                    # Cada llamada redefine $arg1..$arg6, asi que los parametros
                    # se guardan en propiedades al entrar al metodo.
                    ctx = {}
                    for k, p in enumerate(params):
                        prop = f'pp{name}{p}'
                        if prop not in props:
                            props.append(prop)
                        pre.append(f'[run]{{ this.set_{prop} ({{$arg{k + 1}}}) }}')
                        ctx[p] = f'this.{prop}'
                else:
                    ctx = {p: f'$arg{k + 1}' for k, p in enumerate(params)}
                methods.append((name, pre + self.body(body, ctx)))
            classes.append((c, props, methods))

        user_rules = [(n, self.body(b, {})) for n, b in prog['rules']]

        def block(head, lines):
            return f'{head} {{\n' + ''.join(f'    {x}\n' for x in lines) + '}'

        out = [runtime.rstrip('\n'), '']
        out += [f'#declare {{{v}}};' for v in self.vars]
        out.append('')
        for c, props, methods in classes:
            decl = []
            if c['parent']:
                decl.append(f'[run]{{ cm.extend ({{{c["parent"]}}}) }}')
            decl += [f'[run]{{ cm.addProperty ({{{p}}}) }}' for p in props]
            decl += [f'[run]{{ cm.addMethod ({{{m}}}) }}' for m, _ in methods]
            decl += [f'[run]{{ cm.addStatic ({{{s}}}) }}' for s, _ in c['statics']]
            out.append(block(f'${c["name"]}:class', decl))
            out += [f'${c["name"]}.{s} {raw}' for s, raw in c['statics']]
            out += [block(f'${c["name"]}.{m}', lines) for m, lines in methods]
            out.append('')
        for name, lines in user_rules + self.rules:
            out.append(block(f'${name}', lines))
        out.append('')
        mainlines = ['[run]{ var {cm} = new ClassMaker }']
        mainlines += [f'[run]{{ cm.createClass ({{{c}}}) }}' for c in self.instantiated]
        out.append(block('$main', mainlines + main_code))
        out.append('')
        out.append('[run]{ $main }')
        return '\n'.join(out) + '\n'


if __name__ == '__main__':
    prog = parse(open(sys.argv[1]).read())
    sys.stdout.write(Gen().generate(prog, open(sys.argv[2]).read()))
