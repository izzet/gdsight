#!/usr/bin/env bash
# W2: a retrieval-style loader reading model shards and embedding rows into GPU memory with KvikIO
cd "$(dirname "$0")" && exec ~/survey-venv/bin/python loader.py --threads 8 "$@"
