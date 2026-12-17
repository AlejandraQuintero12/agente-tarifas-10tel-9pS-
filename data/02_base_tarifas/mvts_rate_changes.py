#!/usr/bin/env python3
"""
Compara el price list (PL) de un proveedor contra el dial peer de MVTS y genera:
  1) <TAG>_RESUMEN_CAMBIOS_<fecha>.xlsx  -> resumen y detalle de cambios
  2) <TAG>_CLOSE_<fecha>.csv              -> filas MVTS que se cierran (Valid till = fecha efectiva)
  3) <TAG>_OPEN_<fecha>.csv               -> filas MVTS que se abren (Valid from = fecha efectiva, till 01/01/2099)

Uso:
  python3 -I mvts_rate_changes.py --pl PL.xlsx --dialpeer dial_peer.csv --kb "Base de conocimiento.xlsx" \
      [--provider "NOMBRE VENDOR MVTS"] [--format FORMAT_X] [--mode auto|full|partial] \
      [--delete-date mm/dd/yyyy] [--tag TIS-EUR] [--outdir DIR] [--today yyyy-mm-dd]
"""
import argparse, csv, datetime as dt, io, os, re, sys, unicodedata
from collections import Counter, defaultdict

import pandas as pd

# ----------------------------------------------------------------- constantes
OUT_COLS = ["Enabled", "Vendor", "Routing plan", "TS actions", "Priority (descending)", "Prefix",
            "Description", "Rate (vendor's currency)", "Billing scheme", "Retain billing scheme",
            "Equipment", "Equipment group", "Payables account", "Valid from", "Valid till",
            "Price mark-up control type", "Hard price mark-up limit (%)",
            "Statistics control starts after (calls)", "Min DST number length", "Max DST number length",
            "LRN", "Internal priority (descending)", "Schedule priority (descending)",
            "Time of day - Off", "Day of week - On"]
RATE_TOL = 1e-6
DELETE_WORDS = ("delet", "remov", "close", "closed", "eliminad", "elimina", "baja", "discontinu",
                "withdraw", "terminat", "block")
NEW_WORDS = ("new", "added", "add", "nuevo", "alta")
KEEP_MVTS_BILLING_GROUPS = {"FORMAT_F8", "FORMAT_F6"}
DEFAULT_PLAN = "Default Routing plan"
PROTECTED_PLANS = {"routing test"}
PLANS = {}
AREA_PLANS = {}
ALERTS = []

DATE_FORMATS = {
    "FORMAT_F2": ["%Y-%m-%d"], "FORMAT_F3": ["%d/%m/%y", "%d/%m/%Y"],
    "FORMAT_F4": ["%d-%b-%y", "%d-%b-%Y"], "FORMAT_F5": ["%m/%d/%Y", "%m/%d/%y"],
    "FORMAT_F8": ["%Y-%m-%d"], "FORMAT_F9": ["%d.%m.%y", "%d.%m.%Y"],
    "FORMAT_F11": ["%Y-%m-%d"], "FORMAT_F12": ["%d/%m/%Y", "%d/%m/%y"],
}
FALLBACK_DATE_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%y",
                         "%d-%b-%Y", "%d.%m.%Y", "%d.%m.%y", "%Y/%m/%d", "%d/%m/%Y"]


def norm(s):
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def clean_str(s):
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def fmt_rate(x):
    if x is None or pd.isna(x):
        return ""
    s = f"{float(x):.6f}".rstrip("0").rstrip(".")
    return s if s else "0"


def num(x):
    try:
        return None if x is None or pd.isna(x) else float(x)
    except (TypeError, ValueError):
        return None


def fmt_date(d):
    return d.strftime("%m/%d/%Y") if d else ""


def load_kb(path):
    xl = pd.ExcelFile(path)
    def sheet(name):
        for s in xl.sheet_names:
            if norm(s).startswith(norm(name)):
                return pd.read_excel(xl, s, dtype=object)
        return pd.DataFrame()
    kb = {
        "providers": sheet("Providers"),
        "special": sheet("Special Processing Rules"),
        "formats": sheet("Provisional F"),
        "aliases": sheet("Field Aliases"),
        "rules": sheet("MVTS_RULES"),
    }
    return kb


def kb_provider(kb, vendor):
    p = kb["providers"]
    if p.empty:
        return None
    m = p[p["Provider"].map(norm) == norm(vendor)]
    if m.empty:
        m = p[p["Provider"].map(norm).map(lambda x: x and (x in norm(vendor) or norm(vendor) in x))]
    return None if m.empty else m.iloc[0].to_dict()


def kb_format(kb, fmt_id):
    f = kb["formats"]
    m = f[f["Provider Format ID"].map(norm) == norm(fmt_id)]
    return None if m.empty else m.iloc[0].to_dict()


def kb_aliases(kb, group):
    a = kb["aliases"]
    out = defaultdict(list)
    if a.empty:
        return out
    for _, r in a.iterrows():
        if norm(r.get("Format ID")) in (norm(group), norm(group).replace("format_f", "format_")) \
                and r.get("standard field") and r.get("Source Alias"):
            out[str(r["standard field"]).strip().lower()].append(norm(r["Source Alias"]))
    return out


