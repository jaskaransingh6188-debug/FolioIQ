# FolioIQ

### Personalized Investment Decision Support System

**Version 1.8.4 | Academic Research Project**

> Same stock. Same market. Different investor.

FolioIQ is a personalized, explainable investment decision-support platform for the Indian equity market. It combines investor-specific financial circumstances, market evidence, portfolio exposure and individual investment objectives to generate personalized investment assessments.

Developed as a semester-long IAPC project at the Cluster Innovation Centre, University of Delhi, under the B.Tech. (IT & Mathematical Innovations) programme.

---

## Research Problem

Conventional stock analysis primarily evaluates companies using financial fundamentals, technical indicators and market performance. However, a financially attractive stock may not be suitable for every investor.

FolioIQ addresses this limitation by evaluating investments relative to an individual's financial circumstances, risk-bearing capacity, willingness to take risk, liquidity requirements and investment objectives.

## Core Innovation

The central contribution of FolioIQ is its investor-specific investment assessment framework.

Two investors holding the same stock under identical market conditions may receive different assessments because their financial circumstances and investment requirements differ.

The system incorporates three dimensions of personalization:

1. Investor personalization
2. Individual stock-plan personalization
3. Portfolio allocation personalization

---

## Key Features

### Investor Profiling

- Income and expenditure assessment
- Income stability
- Emergency reserves and savings
- Outstanding financial liabilities
- Risk capacity and risk tolerance
- Maximum affordable loss
- Liquidity requirements
- Investment objectives and time horizon

### Personalized Stock Discovery

- Indian equity stock directory
- Sector-based stock exploration
- Fundamental and technical analysis
- Profile-aware investment suitability
- Personalized investment opportunities

### Adaptive Portfolio Allocation

- Risk-sensitive capital distribution
- Historical performance and volatility analysis
- Personalized allocation weights
- Suggested investment amounts and share quantities

### Holding Intelligence

- Investor-specific holding assessments
- Individual stock investment plans
- Portfolio concentration analysis
- Affordable-loss assessment
- Liquidity and financial constraint checks
- Explainable decision rationale
- Hold, reduce exposure and other conditional assessments

### Portfolio What-If Analysis

Compare the potential portfolio implications of:

- Holding an existing investment
- Selling part of a holding
- Selling an entire holding
- Increasing an existing investment

### Portfolio Planning

- Portfolio-level financial goals
- Individual stock objectives
- Investment progress monitoring
- Cash and transaction tracking

### Account Management

- Individual investor accounts
- Separate investor workspaces
- Persistent local portfolio and profile data

---

## Mathematical Methodology

### 1. Risk Capacity

Financial risk capacity is estimated using a rule-based scoring framework incorporating income stability, emergency reserves, monthly surplus, liabilities and savings.

The score starts at 50 and is bounded between 0 and 100.

### 2. Effective Risk

The system distinguishes financial ability to bear risk from psychological willingness to take risk.

Effective Risk = min(Risk Capacity, Risk Tolerance)

This prevents high willingness to take risk from automatically overriding limited financial capacity.

### 3. Annualized Volatility

Annualized Volatility = SD(Daily Returns) x sqrt(252)

Historical daily returns are used to estimate annualized market volatility.

### 4. Adaptive Allocation

The allocation framework combines historical performance and volatility using investor-dependent parameters.

w_i = (P_i^beta / sigma_i^alpha) / sum(P_j^beta / sigma_j^alpha)

Where:

- w_i = normalized allocation weight of stock i
- P_i = historical performance factor
- sigma_i = stock volatility
- alpha = risk sensitivity parameter
- beta = performance sensitivity parameter

The parameters vary with the investor's risk characteristics.

### 5. Holding Assessment

The holding decision engine evaluates financial constraints alongside market evidence and individual stock plans.

Illustrative quantitative checks include:

- Stress Loss = 20% x Holding or Equity Portfolio Value
- Company Concentration = Holding Value / Equity Portfolio Value x 100
- Capital Exposure = Holding Value / Investment Capital x 100

The system considers data availability, affordable loss, liquidity requirements, concentration, volatility and investment-plan alignment.

Financial constraints are prioritized over purely market-based signals.

---

## Experimental Framework

Three controlled experiments are designed to demonstrate the personalization capabilities of FolioIQ.

### Experiment 1: Investor Personalization

Independent variable:
- Investor financial profile

Controlled variables:
- Selected stocks
- Market conditions
- Share quantities
- Purchase prices and dates
- Individual stock investment plans

Measured output:
- Personalized holding assessment and decision rationale

Purpose:
To evaluate whether identical investments receive different assessments when investor circumstances change.

