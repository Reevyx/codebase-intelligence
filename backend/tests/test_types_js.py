"""Rutas de tipo en JavaScript y TypeScript: qué se sigue y, sobre todo, qué no se adivina."""

import pytest
from test_types import calls

MODEL = """
export class Command { go() {} }
export class Context {
  parent?: Context
  #hidden = new Command()
  list: Command[] = []
  byName = new Map<string, Command>()
  constructor(public command: Command, private readonly other = new Command()) {}
  get cmd() { return this.command }
  make() { return new Command() }
  self() { return this }
  async later() { return new Command() }
  maybe(): Command | Promise<Command> { return this.command }
  secret() { this.#hidden.go(); this.other.go() }
}
export interface Shape { command: Command; build(): Command; run: () => void }
export type Both = { extra: string } & Shape
export type Alias = Context
export const build = (): Command => new Command()
export const current = new Context(new Command())
export const tools = { build, db: new Command(), run() { this.db.go() } }
"""
IMPORT = "import { Command, Context, Shape, Both, Alias, build, current, tools } from './m'\n"


def go(analyze, tmp_path, body, name="a.ts"):
    found, _ = calls(analyze, tmp_path, {"m.ts": MODEL, name: IMPORT + body})
    return {src.removeprefix(f"sym:{name}::") for src, dst in found if dst == "sym:m.ts::Command.go" and name in src}


@pytest.mark.parametrize(
    "body",
    [
        "c: Context) { c.command.go() }",
        "c: Context) { c.parent?.parent!.command.go() }",
        "c: Context) { c.cmd.go() }",
        "c: Context) { c.make().go() }",
        "c: Context) { c.self().make().go() }",
        "c: Alias | null) { c?.command.go() }",
        "c: Shape) { c.build().go() }",
        "c: Both) { c.command.go() }",
        "{ command }: Shape) { command.go() }",
        "{ command: x }: { command: Command }) { x.go() }",
        "c: Context) { for (const x of c.list) { x.go() } }",
        "c: Context) { c.list.filter(Boolean).forEach((x, i) => x.go()) }",
        "c: Context) { c.list[0].go() }",
        "c: Context) { c.list.sort((a, b) => b.go()) }",
        "c: Context) { c.byName.get('x')?.go() }",
        "c: Context) { c.later().then((x) => x.go()) }",
        "x: unknown) { if (x instanceof Command) { x.go() } }",
        "x: unknown) { return x instanceof Command && x.go() }",
        "x: unknown) { (x as Command).go() }",
        "x: Readonly<Command>) { x.go() }",
        "x: ReturnType<typeof build>) { x.go() }",
        ") { const c = build(); c.go() }",
        ") { let c; c = build(); c.go() }",
        ") { const { command } = current; command.go() }",
        ") { current.command.go(); }",
        ") { tools.db.go() }",
        ") { tools.build().go() }",
        ") { { const c = 1 } { const c = build(); c.go() } }",
        "make: () => Command) { make().go() }",
    ],
)
def test_types_are_followed(analyze, tmp_path, body):
    assert go(analyze, tmp_path, f"export function f({body}") == {"f"}


@pytest.mark.parametrize(
    "body", ["(await c.later()).go()", "const x = await c.later(); x.go()", "(await c.maybe()).go()", "(await c.make()).go()"]
)
def test_awaited_results(analyze, tmp_path, body):
    assert go(analyze, tmp_path, f"export async function f(c: Context) {{ {body} }}") == {"f"}


