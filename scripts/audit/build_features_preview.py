import json

import numpy as np
import pandas as pd
from audit_config import audit_paths

BASE, OUT = audit_paths()
D = pd.read_csv(BASE / "df_Uid_data_hack.csv", sep=";", dtype="string")
L = pd.read_csv(BASE / "df_Fid_Uid_link_hack.csv", sep=";", dtype="string")
P = pd.read_csv(
    BASE / "df_Uid_payment_hack.csv", sep=";", dtype={"PAYER": "string", "BENEFICIARY": "string"}
)
for c in ["PAY_AMT", "PAY_CNT"]:
    P[c] = P[c].astype("int64")
C = D.loc[~D.SYNTHETIC_U.eq("U_428697")].set_index("SYNTHETIC_U").copy()
F = pd.read_csv(OUT / "company_features_exploratory.csv").set_index("SYNTHETIC_U")
F = F.rename(
    columns={
        "in_top1_share": "in_top1_observed_id_share",
        "out_top1_share": "out_top1_observed_id_share",
        "in_top3": "in_top3_observed_id_share",
        "out_top3": "out_top3_observed_id_share",
        "in_hhi": "in_observed_id_hhi",
        "out_hhi": "out_observed_id_hhi",
    }
)
F["okved_2"] = C.MAINOKVED_CODE.str[:2]
F["okved_raw"] = C.MAINOKVED_CODE
F["region_raw"] = C.REGION
F["city_raw"] = C.CITY
F["client_type"] = C.CL_TYPE
F["company_age_band"] = C.COMPANY_AGE_YEARS_GRADATION
F["ownership_type_raw"] = C.OKFS_NAME
F["key_owner_mark_raw"] = pd.to_numeric(C.NEGATIVEMARK).astype("Int64")
F["currency"] = "RUB"
F["payment_period_start"] = "2026-01-01"
F["payment_period_end"] = pd.NA
F["revenue_raw"] = pd.to_numeric(C.REVENUE_COMPANY)
F["revenue_2025_amount"] = F.revenue_raw.mask(F.revenue_raw.eq(1000))
F["revenue_2025_missing"] = F.revenue_2025_amount.isna()
F["revenue_year"] = 2025
F["log1p_revenue_2025"] = np.log1p(F.revenue_2025_amount)
F["business_stage_raw"] = C.ECO_MARK_LABEL
F["business_stage_missing"] = C.ECO_MARK_LABEL.isna()
F["employee_fns_band"] = C.AMOUNT_WORKERS_FNS_GRADATION
F["employee_spark_band"] = C.AMOUNT_WORKERS_SPARK_GRADATION
F["spark_present"] = C.AMOUNT_WORKERS_SPARK_GRADATION.notna()
F["employee_source_conflict"] = (
    C.AMOUNT_WORKERS_FNS_GRADATION != C.AMOUNT_WORKERS_SPARK_GRADATION
).where(F.spark_present)
F["fts_flag"] = pd.to_numeric(C.FTS_FLAG).astype("Int64")
F["fts_country_known"] = C.FTS_COUNTRY_NAME.notna()
F["fts_country_without_flag"] = F.fts_flag.eq(0) & F.fts_country_known
F["fts_flag_without_country"] = F.fts_flag.eq(1) & ~F.fts_country_known
countries = (
    C.FTS_COUNTRY_NAME.dropna()
    .str.split(",")
    .apply(lambda x: sorted(set(v.strip() for v in x if v.strip())))
)
F["country_count_observed"] = countries.map(len).reindex(F.index).astype("Int64")
for c in [
    "CL_PRODUCT_RKO_MARK",
    "CL_PRODUCT_GAR_MARK",
    "CL_PRODUCT_LOA_MARK",
    "CL_PRODUCT_LEA_MARK",
    "CL_PRODUCT_DEP_MARK",
    "CL_PRODUCT_ZPP_MARK",
    "FACTORING_MARK",
]:
    F[c.lower()] = pd.to_numeric(C[c]).astype("Int64")
F["product_count"] = F[[c for c in F if c.startswith("cl_product_")] + ["factoring_mark"]].sum(
    axis=1
)
F["group_id"] = C.GROUP_ID
F["group_member_count_observed"] = C.GROUP_ID.map(C.GROUP_ID.value_counts())
selfmask = P.PAYER.eq(P.BENEFICIARY)
selfagg = (
    P[selfmask]
    .groupby("PAYER")
    .agg(self_payment_amount=("PAY_AMT", "sum"), self_payment_count=("PAY_CNT", "sum"))
)
F = F.join(selfagg)
# No rows means zero observed amount, not zero real-world activity.
for c in [
    "in_total",
    "out_total",
    "in_payment_count",
    "out_payment_count",
    "in_counterparties",
    "out_counterparties",
    "in_known_amount",
    "out_known_amount",
    "self_payment_amount",
    "self_payment_count",
]:
    F[c] = F[c].fillna(0).astype("int64")