### Experiment 2: Stock-Plan Personalization

Independent variables:
- Individual stock investment objective
- Planned holding duration

Controlled variables:
- Investor profile
- Selected stock
- Market conditions
- Holding details

Measured output:
- Holding assessment and decision rationale

Purpose:
To evaluate whether the assessment adapts to different investment objectives and holding durations for the same investor.

### Experiment 3: Allocation Personalization

Independent variable:
- Investor profile

Controlled variables:
- Selected stocks
- Sector and available stock universe
- Market conditions
- Investment amount and allocation settings

Measured output:
- Percentage allocation across selected stocks

Purpose:
To evaluate whether capital distribution adapts to investor-specific risk characteristics.

### Experimental Investor Profiles

The demonstration uses contrasting hypothetical investor profiles, including:

- Student
- Salaried professional
- Freelancer

These profiles represent different financial capacities, income stability, risk preferences and investment requirements.

Experimental outcomes should be recorded from actual application runs. The experiments demonstrate personalization behaviour rather than predictive investment accuracy.

---

## System Architecture

Frontend:

- React
- Vite
- JavaScript
- Tailwind CSS

Backend:

- Python
- FastAPI
- REST API
- Pandas
- NumPy
- yfinance

Database:

- SQLite
- Separate local investor workspaces

Architecture:

React Frontend -> FastAPI Backend -> Decision Engine and Market Data -> SQLite

---

## Project Structure

```
FolioIQ/
|-- backend/
|   |-- accounts.py
|   |-- allocation.py
|   |-- cashbook.py
|   |-- directory.py
|   |-- holding_intelligence.py
|   |-- main.py
|   |-- planning.py
|   |-- research.py
|   |-- requirements.txt
|   |-- market_equity_directory_v2.json
|-- frontend/
|   |-- public/
|   |-- src/
|   |-- package.json
|   |-- package-lock.json
|   |-- vite.config.js
|-- tests/
|-- .gitignore
|-- README.md
|-- start-windows.bat
```

---

## Installation and Setup

### Prerequisites

- Python 3.13 (development environment)
- Node.js and npm
- Git
- Internet connection for market data

### Clone the Repository

```bash
git clone https://github.com/jaskaransingh6188-debug/FolioIQ.git
cd FolioIQ
```

### Backend Setup (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
```

### Frontend Setup

Open a separate terminal in the project directory.

```powershell
cd frontend
npm ci
npm run dev
```

### Access the Application

- Frontend: http://localhost:5173
- Backend API documentation: http://localhost:8000/docs

### Windows Quick Start

After installing the required dependencies, run:

```powershell
.\start-windows.bat
```

---

## Testing

The repository includes automated tests covering:

- Account management
- Portfolio allocation
- Cash and profit tracking
- Goal synchronization
- Holding intelligence
- Investment opportunities
- Portfolio planning
- Review logic
- Basic application functionality

The test suite supports verification of the application's rule-based behaviour.

---

## Privacy and Data Management

Investor profiles, account databases and portfolio workspaces are stored locally.

Private databases, environment secrets, installed dependencies, generated caches and historical backups are excluded from version control.

Users should not commit personal financial information or authentication credentials to the repository.

---

## Research Limitations

- The system uses heuristic, rule-based financial assessment.
- Risk scores and decision thresholds are not independently validated.
- Market data may be delayed, incomplete or unavailable.
- Historical performance does not guarantee future returns.
- Personalization does not establish predictive accuracy.
- The system is an academic prototype, not a certified investment advisory platform.

## Future Scope

- Historical backtesting against non-personalized baselines
- Sensitivity analysis of scoring parameters
- Expert validation of financial decision rules
- Expanded market data coverage
- Improved portfolio optimization
- Further evaluation of investor-specific suitability

---

## Project Team

- Abhi Singh
- Jaskaran Singh
- Piyush Parmar
- Punit Kumar
- Vansh Kumar

### Project Mentor

Prof. Bibhu Biswal

### Institution

Cluster Innovation Centre  
University of Delhi

B.Tech. (IT & Mathematical Innovations)

IAPC Semester-Long Project

---

## References

- SEBI (Investment Advisers) Regulations, 2013, Regulations 16 and 17
- Yahoo Finance
- yfinance
- FolioIQ v1.8.4 source code

---

## Disclaimer

FolioIQ is developed exclusively for academic, research and educational purposes.

The application provides explainable investment decision support and does not constitute professional investment advice, a guarantee of returns or a recommendation to execute financial transactions.

---

**FolioIQ - Investment intelligence that considers the investor.**
