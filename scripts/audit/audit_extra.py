import json

import pandas as pd
from audit_config import audit_paths

BASE, OUT = audit_paths()
D = pd.read_csv(BASE / "df_Uid_data_hack.csv", sep=";", dtype="string")
L = pd.read_csv(BASE / "df_Fid_Uid_link_hack.csv", sep=";", dtype="string")
P = pd.read_csv(
    BASE / "df_Uid_payment_hack.csv", sep=";", dtype={"PAYER": "string", "BENEFICIARY": "string"}
)
R = {}


def put(k, v):
    R[k] = v
    print(k, json.dumps(v, ensure_ascii=False, default=str))


put(
    "semantic_unknowns",
    {
        name: {
            c: df[c]
            .value_counts()
            .loc[
                lambda s: s.index.astype(str).str.contains(
                    "не определ|неизвест|отсутств|нет дан|unknown|null", case=False, regex=True
                )
            ]
            .to_dict()
            for c in df.select_dtypes(include=["string"])
            if df[c]
            .astype("string")
            .str.contains(
                "не определ|неизвест|отсутств|нет дан|unknown|null",
                case=False,
                regex=True,
                na=False,
            )
            .any()
        }
        for name, df in [("company", D), ("link", L)]
    },
)
put("moscow_regions", D.loc[D.CITY.eq("г. Москва"), "REGION"].value_counts().to_dict())
put("spb_regions", D.loc[D.CITY.eq("г. Санкт-Петербург"), "REGION"].value_counts().to_dict())
put("fts_country_variants", D.FTS_COUNTRY_NAME.value_counts().head(30).to_dict())
put(
    "okved_same_name_codes",
    {
        name: sorted(g.MAINOKVED_CODE.unique().tolist())
        for name, g in D.groupby("MAINOKVED_NAME")
        if g.MAINOKVED_CODE.nunique() > 1
    },
)
known = set(D.SYNTHETIC_U)
bad = "U_428697"
incident = P.PAYER.eq(bad) | P.BENEFICIARY.eq(bad)
selfm = P.PAYER.eq(P.BENEFICIARY)
put(
    "conflict_id_impact",
    {
        "payment_rows": int(incident.sum()),
        "payment_amount": int(P.loc[incident, "PAY_AMT"].sum()),
        "self_rows": int((incident & selfm).sum()),
        "link_rows": int(L.SYNTHETIC_U.eq(bad).sum()),
        "distinct_groups": D.loc[D.SYNTHETIC_U.eq(bad), "GROUP_ID"].nunique(),
        "profile_revenue_sum": float(
            pd.to_numeric(D.loc[D.SYNTHETIC_U.eq(bad), "REVENUE_COMPANY"]).sum()
        ),
        "join_extra_rows": int(incident.sum() * 11),
    },
)
Q = P.loc[~selfm]
U = Q.PAYER.isin(known) & Q.BENEFICIARY.isin(known)
put(
    "amount_shares",
    {
        "self_amount_pct": float(100 * P.loc[selfm, "PAY_AMT"].sum() / P.PAY_AMT.sum()),
        "self_row_pct": float(100 * selfm.mean()),
        "unknown_either_row_pct": float(
            100 * (~(P.PAYER.isin(known) & P.BENEFICIARY.isin(known))).mean()
        ),
        "unknown_either_nonself_amount_pct": float(
            100 * Q.loc[~U, "PAY_AMT"].sum() / Q.PAY_AMT.sum()
        ),
        "nonself_top1pct_rows_amount_pct": float(
            100 * Q.PAY_AMT.nlargest(int(len(Q) * 0.01)).sum() / Q.PAY_AMT.sum()
        ),
        "amount_multiple1000_pct": float(100 * P.PAY_AMT.mod(1000).eq(0).mean()),
    },
)
# Individual bases explicit; conflicting profile never used.
C = D.loc[~D.SYNTHETIC_U.eq(bad)].copy()
C["rev"] = pd.to_numeric(C.REVENUE_COMPANY)
put(
    "company_distinct_stats",
    {
        "companies": len(C),
        "large_nominal_count": int(C.rev.gt(15e9).sum()),
        "large_nominal_pct": float(100 * C.rev.gt(15e9).mean()),
        "revenue_median": float(C.rev.median()),
        "fns_under15_pct": float(100 * C.AMOUNT_WORKERS_FNS_GRADATION.eq("Менее 15").mean()),
        "clients": C.CL_TYPE.value_counts().to_dict(),
    },
)
features = pd.read_csv(OUT / "company_features_exploratory.csv").set_index("SYNTHETIC_U")
cc = C.set_index("SYNTHETIC_U").join(features)
put(
    "large_company_activity",
    {
        "large_profiles": int(cc.rev.gt(15e9).sum()),
        "large_no_activity": int((cc.rev.gt(15e9) & ~cc.observed_activity).sum()),
        "large_with_both_directions": int(
            (cc.rev.gt(15e9) & cc.in_total.gt(0) & cc.out_total.gt(0)).sum()
        ),
    },
)
# Prepare auditable examples of inconsistent records (no corrections).
D.loc[D.FTS_FLAG.eq("0.0") & D.FTS_COUNTRY_NAME.notna()].to_csv(
    OUT / "fts_country_without_flag.csv", index=False
)
D.loc[D.FTS_FLAG.eq("1.0") & D.FTS_COUNTRY_NAME.isna()].to_csv(
    OUT / "fts_flag_without_country.csv", index=False
)
# persons conflicting geography retains edge-specific assertions
pf = L.groupby("SYNTHETIC_F").agg(cities=("CITY_NAME", "nunique"), regions=("RC_NAME", "nunique"))
L.loc[L.SYNTHETIC_F.isin(pf.index[(pf.cities > 1) | (pf.regions > 1)])].to_csv(
    OUT / "person_geography_conflicts.csv", index=False
)
D.loc[D.CITY.eq("г. Москва") & ~D.REGION.eq("Москва")].to_csv(
    OUT / "moscow_region_mismatches.csv", index=False
)
put(
    "id_formats",
    {
        "company_bad": int((~D.SYNTHETIC_U.str.fullmatch(r"U_\d+")).sum()),
        "person_bad": int((~L.SYNTHETIC_F.str.fullmatch(r"F_\d+")).sum()),
        "link_company_bad": int((~L.SYNTHETIC_U.str.fullmatch(r"U_\d+")).sum()),
        "payer_bad": int((~P.PAYER.str.fullmatch(r"U_\d+")).sum()),
        "beneficiary_bad": int((~P.BENEFICIARY.str.fullmatch(r"U_\d+")).sum()),
    },
)
(OUT / "audit_extra.json").write_text(
    json.dumps(R, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
)
