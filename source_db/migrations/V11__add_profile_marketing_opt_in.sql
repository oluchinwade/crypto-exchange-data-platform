-- Non-breaking change: a new nullable column.
ALTER TABLE account_profiles ADD COLUMN marketing_opt_in BOOLEAN;