def kb_rule(kb, name, default):
    r = kb["rules"]
    if r.empty:
        return default
    m = r[r["Rule"].map(norm) == norm(name)]
    return default if m.empty else m.iloc[0]["Value"]


def read_raw_tables(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".txt"):
        raw = open(path, "rb").read()
        for enc in ("utf-8-sig", "latin-1"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(txt[:20000], delimiters=",;\t|")
            sep = dialect.delimiter
        except csv.Error:
            sep = ","
        df = pd.read_csv(io.StringIO(txt), sep=sep, header=None, dtype=str, keep_default_na=False)
        return [("csv", df)]
    xl = pd.ExcelFile(path)
    return [(s, pd.read_excel(xl, s, header=None, dtype=object)) for s in xl.sheet_names]


def locate_header(tables, wanted_prefix, wanted_rate, hint_row=None):
    for sname, df in tables:
        rows = range(min(len(df), 60))
        order = list(rows)
        if hint_row is not None and 0 <= hint_row - 1 < len(df):
            order = [hint_row - 1] + [r for r in order if r != hint_row - 1]
        for r in order:
            vals = [norm(v) for v in df.iloc[r].tolist()]
            if any(v in wanted_prefix for v in vals) and any(v in wanted_rate for v in vals):
                return sname, df, r
    return None


def build_pl(path, fmt_row, group, aliases, special_rules, warnings):
    tables = read_raw_tables(path)
    def cands(field, kb_col):
        c = []
        if fmt_row and kb_col and fmt_row.get(kb_col) and not pd.isna(fmt_row.get(kb_col)):
            c.append(norm(fmt_row[kb_col]))
        c += aliases.get(field, [])
        return c
    want = {
        "prefix": cands("prefix", "Prefix Column") + ["code", "codes", "dial code", "dial codes", "prefix", "dialcode"],
        "rate": cands("rate", "Rate Column") + ["rate", "new rate", "price"],
        "billing": cands("billing", "Billing Column"),
        "effective_date": cands("effective_date", "Date Column") + ["effective date", "effectivedate"],
        "area": cands("area", "Destination name") + ["destination", "destination name"],
        "status": cands("status", "Status name") + ["status", "change", "changes"],
    }
    hint = None
    if fmt_row and fmt_row.get("Header Row") and not pd.isna(fmt_row.get("Header Row")):
        try:
            hint = int(fmt_row["Header Row"])
        except (TypeError, ValueError):
            hint = None
    loc = locate_header(tables, set(want["prefix"]), set(want["rate"]), hint)
    if not loc:
        sys.exit("ERROR: no se encontro la fila de encabezados del PL (columnas de prefijo y tarifa).")
    sname, raw, hr = loc
    headers = [clean_str(h) for h in raw.iloc[hr].tolist()]
    nheaders = [norm(h) for h in headers]
    body = raw.iloc[hr + 1:].reset_index(drop=True)
    body.columns = range(len(headers))

    def find(field):
        for c in want[field]:
            if c in nheaders:
                return nheaders.index(c)
        return None
    idx = {f: find(f) for f in want}
    bill2 = None
    if idx["billing"] is None:
        first = [i for i, h in enumerate(nheaders) if "first" in h or "initial" in h or "minimum" in h]
        nxt = [i for i, h in enumerate(nheaders) if ("additional" in h or "next" in h or "increment" in h) and i not in first]
        if first and nxt:
            bill2 = (first[0], nxt[0])
    info = {"sheet": sname, "header_row": hr + 1,
            "columns": {f: (headers[i] if i is not None else None) for f, i in idx.items()}}
    if bill2:
        info["columns"]["billing"] = f"{headers[bill2[0]]} + {headers[bill2[1]]}"
    for f in ("prefix", "rate"):
        if idx[f] is None:
            sys.exit(f"ERROR: no se encontro la columna '{f}' en el PL.")
    for f in ("effective_date", "area"):
        if idx[f] is None:
            warnings.append(("PL", f"No se encontro la columna {f} en el PL"))

    for rule in special_rules:
        if rule["type"] == "ORIGIN_SET_FILTER":
            col = norm(rule["params"].get("column", "Origin Set"))
            if col in nheaders:
                ci = nheaders.index(col)
                before = len(body)
                body = body[body[ci].map(lambda v: clean_str(v) == "")]
                warnings.append(("Regla especial", f"ORIGIN_SET_FILTER: se descartaron {before - len(body)} filas con '{rule['params'].get('column')}' no vacio"))

    rows = []
    bad_codes = 0
    for _, r in body.iterrows():
        code_cell = r[idx["prefix"]]
        if code_cell is None or (isinstance(code_cell, float) and pd.isna(code_cell)) or clean_str(code_cell) == "":
            continue
        if isinstance(code_cell, float) and code_cell.is_integer():
            code_cell = str(int(code_cell))
        parts = re.split(r"[,;\n\r/\s]+", str(code_cell).strip())
        codes = []
        for p in parts:
            p = p.strip().strip("'\"")
            if not p:
                continue
            if re.fullmatch(r"\d+\.0", p):
                p = p[:-2]
            if p.isdigit():
                codes.append(p)
            else:
                bad_codes += 1
        if not codes:
            continue
        rate = parse_rate(r[idx["rate"]])
        if bill2:
            billing = parse_billing(f"{r[bill2[0]]}/{r[bill2[1]]}", group)
        else:
            billing = parse_billing(r[idx["billing"]], group) if idx["billing"] is not None else None
        eff = parse_date(r[idx["effective_date"]], group) if idx["effective_date"] is not None else None
        area = clean_str(r[idx["area"]]) if idx["area"] is not None else ""
        status = clean_str(r[idx["status"]]) if idx["status"] is not None else ""
        for c in codes:
            rows.append({"prefix": c, "area": area, "rate": rate, "billing": billing,
                         "eff": eff, "status": status})
    if bad_codes:
        warnings.append(("PL", f"{bad_codes} valores de codigo no numericos fueron ignorados (revisar rangos o textos)"))
    pl = pd.DataFrame(rows)
    if pl.empty:
        sys.exit("ERROR: el PL no tiene filas con codigo.")
    dups = pl[pl.duplicated("prefix", keep=False)]
    if not dups.empty:
        conflict = dups.groupby("prefix").agg(n=("rate", "nunique")).query("n>1")
        pl = pl.sort_values("eff", na_position="first").drop_duplicates("prefix", keep="last")
        warnings.append(("PL", f"{dups.prefix.nunique()} prefijos repetidos en el PL ({len(conflict)} con tarifas distintas); se tomo la fila con fecha efectiva mas reciente"))
    bad_rate = pl["rate"].isna().sum()
    if bad_rate:
        warnings.append(("PL", f"{bad_rate} prefijos con tarifa no numerica en el PL (se excluyen de la comparacion de precio)"))
    bad_date = pl["eff"].isna().sum()
    if bad_date:
        warnings.append(("PL", f"{bad_date} prefijos sin fecha efectiva legible"))
    return pl.reset_index(drop=True), info


def parse_rate(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d,.\-]", "", str(v))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_billing(v, group):
    if group in KEEP_MVTS_BILLING_GROUPS:
        return None
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    nums = re.findall(r"\d+", str(v))
    if not nums:
        return None
    nums = [str(int(n)) for n in nums]
    if len(nums) == 1:
        return f"0/{nums[0]}/{nums[0]}"
    if len(nums) == 2:
        return f"0/{nums[0]}/{nums[1]}"
    if group == "FORMAT_F9":
        return f"0/{nums[0]}/{nums[1]}"
    return "/".join(nums[:3])


def parse_date(v, group):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        return pd.Timestamp(v).date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, (int, float)) and 20000 < float(v) < 80000:
        return (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v))).date()
    s = clean_str(v)
    if not s:
        return None
    s = s.split(" ")[0] if re.match(r"\d{4}-\d{2}-\d{2} ", s) else s
    for f in DATE_FORMATS.get(group, []) + FALLBACK_DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            continue
    try:
        return pd.to_datetime(s).date()
    except Exception:
        return None


