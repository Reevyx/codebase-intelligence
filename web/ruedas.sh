#!/bin/sh
# Compila a WebAssembly los analizadores de tree-sitter que Pyodide no trae (o trae en una versión antigua).
# Linux, con pyodide-build y el emsdk que pide `pyodide config get emscripten_version`. Resultado: web/wheels/.
# PyPI no incluye las cabeceras de algunas gramáticas: se toman de la misma versión etiquetada de su repositorio.
set -eu
out=$(cd "$(dirname "$0")" && pwd)/wheels
work=$(mktemp -d); cd "$work"
for p in tree-sitter==0.25.2 tree-sitter-javascript==0.25.0 tree-sitter-go==0.25.0 tree-sitter-java==0.23.5 tree-sitter-rust==0.24.2 \
  tree-sitter-gdscript==6.1.0 tree-sitter-lua==0.5.0 tree-sitter-typescript==0.23.2 tree-sitter-cpp==0.23.4 tree-sitter-c-sharp==0.25.1; do
  pip download -q --no-deps --no-binary :all: "$p" -d .
done
for t in *.tar.gz; do tar xzf "$t"; done
headers() { # carpeta, repositorio, etiqueta, destino
  mkdir -p "$1/$4/tree_sitter"
  for h in parser alloc array; do curl -fsSL "https://raw.githubusercontent.com/$2/$3/$4/tree_sitter/$h.h" -o "$1/$4/tree_sitter/$h.h"; done
}
headers tree_sitter_cpp-0.23.4 tree-sitter/tree-sitter-cpp v0.23.4 src
headers tree_sitter_java-0.23.5 tree-sitter/tree-sitter-java v0.23.5 src
headers tree_sitter_rust-0.24.2 tree-sitter/tree-sitter-rust v0.24.2 src
headers tree_sitter_gdscript-6.1.0 PrestonKnopp/tree-sitter-gdscript v6.1.0 src
ts=tree_sitter_typescript-0.23.2
for d in typescript tsx; do headers $ts tree-sitter/tree-sitter-typescript v0.23.2 $d/src; done
mkdir -p $ts/common
curl -fsSL https://raw.githubusercontent.com/tree-sitter/tree-sitter-typescript/v0.23.2/common/scanner.h -o $ts/common/scanner.h
# A estas dos les falta además su escáner; sin él la rueda se compila, pero no carga.
curl -fsSL https://raw.githubusercontent.com/tree-sitter/tree-sitter-c-sharp/v0.25.1/src/scanner.c -o tree_sitter_c_sharp-0.25.1/src/scanner.c
curl -fsSL https://raw.githubusercontent.com/tree-sitter-grammars/tree-sitter-lua/v0.5.0/src/scanner.c -o tree_sitter_lua-0.5.0/src/scanner.c
for d in */; do (cd "$d" && pyodide build -o "$out"); done
