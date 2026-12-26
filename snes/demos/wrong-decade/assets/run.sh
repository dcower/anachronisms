#!/bin/sh
# usage: ./run.sh script.py [args]  (always via uv)
exec uv run -q --with numpy --with scipy --with pillow --with trimesh "$@"