def read_dialpeer(path, provider, warnings):
    dp = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    vendors = dp["Vendor"].unique().tolist()
    if provider:
        dp = dp[dp["Vendor"].map(norm) == norm(provider)]
        if dp.empty:
            sys.exit(f"ERROR: el dial peer no contiene el vendor '{provider}'. Vendors: {vendors}")
    elif len(vendors) > 1:
        sys.exit(f"ERROR: el dial peer tiene varios vendors {vendors}; indique --provider.")
    else:
        provider = vendors[0]
    dp = dp.copy()
    dp["Prefix"] = dp["Prefix"].str.strip()
    dp["_rp"] = dp["Routing plan"].map(clean_str)
    test = dp["_rp"].map(norm).isin(PROTECTED_PLANS)
    if test.any():
        warnings.append(("Routing plan", f"Routing Test excluido: {test.sum()} filas ({', '.join(sorted(dp.loc[test, 'Prefix'].unique())[:20])}); nunca se cierran ni se abren"))
        dp = dp[~test].copy()
    dp["_from"] = pd.to_datetime(dp["Valid from"], errors="coerce")
    dp["_till"] = pd.to_datetime(dp["Valid till"], errors="coerce")
    dp["_rate"] = dp["Rate (vendor's currency)"].map(parse_rate)
    dp["_isdef"] = (dp["_rp"].map(norm) == norm(DEFAULT_PLAN)).astype(int)
    dp = dp.sort_values(["Prefix", "_rp", "_from"])
    same = dp.duplicated(["Prefix", "_rp"], keep=False)
    if same.any():
        warnings.append(("MVTS", f"{dp.loc[same, 'Prefix'].nunique()} prefijos con varias filas en el mismo routing plan; se compara contra la de Valid from mas reciente"))
    per_plan = dp.drop_duplicates(["Prefix", "_rp"], keep="last")
    PLANS.clear()
    for pref, g in per_plan.groupby("Prefix", sort=False):
        PLANS[pref] = [r for _, r in g.sort_values("_isdef", ascending=False).iterrows()]
    AREA_PLANS.clear()
    for _, r in per_plan.iterrows():
        AREA_PLANS.setdefault(norm(r["Description"]), {}).setdefault(r["_rp"], r)
    multi_rp = sum(1 for v in PLANS.values() if len(v) > 1)
    if multi_rp:
        warnings.append(("Routing plan", f"{multi_rp} prefijos estan en mas de un routing plan; se comparan contra Default (o el mas reciente) y los cambios se aplican en cada plan donde la fila difiera del PL"))
    cur = per_plan.sort_values(["Prefix", "_isdef", "_from"]).drop_duplicates("Prefix", keep="last").copy()
    disabled = (cur["Enabled"] != "1").sum()
    if disabled:
        warnings.append(("MVTS", f"{disabled} prefijos con Enabled distinto de 1 en el dial peer"))
    return cur.set_index("Prefix", drop=False), provider


