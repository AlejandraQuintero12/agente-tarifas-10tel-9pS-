#!/usr/bin/env python3
"""Aplica OPEN/CLOSE a la base de consulta y registra el historico.
Por defecto corre en modo REVISION (no modifica nada). Con --aplicar actualiza la base."""
import argparse, os, re, unicodedata, csv, datetime as dt, shutil
import pandas as pd
import pyarrow as pa, pyarrow.parquet as pq, pyarrow.dataset as ds, pyarrow.compute as pc
HERE=os.path.dirname(os.path.abspath(__file__))
BASE=os.path.join(HERE,"base_consulta.parquet"); IDX=os.path.join(HERE,"destinos_index.csv")
HIST=os.path.join(HERE,"historico_tarifas.csv")
SYN={"MOVIL":"MOBILE","MOVILES":"MOBILE","MOB":"MOBILE","CELLULAR":"MOBILE","CELL":"MOBILE","CEL":"MOBILE",
     "M":"MOBILE","RM":"MOBILE","FIJO":"FIXED","FIJA":"FIXED","FIX":"FIXED","PROPER":"FIXED"}
def norm(s):
    s=unicodedata.normalize("NFKD",str(s)).encode("ascii","ignore").decode().upper()
    s=s.replace("AT&T","ATT"); s=re.sub(r"[^A-Z0-9]+"," ",s); return re.sub(r"\s+"," ",s).strip()
