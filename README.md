<p align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:0D1117,50:1F6FEB,100:58A6FF&height=110&section=header" alt="" width="100%">
</p>

<h1 align="center">Data Pipeline: Brazil's Electricity Load</h1>

<p align="center"><b>ONS open data · Python · dbt · DuckDB · Power BI · forecasting</b></p>

<p align="center">
  <a href="https://github.com/Kauan-V-Marques/pipeline-energia-ons/actions/workflows/pipeline.yml"><img src="https://github.com/Kauan-V-Marques/pipeline-energia-ons/actions/workflows/pipeline.yml/badge.svg" alt="Pipeline"></a>
  <img src="https://img.shields.io/badge/dbt-DuckDB-FF694B?logo=dbt&logoColor=white" alt="dbt">
  <img src="https://img.shields.io/badge/Power%20BI-TMDL-F2C811?logo=powerbi&logoColor=black" alt="Power BI">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python">
</p>

<p align="center">
  <a href="https://kauan-v-marques.github.io/pipeline-energia-ons/"><b>Open the report</b></a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#what-the-data-quality-tests-found">Data quality findings</a> ·
  <a href="#results">Results</a> ·
  <a href="#seasonality-anomalies-and-forecast">Seasonality, anomalies and forecast</a> ·
  <a href="#data-contracts-and-observability">Data contracts</a> ·
  <a href="#power-bi">Power BI</a> ·
  <a href="#how-to-run">How to run</a> ·
  <a href="#tests">Tests</a>
</p>

---

A **data engineering** pipeline that collects the hourly electricity load of Brazil's National
Interconnected System (SIN, open data from the grid operator ONS), cleans and tests it with
**dbt + DuckDB**, builds a **star schema** and analytical models (seasonality, anomaly detection and a
backtested forecast), and delivers the result in two formats:

- a **Power BI semantic model** (DAX measures and relationships) reading the data straight from GitHub
- a **web report** rebuilt and published automatically every month: **[open the report](https://kauan-v-marques.github.io/pipeline-energia-ons/)**

![Report: energy per year and typical daily curve](docs/relatorio.png)

## Architecture

```mermaid
flowchart LR
    ONS[(ONS public bucket<br/>one CSV per year)] -->|extrair.py| RAW[dados/raw]
    RAW -->|contrato.py| C{raw data<br/>contract}
    C -->|dbt · staging| STG[stg_carga_horaria<br/>typing · duplicates · gaps]
    SEED[seeds<br/>holidays · subsystems] --> MARTS
    STG -->|dbt · incremental| MARTS[star schema with<br/>enforced contracts<br/>+ aggregations]
    MARTS -->|dbt · SQL analyses| AN[seasonality<br/>anomaly detection]
    MARTS -->|dbt · Python models| FC[forecast + backtest<br/>calendar effects]
    AN & FC --> T{39 data tests}
    T --> PQ[Parquet] --> PBI[Power BI<br/>TMDL model]
    T --> WEB[Web report<br/>GitHub Pages]
    T --> QJ[qualidade.json<br/>run summary]
```

| Layer | What it does |
|---|---|
| **Extraction** | Downloads 10 years of CSV files, retrying transient network errors, validates every row against the **raw data contract** and writes atomically (no half-written files). The current year is always downloaded again |
| **Staging** | Types the columns, merges duplicated hours and **fills hours without a reading** with the mean of their neighbours, flagging each one as estimated |
| **Marts** | Star schema: `fato_carga_horaria` (**incremental**), `dim_calendario` (national holidays and day type) and `dim_subsistema`, plus monthly energy with year-over-year growth, typical daily curve, hourly and daily SIN load and yearly peaks. The models Power BI reads have **enforced dbt contracts** |
| **Analyses** | Monthly seasonality index per region, weekly profile, **anomaly detection** on daily energy and a **daily forecast** written as dbt Python models (see [below](#seasonality-anomalies-and-forecast)) |
| **Tests** | 39 dbt data tests: uniqueness, nulls, accepted values, referential integrity, **every day with 96 readings**, plausible load, cap on estimated hours, daily-vs-hourly reconciliation and a test that **fails the build if the forecast stops beating the naive baseline** |
| **Delivery** | Parquet for Power BI, an HTML report with Plotly, a `qualidade.json` run summary, and a monthly scheduled GitHub Actions run that publishes the report and commits the new data |

## What the data quality tests found

ONS data is good, but not perfect:

- **11 hours without a value** in the 2016-2018 files
- **A zero load on 2018-11-04 at midnight in the South subsystem.** That was the night **daylight saving
  time** started: clocks jumped from midnight straight to 1 a.m., so that hour "never happened". The
  `assert_carga_plausivel` test stopped the pipeline right there

Both cases are now handled in staging: a load ≤ 0 is treated as a missing reading and the hour is
estimated from its neighbours. That adds up to **12 estimated hours out of 350,688 readings** (0.003%),
and a test makes sure the number stays low.

## Results

- **2025 load:** 697 TWh, 29% above 2016
- **All-time peak:** 106 GW on 2025-02-26 at 2 p.m., driven by heat and air conditioning
- **Pandemic:** in April 2020 the load was 12.7% below April 2019 (May −11%, June −4%) and only got back
  to normal in July
- **Holidays:** at 2 p.m. the load on a holiday is 22.7% below a working day; on weekends the drop is 19%

## Seasonality, anomalies and forecast

![Forecast and seasonality section of the report](docs/analises.png)

**Seasonality** (`agg_sazonalidade_mensal`): each month's mean load divided by its year's mean, averaged
over the complete years. The SIN peaks in **February (+6.5%)** and bottoms out in **July (−6.3%)**, but the
regions disagree: the South swings the most (+11.9% in February, air conditioning), while the North peaks
in **September** (dry season) and has its lowest month in January.

**Anomaly detection** (`anomalias_carga_diaria`): the daily SIN energy is compared to a robust baseline
(the median of the same weekday over the previous 8 weeks, excluding holidays), and the deviation is
turned into a z-score against the trailing year. With |z| > 3.5, 36 holidays are flagged (expected, and
labelled as explained) and only **8 ordinary days**, all with a real-world cause:

| Day(s) | Deviation | Cause |
|---|---|---|
| 2018-05-26 to 2018-06-01 | −14% to −16% | truckers' strike that paralysed the country |
| 2020-03-25 | −15.7% | first week of COVID-19 restrictions |
| 2021-12-24 and 2021-12-31 | −13% to −15% | Christmas and New Year's Eve |
| 2022-04-16 | −14.5% | Holy Saturday (Easter long weekend) |

**Forecast** ([`pipeline/previsao.py`](pipeline/previsao.py), run as the dbt Python models
`backtest_previsao`, `previsao_carga_diaria` and `efeitos_calendario`): a transparent regression on the
log of daily energy with a linear trend, annual Fourier terms, weekday and holiday dummies and a 2020
pandemic dummy. Working in log space makes every effect a percentage:

| Calendar effect | Change in daily energy |
|---|---|
| Sunday / Saturday (vs Monday) | −14.2% / −6.3% |
| National holiday / optional day off | −10.6% / −9.7% |
| Christmas to New Year week | −7.7% |
| 2020 pandemic restrictions | −11.3% |
| Underlying growth | +3.0% per year |

Backtest on 2025 (trained only on 2016-2024): **MAPE 3.18% vs 4.04%** for the seasonal naive baseline
(same weekday one year earlier), a **21% error reduction**, with 93% of the days inside the 95% interval.
The model under-forecast 2025 by ~2.4% on average (the record heat of February-March 2025). Forecast for
2026: **707 TWh (+1.4%)**. The `assert_previsao_supera_ingenuo` test fails the build if the model ever stops
beating the baseline by at least 10%.

## Data contracts and observability

Data quality is enforced at three layers, and every check fails the run before bad data reaches a
dashboard:

| Layer | Contract | Where |
|---|---|---|
| **Raw files** | Exact header, 4 fields per row, known subsystem, hourly timestamp inside the file's year, numeric load in [0, 100 GW], and ≥ 99% of the year's hours for closed years (catches truncated downloads). Every violation is listed with line numbers, not just the first | [`pipeline/contrato.py`](pipeline/contrato.py), on download and again on the whole folder before dbt (`python -m pipeline.contrato` runs it standalone) |
| **Published models** | `fato_carga_horaria`, `dim_calendario`, `dim_subsistema` and `agg_sin_diario` have **enforced dbt model contracts**: column names and types are fixed, and primary keys, `not null` and `check` constraints (hour in 0-23, load factor in (0, 1], ...) become real constraints in DuckDB. A change that would break the Power BI schema fails the build | [`dbt/models/schema.yml`](dbt/models/schema.yml) |
| **Data tests** | 39 dbt tests, including reconciliation between the daily and hourly marts and a `warn`-severity check on year-over-year monthly swings above 25% (a reviewable signal, not a hard stop) | `dbt/tests`, `dbt/macros` |

**Incremental load.** `fato_carga_horaria` is an incremental model (`delete+insert` on subsystem + hour):
after the first load, each run only reprocesses the last 400 days, since the ONS keeps revising the
current year, and drops the years that fall outside the configured range. `dbt build --full-refresh`
rebuilds it from scratch. The end-to-end test runs the build twice to prove the incremental path is
idempotent.

**Run summary.** Each run writes `site/qualidade.json`, published next to the report, with the raw
contract result per file, the dbt test results (from `run_results.json`) and per-year completeness,
estimated hours, source duplicates and load range. The report shows it in its "Qualidade dos dados"
section.

## Power BI

The semantic model lives in [`powerbi/`](powerbi), in **TMDL** (Power BI's official text format, which
works well with Git):

| Table | Contents |
|---|---|
| `fCargaHoraria` | 350k readings (date, hour, subsystem, load, whether it was estimated) |
| `dCalendario` | Calendar marked as a date table, with holidays and day type |
| `dSubsistema` | North, Northeast, South and Southeast/Center-West |

**DAX measures:** `Energia (GWh)`, `Carga média (MWmed)`, `Demanda máxima (MW)`, `Fator de carga`,
`Energia ano anterior (GWh)`, `Crescimento anual %` (with `SAMEPERIODLASTYEAR`), `Participação %` and
`Horas estimadas`.

The data comes straight from the Parquet files in this repository through the `UrlDados` parameter, so
there is no path to configure.

### How to open it

1. **PBIP project:** open `powerbi/EnergiaONS.pbip` in Power BI Desktop and click **Refresh**.
2. **If the PBIP doesn't open in your version:**
   - create a blank report and go to **TMDL view** in the left menu
   - paste the contents of [`powerbi/script-tmdl-view.tmdl`](powerbi/script-tmdl-view.tmdl) and click **Apply**
   - then click **Refresh**

Suggested dashboard:
- cards with `Energia (GWh)`, `Crescimento anual %`, `Demanda máxima (MW)` and `Fator de carga`
- stacked columns of energy by year and region
- line of mean load by hour, split by day type
- month × hour matrix with conditional formatting

The model is validated on every push with Microsoft's official library for tabular models (TOM), in
[`powerbi/validar`](powerbi/validar).

## How to run

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pipeline                 # extraction + dbt build + Parquet + report
python -m pipeline --sem-download  # reuse the CSV files already in dados/raw
python -m pipeline.contrato        # only validate the raw files against the contract
```

The DuckDB database is written to `dados/energia.duckdb` (override with `ENERGIA_DUCKDB`), the report
to `site/index.html` and the run summary to `site/qualidade.json`. To browse the models and their lineage:

```bash
cd dbt
dbt docs generate --profiles-dir . && dbt docs serve --profiles-dir .
```

## Tests

- **Python (pytest):** Easter and movable holidays, the Black Consciousness Day rule (national since 2024),
  extraction against a fake server (download, cache, unexpected layout, retries), every rule of the raw
  data contract, the dbt run-results summary, the CLI, the Parquet export, and the forecast model (it must recover known effects from a synthetic series, beat the naive
  baseline and produce ordered intervals)
- **End-to-end:** `tests/test_dbt_e2e.py` writes three years of synthetic ONS-like CSV files, runs the real
  `dbt build` (all models and data tests) into a temporary DuckDB file, checks that the model contracts became
  database constraints, runs the build again to prove the incremental load is idempotent, and renders the
  report with its quality section, so the whole pipeline is tested without network access
- **dbt:** 57 nodes (16 models, 2 seeds and 39 data tests)
- **Power BI:** TMDL validation and a check that the TMDL view script is in sync with the model

## Data credits

[Curva de Carga Horária](https://dados.ons.org.br/dataset/curva-carga) (hourly load curve) from the
Brazilian grid operator ONS (Operador Nacional do Sistema Elétrico), under the Creative Commons
Attribution (CC-BY) license.

> Identifiers, table and column names are in Portuguese (`carga_mwmed`, `dim_calendario`, ...) because
> the project started that way and the Power BI model depends on them. The web report is in Portuguese
> for a Brazilian audience.

---

<details>
<summary>Resumo em português</summary>

Pipeline **ELT** com 10 anos de carga horária do ONS (CC-BY): extração em Python, staging e modelo estrela
com **dbt + DuckDB**, contratos de dados (arquivos brutos e modelos publicados), carga incremental, 39 testes de qualidade (que pegaram uma leitura zero na entrada do horário de verão de
2018, agora tratada como lacuna), análises de sazonalidade, detecção de anomalias (greve dos caminhoneiros,
pandemia) e uma previsão diária em modelos Python do dbt que supera a referência ingênua em 21% no backtest
de 2025. Entrega em Parquet para um **modelo do Power BI em TMDL** (validado no CI com a biblioteca TOM da
Microsoft) e num relatório web com Plotly publicado no GitHub Pages e atualizado todo mês pelo GitHub Actions.

</details>

---

<p align="center">
  Made by <a href="https://github.com/Kauan-V-Marques"><b>Kauan Victor Marques</b></a> ·
  <a href="https://kauan-v-marques.github.io/curriculo/">Résumé</a> ·
  <a href="https://github.com/Kauan-V-Marques?tab=repositories">More projects</a>
</p>

<p align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:0D1117,50:1F6FEB,100:58A6FF&height=80&section=footer" alt="" width="100%">
</p>