for side in ["in", "out"]:
    F[side + "_avg_observed_payment_amount"] = F[side + "_total"] / F[
        side + "_payment_count"
    ].replace(0, np.nan)
    F[side + "_log1p_total"] = np.log1p(F[side + "_total"])
    F[side + "_no_observed_payments"] = F[side + "_payment_count"].eq(0)
F["observed_net_flow"] = F.in_total - F.out_total
Q = P[~selfmask].copy()
Q["payer_group"] = Q.PAYER.map(C.GROUP_ID)
Q["benef_group"] = Q.BENEFICIARY.map(C.GROUP_ID)
Q["class"] = "unclassified_group"
known = Q.payer_group.notna() & Q.benef_group.notna()
Q.loc[known & Q.payer_group.eq(Q.benef_group), "class"] = "intragroup"
Q.loc[known & Q.payer_group.ne(Q.benef_group), "class"] = "between_known_groups"
for side, owner, cp in [("in", "BENEFICIARY", "PAYER"), ("out", "PAYER", "BENEFICIARY")]:
    a = Q.assign(ambiguous=Q.PAY_AMT.where(Q[cp].eq("U_428697"), 0)).groupby(owner).ambiguous.sum()
    F[side + "_ambiguous_counterparty_amount"] = a.reindex(F.index).fillna(0).astype("int64")
    F[side + "_ambiguous_counterparty_share"] = F[side + "_ambiguous_counterparty_amount"] / F[
        side + "_total"
    ].replace(0, np.nan)
    F[side + "_concentration_usable"] = F[side + "_total"].gt(0) & F[
        side + "_ambiguous_counterparty_amount"
    ].eq(0)
    for typ in ["intragroup", "between_known_groups", "unclassified_group"]:
        vals = Q[Q["class"].eq(typ)].groupby(owner).PAY_AMT.sum()
        F[side + "_" + typ + "_amount"] = vals.reindex(F.index).fillna(0).astype("int64")
    # Sector exposures use ALL nonself amount denominator; missing profile remains its own bucket.
    Q["counterparty_okved2"] = Q[cp].map(C.MAINOKVED_CODE.str[:2]).fillna("__UNPROFILED__")
    ex = (
        Q.groupby([owner, "counterparty_okved2"], as_index=False)
        .PAY_AMT.sum()
        .rename(columns={owner: "company_id", "PAY_AMT": "observed_amount"})
    )
    ex["direction"] = side
    ex["share_of_observed_amount"] = ex.observed_amount / ex.company_id.map(F[side + "_total"])
    ex = ex[ex.company_id.isin(F.index)]
    ex.to_csv(OUT / ("company_sector_exposure_" + side + ".csv"), index=False)
linked = L.drop_duplicates(["SYNTHETIC_F", "SYNTHETIC_U"])
degrees = linked.groupby("SYNTHETIC_F").SYNTHETIC_U.nunique()
F["linked_people_count"] = (
    linked.groupby("SYNTHETIC_U").SYNTHETIC_F.nunique().reindex(F.index).fillna(0).astype("int64")
)
F["shared_people_count"] = (
    linked[linked.SYNTHETIC_F.map(degrees).gt(1)]
    .groupby("SYNTHETIC_U")
    .SYNTHETIC_F.nunique()
    .reindex(F.index)
    .fillna(0)
    .astype("int64")
)
F["audit_policy"] = "nonself_raw_rows_technical_profile_excluded_revenue1000_missing"
for side in ["in", "out"]:
    F[side + "_top1_share"] = F[side + "_top1_observed_id_share"].where(
        F[side + "_concentration_usable"]
    )
    F[side + "_top3_share"] = F[side + "_top3_observed_id_share"].where(
        F[side + "_concentration_usable"]
    )
    F[side + "_hhi"] = F[side + "_observed_id_hhi"].where(F[side + "_concentration_usable"])
GX = C.assign(rev=F.revenue_2025_amount, sector=C.MAINOKVED_CODE.str[:2])
G = GX.groupby("GROUP_ID").agg(
    member_count_observed=("GROUP_ID", "size"),
    member_revenue_sum_known_2025=("rev", lambda v: v.sum(min_count=1)),
    revenue_known_members=("rev", "count"),
    sector_count=("sector", "nunique"),
    region_count=("REGION", "nunique"),
)
G = G.reindex(pd.Index(D.GROUP_ID.dropna().unique(), name="GROUP_ID"))
for c in ["member_count_observed", "revenue_known_members", "sector_count", "region_count"]:
    G[c] = G[c].fillna(0).astype("int64")