def canon(s): return " ".join(sorted(SYN.get(t,t) for t in norm(s).split()))
def numf(x):
    try: return float(str(x).replace(",",".")) if str(x).strip() else None
    except: return None
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--close",required=True); ap.add_argument("--open",required=True)
    ap.add_argument("--tag",default=""); ap.add_argument("--aplicar",action="store_true")
    a=ap.parse_args()
    cl=pd.read_csv(a.close,dtype=str,keep_default_na=False)
    op=pd.read_csv(a.open,dtype=str,keep_default_na=False)
    keys=["Vendor","Prefix","Routing plan"]
    vendors=sorted(set(cl["Vendor"])|set(op["Vendor"]))
    idx={}
    with open(IDX,encoding="utf-8") as fh:
        for r in csv.DictReader(fh): idx[r["destino_id"]]=r["destino_nombre"]
    # ---- HISTORICO: pareo CLOSE(rate viejo) vs OPEN(rate nuevo)
    c=cl.rename(columns={"Rate (vendor's currency)":"rate_ant","Billing scheme":"billing_ant"})[keys+["rate_ant","billing_ant"]]
    o=op.rename(columns={"Rate (vendor's currency)":"rate_new","Billing scheme":"billing_new","Valid from":"fecha_efectiva"})[keys+["Description","rate_new","billing_new","fecha_efectiva"]]
    h=o.merge(c,on=keys,how="outer")
    h["rate_ant_n"]=h["rate_ant"].map(numf); h["rate_new_n"]=h["rate_new"].map(numf)
    h["variacion"]=h.apply(lambda r:(r.rate_new_n-r.rate_ant_n) if r.rate_new_n is not None and r.rate_ant_n is not None else None,axis=1)
    h["pct"]=h.apply(lambda r:(r.variacion/r.rate_ant_n) if r.variacion is not None and r.rate_ant_n else None,axis=1)
    def tipo(r):
        if r.rate_ant_n is None: return "NUEVO"
        if r.rate_new_n is None: return "CERRADO"
        if r.variacion is None: return "SIN_PRECIO"
        return "AUMENTO" if r.variacion>0 else ("BAJA" if r.variacion<0 else "IGUAL")
    h["tipo"]=h.apply(tipo,axis=1)
    h["destino"]=h["Description"]; h["fecha_registro"]=dt.date.today().isoformat(); h["tag"]=a.tag
    hist=h[["fecha_registro","fecha_efectiva","Vendor","Routing plan","Prefix","destino","rate_ant","rate_new","billing_ant","billing_new","variacion","pct","tipo","tag"]]
    hist=hist.rename(columns={"Vendor":"vendor","Routing plan":"routing_plan","Prefix":"prefix"})
    # ---- base subset del/los vendor(es)
    sub=ds.dataset(BASE).to_table(filter=pc.field("vendor").isin(vendors)).to_pandas()
    sub["_k"]=list(zip(sub["vendor"],sub["prefix"],sub["routing_plan"]))
    ckeys=set(zip(cl["Vendor"],cl["Prefix"],cl["Routing plan"]))
    match=sub["_k"].isin(ckeys)
    print("=== REVISION (no se modifica nada) ===" if not a.aplicar else "=== APLICANDO ===")
    print("Vendors afectados:",vendors)
    print(f"Filas CLOSE: {len(cl)} | OPEN: {len(op)}")
    print(f"Filas del vendor en la base: {len(sub)}")
    print(f"  - se CERRARIAN (match CLOSE): {int(match.sum())}")
    print(f"  - claves CLOSE no encontradas en la base: {len(ckeys)-sub.loc[match,'_k'].nunique()}")
    print(f"  - base del vendor tras aplicar: {len(sub)-int(match.sum())+len(op)} (quita {int(match.sum())}, agrega {len(op)})")
    print("\nHistorico a registrar:",len(hist),"filas |",dict(hist["tipo"].value_counts()))
    print("Top 5 subidas:")
    print(hist[hist.tipo=="AUMENTO"].assign(pct=lambda d:(d.pct*100).round(1)).nlargest(5,"variacion")[["destino","prefix","rate_ant","rate_new","pct"]].to_string(index=False))
    print("Top 5 bajas:")
    print(hist[hist.tipo=="BAJA"].assign(pct=lambda d:(d.pct*100).round(1)).nsmallest(5,"variacion")[["destino","prefix","rate_ant","rate_new","pct"]].to_string(index=False))
    if not a.aplicar:
        print("\n(Para aplicar de verdad: agrega --aplicar)")
        return
    # ---- APLICAR: backup, reescribir base en streaming (quitar CLOSE del vendor, agregar OPEN)
    shutil.copy(BASE, BASE.replace(".parquet", f"_backup_{dt.date.today():%Y%m%d}.parquet"))
    # mapear OPEN a esquema base
    mon=sub.groupby("vendor")["moneda"].agg(lambda s:s.mode().iat[0] if len(s) else "").to_dict()
    rows=[]
    for r in op.itertuples(index=False):
        d=getattr(r,"Description"); cid=canon(d)
        rows.append({"vendor":r.Vendor,"prefix":r.Prefix,"desc_raw":d,"destino_id":cid,
            "destino_nombre":idx.get(cid,d),"routing_plan":getattr(r,"_3") if False else r[2],
            "priority":r[4],"rate_vendor":r[7],"rate_vendor_num":numf(r[7]),"moneda":mon.get(r.Vendor,""),
            "rate_usd_num":None,"billing":r[8],"rp_name":"","rp_param":"","lim_since":"","lim_seg":"",
            "traf_seg":"","period":"","valid_from":r[13],"valid_till":r[14]})
    newrows=pd.DataFrame(rows)
    schema=ds.dataset(BASE).schema
    tmp=BASE+".tmp"; w=pq.ParquetWriter(tmp,schema,compression="snappy")
    for batch in ds.dataset(BASE).to_batches(batch_size=200000):
        df=batch.to_pandas(); df["_k"]=list(zip(df["vendor"],df["prefix"],df["routing_plan"]))
        df=df[~((df["vendor"].isin(vendors))&(df["_k"].isin(ckeys)))].drop(columns="_k")
        w.write_table(pa.Table.from_pandas(df,schema=schema,preserve_index=False))
    w.write_table(pa.Table.from_pandas(newrows[[f.name for f in schema]],schema=schema,preserve_index=False))
    w.close(); os.replace(tmp,BASE)
    if os.path.exists(HIST):
        prev=pd.read_csv(HIST,dtype=str,keep_default_na=False)
        hist=pd.concat([prev,hist],ignore_index=True)
    hist.to_csv(HIST,index=False)
    print(f"\nBASE actualizada (backup guardado). Historico -> {HIST} (+{len(hist)} filas)")
if __name__=="__main__": main()
