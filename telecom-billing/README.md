# Telecom Billing Automation

**Replaces 20 hours/month of manual Excel work with automated billing.**

A modern billing system for MSPs (Managed Service Providers) that process telecom CDRs from Vitelity and SkySwitch. Built with Python, DuckDB, and Polars for high-performance processing of large datasets (60k+ rows).

## Features

- **Automated CDR Import** - Pull data from Vitelity/SkySwitch APIs or import CSV files
- **Jurisdiction Classification** - Automatic intrastate/interstate/international call classification using NPA-NXX lookup
- **Configurable Rating Engine** - Per-minute rates, billing increments, volume discounts
- **Ratio-Based Billing** - Calculate and apply charges based on interstate/intrastate ratios
- **Excel Export** - Generate multi-sheet reports matching your existing spreadsheet format
- **CLI Interface** - Simple commands to replace manual processes

## Quick Start

### 1. Install

```bash
cd telecom-billing
pip install -e .
```

Or with all development tools:
```bash
pip install -e ".[dev]"
```

### 2. Configure

```bash
# Copy example config
cp .env.example .env

# Edit with your API credentials
nano .env
```

### 3. Initialize Database

```bash
telecom-billing init
```

### 4. Import Data

From CSV:
```bash
telecom-billing import data.csv --client ACME --period 2024-01
```

### 5. Calculate Billing

```bash
# Single client
telecom-billing calculate ACME 2024-01

# All clients
telecom-billing report 2024-01
```

### 6. Export to Excel

```bash
telecom-billing export ACME 2024-01 --output invoice_acme.xlsx
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `init` | Initialize the database |
| `import <file>` | Import CDR data from CSV |
| `calculate <client> <period>` | Calculate billing for a client |
| `export <client> <period>` | Export invoice to Excel |
| `report <period>` | Generate report for all clients |
| `stats <period>` | Show import statistics |
| `query <client> <period>` | Analyze billing data |

## Configuration

### Rate Configuration (`config/billing_config.yaml`)

```yaml
default_rates:
  interstate:
    rate_per_minute: 0.035
    billing_increment: 6  # 6-second increments
  intrastate:
    rate_per_minute: 0.060  # Higher rate for in-state calls

clients:
  acme_corp:
    name: "ACME Corporation"
    account_id: "ACME001"
    rates:
      intrastate:
        rate_per_minute: 0.065  # Custom rate
    billing:
      minimum_monthly_charge: 50.00
      ratio_rules:
        - condition: "intrastate_ratio > 0.50"
          action: "surcharge"
          amount_percent: 5
          description: "High intrastate usage surcharge"
```

### Environment Variables

| Variable | Description |
|----------|-------------|
| `BILLING_VITELITY_LOGIN` | Vitelity API username |
| `BILLING_VITELITY_PASSWORD` | Vitelity API password |
| `BILLING_SKYSWITCH_CLIENT_ID` | SkySwitch OAuth client ID |
| `BILLING_SKYSWITCH_CLIENT_SECRET` | SkySwitch OAuth client secret |
| `BILLING_SKYSWITCH_TENANT_ID` | SkySwitch tenant ID |

## Understanding the Billing Logic

### Jurisdiction Classification

Calls are classified based on the originating and terminating phone numbers:

- **Interstate**: Calls between different states (typically lower rates)
- **Intrastate**: Calls within the same state (typically higher rates)
- **International**: Calls to non-US destinations
- **Toll-Free**: Calls to 8XX numbers

The classification uses NPA (area code) to state mapping based on the NANPA database.

### The Interstate/Intrastate Ratio

This is **THE KEY METRIC** for your billing:

```
Interstate Ratio = Interstate Minutes / (Interstate + Intrastate Minutes)
Intrastate Ratio = Intrastate Minutes / (Interstate + Intrastate Minutes)
```

Example:
- Interstate minutes: 3,000
- Intrastate minutes: 2,000
- Interstate ratio: 60%
- Intrastate ratio: 40%

### FCC Safe Harbor

The FCC safe harbor ratio is **64.9% interstate / 35.1% intrastate**. If your actual ratio differs significantly, it may indicate:
- Different traffic patterns
- Opportunities for rate optimization
- Potential regulatory considerations

## Database Schema

The system uses DuckDB for fast analytical queries:

- `cdr_records` - Raw Call Detail Records
- `rated_records` - CDRs with billing calculations
- `clients` - Client configurations
- `invoices` - Generated invoices
- `billing_periods` - Billing cycle tracking

## Excel Output

The generated Excel files include:

1. **Summary** - Key metrics at a glance
2. **Invoice** - Printable invoice format
3. **Interstate Detail** - All interstate call records
4. **Intrastate Detail** - All intrastate call records
5. **Daily Breakdown** - Volume by day
6. **Ratio Analysis** - Interstate/Intrastate analysis

## Performance

- **Polars** - 10-100x faster than pandas for large datasets
- **DuckDB** - Analytical queries in milliseconds
- **Batch Processing** - Handles 60k+ rows per tab efficiently

Typical processing time:
- 60,000 CDRs: ~5 seconds
- Full billing calculation: ~2 seconds
- Excel export: ~3 seconds

## Migration from Excel

To migrate your existing 32-tab spreadsheet:

1. **Document Formulas** - Note all billing formulas and rules
2. **Configure Rates** - Add rates to `billing_config.yaml`
3. **Import Historical Data** - Import past billing periods
4. **Parallel Run** - Compare outputs for 2-3 months
5. **Cutover** - Switch to automated system

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    telecom-billing                               │
├─────────────────────────────────────────────────────────────────┤
│  CLI (typer)                                                     │
│    ├── import    - Data ingestion                               │
│    ├── calculate - Billing calculation                          │
│    ├── export    - Excel generation                             │
│    └── report    - Multi-client reports                         │
├─────────────────────────────────────────────────────────────────┤
│  Billing Engine                                                  │
│    ├── JurisdictionClassifier - Interstate/Intrastate           │
│    ├── RatingEngine - Per-minute rates, discounts               │
│    └── BillingCalculator - Invoice generation                   │
├─────────────────────────────────────────────────────────────────┤
│  Data Layer                                                      │
│    ├── DuckDB - Analytical database                             │
│    ├── Polars - High-performance data processing                │
│    └── CDRImporter - CSV/API data ingestion                     │
├─────────────────────────────────────────────────────────────────┤
│  API Clients                                                     │
│    ├── VitelityClient - Vitelity CDR API                        │
│    └── SkySwitchClient - SkySwitch REST API                     │
└─────────────────────────────────────────────────────────────────┘
```

## License

MIT

## Support

For issues or questions, please open a GitHub issue.