def classify_status(s):
    n = norm(s)
    if any(w in n for w in DELETE_WORDS):
        return "DELETE"
    if any(n.startswith(w) or f" {w}" in n for w in NEW_WORDS):
        return "NEW"
    return n


def compare(pl, dp, mode, delete_date, today, warnings):
    pl = pl.copy()
    pl["_st"] = pl["status"].map(classify_status)
    pl_del = pl[pl["_st"] == "DELETE"]
    pl_act = pl[pl["_st"] != "DELETE"]
    mvts_prefixes = set(dp.index)
    coverage = len(mvts_prefixes & set(pl.prefix)) / max(len(mvts_prefixes), 1)
    if mode == "auto":
        mode = "full" if coverage >= 0.8 else "partial"
    area_n = lambda a: norm(a)
    mvts_areas = set(dp["Description"].map(area_n))
    pl_areas = set(pl_act["area"].map(area_n))

    if delete_date is None:
        fut = [d for d in pl["eff"].dropna() if d >= today]
        delete_date = Counter(fut).most_common(1)[0][0] if fut else today
        if mode == "full" and len(mvts_prefixes - set(pl.prefix)):
            warnings.append(("Supuesto", f"Fecha de cierre para prefijos eliminados sin fecha en el PL: {fmt_date(delete_date)} (fecha efectiva mas frecuente del PL; cambie con --delete-date)"))

    area_bill = dp.groupby(dp["Description"].map(area_n))["Billing scheme"].agg(lambda s: s.mode().iat[0]).to_dict()
    vendor_bill = dp["Billing scheme"].mode().iat[0] if len(dp) else "0/1/1"

    recs = {p: r for p, r in zip(dp.index, dp.to_dict("records"))}
    changes = []
    case_only = 0
    rate_issue = []
    unchanged = 0
    already = 0
    for r in pl_act.itertuples(index=False):
        eff = r.eff or today
        if r.prefix in mvts_prefixes:
            for m in PLANS.get(r.prefix, [recs[r.prefix]]):
                rp, rm = num(r.rate), num(m["_rate"])
                d_rate = rp is not None and rm is not None and abs(rp - rm) > RATE_TOL
                d_bill = r.billing is not None and r.billing != m["Billing scheme"].strip()
                d_area = bool(r.area) and area_n(r.area) != area_n(m["Description"])
                if d_rate or d_bill or d_area:
                    break
            if rp is None or rm is None:
                rate_issue.append(r.prefix)
            if not d_area and r.area and clean_str(r.area) != clean_str(m["Description"]):
                case_only += 1
            if not (d_rate or d_bill or d_area):
                unchanged += 1
                continue
            mfrom = m["_from"].date() if not pd.isna(m["_from"]) else None
            if mfrom and eff <= mfrom:
                if mfrom == eff and not d_rate and not d_bill and not d_area:
                    already += 1
                    continue
                if eff < mfrom:
                    warnings.append(("Fecha", f"Prefijo {r.prefix}: fecha efectiva del PL {fmt_date(eff)} anterior al Valid from en MVTS {fmt_date(mfrom)}; se uso {fmt_date(max(today, mfrom))}"))
                    eff = max(today, mfrom)
            tipos = []
            if d_bill: tipos.append("1-Billing")
            if d_rate: tipos.append("2-Precio")
            if d_area: tipos.append("3-Codigo")
            sub = []
            if d_bill: sub.append("Cambio de billing")
            if d_rate: sub.append("Aumento" if rp > rm else "Disminucion")
            if d_area: sub.append("Cambio de nombre de area")
            changes.append(dict(cat=" + ".join(tipos), sub=" + ".join(sub), prefix=r.prefix,
                                area_mvts=m["Description"], area_pl=r.area or m["Description"],
                                rate_mvts=rm, rate_pl=rp if rp is not None else rm,
                                bill_mvts=m["Billing scheme"], bill_pl=r.billing or m["Billing scheme"],
                                from_mvts=mfrom, eff=eff, status=r.status, action="CLOSE + OPEN"))
        else:
            existing = area_n(r.area) in mvts_areas
            bill = r.billing or area_bill.get(area_n(r.area), vendor_bill)
            changes.append(dict(cat="3-Codigo" if existing else "4-Destino",
                                sub="Nuevo prefijo en destino existente" if existing else "Nuevo destino",
                                prefix=r.prefix, area_mvts="", area_pl=r.area, rate_mvts=None,
                                rate_pl=num(r.rate), bill_mvts="", bill_pl=bill, from_mvts=None, eff=eff,
                                status=r.status, action="OPEN"))
    to_delete = {}
    for r in pl_del.itertuples(index=False):
        if r.prefix in mvts_prefixes:
            to_delete[r.prefix] = (r.eff or delete_date, r.status)
    not_in_pl = sorted(mvts_prefixes - set(pl.prefix))
    if mode == "full":
        for p in not_in_pl:
            to_delete.setdefault(p, (delete_date, "No incluido en el PL"))
    mvts_by_area = Counter(dp["Description"].map(area_n))
    del_by_area = Counter(area_n(recs[p]["Description"]) for p in to_delete)
    for p, (eff, st) in to_delete.items():
        m = recs[p]
        mfrom = m["_from"].date() if not pd.isna(m["_from"]) else None
        if mfrom and eff < mfrom:
            warnings.append(("Fecha", f"Prefijo {p}: fecha de cierre {fmt_date(eff)} anterior al Valid from en MVTS {fmt_date(mfrom)}; se uso {fmt_date(max(today, mfrom))}"))
            eff = max(today, mfrom)
        a_ = area_n(m["Description"])
        still = a_ in pl_areas or del_by_area[a_] < mvts_by_area[a_]
        changes.append(dict(cat="3-Codigo" if still else "4-Destino",
                            sub="Prefijo eliminado de destino existente" if still else "Destino eliminado",
                            prefix=p, area_mvts=m["Description"], area_pl="", rate_mvts=num(m["_rate"]),
                            rate_pl=None, bill_mvts=m["Billing scheme"], bill_pl="",
                            from_mvts=m["_from"].date() if not pd.isna(m["_from"]) else None,
                            eff=eff, status=st, action="CLOSE"))
    if rate_issue:
        warnings.append(("Tarifa", f"{len(rate_issue)} prefijos sin tarifa numerica en PL o MVTS; no se comparo precio. Ej: {', '.join(rate_issue[:10])}"))
    new_no_rate = [c["prefix"] for c in changes if c["action"] == "OPEN" and c["rate_pl"] is None]
    if new_no_rate:
        warnings.append(("Tarifa", f"{len(new_no_rate)} prefijos nuevos sin tarifa en el PL (quedan con tarifa vacia en OPEN). Ej: {', '.join(new_no_rate[:10])}"))
    if case_only:
        warnings.append(("Area", f"{case_only} prefijos difieren solo en mayusculas/espacios del nombre de area; no se tratan como cambio"))
    past = sum(1 for c in changes if c["eff"] and c["eff"] < today)
    if past:
        warnings.append(("Fecha", f"{past} cambios con fecha efectiva anterior a hoy ({fmt_date(today)}): revisar antes de cargar"))
    stats = dict(mode=mode, coverage=coverage, unchanged=unchanged, already=already,
                 not_in_pl=not_in_pl, delete_date=delete_date)
    return pd.DataFrame(changes), stats


