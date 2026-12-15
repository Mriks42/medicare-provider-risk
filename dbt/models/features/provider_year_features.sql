-- Features: one row per provider-year, using only year t and t-1 (see macros/features.sql).
-- Every feature column has a plain-English sentence in seeds/feature_catalog.csv.
{{ provider_year_features_sql() }}
