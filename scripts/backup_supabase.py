"""Backup do banco (schema public) e do Storage do Supabase. Só lê: não altera nada no servidor.

Uso, na pasta agents-backend:
    python scripts/backup_supabase.py --simular      # só conta o que seria copiado
    python scripts/backup_supabase.py                # faz o backup
    python scripts/backup_supabase.py --destino D:/backups

Lê DATABASE_URL, SUPABASE_URL e SUPABASE_KEY do .env.
ATENÇÃO: o backup contém dados e fotos de crianças. Guarde em disco protegido, fora de
pastas sincronizadas e nunca no git. Colunas cifradas continuam cifradas: sem a
ENCRYPTION_KEY (guarde-a à parte) elas não podem ser lidas.
"""
import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import asyncpg
from dotenv import load_dotenv
from supabase import create_client

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


async def backup_banco(destino: Path, simular: bool) -> dict:
    url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(url, statement_cache_size=0)
    linhas = {}
    try:
        # transação única: todas as tabelas retratam o mesmo instante
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            tabelas = [r["tablename"] for r in await conn.fetch(
                "select tablename from pg_tables where schemaname='public' order by tablename")]
            colunas = await conn.fetch(
                "select table_name, column_name, data_type, udt_name, is_nullable, column_default "
                "from information_schema.columns where table_schema='public' order by table_name, ordinal_position")
            for t in tabelas:
                linhas[t] = await conn.fetchval(f'select count(*) from public."{t}"')
                if not simular:
                    await conn.copy_from_table(t, schema_name="public", output=str(destino / "banco" / f"{t}.csv"),
                                               format="csv", header=True)
                print(f"  {t}: {linhas[t]} linhas")
        if not simular:
            (destino / "estrutura_colunas.json").write_text(
                json.dumps([dict(c) for c in colunas], ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        await conn.close()
    return linhas


def listar(bucket, pasta=""):
    """Percorre o bucket; no Supabase, item sem 'id' é uma pasta."""
    inicio = 0
    while True:
        itens = bucket.list(pasta, {"limit": 1000, "offset": inicio, "sortBy": {"column": "name", "order": "asc"}})
        for item in itens:
            caminho = f"{pasta}/{item['name']}" if pasta else item["name"]
            if item.get("id") is None:
                yield from listar(bucket, caminho)
            else:
                yield caminho, (item.get("metadata") or {}).get("size", 0)
        if len(itens) < 1000:
            return
        inicio += 1000


def backup_storage(destino: Path, simular: bool) -> tuple[dict, list]:
    client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    nomes = [b.name for b in client.storage.list_buckets()]
    # a chave anônima não lista buckets: usa o configurado no .env
    nomes = nomes or [os.environ["SUPABASE_BUCKET"]]
    resumo, falhas = {}, []
    for nome in nomes:
        bucket = client.storage.from_(nome)
        arquivos = list(listar(bucket))
        resumo[nome] = {"arquivos": len(arquivos), "mb": round(sum(s for _, s in arquivos) / 1e6, 1)}
        print(f"  bucket {nome}: {resumo[nome]['arquivos']} arquivos, {resumo[nome]['mb']} MB")
        if simular:
            continue
        raiz = (destino / "storage" / nome).resolve()
        for i, (chave, _) in enumerate(arquivos, 1):
            alvo = (raiz / chave).resolve()
            try:
                if not alvo.is_relative_to(raiz):
                    raise ValueError("caminho fora da pasta do backup")
                alvo.parent.mkdir(parents=True, exist_ok=True)
                alvo.write_bytes(bucket.download(chave))
            except Exception as e:  # segue com os demais e informa no fim
                falhas.append({"bucket": nome, "arquivo": chave, "erro": str(e)})
            if i % 50 == 0 or i == len(arquivos):
                print(f"    {i}/{len(arquivos)}")
    return resumo, falhas


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--destino", default=str(Path.home() / "Backups_SmartPEI"))
    ap.add_argument("--simular", action="store_true")
    args = ap.parse_args()

    destino = Path(args.destino) / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if not args.simular:
        (destino / "banco").mkdir(parents=True)

    print("Banco de dados:")
    linhas = await backup_banco(destino, args.simular)
    print("Storage:")
    storage, falhas = backup_storage(destino, args.simular)

    print(f"\nTotal: {len(linhas)} tabelas, {sum(linhas.values())} linhas, "
          f"{sum(b['arquivos'] for b in storage.values())} arquivos, {len(falhas)} falhas.")
    if args.simular:
        print("Simulação: nada foi gravado.")
        return
    (destino / "resumo.json").write_text(json.dumps(
        {"linhas": linhas, "storage": storage, "falhas": falhas}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Backup salvo em {destino}")
    if falhas:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
