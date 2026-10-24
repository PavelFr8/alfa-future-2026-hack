import hashlib
import json

import pandas as pd
from audit_config import audit_paths

BASE, OUT = audit_paths()
R = {}


def js(v):
    if isinstance(v, dict):
        return {str(k): js(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [js(x) for x in v]
    return v


def emit(k, v):
    v = js(v)
    R[k] = v
    print(k, json.dumps(v, ensure_ascii=False, default=str), flush=True)


def clean(s):
    return s.str.strip().replace({"": pd.NA, "nan": pd.NA, "NaN": pd.NA, "None": pd.NA})


def load(name):
    p = BASE / name
    d = pd.read_csv(p, sep=";", dtype="string", keep_default_na=False)
    emit(
        name + "_file",
        {
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            "rows": len(d),
            "cols": list(d.columns),
            "blank_or_na": {c: int(clean(d[c]).isna().sum()) for c in d},
            "trim_changes": {
                c: int(d[c].ne(d[c].str.strip()).sum())
                for c in d
                if d[c].ne(d[c].str.strip()).any()
            },
        },
    )
    return d


D = load("df_Uid_data_hack.csv")
L = load("df_Fid_Uid_link_hack.csv")
P = load("df_Uid_payment_hack.csv")
Dc = D.apply(clean)
Lc = L.apply(clean)
Pc = P.apply(clean)
emit(
    "company_low_cardinality",
    {
        c: {str(k): int(v) for k, v in Dc[c].value_counts(dropna=False).items()}
        for c in Dc
        if Dc[c].nunique() < 25
    },
)
dups = D[D.duplicated("SYNTHETIC_U", keep=False)]
dups.to_csv(OUT / "company_duplicate_rows.csv", index=False)
emit(
    "company_duplicates",
    {
        "rows_in_repeated_ids": len(dups),
        "extra_id_rows": int(D.duplicated("SYNTHETIC_U").sum()),
        "exact_extra": int(D.duplicated().sum()),
        "conflicts": {
            k: [c for c in D if g[c].nunique(dropna=False) > 1]
            for k, g in dups.groupby("SYNTHETIC_U")
        },
    },
)
emit(
    "okved",
    {
        "invalid_format": int(
            (~Dc.MAINOKVED_CODE.str.fullmatch(r"\d{2}(?:\.\d{1,2}){0,2}", na=False)).sum()
        ),
        "codes": Dc.MAINOKVED_CODE.nunique(),
        "names": Dc.MAINOKVED_NAME.nunique(),
        "codes_multinames": Dc.groupby("MAINOKVED_CODE")
        .MAINOKVED_NAME.nunique()
        .loc[lambda s: s > 1]
        .to_dict(),
    },
)
flags = [c for c in Dc if c.startswith("CL_PRODUCT_")] + [
    "NEGATIVEMARK",
    "FTS_FLAG",
    "FACTORING_MARK",
]
emit("flag_values", {c: Dc[c].value_counts(dropna=False).to_dict() for c in flags})
emit("fts_cross", pd.crosstab(Dc.FTS_FLAG, Dc.FTS_COUNTRY_NAME.notna(), dropna=False).to_dict())
emit("countries", Dc.FTS_COUNTRY_NAME.value_counts(dropna=False).head(20).to_dict())
rev = pd.to_numeric(Dc.REVENUE_COMPANY, errors="coerce")
emit(
    "revenue",
    {
        "invalid": int(rev.isna().sum()),
        "zero": int(rev.eq(0).sum()),
        "negative": int(rev.lt(0).sum()),
        "quantiles": rev.quantile([0, 0.25, 0.5, 0.75, 0.9, 0.99, 1]).to_dict(),
        "rows_nominal_gt_15bn": int(rev.gt(15e9).sum()),
    },
)
workers = {"Менее 15": 0, "16-100": 1, "101-250": 2, "Более 251": 3}
fns = Dc.AMOUNT_WORKERS_FNS_GRADATION.map(workers)
sp = Dc.AMOUNT_WORKERS_SPARK_GRADATION.map(workers)
emit(
    "employees",
    {
        "fns": Dc.AMOUNT_WORKERS_FNS_GRADATION.value_counts(dropna=False).to_dict(),
        "spark": Dc.AMOUNT_WORKERS_SPARK_GRADATION.value_counts(dropna=False).to_dict(),
        "both": int((fns.notna() & sp.notna()).sum()),
        "disagree": int((fns.notna() & sp.notna() & fns.ne(sp)).sum()),
        "difference_ge2": int((fns - sp).abs().ge(2).sum()),
    },
)
# Only strictly identical duplicate rows are collapsed here for exploratory profile joins;
# conflicting IDs are excluded from profile enrichment, not arbitrarily selected.
conflict_ids = [k for k, g in dups.groupby("SYNTHETIC_U") if len(g.drop_duplicates()) > 1]
C = Dc.drop_duplicates().loc[lambda x: ~x.SYNTHETIC_U.isin(conflict_ids)].set_index("SYNTHETIC_U")
emit("profile_reference", {"unambiguous_company_ids": len(C), "conflicting_ids": conflict_ids})
known_ids = set(Dc.SYNTHETIC_U.dropna())
unamb = set(C.index)
emit(
    "groups",
    {
        "distinct": Dc.GROUP_ID.nunique(),
        "largest_raw": Dc.GROUP_ID.value_counts().head(15).to_dict(),
        "suspicious_tokens": Dc.GROUP_ID.value_counts()
        .loc[lambda s: s.index.isin(["0", "0.0", "-1", "-1.0", "None", "nan", "UNKNOWN"])]
        .to_dict(),
    },
)
G = C.groupby("GROUP_ID").agg(
    members=("GROUP_ID", "size"),
    sectors=("MAINOKVED_CODE", "nunique"),
    regions=("REGION", "nunique"),
)
emit(
    "group_sizes_unambiguous",
    {
        "groups": len(G),
        "singletons": int(G.members.eq(1).sum()),
        "multi": int(G.members.gt(1).sum()),
        "member_quantiles": G.members.quantile([0, 0.5, 0.9, 0.99, 1]).to_dict(),
        "multi_region": int(G.regions.gt(1).sum()),
    },
)
emit(
    "geography",
    {
        "cities": Dc.CITY.nunique(),
        "regions": Dc.REGION.nunique(),
        "regions_top": Dc.REGION.value_counts().head(15).to_dict(),
        "city_top": Dc.CITY.value_counts().head(15).to_dict(),
        "same_city_multiple_regions": Dc.groupby("CITY")
        .REGION.nunique()
        .loc[lambda s: s > 1]
        .head(20)
        .to_dict(),
    },
)
# Person links
ld = L[L.duplicated(["SYNTHETIC_F", "SYNTHETIC_U"], keep=False)]
ld.to_csv(OUT / "person_duplicate_links.csv", index=False)
lf = Lc.groupby("SYNTHETIC_F").agg(
    companies=("SYNTHETIC_U", "nunique"),
    cities=("CITY_NAME", "nunique"),
    regions=("RC_NAME", "nunique"),
)
emit(
    "person_links",
    {
        "rows": len(L),
        "people": Lc.SYNTHETIC_F.nunique(),
        "companies": Lc.SYNTHETIC_U.nunique(),
        "exact_extra": int(L.duplicated().sum()),
        "pair_extra": int(L.duplicated(["SYNTHETIC_F", "SYNTHETIC_U"]).sum()),
        "rows_unknown_company": int((~Lc.SYNTHETIC_U.isin(known_ids)).sum()),
        "people_multi_company": int(lf.companies.gt(1).sum()),
        "max_companies_person": int(lf.companies.max()),
        "people_multiple_cities": int(lf.cities.gt(1).sum()),
        "people_multiple_regions": int(lf.regions.gt(1).sum()),
        "region_values": Lc.RC_NAME.value_counts(dropna=False).to_dict(),
    },
)
# Exact integer monetary values if all fractions are zero, keep evidence of validity.
for col in ["PAY_AMT", "PAY_CNT"]:
    v = pd.to_numeric(Pc[col], errors="coerce")
    emit(
        col,
        {
            "invalid": int(v.isna().sum()),
            "negative": int(v.lt(0).sum()),
            "zero": int(v.eq(0).sum()),
            "noninteger": int((v.notna() & v.mod(1).ne(0)).sum()),
            "quantiles": v.quantile([0, 0.5, 0.9, 0.99, 0.999, 1]).to_dict(),
        },
    )
    if v.notna().all() and v.mod(1).eq(0).all():
        P[col] = v.astype("int64")
    else:
        P[col] = v
amt = P.PAY_AMT
cnt = P.PAY_CNT
pairdup = P[P.duplicated(["PAYER", "BENEFICIARY"], keep=False)]
pairdup.to_csv(OUT / "payment_repeated_pairs.csv", index=False)
selfmask = P.PAYER.eq(P.BENEFICIARY)
a = P.PAYER.isin(known_ids)
b = P.BENEFICIARY.isin(known_ids)
emit(
    "payment_quality",
    {
        "rows": len(P),
        "unique_pairs": len(P.drop_duplicates(["PAYER", "BENEFICIARY"])),
        "exact_extra": int(P.duplicated().sum()),
        "pair_extra": int(P.duplicated(["PAYER", "BENEFICIARY"]).sum()),
        "zero_amt_positive_cnt": int((amt.eq(0) & cnt.gt(0)).sum()),
        "positive_amt_zero_cnt": int((amt.gt(0) & cnt.eq(0)).sum()),
        "total_amt": int(amt.sum()),
        "total_cnt": int(cnt.sum()),
        "self_rows": int(selfmask.sum()),
        "self_amt": int(amt[selfmask].sum()),
        "self_cnt": int(cnt[selfmask].sum()),
        "both_known_rows": int((a & b).sum()),
        "only_payer_known_rows": int((a & ~b).sum()),
        "only_benef_known_rows": int((~a & b).sum()),
        "neither_known_rows": int((~a & ~b).sum()),
        "either_unknown_amt": int(amt[~(a & b)].sum()),
        "neither_known_amt": int(amt[~a & ~b].sum()),
        "all_endpoint_ids": len(set(P.PAYER) | set(P.BENEFICIARY)),
        "unknown_endpoint_ids": len((set(P.PAYER) | set(P.BENEFICIARY)) - known_ids),
    },
)
emit(
    "payment_repeat_details",
    {
        "pairs": [
            {
                "payer": x,
                "beneficiary": y,
                "rows": len(g),
                "distinct_rows": len(g.drop_duplicates()),
                "amounts": g.PAY_AMT.tolist(),
                "counts": g.PAY_CNT.tolist(),
            }
            for (x, y), g in pairdup.groupby(["PAYER", "BENEFICIARY"])
        ]
    },
)
# Explicit base: all rows, excluding self transfers only. No guessed duplicate removal.
Q = P.loc[~selfmask].copy()
Q["payer_group"] = Q.PAYER.map(C.GROUP_ID)
Q["benef_group"] = Q.BENEFICIARY.map(C.GROUP_ID)
kg = Q.payer_group.notna() & Q.benef_group.notna()
intra = kg & Q.payer_group.eq(Q.benef_group)
emit(
    "intragroup",
    {
        "nonself_rows": len(Q),
        "both_group_known_rows": int(kg.sum()),
        "intragroup_rows": int(intra.sum()),
        "intragroup_amt": int(Q.loc[intra, "PAY_AMT"].sum()),
        "between_known_groups_rows": int((kg & ~intra).sum()),
        "between_known_groups_amt": int(Q.loc[kg & ~intra, "PAY_AMT"].sum()),
        "unknown_group_amt": int(Q.loc[~kg, "PAY_AMT"].sum()),
    },
)
# Company aggregation, preserve all nonself raw observations; ID grouping gives edge sums.
E = Q.groupby(["PAYER", "BENEFICIARY"], as_index=False).agg(
    PAY_AMT=("PAY_AMT", "sum"), PAY_CNT=("PAY_CNT", "sum")
)
features = pd.DataFrame(index=C.index)
for direction, owner, cp in [("out", "PAYER", "BENEFICIARY"), ("in", "BENEFICIARY", "PAYER")]:
    E["cp_known"] = E[cp].isin(unamb)
    E["known_amt"] = E.PAY_AMT.where(E.cp_known, 0)
    Z = E.groupby(owner).agg(
        total=("PAY_AMT", "sum"),
        payment_count=("PAY_CNT", "sum"),
        counterparties=(cp, "nunique"),
        known_amount=("known_amt", "sum"),
        top1=("PAY_AMT", "max"),
    )
    E["share"] = E.PAY_AMT / E[owner].map(Z.total)
    E["share_sq"] = E["share"] ** 2
    Z["hhi"] = E.groupby(owner).share_sq.sum(min_count=1)
    Z["top3"] = (
        E.sort_values("PAY_AMT", ascending=False)
        .groupby(owner)
        .head(3)
        .groupby(owner)
        .PAY_AMT.sum()
        / Z.total
    )
    Z["top1_share"] = Z.top1 / Z.total
    Z["profile_coverage"] = Z.known_amount / Z.total
    Z = Z.rename(columns=lambda x, direction=direction: direction + "_" + x)
    features = features.join(Z)
features["observed_activity"] = features.in_total.notna() | features.out_total.notna()
features.to_csv(OUT / "company_features_exploratory.csv")
emit(
    "company_payment_features",
    {
        "profiles": len(features),
        "no_nonself_activity": int((~features.observed_activity).sum()),
        "incoming_active": int(features.in_total.gt(0).sum()),
        "outgoing_active": int(features.out_total.gt(0).sum()),
        "incoming_top1_gt50pct": int((features.in_top1_share > 0.5).sum()),
        "outgoing_top1_gt50pct": int((features.out_top1_share > 0.5).sum()),
        "incoming_coverage_median": float(features.in_profile_coverage.median()),
        "outgoing_coverage_median": float(features.out_profile_coverage.median()),
        "in_top1_median": float(features.in_top1_share.median()),
        "out_top1_median": float(features.out_top1_share.median()),
    },
)
# Amount concentration across rows, not estimated market shares.
emit(
    "amount_concentration",
    {
        "top1pct_rows_share": float(amt.nlargest(max(1, int(len(P) * 0.01))).sum() / amt.sum()),
        "top1_row_share": float(amt.max() / amt.sum()),
    },
)
(OUT / "audit_summary.json").write_text(
    json.dumps(R, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
)
print("DONE", flush=True)
