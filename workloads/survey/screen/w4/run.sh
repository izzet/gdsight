#!/usr/bin/env bash
# W4: load a 15 GB safetensors checkpoint (7B model) into GPU memory with fastsafetensors' defaults
cd "$(dirname "$0")" && exec ~/survey-venv/bin/python load_ckpt.py /mnt/nvme1/gdsight-survey/ckpt7b "$@"