@pytest.mark.parametrize(
    "body",
    [
        "build: any) { build().go() }",  # el parámetro tapa a la función importada
        "c: Context) { c.later().go() }",  # falta await
        "c: Context) { c.maybe().go() }",
        "c: any) { c.command.go() }",
        "c: Command | Other) { c.go() }",
        "x: number) { const c = x ? new Command() : new Other(); c.go() }",
        "x: number) { let c; c = new Command(); if (x) c = new Other(); c.go() }",
        "x: any) { if (x instanceof Command) { x = x.next; x.go() } }",
        "x: any) { if (x instanceof Command) { } else { x.go() } }",
        "xs: any) { for (const build of xs) { build().go() } }",
        "xs: any) { { const c = new Command() } const c = xs; c.go() }",
        "x: any) { if (x) { const build = x; return build().go() } }",
        "c: Context) { c.list.reduce((all, x) => all.go()) }",
        "c: Context) { c.list.map((x, i) => i.go()) }",
    ],
)
def test_unknown_types_are_not_guessed(analyze, tmp_path, body):
    assert go(analyze, tmp_path, f"class Other {{ go() {{}} }}\nexport function f({body}") == set()


def test_type_parameters_hide_repository_types(analyze, tmp_path):
    assert go(analyze, tmp_path, "export function f<Command>(x: Command) { x.go() }") == set()
    assert go(analyze, tmp_path, "export function f<T extends Command>(x: T) { x.go() }", "b.ts") == {"f"}


def test_overloads_must_agree(analyze, tmp_path):
    code = "function p(a: string): Command\nfunction p(a: number): string\nfunction p(a: any): any { return a }\nexport function f() { p(1).go() }"
    assert go(analyze, tmp_path, code) == set()


def test_members_seen_from_inside_and_through_object_literals(analyze, tmp_path):
    found, _ = calls(analyze, tmp_path, {"m.ts": MODEL, "a.ts": IMPORT + "export function f() { tools.build() }"})
    assert {("sym:m.ts::Context.secret", "sym:m.ts::Command.go"), ("sym:m.ts::tools.run", "sym:m.ts::Command.go")} <= found
    assert ("sym:a.ts::f", "sym:m.ts::build") in found


def test_plain_javascript_attributes(analyze, tmp_path):
    code = (
        "class Db { query() {} }\nclass Other { query() {} }\n"
        "class A { constructor() { this.db = new Db(); this.mixed = new Db() }\n"
        "  swap() { this.mixed = new Other() }\n  f() { this.db.query() }\n  g() { this.mixed.query() } }\n"
    )
    found, _ = calls(analyze, tmp_path, {"a.js": code})
    assert ("sym:a.js::A.f", "sym:a.js::Db.query") in found and not {e for e in found if e[0] == "sym:a.js::A.g"}


def test_language_and_framework_types_are_not_unresolved(analyze, tmp_path):
    code = (
        "import express from 'express'\nimport { expect } from 'vitest'\nconst app = express()\n"
        "app.get('/a', (req, res) => { res.json(req.query) })\napp.use((err, req, res, next) => { res.status(500) })\n"
        "export async function f(path: string, el: HTMLElement | null) {\n  path.trim().split('/').map((p) => p.toUpperCase())\n"
        "  const r = await fetch(path)\n  r.headers.get('x')\n  el?.querySelector('a')\n  expect(r.ok).not.toBe(1)\n  /x/.test(path)\n}\n"
        "class Bad extends Error { constructor() { super('x') } }\nfunction g(box) { box.open() }\n"
    )
    found, unresolved = calls(analyze, tmp_path, {"a.ts": code})
    assert {t for t, _ in unresolved} == {"box.open"}
    assert ("sym:a.ts::GET /a", "ext:npm:express") in found


def test_interface_methods_and_callbacks_stay_open(analyze, tmp_path):
    _, unresolved = calls(analyze, tmp_path, {"m.ts": MODEL, "a.ts": IMPORT + "export function f(c: Shape) { c.build(); c.run() }"})
    assert {t for t, _ in unresolved} == {"c.build", "c.run"} and all("interfaz" in r for _, r in unresolved)


def test_recursive_types_end(analyze, tmp_path):
    code = "const a = () => b()\nconst b = () => a()\ntype T = T\nexport function f(x: T) { let n = x; n = n.next; a().go(); n.go() }"
    assert go(analyze, tmp_path, code) == set()
    assert go(analyze, tmp_path, "export function f(x) { let a, b; a = b.p; b = a.q; a.go() }", "b.js") == set()
