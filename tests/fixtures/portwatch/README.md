# PortWatch fixtures (synthetic)

These files are **synthetic**. Polyberg does not download PortWatch data: the IMF terms forbid
automated bulk download without permission, and the M06 spike stopped there.

- The column names and order follow the published layer:
  `services9.arcgis.com/weJ1QsnbMYJlCHdG/ArcGIS/rest/services/Daily_Chokepoints_Data/FeatureServer/0`.
  The columns are `date`, `year`, `month`, `day`, `portid`, `portname`, `n_*`, `capacity_*` and
  `ObjectId`.
- The values are invented. `n_cargo` is the sum of the non-tanker types and `n_total` is
  `n_cargo + n_tanker`, as PortWatch defines them.
- `daily_chokepoints_a.csv` has a UTF-8 BOM and ISO dates.
- `daily_chokepoints_b.csv` is a later download. It uses ArcGIS's `YYYY/MM/DD 00:00:00+00`
  date form and revises 2026-12-01 for both tracked chokepoints:
  - Bab el-Mandeb: 3 → 14
  - Hormuz: 11 → 9
- Gibraltar is a chokepoint the specs do not track; its rows are counted and skipped.

Replace these with trimmed real downloads when a real file is to hand. The header must stay as
PortWatch publishes it.