G["revenue_missing_members"] = G.member_count_observed - G.revenue_known_members
G["technical_profile_rows"] = (
    D.loc[D.SYNTHETIC_U.eq("U_428697")]
    .groupby("GROUP_ID")
    .size()
    .reindex(G.index)
    .fillna(0)
    .astype("int64")
)
G["contains_technical_profile"] = G.technical_profile_rows.gt(0)
G["revenue_coverage_known_members"] = G.revenue_known_members / G.member_count_observed.replace(
    0, np.nan
)
G["is_large_group"] = pd.Series(pd.NA, index=G.index, dtype="boolean")
G.loc[G.member_revenue_sum_known_2025.gt(15e9), "is_large_group"] = True
complete = (
    G.revenue_missing_members.eq(0) & ~G.contains_technical_profile & G.member_count_observed.gt(0)
)
G.loc[complete & G.member_revenue_sum_known_2025.le(15e9), "is_large_group"] = False
G["large_group_status"] = np.select(
    [G.is_large_group.fillna(False), G.is_large_group.eq(False).fillna(False)],
    ["confirmed_large", "below_threshold_on_provided_members"],
    default="unknown_missing_data",
)
for side, gc in [("in", "benef_group"), ("out", "payer_group")]:
    for typ in ["intragroup", "between_known_groups", "unclassified_group"]:
        vals = Q[Q["class"].eq(typ)].groupby(gc).PAY_AMT.sum()
        G[side + "_" + typ + "_amount"] = vals.reindex(G.index).fillna(0).astype("int64")
G["internal_amount_once"] = G.in_intragroup_amount
sg = (
    P[selfmask]
    .assign(group=P.loc[selfmask, "PAYER"].map(C.GROUP_ID))
    .groupby("group")
    .PAY_AMT.sum()
)
G["self_payment_amount"] = sg.reindex(G.index).fillna(0).astype("int64")
G["audit_policy"] = "nonself_raw_rows_technical_profile_excluded_revenue1000_missing"
G.to_csv(OUT / "group_features.csv")
for c in [
    "member_revenue_sum_known_2025",
    "revenue_coverage_known_members",
    "large_group_status",
    "is_large_group",
]:
    F["group_" + c] = F.group_id.map(G[c])
F.to_csv(OUT / "company_features.csv")
G["currency"] = "RUB"
G["revenue_year"] = 2025
G["payment_period_start"] = "2026-01-01"
G["payment_period_end"] = pd.NA
G.to_csv(OUT / "group_features.csv")
checks = {
    "group_internal_in_equals_out": bool(G.in_intragroup_amount.eq(G.out_intragroup_amount).all()),
    "group_known_external_in_equals_out": int(G.in_between_known_groups_amount.sum())
    == int(G.out_between_known_groups_amount.sum()),
    "company_in_components_reconcile": bool(
        (F.in_intragroup_amount + F.in_between_known_groups_amount + F.in_unclassified_group_amount)
        .eq(F.in_total)
        .all()
    ),
    "company_out_components_reconcile": bool(
        (
            F.out_intragroup_amount
            + F.out_between_known_groups_amount
            + F.out_unclassified_group_amount
        )
        .eq(F.out_total)
        .all()
    ),
    "company_rows": len(F),
    "feature_columns": len(F.columns),
    "group_rows": len(G),
    "registry_union_ids": len(
        set(D.SYNTHETIC_U) | set(L.SYNTHETIC_U) | set(P.PAYER) | set(P.BENEFICIARY)
    ),
    "unambiguous_companies_with_ambiguous_counterparty": int(
        (F.in_ambiguous_counterparty_amount.gt(0) | F.out_ambiguous_counterparty_amount.gt(0)).sum()
    ),
    "groups_affected_by_technical_id": int(G.contains_technical_profile.sum()),
    "raw_groups_referencing_technical_id": int(
        D.loc[D.SYNTHETIC_U.eq("U_428697"), "GROUP_ID"].nunique()
    ),
    "groups_with_only_technical_members": int(G.member_count_observed.eq(0).sum()),
    "country_values_distinct": len(set(v for vs in countries for v in vs)),
}
(OUT / "feature_checks_final.json").write_text(
    json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(checks, ensure_ascii=False, indent=2))

summary = {
    "revenue_placeholder_rows_raw": int(pd.to_numeric(D.REVENUE_COMPANY).eq(1000).sum()),
    "revenue_missing_verified_companies": int(F.revenue_2025_missing.sum()),
    "revenue_known_median": float(F.revenue_2025_amount.median()),
    "group_status_counts": G.large_group_status.value_counts().to_dict(),
    "companies_in_confirmed_large_groups": int(F.group_is_large_group.fillna(False).sum()),
    "groups_missing_any_revenue": int(G.revenue_missing_members.gt(0).sum()),
    "groups_without_any_known_revenue": int(G.revenue_known_members.eq(0).sum()),
    "large_groups_with_missing_revenue": int(
        (G.is_large_group.fillna(False) & G.revenue_missing_members.gt(0)).sum()
    ),
    "large_group_members_without_observed_activity": int(
        (F.group_is_large_group.fillna(False) & ~F.observed_activity).sum()
    ),
}
(OUT / "business_rules_summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(summary, ensure_ascii=False, indent=2))
