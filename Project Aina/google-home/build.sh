#!/bin/sh
# Packs wall.js and the Matter toolkit into one file for the Pi. Run "npm install" first.
cd "$(dirname "$0")" && npx --no-install esbuild wall.js --bundle --platform=node --format=esm --target=node22 --minify-whitespace --minify-syntax --keep-names --legal-comments=none \
  --alias:bun:sqlite=./none.js --conditions=import --outfile=google-home.mjs --banner:js='import{createRequire as __cr}from"node:module";const require=__cr(import.meta.url);'
