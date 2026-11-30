"""Entrypoint para o runtime Python do Vercel.

O Vercel procura o objeto WSGI `app` em arquivos dentro de /api. Aqui apenas
reaproveitamos a aplicação Flask definida em app.py (na raiz do projeto).
"""
import os
import sys

# Garante que o diretório raiz (onde está app.py) esteja no path.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app  # noqa: E402  (exposto para o Vercel)