def mvts_row(template, prefix, desc, rate_str, billing, vfrom, vtill, vendor, defaults):
    row = {c: "" for c in OUT_COLS}
    if template is not None:
        for c in OUT_COLS:
            if c in template.index:
                row[c] = template[c]
    else:
        row.update(defaults)
    row.update({"Vendor": vendor, "Prefix": prefix, "Description": desc,
                "Rate (vendor's currency)": rate_str, "Billing scheme": billing,
                "Valid from": vfrom, "Valid till": vtill})
    return row


def write_csv(rows, path):
    df = pd.DataFrame(rows, columns=OUT_COLS)
    df.to_csv(path, index=False, lineterminator="\r\n", encoding="utf-8")
    return df


def build_outputs(changes, dp, vendor, kb, outdir, tag, stamp):
    till_default = kb_rule(kb, "DEFAULT_VALID_TILL", dt.datetime(2099, 1, 1))
    till_default = fmt_date(pd.Timestamp(till_default).date())
    defaults = {c: (dp[c].mode().iat[0] if c in dp.columns and len(dp) else "") for c in OUT_COLS}
    defaults["Routing plan"] = DEFAULT_PLAN
    defaults["TS actions"] = defaults.get("TS actions") or kb_rule(kb, "DEFAULT_TS_ACTION", "skip this route")
    area_tpl = {norm(r["Description"]): r for _, r in
                dp.assign(_k=dp["Description"].map(norm)).drop_duplicates("_k").iterrows()}
    close_rows, open_rows, alerts, plan_col = [], [], [], []
    def differs(r, c):
        rr = num(r["_rate"]); rp = num(c.rate_pl)
        return ((rr is None) != (rp is None) or (rr is not None and abs(rr - rp) > RATE_TOL)
                or clean_str(r["Billing scheme"]) != clean_str(c.bill_pl)
                or norm(r["Description"]) != norm(c.area_pl))
    for c in changes.itertuples(index=False):
        if c.prefix in PLANS:
            rows = PLANS[c.prefix]
            if c.action == "CLOSE + OPEN":
                rows = [r for r in rows if differs(r, c)] or rows[:1]
            targets = [(r, r) for r in rows]
        else:
            tpls = AREA_PLANS.get(norm(c.area_pl), {})
            targets = [(None, t) for t in tpls.values()] or [(None, area_tpl.get(norm(c.area_pl)))]
        plans_used = []
        for old, tpl in targets:
            rp_name = clean_str(tpl["Routing plan"]) if tpl is not None else defaults["Routing plan"]
            plans_used.append(rp_name)
            eff_d = c.eff
            if old is not None and not pd.isna(old["_from"]) and eff_d < old["_from"].date():
                eff_d = old["_from"].date()
            eff = fmt_date(eff_d)
            if "CLOSE" in c.action and old is not None:
                close_rows.append(mvts_row(old, c.prefix, old["Description"], fmt_rate(old["_rate"]),
                                           old["Billing scheme"], fmt_date(old["_from"].date() if not pd.isna(old["_from"]) else None),
                                           eff, vendor, defaults))
            if "OPEN" in c.action:
                open_rows.append(mvts_row(tpl, c.prefix, c.area_pl, fmt_rate(c.rate_pl), c.bill_pl,
                                          eff, till_default, vendor, defaults))
            if norm(rp_name) != norm(DEFAULT_PLAN):
                alerts.append([rp_name, c.cat, c.sub, c.prefix, c.area_mvts or "", c.area_pl or "",
                               num(old["_rate"]) if old is not None else None, c.rate_pl,
                               old["Billing scheme"] if old is not None else "", c.bill_pl or "",
                               eff_d, c.action, old.get("Priority (descending)", "") if old is not None else
                               (tpl.get("Priority (descending)", "") if tpl is not None else "")])
        plan_col.append(" | ".join(dict.fromkeys(plans_used)))
    changes["plans"] = plan_col
    ALERTS[:] = alerts
    close_path = os.path.join(outdir, f"{tag}_CLOSE_{stamp}.csv")
    open_path = os.path.join(outdir, f"{tag}_OPEN_{stamp}.csv")
    write_csv(close_rows, close_path)
    write_csv(open_rows, open_path)
    return close_path, open_path, len(close_rows), len(open_rows)


