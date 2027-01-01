#!/bin/sh
# Запуск игры «НЕБЕСНЫЙ ШТУРМ» на Linux.
# При первом запуске создаёт окружение .venv-linux и ставит библиотеки.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv-linux/bin/python ]; then
    python3 -m venv .venv-linux && .venv-linux/bin/pip install -r requirements.txt || exit 1
fi
exec .venv-linux/bin/python main.py
