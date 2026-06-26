# Synthetic Datasets

This folder contains twelve synthetic CSV files representing source data from three Swedish public-sector authorities: AF (Arbetsförmedlingen), FK (Försäkringskassan), and CSN (Centrala studiestödsnämnden). All data is fabricated for demonstration purposes and derived from the SSBTEK Informationsspecifikation v11.

## AF — Arbetsförmedlingen

| File | Description |
|------|-------------|
| `af_activity_report.csv` | Monthly activity reporting status |
| `af_benefit_type_decision.csv` | Benefit type decisions for labour-market programmes |
| `af_job_seeker_status.csv` | Job-seeker registration and category |

## FK — Försäkringskassan

| File | Description |
|------|-------------|
| `fk_activity_support_details.csv` | Programme measure details for activity support |
| `fk_case.csv` | Activity support case with benefit group code |
| `fk_payment.csv` | Monthly payment records with benefit type |
| `fk_period_benefit_decision.csv` | Period benefit decisions with amount and scope |

## CSN — Centrala studiestödsnämnden

| File | Description |
|------|-------------|
| `csn_applied_period.csv` | Study period application data |
| `csn_approved_amounts.csv` | Approved grant and loan amounts by type code |
| `csn_approved_period.csv` | Approved study periods with total disbursement |
| `csn_grant_decision.csv` | Grant decision records with grant codes |
| `csn_study_support_case.csv` | Study support case with support type and form |

## Notes

- Date formats intentionally vary across sources (ISO 8601 and YYYYMMDD) to illustrate source heterogeneity.
- Field names and value encodings reflect each authority's internal conventions. For example, FK encodes the benefit type as `DAG` (daily allowance) in `fk_payment.csv`, while CSN uses `GRUND` as the study finance form code in `csn_study_support_case.csv`.
- These files serve as input to the Reasoner stage of the integration pipeline.