def write_summary(path, changes, stats, meta, warnings, pl, dp):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    H = PatternFill("solid", fgColor="1F3864"); HF = Font(bold=True, color="FFFFFF")
    T = Font(bold=True, size=14, color="1F3864"); B = Font(bold=True)
    fills = {"1": "FFF2CC", "2": "DDEBF7", "3": "E2EFDA", "4": "FCE4D6"}

    def table(ws, start_row, headers, rows, widths=None, color_col=None):
        for j, h in enumerate(headers, 1):
            c = ws.cell(start_row, j, h); c.fill = H; c.font = HF
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for i, row in enumerate(rows, start_row + 1):
            for j, v in enumerate(row, 1):
                ws.cell(i, j, v)
            if color_col is not None and row[color_col]:
                f = fills.get(str(row[color_col])[0])
                if f:
                    ws.cell(i, color_col + 1).fill = PatternFill("solid", fgColor=f)
        if rows:
            ws.auto_filter.ref = f"A{start_row}:{get_column_letter(len(headers))}{start_row + len(rows)}"
        for j, w in enumerate(widths or [], 1):
            ws.column_dimensions[get_column_letter(j)].width = w

    ws = wb.active; ws.title = "Resumen"
    ws["A1"] = f"Resumen de cambios - {meta['vendor']}"; ws["A1"].font = T
    info = [("Proveedor (MVTS)", meta["vendor"]), ("Formato KB", f"{meta['format']} -> {meta['group']}"),
            ("Archivo PL", meta["pl_file"]), ("Hoja / fila encabezado", f"{meta['pl_info']['sheet']} / {meta['pl_info']['header_row']}"),
            ("Columnas usadas", ", ".join(f"{k}={v}" for k, v in meta["pl_info"]["columns"].items())),
            ("Archivo dial peer", meta["dp_file"]), ("Fecha de ejecucion", fmt_date(meta["today"])),
            ("Modo de comparacion", "PL completo (A-Z): lo que no viene se cierra" if stats["mode"] == "full"
             else "PL parcial: solo se cierran prefijos marcados como eliminados"),
            ("Cobertura PL sobre MVTS", f"{stats['coverage']:.1%}"),
            ("Prefijos en PL", len(pl)), ("Prefijos en MVTS", len(dp)),
            ("Prefijos sin cambio", stats["unchanged"]), ("Prefijos ya cargados con el cambio", stats["already"]),
            ("Filas CLOSE", meta["n_close"]), ("Filas OPEN", meta["n_open"]),
            ("Filas en routing plans != Default (ALERTA)", len(ALERTS))]
    for i, (k, v) in enumerate(info, 3):
        ws.cell(i, 1, k).font = B; ws.cell(i, 2, v)
    r0 = len(info) + 5
    ws.cell(r0 - 1, 1, "Cambios por tipo").font = T
    order = ["1-Billing", "2-Precio", "3-Codigo", "4-Destino"]
    rows = []
    if not changes.empty:
        expl = changes.assign(_cat=changes["cat"].str.split(r" \+ "), _sub=changes["sub"].str.split(r" \+ "))
        pairs = Counter()
        for cats, subs in zip(expl["_cat"], expl["_sub"]):
            for cat, sub in zip(cats, subs):
                pairs[(cat, sub)] += 1
        for (cat, sub), n in sorted(pairs.items(), key=lambda x: (order.index(x[0][0]) if x[0][0] in order else 9, x[0][1])):
            rows.append([cat, sub, n])
    table(ws, r0, ["Categoria", "Tipo de cambio", "Prefijos"], rows, [34, 70, 14], color_col=0)
    r1 = r0 + len(rows) + 3
    ws.cell(r1 - 1, 1, "Fechas efectivas").font = T
    frows = []
    if not changes.empty:
        g = changes.groupby(["eff", "action"]).size().reset_index(name="n").sort_values("eff")
        frows = [[fmt_date(e), a, n] for e, a, n in g.itertuples(index=False)]
    table(ws, r1, ["Fecha efectiva", "Accion", "Prefijos"], frows)
    ws.column_dimensions["B"].width = 70

    cols = ["Categoria", "Tipo de cambio", "Prefijo", "Area MVTS", "Area proveedor", "Tarifa MVTS",
            "Tarifa proveedor", "Variacion", "Variacion %", "Billing MVTS", "Billing proveedor",
            "Valid from MVTS", "Fecha efectiva", "Status proveedor", "Accion", "Routing plan"]
    def detail_rows(df):
        out = []
        for c in df.sort_values(["cat", "area_pl", "prefix"]).itertuples(index=False):
            var = (c.rate_pl - c.rate_mvts) if c.rate_pl is not None and c.rate_mvts is not None else None
            pct = (var / c.rate_mvts) if var is not None and c.rate_mvts else None
            out.append([c.cat, c.sub, c.prefix, c.area_mvts, c.area_pl, c.rate_mvts, c.rate_pl,
                        round(var, 6) if var is not None else None, pct, c.bill_mvts, c.bill_pl,
                        c.from_mvts, c.eff, c.status, c.action, c.plans])
        return out
    widths = [20, 40, 14, 32, 32, 12, 12, 11, 11, 12, 12, 13, 13, 16, 14, 34]
    def sheet(name, df):
        ws = wb.create_sheet(name)
        rows = detail_rows(df)
        table(ws, 1, cols, rows, widths, color_col=0)
        for i in range(2, len(rows) + 2):
            ws.cell(i, 9).number_format = "0.00%"
            for j in (6, 7, 8):
                ws.cell(i, j).number_format = "0.0000##"
            for j in (12, 13):
                ws.cell(i, j).number_format = "mm/dd/yyyy"
        ws.freeze_panes = "D2"
    sheet("Detalle_Cambios", changes)
    for key, name in (("1-", "1_Billing"), ("2-", "2_Precio"), ("3-", "3_Codigos"), ("4-", "4_Destinos")):
        sheet(name, changes[changes["cat"].str.contains(key, regex=False)] if not changes.empty else changes)

    ws = wb.create_sheet("Resumen_por_Destino")
    drows = []
    if not changes.empty:
        ch = changes.assign(area=changes["area_pl"].where(changes["area_pl"] != "", changes["area_mvts"]))
        for area, g in ch.groupby("area"):
            rm = g["rate_mvts"].dropna(); rp = g["rate_pl"].dropna()
            drows.append([area, len(g), ", ".join(sorted(set(s for x in g["sub"] for s in x.split(" + ")))),
                          rm.mean() if len(rm) else None, rp.mean() if len(rp) else None,
                          fmt_date(g["eff"].min()), (g["action"] != "CLOSE").sum(), g["action"].str.contains("CLOSE").sum()])
    table(ws, 1, ["Area", "Prefijos con cambio", "Tipos de cambio", "Tarifa MVTS (prom.)",
                  "Tarifa proveedor (prom.)", "Fecha efectiva", "Filas OPEN", "Filas CLOSE"], drows,
          [36, 12, 60, 14, 14, 13, 10, 10])
    ws.freeze_panes = "B2"

    if stats["mode"] == "partial" and stats["not_in_pl"]:
        ws = wb.create_sheet("No_incluidos_en_PL")
        nrows = [[p, dp.loc[p, "Description"], dp.loc[p, "_rate"], dp.loc[p, "Billing scheme"]] for p in stats["not_in_pl"]]
        table(ws, 1, ["Prefijo", "Area MVTS", "Tarifa MVTS", "Billing MVTS"], nrows, [14, 36, 12, 12])
    ws = wb.create_sheet("Alertas_Routing_Plan")
    ws.sheet_properties.tabColor = "C00000"
    ahead = ["Routing plan", "Categoria", "Tipo de cambio", "Prefijo", "Area MVTS", "Area proveedor",
             "Tarifa MVTS", "Tarifa proveedor", "Billing MVTS", "Billing proveedor", "Fecha efectiva", "Accion", "Priority"]
    arows = sorted(ALERTS, key=lambda r: (r[0], r[5] or r[4], r[3]))
    table(ws, 1, ahead, arows or [["Sin cambios fuera de Default Routing plan"] + [None] * 12],
          [28, 20, 40, 14, 32, 32, 12, 12, 12, 12, 13, 14, 16])
    for i in range(2, len(arows) + 2):
        ws.cell(i, 11).number_format = "mm/dd/yyyy"
        for j in (7, 8):
            ws.cell(i, j).number_format = "0.0000##"
    if arows:
        n_rp = Counter(r[0] for r in arows)
        warnings.append(("Routing plan", "ALERTA: cambios en routing plans distintos de Default (se cierran y abren en el mismo plan; revisar si llevan trafico): "
                         + ", ".join(f"{k}: {v} filas" for k, v in n_rp.items()) + ". Ver hoja Alertas_Routing_Plan"))
    ws = wb.create_sheet("Advertencias")
    detail = [[k, msg] for k, msg in warnings]
    table(ws, 1, ["Tipo", "Detalle"], detail or [["-", "Sin advertencias"]], [16, 120])
    wb.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pl", required=True); ap.add_argument("--dialpeer", required=True)
    ap.add_argument("--kb", required=True); ap.add_argument("--provider")
    ap.add_argument("--format", help="forzar Provider Format ID (FORMAT_A..Z)")
    ap.add_argument("--mode", default="auto", choices=["auto", "full", "partial"])
    ap.add_argument("--delete-date", help="mm/dd/yyyy para cierres sin fecha en el PL")
    ap.add_argument("--tag"); ap.add_argument("--outdir", default=".")
    ap.add_argument("--today", help="yyyy-mm-dd (por defecto hoy)")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    warnings = []
    kb = load_kb(a.kb)
    dp, vendor = read_dialpeer(a.dialpeer, a.provider, warnings)
    prov = kb_provider(kb, vendor)
    fmt_id = a.format or (prov or {}).get("Provider Format ID")
    if not fmt_id or pd.isna(fmt_id):
        sys.exit(f"ERROR: el proveedor '{vendor}' no tiene Provider Format ID en la base de conocimiento; use --format.")
    fmt_row = kb_format(kb, fmt_id)
    group = str(fmt_row.get("Format Group")).strip().upper() if fmt_row else ""
    aliases = kb_aliases(kb, group)
    special = []
    if not kb["special"].empty:
        for _, r in kb["special"].iterrows():
            if norm(r.get("Provider")) == norm(vendor) and norm(r.get("Active")) == "yes":
                params = {}
                for kv in str(r.get("Parameters") or "").split(";"):
                    if "=" in kv:
                        k, v = kv.split("=", 1); params[k.strip()] = v.strip().strip('"')
                special.append({"type": str(r["Rule Type"]).strip().upper(), "params": params})
    if group in KEEP_MVTS_BILLING_GROUPS:
        warnings.append(("Formato", f"{group}: el billing del proveedor no se compara; se conserva el de MVTS"))
    pl, pl_info = build_pl(a.pl, fmt_row, group, aliases, special, warnings)
    delete_date = dt.datetime.strptime(a.delete_date, "%m/%d/%Y").date() if a.delete_date else None
    changes, stats = compare(pl, dp, a.mode, delete_date, today, warnings)
    per = [w for w in warnings if w[0] == "Fecha" and w[1].startswith("Prefijo ")]
    if len(per) > 50:
        warnings = [w for w in warnings if w not in per] + [("Fecha", f"{len(per)} prefijos con fecha efectiva del PL anterior al Valid from de MVTS (se uso la fecha de hoy o el Valid from). Ejemplos: " + " | ".join(w[1] for w in per[:5]))]
    tag = a.tag or re.sub(r"[^A-Za-z0-9]+", "_", vendor).strip("_").upper()
    stamp = today.strftime("%Y%m%d")
    os.makedirs(a.outdir, exist_ok=True)
    cpath, opath, nc, no = build_outputs(changes, dp, vendor, kb, a.outdir, tag, stamp)
    spath = os.path.join(a.outdir, f"{tag}_RESUMEN_CAMBIOS_{stamp}.xlsx")
    meta = dict(vendor=vendor, format=fmt_id, group=group, pl_file=os.path.basename(a.pl),
                dp_file=os.path.basename(a.dialpeer), today=today, pl_info=pl_info, n_close=nc, n_open=no)
    write_summary(spath, changes, stats, meta, warnings, pl, dp)
    print(f"Vendor: {vendor} | Formato: {fmt_id} -> {group} | Modo: {stats['mode']} (cobertura {stats['coverage']:.1%})")
    print(f"PL: {len(pl)} prefijos | MVTS: {len(dp)} prefijos | sin cambio: {stats['unchanged']}")
    if not changes.empty:
        for (cat, sub), n in changes.groupby(["cat", "sub"]).size().items():
            print(f"  {cat:<22} {sub:<45} {n}")
    print(f"Filas en routing plans distintos de Default (alerta): {len(ALERTS)} {dict(Counter(x[0] for x in ALERTS))}")
    print(f"CLOSE: {nc} filas -> {cpath}")
    print(f"OPEN : {no} filas -> {opath}")
    print(f"RESUMEN -> {spath}")
    for k, w in warnings:
        print(f"  [{k}] {w}")


if __name__ == "__main__":
    main()
