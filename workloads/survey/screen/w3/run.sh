#!/usr/bin/env bash
# W3: store then load 64 x 14 MiB GPU buffers through cuFile's stream API, as a KV-cache tier does
cd "$(dirname "$0")" && exec ~/vllm-venv/bin/python stream_io.py --flags 0x7 "$@"
